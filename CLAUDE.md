# P3: Storage Scout

## What I am building
A Windows storage management tool that scans a PC's drive, groups what it finds by type and age,
scores each finding for deletion safety, and gives plain-language recommendations ranked by how
much space they would free.

## Who it is for
Me first: I regularly run low on storage on my HP without knowing where it went or what is safe to
remove. Second: classmates, who should be able to run it as a single .exe with no setup.

## What "done" looks like (charter success test, due 12/5)
On my HP I can open the app, run a live scan, and it correctly identifies my three largest storage
problems with a specific recommended action for each, without me digging through folders myself.

## What gets cut first
1. Mac version. 2. Visual dashboard (fall back to text output, `python run.py --text`).

## Ground rules for the code
- The scanner is READ-ONLY. It never deletes, moves or renames anything. (Teach-back version.)
- Later (P3): any action must show exactly what it affects, need an explicit Approve click, send
  deletions to the Recycle Bin (never permanent), and log moves so they can be undone.
- Never suggest touching Windows system folders (Windows, WinSxS, Program Files, pagefile).
- Privacy: by default the window hides file names and the user's account name, so the screen can
  be shared in class. Never send scan results anywhere; everything stays on the PC.
- Be honest in the UI about what could not be measured (folders that need admin, OneDrive
  online-only files, hard links in WinSxS that make sizes look bigger than they are).

## Checkpoints (verify each before moving on)
1. Scanner totals roughly match Windows' own "used space" for the drive.
2. Known-location rules (Temp, browser caches, Recycle Bin, Windows Update) find real folders.
3. Top 3 recommendations on my HP are correct and each has a specific action.
4. The .exe runs on a PC that does not have Python installed.
5. (P3) Approve -> Recycle Bin / sort into folders -> Undo.

## Facts checked on my HP (11/19)
- Python 3.11.9 with tkinter 8.6.
- `fsutil behavior query disablelastaccess` = 2 (System Managed, last-access updates ENABLED),
  registry NtfsDisableLastAccessUpdate = 0x80000002. So "last opened" dates are usable here,
  but NTFS updates them lazily (can lag by up to about an hour).
