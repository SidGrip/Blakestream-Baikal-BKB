#!/usr/bin/env bash
# 05-repack.sh — Build the output Blakestream-GaintB-v2.4.img by:
#   1. Copying the original .img to build/
#   2. Mounting the copy's rootfs partition read-write via loop device
#   3. rsync'ing firmware-modified/rootfs/ over the mounted rootfs
#   4. Sync, unmount, detach loop
#   5. SHA-256 the result
#
# Requires sudo.
#
# IMPORTANT: We work on a COPY so the factory image in firmware-original/ stays untouched.

set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    exec sudo --preserve-env=PATH,BKB_FACTORY_IMG,BKB_MNT_BOOT,BKB_MNT_ROOT,BKB_MNT_RW,BKB_IMAGE_OUT "$0" "$@"
fi

HERE="$(cd "$(dirname "$0")/.." && pwd)"
SRC_IMG="${BKB_FACTORY_IMG:-${HERE}/firmware-original/PiZero_GB_180105_V1.0.img}"
OUT_DIR="${BKB_IMAGE_OUT:-${HERE}/build}"
OUT_IMG="${OUT_DIR}/Blakestream-GaintB-v2.4.img"
PARTIAL_IMG="${OUT_IMG}.partial"
ROOTFS_SRC="${HERE}/firmware-modified/rootfs"
MNT="${BKB_MNT_RW:-/mnt/baikal-rw}"
MNT_BOOT="${MNT}-boot"

if [[ ! -f "${SRC_IMG}" ]]; then
    echo "[05-repack] ERROR: ${SRC_IMG} missing." >&2
    exit 1
fi
if [[ ! -d "${ROOTFS_SRC}" ]]; then
    echo "[05-repack] ERROR: ${ROOTFS_SRC} missing. Run 03-snapshot.sh + 04-apply-overlay.sh first." >&2
    exit 1
fi

command -v sunxi-fexc >/dev/null || { echo 'sunxi-tools 1.4.2 or newer is required' >&2; exit 1; }
command -v depmod >/dev/null || { echo 'kmod is required' >&2; exit 1; }
command -v fsck.fat >/dev/null || { echo 'dosfstools is required' >&2; exit 1; }
OUT_DIR_CREATED=0
if [[ ! -e "${OUT_DIR}" ]]; then
    OUT_DIR_CREATED=1
fi
mkdir -p "${OUT_DIR}" "${MNT}" "${MNT_BOOT}"
if [[ -e "${OUT_IMG}" || -e "${PARTIAL_IMG}" || -L "${OUT_IMG}" || -L "${PARTIAL_IMG}" ]]; then
    echo "[05-repack] ERROR: output already exists; choose a fresh BKB_IMAGE_OUT directory." >&2
    exit 1
fi
if mountpoint -q "${MNT}" || mountpoint -q "${MNT_BOOT}"; then
    echo "[05-repack] ERROR: mount point already in use: ${MNT}" >&2
    exit 1
fi

echo "[05-repack] Copying factory image to ${OUT_IMG} (this is large, takes a moment) ..."
cp --reflink=auto "${SRC_IMG}" "${PARTIAL_IMG}"

echo "[05-repack] Attaching loop device with partition scanning ..."
LOOP=$(losetup -fP --show "${PARTIAL_IMG}")
echo "[05-repack] Loop: ${LOOP}"
mounted=0
boot_mounted=0
cleanup() {
    if [[ "$boot_mounted" == 1 ]]; then
        sync
        umount "${MNT_BOOT}" || return 1
        boot_mounted=0
    fi
    if [[ "$mounted" == 1 ]]; then
        echo "[05-repack] Cleanup: syncing and unmounting ..."
        sync
        umount "${MNT}" || return 1
        mounted=0
    fi
    losetup -d "${LOOP}"
}
trap cleanup EXIT

# Wait for udev to populate FSTYPE on the partition nodes — without this
# the lsblk lookup below races and returns empty before the kernel has
# finished probing. Seen on Ubuntu 24.04 host with the BK-B factory image.
udevadm settle || true
partprobe "${LOOP}" 2>/dev/null || true
sleep 1

# Identify the rootfs partition. Prefer ext4 detection via blkid (more
# reliable than lsblk FSTYPE which races udev). Falls back to lsblk if
# blkid is missing.
PART_ROOT=""
for p in "${LOOP}p1" "${LOOP}p2" "${LOOP}p3" "${LOOP}"; do
    [[ -b "${p}" ]] || continue
    fstype=$(blkid -o value -s TYPE "${p}" 2>/dev/null || lsblk -no FSTYPE "${p}" 2>/dev/null || true)
    if [[ "${fstype}" =~ ^ext[234]$ ]]; then
        PART_ROOT="${p}"
        echo "[05-repack] Detected rootfs partition: ${p} (${fstype})"
        break
    fi
done

if [[ -z "${PART_ROOT}" ]]; then
    echo "[05-repack] ERROR: could not find ext4 rootfs partition on ${LOOP}" >&2
    exit 1
fi

# Repair inherited FAT metadata only on the disposable image copy.
echo "[05-repack] Checking boot filesystem ..."
fat_status=0
fsck.fat -a "${LOOP}p1" || fat_status=$?
if (( fat_status > 1 )); then
    echo "[05-repack] ERROR: boot filesystem repair failed (${fat_status})." >&2
    exit 1
fi
fsck.fat -n "${LOOP}p1"

echo "[05-repack] Mounting ${PART_ROOT} -> ${MNT} (rw)"
mount "${PART_ROOT}" "${MNT}"
mounted=1

# Make the onboard adapter discoverable; NetworkManager still starts its radio off.
mount "${LOOP}p1" "${MNT_BOOT}"
boot_mounted=1
python3 "${HERE}/scripts/prepare-image-wifi.py" "${MNT_BOOT}/script.bin"
umount "${MNT_BOOT}"
boot_mounted=0
fsck.fat -n "${LOOP}p1"
depmod -b "${ROOTFS_SRC}" 3.4.39

# Validate before any privileged recursive metadata change. A hardlink under
# the webroot would otherwise make chown/chmod mutate its other inode name.
bash "${HERE}/scripts/validate-webroot-tree.sh" "${ROOTFS_SRC}/var/www"
# Seal directories first so an unprivileged checkout owner cannot add a new
# entry between validation and the file-mode pass below.
find -P "${ROOTFS_SRC}/var/www" -xdev -type d -exec chown root:root {} + -exec chmod 0755 {} +
bash "${HERE}/scripts/validate-webroot-tree.sh" "${ROOTFS_SRC}/var/www"

echo "[05-repack] Fixing ownership: chown -R 0:0 on modified rootfs ..."
# Overlay files inherit the host account's numeric uid. On the controller,
# uid 1000 belongs to baikal. rsync --numeric-ids can copy host ownership into the image,
# breaking /usr/bin/sudo (needs root + setuid), /etc/sudoers, lighttpd log dir, etc.
# Fix: chown the entire rootfs to root:root first, then fix the known non-root paths.
chown -hR 0:0 "${ROOTFS_SRC}/"
for path in opt opt/scripta opt/scripta/bin opt/scripta/startup opt/scripta/firmware opt/scripta/policy; do
    if [[ -d "${ROOTFS_SRC}/${path}" && ! -L "${ROOTFS_SRC}/${path}" ]]; then
        chmod 0755 "${ROOTFS_SRC}/${path}"
    fi
done
# /home/baikal should be uid 1000 (baikal on the Pi)
if [[ -d "${ROOTFS_SRC}/home/baikal" ]]; then
    chown -hR 1000:1000 "${ROOTFS_SRC}/home/baikal"
fi
# Dashboard code and static assets are read-only to the lighttpd/PHP account.
# Writable application state belongs under /opt/scripta/{etc,var} or /run,
# never beside executable PHP. This prevents a compromised www-data process
# from replacing the authentication and request-integrity boundary.
if [[ -d "${ROOTFS_SRC}/var/www" ]]; then
    # Directories were sealed before the global chown. Revalidate immediately
    # before touching files and require the same single-link invariant in find.
    bash "${HERE}/scripts/validate-webroot-tree.sh" "${ROOTFS_SRC}/var/www"
    find -P "${ROOTFS_SRC}/var/www" -xdev -type f -links 1 -exec chmod 0644 {} +
fi
# /var/log/lighttpd should be www-data
if [[ -d "${ROOTFS_SRC}/var/log/lighttpd" ]]; then
    chown -hR 33:33 "${ROOTFS_SRC}/var/log/lighttpd"
fi
# /var/cache/lighttpd is where mod_compress writes gzipped cache files for
# static assets (partials/, ng/, js/). Without www-data write here, the
# Miner page partial (and others) fail to load with mod_compress errors.
if [[ -d "${ROOTFS_SRC}/var/cache/lighttpd" ]]; then
    chown -hR 33:33 "${ROOTFS_SRC}/var/cache/lighttpd"
fi
# Scripta config files written by f_blakestream.php / f_settings.php / f_backup.php
# must be writable by www-data. The etc dir itself needs to be group-writable so
# atomic temp+rename saves work.
if [[ -d "${ROOTFS_SRC}/opt/scripta/etc" ]]; then
    chgrp 33 "${ROOTFS_SRC}/opt/scripta/etc"
    chmod 775 "${ROOTFS_SRC}/opt/scripta/etc"
    # Blakestream-managed JSONs + factory files PHP needs to write (settings,
    # web password, sgminer options). Without these the Settings tab silently
    # fails to save — file_put_contents() returns false and the toast says
    # "Configuration saved" but nothing actually persists.
    for f in saved-pools.json board-assignments.json clock-profiles.json clock-rules.json temp-config.json temp-state.json failover-config.json \
             scripta.conf uipasswd miner.options.json miner.pools.json; do
        if [[ -f "${ROOTFS_SRC}/opt/scripta/etc/${f}" ]]; then
            chown 33:33 "${ROOTFS_SRC}/opt/scripta/etc/${f}"
        fi
    done
    if [[ -f "${ROOTFS_SRC}/opt/scripta/etc/uipasswd" ]]; then
        chmod 600 "${ROOTFS_SRC}/opt/scripta/etc/uipasswd"
    fi
fi
# /opt/scripta/var (pool history, rrd graphs) is also written by www-data
if [[ -d "${ROOTFS_SRC}/opt/scripta/var" ]]; then
    chown -hR 33:33 "${ROOTFS_SRC}/opt/scripta/var"
fi
# /usr/bin/sudo needs setuid
if [[ -f "${ROOTFS_SRC}/usr/bin/sudo" ]]; then
    chmod 4755 "${ROOTFS_SRC}/usr/bin/sudo"
fi
# /etc/sudoers and sudoers.d must not be group-writable or owned by a normal
# user, otherwise sudo rejects the policy and web-triggered restart helpers fail.
if [[ -f "${ROOTFS_SRC}/etc/sudoers" ]]; then
    chown 0:0 "${ROOTFS_SRC}/etc/sudoers"
    chmod 440 "${ROOTFS_SRC}/etc/sudoers"
fi
if [[ -d "${ROOTFS_SRC}/etc/sudoers.d" ]]; then
    chown 0:0 "${ROOTFS_SRC}/etc/sudoers.d"
    chmod 755 "${ROOTFS_SRC}/etc/sudoers.d"
    find "${ROOTFS_SRC}/etc/sudoers.d" -type f -exec chown 0:0 {} \; -exec chmod 440 {} \;
fi
# /etc/cron.d/* must be 644 — group/other-writable files are silently
# skipped by cron with INSECURE MODE in the daemon log.
if [[ -d "${ROOTFS_SRC}/etc/cron.d" ]]; then
    chmod 644 "${ROOTFS_SRC}"/etc/cron.d/* 2>/dev/null || true
fi
# Normalize Blakestream systemd units/drop-ins and lighttpd configs to 0644/0755
# so host checkout umask (0002) never leaves group-writable 0664/0775 root files.
if [[ -d "${ROOTFS_SRC}/etc/systemd/system" ]]; then
    find "${ROOTFS_SRC}/etc/systemd/system" -maxdepth 2 -type f \( -name 'blakestream-*' -o -path '*/blakestream-*.conf' \) -exec chmod 0644 {} +
    for d in cron.service.d lighttpd.service.d NetworkManager.service.d ssh.service.d; do
        if [[ -d "${ROOTFS_SRC}/etc/systemd/system/${d}" && ! -L "${ROOTFS_SRC}/etc/systemd/system/${d}" ]]; then
            chmod 0755 "${ROOTFS_SRC}/etc/systemd/system/${d}"
        fi
    done
fi
for d in etc/lighttpd etc/lighttpd/conf-available; do
    if [[ -d "${ROOTFS_SRC}/${d}" && ! -L "${ROOTFS_SRC}/${d}" ]]; then
        chmod 0755 "${ROOTFS_SRC}/${d}"
    fi
done
for f in etc/lighttpd/lighttpd.conf etc/lighttpd/conf-available/10-accesslog.conf etc/lighttpd/conf-available/15-fastcgi-php.conf; do
    if [[ -f "${ROOTFS_SRC}/${f}" && ! -L "${ROOTFS_SRC}/${f}" ]]; then
        chmod 0644 "${ROOTFS_SRC}/${f}"
    fi
done
# Add www-data to systemd-journal group so f_dev.php's journal-backed log
# sources (syslog/kern/daemon/auth/recorder) can read via journalctl. Edit
# /etc/group in place so it persists across reboots without runtime usermod.
if [[ -f "${ROOTFS_SRC}/etc/group" ]]; then
    if grep -q '^systemd-journal:' "${ROOTFS_SRC}/etc/group"; then
        # Append www-data to the systemd-journal group line if not already there.
        awk -F: 'BEGIN{OFS=":"} {
            if ($1=="systemd-journal") {
                # split current member list, add www-data if missing, dedup
                n=split($4,m,",");
                seen=0;
                for (i=1;i<=n;i++) if (m[i]=="www-data") seen=1;
                if (!seen) $4 = ($4=="" ? "www-data" : $4 ",www-data");
            }
            print
        }' "${ROOTFS_SRC}/etc/group" > "${ROOTFS_SRC}/etc/group.tmp" \
            && mv "${ROOTFS_SRC}/etc/group.tmp" "${ROOTFS_SRC}/etc/group"
    fi
fi

echo "[05-repack] rsync'ing modified rootfs into image ..."
# Exclude the kernel pseudo-filesystems just in case the modified rootfs has stale /dev /proc /sys
rsync -aHAX --numeric-ids \
    --exclude='/dev/*' --exclude='/proc/*' --exclude='/sys/*' --exclude='/run/*' --exclude='/tmp/*' \
    --info=progress2 --human-readable \
    "${ROOTFS_SRC}/" "${MNT}/"
bash "${HERE}/scripts/prune-rootfs.sh" "${MNT}"

echo "[05-repack] Sync ..."
sync

# trap will umount + detach
cleanup
trap - EXIT
mv "${PARTIAL_IMG}" "${OUT_IMG}"

echo "[05-repack] Generating SHA-256 ..."
(cd "${OUT_DIR}" && sha256sum "$(basename "${OUT_IMG}")") > "${OUT_IMG}.sha256"
cat "${OUT_IMG}.sha256"

INVOKING_USER="${SUDO_USER:-$(id -un)}"
INVOKING_GROUP="$(id -gn "${INVOKING_USER}")"
if [[ "${OUT_DIR_CREATED}" == 1 ]]; then
    chown "${INVOKING_USER}:${INVOKING_GROUP}" "${OUT_DIR}" 2>/dev/null || true
fi
chown "${INVOKING_USER}:${INVOKING_GROUP}" "${OUT_IMG}" "${OUT_IMG}.sha256" 2>/dev/null || true

echo "[05-repack] Done. Output: ${OUT_IMG}"
