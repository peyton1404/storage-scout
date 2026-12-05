"""The only part of Storage Scout that changes files: move to Recycle Bin, and Undo.

Ground rules (from CLAUDE.md), enforced here rather than only in the window:
- Nothing happens without the person's explicit Yes; the window asks, this module just acts.
- Deletions go to the Recycle Bin, never permanently. If Windows would have to erase an item
  for good (too big for the bin, or the bin is set to "delete immediately"), we refuse.
- Only the person's own files: inside their account folder, outside AppData (except old Temp
  items), never Windows / Program Files / ProgramData, never links or junctions.
- Every action is logged so it can be undone, even after the app is closed and reopened.
Undo moves the item back out of the Recycle Bin using the bin's own record ($I file) of where it
came from.
"""
import ctypes
import json
import os
import struct
import time
import uuid
from ctypes import wintypes
from dataclasses import asdict, dataclass, field

ATTR_REPARSE_POINT = 0x400
HISTORY_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "StorageScout")
HISTORY_FILE = os.path.join(HISTORY_DIR, "history.json")


@dataclass
class Target:
    """One file or folder the person may choose to delete."""
    path: str
    size: int
    mtime: float          # at scan time; if the item changed since, we don't touch it
    group: str            # finding title it came from
    safety: str           # safe | review
    reason: str = ""      # e.g. "downloaded Jan 2025", "copy of a file kept in Documents"
    selected: bool = False
    is_dir: bool = False
    close_first: str = ""  # e.g. "msedge.exe": only delete while this program isn't running
    app_name: str = ""     # e.g. "Microsoft Edge", for the message if it is running


@dataclass
class Item:
    original: str
    size: int
    recycled: str = ""    # path of the $R file inside the Recycle Bin, found after deleting
    status: str = ""      # recycled | restored | skipped
    note: str = ""
    group: str = ""       # finding it came from, for the summary screen
    fingerprint: str = "" # taken just before deleting, so Undo can prove the item came back intact
    restored_to: str = "" # where Undo put it (the original path, or "name (restored 1)" on a clash)
    check: str = ""       # result of the read-only check after Undo: "ok" or what was wrong


@dataclass
class Action:
    id: str
    when: float
    items: list = field(default_factory=list)
    undone: bool = False

    @property
    def recycled(self):
        return [i for i in self.items if i.status == "recycled"]


# ---------------------------------------------------------------- browsers
# Cache folders only (what "Cached images and files" clears). Never cookies, history, passwords
# or "Service Worker" storage, which can hold offline data for web apps.
CACHE_FOLDERS = {"cache", "code cache", "gpucache", "cache2"}


def browser_roots(env):
    local = env["local"]
    return [("Google Chrome", "chrome.exe", os.path.join(local, "Google", "Chrome", "User Data")),
            ("Microsoft Edge", "msedge.exe", os.path.join(local, "Microsoft", "Edge", "User Data")),
            ("Brave", "brave.exe", os.path.join(local, "BraveSoftware", "Brave-Browser", "User Data")),
            ("Firefox", "firefox.exe", os.path.join(local, "Mozilla", "Firefox", "Profiles"))]


def is_browser_cache(path, env):
    """True only for <browser data>/<profile>/<cache folder> itself."""
    if os.path.basename(path).lower() not in CACHE_FOLDERS:
        return False
    profile = os.path.dirname(path)
    return any(_norm(os.path.dirname(profile)) == _norm(root) for _, _, root in browser_roots(env))


def running(process):
    """Is a program with this .exe name running (for the current user or anyone)?"""
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {process}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return process.lower() in out.lower()
    except Exception:
        return True       # can't tell: assume it's running, so we don't delete under it


# ---------------------------------------------------------------- safety checks
def _norm(p):
    return os.path.normcase(os.path.abspath(p))


def _under(path, folder):
    path, folder = _norm(path), _norm(folder).rstrip("\\")
    return path.startswith(folder + "\\")


def allowed(target, env, extra_roots=()):
    """(True, "") if Storage Scout may move this item to the Recycle Bin, else (False, why)."""
    p = target.path
    home = env["home"]
    temp = os.path.join(env["local"], "Temp")
    blocked = [env["windir"], *env["programfiles"],
               os.environ.get("ProgramData", r"C:\ProgramData"),
               os.path.join(os.path.splitdrive(home)[0] + "\\", "$Recycle.Bin")]
    if any(_under(p, b) or _norm(p) == _norm(b) for b in blocked if b):
        return False, "Windows or program files are never touched"
    in_roots = any(_under(p, r) for r in extra_roots)
    if not in_roots:
        if not _under(p, home):
            return False, "only files inside your own account folder can be deleted"
        if _under(p, os.path.join(home, "AppData")) and not _under(p, temp) and not is_browser_cache(p, env):
            return False, "app data is never touched (except old Temp items and browser caches)"
    try:
        st = os.lstat(p)
    except OSError:
        return False, "it no longer exists"
    if getattr(st, "st_file_attributes", 0) & ATTR_REPARSE_POINT:
        return False, "it's a link or junction"
    if not target.is_dir:
        if not os.path.isfile(p):
            return False, "it's not a regular file"
        if st.st_size != target.size or abs(st.st_mtime - target.mtime) > 2:
            return False, "it changed since the scan; scan again first"
    return True, ""


# ---------------------------------------------------------------- fingerprints (read-only)
def fingerprint(path):
    """A file: size + a hash of its start, middle and end. A folder: file count + total size.
    Reads without changing 'last opened' (see dupes._open_quietly). Returns "" if unreadable."""
    from . import dupes
    try:
        if os.path.isdir(path):
            n = total = 0
            for dirpath, _, names in os.walk(path):
                for name in names:
                    try:
                        total += os.lstat(os.path.join(dirpath, name)).st_size
                        n += 1
                    except OSError:
                        pass
            return f"folder:{n}:{total}"
        size = os.path.getsize(path)
        return f"file:{size}:{dupes._quick(path, size).hex()}"
    except OSError:
        return ""


def _describe(fp):
    kind, a, b = fp.split(":", 2)
    return f"{a} files, {b} bytes" if kind == "folder" else f"{a} bytes"


def verify(action):
    """Read-only check after Undo: is each item back, with the same fingerprint, and gone from the bin?
    Returns (good, checked, problems[(name, why)]). Nothing is changed except the saved check notes."""
    good, checked, problems = 0, 0, []
    for item in action.items:
        if item.status != "restored":
            continue
        checked += 1
        where = item.restored_to or item.original
        name = os.path.basename(item.original)
        if not os.path.lexists(where):
            why = "not found where it should be"
        elif item.recycled and os.path.lexists(item.recycled):
            why = "a copy is still in the Recycle Bin"
        elif item.fingerprint:
            now = fingerprint(where)
            if not now:
                why = "back, but couldn't be read to check it"
            elif now != item.fingerprint:
                same_size = now.split(":")[:2] == item.fingerprint.split(":")[:2] or \
                    (now.startswith("folder") and now.split(":")[1:] == item.fingerprint.split(":")[1:])
                why = ("back, but its contents differ from what was deleted" if same_size else
                       f"back, but it's {_describe(now)} instead of {_describe(item.fingerprint)}")
            else:
                why = ""
        else:
            why = "" if os.path.lexists(where) else "not found"
        item.check = why or "ok"
        if why:
            problems.append((name, why))
        else:
            good += 1
    save_action(action)
    return good, checked, problems


# ---------------------------------------------------------------- Recycle Bin limits
def _volume_guid(path):
    try:
        root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
        buf = ctypes.create_unicode_buffer(64)
        if ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(root, buf, 64):
            v = buf.value                       # \\?\Volume{guid}\
            return v[v.index("{"):v.index("}") + 1].lower()
    except Exception:
        pass
    return None


def bin_limits(path):
    """(max_bytes or None, delete_immediately) for the Recycle Bin of the drive holding `path`."""
    try:
        import winreg
        guid = _volume_guid(path)
        base = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket"
        for sub in ([rf"{base}\Volume\{guid}"] if guid else []) + [base]:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
                    def val(name):
                        try:
                            return winreg.QueryValueEx(k, name)[0]
                        except OSError:
                            return None
                    cap, nuke = val("MaxCapacity"), val("NukeOnDelete")
                    if cap is not None or nuke is not None:
                        return (cap * 1024 * 1024 if cap else None), bool(nuke)
            except OSError:
                continue
    except Exception:
        pass
    return None, False


# ---------------------------------------------------------------- the two operations
class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


FO_DELETE = 3
FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI, FOF_WANTNUKEWARNING = 0x4, 0x10, 0x40, 0x400, 0x4000


def _shell_recycle(path):
    op = _SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = path + "\0"          # list ends with a double null
    # ALLOWUNDO = Recycle Bin. WANTNUKEWARNING makes Windows ask instead of silently erasing
    # something that can't be recycled (a second guard after our own size check).
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNING
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted


def _bin_dirs(drive_path):
    root = os.path.join(os.path.splitdrive(os.path.abspath(drive_path))[0] + "\\", "$Recycle.Bin")
    try:
        with os.scandir(root) as it:
            return [e.path for e in it if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def _read_info(ipath):
    """Parse a Recycle Bin $I record: (original path, size, deleted time) or None."""
    try:
        with open(ipath, "rb") as fh:
            data = fh.read()
        version, size, ft = struct.unpack_from("<qqq", data, 0)
        if version == 2:
            n = struct.unpack_from("<i", data, 24)[0]
            name = data[28:28 + 2 * n].decode("utf-16-le")
        else:
            name = data[24:24 + 520].decode("utf-16-le")
        deleted = ft / 1e7 - 11644473600     # FILETIME -> Unix time
        return name.rstrip("\0"), size, deleted
    except (OSError, struct.error, UnicodeDecodeError):
        return None


def _find_in_bin(original, since):
    """The $R path of `original` if it was recycled at or after `since`, newest first."""
    best = None
    for d in _bin_dirs(original):
        try:
            with os.scandir(d) as it:
                for e in it:
                    if not e.name.upper().startswith("$I"):
                        continue
                    info = _read_info(e.path)
                    if info and _norm(info[0]) == _norm(original) and info[2] >= since - 5:
                        rpath = os.path.join(d, "$R" + e.name[2:])
                        if os.path.exists(rpath) and (best is None or info[2] > best[1]):
                            best = (rpath, info[2])
        except OSError:
            continue
    return best[0] if best else None


def recycle(targets, env, extra_roots=(), progress=None):
    """Move the targets to the Recycle Bin. Returns the logged Action (with per-item status)."""
    action = Action(id=uuid.uuid4().hex[:12], when=time.time())
    limits = {}
    for n, t in enumerate(targets, 1):
        if progress:
            progress(n, len(targets), t)
        item = Item(original=t.path, size=t.size, group=t.group)
        action.items.append(item)
        ok, why = allowed(t, env, extra_roots)
        if not ok:
            item.status, item.note = "skipped", why
            continue
        if t.close_first and running(t.close_first):
            item.status, item.note = "skipped", (
                f"{t.app_name or t.close_first} is still running. Close it completely and try again"
                + (" (Edge can keep running in the background: turn off Settings > System > Startup boost)"
                   if t.close_first == "msedge.exe" else ""))
            continue
        drive = os.path.splitdrive(t.path)[0].upper()
        if drive not in limits:
            limits[drive] = bin_limits(t.path)
        cap, nuke = limits[drive]
        if nuke:
            item.status, item.note = "skipped", "the Recycle Bin on this drive is set to delete immediately"
            continue
        if cap is not None and t.size > cap:
            item.status, item.note = "skipped", "too big for the Recycle Bin, so Windows would erase it for good"
            continue
        item.fingerprint = fingerprint(t.path)
        start = time.time()
        if not _shell_recycle(t.path) or os.path.lexists(t.path):
            item.status, item.note = "skipped", "Windows couldn't move it (it may be open in another app)"
            continue
        for wait in (0, 0.05, 0.1, 0.2, 0.4, 0.8):   # Windows can write the bin's record a moment late
            time.sleep(wait)
            item.recycled = _find_in_bin(t.path, start) or ""
            if item.recycled:
                break
        item.status = "recycled"
        if not item.recycled:
            item.note = "in the Recycle Bin, but Undo can't find it; restore it from the Recycle Bin"
    if action.recycled:
        save_action(action)
    return action


def _free_name(path):
    if not os.path.lexists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 1
    while os.path.lexists(f"{stem} (restored {n}){ext}"):
        n += 1
    return f"{stem} (restored {n}){ext}"


def undo(action):
    """Put every recycled item of `action` back where it was. Returns (restored, problems)."""
    restored, problems = 0, []
    for item in action.recycled:
        rpath = item.recycled if item.recycled and os.path.exists(item.recycled) else \
            _find_in_bin(item.original, action.when)
        if not rpath:
            problems.append((item.original, "no longer in the Recycle Bin (it may have been emptied or restored)"))
            continue
        try:
            dest = _free_name(item.original)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.rename(rpath, dest)          # same drive: an instant move, nothing is copied
            ipath = os.path.join(os.path.dirname(rpath), "$I" + os.path.basename(rpath)[2:])
            try:
                os.remove(ipath)            # the bin's record of it; the item itself is back
            except OSError:
                pass
            item.status = "restored"
            item.restored_to = dest
            item.note = ""
            if dest != item.original:
                item.note = "restored as " + os.path.basename(dest) + " (a file with that name already existed)"
            restored += 1
        except OSError as exc:
            problems.append((item.original, str(exc)))
    action.undone = not action.recycled
    save_action(action)
    return restored, problems


# ---------------------------------------------------------------- history (for Undo)
def load_history():
    try:
        with open(HISTORY_FILE, encoding="utf-8") as fh:
            raw = json.load(fh)
        return [Action(a["id"], a["when"], [Item(**i) for i in a["items"]], a.get("undone", False)) for a in raw]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save_action(action):
    replace_history([a for a in load_history() if a.id != action.id] + [action])


def replace_history(history):
    history = history[-50:]
    os.makedirs(HISTORY_DIR, exist_ok=True)
    tmp = HISTORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump([asdict(a) for a in history], fh, indent=1)
    os.replace(tmp, HISTORY_FILE)


def last_undoable():
    for a in reversed(load_history()):
        if a.recycled:
            return a
    return None
