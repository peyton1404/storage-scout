"""Practice run: try Clean up, the Recycle Bin and Undo on sample files, with no lasting changes.

Creates %USERPROFILE%\\Storage Scout practice\\ with a handful of sample files (random bytes, about
40 MB), runs the real duplicate check and the real delete/undo code on them, and can remove
everything afterwards: the folder, and any practice items still sitting in the Recycle Bin.
Only paths inside that folder (marked with a marker file) are ever removed by this module.
"""
import os
import shutil
import time

from . import actions, dupes
from .actions import Target
from .rules import REVIEW, Finding, fmt_date
from .scan import FileInfo

MARKER = ".storagescout-practice"
MB = 1024 * 1024


def folder(env):
    return os.path.join(env["home"], "Storage Scout practice")


def exists(env):
    return os.path.isfile(os.path.join(folder(env), MARKER))


def _write(path, data, when=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    if when:
        os.utime(path, (when, when))


def create(env):
    """Make fresh sample files. Returns the practice folder."""
    remove(env)
    root = folder(env)
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, MARKER), "w", encoding="utf-8") as fh:
        fh.write("Sample files made by Storage Scout's Practice run. Safe to delete.\n")
    video, notes = os.urandom(8 * MB), os.urandom(3 * MB)
    old = time.mktime((2024, 3, 12, 12, 0, 0, 0, 0, -1))
    older = time.mktime((2025, 1, 20, 12, 0, 0, 0, 0, -1))
    _write(os.path.join(root, "Videos", "Holiday video.mp4"), video)
    _write(os.path.join(root, "Downloads", "Holiday video (1).mp4"), video)       # exact copy
    _write(os.path.join(root, "Documents", "Class notes.pdf"), notes)
    _write(os.path.join(root, "Documents", "Class notes - Copy.pdf"), notes)     # exact copy
    _write(os.path.join(root, "Documents", "Class notes v2.pdf"), notes[:-1] + b"!")  # same size, different
    _write(os.path.join(root, "Downloads", "Old app setup.exe"), os.urandom(6 * MB), old)
    _write(os.path.join(root, "Downloads", "Big old dataset.zip"), os.urandom(12 * MB), older)
    _write(os.path.join(root, "Documents", "KEEP ME - never listed.docx"), os.urandom(1 * MB))
    return root


def findings(env):
    """Practice findings built by the same checks the real scan uses."""
    root = folder(env)
    infos = []
    for dirpath, _, names in os.walk(root):
        for n in names:
            if n == MARKER:
                continue
            p = os.path.join(dirpath, n)
            st = os.stat(p)
            infos.append(FileInfo(p, st.st_size, st.st_mtime, st.st_atime))
    out = []
    # duplicates: the real content check (the "v2" file has the same size but different contents)
    t_dupes = []
    for size, fs, _ in dupes.find(infos):
        fs = sorted(fs, key=lambda f: ("\\downloads\\" in f.path.lower(), "(1)" in f.path or "copy" in f.path.lower()))
        keep = fs[0]
        for f in fs[1:]:
            t_dupes.append(Target(f.path, f.size, f.mtime, "Practice: duplicate files (extra copies)", REVIEW,
                                  f"same contents as {os.path.basename(keep.path)}, which is kept"))
    if t_dupes:
        out.append(Finding("p_dupes", "Practice: duplicate files (extra copies)", sum(t.size for t in t_dupes),
                           REVIEW, "", [], targets=t_dupes))
    for key, title, name in (("p_inst", "Practice: old installers", "Old app setup.exe"),
                             ("p_old", "Practice: large files unchanged for 6+ months", "Big old dataset.zip")):
        f = next((i for i in infos if os.path.basename(i.path) == name), None)
        if f:
            t = Target(f.path, f.size, f.mtime, title, REVIEW, f"last changed {fmt_date(f.mtime)}")
            out.append(Finding(key, title, f.size, REVIEW, "", [], targets=[t]))
    return out


def _inside(path, root):
    return os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(root) + "\\")


def remove(env):
    """Delete the practice folder and any practice items left in the Recycle Bin.
    These are Storage Scout's own sample files, so they're removed for good (not recycled).
    Returns how many items were removed from the Recycle Bin."""
    root = folder(env)
    purged = 0
    history = actions.load_history()
    keep = []
    for a in history:
        practice_items = [i for i in a.items if _inside(i.original, root)]
        for i in practice_items:
            if i.status == "recycled":
                rpath = i.recycled if i.recycled and os.path.exists(i.recycled) else \
                    actions._find_in_bin(i.original, a.when)
                if rpath and os.path.basename(rpath).upper().startswith("$R"):
                    ipath = os.path.join(os.path.dirname(rpath), "$I" + os.path.basename(rpath)[2:])
                    try:
                        shutil.rmtree(rpath) if os.path.isdir(rpath) else os.remove(rpath)
                        purged += 1
                    except OSError:
                        pass
                    try:
                        os.remove(ipath)
                    except OSError:
                        pass
        if len(practice_items) < len(a.items):     # a real clean-up: keep it in the history
            keep.append(a)
    if len(keep) != len(history):
        actions.replace_history(keep)
    if os.path.isfile(os.path.join(root, MARKER)):  # only a folder we made ourselves
        shutil.rmtree(root, ignore_errors=True)
    return purged
