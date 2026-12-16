#!/bin/sh
# Prepare the web-writable runtime plus isolated directories used by root
# helpers. This script accepts no arguments and must run as root.

set -eu

[ "$#" -eq 0 ] || { echo "prepare-runtime-dir: arguments are not accepted" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || { echo "prepare-runtime-dir: root is required" >&2; exit 1; }

runtime_dir=/run/blakestream
miner_runtime_dir=/run/blakestream-miner
miner_log_dir=/var/log/blakestream-miner
control_runtime_dir=/run/blakestream-control
firmware_runtime_dir=/run/blakestream-firmware
security_runtime_dir=/run/blakestream-security
security_log_dir=/var/log/blakestream-security
firstboot_state_dir=/var/lib/blakestream-firstboot
firstboot_log_dir=/var/log/blakestream-firstboot
identity_state_dir=/var/lib/blakestream-identity
backup_runtime_dir=/run/blakestream-backup
backup_state_dir=/var/lib/blakestream-backups

prepare_sealed_dir() {
    dir="$1"
    owner="$2"
    final_mode="$3"
    if [ -L "$dir" ] || { [ -e "$dir" ] && [ ! -d "$dir" ]; }; then
        echo "ERROR: unsafe privileged runtime path: $dir" >&2
        exit 1
    fi
    if [ ! -d "$dir" ]; then
        mkdir -m 0700 "$dir"
    fi
    current_owner="$(stat -c '%U:%G' "$dir" 2>/dev/null || echo unsafe)"
    current_mode="$(stat -c '%a' "$dir" 2>/dev/null || echo unsafe)"
    expected_mode="${final_mode#0}"
    case "$current_mode" in *[!0-7]*|'') echo "ERROR: unreadable privileged runtime mode: $dir" >&2; exit 1;; esac
    # The parent of every path in this function is root-owned. When the
    # directory already has the exact sealed owner and mode (never
    # group/world writable), leave it in place so concurrent www-data readers
    # do not hit a transient EACCES window; otherwise seal to root:root 0700
    # before inspecting any child (child hard links are rejected below).
    if [ "$current_owner" != "$owner" ] || [ "$current_mode" != "$expected_mode" ]; then
        chown root:root "$dir"
        chmod 0700 "$dir"
        chown "$owner" "$dir"
        chmod "$final_mode" "$dir"
    fi
}

inspect_runtime_entry() {
    # Single atomic lstat(2) via GNU stat (without -L):
    # Sets ENTRY_STATE (missing | reg | unsafe_nonreg), ENTRY_UID, ENTRY_NLINK.
    # Aborts on any non-ENOENT stat failure, malformed output, or unsafe directory
    # so transient metadata failures can never unlink or split an active lock inode.
    path="$1"
    ENTRY_STATE=""
    ENTRY_UID=""
    ENTRY_NLINK=""
    if l_meta="$(LC_ALL=C stat -c '%F|%u|%h' "$path" 2>&1)"; then
        case "$l_meta" in
            *'|'*'|'*'|'*) echo "ERROR: unreadable runtime metadata: $path" >&2; exit 1;;
            *'|'*'|'*) ;;
            *) echo "ERROR: unreadable runtime metadata: $path" >&2; exit 1;;
        esac
        l_type="${l_meta%%|*}"
        l_rest="${l_meta#*|}"
        l_uid="${l_rest%%|*}"
        l_nlink="${l_rest#*|}"
        case "$l_uid" in ''|*[!0-9]*) echo "ERROR: unreadable runtime metadata: $path" >&2; exit 1;; esac
        case "$l_nlink" in ''|*[!0-9]*) echo "ERROR: unreadable runtime metadata: $path" >&2; exit 1;; esac
        case "$l_type" in
            "regular file"|"regular empty file")
                ENTRY_STATE=reg
                ENTRY_UID="$l_uid"
                ENTRY_NLINK="$l_nlink"
                ;;
            "symbolic link"|"fifo"|"socket"|"character special file"|"block special file")
                ENTRY_STATE=unsafe_nonreg
                ;;
            *)
                echo "ERROR: unsafe runtime path type ($l_type): $path" >&2
                exit 1
                ;;
        esac
    else
        case "$l_meta" in
            *'No such file or directory'*)
                ENTRY_STATE=missing
                ;;
            *)
                echo "ERROR: unreadable runtime metadata: $path" >&2
                exit 1
                ;;
        esac
    fi
}

sanitize_root_file() {
    path="$1"
    owner="$2"
    mode="$3"
    inspect_runtime_entry "$path"
    if [ "$ENTRY_STATE" = missing ]; then
        return 0
    fi
    if [ "$ENTRY_STATE" = unsafe_nonreg ]; then
        rm -f -- "$path"
        return 0
    fi
    # A root-owned hard link planted before this directory was sealed would
    # make the metadata repair affect an inode outside the runtime tree.
    # Remove the runtime name instead of touching any multiply-linked inode.
    if [ "$ENTRY_NLINK" != 1 ] || [ "$ENTRY_UID" != 0 ]; then
        rm -f -- "$path"
        return 0
    fi
    chown "$owner" "$path"
    chmod "$mode" "$path"
}

sanitize_shared_lock_file() {
    # Shared root/www-data lock files (e.g. combined-history.lock, pool-settings.lock):
    # keep the existing inode intact when it is already a regular single-link file owned
    # by root or www-data so active flocks cannot be split across two inodes.
    path="$1"
    owner="$2"
    mode="$3"
    www_uid="$(id -u www-data 2>/dev/null || echo 33)"
    inspect_runtime_entry "$path"
    need_create=0
    if [ "$ENTRY_STATE" = missing ]; then
        need_create=1
    elif [ "$ENTRY_STATE" = unsafe_nonreg ]; then
        rm -f -- "$path"
        need_create=1
    elif [ "${ENTRY_UID}:${ENTRY_NLINK}" != "0:1" ] && [ "${ENTRY_UID}:${ENTRY_NLINK}" != "${www_uid}:1" ]; then
        rm -f -- "$path"
        need_create=1
    fi
    if [ "$need_create" -eq 1 ]; then
        : > "$path"
    fi
    chown "$owner" "$path"
    chmod "$mode" "$path"
}

validate_critical_root_file() {
    path="$1"
    mode="$2"
    if [ ! -e "$path" ] && [ ! -L "$path" ]; then
        return 0
    fi
    # Absence means no recovery hold. Any existing name must therefore be an
    # unambiguous marker, never something repair may silently discard and
    # reinterpret as absence.
    if [ -L "$path" ] || [ ! -f "$path" ]; then
        echo "ERROR: unsafe critical recovery marker: $path" >&2
        exit 1
    fi
    if [ "$(stat -c '%u:%h' "$path" 2>/dev/null || echo unsafe)" != "0:1" ]; then
        echo "ERROR: unsafe critical recovery marker metadata: $path" >&2
        exit 1
    fi
    chown root:root "$path"
    chmod "$mode" "$path"
}

sanitize_firstboot_result() {
    path="$1"
    if [ ! -e "$path" ] && [ ! -L "$path" ]; then
        return 0
    fi
    if [ ! -L "$path" ] && [ -f "$path" ] && \
       [ "$(stat -c '%u:%h' "$path" 2>/dev/null || echo unsafe)" = "0:1" ]; then
        chown root:www-data "$path"
        chmod 0640 "$path"
        return 0
    fi
    # Never unlink an invalid result.json before its replacement exists:
    # prepare a 0-byte root-owned regular file in the same directory, fsync it,
    # atomically rename it over the invalid entry, and fsync the directory.
    # Preserve the original entry and fail closed on any error.
    if [ -d "$path" ] && [ ! -L "$path" ]; then
        echo "ERROR: unsafe directory at firstboot result path: $path" >&2
        exit 1
    fi
    res_dir="$(dirname "$path")"
    res_tmp="$(mktemp "$res_dir/.result.sanitize.XXXXXX")" || exit 1
    if ! chown root:www-data "$res_tmp" || ! chmod 0640 "$res_tmp"; then
        rm -f -- "$res_tmp"
        exit 1
    fi
    if ! /usr/bin/python3 -c '
import os, sys
tmp, dst, parent = sys.argv[1], sys.argv[2], sys.argv[3]
fd = os.open(tmp, os.O_RDONLY)
try:
    os.fsync(fd)
finally:
    os.close(fd)
os.replace(tmp, dst)
dfd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
try:
    os.fsync(dfd)
finally:
    os.close(dfd)
' "$res_tmp" "$path" "$res_dir"; then
        rm -f -- "$res_tmp"
        exit 1
    fi
}

mkdir -p "$runtime_dir"
chown root:www-data "$runtime_dir"
chmod 0775 "$runtime_dir"

# Privileged writers never use the 0775 web runtime. Web diagnostics receive
# group-read access to files in these sealed (non-group-writable) directories.
prepare_sealed_dir "$miner_runtime_dir" root:www-data 0750
prepare_sealed_dir "$miner_log_dir" root:www-data 0750
prepare_sealed_dir "$control_runtime_dir" root:www-data 0750
prepare_sealed_dir "$firmware_runtime_dir" root:www-data 0750
prepare_sealed_dir "$security_runtime_dir" root:www-data 0750
prepare_sealed_dir "$security_log_dir" root:www-data 0750
prepare_sealed_dir "$firstboot_state_dir" root:www-data 0750
prepare_sealed_dir "$firstboot_log_dir" root:www-data 0750
prepare_sealed_dir "$identity_state_dir" root:root 0700
prepare_sealed_dir "$backup_runtime_dir" root:www-data 0750
prepare_sealed_dir "$backup_state_dir" root:root 0700

# A previous development image may have used weaker directory permissions.
# Remove unsafe known entries before restoring group read/execute access.
for protected_path in \
    "$miner_runtime_dir/scripta-runtime-miner.conf" \
    "$miner_runtime_dir/scripta-runtime-poolmap.json" \
    "$miner_runtime_dir/miner-api-hang.count" \
    "$control_runtime_dir/fan-control-state.json" \
    "$control_runtime_dir/temp-state.json" \
    "$firmware_runtime_dir/bkb-firmware-progress.log" \
    "$firmware_runtime_dir/bkb-firmware.lock" \
    "$firmware_runtime_dir/bkb-firmware.pid" \
    "$firmware_runtime_dir/bkb-firmware-meta.env" \
    "$firmware_runtime_dir/bkb-firmware-result.env" \
    "$firmware_runtime_dir/bkb-firmware-phase" \
    "$firmware_runtime_dir/bkb-firmware-abort" \
    "$firmware_runtime_dir/bkb-firmware-verify-cleanup" \
    "$firmware_runtime_dir/bkb-boot-check.json" \
    "$firmware_runtime_dir/bkb-boot-check.done" \
    "$security_log_dir/ssh.log" \
    "$firstboot_log_dir/firmware-firstboot.log"
do
    sanitize_root_file "$protected_path" root:www-data 0640
done
sanitize_firstboot_result "$firstboot_state_dir/result.json"
sanitize_root_file "$miner_runtime_dir/sgminer.log" root:www-data 0660
sanitize_root_file "$miner_log_dir/sgminer.log" root:www-data 0660
sanitize_root_file "$firmware_runtime_dir/bkb-firmware-result-applied" root:www-data 0660
sanitize_root_file "$firmware_runtime_dir/bkb-firmware-apply.lock" root:www-data 0660
if [ ! -f "$firmware_runtime_dir/bkb-firmware-apply.lock" ]; then
    : > "$firmware_runtime_dir/bkb-firmware-apply.lock"
    chown root:www-data "$firmware_runtime_dir/bkb-firmware-apply.lock"
    chmod 0660 "$firmware_runtime_dir/bkb-firmware-apply.lock"
fi
sanitize_root_file "$firmware_runtime_dir/bkb-firmware-start.lock" root:root 0600
sanitize_root_file "$miner_runtime_dir/sgminer.log.lock" root:root 0600
sanitize_root_file "$miner_log_dir/sgminer.log.lock" root:root 0600
sanitize_root_file "$control_runtime_dir/fan-controller.lock" root:root 0600
sanitize_root_file "$security_runtime_dir/sshd-journal.cursor" root:root 0600
sanitize_root_file "$security_log_dir/ssh.log.lock" root:root 0600
sanitize_root_file "$firstboot_state_dir/firmware-firstboot.pending" root:root 0644
validate_critical_root_file "$firstboot_state_dir/hardware-swap.pending" 0600
validate_critical_root_file "$firstboot_state_dir/firmware-recovery-required" 0600
sanitize_root_file "$identity_state_dir/entropy-provisioned" root:root 0600
sanitize_root_file "$backup_runtime_dir/backup-export.zip" root:www-data 0640
sanitize_root_file "$backup_runtime_dir/backup-settings.lock" root:root 0600
sanitize_shared_lock_file "$runtime_dir/combined-history.lock" root:www-data 0660
sanitize_shared_lock_file "$runtime_dir/pool-settings.lock" root:www-data 0660

# If a recorder is killed during an atomic JSON write, its temporary file can
# remain in tmpfs and slowly consume the controller's limited RAM.
find "$runtime_dir" -maxdepth 1 -type f -name '*.tmp' -mmin +10 -exec rm -f {} \; 2>/dev/null || true
find "$miner_runtime_dir" -maxdepth 1 -type f -name '.*.tmp.*' -mmin +10 -exec rm -f {} \; 2>/dev/null || true
find "$firmware_runtime_dir" -maxdepth 1 -type f -name '.*.tmp.*' -mmin +10 -exec rm -f {} \; 2>/dev/null || true
find "$security_runtime_dir" -maxdepth 1 -type f -name '.sshd-*' -mmin +10 -exec rm -f {} \; 2>/dev/null || true

# Remove exact legacy names from the world-writable /tmp location. rm removes
# a malicious symlink itself and never follows it to its target.
for legacy_path in \
    /tmp/scripta-runtime-miner.conf \
    /tmp/blakestream-combined-history.lock \
    /tmp/scripta-runtime-poolmap.json \
    /tmp/scripta-runtime-miner.conf.tmp \
    /tmp/scripta-runtime-poolmap.json.tmp \
    /tmp/build-miner-runtime.err
do
    if [ -e "$legacy_path" ] || [ -L "$legacy_path" ]; then
        rm -f -- "$legacy_path"
    fi
done

# Never migrate or read these former privileged outputs from the web-writable
# runtime. Unlinking an exact name removes a planted symlink itself.
for legacy_path in \
    /run/blakestream/sgminer.log \
    /run/blakestream/fan-control-state.json \
    /run/blakestream/fan-controller.lock \
    /run/blakestream/temp-state.json \
    /run/blakestream/sshd-journal.cursor \
    /run/blakestream/bkb-firmware-progress.log \
    /run/blakestream/bkb-firmware.lock \
    /run/blakestream/bkb-firmware.pid \
    /run/blakestream/bkb-firmware-meta.env \
    /run/blakestream/bkb-firmware-result.env \
    /run/blakestream/bkb-firmware-phase \
    /run/blakestream/bkb-firmware-abort \
    /run/blakestream/bkb-firmware-result-applied
do
    if [ -e "$legacy_path" ] || [ -L "$legacy_path" ]; then
        rm -f -- "$legacy_path"
    fi
done
