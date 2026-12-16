/* Native ASan/LSan/UBSan regression suite for real sgminer.c & util.c
 * single-algorithm core functions across all 5 BK-B algorithms.
 *
 * Includes real sgminer.c (with main renamed) so static core helpers
 * (get_work_blockdiff, _get_work_time, _set_work_time, test_work_current,
 * gen_stratum_work, rebuild_nonce, test_nonce) are exercised directly, and
 * links real util.c (parse_method -> parse_notify) with vendored jansson.
 */
#define main sgminer_main
#include "sgminer.c"
#undef main

#include <assert.h>
#include <math.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

/* Minimal stubs for unused subsystems dropped by --gc-sections or invoked by test_work_current */
bool use_syslog, opt_log_output, opt_debug;
int opt_log_show_date;
int opt_log_level = LOG_WARNING;
struct profile default_profile;
char *get_pool_name(struct pool *pool) { (void)pool; return "test-pool"; }
int baikal_primary_pool(const struct cgpu_info *cgpu) { return cgpu ? cgpu->primary_pool_no : -1; }
void baikal_set_effective_pool(struct cgpu_info *cgpu, int pool_no, bool failover_active)
{
    if (cgpu) {
        cgpu->effective_pool_no = pool_no;
        cgpu->pool_failover_active = failover_active;
    }
}
void libusb_exit(libusb_context *ctx) { (void)ctx; }
void curl_global_cleanup(void) {}
#ifdef HAVE_CURSES
int leaveok(WINDOW *win, bool bf) { (void)win; (void)bf; return 0; }
int nocbreak(void) { return 0; }
int echo(void) { return 0; }
int delwin(WINDOW *win) { (void)win; return 0; }
int endwin(void) { return 0; }
#endif
void _applog(int priority, const char *message, bool force)
{
    (void)priority; (void)message; (void)force;
}
static pthread_mutex_t test_stgd_mutex;
static struct pool test_current_pool;
static pthread_mutex_t restart_done_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t restart_done_cond = PTHREAD_COND_INITIALIZER;
static int restart_done_count;

void cancel_usb_transfers(void)
{
    pthread_mutex_lock(&restart_done_lock);
    restart_done_count++;
    pthread_cond_broadcast(&restart_done_cond);
    pthread_mutex_unlock(&restart_done_lock);
}
void baikal_diag_note_pools_touched(void) {}
void baikal_diag_note_enable(struct cgpu_info *cgpu, int enabled) { (void)cgpu; (void)enabled; }
void event_notify(const char *event) { (void)event; }
void api(int thr_id) { (void)thr_id; }
void opt_show_usage(void) {}
char *opt_set_bool(bool *b) { *b = true; return NULL; }
char *opt_set_invbool(bool *b) { *b = false; return NULL; }
char *opt_set_intval(const char *arg, int *i) { *i = atoi(arg); return NULL; }
char *opt_set_charp(const char *arg, char **p) { *p = (char *)arg; return NULL; }
void opt_register_table(const struct opt_table *entry, const char *desc) { (void)entry; (void)desc; }
bool opt_parse(int *argc, char *argv[], void (*errlog)(const char *fmt, ...))
{
    (void)argc; (void)argv; (void)errlog; return true;
}
void opt_log_stderr(const char *fmt, ...) { (void)fmt; }
char *opt_usage_and_exit(const char *extra) { (void)extra; exit(0); }
char *opt_version_and_exit(const char *version) { (void)version; exit(0); }
char *set_default_algorithm(const char *arg) { (void)arg; return NULL; }
void apply_defaults(void) {}
void apply_pool_profiles(void) {}
char *load_config(const char *arg, const char *parentkey, void *unused)
{
    (void)arg; (void)parentkey; (void)unused; return NULL;
}
void write_config(const char *filename) { (void)filename; }
struct device_drv baikals_drv = { .drv_id = DRIVER_baikals, .dname = "baikals", .name = "BKLS" };
struct device_drv baikalu_drv = { .drv_id = DRIVER_baikalu, .dname = "baikalu", .name = "BKLU" };

static uint32_t mock_hash_msw;
static void mock_decred_regenhash(struct work *w)
{
    uint32_t le = htole32(mock_hash_msw);
    memset(w->hash, 0, sizeof(w->hash));
    memcpy(w->hash + 28, &le, 4);
}

static void init_test_pool(struct pool *pool, const char *algo_name)
{
    memset(pool, 0, sizeof(*pool));
    cglock_init(&pool->data_lock);
    mutex_init(&pool->pool_lock);
    mutex_init(&pool->stratum_lock);
    set_algorithm(&pool->algorithm, algo_name);
    pool->swork.diff = 1.0;
}

static void free_test_pool_swork(struct pool *pool)
{
    int i;
    free(pool->swork.job_id);
    free(pool->swork.prev_hash);
    free(pool->swork.bbversion);
    free(pool->swork.nbit);
    free(pool->swork.ntime);
    for (i = 0; i < pool->swork.merkles; i++)
        free(pool->swork.merkle_bin[i]);
    free(pool->swork.merkle_bin);
    free(pool->coinbase);
    free(pool->nonce1);
    free(pool->nonce1bin);
    memset(&pool->swork, 0, sizeof(pool->swork));
    pool->coinbase = NULL;
    pool->nonce1 = NULL;
    pool->nonce1bin = NULL;
}

static void test_get_work_blockdiff_all_algos(void)
{
    struct pool pool;
    struct work *w = calloc(1, sizeof(*w));
    double d;
    assert(w != NULL);
    w->pool = &pool;

    /* 1. Blakecoin (80B header, nBits at offset 72) */
    init_test_pool(&pool, "blake256r8");
    /* 0x1d00ffff -> diff 1.0 */
    w->data[72] = 0x1d; w->data[73] = 0x00; w->data[74] = 0xff; w->data[75] = 0xff;
    d = get_work_blockdiff(w);
    assert(fabs(d - 1.0) < 1e-9);

    /* 0x1c00ffff -> diff 256.0 */
    w->data[72] = 0x1c; w->data[73] = 0x00; w->data[74] = 0xff; w->data[75] = 0xff;
    d = get_work_blockdiff(w);
    assert(fabs(d - 256.0) < 1e-9);

    /* High diff shift=0x15 (powdiff=64): previously UB uint64_t << 64 */
    w->data[72] = 0x15; w->data[73] = 0x00; w->data[74] = 0xff; w->data[75] = 0xff;
    d = get_work_blockdiff(w);
    assert(fabs(d - ldexp(1.0, 64)) / ldexp(1.0, 64) < 1e-9);

    /* Low diff shift=0x1e (powdiff=-8): previously UB negative shift */
    w->data[72] = 0x1e; w->data[73] = 0x00; w->data[74] = 0xff; w->data[75] = 0xff;
    d = get_work_blockdiff(w);
    assert(fabs(d - (1.0 / 256.0)) < 1e-12);

    /* 2. Decred (180B header, LE nBits at offset 116) */
    init_test_pool(&pool, "decred");
    memset(w->data, 0, sizeof(w->data));
    /* LE 0x1d00ffff -> bytes ff ff 00 1d */
    w->data[116] = 0xff; w->data[117] = 0xff; w->data[118] = 0x00; w->data[119] = 0x1d;
    d = get_work_blockdiff(w);
    assert(fabs(d - 1.0) < 1e-9);
    /* LE 0x1c00ffff -> diff 256.0 (not 65536.0) */
    w->data[116] = 0xff; w->data[117] = 0xff; w->data[118] = 0x00; w->data[119] = 0x1c;
    d = get_work_blockdiff(w);
    assert(fabs(d - 256.0) < 1e-9);

    /* 3. LBRY (112B header, BE nBits at offset 104, share_diff_multiplier=256) */
    init_test_pool(&pool, "lbry");
    memset(w->data, 0, sizeof(w->data));
    /* Put garbage at offset 72 (claim_trie) that would trigger UB shift if misread */
    w->data[72] = 0x01; w->data[73] = 0x02; w->data[74] = 0x03; w->data[75] = 0x04;
    /* LBRY diff 1.0 = 0x1e00ffff at offset 104 */
    w->data[104] = 0x1e; w->data[105] = 0x00; w->data[106] = 0xff; w->data[107] = 0xff;
    d = get_work_blockdiff(w);
    assert(fabs(d - 1.0) < 1e-9);
    /* 0x1d00ffff at offset 104 -> diff 256.0 (matches share_diff) */
    w->data[104] = 0x1d; w->data[105] = 0x00; w->data[106] = 0xff; w->data[107] = 0xff;
    d = get_work_blockdiff(w);
    assert(fabs(d - 256.0) < 1e-9);

    /* 4. Sia & Pascal: no compact nBits field -> return 0.0 with zero UB */
    init_test_pool(&pool, "sia");
    w->data[72] = 0x00; w->data[73] = 0xaa; w->data[74] = 0xbb; w->data[75] = 0xcc;
    assert(get_work_blockdiff(w) == 0.0);
    w->data[72] = 0xff;
    assert(get_work_blockdiff(w) == 0.0);

    init_test_pool(&pool, "pascal");
    w->data[72] = 0x00;
    assert(get_work_blockdiff(w) == 0.0);
    w->data[72] = 0xfe;
    assert(get_work_blockdiff(w) == 0.0);

    free(w);
    puts("PASS get_work_blockdiff across all 5 BK-B algorithms (zero UBSan)");
}

static void test_work_time_offsets(void)
{
    struct pool pool;
    struct work *w = calloc(1, sizeof(*w));
    uint32_t *words = (uint32_t *)w->data;
    assert(w != NULL);
    w->pool = &pool;

    /* Blakecoin: word 17 */
    init_test_pool(&pool, "blake256r8");
    memset(w->data, 0, sizeof(w->data));
    _set_work_time(w, 0x11223344U);
    assert(words[17] == 0x11223344U && _get_work_time(w) == 0x11223344U);

    /* Decred: word 34 */
    init_test_pool(&pool, "decred");
    memset(w->data, 0, sizeof(w->data));
    _set_work_time(w, 0x22334455U);
    assert(words[34] == 0x22334455U && words[17] == 0 && _get_work_time(w) == 0x22334455U);

    /* LBRY: word 25 (must not touch word 17 inside claim_trie) */
    init_test_pool(&pool, "lbry");
    memset(w->data, 0, sizeof(w->data));
    words[17] = 0xDEADBEEFU;
    _set_work_time(w, 0x33445566U);
    assert(words[25] == 0x33445566U && words[17] == 0xDEADBEEFU && _get_work_time(w) == 0x33445566U);

    /* Pascal: word 48 (must not touch word 17 inside coinbase) */
    init_test_pool(&pool, "pascal");
    memset(w->data, 0, sizeof(w->data));
    words[17] = 0xCAFEBABEU;
    _set_work_time(w, 0x44556677U);
    assert(words[48] == 0x44556677U && words[17] == 0xCAFEBABEU && _get_work_time(w) == 0x44556677U);

    free(w);
    puts("PASS _get_work_time / _set_work_time offsets");
}

static void test_pascal_test_work_current(void)
{
    struct pool pool;
    struct work *w1 = calloc(1, sizeof(*w1));
    struct work *w2 = calloc(1, sizeof(*w2));
    struct work *w3 = calloc(1, sizeof(*w3));
    struct block *blk, *tmp;
    unsigned int wb_after_first;
    assert(w1 && w2 && w3);

    init_test_pool(&pool, "pascal");
    memset(pool.header_bin + 4, 0x42, 32);

    w1->pool = &pool; w1->stratum = true;
    memset(w1->data + 4, 0x11, 32);
    test_work_current(w1);
    wb_after_first = work_block;

    /* Different bytes in work->data[4..35] (nonce2 inside coinbase) with same prev_hash */
    w2->pool = &pool; w2->stratum = true;
    memset(w2->data + 4, 0x99, 32);
    test_work_current(w2);
    assert(work_block == wb_after_first);
    pthread_mutex_lock(&restart_done_lock);
    assert(restart_done_count == 0);
    pthread_mutex_unlock(&restart_done_lock);

    /* Changing pool->header_bin + 4 (new block prev_hash) MUST detect new block */
    memset(pool.header_bin + 4, 0x77, 32);
    w3->pool = &pool; w3->stratum = true;
    memset(w3->data + 4, 0x99, 32);
    test_work_current(w3);
    assert(work_block == wb_after_first + 1);
    /* Wait for detached restart_thread() to finish cleanly before tearing down */
    pthread_mutex_lock(&restart_done_lock);
    while (restart_done_count < 1)
        pthread_cond_wait(&restart_done_cond, &restart_done_lock);
    pthread_mutex_unlock(&restart_done_lock);

    /* Clean up uthash pool_blocks table so LeakSanitizer reports 0 leaks */
    HASH_ITER(hh, pool.pool_blocks, blk, tmp) {
        HASH_DEL(pool.pool_blocks, blk);
        free(blk);
    }
    new_blocks = 0;
    free(w1);
    free(w2);
    free(w3);
    puts("PASS Pascal test_work_current stability & new-block detection");
}

static void test_multi_algo_per_pool_block_and_diff_isolation(void)
{
    struct pool p0, p1, p2;
    struct cgpu_info cg[3];
    struct cgpu_info *dev_arr[3];
    struct thr_info thr0, thr1;
    struct work *w0, *w1, *w2, *w_check;
    struct block *blk, *tmp;
    int i, expected_restarts;

    init_test_pool(&p0, "blake256r8"); p0.pool_no = 0; p0.state = POOL_ENABLED;
    init_test_pool(&p1, "sia");        p1.pool_no = 1; p1.state = POOL_ENABLED;
    init_test_pool(&p2, "lbry");       p2.pool_no = 2; p2.state = POOL_ENABLED;

    memset(cg, 0, sizeof(cg));
    for (i = 0; i < 3; i++) {
        cg[i].drv = &baikalu_drv;
        cg[i].deven = DEV_ENABLED;
        cg[i].primary_pool_no = i;
        cg[i].effective_pool_no = i;
        cg[i].failover_pool_no = BAIKAL_POOL_UNSET;
        dev_arr[i] = &cg[i];
    }
    devices = dev_arr;
    total_devices = 3;
    pool_strategy = POOL_FAILOVER;

    /* All 3 pinned pools must stay connected even under POOL_FAILOVER */
    assert(pool_is_baikal_pinned(&p0) == true);
    assert(pool_is_baikal_pinned(&p1) == true);
    assert(pool_is_baikal_pinned(&p2) == true);
    assert(cnx_needed(&p0) == true);
    assert(cnx_needed(&p1) == true);
    assert(cnx_needed(&p2) == true);

    /* Seed initial blocks: p0 diff=256 (0x1c00ffff), p1 Sia (diff=0), p2 LBRY diff=1 (0x1e00ffff) */
    w0 = calloc(1, sizeof(*w0));
    w1 = calloc(1, sizeof(*w1));
    w2 = calloc(1, sizeof(*w2));
    assert(w0 && w1 && w2);
    w0->pool = &p0; memset(w0->data + 4, 0xA0, 32);
    w0->data[72] = 0x1c; w0->data[73] = 0x00; w0->data[74] = 0xff; w0->data[75] = 0xff;
    cgtime(&w0->tv_staged); w0->work_block = p0.pool_work_block;
    test_work_current(w0);

    w1->pool = &p1; memset(w1->data, 0xB0, 32);
    cgtime(&w1->tv_staged); w1->work_block = p1.pool_work_block;
    test_work_current(w1);

    w2->pool = &p2; memset(w2->data + 4, 0xC0, 32);
    w2->data[104] = 0x1e; w2->data[105] = 0x00; w2->data[106] = 0xff; w2->data[107] = 0xff;
    cgtime(&w2->tv_staged); w2->work_block = p2.pool_work_block;
    test_work_current(w2);

    assert(fabs(p0.pool_current_diff - 256.0) < 1e-6);
    assert(p1.pool_current_diff == 0.0);
    assert(fabs(p2.pool_current_diff - 1.0) < 1e-6);

    /* Advance p1 (Sia) through 10 new blocks — MUST NOT evict p0/p2 blocks or stale their works! */
    pthread_mutex_lock(&restart_done_lock);
    expected_restarts = restart_done_count;
    pthread_mutex_unlock(&restart_done_lock);

    for (i = 1; i <= 10; i++) {
        struct work *wn = calloc(1, sizeof(*wn));
        assert(wn != NULL);
        wn->pool = &p1;
        memset(wn->data, (uint8_t)(0xB0 + i), 32);
        wn->longpoll = true;
        test_work_current(wn);
        free(wn);
        expected_restarts++;
    }
    pthread_mutex_lock(&restart_done_lock);
    while (restart_done_count < expected_restarts)
        pthread_cond_wait(&restart_done_cond, &restart_done_lock);
    pthread_mutex_unlock(&restart_done_lock);

    assert(p1.pool_work_block == 10);
    assert(p0.pool_work_block == 0);
    assert(p2.pool_work_block == 0);
    assert(stale_work(w0, true) == false);
    assert(stale_work(w2, true) == false);
    assert(stale_work(w1, true) == true);

    /* p0's original block must STILL be current in p0.pool_blocks (no false new-block storm!) */
    w_check = calloc(1, sizeof(*w_check));
    assert(w_check != NULL);
    w_check->pool = &p0;
    memset(w_check->data + 4, 0xA0, 32);
    assert(test_work_current(w_check) == true);
    assert(p0.pool_work_block == 0);
    free(w_check);

    /* update_work_stats must use per-pool diff:
     * - Sia (diff 0.0) must NOT falsely flag block=true
     * - Blake256r8 (diff 256.0) with share_diff ~ 16 must NOT falsely flag block=true
     *   even though LBRY (p2) has diff 1.0! */
    memset(&thr0, 0, sizeof(thr0)); thr0.cgpu = &cg[0];
    memset(&thr1, 0, sizeof(thr1)); thr1.cgpu = &cg[1];
    memset(w1->hash, 0, sizeof(w1->hash)); w1->hash[28] = 0x01;
    update_work_stats(&thr1, w1);
    assert(w1->block == false);

    memset(w0->hash, 0, sizeof(w0->hash)); w0->hash[27] = 0x10; /* diff ~ 16 (< 256, > 1) */
    update_work_stats(&thr0, w0);
    assert(w0->block == false);

    HASH_ITER(hh, p0.pool_blocks, blk, tmp) { HASH_DEL(p0.pool_blocks, blk); free(blk); }
    HASH_ITER(hh, p1.pool_blocks, blk, tmp) { HASH_DEL(p1.pool_blocks, blk); free(blk); }
    HASH_ITER(hh, p2.pool_blocks, blk, tmp) { HASH_DEL(p2.pool_blocks, blk); free(blk); }
    free(w0); free(w1); free(w2);
    devices = NULL;
    total_devices = 0;
    puts("PASS multi-algo per-pool block/diff isolation & pinned connectivity");
}

static void test_gen_stratum_work_decred_and_pascal_and_decred_diff1(void)
{
    struct pool pool;
    struct work *w;
    size_t i;

    /* 1. Decred gen_stratum_work: 180-byte header must stay intact across decred_midstate */
    init_test_pool(&pool, "decred");
    pool.swork.job_id = strdup("dcr-1");
    pool.swork.ntime = strdup("5a112233");
    pool.nonce1 = strdup("aabbccdd");
    pool.n1_len = 4;
    pool.nonce1bin = calloc(1, 4);
    pool.nonce1bin[0] = 0xaa; pool.nonce1bin[1] = 0xbb;
    pool.nonce1bin[2] = 0xcc; pool.nonce1bin[3] = 0xdd;
    pool.n2size = 4;
    pool.nonce2 = 0x01020304ULL;
    pool.nonce2_offset = 108;
    pool.swork.cb_len = 140; /* 108 body + 4 n2 + 28 tail */
    pool.coinbase = calloc(1, pool.swork.cb_len);
    for (i = 0; i < pool.swork.cb_len; i++)
        pool.coinbase[i] = (uint8_t)(0x30 + (i & 0x3f));
    pool.header_bin[0] = 0x04;
    memset(pool.header_bin + 4, 0x5c, 32);

    w = calloc(1, sizeof(*w));
    assert(w != NULL);
    gen_stratum_work(&pool, w);
    /* Bytes 144..147 = nonce1, 148..151 = nonce2le, 152..179 = coinbase tail (28 bytes) */
    assert(w->data[144] == 0xaa && w->data[147] == 0xdd);
    assert(w->data[148] == 0x04 && w->data[149] == 0x03 && w->data[150] == 0x02 && w->data[151] == 0x01);
    for (i = 0; i < 28; i++)
        assert(w->data[152 + i] == pool.coinbase[112 + i]);
    /* Specifically verify bytes 168..179 (previously overlapped midstate!) */
    for (i = 168; i < 180; i++)
        assert(w->data[i] == pool.coinbase[112 + (i - 152)]);

    /* Also verify Decred sub-1.0 diff share passes test_nonce() and HW error fails */
    w->pool->algorithm.regenhash = mock_decred_regenhash;
    mock_hash_msw = 0x00000001U; /* valid for diff 0.5, previously rejected by diff1targ=0 */
    assert(test_nonce(w, 0x12345678U) == true);
    mock_hash_msw = 0x00000100U; /* above 0x000000ff -> hardware error */
    assert(test_nonce(w, 0x12345678U) == false);

    free(w->job_id); free(w->nonce1); free(w->ntime); free(w);

    /* Decred short cb_len < nonce2_offset + n2size must not underflow */
    pool.swork.cb_len = 100;
    w = calloc(1, sizeof(*w));
    assert(w != NULL);
    gen_stratum_work(&pool, w);
    free(w->job_id); free(w->nonce1); free(w->ntime); free(w);
    free_test_pool_swork(&pool);

    /* 2. Pascal gen_stratum_work: 200-byte header intact across pascal_midstate */
    init_test_pool(&pool, "pascal");
    pool.swork.job_id = strdup("pasc-1");
    pool.swork.ntime = strdup("5a123456");
    pool.nonce1 = strdup("11223344");
    pool.n1_len = 4;
    pool.nonce1bin = calloc(1, 4);
    pool.n2size = 4;
    pool.nonce2 = 0x2d2d2d2dULL;
    pool.nonce2_offset = 16;
    pool.swork.cb_len = 192;
    pool.coinbase = calloc(1, 240);
    for (i = 0; i < 192; i++)
        pool.coinbase[i] = (uint8_t)(0x40 + (i & 0x3f));

    w = calloc(1, sizeof(*w));
    assert(w != NULL);
    gen_stratum_work(&pool, w);
    /* Verify bytes 168..191, ntime at [48] (192..195), nonce at [49] (196..199) intact */
    for (i = 168; i < 192; i++)
        assert(w->data[i] == pool.coinbase[i]);
    assert(((uint32_t *)w->data)[48] == 0x5a123456U);
    assert(((uint32_t *)w->data)[49] == 0U);
    free(w->job_id); free(w->nonce1); free(w->ntime); free(w);

    /* Oversized Pascal cb_len > 192 must clamp cleanly without overwriting ntime */
    pool.swork.cb_len = 240;
    w = calloc(1, sizeof(*w));
    assert(w != NULL);
    gen_stratum_work(&pool, w);
    assert(((uint32_t *)w->data)[48] == 0x5a123456U);
    assert(((uint32_t *)w->data)[49] == 0U);
    free(w->job_id); free(w->nonce1); free(w->ntime); free(w);
    free_test_pool_swork(&pool);

    puts("PASS Decred & Pascal gen_stratum_work bounds + Decred sub-1.0 test_nonce");
}

static void test_lbry_parse_notify_no_trie_leak_and_bad_hex_unlock(void)
{
    struct pool pool;
    char notify_ok[1024];
    char notify_bad[1024];

    init_test_pool(&pool, "lbry");
    pool.n1_len = 4;
    pool.nonce1bin = calloc(1, 4);
    pool.n2size = 4;

    /* 10-element LBRY mining.notify with 32-byte claim_trie: LSan catches trie leak at base */
    snprintf(notify_ok, sizeof(notify_ok),
        "{\"id\":null,\"method\":\"mining.notify\",\"params\":["
        "\"job1\","
        "\"0000000000000000000000000000000000000000000000000000000000000011\","
        "\"2222222222222222222222222222222222222222222222222222222222222222\","
        "\"01000000\",\"02000000\",[],"
        "\"00000020\",\"1d00ffff\",\"5a112233\",true]}");
    assert(parse_method(&pool, notify_ok) == true);
    /* Verify trie landed at header_bin[68..99], ntime at [100..103], nbit at [104..107] */
    assert(pool.header_bin[68] == 0x22 && pool.header_bin[99] == 0x22);
    assert(pool.header_bin[100] == 0x5a && pool.header_bin[103] == 0x33);
    assert(pool.header_bin[104] == 0x1d && pool.header_bin[107] == 0xff);

    /* Invalid hex in header must unlock pool->data_lock (acquiring wlock must not deadlock) */
    snprintf(notify_bad, sizeof(notify_bad),
        "{\"id\":null,\"method\":\"mining.notify\",\"params\":["
        "\"job2\","
        "\"ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ\","
        "\"2222222222222222222222222222222222222222222222222222222222222222\","
        "\"01000000\",\"02000000\",[],"
        "\"00000020\",\"1d00ffff\",\"5a112233\",true]}");
    assert(parse_method(&pool, notify_bad) == false);
    cg_wlock(&pool.data_lock);
    cg_wunlock(&pool.data_lock);

    free_test_pool_swork(&pool);
    puts("PASS LBRY parse_notify zero trie leak & bad-hex unlock");
}

static int mock_flush_counts[3];
static struct pool *mock_flush_rearm_pool;
static void mock_flush_work_cb(struct cgpu_info *cgpu)
{
    if (cgpu && cgpu->miner_id >= 0 && cgpu->miner_id < 3)
        mock_flush_counts[cgpu->miner_id]++;
    if (mock_flush_rearm_pool)
        __atomic_store_n(&mock_flush_rearm_pool->pool_work_update, true, __ATOMIC_RELEASE);
}

static void test_baikalu_get_work_nonblocking_and_scoped_flushes(void)
{
    struct pool p0, p1, p2;
    struct pool *pool_arr[3] = { &p0, &p1, &p2 };
    struct cgpu_info cg[3];
    struct cgpu_info *dev_arr[3];
    struct thr_info thr[3];
    struct thr_info *thr_arr[3];
    int i, expected_restarts;
    void (*saved_flush)(struct cgpu_info *) = baikalu_drv.flush_work;

    init_test_pool(&p0, "blake256r8"); p0.pool_no = 0; p0.state = POOL_ENABLED; p0.idle = false;
    init_test_pool(&p1, "decred");     p1.pool_no = 1; p1.state = POOL_ENABLED; p1.idle = false;
    init_test_pool(&p2, "sia");        p2.pool_no = 2; p2.state = POOL_ENABLED; p2.idle = false;
    pools = pool_arr;
    total_pools = 3;

    memset(cg, 0, sizeof(cg));
    memset(thr, 0, sizeof(thr));
    memset(mock_flush_counts, 0, sizeof(mock_flush_counts));
    baikalu_drv.flush_work = mock_flush_work_cb;

    for (i = 0; i < 3; i++) {
        cg[i].drv = &baikalu_drv;
        cg[i].miner_id = i;
        cg[i].deven = DEV_ENABLED;
        cg[i].primary_pool_no = BAIKAL_POOL_UNSET;
        cg[i].effective_pool_no = BAIKAL_POOL_UNSET;
        cg[i].failover_pool_no = BAIKAL_POOL_UNSET;
        dev_arr[i] = &cg[i];
        thr[i].id = i;
        thr[i].cgpu = &cg[i];
        thr_arr[i] = &thr[i];
    }
    devices = dev_arr;
    total_devices = 3;
    mining_thr = thr_arr;
    mining_threads = 3;

    /* 1. Unpinned board (startup before ascpool) MUST return NULL immediately (no deadlock!) */
    assert(get_work(&thr[0], 0) == NULL);

    /* 2. Disabled board MUST return NULL immediately even when pinned to a healthy pool */
    cg[0].primary_pool_no = 0;
    cg[0].effective_pool_no = 0;
    cg[0].deven = DEV_DISABLED;
    assert(get_work(&thr[0], 0) == NULL);
    cg[0].deven = DEV_ENABLED;

    /* 3. Board pinned to a dead pool with no failover MUST return NULL immediately */
    p2.idle = true;
    cg[2].primary_pool_no = 2;
    cg[2].effective_pool_no = 2;
    assert(get_work(&thr[2], 2) == NULL);
    p2.idle = false;

    /* 4. Per-pool restart_threads_for_pool(&p1) flushes ONLY Board 1 — even when p1 is
     *    Board 0's unused standby failover! */
    cg[0].primary_pool_no = 0; cg[0].effective_pool_no = 0; cg[0].failover_pool_no = 1;
    cg[1].primary_pool_no = 1; cg[1].effective_pool_no = 1; cg[1].failover_pool_no = BAIKAL_POOL_UNSET;
    cg[2].primary_pool_no = 2; cg[2].effective_pool_no = 2; cg[2].failover_pool_no = BAIKAL_POOL_UNSET;

    pthread_mutex_lock(&restart_done_lock);
    expected_restarts = restart_done_count + 1;
    pthread_mutex_unlock(&restart_done_lock);
    p1.pool_work_update = true;
    restart_threads_for_pool(&p1);
    pthread_mutex_lock(&restart_done_lock);
    while (restart_done_count < expected_restarts)
        pthread_cond_wait(&restart_done_cond, &restart_done_lock);
    pthread_mutex_unlock(&restart_done_lock);

    assert(mock_flush_counts[0] == 0);
    assert(mock_flush_counts[1] == 1);
    assert(mock_flush_counts[2] == 0);
    assert(thr[0].work_restart == false);
    assert(thr[1].work_restart == true);
    assert(thr[2].work_restart == false);
    assert(__atomic_load_n(&p1.pool_work_update, __ATOMIC_ACQUIRE) == false);

    /* 4b. A newer notify arriving while restart_thread() is mid-flight MUST survive
     *     restart_thread exit (cleared on entry via atomic exchange, never on exit). */
    pthread_mutex_lock(&restart_done_lock);
    expected_restarts = restart_done_count + 1;
    pthread_mutex_unlock(&restart_done_lock);
    __atomic_store_n(&p1.pool_work_update, true, __ATOMIC_RELEASE);
    mock_flush_rearm_pool = &p1;
    restart_threads_for_pool(&p1);
    pthread_mutex_lock(&restart_done_lock);
    while (restart_done_count < expected_restarts)
        pthread_cond_wait(&restart_done_cond, &restart_done_lock);
    pthread_mutex_unlock(&restart_done_lock);
    mock_flush_rearm_pool = NULL;
    assert(__atomic_load_n(&p1.pool_work_update, __ATOMIC_ACQUIRE) == true);
    __atomic_store_n(&p1.pool_work_update, false, __ATOMIC_RELEASE);

    /* 5. signal_work_update() marks work_update ONLY on boards whose effective pool updated,
     * and preserves / re-arms a flag set on another pool without clearing unrelated state. */
    thr[0].work_update = thr[1].work_update = thr[2].work_update = false;
    p0.pool_work_update = false;
    p1.pool_work_update = false;
    p2.pool_work_update = true;
    opt_work_update = false;
    signal_work_update();
    assert(thr[0].work_update == false);
    assert(thr[1].work_update == false);
    assert(thr[2].work_update == true);
    assert(p2.pool_work_update == false);
    assert(opt_work_update == false);

    /* Calling signal_work_update() with two pools flagged wakes both and leaves opt_work_update clean */
    thr[0].work_update = thr[1].work_update = thr[2].work_update = false;
    p0.pool_work_update = true;
    p2.pool_work_update = true;
    signal_work_update();
    assert(thr[0].work_update == true);
    assert(thr[1].work_update == false);
    assert(thr[2].work_update == true);
    assert(p0.pool_work_update == false && p2.pool_work_update == false);

    baikalu_drv.flush_work = saved_flush;
    mining_thr = NULL;
    mining_threads = 0;
    devices = NULL;
    total_devices = 0;
    pools = NULL;
    total_pools = 0;
    puts("PASS baikalu get_work non-blocking + scoped restart/signal_work_update isolation");
}

/* Production api.c ascdisable/ascenable bridge (test-bkb-api-deven-bridge.c). */
extern void test_api_bridge_init(void);
extern void test_api_bridge_cleanup(void);
extern void test_api_call_ascdisable(const char *param);
extern void test_api_call_ascenable(const char *param);

struct deven_race_ctx {
    struct pool *p0;
    struct thr_info *hash_thr;
    int stop;
    int fail_after;
    int scan_iters;
    int re_enables;
};

static struct deven_race_ctx *active_handoff_ctx = NULL;

static int64_t mock_handoff_scanwork(struct thr_info *thr)
{
    struct deven_race_ctx *ctx = active_handoff_ctx;
    int it = __atomic_add_fetch(&ctx->scan_iters, 1, __ATOMIC_RELAXED);
    int fail_at = __atomic_load_n(&ctx->fail_after, __ATOMIC_ACQUIRE);
    if (fail_at > 0 && it >= fail_at)
        return -1;
    if (__atomic_load_n(&ctx->stop, __ATOMIC_ACQUIRE)) {
        thr->cgpu->shutdown = true;
        return 0;
    }
    return 1000;
}

static void mock_handoff_thread_enable(struct thr_info *thr)
{
    (void)thr;
    if (active_handoff_ctx)
        __atomic_add_fetch(&active_handoff_ctx->re_enables, 1, __ATOMIC_RELAXED);
}

static void mock_handoff_update_work(struct cgpu_info *cgpu)
{
    (void)cgpu;
}

static void *deven_hash_worker(void *arg)
{
    struct thr_info *thr = (struct thr_info *)arg;
    hash_driver_work(thr);
    return NULL;
}

static void *deven_demand_reader(void *arg)
{
    struct deven_race_ctx *ctx = (struct deven_race_ctx *)arg;
    while (!__atomic_load_n(&ctx->stop, __ATOMIC_ACQUIRE)) {
        (void)routed_pool_demand(ctx->p0);
        (void)total_routed_pool_demand();
        (void)pool_is_baikal_pinned(ctx->p0);
    }
    return NULL;
}

static void test_concurrent_deven_routed_demand_tsan(void)
{
    struct pool p0;
    struct pool *pool_arr[1] = { &p0 };
    struct cgpu_info cg[2];
    struct cgpu_info *dev_arr[2];
    struct thr_info thr[2];
    struct thr_info *thr_arr[2];
    struct thr_info *cg_thr_ptrs[2][1];
    struct deven_race_ctx ctx;
    pthread_t reader, hasher;
    int64_t (*saved_scanwork)(struct thr_info *);
    void (*saved_thread_enable)(struct thr_info *);
    void (*saved_update_work)(struct cgpu_info *);
    int i;

    test_api_bridge_init();
    init_test_pool(&p0, "blake256r8");
    p0.pool_no = 0;
    p0.state = POOL_ENABLED;
    p0.idle = false;
    pools = pool_arr;
    total_pools = 1;

    memset(cg, 0, sizeof(cg));
    memset(thr, 0, sizeof(thr));
    for (i = 0; i < 2; i++) {
        cg[i].drv = &baikalu_drv;
        cg[i].sgminer_id = i;
        cg[i].device_id = i;
        cg[i].miner_id = i;
        cg[i].threads = 1;
        cg[i].status = LIFE_WELL;
        cgpu_deven_store(&cg[i], DEV_ENABLED);
        cg[i].primary_pool_no = 0;
        cg[i].effective_pool_no = 0;
        cg[i].failover_pool_no = BAIKAL_POOL_UNSET;
        dev_arr[i] = &cg[i];

        thr[i].id = i;
        thr[i].cgpu = &cg[i];
        cgsem_init(&thr[i].sem);
        cg_thr_ptrs[i][0] = &thr[i];
        cg[i].thr = cg_thr_ptrs[i];
        thr_arr[i] = &thr[i];
    }
    devices = dev_arr;
    total_devices = 2;
    mining_thr = thr_arr;
    mining_threads = 2;

    saved_scanwork = baikalu_drv.scanwork;
    saved_thread_enable = baikalu_drv.thread_enable;
    saved_update_work = baikalu_drv.update_work;
    baikalu_drv.scanwork = mock_handoff_scanwork;
    baikalu_drv.thread_enable = mock_handoff_thread_enable;
    baikalu_drv.update_work = mock_handoff_update_work;

    /* Phase A: production api.c ascdisable/ascenable racing production sgminer.c
     * hash_driver_work() + routed_pool_demand() + total_routed_pool_demand(). */
    memset(&ctx, 0, sizeof(ctx));
    ctx.p0 = &p0;
    ctx.hash_thr = &thr[0];
    active_handoff_ctx = &ctx;

    assert(pthread_create(&reader, NULL, deven_demand_reader, &ctx) == 0);
    assert(pthread_create(&hasher, NULL, deven_hash_worker, &thr[0]) == 0);

    for (i = 0; i < 400; i++) {
        test_api_call_ascdisable("0");
        test_api_call_ascdisable("1");
        if ((i & 7) == 0)
            sched_yield();
        test_api_call_ascenable("0");
        test_api_call_ascenable("1");
    }
    __atomic_store_n(&ctx.stop, 1, __ATOMIC_RELEASE);
    /* Ensure hash_driver_work wakes cleanly if currently blocked in mt_disable. */
    test_api_call_ascenable("0");
    cgsem_post(&thr[0].sem);
    assert(pthread_join(hasher, NULL) == 0);
    assert(pthread_join(reader, NULL) == 0);
    assert(__atomic_load_n(&ctx.scan_iters, __ATOMIC_ACQUIRE) > 0);

    /* Phase B: hash_driver_work() scanwork==-1 failure store racing api.c ascenable(). */
    cg[0].shutdown = false;
    cgpu_deven_store(&cg[0], DEV_ENABLED);
    cgsem_reset(&thr[0].sem);
    __atomic_store_n(&ctx.stop, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&ctx.scan_iters, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&ctx.fail_after, 4, __ATOMIC_RELEASE);

    assert(pthread_create(&hasher, NULL, deven_hash_worker, &thr[0]) == 0);
    for (i = 0; i < 64; i++) {
        test_api_call_ascenable("0");
        sched_yield();
    }
    assert(pthread_join(hasher, NULL) == 0);
    assert(cg[0].shutdown == true);
    /* Re-disable cleanly via production API after concurrent race completes. */
    test_api_call_ascdisable("0");
    assert(cgpu_deven_load(&cg[0]) == DEV_DISABLED);

    active_handoff_ctx = NULL;
    baikalu_drv.scanwork = saved_scanwork;
    baikalu_drv.thread_enable = saved_thread_enable;
    baikalu_drv.update_work = saved_update_work;
    for (i = 0; i < 2; i++)
        cgsem_destroy(&thr[i].sem);
    test_api_bridge_cleanup();

    mining_thr = NULL;
    mining_threads = 0;
    devices = NULL;
    total_devices = 0;
    pools = NULL;
    total_pools = 0;
    puts("PASS production api.c ascdisable/ascenable vs hash_driver_work + routed_pool_demand (TSan-safe)");
}

int main(void)
{
    mutex_init(&hash_lock);
    mutex_init(&console_lock);
    cglock_init(&control_lock);
    mutex_init(&stats_lock);
    mutex_init(&sharelog_lock);
    cglock_init(&ch_lock);
    mutex_init(&sshare_lock);
    rwlock_init(&blk_lock);
    rwlock_init(&netacc_lock);
    rwlock_init(&mining_thr_lock);
    rwlock_init(&devices_lock);
    mutex_init(&algo_switch_lock);
    mutex_init(&lp_lock);
    assert(pthread_cond_init(&lp_cond, NULL) == 0);
    mutex_init(&restart_lock);
    assert(pthread_cond_init(&restart_cond, NULL) == 0);
    mutex_init(&algo_switch_wait_lock);
    assert(pthread_cond_init(&algo_switch_wait_cond, NULL) == 0);
    assert(pthread_cond_init(&gws_cond, NULL) == 0);
    mutex_init(&test_stgd_mutex);
    stgd_lock = &test_stgd_mutex;
    init_test_pool(&test_current_pool, "pascal");
    currentpool = &test_current_pool;
    opt_morenotices = false;

    test_get_work_blockdiff_all_algos();
    test_work_time_offsets();
    test_pascal_test_work_current();
    test_multi_algo_per_pool_block_and_diff_isolation();
    test_gen_stratum_work_decred_and_pascal_and_decred_diff1();
    test_lbry_parse_notify_no_trie_leak_and_bad_hex_unlock();
    test_baikalu_get_work_nonblocking_and_scoped_flushes();
    test_concurrent_deven_routed_demand_tsan();
    puts("All BK-B single-algo & multi-algo sgminer core regressions: PASS");
    return 0;
}
