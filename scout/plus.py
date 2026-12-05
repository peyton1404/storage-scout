"""Storage Scout Plus: optional convenience extras unlocked with a license key.

Everything about safety stays free: scanning, Clean up, Undo, the undo check and Practice run.
Plus adds convenience only:
  * Organize: sort Downloads or Desktop into folders by type or month (preview is free, Undo always works).
    FREE WHILE IN BETA: features listed in BETA_FREE work without a key. To make Organize Plus-only
    later, remove "organize" from BETA_FREE and rebuild.
  * Space over time: a chart of your free space after every scan.
  * Weekly check: the reminder can run every week instead of every month.
  * Clean up from the reminder: one click opens Clean up with the safe items ticked
    (you still review the list and answer Yes; nothing is deleted by the reminder itself).

Keys
  * Until a store is connected (STORE_URL below is empty), only TEST keys work. They start with
    "SSPLUS-TEST-" (see tools/test_keys.txt) and exist so the Plus features can be tried.
  * Once STORE_URL is set to a Lemon Squeezy product page, keys bought there are checked with
    Lemon Squeezy's license API. Only the key and a random install id are sent, never scan results
    or the PC's name. After that the key is re-checked about once a month; if the PC is offline
    Plus keeps working for another 30 days. Test keys then stop working.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .actions import HISTORY_FILE

# ----------------------------------------------------------------- settings for the real store
STORE_URL = ""            # e.g. "https://storagescout.lemonsqueezy.com/buy/..." once the product exists
PRICE_TEXT = "$1 a month or $8 a year"
API = "https://api.lemonsqueezy.com/v1/licenses/"
TEST_PREFIX = "SSPLUS-TEST-"
RECHECK_DAYS, GRACE_DAYS = 30, 30

DATA_DIR = os.path.dirname(HISTORY_FILE)
PLUS_FILE = os.path.join(DATA_DIR, "plus.json")
SPACE_FILE = os.path.join(DATA_DIR, "space_history.json")

BETA_FREE = {"organize"}   # free for everyone during the beta; becomes Plus-only when removed from this set

FEATURES = [
    ("Organize into folders", "Sort the loose files in Downloads or Desktop into folders by type or by month, "
                              "in one click. Preview first, Undo any time. (Free for everyone while in beta.)"),
    ("Space over time", "A chart of your free space after every scan, so you can see where it's heading."),
    ("Weekly check", "Get the reminder every week instead of once a month."),
    ("Clean up from the reminder", "One click opens Clean up with the safe items already ticked. "
                                    "You still check the list and say Yes."),
]


def store_connected():
    return bool(STORE_URL)


# ----------------------------------------------------------------- saved key
def _load():
    try:
        with open(PLUS_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _save(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = PLUS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, PLUS_FILE)


def _is_test_key(key):
    return key.upper().startswith(TEST_PREFIX) and len(key) >= len(TEST_PREFIX) + 4


def mask(key):
    return key[:6] + "..." + key[-4:] if len(key) > 12 else key


def _post(endpoint, fields, timeout=10):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(API + endpoint, data=data, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:          # the API answers errors with JSON too
        try:
            return json.loads(exc.read().decode())
        except ValueError:
            return {"error": f"The store answered {exc.code}."}


def status():
    """{'active': bool, 'key': masked key or '', 'test': bool, 'note': str}"""
    d = _load()
    key = d.get("key", "")
    if not key:
        return {"active": False, "key": "", "test": False, "note": ""}
    if d.get("test"):
        if store_connected():
            return {"active": False, "key": mask(key), "test": True,
                    "note": "Test keys stop working once the store is open. Enter a bought key."}
        return {"active": True, "key": mask(key), "test": True, "note": "Test key (for trying Plus)."}
    now = time.time()
    checked = d.get("checked", 0)
    if now - checked > RECHECK_DAYS * 86400:
        try:
            r = _post("validate", {"license_key": key, "instance_id": d.get("instance", "")}, timeout=6)
            if r.get("valid"):
                d["checked"] = now
                _save(d)
            elif "valid" in r:                     # the store says no: refunded, expired or cancelled
                return {"active": False, "key": mask(key), "test": False,
                        "note": "This key is no longer active (subscription ended or refunded)."}
        except Exception:
            pass                                   # offline: fall through to the grace period
        if now - d.get("checked", 0) > (RECHECK_DAYS + GRACE_DAYS) * 86400:
            return {"active": False, "key": mask(key), "test": False,
                    "note": "Couldn't reach the store to re-check your key. Connect to the internet and reopen."}
    return {"active": True, "key": mask(key), "test": False, "note": ""}


def in_beta(feature):
    return feature in BETA_FREE


def allows(feature):
    """True if this feature can be used now: free during its beta, otherwise Plus only."""
    return in_beta(feature) or is_plus()


def is_plus():
    try:
        return status()["active"]
    except Exception:
        return False


def activate(key):
    """Returns (ok, message)."""
    key = key.strip()
    if not key:
        return False, "Type or paste your key first."
    if _is_test_key(key):
        if store_connected():
            return False, "Test keys only work before the store opens. Please enter a bought key."
        _save({"key": key, "test": True, "checked": time.time()})
        return True, "Plus is on (test key)."
    if not store_connected():
        return False, ("Plus can't be bought yet, so only test keys work for now. "
                       "Test keys start with " + TEST_PREFIX)
    try:
        r = _post("activate", {"license_key": key, "instance_name": "Storage Scout " + uuid.uuid4().hex[:8]})
    except Exception:
        return False, "Couldn't reach the store. Check your internet connection and try again."
    if r.get("activated"):
        _save({"key": key, "test": False, "instance": r.get("instance", {}).get("id", ""), "checked": time.time()})
        return True, "Thanks for supporting Storage Scout! Plus is on."
    return False, r.get("error") or "That key wasn't accepted."


def deactivate():
    d = _load()
    if d.get("key") and not d.get("test") and store_connected() and d.get("instance"):
        try:   # free the activation so the key can be used on another PC
            _post("deactivate", {"license_key": d["key"], "instance_id": d["instance"]}, timeout=6)
        except Exception:
            pass
    try:
        os.remove(PLUS_FILE)
    except OSError:
        pass


# ----------------------------------------------------------------- space history (numbers only)
def record_scan(result, could_free):
    """Saves drive totals after each scan (free or Plus), so the chart has history when Plus is on.
    Only numbers and the drive letter; stays on this PC."""
    if getattr(result, "cancelled", False) or not result.disk_total:
        return
    rows = load_space()
    rows.append({"when": time.time(), "drive": result.root.upper(), "total": result.disk_total,
                 "free": result.disk_free, "could_free": could_free})
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SPACE_FILE, "w", encoding="utf-8") as fh:
        json.dump(rows[-500:], fh)


def load_space(drive=None):
    try:
        with open(SPACE_FILE, encoding="utf-8") as fh:
            rows = json.load(fh)
    except (OSError, ValueError):
        rows = []
    if drive:
        rows = [r for r in rows if r.get("drive") == drive.upper()]
    return rows
