"""Optional monthly check: a Windows scheduled task runs a quick read-only scan on the 1st of each
month and shows a small reminder ("You could free up to X GB") with a button to open Storage Scout.

Off until the person turns it on in the app; "Turn off" removes the scheduled task completely.
With Storage Scout Plus it can run every week instead, and the reminder gets a "Clean up now" button.
The task runs as the signed-in user with normal rights, and only when they're signed in.
"""
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk
from xml.sax.saxutils import escape

TASK = r"Storage Scout\Monthly check"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _schtasks(*args):
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)


def _command():
    """(program, arguments) that start this copy of Storage Scout."""
    if getattr(sys, "frozen", False):                      # the .exe
        return sys.executable, ""
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    run = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py")
    return (exe if os.path.exists(exe) else sys.executable), f'"{run}"'


def is_enabled():
    try:
        return _schtasks("/Query", "/TN", TASK).returncode == 0
    except Exception:
        return False


def is_weekly():
    try:
        r = _schtasks("/Query", "/TN", TASK, "/XML")
        return r.returncode == 0 and "ScheduleByWeek" in r.stdout
    except Exception:
        return False


def enable(weekly=False):
    """Create (or replace) the task: monthly on the 1st, or (Plus) every Monday. Returns (ok, message)."""
    program, args = _command()
    months = "".join(f"<{m}/>" for m in ("January", "February", "March", "April", "May", "June", "July",
                                          "August", "September", "October", "November", "December"))
    schedule = ("<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek><Monday/></DaysOfWeek></ScheduleByWeek>"
                if weekly else
                f"<ScheduleByMonth><DaysOfMonth><Day>1</Day></DaysOfMonth><Months>{months}</Months></ScheduleByMonth>")
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Storage Scout: a quick read-only scan once a {'week' if weekly else 'month'}, then a reminder of how much space you could free. Turn it off in Storage Scout (Good to know tab).</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>2026-01-01T12:00:00</StartBoundary>
      <Enabled>true</Enabled>
      {schedule}
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{escape((args + " --monthly-check").strip())}</Arguments>
    </Exec>
  </Actions>
</Task>
"""
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "w", encoding="utf-16") as fh:
            fh.write(xml)
        r = _schtasks("/Create", "/TN", TASK, "/XML", path, "/F")
    finally:
        os.remove(path)
    if r.returncode == 0:
        return True, ("Weekly check is on: every Monday (or the next time you sign in)." if weekly else
                      "Monthly check is on: on the 1st of each month (or the next time you sign in).")
    return False, (r.stderr or r.stdout or "Windows didn't accept the scheduled task.").strip()


def disable():
    r = _schtasks("/Delete", "/TN", TASK, "/F")
    return r.returncode == 0 or not is_enabled()


# ---------------------------------------------------------------- the reminder window
def run_check():
    """What the scheduled task runs: scan quietly, then show the reminder."""
    from . import gui
    from .rules import analyze, fmt_size, summary
    from .scan import Scanner
    from . import plus, winpaths

    has_plus = plus.is_plus()
    weekly = is_weekly()
    if weekly and not has_plus:      # Plus ended: go back to the free monthly schedule
        enable(weekly=False)
        weekly = False
    gui._dpi_aware()
    gui._taskbar_identity()
    root = tk.Tk()
    root.title(f"Storage Scout - {'weekly' if weekly else 'monthly'} check")
    try:
        root.iconbitmap(default=gui._asset("icon.ico"))
    except tk.TclError:
        pass
    root.configure(bg="#ffffff")
    root.resizable(False, False)
    F = "Segoe UI"
    frame = tk.Frame(root, bg="#ffffff", padx=22, pady=18)
    frame.pack(fill="both", expand=True)
    logo = None
    if gui._asset("logo64.png"):
        logo = tk.PhotoImage(file=gui._asset("logo64.png"))
        tk.Label(frame, image=logo, bg="#ffffff").grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 14))
    title = tk.Label(frame, text=f"Storage Scout is doing your {'weekly' if weekly else 'monthly'} check...", font=(F, 13, "bold"),
                     bg="#ffffff", fg="#16203a", anchor="w", justify="left")
    title.grid(row=0, column=1, sticky="w")
    body = tk.Label(frame, text="A quick read-only scan. Nothing is changed.", font=(F, 10), bg="#ffffff",
                    fg="#5a6580", anchor="w", justify="left", wraplength=460)
    body.grid(row=1, column=1, sticky="w", pady=(4, 0))
    bar = ttk.Progressbar(frame, mode="indeterminate", length=460)
    bar.grid(row=2, column=1, sticky="w", pady=(12, 0))
    bar.start(12)
    buttons = tk.Frame(frame, bg="#ffffff")
    buttons.grid(row=3, column=0, columnspan=2, sticky="e", pady=(16, 0))
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"+{sw - int(sw * 0.42)}+{sh - int(sh * 0.42)}")   # bottom-right, like a notification
    result = {}

    def work():
        try:
            env = winpaths.env()
            r = Scanner(env["sysdrive"]).run()
            findings, _ = analyze(r, env)
            result["r"], result["f"] = r, findings
        except Exception as exc:
            result["error"] = str(exc)

    def open_app(cleanup=False):
        program, args = _command()
        extra = " --cleanup" if cleanup else ""
        subprocess.Popen(f'"{program}" {args} --autoscan{extra}'.replace("  ", " "), creationflags=NO_WINDOW)
        root.destroy()

    def turn_off():
        disable()
        root.destroy()

    def show():
        if "r" not in result and "error" not in result:
            root.after(500, show)
            return
        bar.stop()
        bar.grid_remove()
        if "error" in result:
            title.configure(text="The monthly check couldn't finish")
            body.configure(text=result["error"])
        else:
            r, s = result["r"], summary(result["f"])
            free_pct = 100 * r.disk_free / r.disk_total if r.disk_total else 100
            title.configure(text=f"You could free up to {fmt_size(s['safe'] + s['review'])}")
            lines = [f"{fmt_size(s['safe'])} safe to clear, {fmt_size(s['review'])} to review first. "
                     f"Drive {r.root} has {fmt_size(r.disk_free)} free ({free_pct:.0f}%)."]
            if free_pct < 10:
                lines.append("Your drive is nearly full, so Windows may slow down and updates can fail.")
            for i, f in enumerate(s["top3"], 1):
                lines.append(f"{i}. {f.title}: {fmt_size(f.size)}")
            body.configure(text="\n".join(lines))
        ttk.Button(buttons, text=f"Turn off {'weekly' if weekly else 'monthly'} check",
                   command=turn_off).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Not now", command=root.destroy).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Open Storage Scout", command=open_app).pack(side="left")
        if has_plus and "r" in result and any(f.targets for f in result["f"]):
            ttk.Button(buttons, text="Clean up now...", command=lambda: open_app(cleanup=True)).pack(
                side="left", padx=(6, 0))
        root.lift()
        root.attributes("-topmost", True)
        root.after(1500, lambda: root.attributes("-topmost", False))

    threading.Thread(target=work, daemon=True).start()
    root.after(500, show)
    root._logo = logo
    root.mainloop()
