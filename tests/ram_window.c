/* Host fault injection. Run the real window and shutdown bodies on fake PM. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <string.h>
#include <sys/types.h>

struct device {
    struct {
        int usage_count, child_count, runtime_error;
    } power;
    int suspended, disabled;
};

struct Scsi_Host {
    int scan_mutex, tag_set;
};

struct ufs_mtk_host {
    int tinux_h8_ack, ref_clk_enabled;
};

struct ufs_hba {
    struct device *dev;
    struct Scsi_Host *host;
    int mcq_enabled, shutting_down, is_sys_suspended, pm_op_in_progress;
    int outstanding_tasks, outstanding_reqs, ufshcd_state, clk_scaling_lock;
};

struct mtk_ccci {
    struct device *dev;
    bool hif_on, md_domain_held, lk_modem_gone, md_domain;
    int state, topckgen, fsm_lock;
};

struct arm_smccc_res { int a0; };
struct device_attribute { int unused; };

static struct device disk, radio;
static struct Scsi_Host scsi;
static struct ufs_hba hba;
static struct ufs_mtk_host variant;
static struct mtk_ccci modem;
static int oob, ack, after_ack, clock_bits, calls, flight, gates, put_count;
static int resume_pending, during, busy, fail_get, fail_put, fail_brom;
static int fail_sip, fail_gate, stale, power_ctrl, pid, h8;

#define UFSHCD_STATE_OPERATIONAL 1
#define MTK_CCCI_FSM_LK_OWNED 1
#define MTK_CCCI_FSM_STOPPED 2
#define CCCI_SIP_MD_POWER_CONFIG 6
#define CCCI_SIP_PWR_CHECK_DONE 1
#define CCCI_SIP_MD_FLIGHT_MODE_SET 7
#define TOPCKGEN_MD1_CLK_MOD 0
#define TOPCKGEN_MD1_CLK_MASK 768
#define ufshcd_get_variant(h) (&variant)
#define atomic_read(p) (*(p))
#define ufshcd_is_ufs_dev_sleep(h) 1
#define ufshcd_is_link_hibern8(h) h8
#define ufs_mtk_is_rtff_mtcmos(h) 1
#define pm_runtime_status_suspended(d) ((d)->suspended)
#define pm_runtime_suspended(d) ((d)->suspended && !(d)->disabled)
#define dev_get_drvdata(dev) (&modem)
#define task_pid_nr(task) pid
#define device_may_wakeup(dev) 1
#define device_out_band_wakeup(dev) oob
#define mtk_ccci_md_pwr_ack(md) ack
#define mtk_ccci_rt_enabled() 0
#define WRITE_ONCE(dst, value) ((dst) = (value))
#define sysfs_streq(x, y) (strcmp(x, y) == 0)
#define sysfs_emit(buf, text) ((int)(strcpy(buf, text), strlen(text)))
#define regmap_read(reg, key, val) (*(val) = clock_bits, 0)
#define mdelay(ms) assert((ms) == 4 && !ack)
#define mutex_trylock(p) acquire(p)
#define down_write_trylock(p) acquire(p)
#define blk_mq_quiesce_tagset(p) assert(acquire(p))
#define blk_mq_unquiesce_tagset(p) release(p)
#define mutex_unlock(p) release(p)
#define up_write(p) release(p)

static int acquire(int *p)
{
    if (*p)
        return 0;
    *p = 1;
    return 1;
}

static void release(int *p)
{
    assert(*p);
    *p = 0;
}

static void pm_runtime_disable(struct device *dev)
{
    assert(dev == &disk && !disk.disabled);
    dev->disabled = 1;
    if (resume_pending)
        dev->suspended = 0;
}

static void pm_runtime_enable(struct device *dev)
{
    assert(dev == &disk && disk.disabled);
    dev->disabled = 0;
}

static void guarded(void)
{
    assert(disk.disabled && disk.suspended);
    assert(scsi.scan_mutex && scsi.tag_set && hba.clk_scaling_lock);
    assert(modem.fsm_lock);
}

static int pm_runtime_resume_and_get(struct device *dev)
{
    guarded();
    assert(dev == &radio && ack == 1 && !dev->power.usage_count);
    calls++;
    if (fail_get)
        return -EIO;
    dev->power.usage_count++;
    dev->suspended = 0;
    return 0;
}

static int pm_runtime_put_sync_suspend(struct device *dev)
{
    guarded();
    assert(dev == &radio && dev->power.usage_count == 1);
    put_count++;
    dev->power.usage_count--;
    ack = after_ack;
    dev->suspended = !fail_put;
    if (during)
        hba.outstanding_tasks++;
    return fail_put ? -EIO : 0;
}

static void mtk_ccci_sip(struct mtk_ccci *md, int cmd, int val, int arg,
                         struct arm_smccc_res *res)
{
    guarded();
    assert(md == &modem && !arg && val == 1);
    if (cmd == CCCI_SIP_MD_POWER_CONFIG) {
        res->a0 = fail_brom;
    } else {
        assert(!ack && cmd == CCCI_SIP_MD_FLIGHT_MODE_SET);
        flight++;
        res->a0 = fail_sip;
    }
}

static int mtk_ccci_topckgen_md_clk(struct mtk_ccci *md, bool on)
{
    guarded();
    assert(md == &modem && !on && !ack && flight == 1);
    gates++;
    if (!stale)
        clock_bits = TOPCKGEN_MD1_CLK_MASK;
    return fail_gate;
}

/* TINUX_HOST_BODY */

int tinux_ufs_idle_window(int (*action)(void *), void *data)
{
    return tinux_guard(&hba, action, data);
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
    oob = tinux_verified = 0;
    after_ack = clock_bits = calls = flight = gates = put_count = 0;
    resume_pending = during = busy = fail_get = fail_put = fail_brom = 0;
    fail_sip = fail_gate = stale = power_ctrl = tinux_attempted = 0;
}

static int run(const char *mode)
{
    int ret = tinux_window_store(&radio, NULL, mode, strlen(mode));

    assert(!disk.disabled && !scsi.tag_set && !modem.fsm_lock);
    assert(!scsi.scan_mutex && hba.clk_scaling_lock == busy);
    assert(!radio.power.usage_count && put_count == calls - (fail_get && calls));
    return ret;
}

#define DENY(change) do { \
    reset(); change; assert(run("off") < 0 && !calls && !gates); \
} while (0)

int main(void)
{
    char result[16];

    DENY(pid = 2);
    DENY(modem.md_domain = false);
    DENY(modem.hif_on = true);
    DENY(modem.md_domain_held = true);
    DENY(power_ctrl = 1);
    DENY(ack = -1);
    DENY(oob = 1);
    DENY(ack = 0);
    DENY(disk.suspended = 0);
    DENY(disk.power.usage_count = 1);
    DENY(disk.power.child_count = 1);
    DENY(disk.power.runtime_error = 1);
    DENY(resume_pending = 1);
    DENY(hba.clk_scaling_lock = busy = 1);
    DENY(hba.outstanding_tasks = 1);
    DENY(hba.outstanding_reqs = 1);
    DENY(variant.tinux_h8_ack = 0);
    DENY(variant.ref_clk_enabled = 1);
    DENY(h8 = 0);
    DENY(fail_brom = 1);
    reset();
    modem.md_domain = false;
    assert(run("guard") == 5 && !calls && !flight && !gates);
    assert(run("guard") < 0);
    assert(tinux_window_show(&radio, NULL, result) == 3);
    reset();
    fail_get = 1;
    assert(run("off") < 0 && !put_count && !flight);
    reset();
    fail_put = 1;
    assert(run("off") < 0 && !flight && !gates);
    assert(tinux_window_show(&radio, NULL, result) < 0);
    for (int i = -1; i <= 1; i += 2) {
        reset();
        after_ack = i;
        assert(run("off") < 0 && !flight && !gates);
    }
    reset();
    fail_sip = 1;
    assert(run("off") < 0 && !gates);
    reset();
    fail_gate = 1;
    assert(run("off") < 0);
    reset();
    stale = 1;
    assert(run("off") < 0);
    reset();
    during = 1;
    assert(run("off") < 0);
    reset();
    assert(run("off") == 3 && gates == 1 && calls == 1);
    assert(tinux_window_show(&radio, NULL, result) == 4);
    assert(strcmp(result, "off\n") == 0);
    assert(run("off") < 0 && calls == 1);
    ack = 1;
    assert(tinux_window_show(&radio, NULL, result) < 0);
    return 0;
}
