"""Text report and privacy-aware display helpers (shared by the window and --text mode)."""
import os
import time

from .rules import KEEP, fmt_date, fmt_size, summary

PRIVATE_ITEM_KEYS = {"installers", "unused", "dupes", "oldfolders", "bigdownloads"}


def show_path(path, env, hide=True):
    """Replace the account folder with %USERPROFILE% so the user's name isn't shown."""
    if not path:
        return ""
    home = env["home"]
    if hide and os.path.normcase(path).startswith(os.path.normcase(home)):
        return "%USERPROFILE%" + path[len(home):]
    return path


def show_item(finding, item, env, hide=True):
    label, size, path, used = item
    if hide and finding.key in PRIVATE_ITEM_KEYS and path:
        parent = os.path.basename(os.path.dirname(path)) or "drive"
        if finding.key == "oldfolders":
            label = f"A folder in {parent}"
        else:
            ext = os.path.splitext(path)[1].lower() or "no extension"
            label = f"A {ext} file in {parent}"
            if finding.key == "dupes":
                label += " (copies)"
    verb = {"installers": "downloaded", "bigdownloads": "downloaded",
            "apps": "last activity"}.get(finding.key, "last changed")
    extra = f"  ({verb} {fmt_date(used)})" if used else ""
    return f"{label}{extra}"


def text_report(result, findings, ctx, hide=True):
    env = ctx.env
    s = summary(findings)
    out = []
    w = out.append
    w("STORAGE SCOUT - read-only scan (nothing was changed)")
    w(f"Scanned {result.root} at {time.strftime('%Y-%m-%d %H:%M')} in {result.seconds:.0f} s")
    if result.disk_total:
        w(f"Drive: {fmt_size(result.disk_total)} total, {fmt_size(result.disk_used)} used, "
          f"{fmt_size(result.disk_free)} free")
    w(f"Files counted: {result.total_files:,} ({fmt_size(result.total_size)})")
    if result.cloud_files:
        w(f"OneDrive online-only files skipped: {result.cloud_files:,} "
          f"({fmt_size(result.cloud_size)}, these use no space on this PC)")
    if result.unreadable:
        w(f"Folders or files that couldn't be read: {result.unreadable:,} (normal without administrator rights)")
    w("Age is judged by 'last changed'. Windows' 'last opened' dates are refreshed by background tools "
      "(antivirus, search indexing), so they can't be trusted to show what you really use.")
    w("")
    w(f"YOU COULD FREE UP TO {fmt_size(s['safe'] + s['review'])}: "
      f"{fmt_size(s['safe'])} safe to clear + {fmt_size(s['review'])} to review first")
    w("")
    w("TOP 3 STORAGE PROBLEMS")
    for i, f in enumerate(s["top3"], 1):
        w(f"{i}. {f.title}: {fmt_size(f.size)}  [{f.label}]")
        w(f"   Do this: {f.action[0]}")
    w("")
    w("ALL FINDINGS")
    for f in findings:
        w("-" * 72)
        tag = f.label if f.kind != "organize" else "Organize"
        w(f"{f.title}  |  {fmt_size(f.size)}  |  {tag}")
        w(f"  Why: {f.why}")
        for step in f.action:
            w(f"  - {step}")
        for p in f.where[:4]:
            w(f"  Where: {show_path(p, env, hide)}")
        for item in f.items[:8]:
            w(f"    * {show_item(f, item, env, hide)}  {fmt_size(item[1])}")
        if len(f.items) > 8:
            w(f"    ... and {len(f.items) - 8} more")
        if f.note:
            w(f"  Note: {f.note}")
    if ctx.unmeasured:
        w("-" * 72)
        w("Couldn't measure (needs administrator rights):")
        for p in sorted(ctx.unmeasured)[:10]:
            w(f"  {show_path(p, env, hide)}")
    return "\n".join(out)
