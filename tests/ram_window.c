/* Exercise passive RAM admission with synthetic devices only. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <sys/types.h>

#include "ufs_fixture.h"

struct mtk_ccci {
    struct device *dev;
    struct { void *md_lp; } sleep;
    bool hif_on, md_domain_held, lk_modem_gone, md_domain;
    int state, topckgen, fsm_lock;
};
struct device_attribute { int unused; };
static struct device radio;
static struct mtk_ccci modem;
static int oob, ack, pid, power_ctrl, devlock, attempts;
static bool fault, late;

#define MTK_CCCI_FSM_LK_OWNED 1
#define dev_get_drvdata(dev) (&modem)
#define task_pid_nr(task) pid
#define device_may_wakeup(dev) 1
#define device_out_band_wakeup(dev) oob
#define device_trylock(dev) acquire(&devlock)
#define device_unlock(dev) release(&devlock)
#define mtk_ccci_md_pwr_ack(md) ack
#define mtk_ccci_rt_enabled() 0
#define sysfs_streq(x, y) (strcmp(x, y) == 0)
#define sysfs_emit(buf, ...) snprintf(buf, 128, __VA_ARGS__)
#define DEVICE_ATTR(name, mode, show, store) \
    ssize_t (*read_##name)(struct device *, struct device_attribute *, \
                           char *) = show
#define __iomem
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, y) ((x) = (y))
#define upper_32_bits(x) ((u32)((x) >> 32))
#define lower_32_bits(x) ((u32)(x))
typedef uint32_t u32;
typedef unsigned long long u64;
static u64 record[64];
static int reads, tear;
static bool blocked;

static u64 readq(void *ptr)
{
    size_t offset = (unsigned char *)ptr - (unsigned char *)record;

    assert(offset == 0 || offset == 0x28 || offset == 0x38 || offset == 0x1f8);
    return record[offset / 8] ^ (++reads == tear);
}

/* TINUX_HOST_BODY */

static bool tinux_md_quiet(struct device *dev, bool frozen)
{
    return dev == &radio && !fault && dev->disabled == frozen;
}

static int tinux_frozen_window(struct device *dev, int (*verify)(void *),
                               void *data)
{
    int ret;

    assert(devlock && modem.fsm_lock && !disk.disabled && !dev->disabled);
    if (fault)
        return -EBUSY;
    dev->disabled = 1;
    ret = verify(data);
    dev->disabled = 0;
    return ret;
}

static int tinux_ufs_idle_window(int (*action)(void *), void *data)
{
    assert(devlock && modem.fsm_lock && radio.disabled == modem.md_domain);
    attempts++;
    if (late)
        fault = true;
    return tinux_guard(&hba, action, data);
}

int tinux_md_frozen(struct device *dev)
{
    assert(dev == &radio && disk.disabled && scsi.tag_set && radio.disabled);
    return blocked ? -EIO : 0;
}

/* TINUX_MODEM_BODY */

static void reset(void)
{
    disk = radio = (struct device){ .suspended = 1 };
    scsi = (struct Scsi_Host){0};
    hba = (struct ufs_hba){ .dev = &disk, .host = &scsi, .ufshcd_state = 1 };
    modem = (struct mtk_ccci){
        .dev = &radio, .md_domain = true, .state = 1, .topckgen = 1,
    };
    variant = (struct ufs_mtk_host){ .tinux_h8_ack = 1 };
    ack = h8 = pid = 1;
    oob = power_ctrl = attempts = resume_pending = 0;
    tinux_verified = tinux_attempted = false;
    fault = late = blocked = false;
    reads = tear = 0;
    tinux_lp = (struct tinux_lp_pair){0};
}

static int run(const char *mode)
{
    int ret = tinux_window_store(&radio, NULL, mode, strlen(mode));

    assert(!disk.disabled && !scsi.tag_set && !modem.fsm_lock);
    assert(!scsi.scan_mutex && !radio.disabled && !devlock);
    assert(!radio.power.usage_count);
    return ret;
}

#define DENY(change) do { \
    reset(); change; assert(run("attach") < 0 && !tinux_verified); \
} while (0)

static void counters(u64 seq, u64 ticks, u64 usec)
{
    record[0] = (seq << 32) | 0x536c702e;
    record[63] = (0x536c702eULL << 32) | seq;
    record[5] = ticks;
    record[7] = usec;
}

static void start_pair(void)
{
    reset();
    modem.sleep.md_lp = record;
    counters(42, 500, 100);
    assert(run("attach") == 6);
}

static void finish_pair(const char *expected)
{
    char buf[128];

    tinux_md_noirq(&modem, true);
    assert(read_tinux_lp(&radio, NULL, buf) == (ssize_t)strlen(expected));
    assert(!strcmp(buf, expected));
}

static void test_pair(void)
{
    char buf[128];
    struct mtk_ccci other = {0};

    start_pair();
    tinux_md_noirq(&other, false);
    assert(!reads && read_tinux_lp(&radio, NULL, buf) == -EIO);
    tinux_md_noirq(&modem, false);
    counters(43, 33268, 1000100);
    finish_pair("updated ticks=32768 md_us=1000000\n");
    assert(reads == 24);
    pid = 2;
    assert(read_tinux_lp(&radio, NULL, buf) == -EPERM);
    pid = 1;
    tinux_md_noirq(&modem, false);
    assert(read_tinux_lp(&radio, NULL, buf) == -EIO);
    for (int i = 1; i <= 24; i++) {
        start_pair();
        tear = i;
        tinux_md_noirq(&modem, false);
        finish_pair(i <= 12 ? "invalid before=changing after=ok\n" :
                              "invalid before=ok after=changing\n");
    }
    start_pair();
    modem.sleep.md_lp = NULL;
    tinux_md_noirq(&modem, false);
    finish_pair("unmapped\n");
    assert(!reads);
    start_pair();
    record[0] = record[63] = 0;
    tinux_md_noirq(&modem, false);
    assert(reads == 4);
    counters(43, 33268, 1000100);
    finish_pair("invalid before=blank after=ok\n");
    assert(reads == 16);
    start_pair();
    record[0] ^= 1;
    tinux_md_noirq(&modem, false);
    counters(42, 500, 100);
    record[63] ^= 1;
    finish_pair("invalid before=guard after=sequence\n");
    assert(reads == 8);
    start_pair();
    record[63] ^= 1ULL << 32;
    tinux_md_noirq(&modem, false);
    finish_pair("invalid before=guard after=guard\n");
    start_pair();
    tinux_md_noirq(&modem, false);
    record[0] = record[63] = 0;
    finish_pair("invalid before=ok after=blank\n");
    start_pair();
    modem.sleep.md_lp = NULL;
    tinux_md_noirq(&modem, false);
    modem.sleep.md_lp = record;
    finish_pair("invalid before=unmapped after=ok\n");
    start_pair();
    tinux_md_noirq(&modem, false);
    modem.sleep.md_lp = NULL;
    finish_pair("invalid before=ok after=unmapped\n");
    start_pair();
    tinux_md_noirq(&modem, false);
    modem.sleep.md_lp = &record[1];
    tinux_md_noirq(&modem, true);
    assert(reads == 12 && read_tinux_lp(&radio, NULL, buf) == -EIO);
    start_pair();
    tinux_md_noirq(&modem, false);
    finish_pair("unchanged\n");
    start_pair();
    tinux_md_noirq(&modem, false);
    counters(43, 499, 101);
    finish_pair("inconsistent\n");
    start_pair();
    tinux_md_noirq(&modem, false);
    counters(42, 501, 101);
    finish_pair("inconsistent\n");
    start_pair();
    tinux_md_noirq(&modem, false);
    counters(43, 501, 25000101);
    finish_pair("out-of-window\n");
    start_pair();
    modem.hif_on = true;
    tinux_md_noirq(&modem, false);
    assert(!reads && read_tinux_lp(&radio, NULL, buf) == -EIO);
}

int main(void)
{
    char result[128];

    test_pair();
    DENY(blocked = true);

    DENY(pid = 2);
    DENY(modem.md_domain = false);
    DENY(modem.hif_on = true);
    DENY(modem.md_domain_held = true);
    DENY(modem.lk_modem_gone = true);
    DENY(power_ctrl = 1);
    DENY(ack = -1);
    DENY(oob = 1);
    DENY(ack = 0);
    DENY(disk.suspended = 0);
    DENY(disk.power.usage_count = 1);
    DENY(disk.power.child_count = 1);
    DENY(disk.power.runtime_error = 1);
    DENY(resume_pending = 1);
    DENY(hba.clk_scaling_lock = 1);
    DENY(hba.outstanding_tasks = 1);
    DENY(hba.outstanding_reqs = 1);
    DENY(variant.tinux_h8_ack = 0);
    DENY(variant.ref_clk_enabled = 1);
    DENY(h8 = 0);
    DENY(fault = true);
    assert(!attempts);
    DENY(late = true);
    assert(attempts == 1 && run("attach") < 0);
    reset();
    assert(run("off") < 0 && !attempts);
    reset();
    assert(run("guard") < 0 && !attempts);
    reset();
    modem.md_domain = false;
    assert(run("guard") == 5 && attempts == 1);
    tinux_md_noirq(&modem, false);
    assert(!reads && read_tinux_lp(&radio, NULL, result) == -EPERM);
    assert(run("guard") < 0 && attempts == 1);
    assert(tinux_window_show(&radio, NULL, result) == 3);
    reset();
    assert(tinux_window_show(&radio, NULL, result) < 0);
    assert(run("attach") == 6 && attempts == 1);
    assert(run("attach") < 0 && attempts == 1);
    assert(tinux_window_show(&radio, NULL, result) == 9);
    assert(!strcmp(result, "attached\n"));
    fault = true;
    assert(tinux_window_show(&radio, NULL, result) < 0);
    return 0;
}
