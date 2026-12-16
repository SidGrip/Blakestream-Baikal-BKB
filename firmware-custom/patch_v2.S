/*
 * BK-B custom firmware patch v2 / v2-dev.
 *
 * Builds on v1's active-slot runtime clock engine (SET_OPTION at 0x08005000)
 * and eliminates the stock bridge's single global active-algorithm variable
 * (*(uint16_t *)0x20000092) by wrapping the 6 ASIC vtable operations in
 * 0x20000090 (LMA 0x08004230) with per-chip algorithm/core-page state in
 * unused SRAM (0x20003000..0x200031FF).
 *
 * Variants (selected at assemble time via -DV2_DEV=0 or -DV2_DEV=1):
 *   v2     (V2_DEV=0): GET_INFO fw_ver=0x20 (32), stock SET_OPTION param=1
 *                      on both ACK and NACK.
 *   v2-dev (V2_DEV=1): GET_INFO fw_ver=0x21 (33), SET_OPTION param=1 on ACK
 *                      and diagnostic failure code (0xA0..0xE2) on NACK, plus
 *                      per-board telemetry counters in SRAM 0x200031A0..0x200031FF.
 *
 * SRAM map (completely above stock _ebss=0x20002BA4, below 0x20010000):
 *   0x20003000 : uint32_t magic (0x56324D41 "V2MA" or 0x56324456 "V2DV")
 *   0x20003004 : uint32_t version_flags (0x20 or 0x21)
 *   0x20003008 : uint16_t board_last_tag[3] (+0x08, +0x0A, +0x0C)
 *   0x2000300E : uint8_t  last_fail_code
 *   0x2000300F : uint8_t  reserved
 *   0x20003020 : uint16_t chip_tag[192] (target 0..11 * 16 + chip 0..15)
 *   0x200031A0 : uint32_t set_algo_calls[3]      (V2_DEV)
 *   0x200031AC : uint32_t restore_calls[3]       (V2_DEV)
 *   0x200031B8 : uint32_t uninit_restore_calls[3](V2_DEV)
 *   0x200031C4 : uint32_t set_option_calls[3]    (V2_DEV)
 *   0x200031D0 : uint32_t read_result_calls[3]   (V2_DEV)
 *   0x200031DC : uint32_t send_work_calls[3]     (V2_DEV)
 */
#ifndef V2_DEV
#define V2_DEV 0
#endif

#if V2_DEV
#define V2_MAGIC_LO  0x4456     /* "V2DV" -> 0x56324456 */
#define V2_MAGIC_HI  0x5632
#define V2_VER_BYTE  0x21
#else
#define V2_MAGIC_LO  0x4D41     /* "V2MA" -> 0x56324D41 */
#define V2_MAGIC_HI  0x5632
#define V2_VER_BYTE  0x20
#endif

    .syntax unified
    .cpu cortex-m4
    .thumb
    .section .text

    .global new_set_option
    .global v2_set_algo
    .global v2_send_work_data
    .global v2_set_nonce_range
    .global v2_start_work
    .global v2_stop_chip
    .global v2_read_result

/* =========================================================================
 * 1. SET_OPTION handler at 0x08005000 (dispatch slot 0x08003D80)
 * ========================================================================= */
    .thumb_func
new_set_option:                 /* 0x08005000 */
    push    {r4, r5, r6, r7, r8, lr}
    sub     sp, #24
    mov     r4, r0                     /* r4 = host frame */
    ldrb    r5, [r4, #0]               /* r5 = reply miner_id */
    movs    r7, #0                     /* command-status ACK */
    str     r7, [sp, #16]              /* per-host failure bitmask */
    movs    r2, #1
    str     r2, [sp, #20]              /* reply param (1 on success; diag code on V2_DEV NACK) */

#if V2_DEV
    bl      v2_ensure_init
#endif

    cmp     r5, #2
    bls     .Lcheck_dest
#if V2_DEV
    movs    r2, #0xE0                  /* diag: invalid host >= 3 */
    str     r2, [sp, #20]
#endif
    b       .Lreply

.Lcheck_dest:
#if V2_DEV
    /* Increment set_option_calls[host] */
    movw    r2, #0x31C4
    movt    r2, #0x2000
    ldr     r3, [r2, r5, lsl #2]
    adds    r3, #1
    str     r3, [r2, r5, lsl #2]
#endif
    /* Select [start_host, end_host). */
    ldrb    r2, [r4, #3]
    cmp     r2, #0
    beq     .Lselect_individual
    cmp     r2, #1
    beq     .Lselect_global
#if V2_DEV
    movs    r2, #0xE1                  /* diag: invalid dest > 1 */
    str     r2, [sp, #20]
#endif
    b       .Lreply

.Lselect_global:
    movs    r2, #0
    str     r2, [sp, #8]
    movs    r2, #3
    str     r2, [sp, #12]
    b       .Lvalidate_states

.Lselect_individual:
    str     r5, [sp, #8]
    adds    r2, r5, #1
    str     r2, [sp, #12]

    /* Validate every selected host before any side effect. */
.Lvalidate_states:
    ldr     r6, [sp, #8]
.Lstate_loop:
    movw    r2, #0x0E18
    movt    r2, #0x2000
    mov.w   r3, #0x374
    mla     r3, r3, r6, r2
    ldrb.w  r2, [r3, #0x320]
    subs    r2, #4
    cmp     r2, #1
    bls     .Lstate_ok
#if V2_DEV
    orr.w   r2, r6, #0xA0              /* diag: host state gate failed (0xA0..0xA2) */
    str     r2, [sp, #20]
#endif
    b       .Lreply
.Lstate_ok:
    adds    r6, #1
    ldr     r2, [sp, #12]
    cmp     r6, r2
    blo     .Lstate_loop

    /* Clock code zero intentionally skips readiness and clock-index checks. */
    ldrb    r8, [r4, #4]
    cmp     r8, #0
    beq     .Lapply_thermal
    cmp     r8, #8
    blo     .Lbad_code
    cmp     r8, #32
    bls     .Lcheck_readiness
.Lbad_code:
#if V2_DEV
    movs    r2, #0xE2                  /* diag: clock code out of [8..32] */
    str     r2, [sp, #20]
#endif
    b       .Lreply

.Lcheck_readiness:
    ldr     r6, [sp, #8]
.Lreadiness_loop:
    movw    r2, #0x0E18
    movt    r2, #0x2000
    mov.w   r3, #0x374
    mla     r3, r3, r6, r2
    ldrb.w  r2, [r3, #0x008]
    cmp     r2, #3
    beq     .Lready_u1
    movs    r1, #0
    b       .Lreadiness_fail
.Lready_u1:
    ldrb.w  r2, [r3, #0x0C8]
    cmp     r2, #3
    beq     .Lready_u2
    movs    r1, #1
    b       .Lreadiness_fail
.Lready_u2:
    ldrb.w  r2, [r3, #0x188]
    cmp     r2, #3
    beq     .Lready_u3
    movs    r1, #2
    b       .Lreadiness_fail
.Lready_u3:
    ldrb.w  r2, [r3, #0x248]
    cmp     r2, #3
    beq     .Lready_next
    movs    r1, #3
.Lreadiness_fail:
#if V2_DEV
    lsls    r2, r6, #2
    orrs    r2, r1
    orr.w   r2, r2, #0xB0              /* diag: readiness failed (0xB0..0xBB = host*4+unit) */
    str     r2, [sp, #20]
#endif
    b       .Lreply
.Lready_next:
    adds    r6, #1
    ldr     r2, [sp, #12]
    cmp     r6, r2
    blo     .Lreadiness_loop

    /* Preserve stock cutoff-temperature and fan behavior. */
.Lapply_thermal:
    ldr     r6, [sp, #8]
.Lthermal_loop:
    movw    r2, #0x0E18
    movt    r2, #0x2000
    mov.w   r3, #0x374
    mla     r3, r3, r6, r2
    ldrb    r2, [r4, #6]
    cbz     r2, .Lfan
    strb.w  r2, [r3, #0x305]
.Lfan:
    ldrb    r1, [r4, #7]
    cmp     r1, #100
    bhi     .Lnext_thermal
    mov     r0, r6
    movw    r3, #0x0CB1                /* stock fan/TIM2 helper */
    movt    r3, #0x0800
    blx     r3
.Lnext_thermal:
    adds    r6, #1
    ldr     r2, [sp, #12]
    cmp     r6, r2
    blo     .Lthermal_loop

    movs    r7, #1
    cmp     r8, #0
    beq     .Lreply

    /* Exact stock SET_FREQ parameter bytes: {index,1,1,6,7,7,0,0}. */
    movs    r3, #0
    str     r3, [sp, #0]
    str     r3, [sp, #4]
    strb.w  r8, [sp, #0]
    movs    r3, #1
    strb    r3, [sp, #1]
    strb    r3, [sp, #2]
    movs    r3, #6
    strb    r3, [sp, #3]
    movs    r3, #7
    strb    r3, [sp, #4]
    strb    r3, [sp, #5]

    ldr     r6, [sp, #8]
    lsls    r6, r6, #2                 /* first target = start_host * 4 */

.Ltarget_loop:
    movs    r7, #0                     /* selector */
.Lselector_loop:
    /* Match stock work eligibility without changing slot state/counts. */
    lsrs    r0, r6, #2
    movw    r1, #0x0E18
    movt    r1, #0x2000
    mov.w   r2, #0x374
    mla     r1, r0, r2, r1
    and.w   r0, r6, #3
    movs    r2, #0xC0
    mla     r1, r0, r2, r1
    movs    r2, #12
    mla     r1, r7, r2, r1
    ldrb    r0, [r1, #8]
    subs    r0, #2
    cmp     r0, #1
    bhi     .Lselector_delay
    mov     r0, r6
    mov     r1, r7
    mov     r2, sp
    movw    r3, #0x1A65                /* stock sender 0x08001A64 | Thumb */
    movt    r3, #0x0800
    blx     r3
    cmp     r0, #0
    bne     .Lselector_delay

    /* Record failure against target / 4, but complete the stock sequence. */
    lsrs    r3, r6, #2
    movs    r2, #1
    lsls    r2, r2, r3
    ldr     r3, [sp, #16]
    orrs    r3, r2
    str     r3, [sp, #16]

.Lselector_delay:
    movs    r0, #1
    movw    r3, #0x06F1                /* stock counted-delay helper */
    movt    r3, #0x0800
    blx     r3
    adds    r7, #1
    cmp     r7, #16
    blo     .Lselector_loop

    adds    r6, #1
    ldr     r2, [sp, #12]
    lsls    r2, r2, #2                 /* last target = end_host * 4 */
    cmp     r6, r2
    blo     .Ltarget_loop

    /* Commit successful host echoes independently; ACK requires all hosts. */
    movs    r7, #1
    ldr     r6, [sp, #8]
.Lecho_loop:
    movs    r2, #1
    lsls    r2, r2, r6
    ldr     r3, [sp, #16]
    tst     r3, r2
    beq     .Lcommit_echo
    movs    r7, #0
    b       .Lnext_echo

.Lcommit_echo:
    movw    r2, #0x0E18
    movt    r2, #0x2000
    mov.w   r3, #0x374
    mla     r3, r3, r6, r2
    strb.w  r8, [r3, #0x302]

.Lnext_echo:
    adds    r6, #1
    ldr     r2, [sp, #12]
    cmp     r6, r2
    blo     .Lecho_loop

#if V2_DEV
    ldr     r3, [sp, #16]
    cbz     r3, .Lreply
    and.w   r3, r3, #0x07
    orr.w   r3, r3, #0xD0              /* diag: sender failure host bitmask (0xD1..0xD7) */
    str     r3, [sp, #20]
#endif

.Lreply:
    /* Stock SET_OPTION ACK shape (param=1 on V2; diag code on V2_DEV NACK). */
    movs    r3, #0
    str.w   r3, [r4, #0xD8]
    strb    r7, [r4, #3]
    strb    r5, [r4, #0]
#if V2_DEV
    ldr     r3, [sp, #20]
    cmp     r7, #0
    ite     ne
    movne   r2, #0
    moveq   r2, r3
    movw    r1, #0x300E
    movt    r1, #0x2000
    strb    r2, [r1]
#else
    movs    r3, #1
#endif
    strb    r3, [r4, #2]
    mov     r0, r4
    add     sp, #24
    pop     {r4, r5, r6, r7, r8, lr}
    movw    r3, #0x05FD                /* stock reply sender */
    movt    r3, #0x0800
    bx      r3

/* =========================================================================
 * 2. V2 SRAM lazy-init helper (clobbers r0-r3 only, leaf)
 * ========================================================================= */
    .thumb_func
v2_ensure_init:
    movw    r0, #0x3000
    movt    r0, #0x2000
    ldr     r1, [r0]
    movw    r2, #V2_MAGIC_LO
    movt    r2, #V2_MAGIC_HI
    cmp     r1, r2
    bne     .Ldo_init
    bx      lr

.Ldo_init:
    /* Write version_flags, clear header/telemetry, fill chip_tag[0..191]=0xFFFF */
    movs    r3, #V2_VER_BYTE
    str     r3, [r0, #4]
    mov.w   r3, #0xFFFFFFFF
    str     r3, [r0, #8]               /* board_last_tag[0..1] = 0xFFFF */
    movw    r3, #0xFFFF                /* board_last_tag[2] = 0xFFFF, fail_code=0, pad=0 */
    str     r3, [r0, #12]
    movs    r3, #0
    str     r3, [r0, #16]
    str     r3, [r0, #20]
    str     r3, [r0, #24]
    str     r3, [r0, #28]

    /* Fill 0x20003020..0x2000319F (96 words = 192 halfwords) with 0xFFFF */
    adds    r1, r0, #0x20
    mov.w   r3, #0xFFFFFFFF
    movs    r2, #96
.Lfill_tags:
    str     r3, [r1], #4
    subs    r2, #1
    bne     .Lfill_tags

    /* Zero 0x200031A0..0x200031FF (24 words = 96 bytes telemetry block) */
    movs    r3, #0
    movs    r2, #24
.Lzero_telem:
    str     r3, [r1], #4
    subs    r2, #1
    bne     .Lzero_telem

    /* Commit magic word last */
    movw    r2, #V2_MAGIC_LO
    movt    r2, #V2_MAGIC_HI
    str     r2, [r0]
    bx      lr

/* =========================================================================
 * 3. Restore *(uint16_t *)0x20000092 from chip_tag[(target<<4)|chip]
 *    Preserves r0, r1, r2, r3 and maintains 8-byte SP alignment.
 * ========================================================================= */
    .thumb_func
v2_restore_tag_for_chip:
    push    {r0, r1, r2, r3, r4, lr}   /* 24 bytes -> 8-byte aligned */
    bl      v2_ensure_init
    ldr     r0, [sp, #0]               /* r0 = target (0..11) */
    ldr     r1, [sp, #4]               /* r1 = chip   (0..15) */
    movw    r4, #0x0090
    movt    r4, #0x2000
    cmp     r0, #12
    bhs     .Lrestore_uninit
    cmp     r1, #16
    bhs     .Lrestore_uninit
    lsls    r3, r0, #4
    orrs    r3, r1
    movw    r2, #0x3020
    movt    r2, #0x2000
    ldrh    r2, [r2, r3, lsl #1]
#if V2_DEV
    lsrs    r3, r0, #2                 /* board = target >> 2 */
    movw    r1, #0x31AC                /* restore_calls[board] */
    movt    r1, #0x2000
    ldr     r0, [r1, r3, lsl #2]
    adds    r0, #1
    str     r0, [r1, r3, lsl #2]
    movw    r0, #0xFFFF
    cmp     r2, r0
    bne     .Lstore_active_tag
    movw    r1, #0x31B8                /* uninit_restore_calls[board] */
    movt    r1, #0x2000
    ldr     r0, [r1, r3, lsl #2]
    adds    r0, #1
    str     r0, [r1, r3, lsl #2]
#endif
    b       .Lstore_active_tag

.Lrestore_uninit:
    movw    r2, #0xFFFF

.Lstore_active_tag:
    strh    r2, [r4, #2]               /* *(uint16_t *)0x20000092 = tag */
    pop     {r0, r1, r2, r3, r4, pc}

/* =========================================================================
 * 4. Six RAM vtable (0x20000090) wrappers for per-chip algorithm isolation
 * ========================================================================= */

/* vtable +0x10 (LMA 0x08004240): set_algo(target, chip, algo) -> stock 0x08001DD9 */
    .thumb_func
v2_set_algo:
    push    {r4, r5, r6, lr}           /* 16 bytes -> 8-byte aligned */
    mov     r4, r0
    mov     r5, r1
    mov     r6, r2
    bl      v2_restore_tag_for_chip
    mov     r0, r4
    mov     r1, r5
    mov     r2, r6
    movw    r3, #0x1DD9                /* stock set_algo 0x08001DD8 | Thumb */
    movt    r3, #0x0800
    blx     r3
    cbz     r0, .Lv2_set_algo_ret
    cmp     r4, #12
    bhs     .Lv2_set_algo_ret
    cmp     r5, #16
    bhs     .Lv2_set_algo_ret
    movw    r1, #0x0090
    movt    r1, #0x2000
    ldrh    r2, [r1, #2]               /* tag written by stock set_algo */
    lsls    r3, r4, #4
    orrs    r3, r5
    movw    r1, #0x3020
    movt    r1, #0x2000
    strh    r2, [r1, r3, lsl #1]       /* chip_tag[(target<<4)|chip] = tag */
    lsrs    r3, r4, #2                 /* board = target >> 2 */
    movw    r1, #0x3008
    movt    r1, #0x2000
    strh    r2, [r1, r3, lsl #1]       /* board_last_tag[board] = tag */
#if V2_DEV
    movw    r1, #0x31A0                /* set_algo_calls[board]++ */
    movt    r1, #0x2000
    ldr     r2, [r1, r3, lsl #2]
    adds    r2, #1
    str     r2, [r1, r3, lsl #2]
#endif
.Lv2_set_algo_ret:
    pop     {r4, r5, r6, pc}

/* vtable +0x14 (LMA 0x08004244): send_work_data(target, chip, data) -> stock 0x08001B35 */
    .thumb_func
v2_send_work_data:
    push    {r4, lr}
    bl      v2_restore_tag_for_chip
#if V2_DEV
    cmp     r0, #12
    bhs     .Lv2_sw_tail
    push    {r3, r5}
    lsrs    r3, r0, #2
    movw    r12, #0x31DC               /* send_work_calls[board]++ */
    movt    r12, #0x2000
    ldr     r4, [r12, r3, lsl #2]
    adds    r4, #1
    str     r4, [r12, r3, lsl #2]
    pop     {r3, r5}
.Lv2_sw_tail:
#endif
    pop     {r4, lr}
    movw    r12, #0x1B35               /* stock send_work_data 0x08001B34 | Thumb */
    movt    r12, #0x0800
    bx      r12

/* vtable +0x18 (LMA 0x08004248): set_nonce_range(target, chip, start, end) -> stock 0x08001F69 */
    .thumb_func
v2_set_nonce_range:
    push    {r4, lr}
    bl      v2_restore_tag_for_chip
    pop     {r4, lr}
    movw    r12, #0x1F69               /* stock set_nonce_range 0x08001F68 | Thumb */
    movt    r12, #0x0800
    bx      r12

/* vtable +0x1C (LMA 0x0800424C): start_work(target, chip, work_idx) -> stock 0x08001D99 */
    .thumb_func
v2_start_work:
    push    {r4, lr}
    bl      v2_restore_tag_for_chip
    pop     {r4, lr}
    movw    r12, #0x1D99               /* stock start_work 0x08001D98 | Thumb */
    movt    r12, #0x0800
    bx      r12

/* vtable +0x20 (LMA 0x08004250): stop_chip(target, chip) -> stock 0x08001B11 */
    .thumb_func
v2_stop_chip:
    push    {r4, lr}
    bl      v2_restore_tag_for_chip
    pop     {r4, lr}
    movw    r12, #0x1B11               /* stock stop_chip 0x08001B10 | Thumb */
    movt    r12, #0x0800
    bx      r12

/* vtable +0x24 (LMA 0x08004254): read_result(target, chip, out) -> stock 0x08001D05 */
    .thumb_func
v2_read_result:
    push    {r4, lr}
    bl      v2_restore_tag_for_chip
#if V2_DEV
    cmp     r0, #12
    bhs     .Lv2_rr_tail
    push    {r3, r5}
    lsrs    r3, r0, #2
    movw    r12, #0x31D0               /* read_result_calls[board]++ */
    movt    r12, #0x2000
    ldr     r4, [r12, r3, lsl #2]
    adds    r4, #1
    str     r4, [r12, r3, lsl #2]
    pop     {r3, r5}
.Lv2_rr_tail:
#endif
    pop     {r4, lr}
    movw    r12, #0x1D05               /* stock read_result 0x08001D04 | Thumb */
    movt    r12, #0x0800
    bx      r12
