/* Offline policy experiment called with the driver's FSM mutex held. */
static bool tinux_sleep_allowed(struct mtk_ccci *md, bool armed)
{
    bool active = READ_ONCE(md->hif_on);
    unsigned int expected = armed && active ? GENMASK(2, 0) : 0;

    if (md->tinux_uncertain_boot || md->ccif_clk_req ||
        md->sleep.wake_irqs != expected || READ_ONCE(md->exception))
        return false;
    if (md->md_domain && (!md->tinux_active_wakeup ||
        !device_may_wakeup(md->dev) || !device_awake_path(md->dev) ||
        device_out_band_wakeup(md->dev)))
        return false;
    if (!active)
        return !md->md_domain_held && !md->irqs_on && !md->wdt_on &&
               (md->state == MTK_CCCI_FSM_LK_OWNED ||
                md->state == MTK_CCCI_FSM_STOPPED);

    return md->state == MTK_CCCI_FSM_READY &&
           md->md_domain && md->md_domain_held &&
           md->irqs_on && md->wdt_on && !READ_ONCE(md->wdt_fired) &&
           md->irq_ccif[0] > 0 && md->irq_ccif[1] > 0 && md->irq_wdt > 0 &&
           md->irq_ccif[0] != md->irq_ccif[1] &&
           md->irq_ccif[0] != md->irq_wdt && md->irq_ccif[1] != md->irq_wdt;
}
