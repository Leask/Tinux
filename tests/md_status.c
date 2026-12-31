/* Synthetic MT6878 provider with no clock, PM or write operations. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>

typedef uint8_t u8;
typedef uint32_t u32;
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define MT6878_POWER_DOMAIN_MD 0
#define PWR_ON_BIT 4u
#define MT6878_PWR_ACK (1u << 30)
#define BUS_PROT_BLOCK_INFRA 0
#define BUS_PROT_BLOCK_EMI 5
#define BUS_PROT_BLOCK_COUNT 6
#define __ffs(n) __builtin_ctz(n)
#define IS_ERR_OR_NULL(p) (!(p))
#define dev_get_drvdata(dev) (&fixture)
#define task_pid_nr(current) pid
#define sysfs_emit(buf, ...) snprintf(buf, 128, __VA_ARGS__)

struct regmap { unsigned int slot; };
struct device { int unused; };
struct device_attribute { int unused; };
struct scpsys_bus_prot_data {
    u8 bus_prot_sta_block, flags;
    u32 bus_prot_sta_mask, bus_prot_sta;
    u8 bus_prot_block;
    u32 bus_prot_set_clr_mask, bus_prot_set, bus_prot_clr;
};
struct scpsys_domain_data {
    u32 ctl_offs, sta_mask, ext_buck_iso_offs, ext_buck_iso_mask;
    struct scpsys_bus_prot_data bp_cfg[3];
};
struct scpsys_soc_data {
    struct scpsys_domain_data domains_data[1];
    unsigned int num_bus_prot_blocks;
    u8 bus_prot_blocks[3];
};
struct scpsys {
    const struct scpsys_soc_data *soc_data;
    struct regmap *base, **bus_prot;
    unsigned int domains[1];
    u8 bus_prot_index[BUS_PROT_BLOCK_COUNT];
};

static struct scpsys_soc_data mt6878_scpsys_data = {
    .domains_data = {{
        0xe00, MT6878_PWR_ACK, 0xf24, 3,
        {{0, 0, 512, 0xc5c, 0, 512, 0xc54, 0xc58},
         {0, 0, 2048, 0xc4c, 0, 2048, 0xc44, 0xc48},
         {5, 0, 192, 0x8c, 5, 192, 0x84, 0x88}}
    }},
    .num_bus_prot_blocks = 3,
    .bus_prot_blocks = {0, 4, 5},
};
static struct regmap base = {0}, infra = {1}, emi = {2};
static struct regmap *maps[] = {&infra, NULL, &emi};
static struct scpsys fixture = {
    .soc_data = &mt6878_scpsys_data, .base = &base,
    .bus_prot = maps, .bus_prot_index = {[5] = 2},
};
static unsigned int calls, pid = 1, fail, change;
static u32 raw[8] = {MT6878_PWR_ACK | PWR_ON_BIT};

static int regmap_read(struct regmap *map, u32 offset, u32 *out)
{
    static const unsigned int slots[] = {0, 0, 1, 1, 1, 1, 2, 2};
    static const u32 offsets[] = {
        0xe00, 0xf24, 0xc50, 0xc5c, 0xc40, 0xc4c, 0x80, 0x8c
    };
    static const u32 flip[] = {MT6878_PWR_ACK, 1, 512, 512, 2048, 2048, 64, 64};
    static const unsigned int fields[] = {0, 1, 5, 2, 6, 3, 7, 4};
    unsigned int n = calls++ % 8;

    assert(calls <= 16 && map->slot == slots[n] && offset == offsets[n]);
    if (calls == fail)
        return -EIO;
    /* Unrelated bits may change. They must never be exposed. */
    *out = raw[fields[n]] ^ (calls == change ? flip[n] : 0) ^
           (calls > 8 ? 1u << 16 : 0);
    return 0;
}

static int tinux_switch_denied;
#define atomic_read(value) (*(value))
/* TINUX_STATUS */

static int observe(const char *expected)
{
    char line[128] = "";
    ssize_t ret;

    calls = 0;
    ret = tinux_md_status_show(NULL, NULL, line);
    if (expected) {
        assert(calls == 16 && ret == (ssize_t)strlen(expected));
        assert(!strcmp(line, expected));
    } else {
        assert(ret < 0 && !*line);
    }
    return ret;
}

int main(void)
{
    pid = 2;
    assert(observe(NULL) == -EPERM && !calls);
    pid = 1;
    fixture.domains[0] = 1;
    assert(observe(NULL) == -ENODEV && !calls);
    tinux_md_attached = true;
    observe("req=1 ack=1 iso=0 infra1=0 infra=0 emi=0 en=00 emi_en=0\n");
    tinux_switch_denied = 1;
    assert(observe(NULL) == -ENODEV && !calls);
    tinux_switch_denied = 0;
    fixture.domains[0] = 0;
    assert(observe(NULL) == -ENODEV && !calls);
    tinux_md_attached = false;
    fixture.bus_prot_index[5] = 1;
    assert(observe(NULL) == -ENODEV && calls == 6);
    fixture.bus_prot_index[5] = 2;
    observe("req=1 ack=1 iso=0 infra1=0 infra=0 emi=0 en=00 emi_en=0\n");
    for (fail = 1; fail <= 16; fail++)
        assert(observe(NULL) == -EIO && calls == fail);
    fail = 0;
    for (change = 9; change <= 16; change++)
        assert(observe(NULL) == -EIO && calls == 16);
    change = 0;
    calls = 0;
    assert(!tinux_md_baseline(&fixture) && calls == 16);
    for (change = 1; change <= 16; change++) {
        calls = 0;
        assert(tinux_md_baseline(&fixture) == -EIO);
    }
    change = 0;
    /* An EMI request with a clear ACK must stop the baseline too. */
    for (unsigned int i = 1; i <= 3; i++) {
        raw[7] = i << 6;
        calls = 0;
        assert(tinux_md_baseline(&fixture) == -EIO);
    }
    observe("req=1 ack=1 iso=0 infra1=0 infra=0 emi=0 en=00 emi_en=3\n");
    raw[7] = 0;
    /* Never follow a mismatched protection tuple to another bank. */
    struct scpsys_bus_prot_data *bp = mt6878_scpsys_data.domains_data[0].bp_cfg;
    struct scpsys_bus_prot_data saved = bp[2];

    bp[2].bus_prot_block = bp[2].bus_prot_sta_block = BUS_PROT_BLOCK_INFRA;
    assert(observe(NULL) == -EINVAL && calls == 6);
    bp[2] = saved;
    bp[2].bus_prot_clr = 0x48;
    assert(observe(NULL) == -EINVAL && calls == 6);
    bp[2] = saved;
    bp[2].bus_prot_sta_mask = bp[2].bus_prot_set_clr_mask = 64;
    assert(observe(NULL) == -EINVAL && calls == 6);
    bp[2] = saved;
    raw[5] = 512;
    raw[6] = 2048;
    observe("req=1 ack=1 iso=0 infra1=0 infra=0 emi=0 en=11 emi_en=0\n");
    raw[5] = raw[6] = 0;
    raw[0] = PWR_ON_BIT;
    raw[1] = 1;
    raw[2] = 512;
    raw[4] = 128;
    observe("req=1 ack=0 iso=1 infra1=1 infra=0 emi=2 en=00 emi_en=0\n");
    raw[0] = 0;
    raw[1] = 3;
    raw[3] = 2048;
    raw[4] = 192;
    observe("req=0 ack=0 iso=3 infra1=1 infra=1 emi=3 en=00 emi_en=0\n");
    return 0;
}
