"""Windows calls: lock the workstation and tell whether it is locked. No-ops elsewhere."""
import ctypes
import sys

IS_WINDOWS = sys.platform == "win32"
DESKTOP_SWITCHDESKTOP = 0x0100

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    user32.OpenInputDesktop.argtypes = [ctypes.c_uint, ctypes.c_bool, ctypes.c_uint]
    user32.SwitchDesktop.argtypes = [ctypes.c_void_p]
    user32.CloseDesktop.argtypes = [ctypes.c_void_p]
    wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)
    wtsapi32.WTSQuerySessionInformationW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int,
                                                     ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)]
    wtsapi32.WTSFreeMemory.argtypes = [ctypes.c_void_p]

WTS_CURRENT_SESSION = 0xFFFFFFFF
WTS_SESSION_INFO_EX = 25          # WTSSessionInfoEx -> WTSINFOEXW
WTS_SESSIONSTATE_LOCK = 0         # SessionFlags values (Windows 8 and later)
WTS_SESSIONSTATE_UNLOCK = 1


def lock_workstation():
    """Same effect as Win+L. Returns True on success."""
    if not IS_WINDOWS:
        return False
    return bool(user32.LockWorkStation())


def session_locked():
    """Windows' own lock flag for this session: True while locked, False while unlocked,
    None if it can't be read. Covers the whole lock screen, including the picture-and-clock
    part, which runs on the normal desktop and so can't be told apart from it any other way."""
    if not IS_WINDOWS:
        return None
    buf, size = ctypes.c_void_p(), ctypes.c_uint()
    if not wtsapi32.WTSQuerySessionInformationW(None, WTS_CURRENT_SESSION, WTS_SESSION_INFO_EX,
                                                ctypes.byref(buf), ctypes.byref(size)):
        return None
    try:
        # WTSINFOEXW: DWORD Level, then the WTSINFOEX_LEVEL1_W union, 8-byte aligned (it holds
        # LARGE_INTEGER times), at byte 8: { ULONG SessionId; WTS_CONNECTSTATE_CLASS SessionState;
        # LONG SessionFlags; ... }, so SessionFlags sits at byte 16.
        if size.value < 20 or ctypes.c_uint.from_address(buf.value).value != 1:
            return None
        flags = ctypes.c_int.from_address(buf.value + 16).value
        return {WTS_SESSIONSTATE_LOCK: True, WTS_SESSIONSTATE_UNLOCK: False}.get(flags)
    finally:
        wtsapi32.WTSFreeMemory(buf)


def is_locked():
    """True while the PC is locked: the session's lock flag, or the secure desktop (password
    prompt, UAC) being the input desktop."""
    if not IS_WINDOWS:
        return False
    if session_locked():
        return True
    h = user32.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
    if not h:
        return True
    try:
        return not user32.SwitchDesktop(h)
    finally:
        user32.CloseDesktop(h)


def virtual_screen():
    """(x, y, width, height) covering every monitor."""
    if not IS_WINDOWS:
        return None
    g = user32.GetSystemMetrics
    return g(76), g(77), g(78), g(79)   # SM_X/YVIRTUALSCREEN, SM_CX/CYVIRTUALSCREEN
