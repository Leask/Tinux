// SPDX-License-Identifier: GPL-2.0-only
/* Compiled into the private RAM kernel's MT6878 provider only. */
#include <linux/sched.h>

struct tinux_md_sample {
    u32 power;
    u32 iso;
    u32 protection[3];
};

static bool tinux_md_attached;

/* Use the existing access controllers. Never acquire an MD reference. */
static int tinux_md_read(struct scpsys *spm, struct tinux_md_sample *sample)
{
    const struct scpsys_soc_data *soc = spm->soc_data;
    const struct scpsys_domain_data *md;
    u32 value;
    int ret;

    if (soc != &mt6878_scpsys_data || !spm->bus_prot ||
        !!spm->domains[MT6878_POWER_DOMAIN_MD] != tinux_md_attached ||
        atomic_read(&tinux_switch_denied))
        return -ENODEV;
    md = &soc->domains_data[MT6878_POWER_DOMAIN_MD];
    ret = regmap_read(spm->base, md->ctl_offs, &value);
    if (ret)
        return ret;
    sample->power = value & (PWR_ON_BIT | md->sta_mask);
    ret = regmap_read(spm->base, md->ext_buck_iso_offs, &value);
    if (ret)
        return ret;
    sample->iso = value & md->ext_buck_iso_mask;

    for (unsigned int i = 0; i < ARRAY_SIZE(sample->protection); i++) {
        const struct scpsys_bus_prot_data *bp = &md->bp_cfg[i];
        u8 block = bp->bus_prot_sta_block;
        u32 mask = bp->bus_prot_sta_mask;
        unsigned int index;

        if (!mask || bp->flags || block >= BUS_PROT_BLOCK_COUNT)
            return -EINVAL;
        index = spm->bus_prot_index[block];
        if (index >= soc->num_bus_prot_blocks ||
            soc->bus_prot_blocks[index] != block ||
            IS_ERR_OR_NULL(spm->bus_prot[index]))
            return -ENODEV;
        ret = regmap_read(spm->bus_prot[index], bp->bus_prot_sta, &value);
        if (ret)
            return ret;
        sample->protection[i] = (value & mask) >> __ffs(mask);
    }
    return 0;
}

static ssize_t tinux_md_status_show(struct device *dev,
                                    struct device_attribute *attr, char *buf)
{
    struct scpsys *spm = dev_get_drvdata(dev);
    struct tinux_md_sample a, b;
    int ret;

    if (task_pid_nr(current) != 1 || !spm)
        return -EPERM;
    ret = tinux_md_read(spm, &a);
    if (ret)
        return ret;
    ret = tinux_md_read(spm, &b);
    if (ret)
        return ret;
    if (a.power != b.power || a.iso != b.iso ||
        memcmp(a.protection, b.protection, sizeof(a.protection)))
        return -EIO;
    return sysfs_emit(buf, "req=%u ack=%u iso=%u infra1=%u infra=%u emi=%u\n",
                      !!(a.power & PWR_ON_BIT), !!(a.power & MT6878_PWR_ACK),
                      a.iso, a.protection[0], a.protection[1], a.protection[2]);
}

static DEVICE_ATTR(tinux_md_status, 0400, tinux_md_status_show, NULL);
static struct attribute *tinux_md_attrs[] = {
    &dev_attr_tinux_md_status.attr, NULL
};
static const struct attribute_group tinux_md_group = {
    .attrs = tinux_md_attrs,
};

static void tinux_md_register(struct scpsys *spm)
{
    struct device *dev = spm->dev;
    struct device_node *md;
    bool guard, attached;

    if (spm->soc_data != &mt6878_scpsys_data ||
        !of_machine_is_compatible("unihertz,titan2") ||
        !strstr(saved_command_line, " rdinit=/tinux-ram-test ") ||
        !of_property_present(dev->of_node, "access-controllers") ||
        dev_get_drvdata(dev))
        return;
    md = of_find_node_by_path("/soc@0/mddriver@d180000");
    if (!md)
        return;
    attached = !!spm->domains[MT6878_POWER_DOMAIN_MD];
    guard = of_device_is_available(md) &&
            of_device_is_compatible(md, "mediatek,mt6878-ccci") &&
            of_property_match_string(md, "tinux,ram-window",
                                     attached ? "attach" : "guard") == 0 &&
            !of_property_present(md, "power-domains") &&
            of_property_present(md, "mediatek,modem-power-domain") == attached;
    of_node_put(md);
    if (!guard)
        return;
    tinux_md_attached = attached;
    /* Never fail provider probe. PID 1 rejects a missing observation. */
    dev_set_drvdata(dev, spm);
    if (devm_device_add_group(dev, &tinux_md_group))
        dev_set_drvdata(dev, NULL);
}
