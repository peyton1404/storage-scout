"""Clean-up window: pick items, confirm with Yes/No, move them to the Recycle Bin, and Undo.

Flow (CLAUDE.md P3 rules): the person sees exactly which files are affected, nothing happens
until they click Delete and then Yes, everything goes to the Recycle Bin, and Undo is one click.
"""
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from . import actions, funfacts
from .report import show_path
from .rules import SAFE, SAFETY_LABEL, fmt_size

ON, OFF, SOME = "☑", "☐", "▣"     # ☑ ☐ ▣


def _summary_lines(chosen):
    groups = {}
    for t in chosen:
        n, s = groups.get(t.group, (0, 0))
        groups[t.group] = (n + 1, s + t.size)
    return [f"• {g}: {n} item{'s' if n != 1 else ''}, {fmt_size(s)}"
            for g, (n, s) in sorted(groups.items(), key=lambda kv: -kv[1][1])]


class CleanupDialog:
    def __init__(self, app, findings, title="Clean up", practice=False):
        self.app = app
        self.env = app.env
        self.practice = practice
        self.done_callback = lambda act: app.after_cleanup(act, practice_run=practice)
        self.q = queue.Queue()
        # one row per (finding, target); selection is kept per path, so an item listed under two
        # findings (e.g. a duplicate installer) is ticked in both places and deleted once
        self.groups = [(f, list(f.targets)) for f in findings if f.targets]
        self.by_path = {}
        for f, ts in self.groups:
            for t in ts:
                self.by_path.setdefault(os.path.normcase(t.path), t)
        self.selected = {k for k, t in self.by_path.items() if t.selected}

        top = self.top = tk.Toplevel(app.root)
        top.title(f"Storage Scout - {title}")
        top.transient(app.root)
        top.grab_set()
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        w, h = int(sw * 0.62), int(sh * 0.7)
        top.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")
        top.configure(bg="#ffffff")
        self._build()
        self._fill()
        self._refresh_total()

    # ------------------------------------------------------------------ layout
    def _build(self):
        F = "Segoe UI"
        top = self.top
        head = tk.Frame(top, bg="#ffffff")
        head.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(head, text="Choose what to delete", font=(F, 14, "bold"), bg="#ffffff", fg="#16203a").pack(anchor="w")
        tk.Label(head, text="Ticked items go to the Recycle Bin. Nothing is deleted until you click Delete and then Yes, "
                            "and Undo last clean-up puts everything back.",
                 font=(F, 9), bg="#ffffff", fg="#5a6580", justify="left", wraplength=900).pack(anchor="w")
        if self.practice:
            tk.Label(head, text="PRACTICE RUN: only the sample files in your 'Storage Scout practice' folder are "
                                "listed. None of your own files can be selected.",
                     font=(F, 10, "bold"), bg="#e6ecff", fg="#2b4fd8", padx=8, pady=4).pack(anchor="w", pady=(6, 0))
        elif self.app.hide.get():
            tk.Label(head, text="File names are shown in this window so you can see exactly what will be deleted.",
                     font=(F, 9, "italic"), bg="#ffffff", fg="#a9500a").pack(anchor="w", pady=(2, 0))

        body = tk.Frame(top, bg="#ffffff")
        body.pack(fill="both", expand=True, padx=18)
        sb = ttk.Scrollbar(body, orient="vertical")
        self.tree = ttk.Treeview(body, columns=("size", "why"), show="tree headings", yscrollcommand=sb.set,
                                 selectmode="browse")
        sb.configure(command=self.tree.yview)
        self.tree.heading("#0", text="Item  (click to tick or untick)")
        self.tree.heading("size", text="Size")
        self.tree.heading("why", text="Why it's listed / where it is")
        self.tree.column("#0", width=380)
        self.tree.column("size", width=90, anchor="e")
        self.tree.column("why", width=460)
        self.tree.tag_configure("group", font=(F, 10, "bold"))
        self.tree.tag_configure("safe", foreground="#0d7f63")
        self.tree.tag_configure("review", foreground="#a9500a")
        sb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda e: self._toggle(self.tree.focus()))

        foot = tk.Frame(top, bg="#ffffff")
        foot.pack(fill="x", padx=18, pady=12)
        ttk.Button(foot, text="Tick all 'Safe to clear'", command=self._select_safe).pack(side="left")
        ttk.Button(foot, text="Untick all", command=self._clear).pack(side="left", padx=6)
        self.total = tk.Label(foot, text="", font=(F, 10, "bold"), bg="#ffffff", fg="#16203a")
        self.total.pack(side="left", padx=14)
        ttk.Button(foot, text="Cancel", command=self.top.destroy).pack(side="right")
        self.delete_btn = ttk.Button(foot, text="Delete selected...", style="Accent.TButton", command=self._confirm)
        self.delete_btn.pack(side="right", padx=6)
        self.progress = ttk.Progressbar(top, mode="determinate")

    def _fill(self):
        t = self.tree
        self.row_path = {}
        for gi, (f, ts) in enumerate(self.groups):
            g = t.insert("", "end", iid=f"g{gi}", open=len(self.groups) <= 3 or f.safety == SAFE,
                         text="", values=("", ""), tags=("group",))
            for ti, tg in enumerate(ts):
                folder = show_path(os.path.dirname(tg.path), self.env, self.app.hide.get())
                kind = " (folder)" if tg.is_dir else ""
                iid = f"g{gi}t{ti}"
                t.insert(g, "end", iid=iid, text="", values=(fmt_size(tg.size), f"{tg.reason}  ·  {folder}"),
                         tags=(tg.safety,))
                self.row_path[iid] = (os.path.normcase(tg.path), os.path.basename(tg.path) + kind)
        self._redraw()

    def _redraw(self):
        t = self.tree
        for gi, (f, ts) in enumerate(self.groups):
            keys = [os.path.normcase(x.path) for x in ts]
            n = sum(k in self.selected for k in keys)
            mark = ON if n == len(keys) else OFF if n == 0 else SOME
            size = sum(x.size for x in ts)
            t.item(f"g{gi}", text=f"{mark}  {f.title}",
                   values=(fmt_size(size), f"{SAFETY_LABEL[f.safety]}  ·  {n} of {len(keys)} ticked"))
            for ti in range(len(ts)):
                iid = f"g{gi}t{ti}"
                key, name = self.row_path[iid]
                t.item(iid, text=f"{ON if key in self.selected else OFF}  {name}")

    def _refresh_total(self):
        chosen = self.chosen()
        self.total.configure(text=f"Selected: {len(chosen)} item{'s' if len(chosen) != 1 else ''}, "
                                  f"{fmt_size(sum(t.size for t in chosen))}")
        self.delete_btn.configure(state="normal" if chosen else "disabled")

    def chosen(self):
        return [self.by_path[k] for k in self.by_path if k in self.selected]

    # ------------------------------------------------------------------ ticking
    def _click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and self.tree.identify_region(event.x, event.y) != "heading":
            if self.tree.identify_element(event.x, event.y) in ("Treeitem.indicator", "indicator"):
                return           # the expand arrow: let it open/close the group
            self._toggle(iid)

    def _toggle(self, iid):
        if not iid:
            return
        if iid.startswith("g") and "t" not in iid:
            f, ts = self.groups[int(iid[1:])]
            keys = {os.path.normcase(x.path) for x in ts}
            if keys <= self.selected:
                self.selected -= keys
            else:
                self.selected |= keys
        else:
            key = self.row_path[iid][0]
            self.selected ^= {key}
        self._redraw()
        self._refresh_total()

    def _select_safe(self):
        self.selected |= {k for k, t in self.by_path.items() if t.safety == SAFE}
        self._redraw()
        self._refresh_total()

    def _clear(self):
        self.selected.clear()
        self._redraw()
        self._refresh_total()

    # ------------------------------------------------------------------ delete
    def _confirm(self):
        chosen = self.chosen()
        if not chosen:
            return
        total = sum(t.size for t in chosen)
        od = self.env.get("onedrive")
        in_od = [t for t in chosen if od and os.path.normcase(t.path).startswith(os.path.normcase(od) + "\\")]
        msg = (f"Move {len(chosen)} item{'s' if len(chosen) != 1 else ''} ({fmt_size(total)}) to the Recycle Bin?\n\n"
               + "\n".join(_summary_lines(chosen))
               + "\n\nYou can put them back with 'Undo last clean-up' or from the Recycle Bin. "
                 "The space is freed when you empty the Recycle Bin.")
        if in_od:
            msg += (f"\n\nNote: {len(in_od)} of these are in OneDrive, so they'll also be removed from OneDrive "
                    "online (into OneDrive's own recycle bin). Undo brings them back.")
        if not messagebox.askyesno("Move to Recycle Bin?", msg, parent=self.top, icon="warning", default="no"):
            return
        self.delete_btn.configure(state="disabled")
        self.progress.pack(fill="x", padx=18, pady=(0, 10))
        self.progress.configure(maximum=len(chosen), value=0)
        threading.Thread(target=self._work, args=(chosen,), daemon=True).start()
        self.top.after(100, self._poll)

    def _work(self, chosen):
        try:
            act = actions.recycle(chosen, self.env, extra_roots=getattr(self.app, "extra_roots", ()),
                                  progress=lambda i, n, t: self.q.put(("p", i)))
            self.q.put(("done", act))
        except Exception as exc:          # report, never crash half-way silently
            self.q.put(("error", str(exc)))

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "p":
                    self.progress.configure(value=msg[1])
                elif msg[0] == "done":
                    self.top.destroy()
                    self.done_callback(msg[1])
                    return
                elif msg[0] == "error":
                    messagebox.showerror("Clean up stopped", msg[1], parent=self.top)
                    self.top.destroy()
                    return
        except queue.Empty:
            pass
        self.top.after(100, self._poll)


class SummaryWindow:
    """Shown after a clean-up: what was moved, how much space, what was skipped, then Done."""

    def __init__(self, app, act, on_undo, on_done, practice=False):
        F = "Segoe UI"
        self.app, self.act, self.on_undo, self.on_done = app, act, on_undo, on_done
        moved = act.recycled
        skipped = [i for i in act.items if i.status == "skipped"]
        total = sum(i.size for i in moved)
        top = self.top = tk.Toplevel(app.root)
        top.title("Storage Scout - Clean-up summary")
        top.transient(app.root)
        top.grab_set()
        top.configure(bg="#ffffff")
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        w, h = int(sw * 0.5), int(sh * 0.62)
        top.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")
        top.protocol("WM_DELETE_WINDOW", self.done)

        head = tk.Frame(top, bg="#ffffff")
        head.pack(fill="x", padx=20, pady=(16, 4))
        tk.Label(head, text=("Practice clean-up complete" if practice else "Clean-up complete"),
                 font=(F, 14, "bold"), bg="#ffffff", fg="#16203a").pack(anchor="w")
        tk.Label(head, text=fmt_size(total), font=(F, 26, "bold"), bg="#ffffff", fg="#0d7f63").pack(anchor="w")
        tk.Label(head, text=f"moved to the Recycle Bin: {len(moved)} item{'s' if len(moved) != 1 else ''}"
                            + (f", {len(skipped)} left alone" if skipped else ""),
                 font=(F, 10), bg="#ffffff", fg="#5a6580").pack(anchor="w")
        self.facts = funfacts.Cycler(total)
        if moved and self.facts.current():
            fun = tk.Frame(head, bg="#e6ecff")
            fun.pack(anchor="w", fill="x", pady=(10, 0))
            self.fact = tk.Label(fun, text="✨ " + self.facts.current(), font=(F, 10, "bold"), bg="#e6ecff",
                                 fg="#2b4fd8", anchor="w", justify="left", padx=10, pady=6)
            self.fact.pack(side="left", fill="x", expand=True)
            ttk.Button(fun, text="Another fun fact",
                       command=lambda: self.fact.configure(text="✨ " + self.facts.next())
                       ).pack(side="right", padx=6, pady=4)
            fun.bind("<Configure>", lambda e: self.fact.configure(wraplength=max(200, e.width - 190)))

        sb = ttk.Scrollbar(top, orient="vertical")
        t = tk.Text(top, wrap="word", relief="flat", bg="#ffffff", fg="#16203a", font=(F, 10), padx=20, pady=6,
                    yscrollcommand=sb.set, spacing1=1, spacing3=1, height=10)
        sb.configure(command=t.yview)
        t.tag_configure("h", font=(F, 11, "bold"), spacing1=10, spacing3=2)
        t.tag_configure("m", foreground="#5a6580")
        t.tag_configure("warn", foreground="#a9500a")
        groups = {}
        for i, tg in zip(act.items, self._targets(act)):
            if i.status == "recycled":
                groups.setdefault(tg, []).append(i)
        if moved:
            t.insert("end", "What was moved\n", "h")
            for g, items in sorted(groups.items(), key=lambda kv: -sum(i.size for i in kv[1])):
                t.insert("end", f"{g}: {len(items)} item{'s' if len(items) != 1 else ''}, "
                                f"{fmt_size(sum(i.size for i in items))}\n")
                for i in sorted(items, key=lambda i: -i.size)[:12]:
                    t.insert("end", f"    • {os.path.basename(i.original)}   {fmt_size(i.size)}\n", "m")
                if len(items) > 12:
                    t.insert("end", f"    • ...and {len(items) - 12} more\n", "m")
            t.insert("end", "Space\n", "h")
            t.insert("end", f"You'll get {fmt_size(total)} back when you empty the Recycle Bin. Until then the files "
                            "still use space, and Undo can put them all back.\n")
        if skipped:
            t.insert("end", "Left alone\n", "h")
            for i in skipped[:10]:
                t.insert("end", f"• {os.path.basename(i.original)}: {i.note}\n", "warn")
            if len(skipped) > 10:
                t.insert("end", f"• ...and {len(skipped) - 10} more\n", "warn")
        lost = [i for i in moved if not i.recycled]
        if lost:
            t.insert("end", f"\n{len(lost)} item(s) are in the Recycle Bin but Undo couldn't locate them; "
                            "restore those from the Recycle Bin itself.\n", "warn")
        t.configure(state="disabled")

        foot = tk.Frame(top, bg="#ffffff")
        foot.pack(side="bottom", fill="x", padx=20, pady=14)
        sb.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        ttk.Button(foot, text="Done", style="Accent.TButton", command=self.done).pack(side="right")
        if moved:
            ttk.Button(foot, text="Undo this clean-up", command=self.undo).pack(side="left")
            ttk.Button(foot, text="Open Recycle Bin", command=lambda: os.startfile("shell:RecycleBinFolder")
                       ).pack(side="left", padx=6)

    @staticmethod
    def _targets(act):
        return [getattr(i, "group", "") or "Deleted items" for i in act.items]

    def undo(self):
        self.top.grab_release()
        self.top.destroy()
        self.on_undo()

    def done(self):
        self.top.grab_release()
        self.top.destroy()
        self.on_done(self.act)


def result_text(act):
    moved = act.recycled
    skipped = [i for i in act.items if i.status == "skipped"]
    lines = [f"Moved {len(moved)} item{'s' if len(moved) != 1 else ''} ({fmt_size(sum(i.size for i in moved))}) "
             "to the Recycle Bin."]
    if moved:
        lines.append("Empty the Recycle Bin when you're sure, to actually free the space. "
                     "Until then, 'Undo last clean-up' puts everything back.")
    if skipped:
        lines.append(f"\n{len(skipped)} item{'s were' if len(skipped) != 1 else ' was'} left alone:")
        for i in skipped[:8]:
            lines.append(f"• {os.path.basename(i.original)}: {i.note}")
        if len(skipped) > 8:
            lines.append(f"• ...and {len(skipped) - 8} more")
    lost = [i for i in moved if not i.recycled]
    if lost:
        lines.append(f"\n{len(lost)} item(s) are in the Recycle Bin but Undo couldn't locate them; "
                     "restore those from the Recycle Bin itself.")
    return "\n".join(lines)


def undo_last(app):
    act = actions.last_undoable()
    if not act:
        messagebox.showinfo("Undo", "There's no clean-up to undo.", parent=app.root)
        return False
    items = act.recycled
    when = time.strftime("%b %d at %I:%M %p", time.localtime(act.when)).replace(" 0", " ")
    if not messagebox.askyesno(
            "Undo last clean-up?",
            f"Put back {len(items)} item{'s' if len(items) != 1 else ''} ({fmt_size(sum(i.size for i in items))}) "
            f"from your clean-up on {when}?\n\nThey'll be moved out of the Recycle Bin to where they were.",
            parent=app.root):
        return False
    restored, problems = actions.undo(act)
    good, checked, bad = actions.verify(act)      # read-only check that everything really came back
    app.last_check = (good, checked, bad)
    msg = f"Put back {restored} item{'s' if restored != 1 else ''} where they were."
    if checked:
        msg += (f"\n\nChecked: {good} of {checked} {'is' if checked == 1 else 'are'} back in place with the same size and "
                "contents, and no longer in the Recycle Bin." if not bad else
                f"\n\nChecked: {good} of {checked} came back intact. Problems:\n"
                + "\n".join(f"\u2022 {n}: {why}" for n, why in bad[:6]))
    renamed = [i for i in act.items if i.status == "restored" and i.restored_to and i.restored_to != i.original]
    if renamed:
        msg += "\n\n" + "\n".join(f"• {os.path.basename(i.original)}: {i.note}" for i in renamed[:5])
    if problems:
        msg += f"\n\n{len(problems)} couldn't be put back:\n" + "\n".join(
            f"• {os.path.basename(p)}: {why}" for p, why in problems[:6])
    (messagebox.showwarning if problems or bad else messagebox.showinfo)("Undo", msg, parent=app.root)
    return True
