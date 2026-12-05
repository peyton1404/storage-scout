"""Storage Scout launcher.

  python run.py                 open the window
  python run.py --text          scan the system drive and print a text report
  python run.py --text --drive D:\\ --show-names
"""
import argparse
import os
import sys


def main():
    ap = argparse.ArgumentParser(description="Read-only storage scan with cleanup suggestions.")
    ap.add_argument("--text", action="store_true", help="print a text report instead of opening the window")
    ap.add_argument("--drive", default=os.environ.get("SystemDrive", "C:") + "\\")
    ap.add_argument("--show-names", action="store_true", help="show file names and full paths")
    ap.add_argument("--out", help="also save the text report to this file")
    ap.add_argument("--cache", help="(testing) save the scan to this file, or reuse it if it exists")
    ap.add_argument("--autoscan", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--cleanup", action="store_true", help=argparse.SUPPRESS)   # Plus: open Clean up after the scan
    ap.add_argument("--monthly-check", action="store_true", help="(used by the monthly scheduled task)")
    args = ap.parse_args()

    if args.monthly_check:
        from scout.monthly import run_check
        run_check()
        return
    if not args.text:
        from scout.gui import run_gui
        run_gui(autoscan=args.autoscan, report_to=args.out, cleanup=args.cleanup)
        return

    from scout.scan import Scanner
    from scout.rules import analyze
    from scout.report import text_report

    def progress(files, size, current):
        sys.stderr.write(f"\rScanning... {files:,} files")
        sys.stderr.flush()

    import pickle
    if args.cache and os.path.exists(args.cache):
        with open(args.cache, "rb") as fh:
            result = pickle.load(fh)
    else:
        result = Scanner(args.drive, progress).run()
        sys.stderr.write("\n")
        if args.cache:
            with open(args.cache, "wb") as fh:
                pickle.dump(result, fh)
    def step(text):
        sys.stderr.write("\r" + text[:70].ljust(70))
        sys.stderr.flush()
    findings, ctx = analyze(result, progress=step)
    report = text_report(result, findings, ctx, hide=not args.show_names)
    print(report)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(report)


if __name__ == "__main__":
    main()
