"""Protected, atomic files for the template store.

On Windows the payload is encrypted with DPAPI (CryptProtectData) for the current Windows user:
another user account, or someone who copies the file to another PC, can't read or alter it.
DPAPI also authenticates the data, so a damaged or edited file fails to open instead of loading
garbage. Elsewhere the payload is stored in the clear with a SHA-256 checksum that detects
damage (not deliberate edits).

Limits: anything running as the same Windows user can call DPAPI too, so this does not protect
against malware running in your account or an administrator.

Writes go to a temporary file, are read back and checked, then moved over the old file in one
step (os.replace), so a crash or power cut leaves either the old file or the new one, never half.
"""
import base64
import ctypes
import hashlib
import json
import os
import sys

FORMAT = "sentra-store-2"
_ENTROPY = b"Sentra template store v2"
IS_WINDOWS = sys.platform == "win32"


class StoreCorrupt(Exception):
    pass


if IS_WINDOWS:
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob),
                                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                                            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _UI_FORBIDDEN = 0x1

    def _blob(data):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _call(fn, data, *desc):
        inp, _keep = _blob(data)
        ent, _keep2 = _blob(_ENTROPY)
        out = _Blob()
        if not fn(ctypes.byref(inp), *desc, ctypes.byref(ent), None, None, _UI_FORBIDDEN, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), "DPAPI call failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))

    def protect(data: bytes) -> bytes:
        return _call(_crypt32.CryptProtectData, data, "Sentra")

    def unprotect(blob: bytes) -> bytes:
        return _call(_crypt32.CryptUnprotectData, blob, None)
else:
    def protect(data: bytes) -> bytes:
        raise OSError("DPAPI is only available on Windows")

    def unprotect(blob: bytes) -> bytes:
        raise OSError("DPAPI is only available on Windows")


def encode(obj, use_dpapi=IS_WINDOWS) -> bytes:
    payload = json.dumps(obj, separators=(",", ":")).encode()
    if use_dpapi:
        wrapped = {"format": FORMAT, "protection": "dpapi", "data": base64.b64encode(protect(payload)).decode()}
    else:
        wrapped = {"format": FORMAT, "protection": "none", "data": base64.b64encode(payload).decode(),
                   "sha256": hashlib.sha256(payload).hexdigest()}
    return json.dumps(wrapped, indent=1).encode()


def decode(raw: bytes):
    """Returns (object, is_legacy). Raises StoreCorrupt if the file can't be trusted."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise StoreCorrupt(f"not valid JSON ({e})") from e
    if not isinstance(doc, dict):
        raise StoreCorrupt("unexpected content")
    if doc.get("format") != FORMAT:
        return doc, True                                      # an older, unprotected store: migrate it
    try:
        data = base64.b64decode(doc["data"], validate=True)
        if doc.get("protection") == "dpapi":
            payload = unprotect(data)
        else:
            payload = data
            if hashlib.sha256(payload).hexdigest() != doc.get("sha256"):
                raise StoreCorrupt("checksum mismatch")
        obj = json.loads(payload.decode("utf-8"))
    except StoreCorrupt:
        raise
    except Exception as e:
        raise StoreCorrupt(f"can't be decrypted or decoded ({type(e).__name__})") from e
    if not isinstance(obj, dict):
        raise StoreCorrupt("unexpected content")
    return obj, False


def atomic_write(path, raw: bytes, check=None):
    """Write raw to path via a temporary file. check(raw_read_back) may raise to abort."""
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    try:
        if check is not None:
            with open(tmp, "rb") as f:
                check(f.read())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
