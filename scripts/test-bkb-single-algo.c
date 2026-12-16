/* Native ASan/UBSan regression suite for the five BK-B single-algorithm paths
 * (blake256r8, decred, sia, lbry, pascal) plus blake256r14 midstate.
 *
 * Compiles directly against the patched algorithm.c, algorithm/{blakecoin,
 * blake256,decred,sia,lbry,pascal}.c, sph/{blake,sha2,sha2big,ripemd}.c,
 * sha2.c, and driver-baikalu.c (real baikal_send_work & baikal_update_work).
 *
 * Guards:
 *  - struct work->data >= 256 bytes (Decred 180 B & Pascal 200 B do not overlap midstate)
 *  - blakecoin_midstate / blake256_midstate no stack-buffer-overflow (16 words, not 19)
 *  - decred diff1targ == 0x000000ffUL (allows valid sub-1.0 shares to reach fulltest)
 *  - baikal_send_work alignment-safe packet packing & wire layout for all 5 BK-B algos
 *  - baikal_send_work switches on work->pool->algorithm.type and syncs algorithm.name
 *  - midstate + baikal_send_work tail reproduces exact regenhash for blake256r8 & decred
 *  - STM32 ROM golden self-test vectors pass blakecoin_regenhash, sia_regenhash, lbry_regenhash
 *  - baikal_update_work handles ALGO_SIA and ALGO_DECRED with explicit count=4
 */
#include "driver-baikalu.c"
#include "sph/sph_blake.h"
#include "sph/sph_sha2.h"
#include "algorithm/blakecoin.h"
#include "algorithm/blake256.h"
#include "algorithm/decred.h"
#include "algorithm/sia.h"
#include "algorithm/lbry.h"
#include "algorithm/pascal.h"
#include <assert.h>
#include <math.h>
#include <sched.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Minimal runtime globals & mocks required by driver-baikalu.c + algorithm.c */
bool opt_debug, use_syslog, opt_log_output;
int opt_log_level;
pthread_mutex_t hash_lock = PTHREAD_MUTEX_INITIALIZER;
pthread_mutex_t stats_lock = PTHREAD_MUTEX_INITIALIZER;
struct thr_info **mining_thr;
int mining_threads, total_pools;
struct pool **pools;

bool opt_baikal_experimental_clock_index;
char *opt_baikal_board_clock_index;
int opt_baikal_board_clock_indices[3];
char *opt_baikal_clock_mode;
bool opt_baikal_bridge_global;

/* Non-1791 algorithm table symbol stubs so real algorithm.c links cleanly. */
void quarkcoin_regenhash(struct work *w) { (void)w; }
void qubitcoin_regenhash(struct work *w) { (void)w; }
void darkcoin_regenhash(struct work *w) { (void)w; }
void skeincoin_regenhash(struct work *w) { (void)w; }
void skeincoin_prepare_work(dev_blk_ctx *b, uint32_t *s, uint32_t *p) { (void)b; (void)s; (void)p; }
void myriadcoin_groestl_regenhash(struct work *w) { (void)w; }
void groestlcoin_regenhash(struct work *w) { (void)w; }
void talkcoin_regenhash(struct work *w) { (void)w; }
void sibcoin_regenhash(struct work *w) { (void)w; }
void cryptonight_regenhash(struct work *w) { (void)w; }
void cryptonightlite_regenhash(struct work *w) { (void)w; }

void _quit(int status) { exit(status); }
void _applog(int priority, const char *message, bool force)
{
    (void)priority; (void)message; (void)force;
}
void cgtime(struct timeval *tv)
{
    tv->tv_sec = 1000;
    tv->tv_usec = 0;
}
void cgsleep_ms(int ms) { (void)ms; }
void cgsleep_us(int64_t us) { (void)us; }
void cgtimer_time(cgtimer_t *ts_start) { memset(ts_start, 0, sizeof(*ts_start)); }
int cgtimer_to_ms(cgtimer_t *cgt) { (void)cgt; return 10; }
static int handoff_test_active;
static int handoff_in_submit;
static int handoff_submit_entered;
static int handoff_submit_calls;
static int handoff_free_calls;
static struct pool *handoff_work_pool;
static int mock_get_result_nonce;

void free_work(struct work *work)
{
    if (__atomic_load_n(&handoff_test_active, __ATOMIC_ACQUIRE)) {
        /* Must NEVER free a work item while another thread is inside submit_nonce() */
        assert(__atomic_load_n(&handoff_in_submit, __ATOMIC_ACQUIRE) == 0);
        __atomic_add_fetch(&handoff_free_calls, 1, __ATOMIC_RELAXED);
    }
    free(work);
}
char *bin2hex(const unsigned char *p, size_t len)
{
    static const char hex[] = "0123456789abcdef";
    char *s = malloc(len * 2 + 1);
    size_t i;
    assert(s != NULL);
    for (i = 0; i < len; i++) {
        s[i * 2] = hex[p[i] >> 4];
        s[i * 2 + 1] = hex[p[i] & 0x0f];
    }
    s[len * 2] = '\0';
    return s;
}

/* Exact target computation matching sgminer.c set_target() */
static const double test_truediffone =
    26959535291011309493156476344723991336010898738574164086137773096960.0;
static const double test_bits192 =
    6277101735386680763835789423207666416102355444464034512896.0;
static const double test_bits128 =
    340282366920938463463374607431768211456.0;
static const double test_bits64 = 18446744073709551616.0;

void set_target(unsigned char *dest_target, double diff, double diff_multiplier2, const int thr_id)
{
    unsigned char target[32];
    uint64_t h64;
    double d64, dcut64;
    (void)thr_id;
    if (diff == 0.0) diff = 1.0;
    d64 = (diff_multiplier2 * test_truediffone) / diff;

    dcut64 = d64 / test_bits192;
    h64 = (uint64_t)dcut64;
    { uint64_t le = htole64(h64); memcpy(target + 24, &le, 8); }
    d64 -= (double)h64 * test_bits192;

    dcut64 = d64 / test_bits128;
    h64 = (uint64_t)dcut64;
    { uint64_t le = htole64(h64); memcpy(target + 16, &le, 8); }
    d64 -= (double)h64 * test_bits128;

    dcut64 = d64 / test_bits64;
    h64 = (uint64_t)dcut64;
    { uint64_t le = htole64(h64); memcpy(target + 8, &le, 8); }
    d64 -= (double)h64 * test_bits64;

    h64 = (uint64_t)d64;
    { uint64_t le = htole64(h64); memcpy(target, &le, 8); }
    memcpy(dest_target, target, 32);
}

/* Mock work queue & USB capture for testing real baikal_send_work / baikal_update_work */
static struct work *queued_work_list[16];
static int queued_work_head;
static int queued_work_tail;
static int get_work_calls;

static uint8_t last_tx_wire[512];
static int last_tx_len;
static int tx_call_count;
static uint8_t ack_miner_id;
static uint8_t ack_cmd;
static uint8_t mock_fw_ver = 0x20;
static uint8_t mock_set_option_param = 1;
static uint8_t mock_set_option_status = 1;
static int submit_nonce_count[BAIKAL_MAXMINERS];
static uint32_t submit_last_nonce[BAIKAL_MAXMINERS];
static pthread_mutex_t *active_usb_mutex;
static int get_work_saw_mutex_unlocked;
static int get_work_allow_null;
static int mock_usb_write_fail;

struct work *get_work(struct thr_info *thr, const int thr_id)
{
    struct work *w;
    (void)thr; (void)thr_id;
    if (__atomic_load_n(&handoff_test_active, __ATOMIC_ACQUIRE)) {
        w = calloc(1, sizeof(*w));
        assert(w != NULL);
        w->pool = handoff_work_pool;
        w->work_difficulty = 1.0;
        w->thr_id = thr_id;
        return w;
    }
    get_work_calls++;
    if (active_usb_mutex) {
        /* Prove baikal_send_work NEVER holds baikal->mutex across get_work()! */
        assert(pthread_mutex_trylock(active_usb_mutex) == 0);
        pthread_mutex_unlock(active_usb_mutex);
        get_work_saw_mutex_unlocked++;
    }
    if (get_work_allow_null && queued_work_head >= queued_work_tail)
        return NULL;
    assert(queued_work_head < queued_work_tail);
    w = queued_work_list[queued_work_head++];
    return w;
}
struct work *copy_work_noffset(struct work *base_work, int noffset)
{
    struct work *w = calloc(1, sizeof(*w));
    (void)noffset;
    assert(w != NULL);
    memcpy(w, base_work, sizeof(*w));
    return w;
}
bool submit_nonce(struct thr_info *thr, struct work *work, uint32_t nonce)
{
    if (__atomic_load_n(&handoff_test_active, __ATOMIC_ACQUIRE)) {
        int active = __atomic_add_fetch(&handoff_in_submit, 1, __ATOMIC_ACQ_REL);
        assert(active == 1);
        assert(work != NULL && work->pool != NULL);
        assert(work->pool->algorithm.type == ALGO_BLAKECOIN);
        __atomic_store_n(&handoff_submit_entered, 1, __ATOMIC_RELEASE);
        /* Hold work across a handoff window so an unserialized flush/poll
         * immediately trips ASan heap-use-after-free or the overlap assert. */
        usleep(400);
        assert(work->pool->algorithm.type == ALGO_BLAKECOIN);
        assert(work->work_difficulty == 1.0);
        __atomic_add_fetch(&handoff_submit_calls, 1, __ATOMIC_RELAXED);
        active = __atomic_sub_fetch(&handoff_in_submit, 1, __ATOMIC_ACQ_REL);
        assert(active == 0);
        return true;
    }
    (void)work;
    if (thr && thr->cgpu && thr->cgpu->miner_id >= 0 && thr->cgpu->miner_id < BAIKAL_MAXMINERS) {
        submit_nonce_count[thr->cgpu->miner_id]++;
        submit_last_nonce[thr->cgpu->miner_id] = nonce;
    }
    return true;
}
struct pool *current_pool(void) { return NULL; }
bool pool_unworkable(struct pool *pool) { (void)pool; return false; }
int hw_errors_bkl;

int _usb_write(struct cgpu_info *cg, int interface, int ep, char *buf,
               size_t size, int *amount, int timeout, enum usb_cmds cmd)
{
    (void)cg; (void)interface; (void)ep; (void)timeout; (void)cmd;
    if (mock_usb_write_fail) {
        *amount = 0;
        return -1;
    }
    assert(size <= sizeof(last_tx_wire));
    memcpy(last_tx_wire, buf, size);
    last_tx_len = (int)size;
    ack_miner_id = (uint8_t)buf[1];
    ack_cmd = (uint8_t)buf[2];
    tx_call_count++;
    *amount = (int)size;
    return 0;
}

int _usb_read(struct cgpu_info *cg, int interface, int ep, char *buf,
              size_t size, int *amount, int timeout, const char *end,
              enum usb_cmds cmd, bool once, bool cancellable)
{
    (void)cg; (void)interface; (void)ep; (void)timeout; (void)end;
    (void)cmd; (void)once; (void)cancellable;
    if (ack_cmd == BAIKAL_GET_INFO) {
        uint8_t payload[7] = { mock_fw_ver, 0x91, 0x07, 240, 64, 64, 0x91 };
        int k;
        assert(size >= 21);
        buf[0] = ':';
        buf[1] = (char)ack_miner_id;
        buf[2] = BAIKAL_GET_INFO;
        buf[3] = 0;
        buf[4] = 1;
        for (k = 0; k < 7; k++) {
            buf[5 + k * 2] = 0x00;
            buf[5 + k * 2 + 1] = (char)payload[k];
        }
        buf[19] = '\r';
        buf[20] = '\n';
        *amount = 21;
        return 0;
    }
    if (ack_cmd == BAIKAL_SET_OPTION) {
        assert(size >= 7);
        buf[0] = ':';
        buf[1] = (char)ack_miner_id;
        buf[2] = BAIKAL_SET_OPTION;
        buf[3] = (char)mock_set_option_param;
        buf[4] = (char)mock_set_option_status;
        buf[5] = '\r';
        buf[6] = '\n';
        *amount = 7;
        return 0;
    }
    if (ack_cmd == BAIKAL_GET_RESULT && __atomic_load_n(&mock_get_result_nonce, __ATOMIC_ACQUIRE)) {
        struct baikal_info *binfo = cg ? (struct baikal_info *)cg->device_data : NULL;
        uint8_t active_idx = 0;
        if (binfo) {
            uint8_t cur_idx = __atomic_load_n(&binfo->miners[0].work_idx, __ATOMIC_ACQUIRE);
            active_idx = (uint8_t)((cur_idx + BAIKAL_WORK_FIFO - 1) % BAIKAL_WORK_FIFO);
        }
        /* 8-byte result payload: nonce=0x11223344, chip=1, work_idx=active_idx, temp=42, unit=0 */
        uint8_t payload[8] = { 0x44, 0x33, 0x22, 0x11, 1, active_idx, 42, 0 };
        int k;
        assert(size >= 23);
        buf[0] = ':';
        buf[1] = (char)ack_miner_id;
        buf[2] = BAIKAL_GET_RESULT;
        buf[3] = (ack_miner_id == 0) ? 0x01 : 0x00; /* nonce on board 0 */
        buf[4] = 0;
        for (k = 0; k < 8; k++) {
            buf[5 + k * 2] = 0x00;
            buf[5 + k * 2 + 1] = (char)payload[k];
        }
        buf[21] = '\r';
        buf[22] = '\n';
        *amount = 23;
        return 0;
    }
    assert(size >= 7);
    buf[0] = ':';
    buf[1] = (char)ack_miner_id;
    buf[2] = BAIKAL_SEND_WORK;
    buf[3] = 240; /* 480 MHz / 2 */
    buf[4] = 1;
    buf[5] = '\r';
    buf[6] = '\n';
    *amount = 7;
    return 0;
}

static void hex_decode(uint8_t *dst, const char *hex, size_t nbytes)
{
    size_t i;
    for (i = 0; i < nbytes; i++) {
        unsigned int v = 0;
        assert(sscanf(hex + i * 2, "%2x", &v) == 1);
        dst[i] = (uint8_t)v;
    }
}

static uint8_t tx_payload_byte(int payload_idx)
{
    assert(5 + payload_idx * 2 + 1 < last_tx_len - 2);
    assert(last_tx_wire[5 + payload_idx * 2] == 0x00);
    return last_tx_wire[5 + payload_idx * 2 + 1];
}

static void test_struct_work_layout_and_algo_table(void)
{
    algorithm_t algo;

    assert(sizeof(((struct work *)0)->data) >= 256);
    assert(offsetof(struct work, midstate) >= 256);

    memset(&algo, 0, sizeof(algo));
    set_algorithm(&algo, "blake256r8");
    assert(algo.type == ALGO_BLAKECOIN);
    assert(algo.diff1targ == 0x000000ffUL);
    assert(to_baikal_algorithm(algo.type) == 0x30);

    memset(&algo, 0, sizeof(algo));
    set_algorithm(&algo, "decred");
    assert(algo.type == ALGO_DECRED);
    assert(algo.diff1targ == 0x000000ffUL);
    assert(to_baikal_algorithm(algo.type) == 0x32);

    memset(&algo, 0, sizeof(algo));
    set_algorithm(&algo, "blake256r14");
    assert(algo.type == ALGO_BLAKE);
    assert(algo.diff1targ == 0x000000ffUL);

    memset(&algo, 0, sizeof(algo));
    set_algorithm(&algo, "sia");
    assert(algo.type == ALGO_SIA);
    assert(algo.diff1targ == 0x0000ffffUL);
    assert(to_baikal_algorithm(algo.type) == 0x34);

    memset(&algo, 0, sizeof(algo));
    set_algorithm(&algo, "lbry");
    assert(algo.type == ALGO_LBRY);
    assert(algo.diff_multiplier2 == 256);
    assert(algo.share_diff_multiplier == 256);
    assert(to_baikal_algorithm(algo.type) == 0x36);

    memset(&algo, 0, sizeof(algo));
    set_algorithm(&algo, "pascal");
    assert(algo.type == ALGO_PASCAL);
    assert(to_baikal_algorithm(algo.type) == 0x37);

    puts("PASS struct work layout & BK-B algorithm table");
}

static void test_midstate_no_overflow_and_equivalence(void)
{
    struct work *w = calloc(1, sizeof(*w));
    uint8_t saved_tail[52];
    uint8_t saved_pascal_tail[32];
    sph_blake256_context ctx;
    uint32_t tail_words[4];
    uint8_t hash_from_midstate[32];
    size_t i;

    assert(w != NULL);

    /* 1. blakecoin_midstate & blake256_midstate: ASan catches 19-word stack overflow at base */
    for (i = 0; i < 80; i++)
        w->data[i] = (uint8_t)(0x11 + i);
    blakecoin_midstate(w);
    blakecoin_regenhash(w);

    /* Verify midstate + bytes 64..79 produces identical BLAKE-256r8 digest */
    sph_blake256_init(&ctx);
    memcpy(ctx.H, w->midstate, 32);
    ctx.T0 = 512; /* 64 bytes already compressed */
    ctx.T1 = 0;
    ctx.ptr = 0;
    be32enc_vect(tail_words, (const uint32_t *)&w->data[64], 4);
    sph_blake256r8(&ctx, (const unsigned char *)tail_words, 16);
    sph_blake256r8_close(&ctx, hash_from_midstate);
    assert(memcmp(hash_from_midstate, w->hash, 32) == 0);

    blake256_midstate(w);
    blake256_regenhash(w);

    /* 2. Decred 180-byte header: decred_midstate MUST NOT clobber work->data[128..179] */
    memset(w, 0, sizeof(*w));
    for (i = 0; i < 180; i++)
        w->data[i] = (uint8_t)(0xA0 ^ (i * 7 + 3));
    memcpy(saved_tail, &w->data[128], 52);
    decred_midstate(w);
    assert(memcmp(&w->data[128], saved_tail, 52) == 0);

    /* Put known nonce at offset 140 and verify midstate + tail == decred_regenhash */
    {
        uint32_t nonce_le = htole32(0x12345678U);
        uint8_t decred_tail[52];
        uint32_t nonce_be = htobe32(0x12345678U);
        memcpy(w->data + 140, &nonce_le, 4);
        decred_regenhash(w);

        sph_blake256_init(&ctx);
        memcpy(ctx.H, w->midstate, 32);
        ctx.T0 = 1024; /* 128 bytes already compressed */
        ctx.T1 = 0;
        ctx.ptr = 0;
        memcpy(decred_tail, &w->data[128], 52);
        memcpy(decred_tail + 12, &nonce_be, 4); /* offset 140 - 128 = 12 */
        sph_blake256(&ctx, decred_tail, 52);
        sph_blake256_close(&ctx, hash_from_midstate);
        assert(memcmp(hash_from_midstate, w->hash, 32) == 0);
    }

    /* 3. Pascal 200-byte header: pascal_midstate MUST NOT clobber work->data[168..199] */
    memset(w, 0, sizeof(*w));
    for (i = 0; i < 200; i++)
        w->data[i] = (uint8_t)(0x55 ^ (i * 13 + 1));
    memcpy(saved_pascal_tail, &w->data[168], 32);
    pascal_midstate(w);
    assert(memcmp(&w->data[168], saved_pascal_tail, 32) == 0);
    pascal_regenhash(w);

    free(w);
    puts("PASS midstate bounds, ASan stack safety, and hash equivalence");
}

static void test_stm32_rom_golden_vectors(void)
{
    struct work *w = calloc(1, sizeof(*w));
    uint8_t wire_hdr[112];
    uint32_t h7;
    assert(w != NULL);

    /* Vector 0: STM32 ROM 0x30 Blakecoin golden nonce 0x025189f9 */
    hex_decode(wire_hdr,
        "05000000f7145c1c342fab4b595fb9d46eff14b715ae7dd66796386ecf3d0000"
        "00000000a53911e614bca6e94b69d97057d8e56a6c17c577ffd1c6fe465dce19"
        "8769ecf7b5922958829a001b025189f9", 80);
    memset(w, 0, sizeof(*w));
    be32enc_vect((uint32_t *)w->data, (const uint32_t *)wire_hdr, 20);
    {
        uint32_t n = htole32(0x025189f9U);
        memcpy(w->data + 76, &n, 4);
    }
    blakecoin_regenhash(w);
    memcpy(&h7, w->hash + 28, 4);
    assert(le32toh(h7) <= 0x000000ffUL);

    /* Vector 1: STM32 ROM 0x34 Sia golden nonce 0x02913953 */
    hex_decode(wire_hdr,
        "000000000000007153bc5e3c2f6ede2888918fbdf8928a799728ca800029e45a"
        "029139530042c005516c2a58000000003ce01b7bef7a085e6c2441df57d401aa"
        "aafe4d39081d64bee7d1631a4f50a4b9", 80);
    memset(w, 0, sizeof(*w));
    be32enc_vect((uint32_t *)w->data, (const uint32_t *)wire_hdr, 20);
    {
        uint32_t n = htole32(0x02913953U);
        memcpy(w->data + 32, &n, 4);
    }
    sia_regenhash(w);
    memcpy(&h7, w->hash + 28, 4);
    assert(le32toh(h7) <= 0x000000ffUL);

    /* Vector 2: STM32 ROM 0x36 LBRY golden nonce 0x5551a900 */
    hex_decode(wire_hdr,
        "00000020a5fba04ebeea59948863fc33d740133ecacbffc8f8b6f14bc446d902"
        "6e3c4e0519372425b27d7956e5c02486391989ba55261760a93d206f1a870461"
        "10d182da4ac5260071958b722c518b5e91a66709498f322c8002629d7e3a9485"
        "6ece21e484862a58363f021b5551a900", 112);
    memset(w, 0, sizeof(*w));
    be32enc_vect((uint32_t *)w->data, (const uint32_t *)wire_hdr, 27);
    {
        uint32_t n = htole32(0x5551a900U);
        memcpy(w->data + 108, &n, 4);
    }
    lbry_regenhash(w);
    memcpy(&h7, w->hash + 28, 4);
    assert(le32toh(h7) <= 0x000000ffUL);

    free(w);
    puts("PASS STM32 ROM golden self-test vectors (blake256r8, sia, lbry)");
}

static void test_baikal_send_work_all_five_algos(void)
{
    struct baikal_info info;
    struct cgpu_info cg0, cg1;
    struct thr_info thr0, thr1, *threads[2];
    pthread_mutex_t usb_mutex = PTHREAD_MUTEX_INITIALIZER;
    struct device_drv drv = { .drv_id = DRIVER_baikalu };
    const struct {
        const char *name;
        uint8_t expected_wire_algo;
        int expected_payload_len;
        size_t header_len;
    } cases[] = {
        { "blake256r8", 0x31, 106,  80 },
        { "decred",     0x33, 106, 180 },
        { "sia",        0x34,  90,  80 },
        { "lbry",       0x36, 122, 112 },
        { "pascal",     0x37, 210, 200 },
    };
    size_t c, i;

    memset(&info, 0, sizeof(info));
    memset(&cg0, 0, sizeof(cg0));
    memset(&cg1, 0, sizeof(cg1));
    memset(&thr0, 0, sizeof(thr0));
    memset(&thr1, 0, sizeof(thr1));

    info.miner_count = 2;
    info.miners[0].thr_id = 0;
    info.miners[0].working_diff = 0.1;
    info.miners[0].asic_ver = 0x91;
    info.miners[1].thr_id = 1;
    info.miners[1].working_diff = 0.1;
    info.miners[1].asic_ver = 0x91;
    assert(pthread_mutex_init(&info.diag_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.diag_sample_lock, NULL) == 0);
    assert(baikal_diag_trace_init(&info.trace) == 0);

    cg0.device_data = &info;
    cg0.mutex = &usb_mutex;
    cg0.miner_id = 0;
    cg0.drv = &drv;
    set_algorithm(&cg0.algorithm, "blake256r8");

    cg1.device_data = &info;
    cg1.mutex = &usb_mutex;
    cg1.miner_id = 1;
    cg1.drv = &drv;
    set_algorithm(&cg1.algorithm, "blake256r8");

    thr0.id = 0; thr0.cgpu = &cg0;
    thr1.id = 1; thr1.cgpu = &cg1;
    threads[0] = &thr0;
    threads[1] = &thr1;
    mining_thr = threads;
    mining_threads = 2;

    /* Send each of the 5 algorithms to board 1 while poll-master cg0 stays on blake256r8.
     * Exercises alignment-safe packing under UBSan AND confirms switch uses work->pool->algorithm. */
    for (c = 0; c < sizeof(cases) / sizeof(cases[0]); c++) {
        struct pool pool;
        struct work *w = calloc(1, sizeof(*w));
        int payload_len;
        assert(w != NULL);
        memset(&pool, 0, sizeof(pool));
        set_algorithm(&pool.algorithm, cases[c].name);
        w->pool = &pool;
        w->work_difficulty = 1.0;
        w->thr_id = 1;
        for (i = 0; i < cases[c].header_len; i++)
            w->data[i] = (uint8_t)(0x21 + ((i + c * 17) & 0x7f));
        if (pool.algorithm.calc_midstate)
            pool.algorithm.calc_midstate(w);

        queued_work_head = 0;
        queued_work_tail = 1;
        queued_work_list[0] = w;
        last_tx_len = 0;

        assert(baikal_send_work(&cg0, 1) == true);
        payload_len = (last_tx_len - 7) / 2;
        assert(last_tx_wire[0] == ':');
        assert((uint8_t)last_tx_wire[1] == 1);
        assert((uint8_t)last_tx_wire[2] == BAIKAL_SEND_WORK);
        assert(payload_len == cases[c].expected_payload_len);
        assert(tx_payload_byte(0) == cases[c].expected_wire_algo);
        assert(tx_payload_byte(1) == 1);
        assert(cg1.algorithm.type == pool.algorithm.type);
        assert(strcmp(cg1.algorithm.name, cases[c].name) == 0);

        /* Verify Pascal sends intact tail bytes 168..199 */
        if (pool.algorithm.type == ALGO_PASCAL) {
            for (i = 168; i < 200; i++)
                assert(tx_payload_byte(10 + (int)i) == w->data[i]);
        }
        /* Verify Decred sends midstate + intact tail bytes 128..179 */
        if (pool.algorithm.type == ALGO_DECRED) {
            for (i = 0; i < 32; i++)
                assert(tx_payload_byte(10 + (int)i) == w->midstate[i]);
            for (i = 0; i < 52; i++)
                assert(tx_payload_byte(42 + (int)i) == w->data[128 + i]);
        }
    }

    /* Verify baikal_update_work sends 4 works for ALGO_SIA and ALGO_DECRED */
    info.miner_count = 1;
    for (c = 0; c < 2; c++) {
        struct pool pool;
        const char *name = (c == 0) ? "sia" : "decred";
        int k;
        memset(&pool, 0, sizeof(pool));
        set_algorithm(&pool.algorithm, name);
        cg0.algorithm = pool.algorithm;
        queued_work_head = 0;
        queued_work_tail = 4;
        for (k = 0; k < 4; k++) {
            struct work *w = calloc(1, sizeof(*w));
            assert(w != NULL);
            w->pool = &pool;
            w->work_difficulty = 1.0;
            queued_work_list[k] = w;
        }
        tx_call_count = 0;
        baikal_update_work(&cg0);
        assert(tx_call_count == 4);
    }

    /* Free works stored in miner FIFOs */
    for (i = 0; i < 2; i++) {
        int j;
        for (j = 0; j < BAIKAL_WORK_FIFO; j++) {
            if (info.miners[i].works[j]) {
                free(info.miners[i].works[j]);
                info.miners[i].works[j] = NULL;
            }
        }
    }
    baikal_diag_trace_free(&info.trace);
    pthread_mutex_destroy(&info.diag_sample_lock);
    pthread_mutex_destroy(&info.diag_lock);
    mining_thr = NULL;
    mining_threads = 0;
    puts("PASS baikal_send_work & baikal_update_work across all 5 BK-B algorithms");
}

static void test_multi_algo_v2_v2dev_and_v1_fail_closed(void)
{
    struct baikal_info info;
    struct cgpu_info cg[3];
    struct thr_info thr[3];
    struct thr_info *threads[3];
    struct device_drv drv;
    pthread_mutex_t usb_mutex;
    struct pool p_blake, p_sia, p_lbry, p_pascal;
    baikal_msg rmsg;
    int i, j;

    memset(&info, 0, sizeof(info));
    memset(cg, 0, sizeof(cg));
    memset(thr, 0, sizeof(thr));
    memset(&drv, 0, sizeof(drv));
    memset(submit_nonce_count, 0, sizeof(submit_nonce_count));
    memset(submit_last_nonce, 0, sizeof(submit_last_nonce));
    drv.drv_id = DRIVER_baikalu;
    assert(pthread_mutex_init(&usb_mutex, NULL) == 0);
    assert(pthread_mutex_init(&info.poll_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.clock_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.diag_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.diag_sample_lock, NULL) == 0);
    assert(baikal_diag_trace_init(&info.trace) == 0);

    info.miner_count = 3;
    info.cutofftemp = 65;
    info.fanspeed = 70;
    for (i = 0; i < 3; i++) {
        info.miners[i].thr_id = i;
        info.miners[i].working_diff = 0.1;
        info.miners[i].asic_ver = 0x91;
        cg[i].device_data = &info;
        cg[i].mutex = &usb_mutex;
        cg[i].miner_id = i;
        cg[i].drv = &drv;
        cg[i].deven = DEV_ENABLED;
        cg[i].primary_pool_no = BAIKAL_POOL_UNSET;
        set_algorithm(&cg[i].algorithm, "blake256r8");
        thr[i].id = i;
        thr[i].cgpu = &cg[i];
        threads[i] = &thr[i];
    }
    mining_thr = threads;
    mining_threads = 3;

    memset(&p_blake, 0, sizeof(p_blake)); set_algorithm(&p_blake.algorithm, "blake256r8"); p_blake.pool_no = 0;
    memset(&p_sia, 0, sizeof(p_sia)); set_algorithm(&p_sia.algorithm, "sia"); p_sia.pool_no = 1;
    memset(&p_lbry, 0, sizeof(p_lbry)); set_algorithm(&p_lbry.algorithm, "lbry"); p_lbry.pool_no = 2;
    memset(&p_pascal, 0, sizeof(p_pascal)); set_algorithm(&p_pascal.algorithm, "pascal"); p_pascal.pool_no = 3;

    /* 1. Custom V2 (FWV=0x20): detect multi-algo capability, dispatch 3 distinct algos,
     *    and verify poll-master cg[0] accepts nonces from all 3 boards without algo_mismatch! */
    mock_fw_ver = BAIKAL_FW_V2_RELEASE;
    for (i = 0; i < 3; i++)
        assert(baikal_getinfo_for_miner(&cg[0], i) == true);
    assert(info.bridge_multi_algo == true);
    assert(info.bridge_dev_firmware == false);
    assert(info.bridge_fw_ver == 0x20);

    {
        struct pool *board_pools[3] = { &p_blake, &p_sia, &p_lbry };
        uint8_t expect_wire[3] = { 0x31, 0x34, 0x36 };
        int expect_len[3] = { 106, 90, 122 };
        for (i = 0; i < 3; i++) {
            struct work *w = calloc(1, sizeof(*w));
            assert(w != NULL);
            w->pool = board_pools[i];
            w->work_difficulty = 1.0;
            w->thr_id = i;
            if (w->pool->algorithm.calc_midstate)
                w->pool->algorithm.calc_midstate(w);
            queued_work_head = 0;
            queued_work_tail = 1;
            queued_work_list[0] = w;
            last_tx_len = 0;
            assert(baikal_send_work(&cg[0], i) == true);
            assert((last_tx_len - 7) / 2 == expect_len[i]);
            assert(tx_payload_byte(0) == expect_wire[i]);
            assert(info.miners[i].board_algo == expect_wire[i]);
            assert(cg[i].algorithm.type == board_pools[i]->algorithm.type);
        }
    }

    /* Poll-master cg[0] (blake256r8) checks returning nonces for board 0 (blake),
     * board 1 (sia), and board 2 (lbry) — ALL 3 must submit with 0 algo_mismatch! */
    for (i = 0; i < 3; i++) {
        uint32_t test_nonce_val = 0x10000000U + (uint32_t)i * 0x1111U;
        memset(&rmsg, 0, sizeof(rmsg));
        rmsg.miner_id = (uint8_t)i;
        rmsg.cmd = BAIKAL_GET_RESULT;
        rmsg.len = 8;
        rmsg.data[0] = (uint8_t)(test_nonce_val & 0xFF);
        rmsg.data[1] = (uint8_t)((test_nonce_val >> 8) & 0xFF);
        rmsg.data[2] = (uint8_t)((test_nonce_val >> 16) & 0xFF);
        rmsg.data[3] = (uint8_t)((test_nonce_val >> 24) & 0xFF);
        rmsg.data[4] = 3;  /* chip */
        rmsg.data[5] = 0;  /* work_idx=0 */
        rmsg.data[6] = 45; /* temp */
        rmsg.data[7] = 1;  /* unit */
        baikal_checknonce(&cg[0], &rmsg);
        assert(submit_nonce_count[i] == 1);
        assert(submit_last_nonce[i] == test_nonce_val);
        assert(info.miners[i].diag.algo_mismatch == 0);
    }

    /* Switch board 2 from LBRY (0x36) -> Pascal (0x37): verify algo_switches increments */
    {
        struct work *wp = calloc(1, sizeof(*wp));
        assert(wp != NULL);
        wp->pool = &p_pascal;
        wp->work_difficulty = 1.0;
        wp->thr_id = 2;
        queued_work_head = 0;
        queued_work_tail = 1;
        queued_work_list[0] = wp;
        assert(baikal_send_work(&cg[0], 2) == true);
        assert(info.miners[2].board_algo == 0x37);
        assert(info.miners[2].algo_switches == 1);
        assert(cg[2].algorithm.type == ALGO_PASCAL);
    }

    /* 2. Custom V1 / Stock (FWV=0x16): hardware fail-closed gate blocks mixed algos! */
    for (i = 0; i < 3; i++) {
        info.miners[i].board_algo = 0;
        info.miners[i].mixed_algo_blocked = 0;
        for (j = 0; j < BAIKAL_WORK_FIFO; j++) {
            free(info.miners[i].works[j]);
            info.miners[i].works[j] = NULL;
        }
        info.miners[i].work_idx = 0;
    }
    mock_fw_ver = 0x16;
    for (i = 0; i < 3; i++)
        assert(baikal_getinfo_for_miner(&cg[0], i) == true);
    assert(info.bridge_multi_algo == false);
    assert(info.bridge_dev_firmware == false);

    {
        struct work *w0 = calloc(1, sizeof(*w0));
        struct work *w1_sia = calloc(1, sizeof(*w1_sia));
        struct work *w1_blake = calloc(1, sizeof(*w1_blake));
        assert(w0 && w1_sia && w1_blake);
        w0->pool = &p_blake; w0->work_difficulty = 1.0; w0->thr_id = 0;
        w1_sia->pool = &p_sia; w1_sia->work_difficulty = 1.0; w1_sia->thr_id = 1;
        w1_blake->pool = &p_blake; w1_blake->work_difficulty = 1.0; w1_blake->thr_id = 1;

        tx_call_count = 0;
        queued_work_head = 0; queued_work_tail = 1; queued_work_list[0] = w0;
        assert(baikal_send_work(&cg[0], 0) == true);
        assert(tx_call_count == 1 && info.miners[0].board_algo == 0x31);

        /* Board 1 tries Sia while Board 0 runs Blake256r8 on V1 bridge -> MUST BLOCK
         * AND automatically clear the blocked slot so matching work succeeds immediately! */
        active_usb_mutex = &usb_mutex;
        get_work_saw_mutex_unlocked = 0;
        queued_work_head = 0; queued_work_tail = 1; queued_work_list[0] = w1_sia;
        assert(baikal_send_work(&cg[0], 1) == true);
        assert(tx_call_count == 1);
        assert(info.miners[1].mixed_algo_blocked == 1);
        assert(info.miners[1].board_algo == 0);
        assert(info.miners[1].works[0] == NULL);
        assert(get_work_saw_mutex_unlocked == 1);

        /* Matching blake256r8 succeeds immediately without manual slot cleanup! */
        queued_work_head = 0; queued_work_tail = 1; queued_work_list[0] = w1_blake;
        assert(baikal_send_work(&cg[0], 1) == true);
        assert(tx_call_count == 2 && info.miners[1].board_algo == 0x31);
        assert(get_work_saw_mutex_unlocked == 2);

        /* NULL from get_work() (unpinned / dead pool / empty queue) must not crash or advance work_idx */
        get_work_allow_null = 1;
        queued_work_head = 0; queued_work_tail = 0;
        {
            uint8_t idx_before = info.miners[2].work_idx;
            uint64_t skip_before = info.miners[2].diag.skip_empty;
            assert(baikal_send_work(&cg[0], 2) == true);
            assert(info.miners[2].work_idx == idx_before);
            assert(info.miners[2].diag.skip_empty == skip_before + 1);
            assert(tx_call_count == 2);
        }
        /* Disabled board must return immediately without calling get_work() */
        cg[2].deven = DEV_DISABLED;
        {
            int gw_before = get_work_calls;
            assert(baikal_send_work(&cg[0], 2) == true);
            assert(get_work_calls == gw_before);
        }
        cg[2].deven = DEV_ENABLED;
        get_work_allow_null = 0;

        /* Per-board update/flush/pin isolation:
         * - baikal_update_work(&cg[0]) sends 4 works to Board 0 ONLY (not Board 1/2)
         * - baikal_update_work(&cg[1]) while pm==0 defers via work_update_pending on Board 1 ONLY
         * - baikal_flush_work(&cg[2]) and baikal_pin_pool(&cg[1], 1) arm work_update_pending on their board ONLY
         * - When Board 0 is disabled (pm==1), baikal_update_work(&cg[1]) sends 4 works to Board 1 ONLY */
        mock_fw_ver = BAIKAL_FW_V2_RELEASE;
        for (i = 0; i < 3; i++)
            assert(baikal_getinfo_for_miner(&cg[0], i) == true);
        info.miners[0].work_update_pending = false;
        info.miners[1].work_update_pending = false;
        info.miners[2].work_update_pending = false;
        {
            int k;
            queued_work_head = 0; queued_work_tail = 4;
            for (k = 0; k < 4; k++) {
                struct work *wb = calloc(1, sizeof(*wb));
                assert(wb != NULL);
                wb->pool = &p_blake; wb->work_difficulty = 1.0; wb->thr_id = 0;
                queued_work_list[k] = wb;
            }
            tx_call_count = 0;
            baikal_update_work(&cg[0]);
            assert(tx_call_count == 4);
            assert(ack_miner_id == 0);
            assert(info.miners[1].work_update_pending == false);
            assert(info.miners[2].work_update_pending == false);

            tx_call_count = 0;
            baikal_update_work(&cg[1]);
            assert(tx_call_count == 0);
            assert(info.miners[1].work_update_pending == true);
            assert(info.miners[0].work_update_pending == false);
            assert(info.miners[2].work_update_pending == false);

            baikal_flush_work(&cg[2]);
            assert(info.miners[2].work_update_pending == true);
            assert(info.miners[0].work_update_pending == false);

            info.miners[1].work_update_pending = false;
            baikal_pin_pool(&cg[1], 1);
            assert(info.miners[1].work_update_pending == true);

            /* Board 0 disabled -> pm==1 -> baikal_update_work(&cg[1]) updates Board 1 ONLY */
            cg[0].deven = DEV_DISABLED;
            cg[1].primary_pool_no = 1;
            cg[1].effective_pool_no = 1;
            queued_work_head = 0; queued_work_tail = 4;
            for (k = 0; k < 4; k++) {
                struct work *ws = calloc(1, sizeof(*ws));
                assert(ws != NULL);
                ws->pool = &p_sia; ws->work_difficulty = 1.0; ws->thr_id = 1;
                queued_work_list[k] = ws;
            }
            tx_call_count = 0;
            baikal_update_work(&cg[1]);
            assert(tx_call_count == 4);
            assert(ack_miner_id == 1);
            assert(info.miners[1].work_update_pending == false);
            cg[0].deven = DEV_ENABLED;
            baikal_clear_pool_pin(&cg[1]);
        }
        active_usb_mutex = NULL;
    }

    /* 3. Custom V2 dev (FWV=0x21): detects dev mode and captures SET_OPTION NACK diag code */
    mock_fw_ver = BAIKAL_FW_V2_DEV;
    for (i = 0; i < 3; i++)
        assert(baikal_getinfo_for_miner(&cg[0], i) == true);
    assert(info.bridge_multi_algo == true);
    assert(info.bridge_dev_firmware == true);
    assert(info.bridge_fw_ver == 0x21);

    mock_set_option_param = 0xB6; /* unit readiness failed: host 1, unit 2 */
    mock_set_option_status = 0;
    assert(baikal_setoption_for_miner(&cg[0], 1, 400, 0x34, 65, 70) == false);
    assert(info.last_set_option_diag_code == 0xB6);
    assert(info.miners[1].last_set_option_diag_code == 0xB6);

    mock_set_option_param = 1;
    mock_set_option_status = 1;
    assert(baikal_setoption_for_miner(&cg[0], 1, 400, 0x34, 65, 70) == true);
    assert(info.last_set_option_diag_code == 0);
    assert(info.miners[1].last_set_option_diag_code == 0);

    for (i = 0; i < 3; i++) {
        for (j = 0; j < BAIKAL_WORK_FIFO; j++) {
            free(info.miners[i].works[j]);
            info.miners[i].works[j] = NULL;
        }
    }
    baikal_diag_trace_free(&info.trace);
    pthread_mutex_destroy(&info.diag_sample_lock);
    pthread_mutex_destroy(&info.diag_lock);
    pthread_mutex_destroy(&info.clock_lock);
    pthread_mutex_destroy(&info.poll_lock);
    pthread_mutex_destroy(&usb_mutex);
    mining_thr = NULL;
    mining_threads = 0;
    puts("PASS multi-algo V2 dispatch/checknonce, V1 fail-closed gate, and V2-dev diag");
}

struct handoff_ctx {
    struct baikal_info *info;
    struct cgpu_info *cg;
    struct thr_info *thr;
    int stop;
};

static void *handoff_board1_worker(void *arg)
{
    struct handoff_ctx *ctx = arg;
    while (!__atomic_load_n(&ctx->stop, __ATOMIC_ACQUIRE)) {
        baikal_scanhash(&ctx->thr[1]);
        sched_yield();
    }
    return NULL;
}

static void test_poll_master_handoff_serialization(void)
{
    struct baikal_info info;
    struct cgpu_info cg[3];
    struct thr_info thr[3], *threads[3];
    struct device_drv drv;
    pthread_mutex_t usb_mutex;
    struct pool p_blake;
    struct handoff_ctx ctx;
    pthread_t b1_thread;
    int i, j, iter;

    memset(&info, 0, sizeof(info));
    memset(cg, 0, sizeof(cg));
    memset(thr, 0, sizeof(thr));
    memset(&drv, 0, sizeof(drv));
    memset(&p_blake, 0, sizeof(p_blake));
    set_algorithm(&p_blake.algorithm, "blake256r8");
    p_blake.pool_no = 0;
    drv.drv_id = DRIVER_baikalu;

    assert(pthread_mutex_init(&usb_mutex, NULL) == 0);
    assert(pthread_mutex_init(&info.poll_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.clock_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.diag_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.diag_sample_lock, NULL) == 0);
    assert(baikal_diag_trace_init(&info.trace) == 0);

    info.miner_count = 3;
    info.cutofftemp = 65;
    info.fanspeed = 70;
    info.bridge_multi_algo = true;
    info.bridge_fw_ver = BAIKAL_FW_V2_RELEASE;
    for (i = 0; i < 3; i++) {
        info.miners[i].thr_id = i;
        info.miners[i].working = true;
        info.miners[i].working_diff = 0.1;
        info.miners[i].asic_ver = 0x91;
        info.miners[i].asic_count = 64;
        info.miners[i].clock = 400;
        cg[i].device_data = &info;
        cg[i].mutex = &usb_mutex;
        cg[i].miner_id = i;
        cg[i].drv = &drv;
        cg[i].deven = (i == 0) ? DEV_DISABLED : DEV_ENABLED;
        cg[i].primary_pool_no = BAIKAL_POOL_UNSET;
        set_algorithm(&cg[i].algorithm, "blake256r8");
        thr[i].id = i;
        thr[i].cgpu = &cg[i];
        threads[i] = &thr[i];
    }
    mining_thr = threads;
    mining_threads = 3;

    /* Seed board 0 work slot 0 that board 1's checknonce will inspect */
    info.miners[0].works[0] = calloc(1, sizeof(struct work));
    assert(info.miners[0].works[0] != NULL);
    info.miners[0].works[0]->pool = &p_blake;
    info.miners[0].works[0]->work_difficulty = 1.0;
    info.miners[0].works[0]->devflag = true;
    info.miners[0].work_idx = 1;

    handoff_work_pool = &p_blake;
    __atomic_store_n(&handoff_in_submit, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&handoff_submit_entered, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&handoff_submit_calls, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&handoff_free_calls, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&mock_get_result_nonce, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&handoff_test_active, 1, __ATOMIC_RELEASE);

    ctx.info = &info;
    ctx.cg = cg;
    ctx.thr = thr;
    ctx.stop = 0;
    assert(pthread_create(&b1_thread, NULL, handoff_board1_worker, &ctx) == 0);

    for (iter = 0; iter < 30; iter++) {
        /* Ensure board 0 has live work and no stale pending discard before
         * handing poll-mastership to board 1. */
        cgpu_deven_store(&cg[0], DEV_ENABLED);
        baikal_update_work(&cg[0]);
        /* Board 0 disabled -> wait until Board 1 is mid-submit_nonce() */
        __atomic_store_n(&handoff_submit_entered, 0, __ATOMIC_RELEASE);
        cgpu_deven_store(&cg[0], DEV_DISABLED);
        while (!__atomic_load_n(&handoff_submit_entered, __ATOMIC_ACQUIRE)) {
            usleep(50);
        }
        /* Re-enable Board 0 right while Board 1 is inside checknonce/submit_nonce,
         * and immediately hammer baikal_update_work (which replaces works[]) + scanhash. */
        cgpu_deven_store(&cg[0], DEV_ENABLED);
        baikal_update_work(&cg[0]);
        baikal_scanhash(&thr[0]);
        /* Also test mid-poll disable -> deferred discard path cleanly */
        cgpu_deven_store(&cg[0], DEV_DISABLED);
        baikal_update_work(&cg[0]);
        usleep(100);
    }

    __atomic_store_n(&ctx.stop, 1, __ATOMIC_RELEASE);
    assert(pthread_join(b1_thread, NULL) == 0);
    __atomic_store_n(&handoff_test_active, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&mock_get_result_nonce, 0, __ATOMIC_RELEASE);

    assert(__atomic_load_n(&handoff_submit_calls, __ATOMIC_ACQUIRE) >= 30);
    assert(__atomic_load_n(&handoff_free_calls, __ATOMIC_ACQUIRE) >= 1);

    for (i = 0; i < 3; i++) {
        for (j = 0; j < BAIKAL_WORK_FIFO; j++) {
            free(info.miners[i].works[j]);
            info.miners[i].works[j] = NULL;
        }
    }
    baikal_diag_trace_free(&info.trace);
    pthread_mutex_destroy(&info.diag_sample_lock);
    pthread_mutex_destroy(&info.diag_lock);
    pthread_mutex_destroy(&info.clock_lock);
    pthread_mutex_destroy(&info.poll_lock);
    pthread_mutex_destroy(&usb_mutex);
    mining_thr = NULL;
    mining_threads = 0;
    puts("PASS poll-master handoff serialization (board 0 enable/disable vs checknonce/update_work)");
}

static void test_v1_disable_and_algo_switch_fifo_ack(void)
{
    struct baikal_info info;
    struct cgpu_info cg[3];
    struct thr_info thr[3], *threads[3];
    struct device_drv drv;
    pthread_mutex_t usb_mutex;
    struct pool p_blake, p_sia;
    struct work *w0, *w1, *w2, *w3, *stale_a, *stale_b;
    int i, j;

    memset(&info, 0, sizeof(info));
    memset(cg, 0, sizeof(cg));
    memset(thr, 0, sizeof(thr));
    memset(&drv, 0, sizeof(drv));
    memset(&p_blake, 0, sizeof(p_blake));
    memset(&p_sia, 0, sizeof(p_sia));
    set_algorithm(&p_blake.algorithm, "blake256r8");
    set_algorithm(&p_sia.algorithm, "sia");
    p_blake.pool_no = 0;
    p_sia.pool_no = 1;
    drv.drv_id = DRIVER_baikalu;

    assert(pthread_mutex_init(&usb_mutex, NULL) == 0);
    assert(pthread_mutex_init(&info.poll_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.clock_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.diag_lock, NULL) == 0);
    assert(pthread_mutex_init(&info.diag_sample_lock, NULL) == 0);
    assert(baikal_diag_trace_init(&info.trace) == 0);

    info.miner_count = 3;
    info.cutofftemp = 65;
    info.fanspeed = 70;
    info.bridge_multi_algo = false;
    info.bridge_fw_ver = 0x10;
    for (i = 0; i < 3; i++) {
        info.miners[i].thr_id = i;
        info.miners[i].working = true;
        info.miners[i].working_diff = 0.1;
        info.miners[i].asic_ver = 0x91;
        info.miners[i].asic_count = 64;
        info.miners[i].clock = 400;
        cg[i].device_data = &info;
        cg[i].mutex = &usb_mutex;
        cg[i].miner_id = i;
        cg[i].drv = &drv;
        cgpu_deven_store(&cg[i], DEV_ENABLED);
        cg[i].primary_pool_no = BAIKAL_POOL_UNSET;
        set_algorithm(&cg[i].algorithm, "blake256r8");
        thr[i].id = i;
        thr[i].cgpu = &cg[i];
        threads[i] = &thr[i];
    }
    mining_thr = threads;
    mining_threads = 3;

    /* 1. V1: board 0 mines blake, then is disabled while board_algo is still set */
    w0 = calloc(1, sizeof(*w0)); assert(w0);
    w0->pool = &p_blake; w0->work_difficulty = 1.0;
    queued_work_head = queued_work_tail = 0;
    queued_work_list[queued_work_tail++] = w0;
    assert(baikal_send_work(&cg[0], 0) == true);
    assert(info.miners[0].board_algo != 0);

    cgpu_deven_store(&cg[0], DEV_DISABLED);
    /* Before board 0's FIFO/board_algo is cleared, V1 MUST block board 1 sending sia */
    w1 = calloc(1, sizeof(*w1)); assert(w1);
    w1->pool = &p_sia; w1->work_difficulty = 1.0;
    queued_work_head = queued_work_tail = 0;
    queued_work_list[queued_work_tail++] = w1;
    assert(baikal_send_work(&cg[1], 1) == true);
    assert(info.miners[1].mixed_algo_blocked == 1);
    assert(info.miners[1].board_algo == 0);

    /* Disabled board 0 cleans its FIFO and clears board_algo */
    assert(baikal_send_work(&cg[0], 0) == true);
    assert(info.miners[0].board_algo == 0);
    assert(info.miners[0].works[0] == NULL);

    /* Now board 1 can cleanly send sia, and re-enabling board 0 does not wedge board 1 */
    w2 = calloc(1, sizeof(*w2)); assert(w2);
    w2->pool = &p_sia; w2->work_difficulty = 1.0;
    queued_work_head = queued_work_tail = 0;
    queued_work_list[queued_work_tail++] = w2;
    assert(baikal_send_work(&cg[1], 1) == true);
    assert(info.miners[1].board_algo != 0);
    cgpu_deven_store(&cg[0], DEV_ENABLED);
    assert(info.miners[0].board_algo == 0);

    /* 2. V2: algo switch preserves old state & existing current slot on USB failure,
     *        discards entire FIFO on ACK, and clears stale sibling slots on same-algo
     *        route or block changes. */
    info.bridge_multi_algo = true;
    info.bridge_fw_ver = BAIKAL_FW_V2_RELEASE;
    w0 = calloc(1, sizeof(*w0)); assert(w0);
    w0->pool = &p_blake; w0->work_difficulty = 1.0;
    queued_work_head = queued_work_tail = 0;
    queued_work_list[queued_work_tail++] = w0;
    assert(baikal_send_work(&cg[0], 0) == true);
    uint8_t blake_code = info.miners[0].board_algo;
    assert(blake_code != 0 && cg[0].algorithm.type == ALGO_BLAKECOIN);

    /* Seed extra stale blake slots in board 0 FIFO, PLUS an existing in-flight work
     * at the current work_idx slot for a route mismatch test. */
    stale_a = calloc(1, sizeof(*stale_a)); assert(stale_a);
    stale_b = calloc(1, sizeof(*stale_b)); assert(stale_b);
    stale_a->pool = &p_blake; stale_b->pool = &p_blake;
    info.miners[0].works[5] = stale_a;
    info.miners[0].works[10] = stale_b;

    /* 2a. Inject USB send failure while current slot is NULL: unsent work is freed
     *     and slot stays NULL (never left holding unsent Sia work!). */
    int sent_slot = info.miners[0].work_idx;
    assert(info.miners[0].works[sent_slot] == NULL);
    w3 = calloc(1, sizeof(*w3)); assert(w3);
    w3->pool = &p_sia; w3->work_difficulty = 1.0;
    queued_work_head = queued_work_tail = 0;
    queued_work_list[queued_work_tail++] = w3;
    mock_usb_write_fail = 1;
    assert(baikal_send_work(&cg[0], 0) == false);
    mock_usb_write_fail = 0;
    assert(info.miners[0].board_algo == blake_code);
    assert(cg[0].algorithm.type == ALGO_BLAKECOIN);
    assert(info.miners[0].algo_switches == 0);
    assert(info.miners[0].works[sent_slot] == NULL);
    assert(info.miners[0].works[5] == stale_a && info.miners[0].works[10] == stale_b);

    /* 2b. Inject USB send failure when current slot holds existing in-flight work
     *     from a previous route: existing slot MUST stay intact until ACK! */
    {
        struct work *inflight = calloc(1, sizeof(*inflight));
        struct work *w_fail = calloc(1, sizeof(*w_fail));
        assert(inflight && w_fail);
        inflight->pool = &p_blake; inflight->work_difficulty = 1.0;
        info.miners[0].works[sent_slot] = inflight;
        cg[0].primary_pool_no = p_sia.pool_no;
        cg[0].effective_pool_no = p_sia.pool_no;
        w_fail->pool = &p_sia; w_fail->work_difficulty = 1.0;
        queued_work_head = queued_work_tail = 0;
        queued_work_list[queued_work_tail++] = w_fail;
        mock_usb_write_fail = 1;
        assert(baikal_send_work(&cg[0], 0) == false);
        mock_usb_write_fail = 0;
        assert(info.miners[0].works[sent_slot] == inflight);
        assert(info.miners[0].board_algo == blake_code);
    }

    /* 2c. Retry with USB healthy: ACK publishes Sia, replaces slot, and discards all old FIFO slots */
    {
        struct work *w_ok = calloc(1, sizeof(*w_ok));
        assert(w_ok);
        w_ok->pool = &p_sia; w_ok->work_difficulty = 1.0;
        queued_work_head = queued_work_tail = 0;
        queued_work_list[queued_work_tail++] = w_ok;
        assert(baikal_send_work(&cg[0], 0) == true);
        assert(info.miners[0].board_algo != blake_code);
        assert(cg[0].algorithm.type == ALGO_SIA);
        assert(info.miners[0].algo_switches == 1);
        assert(info.miners[0].works[sent_slot] == w_ok);
        assert(info.miners[0].works[5] == NULL);
        assert(info.miners[0].works[10] == NULL);
    }

    /* 2d. Same-algo route change & same-pool new-block change clear stale sibling slots
     *     after ACK while preserving valid pipelined slots for the current route/block. */
    {
        struct pool p_sia_alt;
        struct work *old_route_slot, *old_blk_slot, *cur_blk_slot, *new_route_w, *new_blk_w;
        memset(&p_sia_alt, 0, sizeof(p_sia_alt));
        set_algorithm(&p_sia_alt.algorithm, "sia");
        p_sia_alt.pool_no = 2;
        p_sia_alt.pool_work_block = 7;

        /* Switch board 0 from p_sia (pool 1) -> p_sia_alt (pool 2), same algorithm! */
        old_route_slot = calloc(1, sizeof(*old_route_slot)); assert(old_route_slot);
        old_route_slot->pool = &p_sia;
        info.miners[0].works[6] = old_route_slot;
        cg[0].primary_pool_no = p_sia_alt.pool_no;
        cg[0].effective_pool_no = p_sia_alt.pool_no;
        new_route_w = calloc(1, sizeof(*new_route_w)); assert(new_route_w);
        new_route_w->pool = &p_sia_alt; new_route_w->work_difficulty = 1.0;
        new_route_w->work_block = 7;
        queued_work_head = queued_work_tail = 0;
        queued_work_list[queued_work_tail++] = new_route_w;
        assert(baikal_send_work(&cg[0], 0) == true);
        assert(info.miners[0].algo_switches == 1); /* same algo, no algo switch */
        assert(info.miners[0].works[sent_slot] == NULL); /* old p_sia slot cleared */
        assert(info.miners[0].works[6] == NULL);         /* old p_sia sibling cleared */

        /* Advance p_sia_alt block 7 -> 8: old block 7 slot cleared, current block 8 sibling kept */
        p_sia_alt.pool_work_block = 8;
        old_blk_slot = calloc(1, sizeof(*old_blk_slot)); assert(old_blk_slot);
        cur_blk_slot = calloc(1, sizeof(*cur_blk_slot)); assert(cur_blk_slot);
        old_blk_slot->pool = &p_sia_alt; old_blk_slot->work_block = 7;
        cur_blk_slot->pool = &p_sia_alt; cur_blk_slot->work_block = 8;
        info.miners[0].works[8] = old_blk_slot;
        info.miners[0].works[9] = cur_blk_slot;
        new_blk_w = calloc(1, sizeof(*new_blk_w)); assert(new_blk_w);
        new_blk_w->pool = &p_sia_alt; new_blk_w->work_difficulty = 1.0;
        new_blk_w->work_block = 8;
        queued_work_head = queued_work_tail = 0;
        queued_work_list[queued_work_tail++] = new_blk_w;
        assert(baikal_send_work(&cg[0], 0) == true);
        assert(info.miners[0].works[8] == NULL);
        assert(info.miners[0].works[9] == cur_blk_slot);
        cg[0].primary_pool_no = BAIKAL_POOL_UNSET;
        cg[0].effective_pool_no = BAIKAL_POOL_UNSET;
    }

    for (i = 0; i < 3; i++) {
        for (j = 0; j < BAIKAL_WORK_FIFO; j++) {
            free(info.miners[i].works[j]);
            info.miners[i].works[j] = NULL;
        }
    }
    baikal_diag_trace_free(&info.trace);
    pthread_mutex_destroy(&info.diag_sample_lock);
    pthread_mutex_destroy(&info.diag_lock);
    pthread_mutex_destroy(&info.clock_lock);
    pthread_mutex_destroy(&info.poll_lock);
    pthread_mutex_destroy(&usb_mutex);
    mining_thr = NULL;
    mining_threads = 0;
    puts("PASS V1 disable board_algo clear + USB-fail state preservation + full FIFO discard on algo switch");
}

int main(void)
{
    test_struct_work_layout_and_algo_table();
    test_midstate_no_overflow_and_equivalence();
    test_stm32_rom_golden_vectors();
    test_baikal_send_work_all_five_algos();
    test_multi_algo_v2_v2dev_and_v1_fail_closed();
    test_poll_master_handoff_serialization();
    test_v1_disable_and_algo_switch_fifo_ack();
    puts("All BK-B single-algo & multi-algo driver/hash regressions: PASS");
    return 0;
}
