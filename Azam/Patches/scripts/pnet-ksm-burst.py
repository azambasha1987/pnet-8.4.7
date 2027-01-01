#!/usr/bin/env python3
"""
PNETLab 8.4.7 Temporary KSM Boot-Burst Controller
Temporarily elevates static KSM scanning (10000 pages / 10ms) and wakes ksmd
immediately while QEMU VMs are booting, then restores upstream 8.4.x quiet
static settings (2000 pages / 20ms) once boot settles to prevent sustained
ksmd CPU overhead on large topologies like NX-OSv9k.
"""

try:
    import fcntl
except ImportError:
    fcntl = None
import os
import re
import signal
import subprocess
import sys
import time

KSM_DIR = "/sys/kernel/mm/ksm"
KSM_DEFAULTS = "/etc/default/pnetlab-ksm"
KSM_STATE_FILE = "/opt/unetlab/ksm"
KSM_LOCK = "/run/pnetlab/ksm.lock"
KSM_TUNE_SCRIPT = "/opt/unetlab/scripts/pnetlab-ksm-tune.sh"
TRIGGER_FILE = "/run/pnetlab/ksm-burst/trigger"
BURST_LOCK = "/run/pnetlab/ksm-burst/burst.lock"

BURST_PAGES = 10000
BURST_SLEEP_MS = 10
BURST_QUIET_SEC = 75
HEAVY_MIN_BURST_SEC = 480
HEAVY_MAX_BURST_SEC = 1500
HEAVY_CONVERGE_WINDOW_SEC = 40
HEAVY_CONVERGE_MIN_DELTA_PAGES = 1024
HEAVY_PLATEAU_STREAK_REQ = 3
POLL_SEC = 2

HEAVY_APPLIANCE_TOKENS = (
    "ise-", "/ise", "ftd", "fmc", "cat9kv", "catmanager", "c9800cl",
    "catc8k", "c8000v", "cat8000v", "csr1000v", "catvedge",
    "cvap", "cwificlient", "wificlient", "bigip", "cpsg", "nxosv9k",
    "netops", "win-10", "winserver", "meraki", "paloalto", "xrv9k",
    "fortinet-faz", "faz-",
)

_STOP = False


def _handle_sig(_signum, _frame):
    global _STOP
    _STOP = True


def _read_str(path, default=""):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return default


def _write_str(path, value):
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"{value}\n")
        return True
    except OSError:
        return False


def load_defaults():
    cfg = {
        "KSM_MODE": "static",
        "KSM_PAGES_TO_SCAN": 2000,
        "KSM_SLEEP_MS": 20,
        "KSM_IDLE_MIN_QEMU": 2,
        "KSM_RUN": 1,
    }
    if os.path.isfile(KSM_DEFAULTS):
        try:
            with open(KSM_DEFAULTS, "r", encoding="utf-8", errors="ignore") as f:
                for raw in f:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.split("#", 1)[0].strip().strip("'\"")
                    if k == "KSM_MODE" and v:
                        cfg[k] = v
                    elif k in ("KSM_PAGES_TO_SCAN", "KSM_SLEEP_MS", "KSM_IDLE_MIN_QEMU", "KSM_RUN"):
                        try:
                            cfg[k] = int(v)
                        except ValueError:
                            pass
        except OSError:
            pass
    return cfg


def is_ksm_switched_on(default_run):
    if os.path.isfile(KSM_STATE_FILE) and not os.path.islink(KSM_STATE_FILE):
        val = _read_str(KSM_STATE_FILE)
        if val in ("0", "1"):
            return val == "1"
    return default_run == 1


def qemu_count():
    """Count non-zombie qemu-system-* and IOL guest processes (matches patched pnetlab-ksm-tune.sh)."""
    count = 0
    try:
        entries = os.listdir("/proc")
    except OSError:
        return 0
    for ent in entries:
        if not ent.isdigit():
            continue
        exe_path = f"/proc/{ent}/exe"
        try:
            target = os.readlink(exe_path)
        except OSError:
            continue
        if not (re.search(r"/qemu-system-[^/]+$", target) or "/addons/iol/bin/" in target):
            continue
        if target.endswith("/iol_wrapper") or target.endswith("/iol_wrapper.real"):
            continue
        stat_txt = _read_str(f"/proc/{ent}/stat")
        if not stat_txt:
            continue
        rparen = stat_txt.rfind(")")
        if rparen == -1:
            continue
        state = stat_txt[rparen + 2 : rparen + 3]
        if state not in ("Z", "X", ""):
            count += 1
    return count


def _proc_identity_text(pid):
    """Collect lowercase identity hints from cmdline, cwd YAML filenames, and qcow2 backing headers (8.4.6+ uses relative file=virtioa.qcow2)."""
    parts = []
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            parts.append(f.read().replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower())
    except OSError:
        pass
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        cwd = ""
    if cwd and os.path.isdir(cwd):
        try:
            for fn in os.listdir(cwd):
                fl = fn.lower()
                if fl.endswith((".yml", ".yaml")):
                    parts.append(f"/{fl}")
        except OSError:
            pass
        for qf in ("virtioa.qcow2", "hda.qcow2", "sataa.qcow2", "scsia.qcow2", "ide0.qcow2"):
            qp = os.path.join(cwd, qf)
            if os.path.isfile(qp):
                try:
                    with open(qp, "rb") as qfh:
                        hdr = qfh.read(1024)
                    parts.append("".join(chr(b) if 32 <= b < 127 else " " for b in hdr).lower())
                except OSError:
                    pass
    return " ".join(parts)


def has_slow_heavy_appliance():
    """Return True if any running QEMU guest is a multi-minute heavy appliance (ISE/FTD/FMC/SD-WAN/WLC/etc.)."""
    try:
        entries = os.listdir("/proc")
    except OSError:
        return False
    for ent in entries:
        if not ent.isdigit():
            continue
        try:
            target = os.readlink(f"/proc/{ent}/exe")
        except OSError:
            continue
        if not re.search(r"/qemu-system-[^/]+$", target):
            continue
        ident = _proc_identity_text(ent)
        if any(tok in ident for tok in HEAVY_APPLIANCE_TOKENS):
            return True
    return False


def read_pages_sharing():
    """Return combined pages_sharing + ksm_zero_pages reclaimed by KSM."""
    try:
        sharing = int(_read_str(os.path.join(KSM_DIR, "pages_sharing"), "0"))
    except ValueError:
        sharing = 0
    try:
        zero = int(_read_str(os.path.join(KSM_DIR, "ksm_zero_pages"), "0"))
    except ValueError:
        zero = 0
    return sharing + zero


def set_run_locked(want_run, default_run):
    lock_dir = os.path.dirname(KSM_LOCK)
    os.makedirs(lock_dir, exist_ok=True)
    with open(KSM_LOCK, "a", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            if not is_ksm_switched_on(default_run):
                return
            cur = _read_str(os.path.join(KSM_DIR, "run"))
            if cur in ("2", str(want_run)):
                return
            _write_str(os.path.join(KSM_DIR, "run"), str(want_run))
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def apply_scan_rate(pages, sleep_ms):
    advisor_path = os.path.join(KSM_DIR, "advisor_mode")
    if os.path.exists(advisor_path) and "[none]" not in _read_str(advisor_path):
        _write_str(advisor_path, "none")
    _write_str(os.path.join(KSM_DIR, "pages_to_scan"), str(pages))
    _write_str(os.path.join(KSM_DIR, "sleep_millisecs"), str(sleep_ms))


def get_trigger_mtime():
    try:
        return os.stat(TRIGGER_FILE).st_mtime
    except OSError:
        return 0.0


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip())
        return 0
    if not os.path.isdir(KSM_DIR) or fcntl is None:
        return 0

    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)

    os.makedirs(os.path.dirname(BURST_LOCK), exist_ok=True)
    lock_fh = open(BURST_LOCK, "a+", encoding="utf-8")
    try:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0

    cfg = load_defaults()
    if cfg["KSM_MODE"] != "static":
        return 0

    base_pages = max(2000, cfg["KSM_PAGES_TO_SCAN"])
    base_sleep = max(1, cfg["KSM_SLEEP_MS"])
    min_qemu = cfg["KSM_IDLE_MIN_QEMU"]
    default_run = cfg["KSM_RUN"]

    last_mtime = get_trigger_mtime()
    if last_mtime == 0.0:
        last_mtime = time.time()

    burst_active = False
    zero_streak = 0
    heavy_mode = has_slow_heavy_appliance()
    last_shared_pages = read_pages_sharing()
    plateau_streak = 0
    burst_start_mono = time.monotonic()
    last_shared_mono = burst_start_mono
    print(
        f"pnet-ksm-burst: started (burst={BURST_PAGES}/{BURST_SLEEP_MS}ms, "
        f"quiet={BURST_QUIET_SEC}s, heavy_mode={heavy_mode}, base={base_pages}/{base_sleep}ms)",
        flush=True,
    )

    try:
        while not _STOP:
            cur_mtime = get_trigger_mtime()
            now_mono = time.monotonic()
            if cur_mtime > last_mtime:
                last_mtime = cur_mtime
                burst_start_mono = now_mono
                last_shared_mono = now_mono
                last_shared_pages = read_pages_sharing()
                plateau_streak = 0
                if not heavy_mode:
                    heavy_mode = has_slow_heavy_appliance()

            elapsed = now_mono - burst_start_mono
            if not heavy_mode and has_slow_heavy_appliance():
                heavy_mode = True

            if heavy_mode:
                if (now_mono - last_shared_mono) >= HEAVY_CONVERGE_WINDOW_SEC:
                    cur_shared = read_pages_sharing()
                    if (cur_shared - last_shared_pages) < HEAVY_CONVERGE_MIN_DELTA_PAGES:
                        plateau_streak += 1
                    else:
                        plateau_streak = 0
                    last_shared_pages = cur_shared
                    last_shared_mono = now_mono

                should_stop = elapsed >= HEAVY_MAX_BURST_SEC or (
                    elapsed >= HEAVY_MIN_BURST_SEC and plateau_streak >= HEAVY_PLATEAU_STREAK_REQ
                )
            else:
                should_stop = elapsed >= BURST_QUIET_SEC

            if should_stop:
                # Re-check once right before exit so concurrent triggers aren't missed
                nxt_mtime = get_trigger_mtime()
                if nxt_mtime > last_mtime:
                    last_mtime = nxt_mtime
                    burst_start_mono = time.monotonic()
                    last_shared_mono = burst_start_mono
                    last_shared_pages = read_pages_sharing()
                    plateau_streak = 0
                    if not heavy_mode:
                        heavy_mode = has_slow_heavy_appliance()
                    continue
                break

            qcnt = qemu_count()
            if qcnt == 0:
                zero_streak += 1
                if zero_streak >= 2:
                    break
            else:
                zero_streak = 0

            # Only burst when KSM is enabled in UI and enough guests are running
            need_run = (min_qemu < 2 and qcnt >= 1) or (qcnt >= min_qemu)
            if need_run and is_ksm_switched_on(default_run):
                if not burst_active:
                    apply_scan_rate(BURST_PAGES, BURST_SLEEP_MS)
                    burst_active = True
                set_run_locked(1, default_run)

            time.sleep(POLL_SEC)
    finally:
        if burst_active:
            apply_scan_rate(base_pages, base_sleep)
        if qemu_count() == 0 and os.access(KSM_TUNE_SCRIPT, os.X_OK):
            subprocess.run([KSM_TUNE_SCRIPT, "idle-check"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(
            f"pnet-ksm-burst: settled (restored pages_to_scan={base_pages}, "
            f"sleep_millisecs={base_sleep})",
            flush=True,
        )
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        lock_fh.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
