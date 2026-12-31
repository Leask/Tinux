// SPDX-License-Identifier: GPL-2.0-only
/* Diskless KUnit. No MediaTek platform, modem, clocks or registers. */
#include <kunit/test.h>
#include <linux/platform_device.h>
#include <linux/pm_domain.h>
#include <linux/pm_runtime.h>

#if !IS_ENABLED(CONFIG_KUNIT) || !IS_ENABLED(CONFIG_PM_GENERIC_DOMAINS) || \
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

static void run_case(struct kunit *test, enum off_result result, bool direct)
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
        run_case(test, fault, false);                               \
        run_case(test, fault, true);                                \
    }

DOMAIN_TEST(domain_ok, CLEAN)
DOMAIN_TEST(first_protection, TIMEOUT_FIRST)
DOMAIN_TEST(second_protection, TIMEOUT_SECOND)
DOMAIN_TEST(third_protection, TIMEOUT_THIRD)
DOMAIN_TEST(missing_ack, TIMEOUT_ACK)

static struct kunit_case cases[] = {
    KUNIT_CASE(domain_ok),
    KUNIT_CASE(first_protection),
    KUNIT_CASE(second_protection),
    KUNIT_CASE(third_protection),
    KUNIT_CASE(missing_ack),
    {}
};

static struct kunit_suite suite = {
    .name = "tinux-md-domain",
    .test_cases = cases,
};

kunit_test_suite(suite);
