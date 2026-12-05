"""Finds real duplicate files by comparing contents (read-only).

Same size is only a hint. Files of equal size are first compared by a quick fingerprint
(start, middle and end of the file); only files that still match are read in full and hashed.
Files over FULL_HASH_LIMIT are compared by 16 samples spread through the file instead of being
read completely (reading two 15 GB files would take minutes); those sets are marked "sampled".
"""
import ctypes
import hashlib
import msvcrt
import os
from collections import defaultdict
from ctypes import wintypes

CHUNK = 1024 * 1024
FULL_HASH_LIMIT = 2 * 1024**3


class _FILETIME(ctypes.Structure):
    _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]


def _open_quietly(path):
    """Open for reading without changing the file's 'last opened' date.
    Windows skips the update for a handle if SetFileTime is given 0xFFFFFFFF for the access time.
    Falls back to a normal open if that isn't allowed."""
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateFileW.restype = wintypes.HANDLE
        GENERIC_READ, FILE_WRITE_ATTRIBUTES = 0x80000000, 0x100
        h = k32.CreateFileW(path, GENERIC_READ | FILE_WRITE_ATTRIBUTES, 0x7, None, 3, 0x80, None)
        if h and h != wintypes.HANDLE(-1).value:
            keep = _FILETIME(0xFFFFFFFF, 0xFFFFFFFF)
            k32.SetFileTime(wintypes.HANDLE(h), None, ctypes.byref(keep), None)
            return os.fdopen(msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY), "rb")
    except Exception:
        pass
    return open(path, "rb")


def _read_at(fh, offset, n):
    fh.seek(offset)
    return fh.read(n)


def _quick(path, size):
    h = hashlib.blake2b(digest_size=16)
    with _open_quietly(path) as fh:
        for off in (0, max(0, size // 2 - 32768), max(0, size - 65536)):
            h.update(_read_at(fh, off, 65536))
    return h.digest()


def _full(path, size):
    h = hashlib.blake2b(digest_size=32)
    with _open_quietly(path) as fh:
        if size <= FULL_HASH_LIMIT:
            for block in iter(lambda: fh.read(CHUNK), b""):
                h.update(block)
        else:
            for i in range(16):
                h.update(_read_at(fh, (size - CHUNK) * i // 15, CHUNK))
    return h.digest()


def find(files, progress=None):
    """files: FileInfo list. Returns [(size, [FileInfo, ...], sampled)] for each set of identical files."""
    by_size = defaultdict(list)
    for f in files:
        by_size[f.size].append(f)
    candidates = [g for g in by_size.values() if len(g) > 1]
    done, sets = 0, []
    for group in candidates:
        size = group[0].size
        for stage in (_quick, _full):
            buckets = defaultdict(list)
            for f in group:
                try:
                    buckets[stage(f.path, size)].append(f)
                except OSError:      # in use or unreadable: leave it out rather than guess
                    pass
            group = [f for b in buckets.values() if len(b) > 1 for f in b]
            if stage is _full:
                sets.extend((size, b, size > FULL_HASH_LIMIT) for b in buckets.values() if len(b) > 1)
            if not group:
                break
        done += 1
        if progress:
            progress(done, len(candidates))
    return sets
