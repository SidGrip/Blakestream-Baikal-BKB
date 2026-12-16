#!/bin/sh
# On-device firmware helper for the BK-B STM32 bridge, invoked by the web Dev
# Tools "Firmware" tab through a narrow sudoers entry. Runs as root because the
# reversible DFU flasher needs GPIO + USB access. Writes target ONLY the chip's
# application flash; the ROM bootloader is never touched (chip stays recoverable).
# Public entry points are detached start-job operations plus abort-job for a
# still-read-only verify. The run-job verb is the wrapper's internal worker;
# legacy synchronous flash verbs are deliberately unsupported because they
# bypassed durable job state and restart gating.
set -u
umask 027
cd / || exit 1
FW=/opt/scripta/firmware
DFU="$FW/dfu_flash.py"
STOCK="$FW/stock.bin"
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM="$FW/custom.bin"
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
LEGACY_V1_MD5=0e8467eddabf589ad94549a8d572c759
CUSTOM_V2="$FW/custom-v2.bin"
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
PY=/usr/bin/python
RUNDIR=/run/blakestream-firmware
PROG=$RUNDIR/bkb-firmware-progress.log
LOCK=$RUNDIR/bkb-firmware.lock
PIDFILE=$RUNDIR/bkb-firmware.pid
META=$RUNDIR/bkb-firmware-meta.env
RESULT=$RUNDIR/bkb-firmware-result.env
PHASE=$RUNDIR/bkb-firmware-phase
ABORT=$RUNDIR/bkb-firmware-abort
VERIFY_CLEANUP=$RUNDIR/bkb-firmware-verify-cleanup
APPLIED=$RUNDIR/bkb-firmware-result-applied
APPLY_LOCK=$RUNDIR/bkb-firmware-apply.lock
START_LOCK=$RUNDIR/bkb-firmware-start.lock
LAUNCH_LOCK=/var/run/blakestream-miner-restart.lock
EMERGENCY_HOLD=$RUNDIR/bkb-firmware-emergency-hold
FIRSTBOOT_ACTIVE=$RUNDIR/bkb-firstboot-active
FIRSTBOOT_BOOT_DONE=$RUNDIR/bkb-boot-check.done
RECOVERY_DIR=/var/lib/blakestream-firstboot
RECOVERY_REQUIRED=$RECOVERY_DIR/firmware-recovery-required
SWAP_PENDING=$RECOVERY_DIR/hardware-swap.pending
FIRSTBOOT_PENDING=$RECOVERY_DIR/firmware-firstboot.pending
FIRSTBOOT_RESULT=$RECOVERY_DIR/result.json
BRIDGE_GLOBAL_READY=$FW/BRIDGE_GLOBAL_V1_READY
BRIDGE_GLOBAL_OLD_READY=$FW/BRIDGE_GLOBAL_V11_READY
BRIDGE_MULTI_ALGO_READY=$FW/BRIDGE_MULTI_ALGO_V2_READY
ETC=/opt/scripta/etc
IDENTITY=$ETC/bkb-firmware-identity.json
SCRIPTA_CONF=$ETC/scripta.conf
SELF=/opt/scripta/bin/bkb-firmware.sh

# Start a fresh, www-data-readable progress log for the Dev Tools terminal
# overlay; dfu_flash.py output is written/tee'd here live (python -u).
fw_ensure_run() {
    /bin/sh /opt/scripta/bin/prepare-runtime-dir.sh || return 1
    [ -d "$RUNDIR" ] && [ ! -L "$RUNDIR" ] || return 1
    [ "$(stat -c '%u:%g:%a' "$RUNDIR" 2>/dev/null || echo unsafe)" = '0:33:750' ] || return 1
    if [ ! -f "$APPLY_LOCK" ] || [ -L "$APPLY_LOCK" ]; then
        rm -f -- "$APPLY_LOCK" || return 1
        ( : > "$APPLY_LOCK" ) 2>/dev/null || return 1
        chown root:www-data "$APPLY_LOCK" || return 1
        chmod 0660 "$APPLY_LOCK" || return 1
    fi
}

fwprog_start() {
    fw_ensure_run || return 1
    # Publish a new inode for every operation. Never truncate an inode that
    # could have survived from an older, less strictly protected runtime.
    rm -f -- "$PROG" || return 1
    ( : > "$PROG" ) 2>/dev/null || return 1
    chown root:www-data "$PROG"
    chmod 0640 "$PROG"
}

fwprog_note() {
    fw_ensure_run || return 1
    printf '%s\n' "$*" >> "$PROG" 2>/dev/null || true
}

fw_set_phase() {
    fw_ensure_run || return 1
    tmp="$(mktemp "$RUNDIR/.phase.tmp.XXXXXX")" || return 1
    printf '%s\n' "$1" > "$tmp" || { rm -f -- "$tmp"; return 1; }
    chown root:www-data "$tmp"
    chmod 0640 "$tmp"
    mv -f -- "$tmp" "$PHASE"
    ( : >> "$LOCK" ) 2>/dev/null || return 1
    chown root:www-data "$LOCK"
    chmod 0640 "$LOCK"
}

fw_pid_running() {
    pid="${1:-}"
    [ -n "$pid" ] || return 1
    case "$pid" in *[!0-9]*|'') return 1;; esac
    [ -d "/proc/$pid" ]
}

fw_current_pid() {
    [ -f "$PIDFILE" ] || return 1
    head -n 1 "$PIDFILE" 2>/dev/null | tr -dc '0-9'
}

fw_write_pid() {
    pid_val="$1"
    pid_tmp="$(mktemp "$(dirname "$PIDFILE")/.pid.tmp.XXXXXX")" || return 1
    printf '%s\n' "$pid_val" > "$pid_tmp" || { rm -f -- "$pid_tmp"; return 1; }
    chown root:www-data "$pid_tmp" || { rm -f -- "$pid_tmp"; return 1; }
    chmod 0640 "$pid_tmp" || { rm -f -- "$pid_tmp"; return 1; }
    mv -f -- "$pid_tmp" "$PIDFILE" || { rm -f -- "$pid_tmp"; return 1; }
}

fw_emergency_hold_active() {
    em_hold="${EMERGENCY_HOLD:-${RUNDIR:-/run/blakestream-firmware}/bkb-firmware-emergency-hold}"
    em_phase="${PHASE:-${RUNDIR:-/run/blakestream-firmware}/bkb-firmware-phase}"
    if [ -e "$em_hold" ] || [ -L "$em_hold" ]; then
        return 0
    fi
    if [ -f "$em_phase" ] && [ ! -L "$em_phase" ]; then
        hold_phase="$(head -n 1 "$em_phase" 2>/dev/null || true)"
        [ "$hold_phase" = "hold-failed" ] && return 0
    fi
    return 1
}

fw_cleanup_if_stale() {
    pid="$(fw_current_pid 2>/dev/null || true)"
    if fw_pid_running "$pid"; then
        return 0
    fi
    if fw_emergency_hold_active; then
        return 0
    fi
    if [ -f "$LOCK" ]; then
        now="$(date +%s)"
        mt="$(stat -c '%Y' "$LOCK" 2>/dev/null || echo 0)"
        age=$((now - mt))
        if [ "$age" -gt 1200 ]; then
            rm -f "$LOCK" "$PIDFILE" "$META" "$PHASE" "$ABORT" "$VERIFY_CLEANUP" 2>/dev/null || true
        fi
    fi
}

fw_active() {
    fw_cleanup_if_stale
    pid="$(fw_current_pid 2>/dev/null || true)"
    if fw_pid_running "$pid"; then
        return 0
    fi
    if fw_emergency_hold_active; then
        # Emergency hold keeps mining stopped permanently until verified
        # reconciliation, but must still allow an operator Verify/Flash job.
        return 1
    fi
    if [ -f "$LOCK" ]; then
        now="$(date +%s)"
        mt="$(stat -c '%Y' "$LOCK" 2>/dev/null || echo 0)"
        [ $((now - mt)) -le 1200 ] && return 0
    fi
    return 1
}

fw_result_write() {
    res_op="$1"; res_ok="$2"; res_rc="$3"; res_started="$4"; res_finished="$5"; res_chip_md5="${6:-}"; res_message="${7:-}"; res_extra="${8:-}"
    res_job_id="${BKB_JOB_ID:-}"
    if [ -z "$res_job_id" ] && [ -f "$META" ]; then
        res_job_id="$(sed -n 's/^job_id=//p' "$META" 2>/dev/null | head -n 1)"
    fi
    res_tmp="$(mktemp "$RUNDIR/.result.tmp.XXXXXX")" || return 1
    {
        echo "op=$res_op"
        [ -n "$res_job_id" ] && echo "job_id=$res_job_id"
        echo "ok=$res_ok"
        echo "exit_code=$res_rc"
        echo "started_at=$res_started"
        echo "finished_at=$res_finished"
        echo "elapsed=$((res_finished - res_started))"
        [ -n "$res_chip_md5" ] && echo "chip_md5=$res_chip_md5"
        [ -n "$res_message" ] && echo "message=$res_message"
        [ -n "$res_extra" ] && echo "$res_extra"
        true
    } > "$res_tmp" || { rm -f -- "$res_tmp"; return 1; }
    chown root:www-data "$res_tmp"
    chmod 0640 "$res_tmp"
    mv -f -- "$res_tmp" "$RESULT"
}

fw_mark_bridge_global_ready() {
    cap_op="${1:-flash-custom}"
    cap_digest="${2:-$CUSTOM_MD5}"
    cap_label="CUSTOM V1"
    case "$cap_op" in
      flash-custom-v2) cap_label="CUSTOM V2" ;;
    esac
    cap_tmp="$BRIDGE_GLOBAL_READY.$$"
    {
        echo "bridge_firmware=$cap_label"
        echo "chip_md5=$cap_digest"
    } > "$cap_tmp" || return 1
    chown root:root "$cap_tmp" 2>/dev/null || true
    chmod 0644 "$cap_tmp" 2>/dev/null || true
    fw_fsync_file "$cap_tmp" || { rm -f -- "$cap_tmp"; return 1; }
    mv "$cap_tmp" "$BRIDGE_GLOBAL_READY" || { rm -f -- "$cap_tmp"; return 1; }
    if [ "$cap_label" = "CUSTOM V2" ]; then
        cap_multi_ready="${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}"
        cap_mtmp="$cap_multi_ready.$$"
        {
            echo "bridge_firmware=$cap_label"
            echo "chip_md5=$cap_digest"
        } > "$cap_mtmp" || { rm -f -- "$cap_mtmp" "$BRIDGE_GLOBAL_READY"; return 1; }
        chown root:root "$cap_mtmp" 2>/dev/null || true
        chmod 0644 "$cap_mtmp" 2>/dev/null || true
        fw_fsync_file "$cap_mtmp" || { rm -f -- "$cap_mtmp" "$BRIDGE_GLOBAL_READY"; return 1; }
        mv "$cap_mtmp" "$cap_multi_ready" || { rm -f -- "$cap_mtmp" "$BRIDGE_GLOBAL_READY"; return 1; }
    fi
    rm -f -- "$BRIDGE_GLOBAL_OLD_READY" 2>/dev/null || true
    fw_fsync_dir "$FW" || { rm -f -- "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}"; return 1; }
}

fw_fsync_file() {
    "$PY" -E -s -c 'import sys; sys.path = [p for p in sys.path if p not in ("", ".")]; import os; fd=os.open(sys.argv[1], os.O_RDONLY); os.fsync(fd); os.close(fd)' "$1"
}

fw_fsync_dir() {
    "$PY" -E -s -c 'import sys; sys.path = [p for p in sys.path if p not in ("", ".")]; import os; fd=os.open(sys.argv[1], os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)); os.fsync(fd); os.close(fd)' "$1"
}

fw_mark_recovery_required() {
    [ -d "$RECOVERY_DIR" ] && [ ! -L "$RECOVERY_DIR" ] || return 1
    recovery_tmp="$(mktemp "$RECOVERY_DIR/.firmware-recovery-required.XXXXXX")" || return 1
    {
        echo "recovery_required=1"
        echo "operation=$1"
        echo "recorded_at=$(date +%s)"
    } > "$recovery_tmp" || { rm -f -- "$recovery_tmp"; return 1; }
    chown root:root "$recovery_tmp" || { rm -f -- "$recovery_tmp"; return 1; }
    chmod 0600 "$recovery_tmp" || { rm -f -- "$recovery_tmp"; return 1; }
    fw_fsync_file "$recovery_tmp" || { rm -f -- "$recovery_tmp"; return 1; }
    mv -f -- "$recovery_tmp" "$RECOVERY_REQUIRED" || { rm -f -- "$recovery_tmp"; return 1; }
    fw_fsync_dir "$RECOVERY_DIR"
}

fw_clear_recovery_required() {
    # Single-owner atomic unlink + parent dir fsync matching dfu_flash.py,
    # keeping RECOVERY_REQUIRED intact if directory durability cannot be proven.
    "${HELPER_PY:-$PY}" -E -s -c '
import os, stat, sys
sys.path = [p for p in sys.path if p not in ("", ".")]
rec_dir, rec_path = sys.argv[1], sys.argv[2]
try:
    if os.path.lexists(rec_path):
        parent = os.lstat(rec_dir)
        info = os.lstat(rec_path)
        if (stat.S_ISLNK(parent.st_mode) or not stat.S_ISDIR(parent.st_mode) or
                not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            sys.exit(1)
        if os.geteuid() == 0 and (parent.st_uid != 0 or stat.S_IMODE(parent.st_mode) & 0o022 or info.st_uid != 0):
            sys.exit(1)
        os.unlink(rec_path)
    dfd = os.open(rec_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
except Exception:
    sys.exit(1)
' "$RECOVERY_DIR" "$RECOVERY_REQUIRED" || {
        fw_mark_recovery_required clear-fsync-failed >/dev/null 2>&1 || true
        return 1
    }
    [ ! -e "$RECOVERY_REQUIRED" ] && [ ! -L "$RECOVERY_REQUIRED" ]
}

fw_clear_bridge_capability() {
    # The first restart precedes the web result handler. Invalidate its old
    # identity now so a cached CUSTOM record cannot authorize saved Index
    # overrides or mixed algorithms after the bridge has been replaced.
    rm -f -- "$BRIDGE_GLOBAL_READY" "$BRIDGE_GLOBAL_OLD_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$IDENTITY" || return 1
    [ ! -e "$BRIDGE_GLOBAL_READY" ] && [ ! -L "$BRIDGE_GLOBAL_READY" ] || return 1
    [ ! -e "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" ] && [ ! -L "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" ] || return 1
    fw_fsync_dir "$FW" || return 1
    fw_fsync_dir "$(dirname "$IDENTITY")"
}

fw_read_verified_marker_digest() {
    # Validate root-owned custom capability markers strictly: if ANY custom
    # marker file is present (even corrupt/mismatched/duplicate-key/legacy-only),
    # NEVER fall back to a cached Stock result.json. Require unique matching
    # bridge_firmware + chip_md5 fields, recognized custom digest, and V1/V2 pair
    # agreement. Stock fallback uses the exact same controller-binding & boot-done
    # checks as firmware-firstboot.py, and never returns cached identity during an
    # active emergency hold.
    if [ "${BKB_PRE_EMERGENCY:-0}" = "1" ]; then
        return 0
    fi
    if command -v fw_emergency_hold_active >/dev/null 2>&1; then
        if fw_emergency_hold_active; then
            return 0
        fi
    else
        em_hold="${EMERGENCY_HOLD:-${RUNDIR:-/run/blakestream-firmware}/bkb-firmware-emergency-hold}"
        em_phase="${PHASE:-${RUNDIR:-/run/blakestream-firmware}/bkb-firmware-phase}"
        if [ -e "$em_hold" ] || [ -L "$em_hold" ]; then
            return 0
        fi
        if [ -f "$em_phase" ] && [ ! -L "$em_phase" ] && \
           [ "$(head -n 1 "$em_phase" 2>/dev/null || true)" = "hold-failed" ]; then
            return 0
        fi
    fi
    m_v1="$BRIDGE_GLOBAL_READY"
    m_v2="${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}"
    m_old="$BRIDGE_GLOBAL_OLD_READY"
    fb_res="${FIRSTBOOT_RESULT:-${RECOVERY_DIR:-/var/lib/blakestream-firstboot}/result.json}"
    boot_done="${BOOT_DONE:-${RUNDIR:-/run/blakestream-firmware}/bkb-boot-check.done}"
    "${HELPER_PY:-$PY}" -E -s -c '
import json, os, stat, sys
sys.path = [p for p in sys.path if p not in ("", ".")]
(m_v1, m_v2, m_old, fb_res, boot_done,
 stock_md5, v1_md5, v1_leg_md5, v2_md5, v2_dev_md5) = sys.argv[1:11]
stock_md5 = stock_md5.lower()
v1_set = set((v1_md5.lower(), v1_leg_md5.lower()))
v2_set = set((v2_md5.lower(), v2_dev_md5.lower()))
str_types = (type(""), type(u""))

def valid_hw(raw):
    if not raw or not isinstance(raw, str_types):
        return None
    v = raw.strip().lower()
    if len(v) < 8 or len(v) > 64 or not all(c in "0123456789abcdef" for c in v) or set(v) == set("0"):
        return None
    return v

def read_cid():
    for path, prefix in (("/sys/class/sunxi_info/sys_info", "sunxi_chipid"), ("/proc/cpuinfo", "serial")):
        try:
            with open(path, "r") as h:
                for line in h:
                    if ":" not in line:
                        continue
                    k, v = line.split(":", 1)
                    if k.strip().lower() == prefix:
                        cid = valid_hw(v)
                        if cid:
                            return cid
        except (IOError, OSError):
            pass
    return None

def read_marker(path):
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size <= 0 or st.st_size > 4096:
        return None
    if os.geteuid() == 0 and (st.st_uid != 0 or (st.st_mode & 0o022)):
        return None
    fields = {}
    try:
        with open(path, "r") as h:
            for raw_line in h:
                line = raw_line.strip()
                if not line or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k in ("chip_md5", "bridge_firmware"):
                    if k in fields:
                        return None
                    fields[k] = v
    except (IOError, OSError):
        return None
    d = fields.get("chip_md5", "").lower()
    lbl = fields.get("bridge_firmware", "")
    if len(d) != 32 or not all(c in "0123456789abcdef" for c in d) or not lbl:
        return None
    return (d, lbl)

def boot_done_ok():
    try:
        st = os.lstat(boot_done)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 16384:
            return False
        if os.geteuid() == 0 and st.st_uid != 0:
            return False
        with open(boot_done, "r") as h:
            rec = json.load(h)
        return isinstance(rec, dict) and rec.get("done") is True and rec.get("ok") is True
    except Exception:
        return False

if any(os.path.lexists(mp) for mp in (m_v1, m_v2, m_old)):
    if os.path.lexists(m_old) or not os.path.lexists(m_v1):
        sys.exit(0)
    r1 = read_marker(m_v1)
    if r1 is None:
        sys.exit(0)
    d1, l1 = r1
    if d1 in v1_set:
        if l1 == "CUSTOM V1" and not os.path.lexists(m_v2):
            sys.stdout.write(d1 + "\n")
    elif d1 in v2_set:
        if l1 == "CUSTOM V2" and os.path.lexists(m_v2):
            r2 = read_marker(m_v2)
            if r2 is not None and r2 == (d1, "CUSTOM V2"):
                sys.stdout.write(d1 + "\n")
    sys.exit(0)

if os.path.lexists(fb_res):
    try:
        st = os.lstat(fb_res)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 65536:
            sys.exit(0)
        if os.geteuid() == 0 and st.st_uid != 0:
            sys.exit(0)
        with open(fb_res, "r") as h:
            rec = json.load(h)
        if not isinstance(rec, dict):
            sys.exit(0)
        cur_cid = read_cid()
        saved_cid = valid_hw(rec.get("controller_id"))
        if cur_cid and saved_cid:
            if saved_cid != cur_cid:
                sys.exit(0)
        elif not cur_cid and not saved_cid:
            if not boot_done_ok():
                sys.exit(0)
        else:
            sys.exit(0)
        if (rec.get("ok") is True and
                not rec.get("recovery_required") and not rec.get("reset_failed") and
                not rec.get("mixed_cleanup_error") and
                rec.get("identity") == "STOCK" and
                str(rec.get("chip_md5", "")).lower() == stock_md5):
            sys.stdout.write(stock_md5 + "\n")
    except Exception:
        pass
' "$m_v1" "$m_v2" "$m_old" "$fb_res" "$boot_done" \
  "${STOCK_MD5:-d5f844be2952fd713717a71a67e2be61}" \
  "${CUSTOM_MD5:-18babe0c4c67d9146e230f9dc423f2f2}" \
  "${LEGACY_V1_MD5:-0e8467eddabf589ad94549a8d572c759}" \
  "${CUSTOM_V2_MD5:-f3970aba479665c8677b75135eb2698b}" \
  "${CUSTOM_V2_DEV_MD5:-baaa6c44cafaa87ebbf0ebc34804fb2b}" 2>/dev/null || true
    return 0
}

fw_firstboot_result_needs_reconcile() {
    # Exact parity with firmware-firstboot.py check_required() + determine_reconcile_reason():
    # returns 0 when reconciliation is still required, 1 when controller/bridge binding is clean.
    if fw_emergency_hold_active; then
        return 0
    fi
    fb_res="${FIRSTBOOT_RESULT:-${RECOVERY_DIR:-/var/lib/blakestream-firstboot}/result.json}"
    fb_pending="${FIRSTBOOT_PENDING:-${RECOVERY_DIR:-/var/lib/blakestream-firstboot}/firmware-firstboot.pending}"
    boot_done="${BOOT_DONE:-${RUNDIR:-/run/blakestream-firmware}/bkb-boot-check.done}"
    m_v1="$BRIDGE_GLOBAL_READY"
    m_v2="${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}"
    m_old="$BRIDGE_GLOBAL_OLD_READY"
    "${HELPER_PY:-$PY}" -E -s -c '
import json, os, stat, sys
sys.path = [p for p in sys.path if p not in ("", ".")]
fb_res, fb_pending, boot_done, m_v1, m_v2, m_old = sys.argv[1:7]
str_types = (type(""), type(u""))

def valid_hw(raw):
    if not raw or not isinstance(raw, str_types):
        return None
    v = raw.strip().lower()
    if len(v) < 8 or len(v) > 64 or not all(c in "0123456789abcdef" for c in v) or set(v) == set("0"):
        return None
    return v

def read_cid():
    for path, prefix in (("/sys/class/sunxi_info/sys_info", "sunxi_chipid"), ("/proc/cpuinfo", "serial")):
        try:
            with open(path, "r") as h:
                for line in h:
                    if ":" not in line:
                        continue
                    k, v = line.split(":", 1)
                    if k.strip().lower() == prefix:
                        cid = valid_hw(v)
                        if cid:
                            return cid
        except (IOError, OSError):
            pass
    return None

def boot_done_ok():
    try:
        st = os.lstat(boot_done)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 16384:
            return False
        if os.geteuid() == 0 and st.st_uid != 0:
            return False
        with open(boot_done, "r") as h:
            rec = json.load(h)
        return isinstance(rec, dict) and rec.get("done") is True and rec.get("ok") is True
    except Exception:
        return False

has_custom = any(os.path.lexists(mp) for mp in (m_v1, m_v2, m_old))
if not os.path.lexists(fb_res):
    if os.path.lexists(fb_pending) or has_custom:
        sys.exit(0)
    sys.exit(1)

try:
    st = os.lstat(fb_res)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 65536:
        sys.exit(0)
    if os.geteuid() == 0 and st.st_uid != 0:
        sys.exit(0)
    with open(fb_res, "r") as h:
        rec = json.load(h)
    if not isinstance(rec, dict):
        sys.exit(0)
    if rec.get("recovery_required") or rec.get("reset_failed") or rec.get("mixed_cleanup_error"):
        sys.exit(0)
    cur_cid = read_cid()
    saved_cid = valid_hw(rec.get("controller_id"))
    if cur_cid and saved_cid and saved_cid == cur_cid:
        if (rec.get("ok") is True or
                (rec.get("reason") != "hardware_swap" and not has_custom)):
            sys.exit(1)
        sys.exit(0)
    if not cur_cid and not saved_cid:
        if rec.get("ok") is True and boot_done_ok():
            sys.exit(1)
        if rec.get("ok") is False and rec.get("reason") == "firstboot" and not has_custom:
            sys.exit(1)
        sys.exit(0)
    sys.exit(0)
except Exception:
    sys.exit(0)
' "$fb_res" "$fb_pending" "$boot_done" "$m_v1" "$m_v2" "$m_old" 2>/dev/null
}

fw_restore_verified_capability() {
    cap_restored="${1:-}"
    [ -n "$cap_restored" ] || return 0
    cap_v2_md5="${CUSTOM_V2_MD5:-f3970aba479665c8677b75135eb2698b}"
    cap_v2_dev_md5="${CUSTOM_V2_DEV_MD5:-baaa6c44cafaa87ebbf0ebc34804fb2b}"
    cap_v1_md5="${CUSTOM_MD5:-18babe0c4c67d9146e230f9dc423f2f2}"
    cap_v1_legacy_md5="${LEGACY_V1_MD5:-0e8467eddabf589ad94549a8d572c759}"
    case "$cap_restored" in
      "$cap_v2_md5"|"$cap_v2_dev_md5"|"$cap_v1_md5"|"$cap_v1_legacy_md5")
        [ -f "$FW/ENCODER_READY" ] && [ ! -L "$FW/ENCODER_READY" ] || return 1
        ;;
    esac
    case "$cap_restored" in
      "$cap_v2_md5") fw_mark_bridge_global_ready flash-custom-v2 "$cap_v2_md5" ;;
      "$cap_v2_dev_md5") fw_mark_bridge_global_ready flash-custom-v2 "$cap_v2_dev_md5" ;;
      "$cap_v1_md5") fw_mark_bridge_global_ready flash-custom "$cap_v1_md5" ;;
      "$cap_v1_legacy_md5") fw_mark_bridge_global_ready flash-custom "$cap_v1_legacy_md5" ;;
      "${STOCK_MD5:-d5f844be2952fd713717a71a67e2be61}") return 0 ;;
      *) return 1 ;;
    esac
}

fw_write_verified_identity() {
    id_label="$1"
    id_digest="$2"
    id_path="${IDENTITY:-$ETC/bkb-firmware-identity.json}"
    "${HELPER_PY:-$PY}" -E -s -c '
import json, os, pwd, sys, tempfile, time
sys.path = [p for p in sys.path if p not in ("", ".")]
if os.geteuid() == 0:
    pw = pwd.getpwnam("www-data")
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    if (os.getuid() != pw.pw_uid or os.geteuid() != pw.pw_uid or
            os.getgid() != pw.pw_gid or os.getegid() != pw.pw_gid or
            os.getgroups() != []):
        sys.exit(1)
path, label, digest = sys.argv[1], sys.argv[2], sys.argv[3]
parent = os.path.dirname(path)
fd, tmp = tempfile.mkstemp(prefix=".bkb-fw-id.", dir=parent)
try:
    with os.fdopen(fd, "w") as handle:
        json.dump({"identity": label, "chip_md5": digest, "at": int(time.time())}, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
        os.fchmod(handle.fileno(), 0o664)
    os.rename(tmp, path)
    dfd = os.open(parent, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
except Exception:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    sys.exit(1)
' "$id_path" "$id_label" "$id_digest"
}

fw_label_for_digest() {
    lbl_dig="$(printf '%s' "${1:-}" | tr 'A-F' 'a-f')"
    case "$lbl_dig" in
      "${STOCK_MD5:-d5f844be2952fd713717a71a67e2be61}") printf 'STOCK\n' ;;
      "${CUSTOM_MD5:-18babe0c4c67d9146e230f9dc423f2f2}"|"${LEGACY_V1_MD5:-0e8467eddabf589ad94549a8d572c759}") printf 'CUSTOM V1\n' ;;
      "${CUSTOM_V2_MD5:-f3970aba479665c8677b75135eb2698b}"|"${CUSTOM_V2_DEV_MD5:-baaa6c44cafaa87ebbf0ebc34804fb2b}") printf 'CUSTOM V2\n' ;;
      *) return 1 ;;
    esac
}

fw_write_verified_identity_for_digest() {
    id_dig="$(printf '%s' "${1:-}" | tr 'A-F' 'a-f')"
    [ -n "$id_dig" ] || return 0
    case "$id_dig" in
      "${STOCK_MD5:-d5f844be2952fd713717a71a67e2be61}") fw_write_verified_identity "STOCK" "$id_dig" ;;
      "${CUSTOM_MD5:-18babe0c4c67d9146e230f9dc423f2f2}"|"${LEGACY_V1_MD5:-0e8467eddabf589ad94549a8d572c759}") fw_write_verified_identity "CUSTOM V1" "$id_dig" ;;
      "${CUSTOM_V2_MD5:-f3970aba479665c8677b75135eb2698b}"|"${CUSTOM_V2_DEV_MD5:-baaa6c44cafaa87ebbf0ebc34804fb2b}") fw_write_verified_identity "CUSTOM V2" "$id_dig" ;;
      *) return 1 ;;
    esac
}

fw_set_adjustable_clocks() {
    adj_val="${1:-0}"
    conf_path="${SCRIPTA_CONF:-$ETC/scripta.conf}"
    "${HELPER_PY:-$PY}" -E -s -c '
import json, os, pwd, stat, sys, tempfile
sys.path = [p for p in sys.path if p not in ("", ".")]
if os.geteuid() == 0:
    pw = pwd.getpwnam("www-data")
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    if (os.getuid() != pw.pw_uid or os.geteuid() != pw.pw_uid or
            os.getgid() != pw.pw_gid or os.getegid() != pw.pw_gid or
            os.getgroups() != []):
        sys.exit(1)
path, raw_val = sys.argv[1], sys.argv[2]
if not os.path.lexists(path):
    sys.exit(1)
MAX_BYTES = 262144
flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
rfd = os.open(path, flags)
owned = True
try:
    info = os.fstat(rfd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
        sys.exit(1)
    orig_mode = stat.S_IMODE(info.st_mode) or 0o664
    handle = os.fdopen(rfd, "r")
    owned = False
    with handle:
        raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            sys.exit(1)
        data = json.loads(raw)
finally:
    if owned:
        try:
            os.close(rfd)
        except OSError:
            pass
if not isinstance(data, dict):
    sys.exit(1)
want = (raw_val == "1")
if data.get("userAdjustableClocks") is want:
    sys.exit(0)
data["userAdjustableClocks"] = want
parent = os.path.dirname(path)
fd, tmp = tempfile.mkstemp(prefix=".scripta-conf.tmp.", dir=parent)
try:
    with os.fdopen(fd, "w") as out:
        json.dump(data, out, indent=2, sort_keys=True)
        out.write("\n")
        out.flush()
        os.fchmod(out.fileno(), orig_mode)
        os.fsync(out.fileno())
    os.rename(tmp, path)
    dfd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
except Exception:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    sys.exit(1)
' "$conf_path" "$adj_val"
}

fw_sync_verified_capability() {
    # Exit codes:
    #   0 = synced cleanly (markers, mixed cleanup, identity, swap clear)
    #   2 = custom chip without ENCODER_READY; markers + mixed + clocks confirmed cleared
    #   3 = unrecognized (UNKNOWN) chip; markers + mixed + clocks confirmed cleared
    #   4 = sync failed after markers confirmed cleared (keep miner stopped)
    #   5 = capability markers could not be confirmed cleared (keep miner stopped)
    sync_digest="$(printf '%s' "${1:-}" | tr 'A-F' 'a-f')"
    sync_v2="${CUSTOM_V2_MD5:-f3970aba479665c8677b75135eb2698b}"
    sync_v2_dev="${CUSTOM_V2_DEV_MD5:-baaa6c44cafaa87ebbf0ebc34804fb2b}"
    sync_v1="${CUSTOM_MD5:-18babe0c4c67d9146e230f9dc423f2f2}"
    sync_v1_legacy="${LEGACY_V1_MD5:-0e8467eddabf589ad94549a8d572c759}"
    sync_stock="${STOCK_MD5:-d5f844be2952fd713717a71a67e2be61}"
    sync_multi="${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}"
    prev_digest="$(fw_read_verified_marker_digest)"
    swap_file="${SWAP_PENDING:-${RECOVERY_DIR:-/var/lib/blakestream-firstboot}/hardware-swap.pending}"
    had_swap=0
    if [ -e "$swap_file" ] || [ -L "$swap_file" ]; then
        had_swap=1
    fi
    had_pre_emergency_marker=0
    for zm_v in "$BRIDGE_GLOBAL_READY" "$sync_multi" "$BRIDGE_GLOBAL_OLD_READY"; do
        if [ -L "$zm_v" ] || { [ -e "$zm_v" ] && { [ ! -f "$zm_v" ] || [ ! -s "$zm_v" ]; }; }; then
            had_pre_emergency_marker=1
            break
        fi
    done
    had_reconcile_hold=0
    if [ "$had_swap" -eq 1 ] || [ "$had_pre_emergency_marker" -eq 1 ] || fw_firstboot_result_needs_reconcile; then
        had_reconcile_hold=1
    fi
    is_custom=0
    case "$sync_digest" in
      "$sync_v2"|"$sync_v2_dev"|"$sync_v1"|"$sync_v1_legacy") is_custom=1 ;;
    esac
    # Crash-consistent transition protocol: establish a durable transition hold
    # BEFORE modifying any capability markers, identity, clocks, or assignments
    # so a power cut mid-Verify cannot leave partial state behind a cached binding.
    if ! fw_mark_swap_pending "manual verify transition in progress"; then
        return 4
    fi
    if [ "$is_custom" -eq 1 ] && { [ ! -f "$FW/ENCODER_READY" ] || [ -L "$FW/ENCODER_READY" ]; }; then
        fw_clear_bridge_capability || return 5
        fw_clear_experimental_clock_options || return 4
        fw_reset_clock_rules_base || return 4
        fw_clear_mixed_board_assignments || return 4
        fw_set_adjustable_clocks 0 || return 4
        fw_record_verify_rejected "$sync_digest" "Clock encoder is not ready; adjustable clocks remain disabled" || return 4
        if [ "$had_swap" -eq 0 ] && [ "$had_pre_emergency_marker" -eq 0 ]; then
            rm -f -- "$swap_file" && fw_fsync_dir "${RECOVERY_DIR:-/var/lib/blakestream-firstboot}" || return 4
        fi
        return 2
    fi
    if [ "$sync_digest" = "$sync_v2" ]; then
        if [ "$prev_digest" != "$sync_digest" ] || [ "$had_reconcile_hold" -eq 1 ]; then
            fw_clear_experimental_clock_options || { fw_clear_bridge_capability && return 4 || return 5; }
            fw_reset_clock_rules_base || { fw_clear_bridge_capability && return 4 || return 5; }
        fi
        rm -f -- "$BRIDGE_GLOBAL_OLD_READY" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_mark_bridge_global_ready flash-custom-v2 "$sync_digest" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_write_verified_identity "CUSTOM V2" "$sync_digest" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_clear_swap_pending "CUSTOM V2" "$sync_digest" "manual_verify" || { fw_clear_bridge_capability && return 4 || return 5; }
        return 0
    fi
    if [ "$sync_digest" = "$sync_v2_dev" ]; then
        if [ "$prev_digest" != "$sync_digest" ] || [ "$had_reconcile_hold" -eq 1 ]; then
            fw_clear_experimental_clock_options || { fw_clear_bridge_capability && return 4 || return 5; }
            fw_reset_clock_rules_base || { fw_clear_bridge_capability && return 4 || return 5; }
        fi
        rm -f -- "$BRIDGE_GLOBAL_OLD_READY" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_mark_bridge_global_ready flash-custom-v2 "$sync_digest" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_write_verified_identity "CUSTOM V2" "$sync_digest" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_clear_swap_pending "CUSTOM V2" "$sync_digest" "manual_verify" || { fw_clear_bridge_capability && return 4 || return 5; }
        return 0
    fi
    if [ "$sync_digest" = "$sync_v1" ] || [ "$sync_digest" = "$sync_v1_legacy" ]; then
        if [ "$prev_digest" != "$sync_digest" ] || [ "$had_reconcile_hold" -eq 1 ]; then
            fw_clear_experimental_clock_options || { fw_clear_bridge_capability && return 4 || return 5; }
            fw_reset_clock_rules_base || { fw_clear_bridge_capability && return 4 || return 5; }
        fi
        fw_clear_mixed_board_assignments || { fw_clear_bridge_capability && return 4 || return 5; }
        rm -f -- "$sync_multi" "$BRIDGE_GLOBAL_OLD_READY" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_mark_bridge_global_ready flash-custom "$sync_digest" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_write_verified_identity "CUSTOM V1" "$sync_digest" || { fw_clear_bridge_capability && return 4 || return 5; }
        fw_clear_swap_pending "CUSTOM V1" "$sync_digest" "manual_verify" || { fw_clear_bridge_capability && return 4 || return 5; }
        return 0
    fi
    fw_clear_bridge_capability || return 5
    if [ "$sync_digest" = "$sync_stock" ]; then
        fw_clear_experimental_clock_options || return 4
        fw_reset_clock_rules_base || return 4
        fw_clear_mixed_board_assignments || return 4
        fw_write_verified_identity "STOCK" "$sync_digest" || return 4
        fw_set_adjustable_clocks 0 || return 4
        fw_clear_swap_pending "STOCK" "$sync_digest" "manual_verify" || return 4
        return 0
    fi
    fw_clear_experimental_clock_options || return 4
    fw_reset_clock_rules_base || return 4
    fw_clear_mixed_board_assignments || return 4
    fw_set_adjustable_clocks 0 || return 4
    fw_record_verify_rejected "$sync_digest" "Unrecognized bridge firmware; adjustable clocks remain disabled" || return 4
    if [ "$had_swap" -eq 0 ] && [ "$had_pre_emergency_marker" -eq 0 ]; then
        rm -f -- "$swap_file" && fw_fsync_dir "${RECOVERY_DIR:-/var/lib/blakestream-firstboot}" || return 4
    fi
    return 3
}

fw_record_verify_rejected() {
    rej_digest="${1:-}"
    rej_err="${2:-Bridge firmware verification rejected}"
    rej_dir="${RECOVERY_DIR:-/var/lib/blakestream-firstboot}"
    fb_result="${FIRSTBOOT_RESULT:-$rej_dir/result.json}"
    [ -d "$rej_dir" ] && [ ! -L "$rej_dir" ] || return 0
    "${HELPER_PY:-$PY}" -E -s -c '
import json, os, stat, sys, tempfile, time
sys.path = [p for p in sys.path if p not in ("", ".")]
res_path, digest, err_msg = sys.argv[1:4]
def valid_hw(raw):
    if not raw:
        return None
    v = raw.strip().lower()
    if len(v) < 8 or len(v) > 64 or not all(c in "0123456789abcdef" for c in v) or set(v) == set("0"):
        return None
    return v
def read_cid():
    for path, prefix in (("/sys/class/sunxi_info/sys_info", "sunxi_chipid"), ("/proc/cpuinfo", "serial")):
        try:
            with open(path, "r") as h:
                for line in h:
                    if ":" not in line:
                        continue
                    k, v = line.split(":", 1)
                    if k.strip().lower() == prefix:
                        cid = valid_hw(v)
                        if cid:
                            return cid
        except (IOError, OSError):
            pass
    return None
parent = os.path.dirname(res_path)
if os.path.islink(parent) or not os.path.isdir(parent):
    sys.exit(1)
record = {
    "at": int(time.time()),
    "ok": False,
    "identity": "UNKNOWN",
    "adjustable_clocks": False,
    "reason": "manual_verify",
    "error": err_msg,
}
if digest:
    record["chip_md5"] = digest
cid = read_cid()
if cid:
    record["controller_id"] = cid
fd, tmp = tempfile.mkstemp(prefix=".result-verify-rej.", dir=parent)
try:
    with os.fdopen(fd, "w") as h:
        json.dump(record, h, indent=2, sort_keys=True)
        h.write("\n")
        h.flush()
        os.fsync(h.fileno())
        os.fchmod(h.fileno(), 0o640)
        if os.geteuid() == 0:
            os.fchown(h.fileno(), 0, 33)
    os.rename(tmp, res_path)
    dfd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
except Exception:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    sys.exit(1)
' "$fb_result" "$rej_digest" "$rej_err"
}

fw_clear_mixed_board_assignments() {
    etc_dir="${ETC:-/opt/scripta/etc}"
    pool_lock="${POOL_SETTINGS_LOCK:-/run/blakestream/pool-settings.lock}"
    [ -e "$etc_dir/board-assignments.json" ] || [ -L "$etc_dir/board-assignments.json" ] || return 0
    out="$("${HELPER_PY:-$PY}" -E -s -c '
import os, pwd, sys
sys.path = [p for p in sys.path if p not in ("", ".")]
if os.geteuid() == 0:
    pw = pwd.getpwnam("www-data")
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    if (os.getuid() != pw.pw_uid or os.geteuid() != pw.pw_uid or
            os.getgid() != pw.pw_gid or os.getegid() != pw.pw_gid or
            os.getgroups() != []):
        sys.stderr.write("Privilege drop to www-data failed verification.\n")
        sys.exit(1)

import errno, fcntl, json, stat, tempfile, time

etc_dir = sys.argv[1]
lock_path = sys.argv[2]
assign_path = os.path.join(etc_dir, "board-assignments.json")
pools_path = os.path.join(etc_dir, "saved-pools.json")
str_types = (type(""), type(u""))
MAX_BYTES = 262144
canonical = {
    "blake256r8": "blake256r8",
    "blakecoin": "blake256r8",
    "blake256": "blake256r8",
    "decred": "decred",
    "blake256r14": "decred",
    "sia": "sia",
    "lbry": "lbry",
    "pascal": "pascal",
}

def read_json_nofollow(path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    owned = True
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise IOError("Unsafe non-regular JSON file")
        if info.st_size > MAX_BYTES:
            raise IOError("JSON file exceeds size limit")
        handle = os.fdopen(fd, "r")
        owned = False
        with handle:
            raw = handle.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise IOError("JSON file exceeds size limit")
            return json.loads(raw)
    finally:
        if owned:
            try:
                os.close(fd)
            except OSError:
                pass

lock_fd = -1
lock_dir = os.path.dirname(lock_path)
if not lock_dir or os.path.islink(lock_dir) or not os.path.isdir(lock_dir):
    sys.stderr.write("Pool settings lock directory unavailable.\n")
    sys.exit(1)
lflags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
lock_fd = os.open(lock_path, lflags, 0o660)
_linfo = os.fstat(lock_fd)
if not stat.S_ISREG(_linfo.st_mode) or _linfo.st_nlink != 1:
    sys.stderr.write("Unsafe pool settings lock file.\n")
    sys.exit(1)
if (_linfo.st_mode & 0o777) != 0o660 and _linfo.st_uid == os.geteuid():
    os.fchmod(lock_fd, 0o660)
wait_sec = min(5.0, max(0.1, float(os.environ.get("BKB_POOL_LOCK_WAIT_SEC", "5.0"))))
use_uptime = False
deadline = None
try:
    with open("/proc/uptime", "r") as uh:
        deadline = float(uh.read().strip().split()[0]) + wait_sec
        use_uptime = True
except Exception:
    use_uptime = False
max_attempts = max(2, int(round(wait_sec / 0.05)))
attempts = 0
locked = False
while True:
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        locked = True
        break
    except (IOError, OSError) as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        if use_uptime:
            try:
                with open("/proc/uptime", "r") as uh:
                    now_t = float(uh.read().strip().split()[0])
            except Exception:
                break
            if now_t >= deadline:
                break
        else:
            attempts += 1
            if attempts >= max_attempts:
                break
        time.sleep(0.05)
if not locked:
    sys.stderr.write("Timed out waiting for pool settings lock.\n")
    sys.exit(1)

try:
    if not os.path.lexists(assign_path):
        sys.exit(0)
    assignments = read_json_nofollow(assign_path)
    if not isinstance(assignments, dict):
        sys.stderr.write("Board assignments file is not a JSON object.\n")
        sys.exit(1)
    saved = read_json_nofollow(pools_path) if os.path.lexists(pools_path) else {"categories": []}
    if not isinstance(saved, dict):
        sys.stderr.write("Saved pool catalog is not a JSON object.\n")
        sys.exit(1)
    pool_algos = {}
    if isinstance(saved.get("categories"), list):
        for cat in saved["categories"]:
            if not isinstance(cat, dict):
                continue
            raw_cat = cat.get("algo")
            cat_algo_text = raw_cat.strip().lower() if isinstance(raw_cat, str_types) else ""
            cat_has_algo = (raw_cat is not None and (not isinstance(raw_cat, str_types) or bool(cat_algo_text)))
            pools = cat.get("pools")
            if not isinstance(pools, list):
                continue
            for pool in pools:
                if not isinstance(pool, dict) or not pool.get("id"):
                    continue
                raw_pool = pool.get("algo")
                pool_invalid = False
                resolved = "blake256r8"
                if raw_pool is not None:
                    if not isinstance(raw_pool, str_types):
                        pool_invalid = True
                    else:
                        p_norm = raw_pool.strip().lower()
                        if p_norm:
                            if p_norm in canonical:
                                resolved = canonical[p_norm]
                            else:
                                pool_invalid = True
                if pool_invalid:
                    pool_algos[str(pool["id"])] = None
                elif cat_has_algo:
                    pool_algos[str(pool["id"])] = canonical.get(cat_algo_text) if isinstance(raw_cat, str_types) else None
                else:
                    pool_algos[str(pool["id"])] = resolved

    algos = set()
    has_invalid = False
    for bid in ("0", "1", "2"):
        slot = assignments.get(bid)
        primary = None
        if slot is None:
            continue
        if isinstance(slot, dict):
            p = slot.get("primary")
            if p is not None and not isinstance(p, str_types):
                sys.stderr.write("Invalid primary board assignment type.\n")
                sys.exit(1)
            if isinstance(p, str_types) and p:
                primary = str(p)
        elif isinstance(slot, str_types):
            if slot:
                primary = str(slot)
        else:
            sys.stderr.write("Invalid board assignment slot type.\n")
            sys.exit(1)
        if primary:
            if primary not in pool_algos or pool_algos[primary] is None:
                has_invalid = True
            else:
                algos.add(pool_algos[primary])

    if len(algos) <= 1 and not has_invalid:
        sys.exit(0)

    idle = {
        "0": {"primary": None, "failover": None},
        "1": {"primary": None, "failover": None},
        "2": {"primary": None, "failover": None},
    }
    payload = (json.dumps(idle, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".board-assignments.tmp.", dir=etc_dir)
    try:
        handle = os.fdopen(fd, "wb")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        with handle:
            handle.write(payload)
            handle.flush()
            os.fchmod(handle.fileno(), 0o664)
            os.fsync(handle.fileno())
        os.rename(tmp, assign_path)
        dfd = os.open(etc_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
        raise
    if has_invalid and len(algos) <= 1:
        sys.stdout.write("Unsupported pool algorithm detected; cleared board pool assignments to Idle for single-algorithm firmware.\n")
    else:
        sys.stdout.write("Mixed board algorithms detected; cleared board pool assignments to Idle for single-algorithm firmware.\n")
finally:
    if lock_fd >= 0:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass
' "$etc_dir" "$pool_lock" 2>&1)"
    clear_rc=$?
    if [ -n "$out" ]; then
        fwprog_note "$out"
    fi
    return "$clear_rc"
}

fw_clear_experimental_clock_options() {
    etc_dir="${ETC:-/opt/scripta/etc}"
    pool_lock="${POOL_SETTINGS_LOCK:-/run/blakestream/pool-settings.lock}"
    [ -e "$etc_dir/miner.options.json" ] || [ -L "$etc_dir/miner.options.json" ] || return 0
    out="$("${HELPER_PY:-$PY}" -E -s -c '
import os, pwd, sys
sys.path = [p for p in sys.path if p not in ("", ".")]
if os.geteuid() == 0:
    pw = pwd.getpwnam("www-data")
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    if (os.getuid() != pw.pw_uid or os.geteuid() != pw.pw_uid or
            os.getgid() != pw.pw_gid or os.getegid() != pw.pw_gid or
            os.getgroups() != []):
        sys.stderr.write("Privilege drop to www-data failed verification.\n")
        sys.exit(1)

import errno, fcntl, json, stat, tempfile, time

etc_dir = sys.argv[1]
lock_path = sys.argv[2]
opts_path = os.path.join(etc_dir, "miner.options.json")
MAX_BYTES = 262144
STRIP_KEYS = set(["baikal-experimental-clock-index", "baikal-board-clock-index", "blakestream-clock-scope"])

lock_fd = -1
lock_dir = os.path.dirname(lock_path)
if not lock_dir or os.path.islink(lock_dir) or not os.path.isdir(lock_dir):
    sys.stderr.write("Pool settings lock directory unavailable.\n")
    sys.exit(1)
lflags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
lock_fd = os.open(lock_path, lflags, 0o660)
_linfo = os.fstat(lock_fd)
if not stat.S_ISREG(_linfo.st_mode) or _linfo.st_nlink != 1:
    os.close(lock_fd)
    sys.stderr.write("Unsafe pool settings lock file.\n")
    sys.exit(1)
if (_linfo.st_mode & 0o777) != 0o660 and _linfo.st_uid == os.geteuid():
    os.fchmod(lock_fd, 0o660)
wait_sec = min(5.0, max(0.1, float(os.environ.get("BKB_POOL_LOCK_WAIT_SEC", "5.0"))))
use_uptime = False
deadline = None
try:
    with open("/proc/uptime", "r") as uh:
        deadline = float(uh.read().strip().split()[0]) + wait_sec
        use_uptime = True
except Exception:
    use_uptime = False
max_attempts = max(2, int(round(wait_sec / 0.05)))
attempts = 0
locked = False
while True:
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        locked = True
        break
    except (IOError, OSError) as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        if use_uptime:
            try:
                with open("/proc/uptime", "r") as uh:
                    now_t = float(uh.read().strip().split()[0])
            except Exception:
                break
            if now_t >= deadline:
                break
        else:
            attempts += 1
            if attempts >= max_attempts:
                break
        time.sleep(0.05)
if not locked:
    os.close(lock_fd)
    sys.stderr.write("Timed out waiting for pool settings lock.\n")
    sys.exit(1)

try:
    if not os.path.lexists(opts_path):
        sys.exit(0)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    rfd = os.open(opts_path, flags)
    owned = True
    try:
        info = os.fstat(rfd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
            raise IOError("Unsafe or oversized miner.options.json")
        orig_mode = stat.S_IMODE(info.st_mode) or 0o664
        handle = os.fdopen(rfd, "r")
        owned = False
        with handle:
            raw = handle.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise IOError("Oversized miner.options.json")
            opts = json.loads(raw)
    finally:
        if owned:
            try:
                os.close(rfd)
            except OSError:
                pass
    if not isinstance(opts, list):
        sys.stderr.write("Invalid miner.options.json list.\n")
        sys.exit(1)
    cleaned = []
    changed = False
    for item in opts:
        if isinstance(item, dict) and item.get("key") in STRIP_KEYS:
            changed = True
            continue
        cleaned.append(item)
    if not changed:
        sys.exit(0)
    payload = (json.dumps(cleaned, indent=2) + "\n").encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".miner-options.tmp.", dir=etc_dir)
    try:
        wh = os.fdopen(fd, "wb")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        with wh:
            wh.write(payload)
            wh.flush()
            os.fchmod(wh.fileno(), orig_mode)
            os.fsync(wh.fileno())
        os.rename(tmp, opts_path)
        dfd = os.open(etc_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
        raise
finally:
    if lock_fd >= 0:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass
' "$etc_dir" "$pool_lock" 2>&1)"
    clr_rc=$?
    if [ -n "$out" ]; then
        fwprog_note "$out"
    fi
    return "$clr_rc"
}

fw_reset_clock_rules_base() {
    etc_dir="${ETC:-/opt/scripta/etc}"
    pool_lock="${POOL_SETTINGS_LOCK:-/run/blakestream/pool-settings.lock}"
    [ -e "$etc_dir/clock-rules.json" ] || [ -L "$etc_dir/clock-rules.json" ] || return 0
    "${HELPER_PY:-$PY}" -E -s -c '
import os, pwd, sys
sys.path = [p for p in sys.path if p not in ("", ".")]
if os.geteuid() == 0:
    pw = pwd.getpwnam("www-data")
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    if (os.getuid() != pw.pw_uid or os.geteuid() != pw.pw_uid or
            os.getgid() != pw.pw_gid or os.getegid() != pw.pw_gid or
            os.getgroups() != []):
        sys.exit(1)

import errno, fcntl, json, stat, tempfile, time

etc_dir = sys.argv[1]
lock_path = sys.argv[2]
rules_path = os.path.join(etc_dir, "clock-rules.json")
MAX_BYTES = 262144

lock_fd = -1
lock_dir = os.path.dirname(lock_path)
if not lock_dir or os.path.islink(lock_dir) or not os.path.isdir(lock_dir):
    sys.exit(1)
lflags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
lock_fd = os.open(lock_path, lflags, 0o660)
_linfo = os.fstat(lock_fd)
if not stat.S_ISREG(_linfo.st_mode) or _linfo.st_nlink != 1:
    sys.exit(1)
if (_linfo.st_mode & 0o777) != 0o660 and _linfo.st_uid == os.geteuid():
    os.fchmod(lock_fd, 0o660)
wait_sec = min(5.0, max(0.1, float(os.environ.get("BKB_POOL_LOCK_WAIT_SEC", "5.0"))))
deadline = time.time() + wait_sec
locked = False
while True:
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        locked = True
        break
    except IOError as err:
        if err.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        if time.time() >= deadline:
            break
        time.sleep(0.05)
if not locked:
    sys.exit(1)
try:
    if not os.path.lexists(rules_path):
        sys.exit(0)
    rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(rules_path, rflags)
    owned = True
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
            raise IOError("Unsafe or oversized clock-rules.json")
        handle = os.fdopen(fd, "r")
        owned = False
        with handle:
            raw = handle.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise IOError("Oversized clock-rules.json")
            rules = json.loads(raw)
    finally:
        if owned:
            try:
                os.close(fd)
            except OSError:
                pass
    if not isinstance(rules, dict):
        sys.exit(1)
    if "base_indices" not in rules and "base_experimental" not in rules:
        sys.exit(0)
    rules["base_indices"] = [30, 30, 30]
    rules["base_experimental"] = False
    tfd, tmp = tempfile.mkstemp(prefix=".clock-rules.tmp.", dir=etc_dir)
    try:
        with os.fdopen(tfd, "w") as out:
            json.dump(rules, out, indent=2, sort_keys=True)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
            os.fchmod(out.fileno(), 0o664)
        os.rename(tmp, rules_path)
        dfd = os.open(etc_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
finally:
    if lock_fd >= 0:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except IOError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass
' "$etc_dir" "$pool_lock"
}

fw_mark_swap_pending() {
    swap_reason="${1:-firmware capability reconciliation required}"
    swap_busy="${2:-0}"
    swap_dir="${RECOVERY_DIR:-/var/lib/blakestream-firstboot}"
    swap_file="${SWAP_PENDING:-$swap_dir/hardware-swap.pending}"
    [ -d "$swap_dir" ] && [ ! -L "$swap_dir" ] || return 1
    swap_tmp="$(mktemp "$swap_dir/.hardware-swap.pending.XXXXXX")" || return 1
    {
        echo "$swap_reason"
        if [ "$swap_busy" = "1" ]; then
            echo "busy_retry=1"
        else
            echo "completed_failed=1"
        fi
    } > "$swap_tmp" || { rm -f -- "$swap_tmp"; return 1; }
    chown root:root "$swap_tmp" 2>/dev/null || true
    chmod 0600 "$swap_tmp" || { rm -f -- "$swap_tmp"; return 1; }
    fw_fsync_file "$swap_tmp" || { rm -f -- "$swap_tmp"; return 1; }
    mv -f -- "$swap_tmp" "$swap_file" || { rm -f -- "$swap_tmp"; return 1; }
    fw_fsync_dir "$swap_dir" || return 2
    return 0
}

fw_clear_swap_pending() {
    # Crash-consistent commit order: durably commit the updated controller
    # binding in result.json FIRST, and ONLY THEN remove hardware-swap.pending
    # so a power cut cannot pair new capability markers with a stale binding.
    swap_label="${1:-}"
    swap_digest="${2:-}"
    swap_reason="${3:-manual_verify}"
    swap_adj_override="${4:-}"
    swap_dir="${RECOVERY_DIR:-/var/lib/blakestream-firstboot}"
    swap_file="${SWAP_PENDING:-$swap_dir/hardware-swap.pending}"
    fb_result="${FIRSTBOOT_RESULT:-$swap_dir/result.json}"
    had_swap=0
    if [ -e "$swap_file" ] || [ -L "$swap_file" ]; then
        had_swap=1
    fi
    if [ -d "$swap_dir" ] && [ ! -L "$swap_dir" ]; then
        "${HELPER_PY:-$PY}" -E -s -c '
import json, os, stat, sys, tempfile, time
sys.path = [p for p in sys.path if p not in ("", ".")]
res_path, label, digest, reason, adj_ov, conf_path = sys.argv[1:7]
def valid_hw(raw):
    if not raw:
        return None
    s = raw.strip().lower()
    if len(s) < 8 or len(s) > 64:
        return None
    if any(c not in "0123456789abcdef" for c in s) or all(c == "0" for c in s):
        return None
    return s
def read_adj_flag(path):
    MAX_BYTES = 262144
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    rfd = None
    try:
        rfd = os.open(path, flags)
        info = os.fstat(rfd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
            return False
        handle = os.fdopen(rfd, "r")
        rfd = None
        with handle:
            raw = handle.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return False
            parsed = json.loads(raw)
        return isinstance(parsed, dict) and parsed.get("userAdjustableClocks") is True
    except Exception:
        return False
    finally:
        if rfd is not None:
            try:
                os.close(rfd)
            except OSError:
                pass
cid = None
for path, field in (("/sys/class/sunxi_info/sys_info", "sunxi_chipid"), ("/proc/cpuinfo", "serial")):
    try:
        with open(path, "r") as h:
            for line in h:
                if ":" in line:
                    k, v = line.split(":", 1)
                    if k.strip().lower() == field:
                        cid = valid_hw(v)
                        if cid:
                            break
        if cid:
            break
    except IOError:
        continue
if adj_ov in ("0", "1"):
    adj_clocks = (adj_ov == "1")
elif reason == "manual_verify":
    adj_clocks = read_adj_flag(conf_path) if label in ("CUSTOM V1", "CUSTOM V2") else False
else:
    adj_clocks = label in ("CUSTOM V1", "CUSTOM V2")
data = {
    "at": int(time.time()),
    "ok": True,
    "identity": label,
    "chip_md5": digest,
    "adjustable_clocks": adj_clocks,
    "reason": reason,
}
if cid:
    data["controller_id"] = cid
parent = os.path.dirname(res_path)
fd, tmp = tempfile.mkstemp(prefix=".result.tmp.", dir=parent)
try:
    with os.fdopen(fd, "w") as h:
        json.dump(data, h, indent=2, sort_keys=True)
        h.write("\n")
        h.flush()
        os.fsync(h.fileno())
        os.fchmod(h.fileno(), 0o640)
        if os.geteuid() == 0:
            os.fchown(h.fileno(), 0, 33)
    os.rename(tmp, res_path)
    dfd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
except Exception:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    sys.exit(1)
' "$fb_result" "$swap_label" "$swap_digest" "$swap_reason" "$swap_adj_override" "${SCRIPTA_CONF:-$ETC/scripta.conf}" || return 1
    elif [ "$had_swap" -eq 1 ]; then
        return 1
    fi
    if [ "$had_swap" -eq 1 ]; then
        rm -f -- "$swap_file" || return 1
        [ ! -e "$swap_file" ] && [ ! -L "$swap_file" ] || return 1
        fw_fsync_dir "$swap_dir" || return 1
    fi
    fb_pending="${FIRSTBOOT_PENDING:-$swap_dir/firmware-firstboot.pending}"
    if [ -e "$fb_pending" ] || [ -L "$fb_pending" ]; then
        rm -f -- "$fb_pending" 2>/dev/null || true
        fw_fsync_dir "$swap_dir" 2>/dev/null || true
    fi
    rm -f -- "${EMERGENCY_HOLD:-${RUNDIR:-/run/blakestream-firmware}/bkb-firmware-emergency-hold}" \
        "${FIRSTBOOT_ACTIVE:-${RUNDIR:-/run/blakestream-firmware}/bkb-firstboot-active}" 2>/dev/null || true
    boot_done="${FIRSTBOOT_BOOT_DONE:-${RUNDIR:-/run/blakestream-firmware}/bkb-boot-check.done}"
    boot_done_dir="$(dirname "$boot_done")"
    if [ -d "$boot_done_dir" ] && [ ! -L "$boot_done_dir" ]; then
        done_tmp="$(mktemp "$boot_done_dir/.boot-done.tmp.XXXXXX" 2>/dev/null || true)"
        if [ -n "$done_tmp" ]; then
            printf '{"at": %s, "done": true, "ok": true, "status": "ok"}\n' "$(date +%s)" > "$done_tmp" 2>/dev/null || true
            chown root:www-data "$done_tmp" 2>/dev/null || true
            chmod 0640 "$done_tmp" 2>/dev/null || true
            mv -f -- "$done_tmp" "$boot_done" 2>/dev/null || rm -f -- "$done_tmp" 2>/dev/null || true
        fi
    fi
    return 0
}

fw_hold_stopped_or_fail_closed() {
    hold_reason="${1:-firmware reconciliation required}"
    hold_busy="${2:-0}"
    if command -v fw_stop_miner >/dev/null 2>&1; then
        if ! fw_stop_miner >> "${PROG:-/dev/null}" 2>&1; then
            if command -v fwprog_note >/dev/null 2>&1; then
                fwprog_note "WARNING: sgminer termination could not be confirmed before hold."
            fi
        fi
    fi
    em_hold="${EMERGENCY_HOLD:-${RUNDIR:-/run/blakestream-firmware}/bkb-firmware-emergency-hold}"
    if fw_mark_swap_pending "$hold_reason" "$hold_busy"; then
        fw_job_finish
        return 0
    fi
    if fw_mark_recovery_required "$hold_reason"; then
        fw_job_recovery_hold
        return 0
    fi
    # Publish the volatile non-expiring emergency hold FIRST so secondary
    # filesystem failures or a non-regular entry at result.json can never delay
    # or prevent the launch guard.
    hold_dir="${RUNDIR:-$(dirname "$em_hold")}"
    hold_tmp="$(mktemp "$hold_dir/.emergency-hold.tmp.XXXXXX" 2>/dev/null || true)"
    if [ -n "$hold_tmp" ]; then
        printf 'hold_failed=1\nreason=%s\n' "$hold_reason" > "$hold_tmp" 2>/dev/null || true
        chown root:www-data "$hold_tmp" 2>/dev/null || true
        chmod 0640 "$hold_tmp" 2>/dev/null || true
        mv -f -- "$hold_tmp" "$em_hold" 2>/dev/null || rm -f -- "$hold_tmp" 2>/dev/null || true
    fi
    fw_set_phase hold-failed
    # Neither durable hold could be persisted (e.g. ENOSPC): best-effort drop
    # cached custom authorization AND guarantee a durable reboot trigger:
    # 1) Truncate or create 0-byte regular result.json (never opening a FIFO or
    #    symlink) and require both file and parent-dir fsync before counting it
    #    as a durable reboot trigger.
    # 2) Otherwise keep at least one BRIDGE_* marker (preferring a durably
    #    truncated 0-byte marker; never deleting the last existing marker even
    #    on truncation or fsync failure).
    fb_res="${FIRSTBOOT_RESULT:-${RECOVERY_DIR:-/var/lib/blakestream-firstboot}/result.json}"
    fb_res_durable=0
    if [ ! -L "$fb_res" ] && { [ ! -e "$fb_res" ] || [ -f "$fb_res" ]; }; then
        if ( : > "$fb_res" ) 2>/dev/null; then
            chown root:www-data "$fb_res" 2>/dev/null || true
            chmod 0640 "$fb_res" 2>/dev/null || true
            if fw_fsync_file "$fb_res" 2>/dev/null && fw_fsync_dir "$(dirname "$fb_res")" 2>/dev/null; then
                fb_res_durable=1
            fi
        fi
    fi
    # Because both fw_mark_swap_pending and fw_mark_recovery_required just failed
    # (possibly after rename but before directory fsync), NEVER treat visible
    # pending/recovery markers as durable here; only a newly truncated+fsynced
    # result.json authorizes removing all BRIDGE_* markers.
    has_durable_trigger=0
    if [ "$fb_res_durable" -eq 1 ]; then
        has_durable_trigger=1
    fi
    rm -f -- "$IDENTITY" 2>/dev/null || true
    if [ "$has_durable_trigger" -eq 1 ]; then
        rm -f -- "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$BRIDGE_GLOBAL_OLD_READY" 2>/dev/null || true
        fw_fsync_dir "$FW" 2>/dev/null || true
    else
        kept_marker=""
        for zm in "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$BRIDGE_GLOBAL_OLD_READY"; do
            if [ -z "$kept_marker" ] && [ -f "$zm" ] && [ ! -L "$zm" ]; then
                if ( : > "$zm" ) 2>/dev/null && fw_fsync_file "$zm" 2>/dev/null; then
                    kept_marker="$zm"
                fi
            fi
        done
        if [ -z "$kept_marker" ]; then
            for zm in "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$BRIDGE_GLOBAL_OLD_READY"; do
                if [ -f "$zm" ] && [ ! -L "$zm" ] && [ ! -s "$zm" ]; then
                    kept_marker="$zm"
                    break
                fi
            done
        fi
        if [ -z "$kept_marker" ]; then
            for zm in "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$BRIDGE_GLOBAL_OLD_READY"; do
                if [ -e "$zm" ] || [ -L "$zm" ]; then
                    kept_marker="$zm"
                fi
            done
        fi
        for zm in "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$BRIDGE_GLOBAL_OLD_READY"; do
            if [ "$zm" != "$kept_marker" ]; then
                rm -f -- "$zm" 2>/dev/null || true
            fi
        done
        fw_fsync_dir "$FW" 2>/dev/null || true
    fi
    rm -f "$PIDFILE" "$ABORT" "$VERIFY_CLEANUP" 2>/dev/null || true
    return 1
}

fw_bridge_app_mode() {
    if command -v timeout >/dev/null 2>&1; then
        timeout 5 lsusb -d 0483:5740 2>/dev/null | grep -q '0483:5740'
    else
        lsusb -d 0483:5740 2>/dev/null | grep -q '0483:5740'
    fi
}

fw_wait_bridge_app_mode() {
    if fw_bridge_app_mode; then
        return 0
    fi
    wait_max="${BKB_APP_MODE_WAIT_TRIES:-8}"
    wait_i=0
    while [ "$wait_i" -lt "$wait_max" ]; do
        sleep 0.5 2>/dev/null || sleep 1
        if fw_bridge_app_mode; then
            return 0
        fi
        wait_i=$((wait_i + 1))
    done
    return 1
}

fw_exit_dfu() {
    "$PY" -E -s -u "$DFU" exit-dfu >> "$PROG" 2>&1
    exit_dfu_rc=$?
    # Always confirm exact 0483:5740 application mode (with bounded USB-settle
    # retries for slow-usb) before publishing identity or clearing holds.
    if fw_wait_bridge_app_mode; then
        if [ "$exit_dfu_rc" -ne 0 ]; then
            fwprog_note "  Normal mode confirmed after USB settle."
        fi
        return 0
    fi
    return 1
}

fw_restart_miner() {
    BS_FIRMWARE_RESTART=1 /opt/scripta/startup/miner-restart.sh "$@"
}

fw_stop_miner() {
    sg_bin="${SGMINER_BIN:-/opt/scripta/bin/sgminer}"
    for s in $(screen -ls 2>/dev/null | awk '/sgminer/ {print $1}'); do
        screen -S "$s" -X quit 2>/dev/null || true
    done
    pkill -TERM -f "$sg_bin " 2>/dev/null || true
    stop_try=0
    while [ "$stop_try" -lt 10 ]; do
        pgrep_rc=0
        pgrep -f "$sg_bin " >/dev/null 2>&1 || pgrep_rc=$?
        if [ "$pgrep_rc" -eq 1 ]; then
            return 0
        fi
        if [ "$pgrep_rc" -ne 0 ]; then
            return 1
        fi
        sleep 0.2 2>/dev/null || sleep 1
        stop_try=$((stop_try + 1))
    done
    pkill -9 -f "$sg_bin " 2>/dev/null || true
    sleep 0.2 2>/dev/null || sleep 1
    pgrep_rc=0
    pgrep -f "$sg_bin " >/dev/null 2>&1 || pgrep_rc=$?
    [ "$pgrep_rc" -eq 1 ]
}

fw_job_finish() {
    fw_set_phase done
    rm -f "$LOCK" "$PIDFILE" "$ABORT" "$VERIFY_CLEANUP" 2>/dev/null || true
}

fw_job_recovery_hold() {
    if command -v fw_stop_miner >/dev/null 2>&1; then
        if ! fw_stop_miner >> "${PROG:-/dev/null}" 2>&1; then
            if command -v fwprog_note >/dev/null 2>&1; then
                fwprog_note "WARNING: sgminer termination could not be confirmed before recovery hold."
            fi
        fi
    fi
    if [ -f "$RECOVERY_REQUIRED" ] && [ ! -L "$RECOVERY_REQUIRED" ]; then
        fw_set_phase recovery-required
        rm -f "$LOCK" "$PIDFILE" "$ABORT" 2>/dev/null || true
    else
        # Recovery marker is not confirmed on disk (e.g. fsync failure followed
        # by re-mark failure): never release $LOCK; escalate to fail-closed hold.
        fw_hold_stopped_or_fail_closed "firmware recovery marker unavailable" || true
    fi
}

fw_start_job() {
    op="$1"
    case "$op" in verify|flash-custom|flash-custom-v2|revert) ;; *) echo '{"ok":false,"error":"bad firmware job"}'; exit 1;; esac
    fw_ensure_run || { echo '{"ok":false,"error":"unsafe firmware runtime"}'; exit 1; }
    if [ "$op" = verify ] && [ -f "$RECOVERY_REQUIRED" ]; then
        echo '{"ok":false,"error":"bridge recovery required; flash a validated stock or custom image"}'
        exit 1
    fi
    # Non-blocking LAUNCH_LOCK check serializes against miner-start.sh /
    # miner-restart.sh / firmware-firstboot.py without ever blocking while PHP
    # holds POOL_LOCK (zero lock inversion). Pre-check in a subshell so dash
    # never exits on an exec special-builtin redirection error before JSON output.
    ( : >> "$LAUNCH_LOCK" ) 2>/dev/null || { echo '{"ok":false,"error":"miner launcher lock unavailable"}'; exit 1; }
    exec 7>>"$LAUNCH_LOCK" || { echo '{"ok":false,"error":"miner launcher lock unavailable"}'; exit 1; }
    if ! flock -n 7; then
        exec 7>&-
        echo '{"ok":false,"error":"miner launcher or boot check is busy; retry shortly"}'
        exit 1
    fi
    # Serialize the idle check and child PID publication. The operation's
    # PID/phase files become the long-lived guard; lock fds must not leak into
    # the worker or miner processes it eventually starts.
    ( : >> "$START_LOCK" ) 2>/dev/null || { exec 7>&-; echo '{"ok":false,"error":"firmware job lock unavailable"}'; exit 1; }
    exec 9>>"$START_LOCK" || { exec 7>&-; echo '{"ok":false,"error":"firmware job lock unavailable"}'; exit 1; }
    chown root:root "$START_LOCK" || { exec 9>&-; exec 7>&-; exit 1; }
    chmod 0600 "$START_LOCK" || { exec 9>&-; exec 7>&-; exit 1; }
    if ! flock -n 9; then
        exec 9>&-
        exec 7>&-
        echo '{"ok":false,"error":"a firmware operation is already in progress"}'
        exit 1
    fi
    if fw_active; then
        exec 9>&-
        exec 7>&-
        echo '{"ok":false,"error":"a firmware operation is already in progress"}'
        exit 1
    fi
    # Also hold the persistent result-apply lock across job reset and PID
    # publication so no in-flight PHP result handler can overlap or apply stale
    # side effects after a new job starts.
    ( : >> "$APPLY_LOCK" ) 2>/dev/null || { exec 9>&-; exec 7>&-; echo '{"ok":false,"error":"firmware apply lock unavailable"}'; exit 1; }
    exec 8>>"$APPLY_LOCK" || { exec 9>&-; exec 7>&-; echo '{"ok":false,"error":"firmware apply lock unavailable"}'; exit 1; }
    chown root:www-data "$APPLY_LOCK" || { exec 8>&-; exec 9>&-; exec 7>&-; exit 1; }
    chmod 0660 "$APPLY_LOCK" || { exec 8>&-; exec 9>&-; exec 7>&-; exit 1; }
    if ! flock -w 5 8; then
        exec 8>&-
        exec 9>&-
        exec 7>&-
        echo '{"ok":false,"error":"firmware result apply busy"}'
        exit 1
    fi
    # Capture any active emergency hold (including phase-only hold-failed) and
    # materialize $EMERGENCY_HOLD BEFORE removing $PHASE so a pre-existing hold
    # can never be lost if the new job aborts, fails pre-write, or is killed.
    pre_emergency=0
    if fw_emergency_hold_active; then
        pre_emergency=1
        if [ ! -e "$EMERGENCY_HOLD" ] && [ ! -L "$EMERGENCY_HOLD" ]; then
            em_tmp="$(mktemp "$RUNDIR/.emergency-hold.tmp.XXXXXX")" || { exec 8>&-; exec 9>&-; exec 7>&-; echo '{"ok":false,"error":"firmware emergency hold preserve failed"}'; exit 1; }
            printf 'hold_failed=1\nreason=preserved phase hold-failed\n' > "$em_tmp" || { rm -f -- "$em_tmp"; exec 8>&-; exec 9>&-; exec 7>&-; echo '{"ok":false,"error":"firmware emergency hold preserve failed"}'; exit 1; }
            chown root:www-data "$em_tmp" || { rm -f -- "$em_tmp"; exec 8>&-; exec 9>&-; exec 7>&-; echo '{"ok":false,"error":"firmware emergency hold preserve failed"}'; exit 1; }
            chmod 0640 "$em_tmp" || { rm -f -- "$em_tmp"; exec 8>&-; exec 9>&-; exec 7>&-; echo '{"ok":false,"error":"firmware emergency hold preserve failed"}'; exit 1; }
            mv -f -- "$em_tmp" "$EMERGENCY_HOLD" || { rm -f -- "$em_tmp"; exec 8>&-; exec 9>&-; exec 7>&-; echo '{"ok":false,"error":"firmware emergency hold preserve failed"}'; exit 1; }
        fi
    fi
    rm -f "$LOCK" "$PIDFILE" "$META" "$RESULT" "$PHASE" "$ABORT" "$VERIFY_CLEANUP" 2>/dev/null || true
    ( : > "$APPLIED" ) 2>/dev/null || { exec 8>&-; exec 9>&-; exec 7>&-; exit 1; }
    chown root:www-data "$APPLIED"
    chmod 0660 "$APPLIED"
    started="$(date +%s)"
    job_nonce="$(od -An -tx1 -N4 /dev/urandom 2>/dev/null | tr -dc '0-9a-f')"
    [ -n "$job_nonce" ] || job_nonce="$$"
    job_id="${op}-${started}-${job_nonce}"
    meta_tmp="$(mktemp "$RUNDIR/.meta.tmp.XXXXXX")" || { exec 8>&-; exec 9>&-; exec 7>&-; exit 1; }
    {
        echo "op=$op"
        echo "job_id=$job_id"
        echo "started_at=$started"
    } > "$meta_tmp" || { rm -f -- "$meta_tmp"; exec 8>&-; exec 9>&-; exec 7>&-; exit 1; }
    chown root:www-data "$meta_tmp"
    chmod 0640 "$meta_tmp"
    mv -f -- "$meta_tmp" "$META"
    fwprog_start
    fw_set_phase starting
    BKB_JOB_ID="$job_id" BKB_START_JOB_PID_CHECK=1 BKB_PRE_EMERGENCY="$pre_emergency" nohup "$SELF" run-job "$op" 9>&- 8>&- 7>&- >/dev/null 2>&1 &
    pid=$!
    if ! fw_write_pid "$pid"; then
        rm -f -- "$LOCK" "$PIDFILE" 2>/dev/null || true
        kill -TERM "$pid" 2>/dev/null || true
        exec 8>&-
        exec 9>&-
        exec 7>&-
        echo '{"ok":false,"error":"firmware pid publish failed"}'
        exit 1
    fi
    chown root:www-data "$LOCK"
    chmod 0640 "$LOCK"
    exec 8>&-
    exec 9>&-
    exec 7>&-
    echo "{\"ok\":true,\"started\":true,\"job_id\":\"$job_id\",\"op\":\"$op\",\"pid\":$pid,\"started_at\":$started}"
}

fw_run_verify_job() {
    started="$(date +%s)"
    verify_defer="${BKB_DEFER_MINER_RESTART:-0}"
    fw_write_pid "$$" || exit 1
    fw_set_phase read
    out="$(mktemp "$RUNDIR/.chip-readback.tmp.XXXXXX")" || exit 1
    # Always defer dfu_flash.py's internal restart so sgminer never starts with
    # stale capability markers before the wrapper reconciles the verified chip.
    BKB_DEFER_MINER_RESTART=1 BKB_VERIFY_ABORT="$ABORT" BKB_VERIFY_CLEANUP="$VERIFY_CLEANUP" \
        "$PY" -E -s -u "$DFU" backup "$out" >> "$PROG" 2>&1
    rc=$?
    if [ "$rc" -eq 130 ] || [ "$rc" -eq 131 ]; then
        message="Bridge read canceled"
        if [ "$rc" -eq 130 ] && [ "$verify_defer" != "1" ]; then
            if ! fw_wait_bridge_app_mode; then
                rc=131
            elif ! fw_restart_miner >> "$PROG" 2>&1; then
                rc=131
            fi
        fi
        if [ "$rc" -eq 131 ]; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            message="Bridge read canceled, but normal mode or mining could not be confirmed"
        fi
        rm -f -- "$out"
        finished="$(date +%s)"
        fw_result_write verify 0 "$rc" "$started" "$finished" "" "$message"
        if [ "$rc" -eq 131 ] && [ "$verify_defer" != "1" ]; then
            fw_hold_stopped_or_fail_closed "$message" || true
        else
            fw_job_finish
        fi
        exit "$rc"
    fi
    if [ "$rc" -eq 0 ] && [ -s "$out" ]; then
        chip_md5="$(md5sum "$out" | cut -d' ' -f1)"
        rm -f "$out"
        fwprog_note "VERIFY READ OK: chip md5 $chip_md5"
        if [ "$verify_defer" = "1" ]; then
            finished="$(date +%s)"
            fw_result_write verify 1 0 "$started" "$finished" "$chip_md5" ""
            fw_job_finish
            exit 0
        fi
        # Confirm normal application mode BEFORE publishing capability state or
        # releasing swap/emergency holds so a bridge stuck in DFU never clears holds.
        if ! fw_wait_bridge_app_mode; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Bridge did not confirm normal application mode after verify; holds retained."
            finished="$(date +%s)"
            fw_result_write verify 0 6 "$started" "$finished" "$chip_md5" "Bridge did not return to normal mode after verify" ""
            fw_hold_stopped_or_fail_closed "Bridge did not return to normal mode after verify" || true
            exit 6
        fi
        fw_sync_verified_capability "$chip_md5"
        sync_rc=$?
        if [ "$sync_rc" -ne 0 ]; then
            if [ -e "$BRIDGE_GLOBAL_READY" ] || [ -L "$BRIDGE_GLOBAL_READY" ] || \
               [ -e "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" ] || \
               [ -L "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" ]; then
                sync_rc=5
            fi
            case "$sync_rc" in
              2)
                sync_msg="Clock encoder is not ready; custom capabilities cleared"
                sync_extra="cap_cleared=1"
                ;;
              3)
                sync_msg="Unrecognized bridge firmware; capabilities cleared"
                sync_extra="cap_cleared=1"
                ;;
              4)
                sync_msg="Bridge capability synchronization failed; capabilities cleared and miner kept stopped"
                sync_extra="cap_cleared=1"
                ;;
              *)
                sync_rc=5
                sync_msg="Bridge capability markers could not be cleared; miner kept stopped"
                sync_extra="cap_clear_failed=1"
                ;;
            esac
            fwprog_note "$sync_msg"
            verify_swap_file="${SWAP_PENDING:-${RECOVERY_DIR:-/var/lib/blakestream-firstboot}/hardware-swap.pending}"
            if { [ "$sync_rc" -eq 2 ] || [ "$sync_rc" -eq 3 ]; } && \
               [ ! -e "$verify_swap_file" ] && [ ! -L "$verify_swap_file" ] && fw_bridge_app_mode; then
                stop_ok=1
                if ! fw_restart_miner >> "$PROG" 2>&1; then
                    if command -v fw_stop_miner >/dev/null 2>&1; then
                        fw_stop_miner >> "$PROG" 2>&1 || stop_ok=0
                    fi
                fi
                finished="$(date +%s)"
                if [ "$stop_ok" -eq 0 ]; then
                    fw_result_write verify 0 "$sync_rc" "$started" "$finished" "$chip_md5" "$sync_msg; miner shutdown could not be confirmed" "$sync_extra"
                    fw_hold_stopped_or_fail_closed "$sync_msg; miner shutdown could not be confirmed" || true
                else
                    fw_result_write verify 0 "$sync_rc" "$started" "$finished" "$chip_md5" "$sync_msg" "$sync_extra"
                    fw_job_finish
                fi
                exit "$sync_rc"
            fi
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            finished="$(date +%s)"
            fw_result_write verify 0 "$sync_rc" "$started" "$finished" "$chip_md5" "$sync_msg" "$sync_extra"
            fw_hold_stopped_or_fail_closed "$sync_msg" || true
            exit "$sync_rc"
        fi
        fw_restart_miner >> "$PROG" 2>&1
        restart_rc=$?
        if [ "$restart_rc" -ne 0 ]; then
            stop_ok=1
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || stop_ok=0
            fi
            fwprog_note "Bridge verified, but miner restart failed (rc=$restart_rc)."
            finished="$(date +%s)"
            if [ "$stop_ok" -eq 0 ]; then
                fw_result_write verify 0 6 "$started" "$finished" "$chip_md5" "Bridge verified, but miner restart failed and shutdown could not be confirmed" "cap_synced=1"
                fw_hold_stopped_or_fail_closed "Bridge verified, but miner shutdown could not be confirmed after restart failure" || true
            else
                fw_result_write verify 0 6 "$started" "$finished" "$chip_md5" "Bridge verified, but miner restart failed" "cap_synced=1"
                fw_job_finish
            fi
            exit 6
        fi
        finished="$(date +%s)"
        fw_result_write verify 1 0 "$started" "$finished" "$chip_md5" "" "cap_synced=1"
        fw_job_finish
        exit 0
    fi
    rm -f "$out"
    read_fail_app_ok=1
    read_fail_stop_ok=1
    verify_pre_emergency=0
    if [ "${BKB_PRE_EMERGENCY:-0}" = "1" ] || fw_emergency_hold_active; then
        verify_pre_emergency=1
    fi
    if [ "$verify_defer" != "1" ]; then
        if fw_wait_bridge_app_mode; then
            if [ "$verify_pre_emergency" -eq 0 ]; then
                if ! fw_restart_miner >> "$PROG" 2>&1; then
                    if command -v fw_stop_miner >/dev/null 2>&1; then
                        fw_stop_miner >> "$PROG" 2>&1 || read_fail_stop_ok=0
                    fi
                fi
            fi
        else
            read_fail_app_ok=0
        fi
    fi
    finished="$(date +%s)"
    if [ "$read_fail_app_ok" -eq 0 ]; then
        fw_result_write verify 0 "$rc" "$started" "$finished" "" "chip read failed; normal mode could not be confirmed"
        fw_hold_stopped_or_fail_closed "chip read failed; bridge normal mode unconfirmed" || true
    elif [ "$read_fail_stop_ok" -eq 0 ]; then
        fw_result_write verify 0 "$rc" "$started" "$finished" "" "chip read failed; miner restart failed and shutdown could not be confirmed"
        fw_hold_stopped_or_fail_closed "chip read failed; miner shutdown could not be confirmed" || true
    elif [ "$verify_pre_emergency" -eq 1 ] && [ "$verify_defer" != "1" ]; then
        fw_result_write verify 0 "$rc" "$started" "$finished" "" "chip read failed; verification hold retained"
        fw_hold_stopped_or_fail_closed "chip read failed; verification hold retained" || true
    else
        fw_result_write verify 0 "$rc" "$started" "$finished" "" "chip read failed"
        fw_job_finish
    fi
    exit "$rc"
}

fw_run_flash_job() {
    flash_op="$1"
    flash_img="$2"
    flash_expect="$3"
    flash_label="$4"
    flash_started="$(date +%s)"
    fw_write_pid "$$" || exit 1
    fw_set_phase flash
    was_recovery=0
    [ -f "$RECOVERY_REQUIRED" ] && was_recovery=1
    had_pre_swap=0
    had_pre_busy_retry=0
    pre_swap_path="${SWAP_PENDING:-$RECOVERY_DIR/hardware-swap.pending}"
    if [ -e "$pre_swap_path" ] || [ -L "$pre_swap_path" ]; then
        had_pre_swap=1
        if [ -f "$pre_swap_path" ] && [ ! -L "$pre_swap_path" ] && \
           grep -q '^busy_retry=1$' "$pre_swap_path" 2>/dev/null; then
            had_pre_busy_retry=1
        fi
    fi
    had_pre_emergency=0
    if [ "${BKB_PRE_EMERGENCY:-0}" = "1" ] || fw_emergency_hold_active; then
        had_pre_emergency=1
    fi
    had_pre_zero_marker=0
    for zm_pre in "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$BRIDGE_GLOBAL_OLD_READY"; do
        if [ -L "$zm_pre" ] || { [ -e "$zm_pre" ] && { [ ! -f "$zm_pre" ] || [ ! -s "$zm_pre" ]; }; }; then
            had_pre_zero_marker=1
            break
        fi
    done
    had_pre_reconcile=0
    if fw_firstboot_result_needs_reconcile; then
        had_pre_reconcile=1
    fi
    pre_digest=""
    if [ "$was_recovery" -eq 0 ]; then
        pre_digest="$(fw_read_verified_marker_digest)"
    fi
    # If any legacy or cached bridge marker exists without a restorable digest
    # (for example, a legacy BRIDGE_GLOBAL_V11_READY-only upgrade state), retain
    # the transition hold across pre-write failures instead of restarting unverified.
    if [ -z "$pre_digest" ]; then
        for zm_unr in "$BRIDGE_GLOBAL_READY" "${BRIDGE_MULTI_ALGO_READY:-$FW/BRIDGE_MULTI_ALGO_V2_READY}" "$BRIDGE_GLOBAL_OLD_READY"; do
            if [ -e "$zm_unr" ] || [ -L "$zm_unr" ]; then
                had_pre_zero_marker=1
                break
            fi
        done
    fi
    # Publish a durable transition hold BEFORE invalidating prior capability
    # markers so a power cut between capability clearance and RECOVERY_REQUIRED
    # forces automatic reconciliation instead of skipping with missing markers.
    swap_mark_rc=0
    fw_mark_swap_pending "$flash_label pre-flash transition" "$had_pre_busy_retry" || swap_mark_rc=$?
    if [ "$swap_mark_rc" -ne 0 ]; then
        fwprog_note "Could not publish durable pre-flash transition hold; refusing to write."
        flash_finished="$(date +%s)"
        swap_rollback_clean=1
        if [ "$swap_mark_rc" -eq 2 ]; then
            if [ "$had_pre_swap" -eq 0 ]; then
                if ! rm -f -- "$pre_swap_path" || [ -e "$pre_swap_path" ] || [ -L "$pre_swap_path" ] || ! fw_fsync_dir "$RECOVERY_DIR"; then
                    swap_rollback_clean=0
                fi
            else
                swap_rollback_clean=0
            fi
        elif [ "$had_pre_swap" -eq 0 ] && { [ -e "$pre_swap_path" ] || [ -L "$pre_swap_path" ]; }; then
            swap_rollback_clean=0
        fi
        if [ "$had_pre_emergency" -eq 1 ] || [ "$swap_rollback_clean" -eq 0 ]; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fw_clear_experimental_clock_options || true
            fw_reset_clock_rules_base || true
            fw_set_adjustable_clocks 0 || true
            fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label transition hold could not be created"
            fw_hold_stopped_or_fail_closed "$flash_label transition hold could not be created" "$had_pre_busy_retry" || true
        else
            fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label transition hold could not be created" "no_state_change=1"
            fw_job_finish
        fi
        exit 1
    fi
    # Fail closed before entering DFU. Until a write has read-back-verified,
    # the regenerated runtime config must retain compatible per-board dest=0.
    if ! fw_clear_bridge_capability; then
        fwprog_note "Could not durably clear bridge capability state; stopping miner and refusing to write."
        fw_stop_miner >> "$PROG" 2>&1 || true
        fw_clear_experimental_clock_options || true
        fw_reset_clock_rules_base || true
        fw_set_adjustable_clocks 0 || true
        flash_finished="$(date +%s)"
        fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label capability state could not be cleared"
        fw_hold_stopped_or_fail_closed "$flash_label capability state could not be cleared" "$had_pre_busy_retry" || true
        exit 1
    fi
    # Publish a persistent fail-closed gate before the flasher can issue its
    # first write. A process crash, SIGKILL, or controller power loss therefore
    # cannot let the cron watchdog boot an unverified bridge image afterward.
    if ! fw_mark_recovery_required "$flash_op"; then
        fwprog_note "Could not publish the persistent firmware recovery hold; stopping miner and refusing to write."
        fw_stop_miner >> "$PROG" 2>&1 || true
        fw_clear_experimental_clock_options || true
        fw_reset_clock_rules_base || true
        fw_set_adjustable_clocks 0 || true
        flash_finished="$(date +%s)"
        fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label recovery hold could not be created"
        fw_hold_stopped_or_fail_closed "$flash_label recovery hold could not be created" "$had_pre_busy_retry" || true
        exit 1
    fi
    BKB_DEFER_MINER_RESTART=1 BKB_DEFER_RECOVERY_CLEAR=1 BKB_RECOVERY_REQUIRED="$was_recovery" \
        "$PY" -E -s -u "$DFU" flash "$flash_img" --md5 "$flash_expect" --confirm >> "$PROG" 2>&1
    flash_rc=$?
    if [ "$flash_rc" -eq 0 ] && grep -qE 'FLASH OK \+ VERIFIED|FLASH VERIFIED \(awaiting host reconciliation\)' "$PROG" 2>/dev/null; then
        # Crash-consistent transition order (RECOVERY_REQUIRED is STILL on disk
        # and the bridge is STILL held in DFU while Steps 1-4 run):
        # 1) Clear stale experimental clock indices BEFORE publishing any new
        #    capability marker or clearing the recovery hold.
        if ! fw_clear_experimental_clock_options || ! fw_reset_clock_rules_base; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Firmware readback verified, but experimental clock options or clock-rule baseline could not be reset; miner left stopped."
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label experimental clock reset failed"
            fw_job_recovery_hold
            exit 1
        fi
        # 2) Clear mixed board assignments for non-V2 images BEFORE releasing holds.
        case "$flash_op" in
          revert|flash-custom)
            fw_clear_mixed_board_assignments || flash_rc=1
            ;;
        esac
        if [ "$flash_rc" -ne 0 ]; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Firmware readback verified, but mixed board pool assignments could not be cleared; miner left stopped."
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 "$flash_rc" "$flash_started" "$flash_finished" "" "$flash_label mixed assignments could not be cleared"
            fw_job_recovery_hold
            exit "$flash_rc"
        fi
        # 3) Publish a durable swap hold BEFORE clearing RECOVERY_REQUIRED so a
        #    power cut during capability/result publication cannot launch mining.
        if ! fw_mark_swap_pending "$flash_label transition in progress"; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Firmware verified, but the durable transition hold could not be created; miner remains stopped."
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label transition hold could not be created"
            fw_job_recovery_hold
            exit 1
        fi
        # 4) Sole owner: durably clear DFU recovery hold now that chip readback
        #    verified, clocks/mixed are clean, and hardware-swap.pending is durable.
        if ! fw_clear_recovery_required; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Could not durably clear the firmware recovery hold; bridge stays in DFU."
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 9 "$flash_started" "$flash_finished" "" "$flash_label recovery hold could not be cleared"
            fw_job_recovery_hold
            exit 9
        fi
        if ! grep -q 'FLASH OK + VERIFIED' "$PROG" 2>/dev/null; then
            fwprog_note "FLASH OK + VERIFIED: flash contents match the target (md5 $flash_expect)."
        fi
        # 5) Return bridge from DFU to application mode now that RECOVERY_REQUIRED
        #    is cleared and hardware-swap.pending guards mining during publication.
        if ! fw_exit_dfu; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Firmware verified, but bridge did not confirm normal application mode; miner left stopped."
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label bridge exit DFU failed"
            fw_hold_stopped_or_fail_closed "$flash_label bridge exit DFU failed" || true
            exit 1
        fi
        # 6) Publish capability markers, web identity, and adjustable-clocks flag
        #    directly so a reboot before web polling stays 100% consistent.
        flash_id_label="STOCK"
        flash_adj_clocks=0
        case "$flash_op" in
          flash-custom) flash_id_label="CUSTOM V1"; flash_adj_clocks=1 ;;
          flash-custom-v2) flash_id_label="CUSTOM V2"; flash_adj_clocks=1 ;;
        esac
        case "$flash_op" in
          flash-custom|flash-custom-v2)
            fw_mark_bridge_global_ready "$flash_op" "$flash_expect" || flash_rc=1
            ;;
        esac
        if [ "$flash_rc" -ne 0 ]; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Failed to enable the verified custom bridge runtime capability; clearing partial markers and keeping miner stopped."
            fw_clear_bridge_capability || true
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 "$flash_rc" "$flash_started" "$flash_finished" "" "$flash_label capability activation failed"
            fw_hold_stopped_or_fail_closed "$flash_label capability activation failed" || true
            exit "$flash_rc"
        fi
        if ! fw_write_verified_identity "$flash_id_label" "$flash_expect" || ! fw_set_adjustable_clocks 0; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Firmware readback verified, but host identity or clock setting could not be published; miner left stopped."
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label host identity publication failed"
            fw_hold_stopped_or_fail_closed "$flash_label host identity publication failed" || true
            exit 1
        fi
        # 7) Durably commit result.json (adjustable_clocks=false until restart
        #    succeeds) FIRST, then remove hardware-swap.pending. Keeping
        #    adjustable clocks OFF until miner restart succeeds eliminates any
        #    power-loss window on restart failure.
        if ! fw_clear_swap_pending "$flash_id_label" "$flash_expect" "manual_flash" 0; then
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || true
            fi
            fwprog_note "Firmware readback verified, but hardware swap state could not be cleared; miner left stopped."
            flash_finished="$(date +%s)"
            fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label swap state clear failed"
            fw_hold_stopped_or_fail_closed "$flash_label swap state clear failed" || true
            exit 1
        fi
        fw_set_phase restart
        fw_restart_miner >> "$PROG" 2>&1
        flash_rc=$?
        flash_finished="$(date +%s)"
        if [ "$flash_rc" -ne 0 ]; then
            stop_ok=1
            if command -v fw_stop_miner >/dev/null 2>&1; then
                fw_stop_miner >> "$PROG" 2>&1 || stop_ok=0
            fi
            fwprog_note "Firmware readback verified, but miner restart failed; inspect the miner startup log."
            if [ "$stop_ok" -eq 0 ]; then
                fw_result_write "$flash_op" 0 "$flash_rc" "$flash_started" "$flash_finished" "" "$flash_label miner restart failed and shutdown could not be confirmed"
                fw_hold_stopped_or_fail_closed "$flash_label miner shutdown unconfirmed after restart failure" || true
            else
                fw_result_write "$flash_op" 0 "$flash_rc" "$flash_started" "$flash_finished" "" "$flash_label miner restart failed"
                fw_job_finish
            fi
            exit "$flash_rc"
        fi
        flash_extra=""
        if [ "$flash_adj_clocks" -eq 1 ]; then
            if fw_set_adjustable_clocks 1 && fw_clear_swap_pending "$flash_id_label" "$flash_expect" "manual_flash" 1; then
                flash_extra="clocks_enabled=1"
            else
                fwprog_note "Firmware verified and miner restarted, but adjustable clocks or metadata could not be finalized; reverting clocks OFF."
                if fw_set_adjustable_clocks 0 && fw_clear_swap_pending "$flash_id_label" "$flash_expect" "manual_flash" 0; then
                    flash_extra="clocks_enable_failed=1"
                else
                    fwprog_note "Adjustable-clock rollback or metadata realignment failed; stopping miner and keeping reconciliation hold."
                    if ! fw_stop_miner >> "$PROG" 2>&1; then
                        fwprog_note "WARNING: sgminer termination could not be confirmed before hold."
                    fi
                    fw_result_write "$flash_op" 0 1 "$flash_started" "$flash_finished" "" "$flash_label post-restart clock rollback failed" "clocks_enable_failed=1"
                    fw_hold_stopped_or_fail_closed "$flash_label post-restart clock rollback failed" || true
                    exit 1
                fi
            fi
        else
            flash_extra="clocks_disabled=1"
        fi
        fw_result_write "$flash_op" 1 0 "$flash_started" "$flash_finished" "" "" "$flash_extra"
        fw_job_finish
        exit 0
    fi
    [ "$flash_rc" -ne 0 ] || flash_rc=1
    safe_failure=0
    rollback_in_dfu=0
    case "$flash_rc" in
      5|6|7) safe_failure=1; rollback_in_dfu=1 ;; # rollback was read-back-verified (bridge held in DFU)
      2|3|8) [ "$was_recovery" -eq 0 ] && safe_failure=1 ;; # no target write
    esac
    if [ "$safe_failure" -eq 1 ]; then
        restored_digest=""
        case "$flash_rc" in
          5|6|7)
            restored_digest="$(sed -n 's/.*ROLLED BACK + VERIFIED: chip restored to md5=\([0-9a-fA-F]\{32\}\).*/\1/p' "$PROG" 2>/dev/null | tail -n 1 | tr 'A-F' 'a-f')"
            ;;
          2|3|8)
            restored_digest="$pre_digest"
            ;;
        esac
        # Restore prior capability markers & identity FIRST while RECOVERY_REQUIRED
        # is still durably on disk. Reconcile experimental clocks, clock-rules
        # baseline, and userAdjustableClocks=0 on BOTH DFU rollback (5/6/7) AND
        # pre-write failure (2/3/8) because PHP always disables clocks on failed
        # flashes; restarting with active experimental indices would leave sgminer
        # running custom indices while the dashboard reports clocks OFF.
        restore_cap_ok=1
        fw_clear_experimental_clock_options || restore_cap_ok=0
        if [ "$restore_cap_ok" -eq 1 ]; then
            fw_reset_clock_rules_base || restore_cap_ok=0
        fi
        case "$restored_digest" in
          "${CUSTOM_V2_MD5:-f3970aba479665c8677b75135eb2698b}"|"${CUSTOM_V2_DEV_MD5:-baaa6c44cafaa87ebbf0ebc34804fb2b}")
            ;;
          *)
            if [ "$restore_cap_ok" -eq 1 ]; then
                fw_clear_mixed_board_assignments || restore_cap_ok=0
            fi
            ;;
        esac
        if [ "$restore_cap_ok" -eq 1 ]; then
            fw_set_adjustable_clocks 0 || restore_cap_ok=0
        fi
        if [ "$restore_cap_ok" -eq 1 ] && [ -n "$restored_digest" ]; then
            fw_restore_verified_capability "$restored_digest" || restore_cap_ok=0
            if [ "$restore_cap_ok" -eq 1 ]; then
                fw_write_verified_identity_for_digest "$restored_digest" || restore_cap_ok=0
            fi
        fi
        if [ "$restore_cap_ok" -eq 0 ]; then
            fw_stop_miner >> "$PROG" 2>&1 || true
            fw_clear_bridge_capability || true
            fwprog_note "Previous firmware restored, but bridge capability markers could not be republished; keeping miner stopped."
            cap_fail_busy=0
            if [ "$rollback_in_dfu" -eq 0 ] && [ "$had_pre_busy_retry" -eq 1 ]; then
                cap_fail_busy=1
            fi
            if fw_mark_swap_pending "$flash_label rollback capability restore failed" "$cap_fail_busy" && fw_clear_recovery_required; then
                [ "$rollback_in_dfu" -eq 0 ] || fw_exit_dfu || true
                result_message="$flash_label flash failed; previous firmware restored but capability restore failed"
                finish_mode=normal
            else
                [ -e "$RECOVERY_REQUIRED" ] || fw_mark_recovery_required "$flash_label rollback hold" >/dev/null 2>&1 || true
                flash_rc=9
                result_message="$flash_label flash failed; recovery hold retained after capability restore failure"
                finish_mode=recovery
            fi
        elif ! fw_clear_recovery_required; then
            fw_stop_miner >> "$PROG" 2>&1 || true
            fwprog_note "Could not durably clear the firmware recovery hold; bridge stays in DFU."
            flash_rc=9
            result_message="$flash_label recovery hold could not be cleared"
            finish_mode=recovery
        elif [ "$rollback_in_dfu" -eq 1 ] && ! fw_exit_dfu; then
            fw_stop_miner >> "$PROG" 2>&1 || true
            fwprog_note "Previous firmware restored, but bridge did not confirm normal application mode; keeping miner stopped."
            result_message="$flash_label flash failed; bridge exit DFU failed after rollback"
            finish_mode=hold
        elif [ "$rollback_in_dfu" -eq 0 ] && ! fw_wait_bridge_app_mode; then
            fw_stop_miner >> "$PROG" 2>&1 || true
            fwprog_note "Pre-write flash failure and bridge did not confirm normal application mode; keeping miner stopped."
            result_message="$flash_label flash failed; bridge normal mode unconfirmed"
            finish_mode=hold
        else
            swap_cleared_ok=1
            if [ "$rollback_in_dfu" -eq 1 ]; then
                # Freshly readback-verified rollback: only clear holds and bind
                # result.json if the restored digest is a recognized image.
                restored_label="$(fw_label_for_digest "$restored_digest" 2>/dev/null || true)"
                if [ -n "$restored_label" ] && [ -n "$restored_digest" ]; then
                    fw_clear_swap_pending "$restored_label" "$restored_digest" "flash_rollback" 0 || swap_cleared_ok=0
                else
                    swap_cleared_ok=0
                fi
            elif [ "$had_pre_swap" -eq 0 ] && [ "$had_pre_emergency" -eq 0 ] && [ "$had_pre_zero_marker" -eq 0 ] && [ "$had_pre_reconcile" -eq 0 ]; then
                # Pre-write failure (no fresh readback): NEVER write result.json
                # or clear pre-existing holds; only unlink our temporary marker.
                swap_file_rb="${SWAP_PENDING:-$RECOVERY_DIR/hardware-swap.pending}"
                rm -f -- "$swap_file_rb" && [ ! -e "$swap_file_rb" ] && [ ! -L "$swap_file_rb" ] && fw_fsync_dir "$RECOVERY_DIR" || swap_cleared_ok=0
            else
                swap_cleared_ok=0
            fi
            if [ "$swap_cleared_ok" -eq 0 ]; then
                fw_stop_miner >> "$PROG" 2>&1 || true
                fwprog_note "Previous firmware restored, but transition hold remains active; verify bridge before restarting."
                result_message="$flash_label flash failed; verification hold retained"
                finish_mode=hold
            elif fw_restart_miner >> "$PROG" 2>&1; then
                result_message="$flash_label flash failed; previous verified firmware retained"
                finish_mode=normal
            else
                stop_ok=1
                if command -v fw_stop_miner >/dev/null 2>&1; then
                    fw_stop_miner >> "$PROG" 2>&1 || stop_ok=0
                fi
                fwprog_note "Previous firmware restored, but miner restart failed; verify bridge identity or inspect the miner startup log."
                if [ "$stop_ok" -eq 0 ]; then
                    result_message="$flash_label flash failed; previous firmware restored but miner shutdown could not be confirmed"
                    finish_mode=hold
                else
                    result_message="$flash_label flash failed; previous firmware restored but miner restart failed"
                    finish_mode=normal
                fi
            fi
        fi
    else
        fw_stop_miner >> "$PROG" 2>&1 || true
        fwprog_note "RECOVERY REQUIRED: bridge held in DFU; miner restart suppressed. Flash a validated stock or custom image to recover."
        result_message="$flash_label recovery required; bridge held in DFU"
        finish_mode=recovery
    fi
    flash_finished="$(date +%s)"
    fw_result_write "$flash_op" 0 "$flash_rc" "$flash_started" "$flash_finished" "" "$result_message"
    if [ "$finish_mode" = recovery ]; then
        fw_job_recovery_hold
    elif [ "$finish_mode" = hold ]; then
        hold_busy=0
        if [ "$rollback_in_dfu" -eq 0 ] && [ "$had_pre_busy_retry" -eq 1 ]; then
            hold_busy=1
        fi
        fw_hold_stopped_or_fail_closed "$result_message" "$hold_busy" || true
    else
        fw_job_finish
    fi
    exit "$flash_rc"
}

case "${1:-}" in
  start-job)
    fw_start_job "${2:-}"
    ;;
  run-job)
    fw_ensure_run || exit 1
    if [ "${BKB_START_JOB_PID_CHECK:-0}" = "1" ]; then
        # Wait for fw_start_job() to finish PID publication and release START_LOCK.
        # If PID publication failed, $LOCK is absent or $PIDFILE != $$ and we exit immediately.
        flock -w 10 "$START_LOCK" true || exit 1
        if [ ! -f "$LOCK" ] || [ "$(fw_current_pid 2>/dev/null || true)" != "$$" ]; then
            exit 1
        fi
    fi
    case "${2:-}" in
      verify)
        if [ -f "$RECOVERY_REQUIRED" ]; then
            fw_result_write verify 0 9 "$(date +%s)" "$(date +%s)" "" "bridge recovery required; identity read suppressed"
            fw_job_recovery_hold
            exit 9
        fi
        [ -f "$DFU" ] || { fw_result_write verify 0 1 "$(date +%s)" "$(date +%s)" "" "dfu_flash.py missing"; fw_job_finish; exit 1; }
        fwprog_start || exit 1
        fw_run_verify_job
        ;;
      flash-custom)
        [ -f "$DFU" ] || { fw_result_write flash-custom 0 1 "$(date +%s)" "$(date +%s)" "" "dfu_flash.py missing" "no_state_change=1"; fw_job_finish; exit 1; }
        { [ -f "$FW/ENCODER_READY" ] && [ ! -L "$FW/ENCODER_READY" ]; } || { fw_result_write flash-custom 0 1 "$(date +%s)" "$(date +%s)" "" "ENCODER_READY missing" "no_state_change=1"; fw_job_finish; exit 1; }
        [ -f "$CUSTOM" ] || { fw_result_write flash-custom 0 1 "$(date +%s)" "$(date +%s)" "" "custom image missing" "no_state_change=1"; fw_job_finish; exit 1; }
        have=$(md5sum "$CUSTOM" | cut -d' ' -f1)
        [ "$have" = "$CUSTOM_MD5" ] || { fw_result_write flash-custom 0 1 "$(date +%s)" "$(date +%s)" "" "custom md5 mismatch" "no_state_change=1"; fw_job_finish; exit 1; }
        fw_run_flash_job flash-custom "$CUSTOM" "$CUSTOM_MD5" custom
        ;;
      flash-custom-v2)
        [ -f "$DFU" ] || { fw_result_write flash-custom-v2 0 1 "$(date +%s)" "$(date +%s)" "" "dfu_flash.py missing" "no_state_change=1"; fw_job_finish; exit 1; }
        { [ -f "$FW/ENCODER_READY" ] && [ ! -L "$FW/ENCODER_READY" ]; } || { fw_result_write flash-custom-v2 0 1 "$(date +%s)" "$(date +%s)" "" "ENCODER_READY missing" "no_state_change=1"; fw_job_finish; exit 1; }
        [ -f "$CUSTOM_V2" ] || { fw_result_write flash-custom-v2 0 1 "$(date +%s)" "$(date +%s)" "" "custom V2 image missing" "no_state_change=1"; fw_job_finish; exit 1; }
        have=$(md5sum "$CUSTOM_V2" | cut -d' ' -f1)
        [ "$have" = "$CUSTOM_V2_MD5" ] || { fw_result_write flash-custom-v2 0 1 "$(date +%s)" "$(date +%s)" "" "custom V2 md5 mismatch" "no_state_change=1"; fw_job_finish; exit 1; }
        fw_run_flash_job flash-custom-v2 "$CUSTOM_V2" "$CUSTOM_V2_MD5" custom-v2
        ;;
      revert)
        [ -f "$DFU" ] || { fw_result_write revert 0 1 "$(date +%s)" "$(date +%s)" "" "dfu_flash.py missing" "no_state_change=1"; fw_job_finish; exit 1; }
        [ -f "$STOCK" ] || { fw_result_write revert 0 1 "$(date +%s)" "$(date +%s)" "" "stock image missing" "no_state_change=1"; fw_job_finish; exit 1; }
        have=$(md5sum "$STOCK" | cut -d' ' -f1)
        [ "$have" = "$STOCK_MD5" ] || { fw_result_write revert 0 1 "$(date +%s)" "$(date +%s)" "" "stock md5 mismatch" "no_state_change=1"; fw_job_finish; exit 1; }
        fw_run_flash_job revert "$STOCK" "$STOCK_MD5" stock
        ;;
      *)
        fw_result_write unknown 0 1 "$(date +%s)" "$(date +%s)" "" "bad firmware job"
        fw_job_finish
        exit 1
        ;;
    esac
    ;;
  abort-job)
    fw_cleanup_if_stale
    pid="$(fw_current_pid 2>/dev/null || true)"
    op="$(grep '^op=' "$META" 2>/dev/null | head -n 1 | cut -d= -f2-)"
    if ! fw_pid_running "$pid"; then
        echo '{"ok":false,"error":"no firmware job is running"}'
        exit 1
    fi
    if [ "$op" != "verify" ]; then
        echo '{"ok":false,"error":"firmware writes cannot be aborted"}'
        exit 1
    fi
    if [ -f "$VERIFY_CLEANUP" ]; then
        echo '{"ok":false,"error":"The read has already ended. Waiting for the miner to restart."}'
        exit 1
    fi
    ( : > "$ABORT" ) 2>/dev/null || { echo '{"ok":false,"error":"abort flag write failed"}'; exit 1; }
    chown root:www-data "$ABORT"
    chmod 0640 "$ABORT"
    fwprog_note "Abort requested by web UI; waiting for safe read cleanup."
    echo '{"ok":true,"message":"abort requested; waiting for safe read cleanup"}'
    ;;
  *)
    echo '{"ok":false,"error":"usage: start-job verify|revert|flash-custom|flash-custom-v2 | abort-job"}'; exit 1;;
esac
