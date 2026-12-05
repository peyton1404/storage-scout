# Storage Scout

Find out where your Windows storage went and what's safe to clean up.

![Storage Scout main window](docs/img/main.png)

**Download:** get `StorageScout.zip` from the [latest release](../../releases/latest), unzip it and
double-click `StorageScout.exe` (Windows 10/11, no install, no Python). Found a problem?
[Open an issue](../../issues/new/choose).

Storage Scout scans your drive, ranks what's taking space, and labels each finding
**Safe to clear**, **Review first** or **Leave alone**, with plain steps to fix it.

**Clean up, with Undo.** Press **Clean up...** to see a checklist of what can be deleted:
old Temp items, old installers and big downloads, extra copies of duplicate files (checked by
comparing contents) and large files you haven't used in 6+ months. Nothing is deleted until you
tick items, click **Delete selected**, and answer **Yes**. Everything goes to the Recycle Bin,
and **Undo last clean-up** puts it all back, even after you close the app.

After a clean-up, a summary screen shows what was moved (grouped, with file names), how much
space you'll get back (with a fun comparison, like how many phone photos that is), and anything
left alone and why; after **Done**, a bar keeps the result and an Undo button on screen. After
**Undo**, a read-only check confirms every item is back in place with the same size and contents.

**Storage Scout Plus (optional).** The free app does everything above. Plus adds conveniences:
**Organize** (sort the loose files in Downloads or Desktop into folders by type or by month, with a
preview and an Undo that always works; **free for everyone while in beta**), a **Space over time** chart, a **weekly** check instead of monthly, and a **Clean up now** button on the
reminder that opens Clean up with the safe items ticked (you still say Yes). Press **Get Plus** to
enter a key. Until a store is connected, only test keys work (see `tools/test_keys.txt`).

**Practice run** creates `%USERPROFILE%\Storage Scout practice` with sample files (including
duplicates) so you can try Clean up, the Recycle Bin and Undo without touching your own files.
**Remove practice files**, or closing the app, deletes the folder and any practice files left in
the Recycle Bin.

**Safe by design.** It never touches Windows, Program Files, app data or links, refuses anything
too big for the Recycle Bin (so nothing is ever erased permanently), and skips files that changed
since the scan. It never uploads anything; nothing leaves your PC.

## Run it
1. Download `StorageScout.exe` (Windows 10 or 11). No install and no Python needed.
2. Double-click it. Windows will say **"Windows protected your PC"** because the app isn't
   code-signed. Choose **More info > Run anyway**.
3. Pick a drive and press **Scan**. A full scan takes about 1-3 minutes.
4. Start with the three cards at the top: your biggest storage problems and what to do about each.
5. Press **Clean up...**, tick what you want gone, click **Delete selected...**, then **Yes**.
   Changed your mind? **Undo last clean-up**. Empty the Recycle Bin when you're sure, to free the space.

Tips:
- **Hide file names** is on by default, so you can share your screen safely.
- Right-click the .exe and choose **Run as administrator** to include protected Windows folders.
- **Text report > Save report** gives you the results as a text file.

## For developers
`python run.py` opens the window; `python run.py --text` prints a text report (read-only).
Only `scout/actions.py` changes files (Recycle Bin + Undo, with the safety checks); the clean-up
window is `scout/cleanup_ui.py`; duplicates are confirmed by content in `scout/dupes.py`.
Undo history is kept in `%LOCALAPPDATA%\StorageScout\history.json`.
Build with `tools\build.bat` (needs `pip install pyinstaller pillow`). It makes the app icon
from `tools\logo_source.webp` (`tools\make_icon.py`), builds `dist\StorageScout.exe` with the icon and file details, and zips it
with `How to run.txt` into `dist\StorageScout.zip` for sharing.
Organize moves (with Undo) are in `scout/organize.py`, logged to `organize_log.json`; Plus keys are in
`scout/plus.py` (test keys only until `STORE_URL` is set, see `tools/test_keys.txt`).

## Ideas for later
- **Move big files to an external drive or OneDrive (Plus):** preview, explicit Yes, move log and
  Undo, like Organize. Frees real space without deleting anything.
- **Pricing:** probably a one-time $5-8 instead of $1/month. Check first by asking a few people
  after they try Organize.
- **Business / Team version:** wait until there are personal users. First step: a pack of keys plus a
  report each PC saves to a folder the company owns (no cloud). A full business version would need an
  installer IT can deploy (MSI, Intune or Group Policy), code signing and admin-locked settings.
