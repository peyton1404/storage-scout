"""Plus window (key entry) and the Space over time chart."""
import time
import tkinter as tk
import webbrowser
from tkinter import ttk

from . import plus
from .rules import fmt_size

INK, MUTED, LINE, SURFACE, ACCENT = "#16203a", "#5a6580", "#dde2ee", "#ffffff", "#2b4fd8"
GRID = "#eef1f7"
FONT = "Segoe UI"


class PlusWindow:
    def __init__(self, app):
        self.app = app
        top = self.top = tk.Toplevel(app.root)
        top.title("Storage Scout Plus")
        top.configure(bg=SURFACE)
        top.transient(app.root)
        top.resizable(False, False)
        k = app.root.winfo_fpixels("1i") / 96
        f = tk.Frame(top, bg=SURFACE, padx=24, pady=20)
        f.pack(fill="both", expand=True)
        tk.Label(f, text="Storage Scout Plus", font=(FONT, 16, "bold"), fg=INK, bg=SURFACE).pack(anchor="w")
        tk.Label(f, text="Extras for convenience. Scanning, Clean up, Undo and Practice run stay free for everyone.",
                 font=(FONT, 10), fg=MUTED, bg=SURFACE, wraplength=int(520 * k), justify="left").pack(anchor="w", pady=(2, 12))
        for title, text in plus.FEATURES:
            row = tk.Frame(f, bg=SURFACE)
            row.pack(fill="x", pady=3)
            tk.Label(row, text="✓", font=(FONT, 11, "bold"), fg="#0d7f63", bg=SURFACE).pack(side="left", anchor="n")
            tk.Label(row, text=f"{title}: ", font=(FONT, 10, "bold"), fg=INK, bg=SURFACE).pack(side="left", anchor="n")
            tk.Label(row, text=text, font=(FONT, 10), fg=INK, bg=SURFACE, wraplength=int(380 * k), justify="left").pack(
                side="left", anchor="n")

        self.state = tk.Label(f, text="", font=(FONT, 10, "bold"), bg=SURFACE, anchor="w", justify="left",
                              wraplength=int(520 * k))
        self.state.pack(fill="x", pady=(16, 6))

        buy = tk.Frame(f, bg=SURFACE)
        buy.pack(fill="x")
        if plus.store_connected():
            ttk.Button(buy, text=f"Get Plus ({plus.PRICE_TEXT})", style="Accent.TButton",
                       command=lambda: webbrowser.open(plus.STORE_URL)).pack(side="left")
            tk.Label(buy, text="Opens the store in your browser. Your key arrives by email.", font=(FONT, 9),
                     fg=MUTED, bg=SURFACE).pack(side="left", padx=10)
        else:
            tk.Label(buy, text=f"Plus isn't on sale yet (planned price: {plus.PRICE_TEXT}). "
                               "You can try it now with a test key.",
                     font=(FONT, 9), fg=MUTED, bg=SURFACE, wraplength=int(520 * k), justify="left").pack(side="left")

        keyrow = tk.Frame(f, bg=SURFACE)
        keyrow.pack(fill="x", pady=(14, 0))
        tk.Label(keyrow, text="License key", font=(FONT, 10), fg=INK, bg=SURFACE).pack(side="left")
        self.key = ttk.Entry(keyrow, width=34, font=(FONT, 10))
        self.key.pack(side="left", padx=8)
        self.key.bind("<Return>", lambda e: self.activate())
        self.act_btn = ttk.Button(keyrow, text="Activate", command=self.activate)
        self.act_btn.pack(side="left")
        self.msg = tk.Label(f, text="", font=(FONT, 9), fg=MUTED, bg=SURFACE, anchor="w", justify="left",
                            wraplength=int(520 * k))
        self.msg.pack(fill="x", pady=(6, 0))

        foot = tk.Frame(f, bg=SURFACE)
        foot.pack(fill="x", pady=(14, 0))
        self.remove_btn = ttk.Button(foot, text="Remove key from this PC", command=self.remove)
        ttk.Button(foot, text="Close", command=top.destroy).pack(side="right")
        tk.Label(f, text="Only the key is checked with the store. Scan results never leave your PC.",
                 font=(FONT, 8), fg=MUTED, bg=SURFACE).pack(anchor="w", pady=(10, 0))
        self._refresh()
        top.grab_set()
        self.key.focus_set()

    def _refresh(self):
        s = plus.status()
        if s["active"]:
            self.state.configure(text=f"Plus is on. Key {s['key']}" + (f". {s['note']}" if s["note"] else ""),
                                 fg="#0d7f63")
            self.remove_btn.pack(side="left")
        else:
            self.state.configure(text=s["note"] or "Plus is off.", fg="#a9500a" if s["note"] else MUTED)
            if s["key"]:
                self.remove_btn.pack(side="left")
            else:
                self.remove_btn.pack_forget()

    def activate(self):
        self.act_btn.configure(state="disabled")
        self.top.update_idletasks()
        ok, msg = plus.activate(self.key.get())
        self.act_btn.configure(state="normal")
        self.msg.configure(text=msg, fg="#0d7f63" if ok else "#a9500a")
        if ok:
            self.key.delete(0, "end")
        self._refresh()
        self.app.plus_changed()

    def remove(self):
        plus.deactivate()
        self.msg.configure(text="Key removed. Plus is off on this PC.", fg=MUTED)
        self._refresh()
        self.app.plus_changed()


class HistoryChart(tk.Frame):
    """Free space on one drive after each scan. One series, one axis, hover for details."""

    def __init__(self, parent, on_get_plus):
        super().__init__(parent, bg=SURFACE)
        self.title = tk.Label(self, text="Free space over time", font=(FONT, 12, "bold"), fg=INK, bg=SURFACE,
                              anchor="w")
        self.title.pack(fill="x", padx=14, pady=(10, 0))
        self.sub = tk.Label(self, text="", font=(FONT, 9), fg=MUTED, bg=SURFACE, anchor="w", justify="left")
        self.sub.pack(fill="x", padx=14)
        self.canvas = tk.Canvas(self, bg=SURFACE, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda e: self.canvas.delete("tip"))
        self.lock = tk.Frame(self, bg="#f3f5fb", highlightbackground=LINE, highlightthickness=1)
        tk.Label(self.lock, text="Space over time is part of Storage Scout Plus", font=(FONT, 12, "bold"),
                 fg=INK, bg="#f3f5fb").pack(padx=24, pady=(18, 4))
        tk.Label(self.lock, text="Your scans are already being recorded on this PC (numbers only), so the chart "
                                 "fills in as soon as Plus is on.", font=(FONT, 10), fg=MUTED, bg="#f3f5fb",
                 wraplength=420).pack(padx=24)
        ttk.Button(self.lock, text="See Plus...", command=on_get_plus).pack(pady=(10, 18))
        self.drive, self.points, self.locked = None, [], True

    def set(self, drive, locked):
        self.drive, self.locked = drive, locked
        if locked:
            self.lock.place(relx=0.5, rely=0.45, anchor="center")
        else:
            self.lock.place_forget()
        self.draw()

    def draw(self):
        c = self.canvas
        c.delete("all")
        self.points = []
        rows = plus.load_space(self.drive) if self.drive and not self.locked else []
        if self.locked:
            self.sub.configure(text="")
            return
        n = len(rows)
        self.sub.configure(text=(f"Drive {self.drive}  ·  {n} scan{'s' if n != 1 else ''} recorded. "
                                 "Hover a point for details." if n else
                                 f"No scans of {self.drive} recorded yet. Each scan adds a point."))
        if not rows:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50 or h < 50:
            return
        from tkinter import font as tkfont
        k = c.winfo_fpixels("1i") / 96
        f9 = tkfont.Font(family=FONT, size=9)
        gb = 1024 ** 3
        lo_v, hi_v = min(r["free"] for r in rows) / gb, max(r["free"] for r in rows) / gb
        step = _nice(max(hi_v - lo_v, 1) / 4)
        ymin = max(0, step * int(lo_v / step) - step)
        ymax = step * (int(hi_v / step) + 1)
        last = f"{fmt_size(rows[-1]['free'])} free"
        left = f9.measure(f"{ymax:g} GB") + int(16 * k)
        right = tkfont.Font(family=FONT, size=10, weight="bold").measure(last) + int(24 * k)
        top, bottom = int(16 * k), f9.metrics("linespace") + int(18 * k)
        self.margins = (top, bottom)
        t0, t1 = rows[0]["when"], rows[-1]["when"]
        span = max(t1 - t0, 1)

        def X(t):
            return left + (w - left - right) * ((t - t0) / span if n > 1 else 0.5)

        def Y(v):
            return h - bottom - (h - top - bottom) * (v / gb - ymin) / (ymax - ymin)

        for i in range(int(round((ymax - ymin) / step)) + 1):   # recessive grid + axis labels
            v = ymin + i * step
            y = Y(v * gb)
            c.create_line(left, y, w - right, y, fill=GRID if i else LINE)
            c.create_text(left - 8, y, text=f"{v:g} GB", anchor="e", fill=MUTED, font=(FONT, 9))
        for t in sorted({t0, t1}):
            c.create_text(X(t), h - bottom + int(8 * k), text=time.strftime("%b %d, %Y", time.localtime(t)),
                          fill=MUTED, font=(FONT, 9), anchor="n")
        pts = [(X(r["when"]), Y(r["free"]), r) for r in rows]
        if n > 1:
            c.create_line(*[v for x, y, _ in pts for v in (x, y)], fill=ACCENT, width=max(2, round(2 * k)))
        rad, ring = 5 * k, max(2, round(2 * k))        # 8 px markers with a 2 px surface ring, at any zoom
        for x, y, _ in pts:
            c.create_oval(x - rad, y - rad, x + rad, y + rad, fill=ACCENT, outline=SURFACE, width=ring)
        x, y, r = pts[-1]                              # direct label on the latest point only
        c.create_text(x + 12 * k, y, text=last, anchor="w", fill=INK,
                      font=(FONT, 10, "bold"))
        self.points = pts

    def _hover(self, event):
        c = self.canvas
        c.delete("tip")
        if not self.points:
            return
        x, y, r = min(self.points, key=lambda p: abs(p[0] - event.x))
        if abs(x - event.x) > 40:
            return
        top, bottom = getattr(self, "margins", (16, 34))
        c.create_line(x, top, x, c.winfo_height() - bottom, fill=LINE, tags="tip")
        text = (f"{time.strftime('%b %d, %Y  %I:%M %p', time.localtime(r['when']))}\n"
                f"{fmt_size(r['free'])} free of {fmt_size(r['total'])}\n"
                f"could free up to {fmt_size(r.get('could_free', 0))}")
        tx = x + 14 if x < c.winfo_width() * 0.7 else x - 14
        t = c.create_text(tx, y - 10, text=text, anchor="sw" if tx > x else "se", fill=INK, font=(FONT, 9),
                          tags="tip", justify="left")
        bx = c.bbox(t)
        c.tag_lower(c.create_rectangle(bx[0] - 8, bx[1] - 6, bx[2] + 8, bx[3] + 6, fill=SURFACE, outline=LINE,
                                       tags="tip"), t)


def _nice(v):
    for s in (0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if s >= v:
            return s
    return 1000
