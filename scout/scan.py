"""Read-only drive scanner.

Walks a drive with os.scandir, never opens or changes files, and collects:
- per-folder totals (size, file count, newest modified / accessed time) for folders >= MIN_DIR_SIZE
- the largest files, and every file >= DUP_MIN_SIZE (for duplicate and unused-file checks)
- sizes of files sitting directly in the drive root (hiberfil.sys, pagefile.sys, ...)
- OneDrive "online-only" placeholder files, which take no disk space and are counted separately
"""
import heapq
import os
import shutil
import time
from dataclasses import dataclass, field

# Windows file attribute flags (from winnt.h)
ATTR_REPARSE_POINT = 0x400        # symlinks / junctions: skipped so nothing is counted twice
ATTR_OFFLINE = 0x1000
ATTR_RECALL_ON_OPEN = 0x40000
ATTR_RECALL_ON_DATA_ACCESS = 0x400000  # OneDrive online-only files
CLOUD_MASK = ATTR_OFFLINE | ATTR_RECALL_ON_OPEN | ATTR_RECALL_ON_DATA_ACCESS

MIN_DIR_SIZE = 5 * 1024**2        # remember folders of 5 MB or more
DUP_MIN_SIZE = 10 * 1024**2       # files of 10 MB or more are checked for duplicates
TOP_FILES = 300


@dataclass
class DirStat:
    path: str
    size: int = 0
    files: int = 0
    newest_mtime: float = 0.0
    newest_atime: float = 0.0


@dataclass
class FileInfo:
    path: str
    size: int
    mtime: float
    atime: float


@dataclass
class ScanResult:
    root: str
    dirs: dict = field(default_factory=dict)        # lowercased path -> DirStat
    largest: list = field(default_factory=list)     # FileInfo, biggest first
    big_files: list = field(default_factory=list)   # FileInfo >= DUP_MIN_SIZE
    root_files: dict = field(default_factory=dict)  # lowercased name -> size
    total_files: int = 0
    total_size: int = 0
    cloud_files: int = 0
    cloud_size: int = 0
    unreadable: int = 0
    seconds: float = 0.0
    cancelled: bool = False
    disk_total: int = 0
    disk_used: int = 0
    disk_free: int = 0

    def get(self, path):
        return self.dirs.get(os.path.normcase(os.path.normpath(path)))


class Scanner:
    def __init__(self, root, progress=None):
        self.root = root if root.endswith(os.sep) else root + os.sep
        self.progress = progress
        self.cancel = False
        self._heap = []
        self._last_report = 0.0

    def run(self):
        start = time.time()
        r = ScanResult(root=self.root)
        try:
            u = shutil.disk_usage(self.root)
            r.disk_total, r.disk_used, r.disk_free = u.total, u.used, u.free
        except OSError:
            pass
        self.r = r
        top = self._walk(self.root, is_root=True)
        r.total_size = top.size
        r.largest = [f for _, _, f in sorted(self._heap, key=lambda t: t[0], reverse=True)]
        r.seconds = time.time() - start
        r.cancelled = self.cancel
        self._report(force=True, current="")
        return r

    def _report(self, force=False, current=""):
        if not self.progress:
            return
        now = time.time()
        if force or now - self._last_report > 0.15:
            self._last_report = now
            self.progress(self.r.total_files, self._running_size, current)

    _running_size = 0

    def _walk(self, path, is_root=False):
        st = DirStat(path)
        r = self.r
        try:
            it = os.scandir(path)
        except OSError:
            r.unreadable += 1
            return st
        with it:
            for e in it:
                if self.cancel:
                    break
                try:
                    s = e.stat(follow_symlinks=False)
                    attrs = getattr(s, "st_file_attributes", 0)
                    if attrs & ATTR_REPARSE_POINT:
                        continue
                    if e.is_dir(follow_symlinks=False):
                        child = self._walk(e.path)
                        st.size += child.size
                        st.files += child.files
                        st.newest_mtime = max(st.newest_mtime, child.newest_mtime)
                        st.newest_atime = max(st.newest_atime, child.newest_atime)
                        continue
                    size = s.st_size
                    if attrs & CLOUD_MASK:
                        r.cloud_files += 1
                        r.cloud_size += size
                        continue
                    r.total_files += 1
                    self._running_size += size
                    st.size += size
                    st.files += 1
                    st.newest_mtime = max(st.newest_mtime, s.st_mtime)
                    st.newest_atime = max(st.newest_atime, s.st_atime)
                    if is_root:
                        r.root_files[e.name.lower()] = size
                    if (size >= DUP_MIN_SIZE or len(self._heap) < TOP_FILES
                            or size > self._heap[0][0]):
                        fi = FileInfo(e.path, size, s.st_mtime, s.st_atime)
                        if size >= DUP_MIN_SIZE:
                            r.big_files.append(fi)
                        item = (size, id(fi), fi)
                        if len(self._heap) < TOP_FILES:
                            heapq.heappush(self._heap, item)
                        elif size > self._heap[0][0]:
                            heapq.heapreplace(self._heap, item)
                    if r.total_files % 2000 == 0:
                        self._report(current=path)
                except OSError:
                    r.unreadable += 1
        if st.size >= MIN_DIR_SIZE or is_root:
            r.dirs[os.path.normcase(os.path.normpath(path))] = st
        return st
