"""Storage Scout window (tkinter). Scanning is read-only; files change only through Clean up
(Recycle Bin, after an explicit Yes) and Undo, both in cleanup_ui.py / actions.py."""
import os
import queue
import time
import string
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import actions, cleanup_ui, monthly, organize_ui, plus, plus_ui, practice, winpaths
from .report import show_item, show_path, text_report
from .rules import KEEP, REVIEW, SAFE, analyze, fmt_date, fmt_size, summary
from .scan import Scanner

INK, MUTED, LINE, PAPER, SURFACE, ACCENT = "#16203a", "#5a6580", "#dde2ee", "#f5f7fb", "#ffffff", "#2b4fd8"
PILL = {SAFE: ("#dff4ec", "#0d7f63"), REVIEW: ("#fbeadb", "#a9500a"), KEEP: ("#eceef3", "#5a6580"),
        "organize": ("#e6ecff", "#2b4fd8")}
FONT = "Segoe UI"
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")   # bundled into the .exe too


TIPS = [
    ("Before you clean", [
        ("Empty the Recycle Bin afterwards.",
         "Deleted files still take up space until the Recycle Bin is emptied. Storage Scout's advice sends "
         "files there first on purpose, so you can change your mind."),
        ("Some space grows back.",
         "Browser caches and temporary files refill as you use your PC. Clearing them is fine, but old downloads "
         "and apps you don't use are the lasting wins."),
        ("On a laptop, think before turning off hibernation.",
         "Without it, a laptop that runs out of battery while asleep loses unsaved work."),
        ("Uninstall apps through Settings > Apps.",
         "Never delete a program's folder by hand: it leaves the app half-installed."),
        ("Changed your mind? Press Undo last clean-up.",
         "It moves the items back out of the Recycle Bin to where they were, even after you close Storage "
         "Scout. It can't bring back anything once the Recycle Bin has been emptied."),
    ]),
    ("Reading the results", [
        ("The total won't match Windows exactly.",
         "Some protected Windows folders need administrator rights. Right-click Storage Scout and choose "
         "Run as administrator for a fuller count."),
        ("OneDrive online-only files use no space,",
         "so they aren't counted. OneDrive's \"Free up space\" option is often the easiest big win."),
        ("Scan again after cleaning",
         "to see how much space you got back."),
    ]),
    ("Good habits", [
        ("Keep about 10-15% of your drive free.",
         "Windows slows down and updates can fail when the drive is nearly full."),
        ("Turn on the monthly check (above)",
         "and Storage Scout reminds you on the 1st of each month how much space you could free."),
        ("Messy Downloads or Desktop? Press Organize...",
         "to sort your loose files into folders (by type or by month). It's free while in beta and will become "
         "part of Plus later. Undo last organize always works, and nothing is ever deleted."),
        ("Turn on Storage Sense",
         "(Settings > System > Storage) to clear temporary files and empty the Recycle Bin automatically."),
        ("Skip \"PC cleaner\" and registry-cleaner apps.",
         "They often cause more problems than they fix. Windows' own tools already do the safe parts."),
    ]),
    ("Your privacy", [
        ("Nothing leaves your PC.",
         "Storage Scout reads file names, sizes and dates, and reads file contents only to confirm duplicates. "
         "It never uploads anything, and it only deletes what you tick and confirm, into the Recycle Bin."),
        ("\"Hide file names\" is on by default,",
         "so you can share your screen safely."),
    ]),
]


def _asset(name):
    p = os.path.join(ASSETS, name)
    return p if os.path.exists(p) else None


def _taskbar_identity():
    """Give the app its own taskbar entry, so Windows shows our logo instead of Python's."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("StorageScout.App")
    except Exception:
        pass


def _dpi_aware():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.env = winpaths.env()
        self.q = queue.Queue()
        self.scanner = None
        self.result = self.findings = self.ctx = None
        self.hide = tk.BooleanVar(value=True)
        self.hide.trace_add("write", lambda *_: self.render())
        self.cleanup_after = False       # Plus: "Clean up now" from the reminder

        root.title("Storage Scout")
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = int(sw * 0.82), int(sh * 0.86)
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 3)}")
        root.minsize(int(sw * 0.5), int(sh * 0.6))
        root.configure(bg=PAPER)
        self._style()
        self._build()
        root.after(100, self._poll)

    # ------------------------------------------------------------------ layout
    def _style(self):
        s = ttk.Style(self.root)
        try:
            s.theme_use("vista")
        except tk.TclError:
            pass
        from tkinter import font as tkfont
        line = tkfont.Font(root=self.root, family=FONT, size=10).metrics("linespace")
        s.configure("Treeview", font=(FONT, 10), rowheight=line + 10)   # scales with display zoom
        s.configure("Treeview.Heading", font=(FONT, 10, "bold"))
        s.configure("TNotebook.Tab", font=(FONT, 10), padding=(14, 6))
        s.configure("Accent.TButton", font=(FONT, 10, "bold"))

    def _build(self):
        top = tk.Frame(self.root, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        top.pack(fill="x")
        inner = tk.Frame(top, bg=SURFACE)
        inner.pack(fill="x", padx=18, pady=10)
        inner.columnconfigure(1, weight=1)
        # logo next to the title, sized for the display zoom (100% -> 48 px, 150% -> 64+ px)
        scale = self.root.winfo_fpixels("1i") / 96
        want = 44 * scale
        logo = min((s for s in (48, 64, 96) if s >= want), default=96)
        self.logo_img = None
        if _asset(f"logo{logo}.png"):
            try:
                self.logo_img = tk.PhotoImage(file=_asset(f"logo{logo}.png"))
                tk.Label(inner, image=self.logo_img, bg=SURFACE).grid(row=0, column=0, rowspan=2, padx=(0, 12))
            except tk.TclError:
                pass
        tk.Label(inner, text="Storage Scout", font=(FONT, 16, "bold"), fg=INK, bg=SURFACE).grid(row=0, column=1, sticky="w")
        tk.Label(inner, text="Nothing is deleted unless you say Yes. Undo puts it back.",
                 font=(FONT, 9), fg=MUTED, bg=SURFACE).grid(row=1, column=1, sticky="w")

        ctl = tk.Frame(inner, bg=SURFACE)
        ctl.grid(row=0, column=2, rowspan=2, sticky="e")
        tk.Label(ctl, text="Drive", font=(FONT, 9), fg=MUTED, bg=SURFACE).pack(side="left", padx=(0, 6))
        drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
        self.drive = ttk.Combobox(ctl, values=drives, width=5, state="readonly", font=(FONT, 9))
        sysdrive = self.env["sysdrive"]
        self.drive.set(sysdrive if sysdrive in drives else (drives[0] if drives else "C:\\"))
        self.drive.pack(side="left", padx=(0, 10))
        ttk.Checkbutton(ctl, text="Hide file names", variable=self.hide).pack(side="left", padx=(0, 12))
        self.plus_btn = ttk.Button(ctl, text="Plus", command=self.open_plus)
        self.plus_btn.pack(side="left", padx=(0, 6))
        self.practice_btn = ttk.Button(ctl, text="Practice run", command=self.start_practice)
        self.practice_btn.pack(side="left", padx=(0, 6))
        self.undo_btn = ttk.Button(ctl, text="Undo last clean-up", command=self.undo_cleanup)
        self.undo_btn.pack(side="left", padx=(0, 6))
        self.clean_btn = ttk.Button(ctl, text="Clean up...", command=lambda: self.open_cleanup(), state="disabled")
        self.clean_btn.pack(side="left", padx=(0, 6))
        self.organize_btn = ttk.Button(ctl, text="Organize (beta)..." if plus.in_beta("organize") else "Organize...",
                                       command=self.open_organize)
        self.organize_btn.pack(side="left", padx=(0, 6))
        self.scan_btn = ttk.Button(ctl, text="Scan", style="Accent.TButton", command=self.toggle_scan)
        self.scan_btn.pack(side="left")
        self._update_undo()

        status = tk.Frame(self.root, bg=PAPER)
        status.pack(fill="x", padx=18, pady=(8, 0))
        self.status_row = status
        # result bar, shown after a clean-up (or a practice run) until the next one
        self.banner = tk.Frame(self.root, bg="#dff4ec", highlightbackground="#9fd9c3", highlightthickness=1)
        self.banner_text = tk.Label(self.banner, text="", font=(FONT, 10, "bold"), fg="#0d5c48", bg="#dff4ec",
                                    anchor="w", justify="left")
        self.banner_text.pack(side="left", padx=12, pady=6, fill="x", expand=True)
        self.banner_practice = ttk.Button(self.banner, text="Remove practice files", command=self.remove_practice)
        self.banner_undo = ttk.Button(self.banner, text="Undo", command=self.undo_cleanup)
        self.progress = ttk.Progressbar(status, mode="indeterminate", length=140)
        self.progress.pack(side="left")
        self.status = tk.Label(status, text="Choose a drive and press Scan. A full scan usually takes 1-3 minutes.",
                               font=(FONT, 9), fg=MUTED, bg=PAPER, anchor="w", justify="left")
        self.status.pack(side="left", padx=10, fill="x", expand=True)
        status.bind("<Configure>", lambda e: self.status.configure(wraplength=max(200, e.width - 180)))

        # summary: drive bar + headline
        self.summary = tk.Frame(self.root, bg=PAPER)
        self.summary.pack(fill="x", padx=18, pady=(10, 0))
        self.headline = tk.Label(self.summary, text="", font=(FONT, 13, "bold"), fg=INK, bg=PAPER, anchor="w")
        self.headline.pack(fill="x")
        self.bar = tk.Canvas(self.summary, height=16, bg=PAPER, highlightthickness=0)
        self.bar.pack(fill="x", pady=(6, 2))
        self.bar.bind("<Configure>", lambda e: self._draw_bar())
        self.subline = tk.Label(self.summary, text="", font=(FONT, 10), fg=MUTED, bg=PAPER, anchor="w")
        self.subline.pack(fill="x")

        # top 3 cards
        self.cards = tk.Frame(self.root, bg=PAPER)
        self.cards.pack(fill="x", padx=18, pady=(12, 0))
        for i in range(3):
            self.cards.columnconfigure(i, weight=1, uniform="card")

        # tabs
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=18, pady=12)
        self._build_findings_tab()
        self._build_folders_tab()
        self._build_files_tab()
        self._build_report_tab()
        self._build_history_tab()
        self._build_tips_tab()
        self.plus_changed()

    def _build_findings_tab(self):
        f = tk.Frame(self.tabs, bg=SURFACE)
        self.tabs.add(f, text="All suggestions")
        pw = ttk.PanedWindow(f, orient="horizontal")
        pw.pack(fill="both", expand=True)
        left = tk.Frame(pw, bg=SURFACE)
        self.ftree = ttk.Treeview(left, columns=("safety", "size"), show="tree headings", selectmode="browse")
        self.ftree.heading("#0", text="Suggestion")
        self.ftree.heading("safety", text="Safety")
        self.ftree.heading("size", text="Size")
        self.ftree.column("#0", width=380)
        self.ftree.column("safety", width=110, anchor="w")
        self.ftree.column("size", width=90, anchor="e")
        for k, (bg, fg) in PILL.items():
            self.ftree.tag_configure(k, foreground=fg)
        self.ftree.pack(fill="both", expand=True)
        self.ftree.bind("<<TreeviewSelect>>", lambda e: self._show_detail())
        pw.add(left, weight=3)
        right = tk.Frame(pw, bg=SURFACE)
        self.detail = tk.Text(right, wrap="word", font=(FONT, 10), relief="flat", bg=SURFACE, fg=INK,
                              padx=14, pady=12, spacing1=2, spacing3=4)
        self.detail.tag_configure("h", font=(FONT, 13, "bold"))
        self.detail.tag_configure("b", font=(FONT, 10, "bold"))
        self.detail.tag_configure("m", foreground=MUTED)
        self.detail.pack(fill="both", expand=True)
        btns = tk.Frame(right, bg=SURFACE)
        btns.pack(anchor="w", padx=12, pady=8)
        self.open_btn = ttk.Button(btns, text="Open this folder in File Explorer", command=self._open_folder,
                                   state="disabled")
        self.open_btn.pack(side="left")
        self.clean_one_btn = ttk.Button(btns, text="Clean up these...", state="disabled",
                                        command=lambda: self.open_cleanup(self._current()))
        self.clean_one_btn.pack(side="left", padx=8)
        pw.add(right, weight=4)

    def _build_folders_tab(self):
        f = tk.Frame(self.tabs, bg=SURFACE)
        self.tabs.add(f, text="Biggest folders")
        tk.Label(f, text="Expand a folder to see what's inside it, biggest first.", font=(FONT, 10),
                 fg=MUTED, bg=SURFACE, anchor="w").pack(fill="x", padx=10, pady=6)
        self.dtree = ttk.Treeview(f, columns=("size", "pct", "files", "used"), show="tree headings")
        for col, text, w, anchor in (("#0", "Folder", 420, "w"), ("size", "Size", 100, "e"),
                                     ("pct", "% of parent", 90, "e"), ("files", "Files", 90, "e"),
                                     ("used", "Last changed", 110, "w")):
            self.dtree.heading(col, text=text)
            self.dtree.column(col, width=w, anchor=anchor)
        self.dtree.pack(fill="both", expand=True)
        self.dtree.bind("<<TreeviewOpen>>", self._expand_folder)

    def _build_files_tab(self):
        f = tk.Frame(self.tabs, bg=SURFACE)
        self.tabs.add(f, text="Biggest files")
        self.btree = ttk.Treeview(f, columns=("size", "used", "where"), show="tree headings")
        for col, text, w, anchor in (("#0", "File", 300, "w"), ("size", "Size", 100, "e"),
                                     ("used", "Last changed", 110, "w"), ("where", "Folder", 420, "w")):
            self.btree.heading(col, text=text)
            self.btree.column(col, width=w, anchor=anchor)
        self.btree.pack(fill="both", expand=True)

    def _build_report_tab(self):
        f = tk.Frame(self.tabs, bg=SURFACE)
        self.tabs.add(f, text="Text report")
        bar = tk.Frame(f, bg=SURFACE)
        bar.pack(fill="x", padx=8, pady=6)
        ttk.Button(bar, text="Save report as a text file...", command=self._save_report).pack(side="left")
        self.report = tk.Text(f, wrap="none", font=("Consolas", 10), relief="flat", bg=SURFACE, fg=INK, padx=10)
        self.report.pack(fill="both", expand=True)

    def _build_history_tab(self):
        self.history = plus_ui.HistoryChart(self.tabs, on_get_plus=self.open_plus)
        self.tabs.add(self.history, text="Space over time")

    def _build_tips_tab(self):
        f = tk.Frame(self.tabs, bg=SURFACE)
        self.tabs.add(f, text="Good to know")
        box = tk.Frame(f, bg="#e6ecff")
        box.pack(fill="x", padx=12, pady=(12, 0))
        self.monthly_label = tk.Label(box, text="", font=(FONT, 10), bg="#e6ecff", fg=INK, anchor="w",
                                      justify="left")
        self.monthly_label.pack(side="left", padx=12, pady=8, fill="x", expand=True)
        self.monthly_btn = ttk.Button(box, text="", command=self.toggle_monthly)
        self.monthly_btn.pack(side="right", padx=10, pady=6)
        self.weekly = tk.BooleanVar(value=monthly.is_weekly())
        self.weekly_chk = ttk.Checkbutton(box, text="Every week (Plus)", variable=self.weekly,
                                          command=self.toggle_weekly)
        self.weekly_chk.pack(side="right", padx=(0, 4))
        box.bind("<Configure>", lambda e: self.monthly_label.configure(wraplength=max(200, e.width - 260)))
        self._update_monthly()
        sb = ttk.Scrollbar(f, orient="vertical")
        t = tk.Text(f, wrap="word", relief="flat", bg=SURFACE, fg=INK, padx=22, pady=16,
                    font=(FONT, 10), cursor="arrow", yscrollcommand=sb.set, spacing1=2, spacing3=2)
        sb.configure(command=t.yview)
        sb.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        t.tag_configure("h", font=(FONT, 12, "bold"), foreground=ACCENT, spacing1=14, spacing3=4)
        t.tag_configure("b", font=(FONT, 10, "bold"), lmargin1=8, lmargin2=24)
        t.tag_configure("p", lmargin1=8, lmargin2=24, foreground=INK)
        for heading, points in TIPS:
            t.insert("end", heading + "\n", "h")
            for bold, text in points:
                t.insert("end", "•  " + bold + " ", "b")
                t.insert("end", text + "\n", "p")
        t.configure(state="disabled")   # read-only

    # ------------------------------------------------------------------ scanning
    def toggle_scan(self):
        if self.scanner:
            self.scanner.cancel = True
            self.scan_btn.configure(text="Stopping...", state="disabled")
            return
        drive = self.drive.get()
        self.scanner = Scanner(drive, lambda n, size, cur: self.q.put(("progress", n, size, cur)))
        self.scan_btn.configure(text="Stop")
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.status.configure(text=f"Scanning {drive} ...")
        threading.Thread(target=self._scan_thread, args=(self.scanner,), daemon=True).start()

    def _scan_thread(self, scanner):
        try:
            result = scanner.run()
            findings, ctx = analyze(result, self.env, progress=lambda text: self.q.put(("status", text)))
            self.q.put(("done", result, findings, ctx))
        except Exception as exc:  # show, don't crash
            self.q.put(("error", str(exc)))

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "progress":
                    _, n, size, cur = msg
                    where = show_path(cur, self.env, self.hide.get())
                    if len(where) > 70:
                        where = where[:30] + "..." + where[-36:]
                    self.status.configure(text=f"Scanned {n:,} files ({fmt_size(size)})   {where}")
                elif msg[0] == "status":
                    self.status.configure(text=msg[1])
                elif msg[0] == "done":
                    _, self.result, self.findings, self.ctx = msg
                    self._finish()
                elif msg[0] == "error":
                    self._finish(error=msg[1])
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _finish(self, error=None):
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0 if error else 100)
        self.scanner = None
        self.scan_btn.configure(text="Scan again", state="normal")
        if error:
            self.status.configure(text=f"The scan stopped with an error: {error}")
            return
        r = self.result
        note = " (stopped early, results are partial)" if r.cancelled else ""
        admin = "" if winpaths.is_admin() else \
            f"  {r.unreadable:,} protected items skipped; run as administrator to include them."
        self.status.configure(text=f"Done: {r.total_files:,} files in {r.seconds:.0f} s{note}.{admin}")
        try:
            s = summary(self.findings)
            plus.record_scan(r, s["safe"] + s["review"])
        except OSError:
            pass
        self.render()
        self.clean_btn.configure(state="normal" if any(f.targets for f in self.findings) else "disabled")
        self.history.set(r.root.upper(), locked=not plus.is_plus())
        if self.cleanup_after:
            self.cleanup_after = False
            if plus.is_plus():
                dlg = self.open_cleanup()
                if dlg:
                    dlg._select_safe()

    # ------------------------------------------------------------------ rendering
    def render(self):
        if not self.findings:
            return
        hide = self.hide.get()
        r, s = self.result, summary(self.findings)
        self.headline.configure(text=f"You could free up to {fmt_size(s['safe'] + s['review'])}")
        self.subline.configure(text=f"{fmt_size(s['safe'])} safe to clear  ·  {fmt_size(s['review'])} to review first"
                                    f"  ·  Drive {r.root}: {fmt_size(r.disk_used)} used of {fmt_size(r.disk_total)}, "
                                    f"{fmt_size(r.disk_free)} free")
        self._draw_bar()
        self._render_cards(s["top3"])
        self._render_findings()
        self._render_folders()
        self._render_files(hide)
        self.report.delete("1.0", "end")
        self.report.insert("1.0", text_report(r, self.findings, self.ctx, hide))

    def _draw_bar(self):
        c = self.bar
        c.delete("all")
        if not self.result or not self.result.disk_total:
            return
        w = max(c.winfo_width(), 10)
        r, s = self.result, summary(self.findings or [])
        used = w * r.disk_used / r.disk_total
        safe = w * min(s["safe"], r.disk_used) / r.disk_total
        review = w * min(s["review"], r.disk_used) / r.disk_total
        c.create_rectangle(0, 0, w, 16, fill="#e6e9f0", outline="")
        c.create_rectangle(0, 0, used, 16, fill="#9aa5bf", outline="")
        c.create_rectangle(used - safe - review, 0, used - safe, 16, fill=PILL[REVIEW][1], outline="")
        c.create_rectangle(used - safe, 0, used, 16, fill=PILL[SAFE][1], outline="")

    def _render_cards(self, top3):
        for child in self.cards.winfo_children():
            child.destroy()
        for i, f in enumerate(top3):
            bg, fg = PILL[f.safety]
            card = tk.Frame(self.cards, bg=SURFACE, highlightbackground=LINE, highlightthickness=1, cursor="hand2")
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            head = tk.Frame(card, bg=SURFACE)
            head.pack(fill="x", padx=12, pady=(8, 0))
            tk.Label(head, text=fmt_size(f.size), font=(FONT, 15, "bold"), fg=INK, bg=SURFACE).pack(side="left")
            tk.Label(head, text=f" {f.label} ", font=(FONT, 8, "bold"), fg=fg, bg=bg).pack(side="right")
            title = tk.Label(card, text=f"#{i + 1}  {f.title}", font=(FONT, 10, "bold"), fg=INK, bg=SURFACE,
                             justify="left", anchor="w")
            title.pack(fill="x", padx=12)
            act = tk.Label(card, text="Do this: " + f.action[0], font=(FONT, 9), fg=MUTED, bg=SURFACE,
                           justify="left", anchor="w")
            act.pack(fill="x", padx=12, pady=(2, 10))
            card.bind("<Configure>", lambda e, ls=(title, act): [l.configure(wraplength=max(120, e.width - 28)) for l in ls])
            for w in [card, head, title, act] + head.winfo_children():
                w.bind("<Button-1>", lambda e, k=f.key: self._select_finding(k))

    def _render_findings(self):
        t = self.ftree
        t.delete(*t.get_children())
        for f in self.findings:
            tag = "organize" if f.kind == "organize" else f.safety
            label = "Organize" if f.kind == "organize" else f.label
            t.insert("", "end", iid=f.key, text=f.title, values=(label, fmt_size(f.size)), tags=(tag,))
        first = self.findings[0].key if self.findings else None
        if first:
            t.selection_set(first)

    def _select_finding(self, key):
        self.tabs.select(0)
        self.ftree.selection_set(key)
        self.ftree.see(key)

    def _current(self):
        sel = self.ftree.selection()
        return next((f for f in self.findings if f.key == sel[0]), None) if sel else None

    def _show_detail(self):
        f = self._current()
        d = self.detail
        d.configure(state="normal")
        d.delete("1.0", "end")
        if not f:
            return
        hide = self.hide.get()
        d.insert("end", f.title + "\n", "h")
        d.insert("end", f"{fmt_size(f.size)}  ·  {'Organize' if f.kind == 'organize' else f.label}\n\n", "m")
        d.insert("end", "Why\n", "b")
        d.insert("end", f.why + "\n\n")
        d.insert("end", "What to do\n", "b")
        for i, step in enumerate(f.action, 1):
            d.insert("end", f"{i}. {step}\n")
        if f.items:
            d.insert("end", "\nWhat's in it\n", "b")
            for item in f.items[:25]:
                d.insert("end", f"•  {show_item(f, item, self.env, hide)}   {fmt_size(item[1])}\n")
            if len(f.items) > 25:
                d.insert("end", f"…and {len(f.items) - 25} more\n", "m")
        if f.where:
            d.insert("end", "\nWhere\n", "b")
            for p in f.where[:6]:
                d.insert("end", show_path(p, self.env, hide) + "\n", "m")
        if f.note:
            d.insert("end", "\nNote: " + f.note + "\n", "m")
        d.configure(state="disabled")
        self.open_btn.configure(state="normal" if f.where and os.path.isdir(f.where[0]) else "disabled")
        if f.kind == "organize":
            self.clean_one_btn.configure(text="Organize these...", state="normal",
                                         command=self.open_organize)
        else:
            self.clean_one_btn.configure(text="Clean up these...", state="normal" if f.targets else "disabled",
                                         command=lambda: self.open_cleanup(self._current()))

    def _open_folder(self):
        f = self._current()
        if f and f.where and os.path.isdir(f.where[0]):
            os.startfile(f.where[0])   # just opens File Explorer; nothing is changed

    def _render_folders(self):
        t = self.dtree
        t.delete(*t.get_children())
        self.children_of = {}
        self._path_of = {}
        for key, ds in self.result.dirs.items():
            parent = os.path.dirname(key)
            if parent != key:   # a drive root ("c:\") is its own dirname
                self.children_of.setdefault(parent, []).append(ds)
        root_key = os.path.normcase(os.path.normpath(self.result.root))
        root_ds = self.result.dirs.get(root_key)
        if root_ds:
            node = self._insert_folder("", root_ds, root_ds.size, label=self.result.root)
            t.item(node, open=True)
            self._fill(node)

    def _insert_folder(self, parent, ds, parent_size, label=None):
        t = self.dtree
        name = label or os.path.basename(ds.path)
        if self.hide.get() and os.path.normcase(ds.path) == os.path.normcase(self.env["home"]):
            name = "(your account folder)"
        used = self.ctx.last_used(ds.newest_mtime, ds.newest_atime) if self.ctx else ds.newest_mtime
        pct = f"{100 * ds.size / parent_size:.0f}%" if parent_size else ""
        node = t.insert(parent, "end", text=name, values=(fmt_size(ds.size), pct, f"{ds.files:,}", fmt_date(used)))
        self._path_of = getattr(self, "_path_of", {})
        self._path_of[node] = ds
        key = os.path.normcase(os.path.normpath(ds.path))
        if self.children_of.get(key):
            t.insert(node, "end", text="loading...")   # placeholder so it can be expanded
        return node

    def _fill(self, node):
        t = self.dtree
        ds = self._path_of.get(node)
        kids = t.get_children(node)
        if not ds or (kids and t.item(kids[0], "text") != "loading..."):
            return
        t.delete(*kids)
        key = os.path.normcase(os.path.normpath(ds.path))
        for child in sorted(self.children_of.get(key, []), key=lambda d: -d.size)[:60]:
            self._insert_folder(node, child, ds.size)

    def _expand_folder(self, _event):
        node = self.dtree.focus()
        if node:
            self._fill(node)

    def _render_files(self, hide):
        t = self.btree
        t.delete(*t.get_children())
        for fi in self.result.largest[:100]:
            folder = os.path.dirname(fi.path)
            name = os.path.basename(fi.path)
            if hide and os.path.normcase(fi.path).startswith(os.path.normcase(self.env["home"])):
                name = f"A {os.path.splitext(name)[1].lower() or 'file'} file"
            used = self.ctx.last_used(fi.mtime, fi.atime)
            t.insert("", "end", text=name, values=(fmt_size(fi.size), fmt_date(used),
                                                   show_path(folder, self.env, hide)))

    # ------------------------------------------------------------------ clean up / undo
    def open_cleanup(self, finding=None):
        if self.scanner or not self.findings:
            return
        chosen = [finding] if finding else [f for f in self.findings if f.targets]
        if not any(f.targets for f in chosen):
            return
        return cleanup_ui.CleanupDialog(self, chosen, title=finding.title if finding else "Clean up")

    # ------------------------------------------------------------------ practice run
    def start_practice(self):
        if self.scanner:
            return
        root = practice.folder(self.env)
        ok = messagebox.askyesno(
            "Practice run",
            "Try Clean up and Undo on sample files, with no lasting changes.\n\n"
            f"Storage Scout will make a folder of 8 sample files (about 40 MB):\n{root}\n\n"
            "Only those sample files are listed, so none of your own files can be selected. Delete some, look "
            "in the Recycle Bin, then Undo and check they're back.\n\n"
            "When you're done, press 'Remove practice files' (it also happens when you close Storage Scout). "
            "That removes the folder and any practice files left in the Recycle Bin.\n\nCreate the sample files?",
            parent=self.root)
        if not ok:
            return
        try:
            practice.create(self.env)
        except OSError as exc:
            messagebox.showerror("Practice run", f"Couldn't create the sample files: {exc}", parent=self.root)
            return
        self.status.configure(text=f"Practice files are in {show_path(root, self.env, self.hide.get())}. "
                                   "Nothing outside that folder is listed.")
        return cleanup_ui.CleanupDialog(self, practice.findings(self.env), title="Practice run", practice=True)

    def remove_practice(self):
        purged = practice.remove(self.env)
        self._update_undo()
        self._hide_banner()
        self.status.configure(text="Practice files removed" + (f", including {purged} from the Recycle Bin" if purged
                                                               else "") + ". Nothing else was changed.")

    def _on_close(self):
        if practice.exists(self.env) or any(practice._inside(i.original, practice.folder(self.env))
                                            for a in actions.load_history() for i in a.items):
            practice.remove(self.env)      # practice leaves nothing behind
        self.root.destroy()

    # ------------------------------------------------------------------ after a clean-up
    def _show_banner(self, act, practice_run=False):
        moved = act.recycled
        when = time.strftime("%I:%M %p", time.localtime(act.when)).lstrip("0")
        self.banner_text.configure(
            fg="#0d5c48",
            text=(f"{'Practice: ' if practice_run else ''}Last clean-up ({when}): {len(moved)} item"
                  f"{'s' if len(moved) != 1 else ''}, {fmt_size(sum(i.size for i in moved))} moved to the Recycle Bin. "
                  "Empty the Recycle Bin to free the space."))
        self.banner_undo.pack_forget()
        self.banner_practice.pack_forget()
        if practice_run:
            self.banner_practice.pack(side="right", padx=(0, 8), pady=4)
        if moved:
            self.banner_undo.pack(side="right", padx=(0, 6), pady=4)
        self.banner.pack(fill="x", padx=18, pady=(8, 0), after=self.status_row)

    def _hide_banner(self):
        self.banner.pack_forget()

    def after_cleanup(self, act, practice_run=False):
        """Called when a clean-up finishes: update the numbers, then show the summary screen."""
        gone = {os.path.normcase(i.original) for i in act.recycled}
        for f in self.findings or []:
            removed = [t for t in f.targets if os.path.normcase(t.path) in gone]
            if removed:
                f.size = max(0, f.size - sum(t.size for t in removed))
                f.targets = [t for t in f.targets if os.path.normcase(t.path) not in gone]
                f.items = [i for i in f.items if not (i[2] and os.path.normcase(i[2]) in gone)]
        if self.findings and not practice_run:
            self.render()
            self.clean_btn.configure(state="normal" if any(f.targets for f in self.findings) else "disabled")
        self._update_undo()
        moved = sum(i.size for i in act.recycled)
        self.status.configure(text=f"Moved {fmt_size(moved)} to the Recycle Bin. Empty the Recycle Bin to free "
                                   "the space, or press Undo to put it all back.")
        self.summary_window = cleanup_ui.SummaryWindow(
            self, act, on_undo=self.undo_cleanup,
            on_done=lambda a: self._show_banner(a, practice_run), practice=practice_run)

    def undo_cleanup(self):
        if cleanup_ui.undo_last(self):
            self.status.configure(text="Undo finished: the items are back where they were."
                                       + ("" if not self.findings else " Press Scan again to refresh the numbers."))
            good, checked, bad = getattr(self, "last_check", (0, 0, []))
            self.banner_text.configure(
                text=(f"Undo checked: {good} of {checked} item{'s' if checked != 1 else ''} back in place, same size "
                      "and contents." if not bad else
                      f"Undo checked: {good} of {checked} back intact; {len(bad)} had a problem (see the Undo message)."),
                fg="#0d5c48" if not bad else "#a9500a")
            self.banner_undo.pack_forget()
            if practice.exists(self.env):
                self.banner_practice.pack(side="right", padx=(0, 8), pady=4)
            self.banner.pack(fill="x", padx=18, pady=(8, 0), after=self.status_row)
        self._update_undo()

    def open_organize(self):
        organize_ui.OrganizeWindow(self)

    # ------------------------------------------------------------------ Plus
    def open_plus(self):
        plus_ui.PlusWindow(self)

    def plus_changed(self):
        on = plus.is_plus()
        self.plus_btn.configure(text="Plus ✓" if on else "Get Plus")
        drive = self.result.root.upper() if self.result else self.drive.get().upper()
        self.history.set(drive, locked=not on)
        if not on and monthly.is_weekly():         # Plus ended: back to the free monthly schedule
            monthly.enable(weekly=False)
        self._update_monthly()

    def toggle_weekly(self):
        want = self.weekly.get()
        if want and not plus.is_plus():
            self.weekly.set(False)
            self.open_plus()
            return
        if monthly.is_enabled():
            ok, msg = monthly.enable(weekly=want)
            self.status.configure(text=msg if ok else "Windows didn't accept the change: " + msg)
        self._update_monthly()

    def _update_monthly(self):
        on = monthly.is_enabled()
        weekly = on and monthly.is_weekly()
        if hasattr(self, "weekly"):
            self.weekly.set(weekly if on else self.weekly.get() and plus.is_plus())
        self.monthly_label.configure(
            text=("Weekly check is ON: every Monday Storage Scout does a quick read-only scan and tells you how "
                  "much space you could free." if weekly else
                  "Monthly check is ON: on the 1st of each month Storage Scout does a quick read-only scan and "
                  "tells you how much space you could free." if on else
                  "Monthly check is off. Turn it on and, on the 1st of each month, Storage Scout does a quick "
                  "read-only scan and reminds you how much space you could free. It never deletes anything by itself."))
        self.monthly_btn.configure(text=("Turn off weekly check" if weekly else "Turn off monthly check") if on
                                   else "Turn on regular check")

    def toggle_monthly(self):
        if monthly.is_enabled():
            monthly.disable()
            self.status.configure(text="Monthly check turned off. The scheduled task was removed.")
        else:
            ok, msg = monthly.enable(weekly=self.weekly.get() and plus.is_plus())
            if not ok:
                messagebox.showerror("Monthly check", "Windows didn't accept the monthly check:\n\n" + msg,
                                     parent=self.root)
            else:
                self.status.configure(text=msg + " If you move StorageScout.exe, turn it off and on again.")
        self._update_monthly()

    def _update_undo(self):
        act = actions.last_undoable()
        self.undo_btn.configure(state="normal" if act else "disabled")

    def _save_report(self):
        if not self.findings:
            return
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="storage-scout-report.txt",
                                            filetypes=[("Text file", "*.txt")])
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.report.get("1.0", "end"))


def run_gui(autoscan=False, report_to=None, cleanup=False):
    """autoscan / report_to are for automated testing: start a scan at launch and save the
    text report to a file when it finishes, then close."""
    _dpi_aware()
    _taskbar_identity()
    root = tk.Tk()
    try:   # window + taskbar icon
        if _asset("icon.ico"):
            root.iconbitmap(default=_asset("icon.ico"))
        pngs = [tk.PhotoImage(file=_asset(f"logo{s}.png")) for s in (96, 64, 48, 32) if _asset(f"logo{s}.png")]
        if pngs:
            root.iconphoto(True, *pngs)
            root._icons = pngs   # keep a reference so Tk doesn't drop them
    except tk.TclError:
        pass
    app = App(root)
    app.cleanup_after = cleanup
    root.protocol("WM_DELETE_WINDOW", app._on_close)
    if autoscan:
        root.after(500, app.toggle_scan)
        if report_to:
            def wait():
                if app.findings and not app.scanner:
                    with open(report_to, "w", encoding="utf-8") as fh:
                        fh.write(app.report.get("1.0", "end"))
                    root.after(1500, root.destroy)
                else:
                    root.after(500, wait)
            root.after(1000, wait)
    root.mainloop()
