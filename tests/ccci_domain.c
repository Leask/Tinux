// SPDX-License-Identifier: GPL-2.0-only
/* Diskless KUnit. No MediaTek platform, modem, clocks or registers. */
#include <kunit/test.h>
#include <linux/platform_device.h>
#include <linux/pm_domain.h>
#include <linux/pm_runtime.h>

#if !IS_ENABLED(CONFIG_KUNIT) || !IS_ENABLED(CONFIG_PM_GENERIC_DOMAINS) || \
    !IS_ENABLED(CONFIG_PM_SLEEP) || \
    IS_ENABLED(CONFIG_ARCH_MEDIATEK) || IS_ENABLED(CONFIG_MTK_CCCI)
#error "Diskless PM domain test only"
#endif

enum off_result {
    CLEAN, TIMEOUT_FIRST, TIMEOUT_SECOND, TIMEOUT_THIRD, TIMEOUT_ACK
};

struct trial {
    struct generic_pm_domain pd;
    unsigned int resumes, attempts, confirmed;
    enum off_result result;
    bool ack;
};

static int power_on(struct generic_pm_domain *pd)
{
    struct trial *t = container_of(pd, struct trial, pd);

    t->resumes++;
    t->ack = true;
    return 0;
}

/*
 * Model only the ordering of the MT6878 provider. A timeout leaves
 * hardware uncertain. Count confirmed steps, not actual register bits.
 */
static int power_off(struct generic_pm_domain *pd)
{
    struct trial *t = container_of(pd, struct trial, pd);
    unsigned int step;

    t->attempts++;
    for (step = 1; step <= 3; step++) {
        if (t->result == step)
            return -ETIMEDOUT;
        t->confirmed++;
    }
    if (t->result == TIMEOUT_ACK)
        return -ETIMEDOUT;
    t->ack = false;
    return 0;
}

enum wake_case {
    RUNTIME_ONLY, ACTIVE_WAKE, NO_PATH, NO_ACTIVE_FLAG, OUT_OF_BAND
};

/* Exercise only the real genpd noirq callbacks. Model the PM core setting
 * the wake path after the device suspend callback. The PM reference stays
 * held throughout, even in the three negative controls.
 */
static void check_standby(struct kunit *test, struct trial *t,
                          struct device *dev, enum wake_case mode)
{
    const struct dev_pm_ops *ops = &dev->pm_domain->ops;
    bool retained = mode == ACTIVE_WAKE;
    int ret;

    if (mode != NO_PATH)
        device_set_wakeup_path(dev);
    if (mode == OUT_OF_BAND)
        device_set_out_band_wakeup(dev);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 1);
    KUNIT_EXPECT_NOT_NULL(test, ops->suspend_noirq);
    KUNIT_EXPECT_NOT_NULL(test, ops->resume_noirq);
    if (!ops->suspend_noirq || !ops->resume_noirq)
        return;
    ret = ops->suspend_noirq(dev);
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (ret)
        return;

    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 1);
    KUNIT_EXPECT_EQ(test, t->attempts, retained ? 0 : 1);
    KUNIT_EXPECT_EQ(test, t->ack, retained);
    KUNIT_EXPECT_EQ(test, t->pd.status, retained ?
                    GENPD_STATE_ON : GENPD_STATE_OFF);
    ret = ops->resume_noirq(dev);
    KUNIT_EXPECT_EQ(test, ret, 0);
    KUNIT_EXPECT_EQ(test, t->resumes, retained ? 1 : 2);
    KUNIT_EXPECT_EQ(test, t->pd.suspended_count, 0);
    KUNIT_EXPECT_EQ(test, t->pd.status, GENPD_STATE_ON);
    KUNIT_EXPECT_TRUE(test, t->ack);
    KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 1);
}

static void run_case(struct kunit *test, enum off_result result, bool direct,
                     enum wake_case mode)
{
    struct trial *t = kunit_kzalloc(test, sizeof(*t), GFP_KERNEL);
    struct platform_device *pdev;
    struct device *dev;
    int ret;

    KUNIT_ASSERT_NOT_NULL(test, t);
    pdev = platform_device_alloc("tinux-test-md", PLATFORM_DEVID_NONE);
    KUNIT_ASSERT_NOT_NULL(test, pdev);
    dev = &pdev->dev;
    ret = dev_set_name(dev, "test-md");
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (ret)
        goto put;

    /* Match an LK-powered peer whose Linux domain starts out off. */
    t->ack = true;
    t->result = result;
    t->pd.name = "tinux-test-domain";
    t->pd.power_on = power_on;
    t->pd.power_off = power_off;
    if (mode != RUNTIME_ONLY && mode != NO_ACTIVE_FLAG)
        t->pd.flags |= GENPD_FLAG_ACTIVE_WAKEUP;
    ret = pm_genpd_init(&t->pd, NULL, true);
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (ret)
        goto put;
    device_lock(dev);
    ret = pm_genpd_add_device(&t->pd, dev);
    device_unlock(dev);
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (ret)
        goto domain;

    pm_runtime_enable(dev);
    ret = pm_runtime_resume_and_get(dev);
    KUNIT_EXPECT_EQ(test, ret, 0);
    if (!ret) {
        KUNIT_EXPECT_EQ(test, t->resumes, 1);
        KUNIT_EXPECT_TRUE(test, t->ack);
        KUNIT_EXPECT_TRUE(test, pm_runtime_active(dev));
        if (mode != RUNTIME_ONLY) {
            check_standby(test, t, dev, mode);
            KUNIT_EXPECT_EQ(test, pm_runtime_put_sync_suspend(dev), 0);
            goto disable;
        }
        ret = direct ? pm_runtime_put_sync_suspend(dev) :
                       pm_runtime_put_sync(dev);
        KUNIT_EXPECT_EQ(test, ret, 0);
        KUNIT_EXPECT_EQ(test, atomic_read(&dev->power.usage_count), 0);
        KUNIT_EXPECT_TRUE(test, pm_runtime_suspended(dev));
        KUNIT_EXPECT_EQ(test, t->attempts, 1);
        KUNIT_EXPECT_EQ(test, t->pd.status, result == CLEAN ?
                        GENPD_STATE_OFF : GENPD_STATE_ON);
        KUNIT_EXPECT_EQ(test, t->confirmed, result ? result - 1 : 3);
        KUNIT_EXPECT_EQ(test, t->ack, result != CLEAN);
    }
disable:
    pm_runtime_disable(dev);
    device_lock(dev);
    KUNIT_EXPECT_EQ(test, pm_genpd_remove_device(dev), 0);
    device_unlock(dev);
domain:
    KUNIT_EXPECT_EQ(test, pm_genpd_remove(&t->pd), 0);
put:
    platform_device_put(pdev);
}

#define DOMAIN_TEST(name, fault)                                   \
    static void name(struct kunit *test)                            \
    {                                                               \
        run_case(test, fault, false, RUNTIME_ONLY);                 \
        run_case(test, fault, true, RUNTIME_ONLY);                  \
    }

DOMAIN_TEST(domain_ok, CLEAN)
DOMAIN_TEST(first_protection, TIMEOUT_FIRST)
DOMAIN_TEST(second_protection, TIMEOUT_SECOND)
DOMAIN_TEST(third_protection, TIMEOUT_THIRD)
DOMAIN_TEST(missing_ack, TIMEOUT_ACK)

#define STANDBY_TEST(name, mode)                                    \
    static void name(struct kunit *test)                            \
    {                                                               \
        run_case(test, CLEAN, false, mode);                         \
    }

STANDBY_TEST(standby_retained, ACTIVE_WAKE)
STANDBY_TEST(standby_no_path, NO_PATH)
STANDBY_TEST(standby_no_flag, NO_ACTIVE_FLAG)
STANDBY_TEST(standby_out_of_band, OUT_OF_BAND)

static struct kunit_case cases[] = {
    KUNIT_CASE(domain_ok),
    KUNIT_CASE(first_protection),
    KUNIT_CASE(second_protection),
    KUNIT_CASE(third_protection),
    KUNIT_CASE(missing_ack),
    KUNIT_CASE(standby_retained),
    KUNIT_CASE(standby_no_path),
    KUNIT_CASE(standby_no_flag),
    KUNIT_CASE(standby_out_of_band),
    {}
};

static struct kunit_suite suite = {
    .name = "tinux-md-domain",
    .test_cases = cases,
};

kunit_test_suite(suite);
