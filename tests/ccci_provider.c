// SPDX-License-Identifier: GPL-2.0-only
/* Diskless KUnit only. No registers, modem, storage or hardware clocks. */
#include <kunit/test.h>
#include <linux/platform_device.h>
#include <linux/pm_domain.h>
#include <linux/pm_runtime.h>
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
};

enum read_fault {
    VALID, ACK_UNREADABLE, ACK_HIGH, EMI_UNREADABLE, EMI_INCOMPLETE
};

struct mtk_ccci {
    struct regmap *scpsys;
};

struct fixture {
    struct scpsys spm;
    struct scpsys_domain pd;
    struct kunit *test;
    enum failure fault;
    enum read_fault read_fault;
    unsigned int trace;
    u32 status[3];
    bool ack;
    bool isolated;
    int last;
};

static struct fixture *bank(struct regmap *map)
{
    return (struct fixture *)map;
}

static void control(struct regmap *map, u32 reg, u32 mask, bool set)
{
    struct fixture *f = bank(map);
    const struct scpsys_domain_data *data = f->pd.data;

    if (reg == data->ext_buck_iso_offs) {
        KUNIT_EXPECT_EQ(f->test, mask, data->ext_buck_iso_mask);
        f->isolated = set;
        return;
    }
    KUNIT_EXPECT_EQ(f->test, reg, data->ctl_offs);
    if (mask == BIT(2)) {
        if (f->fault != (set ? ACK_ON : ACK_OFF))
            f->ack = set;
    } else {
        KUNIT_EXPECT_EQ(f->test, mask, BIT(0));
    }
}

static void protection(struct regmap *map, u32 reg, u32 mask)
{
    struct fixture *f = bank(map);

    for (int i = 0; i < 3; i++) {
        const struct scpsys_bus_prot_data *b = &f->pd.data->bp_cfg[i];
        bool set = reg == b->bus_prot_set;

        if (!set && reg != b->bus_prot_clr)
            continue;
        KUNIT_EXPECT_EQ(f->test, mask, b->bus_prot_set_clr_mask);
        f->trace = f->trace * 10 + i + 1;
        if (set && f->fault == SET_FIRST + i) {
            if (i == 2)
                f->status[i] = b->bus_prot_sta_mask & -b->bus_prot_sta_mask;
        } else if (set || f->fault != CLEAR_FIRST - i) {
            f->status[i] = set ? b->bus_prot_sta_mask : 0;
        }
        return;
    }
    KUNIT_FAIL(f->test, "unknown protection write");
}

static u32 status_bits(struct regmap *map, u32 reg)
{
    struct fixture *f = bank(map);
    const struct scpsys_domain_data *data = f->pd.data;

    if (reg == data->pwr_sta_offs || reg == data->pwr_sta2nd_offs)
        return f->ack ? data->sta_mask : 0;
    for (int i = 0; i < 3; i++)
        if (reg == data->bp_cfg[i].bus_prot_sta)
            return f->status[i];
    KUNIT_FAIL(f->test, "unknown status register");
    return 0;
}

/* Only disturb the second observation after the provider has returned. */
static int sample(struct regmap *map, u32 reg, u32 *out)
{
    struct fixture *f = bank(map);
    const struct scpsys_domain_data *data = f->pd.data;

    if ((reg == data->pwr_sta_offs && f->read_fault == ACK_UNREADABLE) ||
        (reg == data->bp_cfg[2].bus_prot_sta &&
         f->read_fault == EMI_UNREADABLE))
        return -EIO;
    *out = status_bits(map, reg);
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

/* No real suppliers, SRAM, MMIO, sleeps or non-modem callbacks. */
static unsigned int disp_on;
#define DISP_ON_SUBSYS_CG 0
#define DISP_ON_PROBE 0
#define DISP_ON_DISP_VA 0
#define scpsys_regulator_enable(...) 0
#define scpsys_regulator_disable(...) ((void)0)
#define scpsys_rail_iso_release(...) ((void)0)
#define scpsys_rail_iso_mask(...) 0
#define scpsys_clks_on(...) 0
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
#define clk_bulk_disable_unprepare(...) ((void)0)
#define clk_bulk_prepare_enable(...) 0
#undef dev_err
#undef dev_dbg
#define dev_err(...) ((void)0)
#define dev_dbg(...) ((void)0)

/* TINUX_PROVIDER */

static int observed_off(struct generic_pm_domain *pd)
{
    struct fixture *f = container_of(pd, struct fixture, pd.genpd);

    f->last = scpsys_power_off(pd);
    return f->last;
}

static int observed_on(struct generic_pm_domain *pd)
{
    struct fixture *f = container_of(pd, struct fixture, pd.genpd);

    f->last = scpsys_power_on(pd);
    return f->last;
}

/* Check a second sample. Real hardware accessibility is unproven. */
static bool confirmed(struct fixture *f, bool on)
{
    struct mtk_ccci md = { .scpsys = f->spm.base };
    const struct scpsys_domain_data *data = f->pd.data;
    u32 value;

    if (f->last || f->pd.powered != on || f->isolated == on ||
        f->pd.genpd.status != (on ? GENPD_STATE_ON : GENPD_STATE_OFF) ||
        mtk_ccci_md_pwr_ack(&md) != on)
        return false;
    for (int i = 0; i < 3; i++) {
        const struct scpsys_bus_prot_data *b = &data->bp_cfg[i];
        struct regmap *map = scpsys_bus_protect_get_sta_regmap(&f->pd, b);
        u32 mask = b->bus_prot_sta_mask;

        if (!mask || regmap_read(map, b->bus_prot_sta, &value) ||
            (value & mask) != (on ? 0 : mask))
            return false;
    }
    return true;
}

static void transition(struct kunit *test, struct fixture *f,
                       struct device *dev, enum failure fault,
                       enum read_fault read_fault)
{
    struct owner o = { .closed = true, .off = true };
    bool failed_off = fault >= SET_FIRST && fault <= ACK_OFF;
    unsigned int protected = 0;
    int ret;

    KUNIT_ASSERT_EQ(test, pm_runtime_resume_and_get(dev), 0);
    KUNIT_EXPECT_EQ(test, f->trace, 321);
    KUNIT_EXPECT_TRUE(test, confirmed(f, true));
    KUNIT_EXPECT_TRUE(test, f->ack && f->pd.powered && !f->isolated);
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
    KUNIT_EXPECT_EQ(test, f->isolated, !failed_off || fault == ACK_OFF);
    for (int i = 0; i < 3; i++)
        if (f->status[i] == f->pd.data->bp_cfg[i].bus_prot_sta_mask)
            protected |= BIT(i);
    KUNIT_EXPECT_EQ(test, protected, fault == SET_FIRST ? 0 :
                    fault == SET_SECOND ? 1 : fault == SET_EMI ? 3 : 7);
    if (fault == SET_EMI)
        KUNIT_EXPECT_NE(test, f->status[2], 0);
    f->read_fault = read_fault;
    if (read_fault != VALID) {
        KUNIT_EXPECT_FALSE(test, confirmed(f, false));
        close_epoch(&o, o.epoch, confirmed(f, false));
        KUNIT_EXPECT_TRUE(test, o.blocked && o.pm && o.scaled);
        KUNIT_EXPECT_EQ(test, o.puts, 0);
        KUNIT_EXPECT_EQ(test, o.thaws, 0);
        KUNIT_EXPECT_FALSE(test, open_epoch(&o));
        return;
    }
    KUNIT_EXPECT_EQ(test, confirmed(f, false), !failed_off);
    close_epoch(&o, o.epoch, confirmed(f, false));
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
    KUNIT_EXPECT_FALSE(test, f->isolated);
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

enum path_kind { RUNTIME, IN_BAND, MISSING_PATH };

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
    f->ack = true; /* Model LK leaving the domain powered. */
    f->spm.base = (struct regmap *)f;
    /* The three MD groups have non-overlapping register offsets. */
    f->spm.bus_prot[0] = f->spm.base;
    f->pd.scpsys = &f->spm;
    f->pd.data = &mt6878_scpsys_data.domains_data[MT6878_POWER_DOMAIN_MD];
    pd = &f->pd.genpd;
    pd->name = "tinux-test-provider";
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
        if (path == RUNTIME)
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

static struct kunit_case cases[] = {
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
    {}
};

static struct kunit_suite suite = {
    .name = "tinux-md-provider",
    .test_cases = cases,
};

kunit_test_suite(suite);
MODULE_LICENSE("GPL");
