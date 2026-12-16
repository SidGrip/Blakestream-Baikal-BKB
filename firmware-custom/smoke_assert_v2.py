#!/usr/bin/env python3
"""Unicorn Cortex-M4 emulation contract tests for BK-B Custom V2 and V2-dev firmware.

Verifies:
  1. Structural layout (1 MiB image, SET_OPTION dispatch, 6 RAM vtable LMA hooks,
     GET_INFO fw_ver=0x20 for v2 and 0x21 for v2-dev).
  2. GET_INFO reply payload shape and fw_ver byte.
  3. Negative control on V1: proves V1 corrupts Board 0's register page after Board 2
     runs a different algorithm.
  4. Simultaneous 3-board + per-chip 5-algorithm isolation on V2 and V2-dev
     (Blake256r8 0x31, Decred 0x33, Sia 0x34, LBRY 0x36, Pascal 0x37) across all 6
     vtable operations (set_algo, send_work_data, set_nonce_range, start_work,
     stop_chip, read_result), starting from poisoned cold SRAM at 0x20003000.
  5. V2-dev SET_OPTION diagnostic failure codes (0xE0/0xE1/0xE2/0xA0..A2/0xB0..BB/0xD1..D7)
     and per-board SRAM telemetry counters at 0x200031A0..0x200031FF.

Usage:
  smoke_assert_v2.py [v2.bin] [v2-dev.bin] [v1.bin]
"""
import os
import struct
import sys
from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_CODE,
    UC_MODE_THUMB,
    Uc,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
    UC_CPU_ARM_CORTEX_M4,
)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
FLASH_BASE = 0x08000000
RAM_BASE = 0x20000000
RAM_SIZE = 0x20000
PERIPH_BASE = 0x40000000
PERIPH_SIZE = 0x00100000
USB_BASE = 0x50000000
USB_SIZE = 0x00040000
DATA_LMA = 0x080041A0
DATA_VMA = 0x20000000
DATA_LEN = 0x29C
TRAP = 0x080FFFF0

REPLY_SENDER = 0x080005FC
GET_INFO_ENTRY = 0x08000951
SET_OPTION_ENTRY = 0x08005001
FRAME_BUILDER = 0x080018BC      # (target, chip, reg, val) -> bool
REG_WRITE32 = 0x08001980        # (target, chip, reg, val32) -> bool
REG_READ32 = 0x080019AA         # (target, chip, reg, out_ptr) -> bool
BOARD_SENDER = 0x08001A64
BOARD_SENDER_RET = 0x08001AF4
COUNTED_DELAY = 0x080006F0

VTABLE_RAM = 0x20000090
STATE_BASE = 0x20000E18
STATE_STRIDE = 0x374


def new_mcu(img_bytes, poison_v2_ram=True):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    try:
        uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    except Exception:
        pass
    uc.mem_map(FLASH_BASE, 0x100000)
    uc.mem_write(FLASH_BASE, img_bytes)
    uc.mem_map(RAM_BASE, RAM_SIZE)
    uc.mem_write(
        DATA_VMA, img_bytes[DATA_LMA - FLASH_BASE : DATA_LMA - FLASH_BASE + DATA_LEN]
    )
    if poison_v2_ram:
        uc.mem_write(0x20003000, bytes([0xA5]) * 0x400)
    uc.mmio_map(PERIPH_BASE, PERIPH_SIZE, lambda *a: 0x03, None, lambda *a: None, None)
    uc.mmio_map(USB_BASE, USB_SIZE, lambda *a: 0, None, lambda *a: None, None)
    uc.mem_map(0x00000000, 0x10000)
    return uc


def call_fn(uc, addr, r0=0, r1=0, r2=0, r3=0, stop_at=TRAP, max_insns=200000):
    uc.reg_write(UC_ARM_REG_SP, 0x20020000)
    uc.reg_write(UC_ARM_REG_LR, TRAP | 1)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, r2)
    uc.reg_write(UC_ARM_REG_R3, r3)
    uc.emu_start(addr | 1, stop_at & ~1, count=max_insns)
    return uc.reg_read(UC_ARM_REG_R0)


def check_structure(img_bytes, expect_fwv, expect_v2_vtable=True):
    assert len(img_bytes) == 1048576, "image must be 1 MiB"
    disp = struct.unpack_from("<I", img_bytes, 0x3D80)[0]
    assert disp == 0x08005001, "unexpected SET_OPTION dispatch 0x%08X" % disp
    fwv = img_bytes[0x0952]
    assert fwv == expect_fwv, "unexpected GET_INFO fw_ver 0x%02X (expected 0x%02X)" % (
        fwv,
        expect_fwv,
    )
    if expect_v2_vtable:
        for off in (0x4240, 0x4244, 0x4248, 0x424C, 0x4250, 0x4254):
            ptr = struct.unpack_from("<I", img_bytes, off)[0]
            assert 0x08005001 <= ptr < 0x08008000 and (ptr & 1) == 1, (
                "bad vtable LMA @0x%04X: 0x%08X" % (off, ptr)
            )


def check_get_info(img_bytes, expect_fwv):
    uc = new_mcu(img_bytes)
    # Seed board 1 clock index=30, asic_count=64, startup_ok=63
    st1 = STATE_BASE + 1 * STATE_STRIDE
    uc.mem_write(st1 + 0x300, bytes([63, 64, 30]))
    frame = 0x20010000
    uc.mem_write(frame, bytes([1, 2, 0, 0]) + bytes(220))
    call_fn(uc, GET_INFO_ENTRY, r0=frame, stop_at=REPLY_SENDER)
    assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
    reply = bytes(uc.mem_read(frame, 12))
    paylen = struct.unpack_from("<I", bytes(uc.mem_read(frame + 0xD8, 4)), 0)[0]
    assert paylen == 7, "GET_INFO payload len=%d (expected 7)" % paylen
    assert reply[0] == 1 and reply[2] == 0 and reply[3] == 1
    assert reply[4] == expect_fwv, "GET_INFO data[0]=0x%02X (expected 0x%02X)" % (
        reply[4],
        expect_fwv,
    )
    assert reply[5] == 0x91 and reply[6] == 0x07
    assert reply[7] == 240  # 480 MHz >> 1
    assert reply[8] == 64 and reply[9] == 63 and reply[10] == 0x91


def run_multi_algo_matrix(img_bytes, expect_isolated, is_dev=False):
    uc = new_mcu(img_bytes, poison_v2_ram=True)
    reg_ops = []

    def stub_io(uc, address, size, ud):
        t = uc.reg_read(UC_ARM_REG_R0)
        c = uc.reg_read(UC_ARM_REG_R1)
        reg = uc.reg_read(UC_ARM_REG_R2)
        val = uc.reg_read(UC_ARM_REG_R3)
        sp = uc.reg_read(UC_ARM_REG_SP)
        assert sp % 8 == 0, "SP 0x%08X not 8-byte aligned at 0x%08X" % (sp, address)
        if address == FRAME_BUILDER:
            reg_ops.append(("W16", t, c, reg, val))
            uc.reg_write(UC_ARM_REG_R0, 1)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
        elif address == REG_WRITE32:
            reg_ops.append(("W32", t, c, reg, val))
            uc.reg_write(UC_ARM_REG_R0, 1)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)
        elif address == REG_READ32:
            reg_ops.append(("R32", t, c, reg, val))
            # Return status=0 (bit 31 clear, low byte=work_idx 7) on status reg 0x?B0,
            # or nonce=0x12345678 on nonce reg 0x?B1/0x?B3 so read_result exercises all 3 reads!
            if (reg & 0xFF) == 0xB0:
                uc.mem_write(val, struct.pack("<I", 0x00000007))
            else:
                uc.mem_write(val, struct.pack("<I", 0x12345678))
            uc.reg_write(UC_ARM_REG_R0, 1)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

    uc.hook_add(UC_HOOK_CODE, stub_io, begin=FRAME_BUILDER, end=FRAME_BUILDER)
    uc.hook_add(UC_HOOK_CODE, stub_io, begin=REG_WRITE32, end=REG_WRITE32)
    uc.hook_add(UC_HOOK_CODE, stub_io, begin=REG_READ32, end=REG_READ32)

    def vt(off):
        return struct.unpack_from("<I", bytes(uc.mem_read(VTABLE_RAM + off, 4)), 0)[0]

    fn_set_algo = vt(0x10)
    fn_send_work = vt(0x14)
    fn_nonce_range = vt(0x18)
    fn_start_work = vt(0x1C)
    fn_stop_chip = vt(0x20)
    fn_read_result = vt(0x24)

    # Uninitialized chip stop_chip must safely restore 0xFFFF and return 0 with zero SPI writes
    reg_ops.clear()
    rc_uninit = call_fn(uc, fn_stop_chip, r0=11, r1=15)
    assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
    if expect_isolated:
        assert rc_uninit == 0 and len(reg_ops) == 0, "uninit stop_chip wrote SPI: %r" % (reg_ops,)

    # Program 5 distinct algorithms across 3 boards (including mixed chips on same board!)
    chips = [
        # (target, chip, algo, expected_page)
        (0, 0, 0x31, 0x000),  # Board 0, unit 0, chip 0: Blake256r8 midstate
        (0, 1, 0x33, 0x000),  # Board 0, unit 0, chip 1: Decred midstate
        (4, 0, 0x34, 0x100),  # Board 1, unit 0, chip 0: Sia
        (8, 0, 0x36, 0x200),  # Board 2, unit 0, chip 0: LBRY
        (8, 1, 0x37, 0x200),  # Board 2, unit 0, chip 1: Pascal
    ]
    for target, chip, algo, _page in chips:
        rc = call_fn(uc, fn_set_algo, r0=target, r1=chip, r2=algo)
        assert rc != 0, "set_algo failed for (%d,%d,0x%02x)" % (target, chip, algo)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000

    # Prepare work buffer and result buffer in scratch RAM
    work_buf = 0x20010100
    res_buf = 0x20010300
    uc.mem_write(work_buf, bytes((i * 7) & 0xFF for i in range(256)))

    # Exercise all 5 operations interleaved in REVERSE/MIXED order (Board 0 right after Board 2!)
    mismatches = []
    for target, chip, algo, exp_page in chips:
        # 1) read_result
        reg_ops.clear()
        uc.mem_write(res_buf, bytes(16))
        call_fn(uc, fn_read_result, r0=target, r1=chip, r2=res_buf)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
        page_regs = [op[3] for op in reg_ops if op[0] == "R32"]
        assert page_regs, "read_result issued no R32 ops"
        if any((r & 0xFF00) != exp_page for r in page_regs):
            mismatches.append(("read_result", target, chip, hex(algo), [hex(r) for r in page_regs]))

        # 2) start_work
        reg_ops.clear()
        call_fn(uc, fn_start_work, r0=target, r1=chip, r2=42)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
        start_regs = [op[3] for op in reg_ops if op[0] == "W16" and (op[3] & 0xFF) == 0x24]
        assert start_regs == [exp_page | 0x24] or not expect_isolated, (
            "start_work page mismatch: %r vs 0x%03x" % (start_regs, exp_page | 0x24)
        )
        if start_regs != [exp_page | 0x24]:
            mismatches.append(("start_work", target, chip, hex(algo), [hex(r) for r in start_regs]))

        # 3) set_nonce_range
        reg_ops.clear()
        call_fn(uc, fn_nonce_range, r0=target, r1=chip, r2=0x00000000, r3=0x0FFFFFFF)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
        nr_regs = [op[3] for op in reg_ops if (op[3] & 0xFF) in (0x29, 0x2B)]
        if any((r & 0xFF00) != exp_page for r in nr_regs):
            mismatches.append(("set_nonce_range", target, chip, hex(algo), [hex(r) for r in nr_regs]))

        # 4) send_work_data
        reg_ops.clear()
        call_fn(uc, fn_send_work, r0=target, r1=chip, r2=work_buf)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
        # Filter out common chip-control regs (< 0x10); work data regs carry the core page!
        sw_regs = [op[3] for op in reg_ops if (op[3] & 0xFF) >= 0x10]
        assert sw_regs, "send_work_data issued no work regs"
        if any((r & 0xFF00) != exp_page for r in sw_regs):
            mismatches.append(("send_work_data", target, chip, hex(algo), [hex(r) for r in sw_regs[:4]]))

        # 5) stop_chip
        reg_ops.clear()
        call_fn(uc, fn_stop_chip, r0=target, r1=chip)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
        stop_regs = [op[3] for op in reg_ops if op[0] == "W16" and (op[3] & 0xFF) == 0x24]
        if stop_regs != [exp_page | 0x24]:
            mismatches.append(("stop_chip", target, chip, hex(algo), [hex(r) for r in stop_regs]))

    if expect_isolated:
        assert not mismatches, "V2 per-chip isolation failed: %r" % (mismatches,)
        magic, ver = struct.unpack_from("<II", bytes(uc.mem_read(0x20003000, 8)), 0)
        assert magic == (0x56324456 if is_dev else 0x56324D41)
        assert ver == (0x21 if is_dev else 0x20)
        # Verify persisted per-chip tags in SRAM 0x20003020
        for target, chip, algo, exp_page in chips:
            idx = (target << 4) | chip
            tag = struct.unpack_from(
                "<H", bytes(uc.mem_read(0x20003020 + idx * 2, 2)), 0
            )[0]
            assert tag == (exp_page | algo), "bad saved chip_tag: 0x%04X" % tag
        if is_dev:
            sa = struct.unpack_from("<3I", bytes(uc.mem_read(0x200031A0, 12)), 0)
            rc_cnt = struct.unpack_from("<3I", bytes(uc.mem_read(0x200031AC, 12)), 0)
            uninit_cnt = struct.unpack_from("<3I", bytes(uc.mem_read(0x200031B8, 12)), 0)
            rr_cnt = struct.unpack_from("<3I", bytes(uc.mem_read(0x200031D0, 12)), 0)
            sw_cnt = struct.unpack_from("<3I", bytes(uc.mem_read(0x200031DC, 12)), 0)
            assert sa == (2, 1, 2), "unexpected v2-dev set_algo_calls: %r" % (sa,)
            assert rr_cnt == (2, 1, 2), "unexpected v2-dev read_result_calls: %r" % (rr_cnt,)
            assert sw_cnt == (2, 1, 2), "unexpected v2-dev send_work_calls: %r" % (sw_cnt,)
            assert uninit_cnt[2] >= 1, "expected uninit restore count on board 2: %r" % (uninit_cnt,)
            assert all(x >= 6 for x in rc_cnt), "unexpected restore_calls: %r" % (rc_cnt,)
    else:
        assert mismatches, "V1 negative control unexpectedly passed isolation!"


def run_v2_dev_set_option_diag(img_bytes):
    def exec_opt(miner_id=0, dest=0, code=22, gates=(5, 5, 5), bad_ready=None, fail_hosts=()):
        uc = new_mcu(img_bytes, poison_v2_ram=True)
        for h in range(3):
            st = STATE_BASE + h * STATE_STRIDE
            uc.mem_write(st + 0x320, bytes([gates[h]]))
            uc.mem_write(st + 0x302, bytes([30]))
            for u in range(4):
                for s in range(16):
                    state = 3
                    if bad_ready == (h, u) and s == 0:
                        state = 2
                    uc.mem_write(st + u * 0xC0 + s * 12 + 8, bytes([state]))

        def hook_delay(uc, address, size, ud):
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

        def hook_sender(uc, address, size, ud):
            target = uc.reg_read(UC_ARM_REG_R0)
            host = target >> 2
            uc.reg_write(UC_ARM_REG_R0, 0 if host in fail_hosts else 1)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

        uc.hook_add(UC_HOOK_CODE, hook_delay, begin=COUNTED_DELAY, end=COUNTED_DELAY)
        uc.hook_add(UC_HOOK_CODE, hook_sender, begin=BOARD_SENDER, end=BOARD_SENDER)

        frame = 0x20010000
        fb = bytearray(220)
        fb[0] = miner_id
        fb[1] = 0x03
        fb[2] = 0
        fb[3] = dest
        fb[4] = code
        fb[5] = 0x31
        fb[6] = 0x37
        fb[7] = 0x46
        uc.mem_write(frame, bytes(fb))
        call_fn(uc, SET_OPTION_ENTRY, r0=frame, stop_at=REPLY_SENDER, max_insns=500000)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20020000
        rep = bytes(uc.mem_read(frame, 4))
        last_fail = uc.mem_read(0x2000300E, 1)[0]
        so_calls = struct.unpack_from("<3I", bytes(uc.mem_read(0x200031C4, 12)), 0)
        return rep[2], rep[3], last_fail, so_calls

    # Success paths -> param=1, status=1, last_fail=0
    param, status, lf, calls = exec_opt(miner_id=1, dest=0, code=22)
    assert (param, status, lf, calls) == (1, 1, 0, (0, 1, 0))
    param, status, lf, calls = exec_opt(miner_id=0, dest=1, code=30)
    assert (param, status, lf, calls) == (1, 1, 0, (1, 0, 0))

    # Preflight failures -> exact diag codes
    assert exec_opt(miner_id=3, dest=0, code=22)[:3] == (0xE0, 0, 0xE0)
    assert exec_opt(miner_id=0, dest=2, code=22)[:3] == (0xE1, 0, 0xE1)
    assert exec_opt(miner_id=0, dest=0, code=7)[:3] == (0xE2, 0, 0xE2)
    assert exec_opt(miner_id=0, dest=0, code=33)[:3] == (0xE2, 0, 0xE2)
    assert exec_opt(miner_id=0, dest=1, code=22, gates=(3, 5, 5))[:3] == (0xA0, 0, 0xA0)
    assert exec_opt(miner_id=0, dest=1, code=22, gates=(5, 3, 5))[:3] == (0xA1, 0, 0xA1)
    assert exec_opt(miner_id=0, dest=1, code=22, gates=(5, 5, 2))[:3] == (0xA2, 0, 0xA2)
    assert exec_opt(miner_id=0, dest=1, code=22, bad_ready=(1, 2))[:3] == (0xB6, 0, 0xB6)

    # Sender failure bitmask -> 0xD0 | mask
    assert exec_opt(miner_id=0, dest=0, code=22, fail_hosts=(0,))[:3] == (0xD1, 0, 0xD1)
    assert exec_opt(miner_id=1, dest=0, code=22, fail_hosts=(1,))[:3] == (0xD2, 0, 0xD2)
    assert exec_opt(miner_id=0, dest=1, code=22, fail_hosts=(0, 2))[:3] == (0xD5, 0, 0xD5)
    assert exec_opt(miner_id=0, dest=1, code=22, fail_hosts=(0, 1, 2))[:3] == (0xD7, 0, 0xD7)


def main():
    v2_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        SCRIPT_DIR, "build", "bkb-stm32f407-flash-clockmod-v2.bin"
    )
    if len(sys.argv) > 2:
        v2_dev_path = sys.argv[2]
    else:
        default_dev = os.path.join(SCRIPT_DIR, "build", "bkb-stm32f407-flash-clockmod-v2-dev.bin")
        v2_dev_path = default_dev if os.path.isfile(default_dev) else ""
    v1_path = sys.argv[3] if len(sys.argv) > 3 else os.path.join(
        SCRIPT_DIR, "build", "bkb-stm32f407-flash-clockmod-v1.bin"
    )

    v2 = open(v2_path, "rb").read()
    v1 = open(v1_path, "rb").read()
    v2_dev = open(v2_dev_path, "rb").read() if v2_dev_path else None

    check_structure(v2, 0x20, expect_v2_vtable=True)
    check_structure(v1, 0x16, expect_v2_vtable=False)
    if v2_dev is not None:
        check_structure(v2_dev, 0x21, expect_v2_vtable=True)
        print("PASS V2 / V2-dev / V1 image structure & vtable LMA pointers")
    else:
        print("PASS V2 / V1 image structure & vtable LMA pointers")

    check_get_info(v2, 0x20)
    check_get_info(v1, 0x16)
    if v2_dev is not None:
        check_get_info(v2_dev, 0x21)
        print("PASS GET_INFO fw_ver (V1=0x16, V2=0x20, V2-dev=0x21)")
    else:
        print("PASS GET_INFO fw_ver (V1=0x16, V2=0x20)")

    run_multi_algo_matrix(v1, expect_isolated=False)
    print("PASS V1 negative control (confirmed cross-board register-page bleed)")

    run_multi_algo_matrix(v2, expect_isolated=True, is_dev=False)
    print("PASS Custom V2 simultaneous 3-board / 5-algo per-chip isolation")

    if v2_dev is not None:
        run_multi_algo_matrix(v2_dev, expect_isolated=True, is_dev=True)
        print("PASS Custom V2-dev simultaneous 3-board / 5-algo per-chip isolation + telemetry")

        run_v2_dev_set_option_diag(v2_dev)
        print("PASS Custom V2-dev SET_OPTION diagnostic failure codes & SRAM counters")
        print("ALL V2 / V2-dev STM32 EMULATION CHECKS: PASS")
    else:
        print("ALL V2 STM32 EMULATION CHECKS: PASS")


if __name__ == "__main__":
    main()
