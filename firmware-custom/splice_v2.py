#!/usr/bin/env python3
"""Splice the assembled v2/v2-dev stub into a verified stock STM32F407 dump.

Patches:
  1. Erased flash at patch_vma (0x08005000+) -> assembled stub
  2. SET_OPTION dispatch slot @0x08003D80 (0x08000CED -> new_set_option | 1)
  3. GET_INFO fw_ver immediate byte @0x08000952 (0x16 -> 0x20 for v2, 0x21 for v2-dev)
  4. RAM vtable LMA slots @0x08004240..0x08004257 (copied to 0x200000A0..0x200000B7 at boot)

Usage:
  splice_v2.py <dump.bin> <stub.bin> <out.bin> <patch_vma> <fw_ver_byte> \
      <v2_set_option> <v2_set_algo> <v2_send_work_data> <v2_set_nonce_range> \
      <v2_start_work> <v2_stop_chip> <v2_read_result>
"""
import struct
import sys

if len(sys.argv) != 13:
    sys.stderr.write("unexpected argument count: %d\n" % (len(sys.argv) - 1))
    sys.exit(2)

(
    dump_path,
    stub_path,
    out_path,
    patch_vma_s,
    fw_ver_s,
    h_set_option_s,
    h_set_algo_s,
    h_send_work_s,
    h_nonce_range_s,
    h_start_work_s,
    h_stop_chip_s,
    h_read_result_s,
) = sys.argv[1:13]

FLASH_BASE = 0x08000000
DISPATCH_OFF = 0x3D80
GET_INFO_FWV_OFF = 0x0952

patch_vma = int(patch_vma_s, 0)
fw_ver = int(fw_ver_s, 0)
assert fw_ver in (0x20, 0x21), "unexpected v2 fw_ver: 0x%02X" % fw_ver

handlers = [
    ("set_option", DISPATCH_OFF, 0x08000CED, int(h_set_option_s, 0) | 1),
    ("set_algo", 0x4240, 0x08001DD9, int(h_set_algo_s, 0) | 1),
    ("send_work_data", 0x4244, 0x08001B35, int(h_send_work_s, 0) | 1),
    ("set_nonce_range", 0x4248, 0x08001F69, int(h_nonce_range_s, 0) | 1),
    ("start_work", 0x424C, 0x08001D99, int(h_start_work_s, 0) | 1),
    ("stop_chip", 0x4250, 0x08001B11, int(h_stop_chip_s, 0) | 1),
    ("read_result", 0x4254, 0x08001D05, int(h_read_result_s, 0) | 1),
]

dump = bytearray(open(dump_path, "rb").read())
stub = open(stub_path, "rb").read()
assert len(dump) == 1048576, "unexpected stock dump size: %d" % len(dump)

patch_off = patch_vma - FLASH_BASE
region = dump[patch_off : patch_off + len(stub)]
assert all(b == 0xFF for b in region), (
    "refusing to overwrite non-erased flash at 0x%08X" % patch_vma
)

# Verify stock GET_INFO `movs r3, #22` (LE halfword 0x2316 at 0x08000952)
old_insn = struct.unpack_from("<H", dump, GET_INFO_FWV_OFF)[0]
assert old_insn == 0x2316, "unexpected GET_INFO insn 0x%04X at 0x%X" % (
    old_insn,
    GET_INFO_FWV_OFF,
)

# Verify all 7 stock function pointer slots before mutating anything
for name, off, expected_old, new_addr in handlers:
    old = struct.unpack_from("<I", dump, off)[0]
    assert old == expected_old, (
        "unexpected %s word 0x%08X at 0x%X (expected 0x%08X)"
        % (name, old, off, expected_old)
    )
    assert patch_vma <= (new_addr & ~1) < patch_vma + len(stub), (
        "handler %s address 0x%08X outside stub" % (name, new_addr)
    )

# Apply stub, GET_INFO fw_ver immediate, and all 7 function pointers
dump[patch_off : patch_off + len(stub)] = stub
dump[GET_INFO_FWV_OFF] = fw_ver
for name, off, expected_old, new_addr in handlers:
    struct.pack_into("<I", dump, off, new_addr)
    print("  %-16s [0x%04X] 0x%08X -> 0x%08X" % (name, off, expected_old, new_addr))

open(out_path, "wb").write(dump)
print(
    "  stub @0x%08X (%d bytes); GET_INFO fw_ver 0x16 -> 0x%02X; output %d bytes"
    % (patch_vma, len(stub), fw_ver, len(dump))
)
