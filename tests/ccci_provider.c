// SPDX-License-Identifier: GPL-2.0-only
/* Diskless KUnit only. No registers, modem, storage or hardware clocks. */
#include <kunit/test.h>
#include <linux/arm-smccc.h>
#include <linux/completion.h>
#include <linux/platform_device.h>
#include <linux/pm_domain.h>
#include <linux/pm_runtime.h>
#include <linux/workqueue.h>
#include "../../drivers/pmdomain/mediatek/mt6878-pm-domains.h"
#include "ccci_owner.h"

#if !IS_ENABLED(CONFIG_KUNIT) || !IS_ENABLED(CONFIG_PM_GENERIC_DOMAINS) || \
    IS_ENABLED(CONFIG_ARCH_MEDIATEK) || IS_ENABLED(CONFIG_MTK_CCCI) || \
    IS_ENABLED(CONFIG_SCSI_UFSHCD)
#error "use only in the isolated test kernel"
#endif

struct scpsys {
    struct regmap *base;
    u8 bus_prot_index[BUS_PROT_BLOCK_COUNT];
    struct regmap *bus_prot[BUS_PROT_BLOCK_COUNT];
};

struct scpsys_domain {
    struct generic_pm_domain genpd;
    const struct scpsys_domain_data *data;
    const struct scpsys_hwv_domain_data *hwv_data;
    struct scpsys *scpsys;
    bool powered;
    void *supply;
    unsigned int power_ons;
    /* Select the simulated basic and subsystem clock groups. */
    unsigned int num_clks, num_subsys_clks;
};

enum failure {
    NO_FAULT,
    SET_FIRST,
    SET_SECOND,
    SET_EMI,
    ACK_OFF,
    ACK_ON,
    CLEAR_EMI,
    CLEAR_SECOND,
    CLEAR_FIRST,
    ISO_SET_LOST,
    ISO_CLEAR_LOST,
    ISO_PARTIAL,
    ISO_READ_ERROR,
    PRIOR_STOP,
    EXTRA_HOLDER,
    FLIGHT_ERROR,
    GATE_ERROR,
    ENABLE_FIRST, ENABLE_SECOND, ENABLE_EMI, ENABLE_READ, BUS_ERROR,
};

enum read_fault {
    VALID, ACK_UNREADABLE, ACK_HIGH, EMI_UNREADABLE, EMI_INCOMPLETE,
    ENABLE_LATE, REQUEST_HIGH, ISO_UNREADABLE, ISO_INCOMPLETE, EMI_LATE_CHANGE,
};

struct mtk_ccci {
    struct regmap *scpsys;
    struct device *dev;
    bool md_domain_held;
    bool lk_modem_gone;
    unsigned int stop_count, firmware, gates;
    u32 clock_value;
    unsigned int before_put;
    struct stop_work *pending;
};

struct fixture {
    struct scpsys spm;
    struct scpsys_domain pd;
    struct kunit *test;
    enum failure fault, during_stop;
    enum read_fault read_fault, after_put;
    unsigned int off_calls;
    pid_t last_caller;
    unsigned int trace;
    u32 status[3], enable[3];
    unsigned int enable_samples;
    bool change_queue;
    bool requested;
    bool ack;
    unsigned int iso_errors;
    unsigned int emi_samples;
    u32 isolation;
    unsigned int commands;
    unsigned int iso_reads;
    int clocks[2];
    int supply;
    int last;
};

static struct fixture *bank(struct regmap *map)
{
    return (struct fixture *)map;
}

static int control(struct regmap *map, u32 reg, u32 mask, bool set)
{
    struct fixture *f = bank(map);
    const struct scpsys_domain_data *data = f->pd.data;

    if (reg == data->ext_buck_iso_offs) {
        KUNIT_EXPECT_EQ(f->test, mask, data->ext_buck_iso_mask);
        if (f->fault == (set ? ISO_SET_LOST : ISO_CLEAR_LOST)) {
            f->iso_errors++;
            return -EIO;
        }
        f->isolation = set ? mask : 0;
        if (f->fault == ISO_PARTIAL)
            f->isolation = mask & -mask;
        return 0;
    }
    KUNIT_EXPECT_EQ(f->test, reg, data->ctl_offs);
    if (mask == BIT(2)) {
        f->commands++;
        f->requested = set;
        if (f->fault != (set ? ACK_ON : ACK_OFF))
            f->ack = set;
    } else {
        KUNIT_EXPECT_EQ(f->test, mask, BIT(0));
    }
    return 0;
}

static int protection(struct regmap *map, u32 reg, u32 mask)
{
    struct fixture *f = bank(map);

    for (int i = 0; i < 3; i++) {
        const struct scpsys_bus_prot_data *b = &f->pd.data->bp_cfg[i];
        bool set = reg == b->bus_prot_set;

        if (!set && reg != b->bus_prot_clr)
            continue;
        KUNIT_EXPECT_EQ(f->test, mask, b->bus_prot_set_clr_mask);
        f->trace = f->trace * 10 + i + 1;
        /* Separate the sampled status from the commanded level. */
        f->enable[i] = set ? mask : 0;
        if (f->fault == ENABLE_FIRST + i)
            f->enable[i] ^= mask & -mask;
        if (set && f->fault == SET_FIRST + i) {
            if (i == 2)
                f->status[i] = b->bus_prot_sta_mask & -b->bus_prot_sta_mask;
        } else if (set || f->fault != CLEAR_FIRST - i) {
            f->status[i] = set ? b->bus_prot_sta_mask : 0;
        }
        /* Even a matching readback cannot clear a bus write failure. */
        return i == 1 && f->fault == BUS_ERROR ? -EIO : 0;
    }
    KUNIT_FAIL(f->test, "unknown protection write");
    return -EINVAL;
}

static u32 status_bits(struct regmap *map, u32 reg)
{
    struct fixture *f = bank(map);
    const struct scpsys_domain_data *data = f->pd.data;

    if (reg == data->pwr_sta_offs || reg == data->pwr_sta2nd_offs)
        return (f->ack ? data->sta_mask : 0) |
               (f->requested ? BIT(2) : 0);
    if (reg == data->ext_buck_iso_offs)
        return f->isolation;
    for (int i = 0; i < 3; i++)
        if (reg == data->bp_cfg[i].bus_prot_sta)
            return f->status[i];
    KUNIT_FAIL(f->test, "unknown status register");
    return 0;
}

/* Distinguish an isolation access error from a late verification fault. */
static int sample(struct regmap *map, u32 reg, u32 *out)
{
    struct fixture *f = bank(map);
    const struct scpsys_domain_data *data = f->pd.data;

    if ((reg == data->pwr_sta_offs && f->read_fault == ACK_UNREADABLE) ||
        (reg == data->bp_cfg[2].bus_prot_sta &&
         f->read_fault == EMI_UNREADABLE))
        return -EIO;
    if (reg == data->ext_buck_iso_offs) {
        f->iso_reads++;
        if (f->read_fault == ISO_UNREADABLE || f->fault == ISO_READ_ERROR)
            return -EIO;
    }
    for (int i = 0; i < 3; i++) {
        const struct scpsys_bus_prot_data *b = &data->bp_cfg[i];

        if (reg != b->bus_prot_sta - 12)
            continue;
        if (i == 2 && f->fault == ENABLE_READ)
            return -EIO;
        *out = f->enable[i] | BIT(31); /* unrelated requester */
        if (i == 2 && f->read_fault == ENABLE_LATE && ++f->enable_samples == 2)
            *out &= *out - 1;
        return 0;
    }
    *out = status_bits(map, reg);
    if (reg == data->ctl_offs && f->read_fault == REQUEST_HIGH)
        *out |= BIT(2);
    if (reg == data->ext_buck_iso_offs && f->read_fault == ISO_INCOMPLETE)
        *out &= *out - 1;
    if (reg == data->bp_cfg[2].bus_prot_sta &&
        f->read_fault == EMI_LATE_CHANGE && ++f->emi_samples == 2)
        *out &= *out - 1;
    if (reg == data->pwr_sta_offs && f->read_fault == ACK_HIGH)
        *out |= data->sta_mask;
    if (reg == data->bp_cfg[2].bus_prot_sta &&
        f->read_fault == EMI_INCOMPLETE)
        *out &= *out - 1;
    return 0;
}

/* Exercise each real predicate once at the synthetic timeout boundary. */
#define regmap_read(map, reg, out) sample(map, reg, out)
#define regmap_write(map, reg, val) protection(map, reg, val)
#define regmap_set_bits(map, reg, mask) control(map, reg, mask, true)
#define regmap_clear_bits(map, reg, mask) control(map, reg, mask, false)
#define regmap_read_poll_timeout(map, reg, val, cond, delay, limit) \
    ({ (val) = status_bits(map, reg); (cond) ? 0 : -ETIMEDOUT; })
#define readx_poll_timeout(op, pd, val, cond, delay, limit) \
    ({ (val) = op(pd); (cond) ? 0 : -ETIMEDOUT; })

/* Used only by the optional diskless variant. */
static int __maybe_unused
test_isolation(struct scpsys *spm, const struct scpsys_domain_data *data,
               bool set)
{
    struct regmap *map = spm->base;
    u32 offset = data->ext_buck_iso_offs;
    u32 mask = data->ext_buck_iso_mask;
    u32 value;
    int ret;

    if (data != &mt6878_scpsys_data.domains_data[MT6878_POWER_DOMAIN_MD])
        return -EINVAL;
    ret = set ? regmap_set_bits(map, offset, mask) :
                regmap_clear_bits(map, offset, mask);
    if (ret)
        return ret;
    ret = regmap_read(map, offset, &value);
    if (ret)
        return ret;
    return (value & mask) == (set ? mask : 0) ? 0 : -EIO;
}

/* No real suppliers, SRAM, MMIO, sleeps or non-modem callbacks. */
static int account(int *refs, int delta)
{
    *refs += delta;
    return 0;
}
static unsigned int disp_on;
#define DISP_ON_SUBSYS_CG 0
#define DISP_ON_PROBE 0
#define DISP_ON_DISP_VA 0
#define model(pd) bank((pd)->scpsys->base)
#define scpsys_regulator_enable(...) account(&model(pd)->supply, 1)
#define scpsys_regulator_disable(...) account(&model(pd)->supply, -1)
#define scpsys_rail_iso_release(...) ((void)0)
#define scpsys_rail_iso_mask(...) 0
#define scpsys_clks_on(pd, sub) account(&model(pd)->clocks[sub], 1)
#define scpsys_sram_enable(...) 0
static int scpsys_sram_disable(struct scpsys_domain *pd)
{
    return 0;
}
#define scpsys_ctl_pwrseq_on(...) (-EINVAL)
#define scpsys_ctl_pwrseq_off(...) KUNIT_FAIL(bank(pd->scpsys->base)->test, "non-MD")
#define scpsys_open_subsys_cg(...) ((void)0)
#define scpsys_disp_probe(pd, n, text) ((void)(n))
#define scpsys_disp_va(...) ((void)0)
#define scpsys_disp_off_failed(...) ((void)0)
#define scpsys_mminfra_powered_on(...) ((void)0)
#define clk_bulk_disable_unprepare(n, unused) account(&model(pd)->clocks[n], -1)
#define clk_bulk_prepare_enable(n, unused) account(&model(pd)->clocks[n], 1)
#undef dev_err
#undef dev_dbg
#define dev_err(...) ((void)0)
#define dev_dbg(...) ((void)0)

/* TINUX_PROVIDER */

static int observed_off(struct generic_pm_domain *pd)
{
    struct fixture *f = container_of(pd, struct fixture, pd.genpd);

    if (f->during_stop != NO_FAULT)
        f->fault = f->during_stop;
    f->last = scpsys_power_off(pd);
    f->last_caller = task_pid_nr(current);
    f->off_calls++;
    f->read_fault = f->after_put;
    return f->last;
}

static int observed_on(struct generic_pm_domain *pd)
{
    struct fixture *f = container_of(pd, struct fixture, pd.genpd);

    f->last = scpsys_power_on(pd);
    return f->last;
}

/* TINUX_MD_FIELDS */

static bool confirmed(struct fixture *f, bool on)
{
    struct mtk_ccci md = { .scpsys = f->spm.base };

    return !f->last && mtk_ccci_md_pwr_ack(&md) == on &&
           tinux_md_confirm(&f->pd, on);
}

/*
 * Diskless experiment. The owner retains the operation and the device
 * through flush_work(). A worker may claim the final steps only once.
 * The completions are test barriers, never held inside the provider.
 */
enum stop_phase { STOP_WAIT, STOP_CANCEL, STOP_COMMIT, STOP_FAILED };

struct stop_work {
    struct work_struct work;
    struct completion paused, resume;
    atomic_t phase;
    struct mtk_ccci md;
    uint64_t epoch;
    bool late, timed_out;
    int result;
};

static bool pause_stop(struct stop_work *op)
{
    complete(&op->paused);
    op->timed_out = !wait_for_completion_timeout(&op->resume,
                                                msecs_to_jiffies(2000));
    return !op->timed_out;
}

static bool claim_stop(struct stop_work *op, bool valid)
{
    if (!op)
        return valid;
    if (!op->late && !pause_stop(op))
        valid = false;
    if (atomic_cmpxchg(&op->phase, STOP_WAIT,
                       valid ? STOP_COMMIT : STOP_FAILED) != STOP_WAIT)
        return false;
    if (op->late)
        pause_stop(op);
    return valid;
}

/* One consumer and a synchronous put on the same task. */
static int __maybe_unused test_put(struct mtk_ccci *md)
{
    struct fixture *f = bank(md->scpsys);

    md->before_put = f->off_calls;
    return pm_runtime_put_sync(md->dev);
}

static bool test_still_off(struct mtk_ccci *md)
{
    struct fixture *f = bank(md->scpsys);

    return md->before_put != UINT_MAX && f->off_calls == md->before_put + 1 &&
           f->last_caller == task_pid_nr(current) &&
           pm_runtime_suspended(md->dev) &&
           !atomic_read(&md->dev->power.usage_count) && confirmed(f, false);
}

static bool __maybe_unused test_off_complete(struct mtk_ccci *md)
{
    return claim_stop(md->pending, test_still_off(md));
}

/* Pin the real consumer code. Model only its external side effects. */
#undef dev_info
#undef dev_warn
#undef mdelay
#define dev_info(...) ((void)0)
#define dev_warn(...) ((void)0)
#define mdelay(ms) ((void)0)
static void mtk_ccci_wdt_irq_stop(struct mtk_ccci *md)
{
    md->stop_count++;
    if (bank(md->scpsys)->during_stop == EXTRA_HOLDER)
        pm_runtime_get_noresume(md->dev);
}

#define mtk_ccci_sip(md, op, a, b, res) \
    do {                                                        \
        (md)->firmware++;                                       \
        (res)->a0 = bank((md)->scpsys)->during_stop == FLIGHT_ERROR; \
    } while (0)

static int test_clock_update(struct mtk_ccci *md, u32 reg, u32 mask, u32 value)
{
    md->gates++;
    if (reg != TOPCKGEN_MD1_CLK_MOD || mask != TOPCKGEN_MD1_CLK_MASK ||
        bank(md->scpsys)->during_stop == GATE_ERROR)
        return -EIO;
    md->clock_value = (md->clock_value & ~mask) | (value & mask);
    return 0;
}

/* TINUX_CCCI_CLOCK */

/* TINUX_CCCI_STOP */

static void consumer(struct kunit *test, struct fixture *f,
                     struct device *dev, enum failure fault,
                     enum read_fault after_put)
{
    struct mtk_ccci md = { .dev = dev, .scpsys = f->spm.base };
    struct owner o = { .closed = true, .off = true };
    bool held = fault == EXTRA_HOLDER;
    bool prior = held || fault == PRIOR_STOP;
    bool clean = (fault == NO_FAULT || fault == PRIOR_STOP) &&
                 after_put == VALID;
    bool rejected = CHECK_ISO && !clean;
    bool final = fault == FLIGHT_ERROR || fault == GATE_ERROR;
    bool lost_get = CHECK_ISO && fault == ISO_CLEAR_LOST;
    bool ack_high = held || fault == SET_EMI || fault == ACK_OFF;
    bool accepted = !rejected && !ack_high;
    int ret;

    KUNIT_ASSERT_TRUE(test, open_epoch(&o));
    KUNIT_ASSERT_EQ(test, finish(&o, admit(&o, o.epoch, HOLD), OK),
                    COMPLETE);
    close_epoch(&o, o.epoch, false);
    if (prior) {
        /* Finish an earlier clean cycle. Do not reset the provider record. */
        KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
        KUNIT_ASSERT_EQ(test, pm_runtime_put_sync(dev), 0);
        KUNIT_ASSERT_TRUE(test, confirmed(f, false));
        KUNIT_ASSERT_EQ(test, f->off_calls, 1);
        KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
        KUNIT_ASSERT_TRUE(test, confirmed(f, true));
        md.md_domain_held = true;
    }
    /* Incomplete isolation on shutdown must not affect the earlier get. */
    if (fault == ISO_CLEAR_LOST)
        f->fault = fault;
    else
        f->during_stop = fault;
    f->after_put = after_put;
    ret = mtk_ccci_power_off(&md);
    KUNIT_EXPECT_EQ(test, ret == 0, accepted);
    KUNIT_EXPECT_EQ(test, md.lk_modem_gone, accepted);
    KUNIT_EXPECT_FALSE(test, md.md_domain_held);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), (int)held);
    KUNIT_EXPECT_EQ(test, f->off_calls, (int)prior + !(lost_get || held));
    KUNIT_EXPECT_EQ(test, md.stop_count, lost_get ? 0 : 1);
    if (CHECK_ISO && prior)
        KUNIT_EXPECT_EQ(test, md.before_put, 1);
    if (held) {
        KUNIT_EXPECT_TRUE(test, f->pd.powered && f->ack);
        /* Drop only the synthetic bystander's reference. Never put twice. */
        pm_runtime_put_noidle(dev);
    }
    KUNIT_EXPECT_EQ(test, md.firmware, !rejected || final);
    KUNIT_EXPECT_EQ(test, md.gates, !rejected || fault == GATE_ERROR);
    if (!CHECK_ISO)
        return;
    close_epoch(&o, o.epoch, ret == 0);
    KUNIT_EXPECT_EQ(test, o.puts, clean ? 1 : 0);
    KUNIT_EXPECT_EQ(test, o.thaws, clean ? 1 : 0);
    KUNIT_EXPECT_EQ(test, o.blocked, !clean);
    KUNIT_EXPECT_EQ(test, open_epoch(&o), clean);
}

static void transition(struct kunit *test, struct fixture *f,
                       struct device *dev, enum failure fault,
                       enum read_fault read_fault)
{
    struct owner o = { .closed = true, .off = true };
    bool failed_off = fault >= SET_FIRST && fault <= ACK_OFF;
    bool off;
    unsigned int protected = 0;
    int ret;

    KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
    KUNIT_EXPECT_EQ(test, f->trace, 321);
    KUNIT_EXPECT_TRUE(test, confirmed(f, true));
    KUNIT_EXPECT_TRUE(test, f->ack && f->pd.powered && !f->isolation);
    KUNIT_EXPECT_TRUE(test, open_epoch(&o));
    KUNIT_EXPECT_EQ(test, finish(&o, admit(&o, o.epoch, HOLD), OK), COMPLETE);
    close_epoch(&o, o.epoch, false);
    f->fault = fault;
    f->trace = 0;
    f->last = -EINPROGRESS;
    ret = pm_runtime_put_sync(dev);
    KUNIT_EXPECT_EQ(test, ret, 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 0);
    KUNIT_EXPECT_TRUE(test, pm_runtime_suspended(dev));
    KUNIT_EXPECT_EQ(test, f->trace, fault == SET_FIRST ? 1 :
                    fault == SET_SECOND ? 12 : 123);
    KUNIT_EXPECT_EQ(test, f->last, failed_off ? -ETIMEDOUT : 0);
    KUNIT_EXPECT_EQ(test, f->pd.powered, failed_off);
    KUNIT_EXPECT_EQ(test, f->ack, failed_off);
    KUNIT_EXPECT_EQ(test, !!f->isolation, !failed_off || fault == ACK_OFF);
    for (int i = 0; i < 3; i++)
        if (f->status[i] == f->pd.data->bp_cfg[i].bus_prot_sta_mask)
            protected |= BIT(i);
    KUNIT_EXPECT_EQ(test, protected, fault == SET_FIRST ? 0 :
                    fault == SET_SECOND ? 1 : fault == SET_EMI ? 3 : 7);
    if (fault == SET_EMI)
        KUNIT_EXPECT_NE(test, f->status[2], 0);
    f->read_fault = read_fault;
    /* Consume exactly one verdict. A fresh read could mask a mismatch. */
    off = confirmed(f, false);
    close_epoch(&o, o.epoch, off);
    if (read_fault != VALID) {
        KUNIT_EXPECT_EQ(test, f->pd.genpd.status, GENPD_STATE_OFF);
        if (read_fault == ENABLE_LATE)
            KUNIT_EXPECT_EQ(test, f->enable_samples, 2);
        if (read_fault == EMI_LATE_CHANGE)
            KUNIT_EXPECT_EQ(test, f->emi_samples, 2);
        KUNIT_EXPECT_FALSE(test, off);
        KUNIT_EXPECT_TRUE(test, o.blocked && o.pm && o.scaled);
        KUNIT_EXPECT_EQ(test, o.puts, 0);
        KUNIT_EXPECT_EQ(test, o.thaws, 0);
        KUNIT_EXPECT_FALSE(test, open_epoch(&o));
        return;
    }
    KUNIT_EXPECT_EQ(test, off, !failed_off);
    KUNIT_EXPECT_EQ(test, o.puts, failed_off ? 0 : 1);
    KUNIT_EXPECT_EQ(test, o.thaws, failed_off ? 0 : 1);

    /* Deliberately attempt a second get ONLY in this diskless model. */
    f->trace = 0;
    f->last = -EINPROGRESS;
    ret = pm_runtime_resume_and_get(dev);
    if (ret >= 0)
        pm_runtime_put_noidle(dev);
    if (failed_off) {
        KUNIT_EXPECT_EQ(test, ret, 0);
        KUNIT_EXPECT_EQ(test, f->last, -EINPROGRESS);
        KUNIT_EXPECT_EQ(test, f->trace, 0);
        KUNIT_EXPECT_TRUE(test, o.blocked && o.pm && o.scaled);
        KUNIT_EXPECT_EQ(test, admit(&o, o.epoch, RELEASE), 0);
        KUNIT_EXPECT_FALSE(test, open_epoch(&o));
        return;
    }
    KUNIT_EXPECT_FALSE(test, f->isolation);
    KUNIT_EXPECT_EQ(test, f->ack, fault != ACK_ON);
    KUNIT_EXPECT_EQ(test, f->trace, fault == ACK_ON ? 0 :
                    fault == CLEAR_EMI ? 3 : fault == CLEAR_SECOND ? 32 : 321);
    KUNIT_EXPECT_EQ(test, f->pd.powered, fault == NO_FAULT);
    KUNIT_EXPECT_EQ(test, f->last, fault == NO_FAULT ? 0 : -ETIMEDOUT);
    KUNIT_EXPECT_EQ(test, f->pd.genpd.status, fault == NO_FAULT ?
                    GENPD_STATE_ON : GENPD_STATE_OFF);
    KUNIT_EXPECT_FALSE(test, confirmed(f, false));
    KUNIT_EXPECT_EQ(test, confirmed(f, true), fault == NO_FAULT);
    if (fault == NO_FAULT) {
        KUNIT_EXPECT_EQ(test, ret, 0);
        KUNIT_EXPECT_EQ(test, f->status[0] | f->status[1] | f->status[2], 0);
    } else {
        KUNIT_EXPECT_LT(test, ret, 0);
        KUNIT_EXPECT_NE(test, f->status[0], 0);
    }
}

/* Isolate the noirq pair. No real interrupt or suspend is involved. */
static void standby(struct kunit *test, struct fixture *f,
                    struct device *dev, enum failure fault, bool wake)
{
    const struct dev_pm_ops *ops = &dev->pm_domain->ops;
    bool stops = !wake && fault != SET_EMI;
    bool starts = stops && fault != CLEAR_EMI;

    KUNIT_ASSERT_NOT_NULL(test, ops->suspend_noirq);
    KUNIT_ASSERT_NOT_NULL(test, ops->resume_noirq);
    KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
    if (wake)
        device_set_wakeup_path(dev);
    f->fault = fault;
    f->trace = 0;
    f->last = -EINPROGRESS;
    KUNIT_EXPECT_EQ(test, ops->suspend_noirq(dev), 0);
    KUNIT_EXPECT_EQ(test, f->trace, wake ? 0 : 123);
    KUNIT_EXPECT_EQ(test, f->last, wake ? -EINPROGRESS :
                    stops ? 0 : -ETIMEDOUT);
    KUNIT_EXPECT_EQ(test, confirmed(f, false), stops);
    KUNIT_EXPECT_EQ(test, f->pd.genpd.status, stops ?
                    GENPD_STATE_OFF : GENPD_STATE_ON);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 1);

    f->trace = 0;
    f->last = -EINPROGRESS;
    KUNIT_EXPECT_EQ(test, ops->resume_noirq(dev), 0);
    KUNIT_EXPECT_EQ(test, f->trace, !stops ? 0 : starts ? 321 : 3);
    KUNIT_EXPECT_EQ(test, f->last, !stops ? -EINPROGRESS :
                    starts ? 0 : -ETIMEDOUT);
    /* In the failed release case the core and provider now disagree. */
    KUNIT_EXPECT_EQ(test, f->pd.genpd.status, GENPD_STATE_ON);
    KUNIT_EXPECT_EQ(test, f->pd.powered, !stops || starts);
    if (stops)
        KUNIT_EXPECT_EQ(test, confirmed(f, true), starts);
    KUNIT_EXPECT_TRUE(test, f->ack);
    KUNIT_EXPECT_EQ(test, !!f->status[2], !wake && fault != NO_FAULT);
    KUNIT_EXPECT_EQ(test, f->pd.genpd.suspended_count, 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 1);
    pm_runtime_put_noidle(dev);
}

enum path_kind {
    BUS_SET, BUS_CLEAR, RUNTIME, IN_BAND, MISSING_PATH, LK_GET, STOP, RESTART, CONSUMER,
    JOIN_STOP, EARLY_STOP, LATE_STOP, INVALID_STOP, NEW_HOLDER,
    FAILED_FLIGHT, FAILED_GATE,
    PASSIVE_STAY, PASSIVE_GET, PASSIVE_NORESUME,
    PASSIVE_DENIED, PASSIVE_MISSING, PASSIVE_SHARED,
    PASSIVE_WAKE, PASSIVE_CORRUPT, TRACK_OFF,
    TRACK_FAIL, TRACK_MISSED, TRACK_LOST_ON,
    TRACK_RESTART,
    TAIL_CONTROL, TAIL_EARLY, TAIL_CLEAN, TAIL_BEFORE, TAIL_BETWEEN,
    TAIL_END, TAIL_REF, TAIL_EMI, TAIL_FIRMWARE, TAIL_CLOCK,
    TAIL_READ_ERROR, TAIL_GATE_LOW, TAIL_GATE_HIGH, TAIL_GATE_LATE,
    TAIL_RELEASED_GET, TAIL_RELEASED_REF, TAIL_RELEASED_GATE,
    TAIL_SCALE_GET, TAIL_QUEUES_GET, TAIL_SCAN_GET, TAIL_PM_GET,
    TAIL_SCALE_REF, TAIL_QUEUE_GATE, TAIL_PUT_ERROR,
    TAIL_LOST, TAIL_LOST_EMI, TAIL_LOST_GATE, TAIL_LOST_PUT,
    START_BASE,
};

/* Compare the same requests with Serlk's original provider and the
 * offline variant. The synthetic owner cannot thaw on a failed command.
 */
static void bus_trial(struct kunit *test, struct fixture *f,
                      struct device *dev, enum failure fault, bool stop)
{
    struct owner o = { .closed = true, .off = true };
    bool write_error = fault == BUS_ERROR;
    bool accepted;
    unsigned int before;
    int ret;

    KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
    KUNIT_ASSERT_TRUE(test, confirmed(f, true));
    KUNIT_ASSERT_TRUE(test, open_epoch(&o));
    KUNIT_ASSERT_EQ(test, finish(&o, admit(&o, o.epoch, HOLD), OK), COMPLETE);
    close_epoch(&o, o.epoch, false);
    if (!stop) {
        KUNIT_ASSERT_EQ(test, pm_runtime_put_sync(dev), 0);
        KUNIT_ASSERT_TRUE(test, confirmed(f, false));
    }
    before = f->commands;
    f->fault = fault;
    f->trace = 0;
    ret = stop ? pm_runtime_put_sync(dev) : pm_runtime_resume_and_get(dev);
    if (!stop && ret >= 0)
        pm_runtime_put_noidle(dev);

    KUNIT_EXPECT_EQ(test, f->last, CHECK_ISO ? -EIO : 0);
    KUNIT_EXPECT_EQ(test, ret < 0, !stop && CHECK_ISO);
    KUNIT_EXPECT_EQ(test, f->trace, stop ?
                    (CHECK_ISO && write_error ? 12 : 123) :
                    (CHECK_ISO && write_error ? 32 : 321));
    KUNIT_EXPECT_EQ(test, f->commands - before, stop && CHECK_ISO ? 0U : 1U);
    KUNIT_EXPECT_EQ(test, f->isolation != 0, stop && !CHECK_ISO);
    KUNIT_EXPECT_EQ(test, f->ack, !stop || CHECK_ISO);
    KUNIT_EXPECT_EQ(test, f->pd.powered, CHECK_ISO ? stop : !stop);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 0);
    accepted = !ret && confirmed(f, !stop);
    KUNIT_EXPECT_EQ(test, accepted, !CHECK_ISO && write_error);
    close_epoch(&o, o.epoch, accepted);
    KUNIT_EXPECT_EQ(test, o.blocked, !accepted);
    KUNIT_EXPECT_EQ(test, o.thaws, (unsigned int)accepted);
    KUNIT_EXPECT_EQ(test, open_epoch(&o), accepted);
}

/* An error on the first Linux get is distinct from a restart after OFF.
 * LK starts with ACK high and no protection. Never retry a rejected step.
 */
static void isolation_trial(struct kunit *test, struct fixture *f,
                            struct device *dev, enum failure fault,
                            enum path_kind path)
{
    struct owner o = { .closed = true, .off = true };
    bool stop = path == STOP;
    bool first = path == LK_GET;
    bool lost = fault == ISO_SET_LOST || fault == ISO_CLEAR_LOST;
    bool on = CHECK_ISO ? stop : !stop;
    bool qualified;
    unsigned int commands;
    int ret;

    if (!first)
        KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
    if (path == RESTART) {
        KUNIT_ASSERT_EQ(test, pm_runtime_put_sync(dev), 0);
        KUNIT_ASSERT_TRUE(test, confirmed(f, false));
    }
    if (stop) {
        KUNIT_ASSERT_TRUE(test, confirmed(f, true));
        KUNIT_ASSERT_TRUE(test, open_epoch(&o));
        KUNIT_ASSERT_EQ(test, finish(&o, admit(&o, o.epoch, HOLD), OK),
                        COMPLETE);
        close_epoch(&o, o.epoch, false);
    }
    commands = f->commands;
    f->trace = 0;
    f->iso_reads = 0;
    f->fault = fault;
    ret = stop ? pm_runtime_put_sync(dev) : pm_runtime_resume_and_get(dev);
    if (!stop && ret >= 0)
        pm_runtime_put_noidle(dev);
    if (CHECK_ISO && !stop)
        KUNIT_EXPECT_LT(test, ret, 0);
    else
        KUNIT_EXPECT_EQ(test, ret, 0);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 0);
    KUNIT_EXPECT_EQ(test, f->last, CHECK_ISO ? -EIO : 0);
    KUNIT_EXPECT_EQ(test, f->iso_errors, lost ? 1 : 0);
    KUNIT_EXPECT_EQ(test, f->iso_reads, CHECK_ISO && !lost ? 1 : 0);
    KUNIT_EXPECT_EQ(test, f->commands - commands, CHECK_ISO ? 0 : 1);
    KUNIT_EXPECT_EQ(test, f->trace, stop ? 123 : CHECK_ISO ? 0 : 321);
    KUNIT_EXPECT_EQ(test, f->ack, first || on);
    KUNIT_EXPECT_EQ(test, f->requested, first || on);
    KUNIT_EXPECT_EQ(test, f->pd.powered, on);
    KUNIT_EXPECT_EQ(test, f->pd.genpd.status,
                    on ? GENPD_STATE_ON : GENPD_STATE_OFF);
    KUNIT_EXPECT_EQ(test, f->supply, (int)on);
    KUNIT_EXPECT_EQ(test, f->clocks[0], (int)on);
    KUNIT_EXPECT_EQ(test, f->clocks[1], (int)on);
    /* An ignored clear on LK's already clear latch can look valid. */
    qualified = confirmed(f, !stop);
    KUNIT_EXPECT_EQ(test, qualified, !CHECK_ISO && first && lost);
    if (stop) {
        /* The device can look suspended even after a provider error. */
        KUNIT_EXPECT_TRUE(test, pm_runtime_suspended(dev));
        close_epoch(&o, o.epoch, qualified);
        KUNIT_EXPECT_TRUE(test, o.closed && !o.off);
        KUNIT_EXPECT_TRUE(test, o.blocked && o.pm && o.scaled);
        KUNIT_EXPECT_EQ(test, o.puts, 0);
        KUNIT_EXPECT_EQ(test, o.thaws, 0);
        KUNIT_EXPECT_EQ(test, admit(&o, o.epoch, RELEASE), 0);
        KUNIT_EXPECT_FALSE(test, open_epoch(&o));
    }
}

#if CHECK_ISO
static void shutdown_worker(struct work_struct *work)
{
    struct stop_work *op = container_of(work, struct stop_work, work);

    op->result = mtk_ccci_power_off(&op->md);
}

static void join_stop(struct kunit *test, struct fixture *f,
                      struct device *dev, enum path_kind path)
{
    struct stop_work *op = kunit_kzalloc(test, sizeof(*op), GFP_KERNEL);
    struct owner o = { .closed = true, .off = true };
    bool success = path == JOIN_STOP || path == LATE_STOP;
    int phase = path == EARLY_STOP ? STOP_CANCEL :
                path == INVALID_STOP ? STOP_FAILED : STOP_COMMIT;
    bool paused, held = false;

    KUNIT_ASSERT_NOT_NULL(test, op);
    INIT_WORK(&op->work, shutdown_worker);
    init_completion(&op->paused);
    init_completion(&op->resume);
    atomic_set(&op->phase, STOP_WAIT);
    op->md.dev = dev;
    op->md.scpsys = f->spm.base;
    op->md.pending = op;
    op->late = path == LATE_STOP || path == NEW_HOLDER;
    op->result = -EINPROGRESS;
    if (path == INVALID_STOP)
        f->after_put = EMI_LATE_CHANGE;
    if (path == FAILED_FLIGHT)
        f->during_stop = FLIGHT_ERROR;
    if (path == FAILED_GATE)
        f->during_stop = GATE_ERROR;

    /* Only this thread touches the owner. Never free a running worker. */
    KUNIT_ASSERT_TRUE(test, open_epoch(&o));
    op->epoch = o.epoch;
    KUNIT_ASSERT_EQ(test, finish(&o, admit(&o, o.epoch, HOLD), OK),
                    COMPLETE);
    close_epoch(&o, op->epoch, false);
    KUNIT_ASSERT_TRUE(test, schedule_work(&op->work));
    paused = wait_for_completion_timeout(&op->paused,
                                         msecs_to_jiffies(2000));
    if (paused && path == NEW_HOLDER) {
        /* A real runtime get between the two observations. */
        held = pm_runtime_resume_and_get(dev) == 0;
        KUNIT_EXPECT_TRUE(test, held);
    }
    if (path == EARLY_STOP || path == LATE_STOP) {
        int previous = atomic_cmpxchg(&op->phase, STOP_WAIT, STOP_CANCEL);

        KUNIT_EXPECT_EQ(test, previous, op->late ? STOP_COMMIT : STOP_WAIT);
    }
    KUNIT_EXPECT_TRUE(test, o.blocked && o.pm && o.scaled);
    KUNIT_EXPECT_FALSE(test, open_epoch(&o));
    complete(&op->resume);
    flush_work(&op->work);

    if (held) {
        KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 1);
        KUNIT_EXPECT_TRUE(test, confirmed(f, true));
        pm_runtime_put_noidle(dev);
    }
    KUNIT_ASSERT_TRUE(test, paused && !op->timed_out);
    KUNIT_EXPECT_EQ(test, atomic_read(&op->phase), phase);
    KUNIT_EXPECT_EQ(test, op->result, success ? 0 : -EIO);
    KUNIT_EXPECT_EQ(test, f->off_calls, 1);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 0);
    KUNIT_EXPECT_EQ(test, op->md.firmware, success || path == FAILED_FLIGHT ||
                    path == FAILED_GATE);
    KUNIT_EXPECT_EQ(test, op->md.gates, success || path == FAILED_GATE);
    KUNIT_EXPECT_EQ(test, op->md.lk_modem_gone, success);
    close_epoch(&o, op->epoch, !op->result &&
                atomic_read(&op->phase) == STOP_COMMIT);
    KUNIT_EXPECT_EQ(test, o.puts, (int)success);
    KUNIT_EXPECT_EQ(test, o.thaws, (int)success);
    if (!success) {
        KUNIT_EXPECT_TRUE(test, o.blocked && o.scaled && o.pm);
        KUNIT_EXPECT_FALSE(test, open_epoch(&o));
        return;
    }

    /* Deliver a duplicate verdict after the next hold has begun. */
    KUNIT_ASSERT_TRUE(test, open_epoch(&o));
    KUNIT_ASSERT_EQ(test, finish(&o, admit(&o, o.epoch, HOLD), OK),
                    COMPLETE);
    close_epoch(&o, op->epoch, true);
    KUNIT_EXPECT_TRUE(test, !o.closed && o.blocked && o.pm && o.scaled);
    KUNIT_EXPECT_EQ(test, o.puts, 1);
    KUNIT_EXPECT_EQ(test, o.thaws, 1);
}

/* TINUX_NOTIFICATIONS */
#endif

static void exercise(struct kunit *test, enum failure fault,
                     enum path_kind path, enum read_fault read_fault)
{
    struct fixture *f = kunit_kzalloc(test, sizeof(*f), GFP_KERNEL);
    struct platform_device *pdev;
    struct generic_pm_domain *pd;
    struct device *dev;
    int ret;

    KUNIT_ASSERT_NOT_NULL(test, f);
    f->test = test;
    f->requested = true;
    f->ack = true; /* Model LK leaving the domain powered. */
    f->spm.base = (struct regmap *)f;
    /* The three MD groups have non-overlapping register offsets. */
    f->spm.bus_prot[0] = f->spm.base;
    f->pd.scpsys = &f->spm;
    f->pd.num_subsys_clks = 1;
    f->pd.data = &mt6878_scpsys_data.domains_data[MT6878_POWER_DOMAIN_MD];
    /* The handset's LK baseline precedes any power writes. */
    KUNIT_ASSERT_TRUE(test, tinux_md_fields(&f->pd, true));
    pd = &f->pd.genpd;
    pd->name = "md";
    pd->power_on = observed_on;
    pd->power_off = observed_off;
    if (MTK_SCPD_CAPS(&f->pd, MTK_SCPD_ACTIVE_WAKEUP))
        pd->flags |= GENPD_FLAG_ACTIVE_WAKEUP;
    KUNIT_ASSERT_TRUE(test, pd->flags & GENPD_FLAG_ACTIVE_WAKEUP);

    pdev = platform_device_alloc("tinux-provider", PLATFORM_DEVID_NONE);
    KUNIT_ASSERT_NOT_NULL(test, pdev);
    dev = &pdev->dev;
    ret = dev_set_name(dev, "test-md");
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (ret)
        goto put;
    ret = pm_genpd_init(pd, NULL, true);
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (ret)
        goto put;
    device_lock(dev);
    ret = pm_genpd_add_device(pd, dev);
    device_unlock(dev);
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (!ret) {
        pm_runtime_enable(dev);
#if CHECK_ISO
        if (path >= START_BASE)
            first_start(test, f, dev, path - START_BASE);
        else if (path >= TAIL_CONTROL)
            test_tail(test, f, dev, path);
        else if (path >= TRACK_OFF)
            observe_transition(test, f, dev, path);
        else if (path >= PASSIVE_STAY)
            passive_trial(test, f, dev, path);
        else if (path >= JOIN_STOP)
            join_stop(test, f, dev, path);
        else
#endif
        if (path == BUS_SET || path == BUS_CLEAR)
            bus_trial(test, f, dev, fault, path == BUS_SET);
        else if (path == CONSUMER)
            consumer(test, f, dev, fault, read_fault);
        else if (path == LK_GET || path == STOP || path == RESTART)
            isolation_trial(test, f, dev, fault, path);
        else if (path == RUNTIME)
            transition(test, f, dev, fault, read_fault);
        else
            standby(test, f, dev, fault, path == IN_BAND);
        pm_runtime_disable(dev);
        device_lock(dev);
        KUNIT_EXPECT_EQ(test, pm_genpd_remove_device(dev), 0);
        device_unlock(dev);
    }
    KUNIT_EXPECT_EQ(test, pm_genpd_remove(pd), 0);
put:
    platform_device_put(pdev);
}

#define PROVIDER_TEST(name, fault, path, sample_fault)               \
    static void name(struct kunit *test)                              \
    {                                                                 \
        exercise(test, fault, path, sample_fault);                    \
    }

PROVIDER_TEST(bus_set_enable_first, ENABLE_FIRST, BUS_SET, VALID)
PROVIDER_TEST(bus_set_enable_second, ENABLE_SECOND, BUS_SET, VALID)
PROVIDER_TEST(bus_set_enable_emi, ENABLE_EMI, BUS_SET, VALID)
PROVIDER_TEST(bus_set_enable_read, ENABLE_READ, BUS_SET, VALID)
PROVIDER_TEST(bus_set_bus_error, BUS_ERROR, BUS_SET, VALID)
PROVIDER_TEST(bus_clear_enable_first, ENABLE_FIRST, BUS_CLEAR, VALID)
PROVIDER_TEST(bus_clear_enable_second, ENABLE_SECOND, BUS_CLEAR, VALID)
PROVIDER_TEST(bus_clear_enable_emi, ENABLE_EMI, BUS_CLEAR, VALID)
PROVIDER_TEST(bus_clear_enable_read, ENABLE_READ, BUS_CLEAR, VALID)
PROVIDER_TEST(bus_clear_bus_error, BUS_ERROR, BUS_CLEAR, VALID)
PROVIDER_TEST(enable_changed, NO_FAULT, RUNTIME, ENABLE_LATE)
PROVIDER_TEST(round_trip, NO_FAULT, RUNTIME, VALID)
PROVIDER_TEST(stop_first, SET_FIRST, RUNTIME, VALID)
PROVIDER_TEST(stop_second, SET_SECOND, RUNTIME, VALID)
PROVIDER_TEST(partial_emi, SET_EMI, RUNTIME, VALID)
PROVIDER_TEST(stop_ack, ACK_OFF, RUNTIME, VALID)
PROVIDER_TEST(start_ack, ACK_ON, RUNTIME, VALID)
PROVIDER_TEST(release_emi, CLEAR_EMI, RUNTIME, VALID)
PROVIDER_TEST(release_second, CLEAR_SECOND, RUNTIME, VALID)
PROVIDER_TEST(release_first, CLEAR_FIRST, RUNTIME, VALID)
PROVIDER_TEST(wake_retained, SET_EMI, IN_BAND, VALID)
PROVIDER_TEST(wake_unset, NO_FAULT, MISSING_PATH, VALID)
PROVIDER_TEST(suspend_partial, SET_EMI, MISSING_PATH, VALID)
PROVIDER_TEST(resume_timeout, CLEAR_EMI, MISSING_PATH, VALID)
PROVIDER_TEST(missing_ack, NO_FAULT, RUNTIME, ACK_UNREADABLE)
PROVIDER_TEST(stale_ack, NO_FAULT, RUNTIME, ACK_HIGH)
PROVIDER_TEST(missing_emi, NO_FAULT, RUNTIME, EMI_UNREADABLE)
PROVIDER_TEST(lost_emi, NO_FAULT, RUNTIME, EMI_INCOMPLETE)
PROVIDER_TEST(isolate_write_error, ISO_SET_LOST, STOP, VALID)
PROVIDER_TEST(isolate_partial, ISO_PARTIAL, STOP, VALID)
PROVIDER_TEST(isolate_no_read, ISO_READ_ERROR, STOP, VALID)
PROVIDER_TEST(release_write_error, ISO_CLEAR_LOST, RESTART, VALID)
PROVIDER_TEST(release_partial, ISO_PARTIAL, RESTART, VALID)
PROVIDER_TEST(release_no_read, ISO_READ_ERROR, RESTART, VALID)
PROVIDER_TEST(lk_write_error, ISO_CLEAR_LOST, LK_GET, VALID)
PROVIDER_TEST(lk_partial, ISO_PARTIAL, LK_GET, VALID)
PROVIDER_TEST(lk_no_read, ISO_READ_ERROR, LK_GET, VALID)
PROVIDER_TEST(request_held, NO_FAULT, RUNTIME, REQUEST_HIGH)
PROVIDER_TEST(missing_iso, NO_FAULT, RUNTIME, ISO_UNREADABLE)
PROVIDER_TEST(half_iso, NO_FAULT, RUNTIME, ISO_INCOMPLETE)
PROVIDER_TEST(emi_changed, NO_FAULT, RUNTIME, EMI_LATE_CHANGE)
PROVIDER_TEST(consumer_clean, NO_FAULT, CONSUMER, VALID)
PROVIDER_TEST(consumer_get, ISO_CLEAR_LOST, CONSUMER, VALID)
PROVIDER_TEST(consumer_isolate, ISO_SET_LOST, CONSUMER, VALID)
PROVIDER_TEST(consumer_half, ISO_PARTIAL, CONSUMER, VALID)
PROVIDER_TEST(consumer_emi, SET_EMI, CONSUMER, VALID)
PROVIDER_TEST(consumer_timeout, ACK_OFF, CONSUMER, VALID)
PROVIDER_TEST(consumer_unknown, NO_FAULT, CONSUMER, ACK_UNREADABLE)
PROVIDER_TEST(consumer_request, NO_FAULT, CONSUMER, REQUEST_HIGH)
PROVIDER_TEST(consumer_changed, NO_FAULT, CONSUMER, EMI_LATE_CHANGE)
PROVIDER_TEST(consumer_prior, PRIOR_STOP, CONSUMER, VALID)
PROVIDER_TEST(consumer_held, EXTRA_HOLDER, CONSUMER, VALID)
PROVIDER_TEST(consumer_flight, FLIGHT_ERROR, CONSUMER, VALID)
PROVIDER_TEST(consumer_gate, GATE_ERROR, CONSUMER, VALID)

#if CHECK_ISO
PROVIDER_TEST(passive_stay, NO_FAULT, PASSIVE_STAY, VALID)
PROVIDER_TEST(passive_get, NO_FAULT, PASSIVE_GET, VALID)
PROVIDER_TEST(passive_noresume, NO_FAULT, PASSIVE_NORESUME, VALID)
PROVIDER_TEST(passive_denied, NO_FAULT, PASSIVE_DENIED, VALID)
PROVIDER_TEST(passive_missing, NO_FAULT, PASSIVE_MISSING, VALID)
PROVIDER_TEST(passive_shared, NO_FAULT, PASSIVE_SHARED, VALID)
PROVIDER_TEST(passive_wake, NO_FAULT, PASSIVE_WAKE, VALID)
PROVIDER_TEST(passive_corrupt, NO_FAULT, PASSIVE_CORRUPT, VALID)
PROVIDER_TEST(track_off, NO_FAULT, TRACK_OFF, VALID)
PROVIDER_TEST(track_fail, NO_FAULT, TRACK_FAIL, VALID)
PROVIDER_TEST(track_missed, NO_FAULT, TRACK_MISSED, VALID)
PROVIDER_TEST(track_lost_on, NO_FAULT, TRACK_LOST_ON, VALID)
PROVIDER_TEST(track_restart, NO_FAULT, TRACK_RESTART, VALID)
PROVIDER_TEST(tail_control, NO_FAULT, TAIL_CONTROL, VALID)
PROVIDER_TEST(tail_early, NO_FAULT, TAIL_EARLY, VALID)
PROVIDER_TEST(tail_clean, NO_FAULT, TAIL_CLEAN, VALID)
PROVIDER_TEST(tail_before, NO_FAULT, TAIL_BEFORE, VALID)
PROVIDER_TEST(tail_between, NO_FAULT, TAIL_BETWEEN, VALID)
PROVIDER_TEST(tail_end, NO_FAULT, TAIL_END, VALID)
PROVIDER_TEST(tail_ref, NO_FAULT, TAIL_REF, VALID)
PROVIDER_TEST(tail_emi, NO_FAULT, TAIL_EMI, VALID)
PROVIDER_TEST(tail_firmware, NO_FAULT, TAIL_FIRMWARE, VALID)
PROVIDER_TEST(tail_clock, NO_FAULT, TAIL_CLOCK, VALID)
PROVIDER_TEST(tail_read_error, NO_FAULT, TAIL_READ_ERROR, VALID)
PROVIDER_TEST(tail_gate_low, NO_FAULT, TAIL_GATE_LOW, VALID)
PROVIDER_TEST(tail_gate_high, NO_FAULT, TAIL_GATE_HIGH, VALID)
PROVIDER_TEST(tail_gate_late, NO_FAULT, TAIL_GATE_LATE, VALID)
PROVIDER_TEST(tail_released_get, NO_FAULT, TAIL_RELEASED_GET, VALID)
PROVIDER_TEST(tail_released_ref, NO_FAULT, TAIL_RELEASED_REF, VALID)
PROVIDER_TEST(tail_released_gate, NO_FAULT, TAIL_RELEASED_GATE, VALID)
PROVIDER_TEST(tail_scale_get, NO_FAULT, TAIL_SCALE_GET, VALID)
PROVIDER_TEST(tail_queues_get, NO_FAULT, TAIL_QUEUES_GET, VALID)
PROVIDER_TEST(tail_scan_get, NO_FAULT, TAIL_SCAN_GET, VALID)
PROVIDER_TEST(tail_pm_get, NO_FAULT, TAIL_PM_GET, VALID)
PROVIDER_TEST(tail_scale_ref, NO_FAULT, TAIL_SCALE_REF, VALID)
PROVIDER_TEST(tail_queue_gate, NO_FAULT, TAIL_QUEUE_GATE, VALID)
PROVIDER_TEST(tail_put_error, NO_FAULT, TAIL_PUT_ERROR, VALID)
PROVIDER_TEST(tail_lost, NO_FAULT, TAIL_LOST, VALID)
PROVIDER_TEST(tail_lost_emi, NO_FAULT, TAIL_LOST_EMI, VALID)
PROVIDER_TEST(tail_lost_gate, NO_FAULT, TAIL_LOST_GATE, VALID)
PROVIDER_TEST(tail_lost_put, NO_FAULT, TAIL_LOST_PUT, VALID)
PROVIDER_TEST(boot_control, NO_FAULT, START_BASE + BOOT_CONTROL, VALID)
PROVIDER_TEST(boot_unsupported, NO_FAULT, START_BASE + BOOT_UNSUPPORTED, VALID)
PROVIDER_TEST(boot_data, NO_FAULT, START_BASE + BOOT_DATA, VALID)
PROVIDER_TEST(boot_short, NO_FAULT, START_BASE + BOOT_SHORT, VALID)
PROVIDER_TEST(boot_map, NO_FAULT, START_BASE + BOOT_MAP, VALID)
PROVIDER_TEST(boot_ccb_missing, NO_FAULT, START_BASE + BOOT_CCB_MISSING, VALID)
PROVIDER_TEST(boot_ccb_short, NO_FAULT, START_BASE + BOOT_CCB_SHORT, VALID)
PROVIDER_TEST(boot_ccb_align, NO_FAULT, START_BASE + BOOT_CCB_ALIGN, VALID)
PROVIDER_TEST(boot_ccb_map, NO_FAULT, START_BASE + BOOT_CCB_MAP, VALID)
PROVIDER_TEST(boot_ccb_stale, NO_FAULT, START_BASE + BOOT_CCB_STALE, VALID)
PROVIDER_TEST(boot_ccb_cleanup, NO_FAULT, START_BASE + BOOT_CCB_CLEANUP, VALID)
PROVIDER_TEST(boot_dhl_missing, NO_FAULT, START_BASE + BOOT_DHL_MISSING, VALID)
PROVIDER_TEST(boot_dhl_short, NO_FAULT, START_BASE + BOOT_DHL_SHORT, VALID)
PROVIDER_TEST(boot_dhl_align, NO_FAULT, START_BASE + BOOT_DHL_ALIGN, VALID)
PROVIDER_TEST(boot_dhl_split, NO_FAULT, START_BASE + BOOT_DHL_SPLIT, VALID)
PROVIDER_TEST(boot_inflight, NO_FAULT, START_BASE + BOOT_INFLIGHT, VALID)
PROVIDER_TEST(boot_revoked, NO_FAULT, START_BASE + BOOT_REVOKED, VALID)
PROVIDER_TEST(boot_sample_only, NO_FAULT, START_BASE + BOOT_SAMPLE_ONLY, VALID)
PROVIDER_TEST(boot_exclusive, NO_FAULT, START_BASE + BOOT_EXCLUSIVE, VALID)
PROVIDER_TEST(boot_busy, NO_FAULT, START_BASE + BOOT_BUSY, VALID)
PROVIDER_TEST(boot_late, NO_FAULT, START_BASE + BOOT_LATE, VALID)
PROVIDER_TEST(boot_ccb, NO_FAULT, START_BASE + BOOT_CCB, VALID)
PROVIDER_TEST(boot_after_ccb, NO_FAULT, START_BASE + BOOT_AFTER_CCB, VALID)
PROVIDER_TEST(boot_pre_reset, NO_FAULT, START_BASE + BOOT_PRE_RESET, VALID)
PROVIDER_TEST(boot_irq, NO_FAULT, START_BASE + BOOT_IRQ, VALID)
PROVIDER_TEST(boot_race, NO_FAULT, START_BASE + BOOT_RACE, VALID)
PROVIDER_TEST(boot_emi, NO_FAULT, START_BASE + BOOT_EMI, VALID)
PROVIDER_TEST(boot_iso, NO_FAULT, START_BASE + BOOT_ISO, VALID)
PROVIDER_TEST(boot_read, NO_FAULT, START_BASE + BOOT_READ, VALID)
PROVIDER_TEST(boot_restart, NO_FAULT, START_BASE + BOOT_RESTART, VALID)
PROVIDER_TEST(boot_queue, NO_FAULT, START_BASE + BOOT_QUEUE, VALID)
PROVIDER_TEST(boot_put, NO_FAULT, START_BASE + BOOT_PUT, VALID)
PROVIDER_TEST(boot_clock_reply, NO_FAULT, START_BASE + BOOT_CLOCK_REPLY, VALID)
PROVIDER_TEST(boot_normal, NO_FAULT, START_BASE + BOOT_NORMAL, VALID)
PROVIDER_TEST(worker_join, NO_FAULT, JOIN_STOP, VALID)
PROVIDER_TEST(worker_revoke, NO_FAULT, EARLY_STOP, VALID)
PROVIDER_TEST(worker_committed, NO_FAULT, LATE_STOP, VALID)
PROVIDER_TEST(worker_invalid, NO_FAULT, INVALID_STOP, VALID)
PROVIDER_TEST(worker_reacquire, NO_FAULT, NEW_HOLDER, VALID)
PROVIDER_TEST(worker_flight, NO_FAULT, FAILED_FLIGHT, VALID)
PROVIDER_TEST(worker_gate, NO_FAULT, FAILED_GATE, VALID)
#endif

static struct kunit_case cases[] = {
    KUNIT_CASE(bus_set_enable_first),
    KUNIT_CASE(bus_set_enable_second),
    KUNIT_CASE(bus_set_enable_emi),
    KUNIT_CASE(bus_set_enable_read),
    KUNIT_CASE(bus_set_bus_error),
    KUNIT_CASE(bus_clear_enable_first),
    KUNIT_CASE(bus_clear_enable_second),
    KUNIT_CASE(bus_clear_enable_emi),
    KUNIT_CASE(bus_clear_enable_read),
    KUNIT_CASE(bus_clear_bus_error),
    KUNIT_CASE(enable_changed),
    KUNIT_CASE(round_trip),
    KUNIT_CASE(stop_first),
    KUNIT_CASE(stop_second),
    KUNIT_CASE(partial_emi),
    KUNIT_CASE(stop_ack),
    KUNIT_CASE(start_ack),
    KUNIT_CASE(release_emi),
    KUNIT_CASE(release_second),
    KUNIT_CASE(release_first),
    KUNIT_CASE(wake_retained),
    KUNIT_CASE(wake_unset),
    KUNIT_CASE(suspend_partial),
    KUNIT_CASE(resume_timeout),
    KUNIT_CASE(missing_ack),
    KUNIT_CASE(stale_ack),
    KUNIT_CASE(missing_emi),
    KUNIT_CASE(lost_emi),
    KUNIT_CASE(isolate_write_error),
    KUNIT_CASE(isolate_partial),
    KUNIT_CASE(isolate_no_read),
    KUNIT_CASE(release_write_error),
    KUNIT_CASE(release_partial),
    KUNIT_CASE(release_no_read),
    KUNIT_CASE(lk_write_error),
    KUNIT_CASE(lk_partial),
    KUNIT_CASE(lk_no_read),
    KUNIT_CASE(request_held),
    KUNIT_CASE(missing_iso),
    KUNIT_CASE(half_iso),
    KUNIT_CASE(emi_changed),
    KUNIT_CASE(consumer_clean),
    KUNIT_CASE(consumer_get),
    KUNIT_CASE(consumer_isolate),
    KUNIT_CASE(consumer_half),
    KUNIT_CASE(consumer_emi),
    KUNIT_CASE(consumer_timeout),
    KUNIT_CASE(consumer_unknown),
    KUNIT_CASE(consumer_request),
    KUNIT_CASE(consumer_changed),
    KUNIT_CASE(consumer_prior),
    KUNIT_CASE(consumer_held),
    KUNIT_CASE(consumer_flight),
    KUNIT_CASE(consumer_gate),
#if CHECK_ISO
    KUNIT_CASE(passive_stay),
    KUNIT_CASE(passive_get),
    KUNIT_CASE(passive_noresume),
    KUNIT_CASE(passive_denied),
    KUNIT_CASE(passive_missing),
    KUNIT_CASE(passive_shared),
    KUNIT_CASE(passive_wake),
    KUNIT_CASE(passive_corrupt),
    KUNIT_CASE(track_off),
    KUNIT_CASE(track_fail),
    KUNIT_CASE(track_missed),
    KUNIT_CASE(track_lost_on),
    KUNIT_CASE(track_restart),
    KUNIT_CASE(tail_control),
    KUNIT_CASE(tail_early),
    KUNIT_CASE(tail_clean),
    KUNIT_CASE(tail_before),
    KUNIT_CASE(tail_between),
    KUNIT_CASE(tail_end),
    KUNIT_CASE(tail_ref),
    KUNIT_CASE(tail_emi),
    KUNIT_CASE(tail_firmware),
    KUNIT_CASE(tail_clock),
    KUNIT_CASE(tail_read_error),
    KUNIT_CASE(tail_gate_low),
    KUNIT_CASE(tail_gate_high),
    KUNIT_CASE(tail_gate_late),
    KUNIT_CASE(tail_released_get),
    KUNIT_CASE(tail_released_ref),
    KUNIT_CASE(tail_released_gate),
    KUNIT_CASE(tail_scale_get),
    KUNIT_CASE(tail_queues_get),
    KUNIT_CASE(tail_scan_get),
    KUNIT_CASE(tail_pm_get),
    KUNIT_CASE(tail_scale_ref),
    KUNIT_CASE(tail_queue_gate),
    KUNIT_CASE(tail_put_error),
    KUNIT_CASE(tail_lost),
    KUNIT_CASE(tail_lost_emi),
    KUNIT_CASE(tail_lost_gate),
    KUNIT_CASE(tail_lost_put),
    KUNIT_CASE(boot_control),
    KUNIT_CASE(boot_unsupported),
    KUNIT_CASE(boot_data),
    KUNIT_CASE(boot_short),
    KUNIT_CASE(boot_map),
    KUNIT_CASE(boot_ccb_missing),
    KUNIT_CASE(boot_ccb_short),
    KUNIT_CASE(boot_ccb_align),
    KUNIT_CASE(boot_ccb_map),
    KUNIT_CASE(boot_ccb_stale),
    KUNIT_CASE(boot_ccb_cleanup),
    KUNIT_CASE(boot_dhl_missing),
    KUNIT_CASE(boot_dhl_short),
    KUNIT_CASE(boot_dhl_align),
    KUNIT_CASE(boot_dhl_split),
    KUNIT_CASE(boot_inflight),
    KUNIT_CASE(boot_revoked),
    KUNIT_CASE(boot_sample_only),
    KUNIT_CASE(boot_exclusive),
    KUNIT_CASE(boot_busy),
    KUNIT_CASE(boot_late),
    KUNIT_CASE(boot_ccb),
    KUNIT_CASE(boot_after_ccb),
    KUNIT_CASE(boot_pre_reset),
    KUNIT_CASE(boot_irq),
    KUNIT_CASE(boot_race),
    KUNIT_CASE(boot_emi),
    KUNIT_CASE(boot_iso),
    KUNIT_CASE(boot_read),
    KUNIT_CASE(boot_restart),
    KUNIT_CASE(boot_queue),
    KUNIT_CASE(boot_put),
    KUNIT_CASE(boot_clock_reply),
    KUNIT_CASE(boot_normal),
    KUNIT_CASE(worker_join),
    KUNIT_CASE(worker_revoke),
    KUNIT_CASE(worker_committed),
    KUNIT_CASE(worker_invalid),
    KUNIT_CASE(worker_reacquire),
    KUNIT_CASE(worker_flight),
    KUNIT_CASE(worker_gate),
#endif
    {}
};

static struct kunit_suite suite = {
#if CHECK_ISO
    .name = "tinux-md-checked",
#else
    .name = "tinux-md-provider",
#endif
    .test_cases = cases,
};

kunit_test_suite(suite);
MODULE_LICENSE("GPL");
