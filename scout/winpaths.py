"""Where things live on this PC (Windows known folders, read-only lookups)."""
import ctypes
import os
import uuid
from ctypes import wintypes

_KNOWN = {
    "Downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "Pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "Videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
    "Music": "4BD8D571-6D19-48D3-BE97-422220080E43",
}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


def _known_folder(guid_text):
    try:
        u = uuid.UUID(guid_text)
        g = _GUID(u.fields[0], u.fields[1], u.fields[2],
                  (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
        out = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out))
        if hr != 0:
            return None
        path = out.value
        ctypes.windll.ole32.CoTaskMemFree(out)
        return path
    except Exception:
        return None


def libraries():
    """User folders such as Downloads, which may be redirected into OneDrive."""
    home = os.path.expanduser("~")
    found = {}
    for name, guid in _KNOWN.items():
        p = _known_folder(guid) or os.path.join(home, name)
        if os.path.isdir(p):
            found[name] = p
    return found


def env():
    home = os.path.expanduser("~")
    windir = os.environ.get("WINDIR", r"C:\Windows")
    return {
        "home": home,
        "local": os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local")),
        "roaming": os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming")),
        "windir": windir,
        "sysdrive": os.environ.get("SystemDrive", "C:") + os.sep,
        "onedrive": os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer"),
        "programfiles": [p for p in {os.environ.get("ProgramFiles"),
                                     os.environ.get("ProgramFiles(x86)")} if p],
        "libraries": libraries(),
    }


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong),
                ("i64NumItems", ctypes.c_longlong)]


def recycle_bin(drive=None):
    """(bytes, items) in the Recycle Bin for this user, via the Windows shell. None if unknown."""
    try:
        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(info)
        hr = ctypes.windll.shell32.SHQueryRecycleBinW(drive, ctypes.byref(info))
        if hr != 0:
            return None
        return info.i64Size, info.i64NumItems
    except Exception:
        return None


def last_access_tracking():
    """True if Windows records when files are opened (NtfsDisableLastAccessUpdate low bit 0)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\FileSystem") as k:
            v, _ = winreg.QueryValueEx(k, "NtfsDisableLastAccessUpdate")
        return (v & 1) == 0
    except Exception:
        return False


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
