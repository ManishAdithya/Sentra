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


def lock_workstation():
    """Same effect as Win+L. Returns True on success."""
    if not IS_WINDOWS:
        return False
    return bool(user32.LockWorkStation())


def is_locked():
    """True while the lock screen (or UAC/secure desktop) is showing: the input desktop
    cannot be switched to from a normal user process."""
    if not IS_WINDOWS:
        return False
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
