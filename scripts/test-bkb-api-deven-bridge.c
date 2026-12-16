/* Production api.c bridge for ASan/UBSan and ThreadSanitizer testing of
 * real ascdisable() / ascenable() racing real hash_driver_work() and
 * routed_pool_demand() in sgminer.c.
 */
#define api sgminer_api_unused
#include "api.c"
#undef api

int total_profiles = 0;

static struct io_data *test_api_io = NULL;

void test_api_bridge_init(void)
{
    if (!test_api_io)
        test_api_io = _io_new(4096, false);
}

void test_api_bridge_cleanup(void)
{
    io_free();
    test_api_io = NULL;
}

void test_api_call_ascdisable(const char *param)
{
    char buf[32];
    strncpy(buf, param ? param : "", sizeof(buf) - 1);
    buf[sizeof(buf) - 1] = '\0';
    io_reinit(test_api_io);
    ascdisable(test_api_io, 0, buf, false, 'W');
}

void test_api_call_ascenable(const char *param)
{
    char buf[32];
    strncpy(buf, param ? param : "", sizeof(buf) - 1);
    buf[sizeof(buf) - 1] = '\0';
    io_reinit(test_api_io);
    ascenable(test_api_io, 0, buf, false, 'W');
}
