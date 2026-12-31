// SPDX-License-Identifier: GPL-2.0-only
/* Shared by both offline builds. Keep the original write on every
 * domain. Check its result and read back both bits only on MT6878 MD.
 */
static int __maybe_unused
tinux_md_isolation(struct scpsys *spm, const struct scpsys_domain_data *data,
                   bool set)
{
    struct regmap *map = spm->base;
    u32 offset = data->ext_buck_iso_offs;
    u32 mask = data->ext_buck_iso_mask;
    u32 value;
    int ret;

    ret = set ? regmap_set_bits(map, offset, mask) :
                regmap_clear_bits(map, offset, mask);
    if (data != &mt6878_scpsys_data.domains_data[MT6878_POWER_DOMAIN_MD])
        return 0;
    if (ret)
        return ret;
    ret = regmap_read(map, offset, &value);
    if (ret)
        return ret;
    return (value & mask) == (set ? mask : 0) ? 0 : -EIO;
}

/* MT6878 MD only. The Android table names separate enable registers.
 * A matching request and acknowledgement do not prove a DMA drain.
 */
static bool tinux_md_bus(struct scpsys_domain *pd, bool block)
{
    static const u32 enable[] = { 0xc50, 0xc40, 0x80 };
    const struct scpsys_domain_data *data = pd->data;

    if (data != &mt6878_scpsys_data.domains_data[MT6878_POWER_DOMAIN_MD])
        return false;
    for (unsigned int i = 0; i < ARRAY_SIZE(enable); i++) {
        const struct scpsys_bus_prot_data *b = &data->bp_cfg[i];
        struct regmap *req = scpsys_bus_protect_get_regmap(pd, b);
        struct regmap *sta = scpsys_bus_protect_get_sta_regmap(pd, b);
        u32 mask = b->bus_prot_sta_mask;
        u32 expected = block ? mask : 0;
        u32 value;

        if (!mask || mask != b->bus_prot_set_clr_mask ||
            b->bus_prot_set != enable[i] + 4 ||
            b->bus_prot_sta != enable[i] + 12 ||
            IS_ERR_OR_NULL(req) || IS_ERR_OR_NULL(sta) ||
            regmap_read(req, enable[i], &value) ||
            (value & mask) != expected ||
            regmap_read(sta, b->bus_prot_sta, &value) ||
            (value & mask) != expected)
            return false;
    }
    return true;
}

/* Compare the guard fields in the MD provider, including both ISO bits. */
static bool tinux_md_fields(struct scpsys_domain *pd, bool on)
{
    const struct scpsys_domain_data *data = pd->data;
    u32 power = PWR_ON_BIT | data->sta_mask;
    u32 iso = data->ext_buck_iso_mask;
    u32 value;

    if (data != &mt6878_scpsys_data.domains_data[MT6878_POWER_DOMAIN_MD] ||
        regmap_read(pd->scpsys->base, data->ctl_offs, &value) ||
        (value & power) != (on ? power : 0) ||
        regmap_read(pd->scpsys->base, data->ext_buck_iso_offs, &value) ||
        (value & iso) != (on ? 0 : iso))
        return false;
    return tinux_md_bus(pd, !on);
}

/* These observations cannot reserve the domain against another user. */
static bool tinux_md_confirm(struct scpsys_domain *pd, bool on)
{
    return READ_ONCE(pd->powered) == on &&
           READ_ONCE(pd->genpd.status) ==
               (on ? GENPD_STATE_ON : GENPD_STATE_OFF) &&
           tinux_md_fields(pd, on) && tinux_md_fields(pd, on);
}
