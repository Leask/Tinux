// SPDX-License-Identifier: GPL-2.0-only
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
    for (int i = 0; i < 3; i++) {
        const struct scpsys_bus_prot_data *b = &data->bp_cfg[i];
        struct regmap *map = scpsys_bus_protect_get_sta_regmap(pd, b);
        u32 mask = b->bus_prot_sta_mask;

        if (IS_ERR_OR_NULL(map) || !mask ||
            regmap_read(map, b->bus_prot_sta, &value) ||
            (value & mask) != (on ? 0 : mask))
            return false;
    }
    return true;
}

/* These observations cannot reserve the domain against another user. */
static bool tinux_md_confirm(struct scpsys_domain *pd, bool on)
{
    return READ_ONCE(pd->powered) == on &&
           READ_ONCE(pd->genpd.status) ==
               (on ? GENPD_STATE_ON : GENPD_STATE_OFF) &&
           tinux_md_fields(pd, on) && tinux_md_fields(pd, on);
}
