"""Prove the PC's owner is at the keyboard with their Windows sign-in, for "Forgot PIN?".

Whoever can sign in to this Windows account already owns this PC, so this check gives a PIN
reset no more power than the account already has.

  * Windows Hello (PIN, fingerprint, face) when it is set up: Windows shows its own prompt and
    only answers verified / not verified. Sentra never sees what was entered.
  * Otherwise the standard "Windows Security" password box for the signed-in account. Windows
    checks the password (LogonUser); Sentra holds it only for that call and wipes it at once.
    It must be the account that is signed in now, not any other account on the PC.

verify_owner() returns "verified", "failed", "cancelled" or "unavailable". Blocking: call it
from a worker thread."""
import ctypes
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"
ERROR_CANCELLED = 1223
ERROR_LOGON_FAILURE = 1326
CREDUIWIN_ENUMERATE_CURRENT_USER = 0x200
CRED_PACK_PROTECTED_CREDENTIALS = 0x1
LOGON32_LOGON_INTERACTIVE, LOGON32_LOGON_NETWORK = 2, 3
LOGON32_PROVIDER_DEFAULT = 0
TRIES = 3


def verify_owner(message, hwnd=None):
    if not IS_WINDOWS:
        return "unavailable"
    r = _hello(message)
    if r != "unavailable":
        return r
    try:
        return _password(message, hwnd)
    except OSError:
        return "unavailable"


# ------------------------------------------------------------------ Windows Hello
def _hello(message):
    try:
        import asyncio
        from winrt.windows.security.credentials.ui import (UserConsentVerificationResult as R,
                                                           UserConsentVerifier,
                                                           UserConsentVerifierAvailability as A)
    except ImportError:
        return "unavailable"

    async def run():
        if await UserConsentVerifier.check_availability_async() != A.AVAILABLE:
            return "unavailable"
        r = await UserConsentVerifier.request_verification_async(message)
        if r == R.VERIFIED:
            return "verified"
        if r == R.CANCELED:
            return "cancelled"
        if r in (R.DEVICE_NOT_PRESENT, R.NOT_CONFIGURED_FOR_USER, R.DISABLED_BY_POLICY):
            return "unavailable"
        return "failed"
    try:
        return asyncio.run(run())
    except Exception:                                            # broken WinRT install etc.
        return "unavailable"


# ------------------------------------------------------------------ password box
class CREDUI_INFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hwndParent", wintypes.HWND), ("pszMessageText", wintypes.LPCWSTR),
                ("pszCaptionText", wintypes.LPCWSTR), ("hbmBanner", wintypes.HBITMAP)]


def _api():
    credui = ctypes.WinDLL("credui", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    ole = ctypes.WinDLL("ole32")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    credui.CredUIPromptForWindowsCredentialsW.argtypes = [
        ctypes.POINTER(CREDUI_INFOW), wintypes.DWORD, ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p,
        wintypes.ULONG, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG),
        ctypes.POINTER(wintypes.BOOL), wintypes.DWORD]
    credui.CredUIPromptForWindowsCredentialsW.restype = wintypes.DWORD
    credui.CredUnPackAuthenticationBufferW.argtypes = [
        wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    credui.CredUnPackAuthenticationBufferW.restype = wintypes.BOOL
    advapi.LogonUserW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.LogonUserW.restype = wintypes.BOOL
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.POINTER(wintypes.DWORD)]
    advapi.GetLengthSid.argtypes = [ctypes.c_void_p]
    advapi.GetLengthSid.restype = wintypes.DWORD
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    return credui, advapi, ole, k32


def _password(message, hwnd):
    credui, advapi, ole, k32 = _api()
    me = _my_sid(advapi, k32)
    info = CREDUI_INFOW(ctypes.sizeof(CREDUI_INFOW), hwnd, message, "Sentra: forgot PIN", None)
    err = 0
    for _ in range(TRIES):
        pkg, out, out_n, save = wintypes.ULONG(0), ctypes.c_void_p(), wintypes.ULONG(0), wintypes.BOOL(False)
        rc = credui.CredUIPromptForWindowsCredentialsW(ctypes.byref(info), err, ctypes.byref(pkg), None, 0,
                                                       ctypes.byref(out), ctypes.byref(out_n), ctypes.byref(save),
                                                       CREDUIWIN_ENUMERATE_CURRENT_USER)
        if rc == ERROR_CANCELLED:
            return "cancelled"
        if rc != 0:
            raise OSError(rc, "credential prompt failed")
        user, dom, pw = (ctypes.create_unicode_buffer(514) for _ in range(3))
        try:
            ok = False
            for flags in (CRED_PACK_PROTECTED_CREDENTIALS, 0):
                nu, nd, npw = wintypes.DWORD(514), wintypes.DWORD(514), wintypes.DWORD(514)
                if credui.CredUnPackAuthenticationBufferW(flags, out, out_n.value, user, ctypes.byref(nu),
                                                          dom, ctypes.byref(nd), pw, ctypes.byref(npw)):
                    ok = True
                    break
            if ok and _logon(advapi, k32, user.value, dom.value, pw, me):
                return "verified"
        finally:
            ctypes.memset(pw, 0, ctypes.sizeof(pw))               # never keep the password
            if out.value:
                ctypes.memset(out.value, 0, out_n.value)
                ole.CoTaskMemFree(out)
        err = ERROR_LOGON_FAILURE                                 # ask again, showing "incorrect"
    return "failed"


TOKEN_QUERY, TOKEN_USER = 0x0008, 1


def _token_sid(advapi, tok):
    """The account (SID) a token belongs to, as bytes."""
    n = wintypes.DWORD(0)
    advapi.GetTokenInformation(tok, TOKEN_USER, None, 0, ctypes.byref(n))
    buf = ctypes.create_string_buffer(n.value)
    if not advapi.GetTokenInformation(tok, TOKEN_USER, buf, n, ctypes.byref(n)):
        raise OSError(ctypes.get_last_error(), "GetTokenInformation")
    sid = ctypes.c_void_p.from_buffer(buf).value                 # TOKEN_USER.User.Sid
    return ctypes.string_at(sid, advapi.GetLengthSid(sid))


def _my_sid(advapi, k32):
    tok = wintypes.HANDLE()
    if not advapi.OpenProcessToken(k32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(tok)):
        raise OSError(ctypes.get_last_error(), "OpenProcessToken")
    try:
        return _token_sid(advapi, tok)
    finally:
        k32.CloseHandle(tok)


def _logon(advapi, k32, user, dom, pw, me):
    """Windows checks the password, and it must be the signed-in account (same SID), not another
    account on this PC whose password someone happens to know."""
    if "\\" in user:                                              # "PC\\name" or "MicrosoftAccount\\a@b"
        dom, user = user.split("\\", 1)
    for kind in (LOGON32_LOGON_INTERACTIVE, LOGON32_LOGON_NETWORK):
        tok = wintypes.HANDLE()
        if advapi.LogonUserW(user, dom or ".", pw, kind, LOGON32_PROVIDER_DEFAULT, ctypes.byref(tok)):
            try:
                return _token_sid(advapi, tok) == me
            finally:
                k32.CloseHandle(tok)
    return False
