"""Fun comparisons for the space a clean-up frees, e.g. "enough room for about 8,600 phone photos".

Sizes are typical averages, shown next to each fact ("at about 3.5 MB each") so the comparison is
honest about being an estimate. Facts that would come out under 2 (e.g. games for 50 MB) are skipped.
"""
import random

MB = 1024 * 1024
GB = 1024 * MB

# (bytes per thing, sentence with {n}, the assumption shown in brackets)
FACTS = [
    (3.5 * MB, "That's enough room for about {n} phone photos.", "at about 3.5 MB each"),
    (4 * MB, "That's about {n} songs you could download.", "at about 4 MB per song"),
    (4.5 * GB, "That's enough for about {n} HD movies.", "at about 4.5 GB per 2-hour film"),
    (400 * MB, "That's about {n} minutes of 4K video from a phone.", "at about 400 MB per minute"),
    (100 * GB, "That's room for about {n} big video games.", "at about 100 GB per game"),
    (2.5 * MB, "That's a library of about {n} e-books.", "at about 2.5 MB per book"),
    (25 * MB, "That's about {n} PowerPoint decks with photos.", "at about 25 MB per deck"),
    (1.44 * MB, "In 1990s floppy disks that's about {n} disks, a stack {h} tall.",
     "1.44 MB and 3.3 mm per disk"),
    (3 * 1024, "That's about {n} pages of plain text.", "at about 3 KB per page"),
]


def _round(n):
    """Friendly rounding: 7 -> 7, 86 -> 86, 8,637 -> 8,600, 123,456 -> 120,000."""
    if n < 100:
        return f"{int(n):,}"
    digits = len(str(int(n))) - 2
    return f"{int(round(n, -digits)):,}"


def _height(disks):
    m = disks * 0.0033
    return f"{m * 100:.0f} cm" if m < 1 else f"{m:,.0f} m" if m < 1000 else f"{m / 1000:,.1f} km"


def facts_for(size):
    """All facts that make sense for this many bytes, best first (the ones with mid-sized counts)."""
    out = []
    for per, text, note in FACTS:
        n = size / per
        if n < 2:          # "about 1 movies" reads badly; use the other facts instead
            continue
        line = text.format(n=_round(n), h=_height(n))
        out.append((abs(len(str(int(n))) - 3), f"{line}  ({note})"))   # counts in the hundreds read best
    out.sort(key=lambda x: x[0])
    return [line for _, line in out]


class Cycler:
    """Hands out the facts one by one, starting with a random one of the best few."""

    def __init__(self, size):
        self.lines = facts_for(size)
        self.i = random.randrange(min(3, len(self.lines))) if self.lines else 0

    def current(self):
        return self.lines[self.i] if self.lines else ""

    def next(self):
        if self.lines:
            self.i = (self.i + 1) % len(self.lines)
        return self.current()
