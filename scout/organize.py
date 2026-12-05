"""Organize (Plus): sort the loose files in Downloads or Desktop into folders, by type or by month.

Rules (from CLAUDE.md): show exactly what will move, act only after an explicit Yes, never delete,
and log every move so Undo can put it back. Undo always works, with or without Plus.

  * Only files directly inside the chosen folder move; existing subfolders are never touched.
  * Files move into new subfolders of the same folder (e.g. Downloads\\Documents), so it's a rename:
    instant, and no copy is made.
  * Skipped: downloads still in progress, shortcuts, hidden/system files, links, and anything
    changed in the last 10 minutes.
  * A name that's already taken gets " (2)" added; nothing is ever overwritten.
"""
import json
import os
import stat
import time
import uuid
from dataclasses import asdict, dataclass, field

from .actions import HISTORY_DIR
from .rules import file_type

LOG_FILE = os.path.join(HISTORY_DIR, "organize_log.json")
PLACES = ("Downloads", "Desktop")
SKIP_EXT = {".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp", ".lnk", ".url", ".ini"}
RECENT_SECONDS = 10 * 60
MODES = {"type": "By type (Documents, Images, Installers...)", "month": "By month (2026-11, 2026-12...)"}


@dataclass
class Move:
    src: str
    dst: str
    size: int
    folder: str              # destination subfolder name
    status: str = "planned"  # planned | moved | skipped | back | missing | kept
    note: str = ""


@dataclass
class Job:
    id: str
    when: float
    root: str
    mode: str
    moves: list
    skipped: list = field(default_factory=list)    # (name, reason)
    created: list = field(default_factory=list)    # folders this job made
    undone: bool = False

    @property
    def moved(self):
        return [m for m in self.moves if m.status == "moved"]


def places(env):
    return {name: p for name, p in env["libraries"].items() if name in PLACES}


def _unique(folder, name, taken):
    base, ext = os.path.splitext(name)
    cand, n = name, 2
    while os.path.normcase(os.path.join(folder, cand)) in taken or os.path.lexists(os.path.join(folder, cand)):
        cand = f"{base} ({n}){ext}"
        n += 1
    taken.add(os.path.normcase(os.path.join(folder, cand)))
    return os.path.join(folder, cand)


def plan(root, mode="type", now=None):
    """What Organize would do. Reads only; changes nothing."""
    now = now or time.time()
    moves, skipped, taken = [], [], set()
    try:
        entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
    except OSError as exc:
        return Job(uuid.uuid4().hex, now, root, mode, [], [("(folder)", str(exc))])
    for e in entries:
        try:
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            continue                                     # folders stay where they are
        attrs = getattr(st, "st_file_attributes", 0)
        ext = os.path.splitext(e.name)[1].lower()
        if e.is_symlink() or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            reason = "a link"
        elif attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
            reason = "hidden or system file"
        elif ext in {".lnk", ".url"}:
            reason = "a shortcut"
        elif ext in SKIP_EXT:
            reason = "still downloading or temporary"
        elif now - st.st_mtime < RECENT_SECONDS:
            reason = "changed in the last 10 minutes"
        else:
            reason = ""
        if reason:
            skipped.append((e.name, reason))
            continue
        if mode == "month":
            folder = time.strftime("%Y-%m", time.localtime(st.st_mtime))
        else:
            folder = file_type(e.name)
            folder = "Other files" if folder == "Other" else folder
        dst = _unique(os.path.join(root, folder), e.name, taken)
        moves.append(Move(e.path, dst, st.st_size, folder))
    return Job(uuid.uuid4().hex, now, root, mode, moves, skipped)


def run(job, progress=None):
    """Move the files in a planned job. Logs as it goes, so Undo works even if it stops halfway."""
    job.when = time.time()
    for i, m in enumerate(job.moves):
        if progress:
            progress(i, len(job.moves))
        try:
            if not os.path.isfile(m.src) or os.path.getsize(m.src) != m.size:
                m.status, m.note = "skipped", "it changed or was moved since the preview"
                continue
            folder = os.path.dirname(m.dst)
            if not os.path.isdir(folder):
                os.makedirs(folder)
                job.created.append(folder)
            if os.path.lexists(m.dst):                   # appeared since the preview: pick a new name
                m.dst = _unique(folder, os.path.basename(m.src), set())
            os.rename(m.src, m.dst)                      # rename never overwrites on Windows
            m.status = "moved"
        except OSError as exc:
            m.status, m.note = "skipped", (exc.strerror or str(exc))
        if i % 25 == 0:
            _save(job)
    _save(job)
    return job


def undo(job):
    """Put every moved file back. Returns (back, problems) where problems is a list of (name, why)."""
    back, problems = 0, []
    for m in reversed(job.moves):
        if m.status != "moved":
            continue
        name = os.path.basename(m.src)
        if not os.path.exists(m.dst):
            m.status, m.note = "missing", "it was moved or deleted after organizing"
            problems.append((name, m.note))
            continue
        target = m.src
        if os.path.lexists(target):                      # something new took the old name
            target = _unique(os.path.dirname(m.src), name, set())
            m.note = f"put back as {os.path.basename(target)} (the old name was taken)"
        try:
            os.rename(m.dst, target)
            m.status = "back"
            if target != m.src:
                m.src = target
            back += 1
        except OSError as exc:
            m.status, m.note = "kept", exc.strerror or str(exc)
            problems.append((name, m.note))
    for folder in sorted(job.created, key=len, reverse=True):
        try:
            os.rmdir(folder)                             # only if empty; never removes anything else
        except OSError:
            pass
    job.undone = True
    _save(job)
    return back, problems


def verify(job):
    """Read-only check after Undo: is each file back where it was, same size?"""
    good, bad = 0, []
    for m in job.moves:
        if m.status != "back":
            continue
        if os.path.isfile(m.src) and os.path.getsize(m.src) == m.size and not os.path.exists(m.dst):
            good += 1
        else:
            bad.append(os.path.basename(m.src))
    return good, bad


# ----------------------------------------------------------------- log
def load():
    try:
        with open(LOG_FILE, encoding="utf-8") as fh:
            raw = json.load(fh)
        return [Job(j["id"], j["when"], j["root"], j["mode"], [Move(**m) for m in j["moves"]],
                    [tuple(s) for s in j.get("skipped", [])], j.get("created", []), j.get("undone", False))
                for j in raw]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _save(job):
    jobs = [j for j in load() if j.id != job.id] + [job]
    os.makedirs(HISTORY_DIR, exist_ok=True)
    tmp = LOG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump([asdict(j) for j in jobs[-20:]], fh, indent=1)
    os.replace(tmp, LOG_FILE)


def last_undoable():
    for j in reversed(load()):
        if not j.undone and j.moved:
            return j
    return None
