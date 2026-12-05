"""Turns a ScanResult into plain-language findings, each scored for deletion safety.

Safety levels:
  safe   - rebuildable caches and leftovers; Windows or the app recreates what it needs
  review - your own files or a trade-off; look before removing
  keep   - Windows itself; never delete by hand (shown so people know why)
Nothing here changes any file. Actions are instructions for the person to follow.
"""
import os
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field

from . import dupes, winpaths
from .actions import Target

KB, MB, GB = 1024, 1024**2, 1024**3
SAFE, REVIEW, KEEP = "safe", "review", "keep"
SAFETY_LABEL = {SAFE: "Safe to clear", REVIEW: "Review first", KEEP: "Leave alone"}
MIN_FINDING = 50 * MB

INSTALLER_EXT = {".exe", ".msi", ".msix", ".msixbundle", ".appx", ".iso", ".img",
                 ".zip", ".7z", ".rar", ".tar", ".gz", ".dmg", ".pkg"}
TYPE_GROUPS = {
    "Installers": {".exe", ".msi", ".msix", ".msixbundle", ".appx", ".iso", ".img", ".dmg", ".pkg"},
    "Archives": {".zip", ".7z", ".rar", ".tar", ".gz"},
    "Documents": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".ppt", ".pptx", ".txt",
                  ".rtf", ".odt", ".md", ".pages", ".key", ".numbers"},
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".heic", ".webp", ".bmp", ".svg", ".tif", ".tiff"},
    "Videos": {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm", ".m4v"},
    "Audio": {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg"},
    "Code & data": {".py", ".m", ".mat", ".ipynb", ".json", ".xml", ".html", ".js", ".java",
                    ".c", ".cpp", ".h", ".r", ".sql"},
}


def file_type(name):
    ext = os.path.splitext(name)[1].lower()
    for group, exts in TYPE_GROUPS.items():
        if ext in exts:
            return group
    return "Other"


@dataclass
class Finding:
    key: str
    title: str
    size: int
    safety: str
    why: str
    action: list
    where: list = field(default_factory=list)     # folders involved
    items: list = field(default_factory=list)     # (label, size, path or None, last_used or None)
    kind: str = "space"                           # space | organize | info
    note: str = ""
    targets: list = field(default_factory=list)   # actions.Target: what the person may choose to delete

    @property
    def label(self):
        return SAFETY_LABEL[self.safety]


def fmt_size(n):
    n = float(n or 0)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit in ("bytes", "KB") else f"{n:,.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def fmt_date(ts):
    if not ts:
        return "unknown"
    return time.strftime("%b %Y", time.localtime(ts))


class Context:
    def __init__(self, result, env=None, progress=None):
        self.r = result
        self.progress = progress or (lambda text: None)
        self.env = env or winpaths.env()
        self.now = time.time()
        self.track_access = winpaths.last_access_tracking()
        self.unmeasured = set()
        self.claimed = set()   # file paths already covered by a finding (avoid listing twice)

    def dir(self, path):
        return self.r.get(path) if path else None

    def size(self, path):
        """Measured size of a folder, or a single file. 0 if tiny, missing or unreadable."""
        if not path:
            return 0
        ds = self.dir(path)
        if ds:
            return ds.size
        if os.path.isfile(path):
            try:
                return os.path.getsize(path)
            except OSError:
                self.unmeasured.add(path)
                return 0
        if os.path.isdir(path):
            try:
                with os.scandir(path):
                    pass
            except OSError:
                self.unmeasured.add(path)
        return 0

    def on_drive(self, path):
        return bool(path) and os.path.normcase(path).startswith(os.path.normcase(self.r.root))

    def last_used(self, mtime, atime):
        # Tested on the HP (11/19): Windows records "last opened", but background tools
        # (antivirus / search indexing) refresh it for nearly every folder, so every folder
        # looked "used this month". "Last changed" (mtime) is the reliable signal.
        return mtime

    def last_touched(self, mtime, atime):
        """Most recent sign of any activity. Used where a false 'unused' would be harmful (apps)."""
        return max(mtime, atime)

    def days(self, ts):
        return (self.now - ts) / 86400 if ts else 99999


def _sum(c, paths):
    parts = [(p, c.size(p)) for p in paths if c.on_drive(p)]
    return sum(s for _, s in parts), [p for p, s in parts if s > 0]


# ---------------------------------------------------------------- rules
def _tree_stats(path):
    """(size, newest mtime) of a small folder, walked directly (big ones come from the scan)."""
    size, newest = 0, 0.0
    for dirpath, dirnames, filenames in os.walk(path):
        for n in filenames:
            try:
                st = os.lstat(os.path.join(dirpath, n))
                size += st.st_size
                newest = max(newest, st.st_mtime)
            except OSError:
                pass
    return size, newest


def _temp_targets(c, temp):
    """Top-level items in your Temp folder that nothing has changed for a week."""
    out = []
    try:
        entries = list(os.scandir(temp))
    except OSError:
        return out
    for e in entries:
        try:
            st = e.stat(follow_symlinks=False)
            if getattr(st, "st_file_attributes", 0) & 0x400 or e.name.lower().startswith("_mei"):
                continue                     # links, and Storage Scout's own running files
            if e.is_dir(follow_symlinks=False):
                ds = c.dir(e.path)
                size, newest = (ds.size, ds.newest_mtime) if ds else _tree_stats(e.path)
                newest = max(newest, st.st_mtime)
                is_dir = True
            else:
                size, newest, is_dir = st.st_size, st.st_mtime, False
        except OSError:
            continue
        if size and c.days(newest) > 7:
            out.append(Target(e.path, size, st.st_mtime, "Temporary files", SAFE,
                              f"last changed {fmt_date(newest)}", selected=True, is_dir=is_dir))
    out.sort(key=lambda t: -t.size)
    return out


def r_temp(c):
    e = c.env
    user_temp = os.path.join(e["local"], "Temp")
    total, where = _sum(c, [user_temp, os.path.join(e["windir"], "Temp")])
    targets = _temp_targets(c, user_temp) if c.on_drive(user_temp) else []
    return Finding("temp", "Temporary files", total, SAFE,
                   "Programs and installers leave these behind. Windows and apps recreate anything they still need.",
                   [f"Press Clean up to move {fmt_size(sum(t.size for t in targets))} of them (items untouched for "
                    "a week) to the Recycle Bin.",
                    "For the rest, open Settings > System > Storage > Temporary files, tick 'Temporary files' "
                    "and select Remove files."],
                   where, targets=targets)


def r_update(c):
    w = c.env["windir"]
    total, where = _sum(c, [os.path.join(w, "SoftwareDistribution", "Download"),
                            os.path.join(w, "ServiceProfiles", "NetworkService", "AppData", "Local",
                                         "Microsoft", "Windows", "DeliveryOptimization", "Cache")])
    return Finding("updates", "Windows Update leftovers", total, SAFE,
                   "Copies of updates that are already installed.",
                   ["Open Settings > System > Storage > Temporary files.",
                    "Tick 'Windows Update Cleanup' and 'Delivery Optimization Files', then Remove files.",
                    "Don't delete these folders by hand; let Windows do it."],
                   where)


def r_recycle(c):
    rb = winpaths.recycle_bin(c.r.root)
    if not rb:
        return None
    size, n = rb
    return Finding("recycle", f"Recycle Bin ({n:,} items)", size, REVIEW,
                   "Files you deleted still take up space until the Recycle Bin is emptied.",
                   ["Open the Recycle Bin from your desktop and check nothing you need is in it.",
                    "Restore anything you want back, then select Empty Recycle Bin."])


def r_browsers(c):
    from .actions import browser_roots, running
    subs = ["Cache", "Code Cache", "GPUCache", os.path.join("Service Worker", "CacheStorage"),
            os.path.join("Service Worker", "ScriptCache")]
    items, where, total, targets, open_now = [], [], 0, [], []
    for name, exe, base in browser_roots(c.env):
        if not os.path.isdir(base):
            continue
        is_ff = exe == "firefox.exe"
        is_open = None
        size = 0
        try:
            profiles = [d.path for d in os.scandir(base) if d.is_dir()]
        except OSError:
            profiles = []
        for prof in profiles:
            for s in (["cache2"] if is_ff else subs):
                p = os.path.join(prof, s)
                n = c.size(p)
                if not n:
                    continue
                size += n
                where.append(p)
                if s.lower() in ("cache", "code cache", "gpucache", "cache2"):
                    if is_open is None:
                        is_open = running(exe)
                    ds = c.dir(p)
                    targets.append(Target(p, n, ds.newest_mtime if ds else 0, "Browser caches", SAFE,
                                          f"{name}, profile '{os.path.basename(prof)}'"
                                          + (" (close it first)" if is_open else ""),
                                          selected=not is_open, is_dir=True, close_first=exe, app_name=name))
        if size:
            items.append((name, size, None, None))
            total += size
        if is_open:
            open_now.append(name)
    note = ("Open right now: " + ", ".join(open_now) + ". Close a browser completely before cleaning its cache; "
            "Storage Scout checks again and skips any that are still running.") if open_now else ""
    return Finding("browsers", "Browser caches", total, SAFE,
                   "Saved copies of web pages and images. Browsers rebuild them as you browse, so this grows back over time.",
                   ["Close the browser completely, then press Clean up. Only the cache is removed: never passwords, "
                    "history, cookies or bookmarks, and Undo puts it back.",
                    "Or in each browser open Settings > Privacy > Clear browsing data (Chrome/Edge: Ctrl+Shift+Delete) "
                    "and tick only 'Cached images and files'."],
                   where, sorted(items, key=lambda i: -i[1]), targets=sorted(targets, key=lambda t: -t.size),
                   note=note)


def r_dev(c):
    e, home = c.env, c.env["home"]
    caches = [
        ("pip (Python packages)", os.path.join(e["local"], "pip", "cache"), "pip cache purge"),
        ("npm (JavaScript packages)", os.path.join(e["local"], "npm-cache"), "npm cache clean --force"),
        ("Yarn", os.path.join(e["local"], "Yarn", "Cache"), "yarn cache clean"),
        ("Gradle", os.path.join(home, ".gradle", "caches"), "delete the folder; Gradle rebuilds it"),
        ("NuGet", os.path.join(home, ".nuget", "packages"), "dotnet nuget locals all --clear"),
        ("Conda", os.path.join(home, "anaconda3", "pkgs"), "conda clean --all"),
        ("Conda", os.path.join(home, "miniconda3", "pkgs"), "conda clean --all"),
    ]
    items, where, total, steps = [], [], 0, []
    for label, p, cmd in caches:
        n = c.size(p)
        if n >= 20 * MB:
            items.append((label, n, p, None))
            where.append(p)
            total += n
            steps.append(f"{label}: run  {cmd}")
    return Finding("dev", "Developer tool caches", total, SAFE,
                   "Downloaded package copies kept by coding tools. They download again if a project needs them.",
                   steps or ["Nothing to do."], where, items)


def r_dumps(c):
    e = c.env
    total, where = _sum(c, [os.path.join(e["local"], "CrashDumps"),
                            os.path.join(e["windir"], "Minidump"),
                            os.path.join(e["windir"], "LiveKernelReports"),
                            os.path.join(e["windir"], "MEMORY.DMP")])
    return Finding("dumps", "Crash reports", total, SAFE,
                   "Memory snapshots saved when an app or Windows crashed. Only useful for debugging.",
                   ["Open Settings > System > Storage > Temporary files.",
                    "Tick 'System error memory dump files' (and 'System error minidump files'), then Remove files."],
                   where)


def r_windows_old(c):
    p = os.path.join(c.env["sysdrive"], "Windows.old")
    total, where = _sum(c, [p])
    return Finding("winold", "Previous Windows installation", total, SAFE,
                   "A backup kept after a big Windows upgrade. Removing it means you can't roll back to the old version.",
                   ["Open Settings > System > Storage > Temporary files.",
                    "Tick 'Previous Windows installation(s)', then Remove files."],
                   where)


def r_hibernate(c):
    if not c.on_drive(c.env["sysdrive"]):
        return None
    size = c.r.root_files.get("hiberfil.sys", 0)
    return Finding("hiber", "Hibernation file", size, REVIEW,
                   "Lets your PC hibernate and powers Fast Startup. It is roughly as big as a chunk of your memory.",
                   ["Only if you never use Hibernate: open Command Prompt as administrator and run  powercfg /h off",
                    "Run  powercfg /h on  to bring it back. Startup may be a little slower without it."])


def r_windows_info(c):
    if not c.on_drive(c.env["sysdrive"]):
        return None
    w = c.env["windir"]
    items = []
    for name in ("pagefile.sys", "swapfile.sys"):
        if c.r.root_files.get(name):
            items.append((name + " (virtual memory)", c.r.root_files[name], None, None))
    winsxs = c.size(os.path.join(w, "WinSxS"))
    if winsxs:
        items.append(("WinSxS (Windows components)*", winsxs, None, None))
    win = c.size(w)
    if win:
        items.append(("Windows folder in total*", win, None, None))
    size = sum(s for label, s, _, _ in items if not label.startswith("Windows folder"))
    return Finding("windows", "Windows itself", size, KEEP,
                   "Windows needs these to run. Deleting them by hand can stop your PC from starting.",
                   ["Don't delete these by hand.",
                    "Settings > System > Storage > Temporary files cleans the parts that are safe to remove."],
                   [w], items, kind="info",
                   note="* WinSxS shares files with the rest of Windows (hard links), so its size looks bigger "
                        "than the space it really uses. This scanner counts shared files more than once.")


def _downloads_files(c, max_depth=2):
    dl = c.env["libraries"].get("Downloads")
    if not dl or not c.on_drive(dl):
        return dl, []
    out = []

    def walk(p, depth):
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        attrs = getattr(st, "st_file_attributes", 0)
                        if attrs & 0x400:
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if depth < max_depth:
                                walk(e.path, depth + 1)
                        elif not attrs & 0x441000:   # skip OneDrive online-only files
                            out.append((e.path, st.st_size, st.st_mtime, st.st_atime, depth))
                    except OSError:
                        pass
        except OSError:
            pass
    walk(dl, 0)
    return dl, out


def r_installers(c, files):
    # Uses the download date (last modified), not "last opened": tested on the HP, background
    # tools such as search indexing keep refreshing last-opened dates in Downloads.
    dl, entries = files
    items = []
    for path, size, mt, at, _ in entries:
        if os.path.splitext(path)[1].lower() in INSTALLER_EXT and c.days(mt) > 30:
            items.append((os.path.basename(path), size, path, mt))
            c.claimed.add(os.path.normcase(path))
    items.sort(key=lambda i: -i[1])
    targets = [Target(p, s, mt, "Old installers and archives", REVIEW, f"downloaded {fmt_date(mt)}")
               for _, s, p, mt in items]
    return Finding("installers", f"Old installers and archives in Downloads ({len(items)} files)",
                   sum(i[1] for i in items), REVIEW,
                   "Setup files and .zip downloads from more than a month ago. Once an app is installed, "
                   "it keeps working after its setup file is deleted.",
                   ["Open Downloads and sort by Type.",
                    "Delete setup files (.exe, .msi) for apps you've already installed and archives you've already unzipped.",
                    "Or press Clean up and tick the ones to remove. They go to the Recycle Bin, and Undo puts them back."],
                   [dl] if dl else [], items, targets=targets)


def r_big_downloads(c, files):
    dl, entries = files
    items = []
    for path, size, mt, at, _ in entries:
        p = os.path.normcase(path)
        if size >= 500 * MB and p not in c.claimed:
            items.append((os.path.basename(path), size, path, mt))
            c.claimed.add(p)
    items.sort(key=lambda i: -i[1])
    targets = [Target(p, s, mt, "Big downloads", REVIEW, f"downloaded {fmt_date(mt)}") for _, s, p, mt in items]
    return Finding("bigdownloads", f"Big downloads ({len(items)} files over 500 MB)",
                   sum(i[1] for i in items), REVIEW,
                   "Large files in Downloads, often datasets, videos or installers that were only needed once.",
                   ["Check each one: if you've already used or unzipped it, delete it or move it somewhere permanent.",
                    "Or press Clean up and tick the ones to remove. They go to the Recycle Bin, and Undo puts them back."],
                   [dl] if dl else [], items, targets=targets)


def r_organize(c, files):
    dl, entries = files
    loose = [e for e in entries if e[4] == 0]
    if len(loose) < 20:
        return None
    groups = defaultdict(lambda: [0, 0])
    for path, size, *_ in loose:
        g = groups[file_type(path)]
        g[0] += 1
        g[1] += size
    items = [(f"{name}: {n} files", size, None, None)
             for name, (n, size) in sorted(groups.items(), key=lambda kv: -kv[1][0])]
    return Finding("organize", f"Sort {len(loose)} loose files in Downloads into folders",
                   sum(e[1] for e in loose), REVIEW,
                   "A long flat Downloads folder makes it hard to see what's safe to delete. Grouping by type is the first step.",
                   ["Press Organize these... to preview them sorted into folders by type or month "
                    "and move them in one click, with Undo (free while in beta).",
                    "Or by hand: in Downloads choose View > Group by > Type, then move each group into a folder."],
                   [dl] if dl else [], items, kind="organize")


def r_old_folders(c):
    items = []
    for lib in c.env["libraries"].values():
        if not c.on_drive(lib):
            continue
        base = os.path.normcase(os.path.normpath(lib))
        for key, ds in c.r.dirs.items():
            if os.path.dirname(key) == base and ds.size >= 300 * MB:
                used = c.last_used(ds.newest_mtime, ds.newest_atime)
                if c.days(used) > 365:
                    items.append((os.path.basename(ds.path), ds.size, ds.path, used))
    items.sort(key=lambda i: -i[1])
    verb = "changed"
    return Finding("oldfolders", f"Folders you haven't {verb} in over a year",
                   sum(i[1] for i in items), REVIEW,
                   f"Big folders in Documents, Downloads, Desktop, Pictures, Videos or Music where nothing has been {verb} for a year or more.",
                   ["Open each folder and decide: still needed, move to an external drive or OneDrive, or delete.",
                    "Deleted files go to the Recycle Bin first."],
                   [i[2] for i in items], items)


def _own_file(c, path):
    """In the person's account folder, outside AppData and hidden ".tool" folders (app internals)."""
    home = os.path.normcase(c.env["home"])
    p = os.path.normcase(path)
    return p.startswith(home + "\\") and "\\appdata\\" not in p and "\\." not in p[len(home):]


UNUSED_DAYS = 180
# parts of installed programs (e.g. an app unpacked in your user folder): never offered for deletion
PROGRAM_PARTS = {".dll", ".sys", ".ocx", ".pyd", ".so", ".lib", ".node", ".jar", ".mui", ".cab", ".msp"}
UNUSED_MIN = 100 * MB


def _opened_dates_trustworthy(c, files):
    """Windows' 'last opened' dates are only usable if they look real. On some PCs (tested on the
    HP, 12/5) antivirus or search indexing refreshes them, so files unchanged for years claim to
    have been opened this week. If most old files say 'opened in the last 2 weeks', don't believe it.
    Returns (trustworthy, how many old files, how many of those look freshly 'opened')."""
    if not c.track_access:
        return False, 0, 0
    old = [f for f in files if c.days(f.mtime) > UNUSED_DAYS]
    fresh = [f for f in old if c.days(f.atime) < 14]
    return (len(old) < 5 or len(fresh) <= len(old) // 2), len(old), len(fresh)


def r_unused(c):
    """Large files not opened (or, if the opened dates can't be trusted, not changed) for 6+ months.
    When both dates are used, both must be old, so being wrong only ever means leaving a file out."""
    own = [f for f in c.r.big_files if _own_file(c, f.path)]
    trust, n_old, n_fresh = _opened_dates_trustworthy(c, own)
    items, targets = [], []
    for f in sorted(own, key=lambda f: -f.size):
        p = os.path.normcase(f.path)
        if f.size < UNUSED_MIN or p in c.claimed or os.path.splitext(p)[1] in PROGRAM_PARTS:
            continue
        last = max(f.mtime, f.atime) if trust else f.mtime
        if c.days(last) > UNUSED_DAYS:
            reason = (f"last opened {fmt_date(f.atime)}, last changed {fmt_date(f.mtime)}" if trust
                      else f"last changed {fmt_date(f.mtime)}")
            items.append((os.path.basename(f.path), f.size, f.path, last))
            targets.append(Target(f.path, f.size, f.mtime, "Large files not used in 6+ months", REVIEW, reason))
            c.claimed.add(p)
    if trust:
        title = f"Large files not opened in 6+ months ({len(items)})"
        why = (f"Files over {fmt_size(UNUSED_MIN)} in your own folders that have been neither opened nor "
               "changed for more than 6 months.")
        note = ""
    else:
        title = f"Large files unchanged for 6+ months ({len(items)})"
        why = (f"Files over {fmt_size(UNUSED_MIN)} in your own folders that haven't changed for more than 6 months.")
        note = ("Why 'unchanged' and not 'not opened': " +
                (f"Windows says {n_fresh} of your {n_old} files untouched for 6+ months were 'opened' in the last "
                 "two weeks, which isn't believable. Background tools (antivirus, search indexing) refresh "
                 "those dates, so Storage Scout uses 'last changed' instead."
                 if c.track_access else "this PC doesn't record when files are opened."))
    return Finding("unused", title, sum(i[1] for i in items), REVIEW, why,
                   ["Check each file: keep it, move it to an external drive or OneDrive, or delete it.",
                    "Or press Clean up and tick the ones to remove. They go to the Recycle Bin, and Undo puts them back."],
                   [], items, targets=targets, note=note)


def _keep_score(path):
    """Lower = better copy to keep: outside Downloads, a name without "(1)" or "copy", shorter path."""
    p = os.path.normcase(path)
    name = os.path.basename(p)
    copyish = bool(re.search(r"\(\d+\)|[ _-]copy\b", name))
    return ("\\downloads\\" in p, copyish, len(p))


def r_dupes(c):
    files = [f for f in c.r.big_files if _own_file(c, f.path)]
    c.progress("Checking for duplicate files (comparing contents)...")
    sets = dupes.find(files, lambda i, n: c.progress(f"Checking for duplicate files: group {i} of {n}..."))
    items, targets, wasted, sampled = [], [], 0, 0
    for size, fs, was_sampled in sets:
        fs = sorted(fs, key=lambda f: _keep_score(f.path))
        keep, extra = fs[0], fs[1:]
        wasted += size * len(extra)
        sampled += was_sampled
        kept_where = os.path.basename(os.path.dirname(keep.path)) or "drive"
        items.append((f"{os.path.basename(keep.path)} x{len(fs)}", size * len(extra), keep.path, None))
        for f in extra:
            targets.append(Target(f.path, f.size, f.mtime, "Duplicate files (extra copies)", REVIEW,
                                  f"same contents as {os.path.basename(keep.path)} in {kept_where}, which is kept"))
    items.sort(key=lambda i: -i[1])
    targets.sort(key=lambda t: -t.size)
    note = f"Checked {len(files):,} of your files of 10 MB or more by comparing their contents, not just names."
    if sampled:
        note += (f" {sampled} set(s) of files over 2 GB were compared at 16 places through the file "
                 "instead of being read in full.")
    return Finding("dupes", f"Duplicate files ({len(items)} sets)", wasted, REVIEW,
                   "Files with exactly the same contents in more than one place, even if the names differ. "
                   "Size shown is the space the extra copies use; one copy of each is always kept.",
                   ["Press Clean up to review the extra copies. One copy of each file is never offered for deletion.",
                    "Storage Scout keeps the copy outside Downloads, or the one without '(1)' in its name."],
                   [], items, targets=targets, note=note)


def r_onedrive(c):
    od = c.env.get("onedrive")
    if not od or not c.on_drive(od):
        return None
    size = c.size(od)
    return Finding("onedrive", "OneDrive files stored on this PC", size, SAFE,
                   "These files are also saved in OneDrive online. 'Free up space' removes the copy on this PC but "
                   "keeps the file in OneDrive, where it downloads again when you open it.",
                   ["In File Explorer, right-click your OneDrive folder (or a big subfolder) and choose Free up space.",
                    "You need an internet connection to open those files afterwards.",
                    "Only do this if OneDrive shows your files are synced (green or cloud icons)."],
                   [od], note="Overlaps with other findings if your Desktop, Documents or Downloads are inside OneDrive.")


NOT_APPS = {"common files", "microsoft", "windowsapps", "windows defender", "windows defender advanced threat protection",
            "windows nt", "windows mail", "windows media player", "windows photo viewer", "windows portable devices",
            "windows security", "windows sidebar", "windowspowershell", "internet explorer", "microsoft.net",
            "reference assemblies", "msbuild", "dotnet", "modifiablewindowsapps", "packages", "uninstall information",
            "installshield installation information", "microsoft update health tools", "microsoft visual studio"}


def r_apps(c):
    """Big apps nobody has opened lately. Apps used recently (e.g. for class) are never suggested."""
    candidates = []
    roots = list(c.env["programfiles"]) + [os.path.join(c.env["local"], "Programs")]
    for root in roots:
        if not c.on_drive(root):
            continue
        base = os.path.normcase(os.path.normpath(root))
        store = os.path.normcase(os.path.join(root, "WindowsApps"))
        for key, ds in c.r.dirs.items():
            parent = os.path.dirname(key)
            name = os.path.basename(ds.path)
            if ds.size < 1 * GB:
                continue
            if parent == base and name.lower() not in NOT_APPS:
                candidates.append((name, ds))
            elif parent == store:   # Microsoft Store apps and games: "Publisher.App_1.2.3_x64__id"
                candidates.append((name.split("_")[0] + " (Store app)", ds))
    items, recent = [], []
    for name, ds in candidates:
        used = c.last_touched(ds.newest_mtime, ds.newest_atime)
        (items if c.days(used) > 60 else recent).append((name, ds.size, ds.path, used))
    items.sort(key=lambda i: -i[1])
    note = ""
    if recent:
        recent.sort(key=lambda i: -i[1])
        note = ("Not suggested because you used them in the last 2 months: "
                + ", ".join(f"{n} ({fmt_size(s)})" for n, s, _, _ in recent[:6]))
    return Finding("apps", f"Big apps you haven't opened in 2+ months ({len(items)})",
                   sum(i[1] for i in items[:10]), REVIEW,
                   "Programs over 1 GB with no sign of use for at least two months. Uninstalling apps you no longer "
                   "need is one of the biggest wins, but only through Windows.",
                   ["Open Settings > Apps > Installed apps and sort by Size.",
                    "Uninstall the apps listed here if you don't need them. Never delete an app's folder by hand."],
                   [], items[:10], note=note)


def analyze(result, env=None, progress=None):
    c = Context(result, env, progress)
    dl_files = _downloads_files(c)
    rules = [r_temp, r_update, r_recycle, r_browsers, r_dev, r_dumps, r_windows_old, r_hibernate,
             lambda c: r_installers(c, dl_files), lambda c: r_big_downloads(c, dl_files),
             lambda c: r_organize(c, dl_files),
             r_old_folders, r_unused, r_dupes, r_onedrive, r_apps, r_windows_info]
    findings = []
    for rule in rules:
        try:
            f = rule(c)
        except Exception as exc:          # one broken rule must not stop the report
            f = Finding("error", f"A check failed: {getattr(rule, '__name__', 'rule')}", 0, KEEP,
                        str(exc), [], kind="info")
        if not f:
            continue
        if f.kind == "space" and f.size < MIN_FINDING:
            continue
        findings.append(f)
    space = sorted([f for f in findings if f.kind == "space"], key=lambda f: -f.size)
    other = [f for f in findings if f.kind != "space"]
    return space + other, c


def summary(findings):
    space = [f for f in findings if f.kind == "space"]
    safe = sum(f.size for f in space if f.safety == SAFE)
    review = sum(f.size for f in space if f.safety == REVIEW)
    return {"top3": space[:3], "safe": safe, "review": review}
