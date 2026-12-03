"""'Start with Windows': a per-user Run entry (HKCU, no admin needed)."""
import os
import sys

from .paths import FROZEN, ROOT

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Sentra"


def command():
    if FROZEN:
        return f'"{sys.executable}" --startup'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw if os.path.exists(pyw) else sys.executable}" "{os.path.join(ROOT, "Sentra.pyw")}" --startup'


def is_enabled():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            winreg.QueryValueEx(k, NAME)
            return True
    except OSError:
        return False


def set_enabled(on):
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(k, NAME)
            except OSError:
                pass
