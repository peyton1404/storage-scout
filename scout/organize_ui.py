"""Organize window: preview -> Yes (free in beta, Plus later) -> move into folders -> Undo with a check."""
import os
import threading
import tkinter as tk
from collections import defaultdict
from tkinter import messagebox, ttk

from . import organize, plus
from .report import show_path
from .rules import fmt_size

INK, MUTED, SURFACE, GREEN, AMBER = "#16203a", "#5a6580", "#ffffff", "#0d7f63", "#a9500a"
FONT = "Segoe UI"


def _label(name, hide):
    if not hide:
        return name
    ext = os.path.splitext(name)[1].lower() or "no extension"
    return f"A {ext} file"


class OrganizeWindow:
    def __init__(self, app):
        self.app, self.env = app, app.env
        self.places = organize.places(self.env)
        top = self.top = tk.Toplevel(app.root)
        beta = plus.in_beta("organize")
        top.title("Organize into folders" + (" (beta)" if beta else ""))
        top.configure(bg=SURFACE)
        top.transient(app.root)
        sw, sh = app.root.winfo_screenwidth(), app.root.winfo_screenheight()
        top.geometry(f"{int(sw * 0.5)}x{int(sh * 0.66)}+{int(sw * 0.25)}+{int(sh * 0.12)}")
        k = app.root.winfo_fpixels("1i") / 96
        f = tk.Frame(top, bg=SURFACE, padx=18, pady=14)
        f.pack(fill="both", expand=True)
        head = tk.Frame(f, bg=SURFACE)
        head.pack(anchor="w")
        tk.Label(head, text="Organize into folders", font=(FONT, 15, "bold"), fg=INK, bg=SURFACE).pack(side="left")
        if beta:
            tk.Label(head, text=" BETA ", font=(FONT, 9, "bold"), fg="#2b4fd8", bg="#e6ecff").pack(
                side="left", padx=10)
        tk.Label(f, text="Sorts the loose files in a folder into new subfolders. Nothing is deleted, existing "
                         "folders aren't touched, and Undo puts every file back."
                         + (" Free for everyone while it's in beta; it will become part of Plus later "
                            "(Undo always stays free)." if beta else ""),
                 font=(FONT, 10), fg=MUTED, bg=SURFACE, wraplength=int(620 * k), justify="left").pack(anchor="w")

        opts = tk.Frame(f, bg=SURFACE)
        opts.pack(fill="x", pady=(10, 4))
        tk.Label(opts, text="Folder", font=(FONT, 10), fg=INK, bg=SURFACE).pack(side="left")
        self.place = ttk.Combobox(opts, values=list(self.places), state="readonly", width=12, font=(FONT, 10))
        self.place.set("Downloads" if "Downloads" in self.places else (list(self.places) or [""])[0])
        self.place.pack(side="left", padx=(6, 16))
        self.place.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.mode = tk.StringVar(value="type")
        for key, text in organize.MODES.items():
            ttk.Radiobutton(opts, text=text, value=key, variable=self.mode, command=self.refresh).pack(
                side="left", padx=(0, 12))

        self.headline = tk.Label(f, text="", font=(FONT, 11, "bold"), fg=INK, bg=SURFACE, anchor="w")
        self.headline.pack(fill="x", pady=(8, 2))
        box = tk.Frame(f, bg=SURFACE)
        box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(box, columns=("size",), show="tree headings")
        self.tree.heading("#0", text="New folder / file")
        self.tree.heading("size", text="Size")
        self.tree.column("size", width=int(110 * k), anchor="e", stretch=False)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.note = tk.Label(f, text="", font=(FONT, 9), fg=MUTED, bg=SURFACE, anchor="w", justify="left",
                             wraplength=int(620 * k))
        self.note.pack(fill="x", pady=(6, 0))
        self.progress = ttk.Progressbar(f, mode="determinate")

        foot = tk.Frame(f, bg=SURFACE)
        foot.pack(fill="x", pady=(10, 0))
        self.undo_btn = ttk.Button(foot, text="Undo last organize", command=self.undo)
        self.undo_btn.pack(side="left")
        ttk.Button(foot, text="Close", command=top.destroy).pack(side="right")
        self.go_btn = ttk.Button(foot, text="", style="Accent.TButton", command=self.go)
        self.go_btn.pack(side="right", padx=(0, 8))
        self.job = None
        self.refresh()

    # ---------------------------------------------------------------- preview
    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        root = self.places.get(self.place.get())
        hide = self.app.hide.get()
        self.job = organize.plan(root, self.mode.get()) if root else None
        moves = self.job.moves if self.job else []
        groups = defaultdict(list)
        for m in moves:
            groups[m.folder].append(m)
        for folder, ms in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            exists = os.path.isdir(os.path.join(root, folder))
            node = self.tree.insert("", "end", text=f"{folder}  ({len(ms)} file{'s' if len(ms) != 1 else ''}"
                                                    f"{', folder already exists' if exists else ', new folder'})",
                                    values=(fmt_size(sum(m.size for m in ms)),))
            for m in sorted(ms, key=lambda m: -m.size)[:200]:
                renamed = os.path.basename(m.dst) != os.path.basename(m.src)
                text = _label(os.path.basename(m.src), hide) + (
                    f"  (saved as {os.path.basename(m.dst)}: name taken)" if renamed and not hide else "")
                self.tree.insert(node, "end", text=text, values=(fmt_size(m.size),))
        where = show_path(root, self.env, hide) if root else "-"
        self.headline.configure(
            text=(f"{len(moves)} loose file{'s' if len(moves) != 1 else ''} in {where} would move into "
                  f"{len(groups)} folder{'s' if len(groups) != 1 else ''}" if moves else
                  f"Nothing to organize in {where}: no loose files."))
        skipped = self.job.skipped if self.job else []
        reasons = defaultdict(int)
        for _, why in skipped:
            reasons[why] += 1
        self.note.configure(text=("Left where they are: " + "; ".join(f"{n} {why}" for why, n in reasons.items())
                                  + ". " if skipped else "") +
                            ("File names are hidden (untick 'Hide file names' to see them)." if hide else ""))
        ok = plus.allows("organize")
        self.go_btn.configure(text=(f"Organize {len(moves)} files..." if ok else "Organize (Plus)..."),
                              state="normal" if moves else "disabled")
        self.undo_btn.configure(state="normal" if organize.last_undoable() else "disabled")

    # ---------------------------------------------------------------- do it
    def go(self):
        if not plus.allows("organize"):
            self.app.open_plus()
            return
        job = self.job
        if not job or not job.moves:
            return
        folders = sorted({m.folder for m in job.moves})
        where = show_path(job.root, self.env, self.app.hide.get())
        shown = ", ".join(folders[:6]) + (f" and {len(folders) - 6} more" if len(folders) > 6 else "")
        if not messagebox.askyesno(
                "Organize into folders",
                f"Move {len(job.moves)} files ({fmt_size(sum(m.size for m in job.moves))}) into these folders "
                f"inside {where}?\n\n{shown}\n\nNothing is deleted. Existing folders and their contents aren't "
                "touched. Undo last organize puts every file back.\n\nGo ahead?", parent=self.top):
            return
        self.go_btn.configure(state="disabled")
        self.undo_btn.configure(state="disabled")
        self.progress.configure(maximum=max(1, len(job.moves)), value=0)
        self.progress.pack(fill="x", pady=(6, 0), before=self.note)
        done = {}

        def work():
            done["job"] = organize.run(job, progress=lambda i, n: done.__setitem__("i", i))

        def poll():
            self.progress.configure(value=done.get("i", 0))
            if "job" not in done:
                self.top.after(100, poll)
                return
            self.progress.pack_forget()
            j = done["job"]
            skipped = [m for m in j.moves if m.status == "skipped"]
            msg = f"Moved {len(j.moved)} files into folders."
            if skipped:
                msg += f" {len(skipped)} left where they were (they changed since the preview, or were in use)."
            self.app.status.configure(text=msg + " Undo last organize puts them back.")
            messagebox.showinfo("Organize into folders", msg + "\n\nChanged your mind? Press Undo last organize.",
                                parent=self.top)
            self.refresh()

        threading.Thread(target=work, daemon=True).start()
        poll()

    def undo(self):
        undo_last(self.app, parent=self.top)
        self.refresh()


def undo_last(app, parent=None):
    """Undo the most recent organize (free, with or without Plus), then check the files are back."""
    job = organize.last_undoable()
    if not job:
        return False
    where = show_path(job.root, app.env, app.hide.get())
    if not messagebox.askyesno("Undo organize", f"Move {len(job.moved)} files back to where they were in {where}, "
                               "and remove the folders Organize made (only if they're empty)?",
                               parent=parent or app.root):
        return False
    back, problems = organize.undo(job)
    good, bad = organize.verify(job)
    text = f"Undo checked: {good} of {back} files back in place, same size."
    if problems:
        text += f"\n\n{len(problems)} couldn't be put back:\n" + "\n".join(
            f"  {_label(n, app.hide.get())}: {why}" for n, why in problems[:10])
    messagebox.showinfo("Undo organize", text, parent=parent or app.root)
    app.status.configure(text=text.split("\n")[0])
    return True
