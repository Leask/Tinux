/* Type-check inside a private FSM copy. Only the host fixture calls this. */
extern int tinux_ufs_idle_window(int (*action)(void *), void *data);

/* The observer never consumes packets. Even a partial RX write matters. */
static bool tinux_rings_quiet(struct mtk_ccci *md)
{
    unsigned int i;

    for (i = 0; i < MTK_CCCI_RINGQ_NUM; i++) {
        if (readl(md->ring[i].ctl + TINUX_RX_WRITE) ||
            readl(md->ring_exp[i].ctl + TINUX_RX_WRITE))
            return false;
    }
    return true;
}

/* No restart, CCB setup, handshake or calibration replies on this path. */
static int tinux_close_lk(void *data)
{
    struct mtk_ccci *md = data;
    struct arm_smccc_res res;
    int ret;

    if (mtk_ccci_md_pwr_ack(md) != 1)
        return -EIO;
    WRITE_ONCE(md->state, MTK_CCCI_FSM_STARTING);
    mtk_ccci_sip(md, CCCI_SIP_CCIF_CLK_REQUEST, 0, 0, &res);
    if (res.a0) {
        md->tinux_clock_unknown = true;
        return -EIO;
    }
    md->ccif_clk_req = true;

    ret = mtk_ccci_ccif_start(md);
    if (ret)
        goto release;

    mtk_ccci_hif_start(md);
    ret = mtk_ccci_ccif_irq_start(md);
    if (!ret)
        ret = mtk_ccci_wait_brom(md);

    /* Stop producers before draining work, always before the PM put. */
    mtk_ccci_ccif_irq_stop(md);
    mtk_ccci_hif_stop(md);
    if (ret)
        goto unmap;
    if (md->exception || atomic_read(&md->ccif_pending) ||
        !tinux_rings_quiet(md) || mtk_ccci_ccif_pending(md)) {
        ret = -EBUSY;
        goto unmap;
    }

    ret = mtk_ccci_power_off(md);
    if (!ret && !tinux_rings_quiet(md))
        ret = -EIO;

unmap:
    /* The private observer only unmaps. No reset on uncertain power. */
    mtk_ccci_ccif_stop(md);
release:
    mtk_ccci_sip(md, CCCI_SIP_CCIF_CLK_RELEASE, 0, 0, &res);
    if (res.a0) {
        md->tinux_clock_unknown = true;
        return -EIO; /* Keep the outstanding request visible. */
    }
    md->ccif_clk_req = false;
    return ret;
}

/* Serialized by the test owner, once per isolated RAM instance. */
static int __maybe_unused tinux_trial(struct mtk_ccci *md)
{
    int ret;

    if (!mutex_trylock(&md->fsm_lock))
        return -EBUSY;
    ret = -EPERM;
    if (power_ctrl || mtk_ccci_rt_enabled() || !device_may_wakeup(md->dev) ||
        device_out_band_wakeup(md->dev) || md->tinux_observe ||
        md->tinux_clock_unknown ||
        md->state != MTK_CCCI_FSM_LK_OWNED ||
        md->irq_ccif[0] <= 0 || md->irq_ccif[1] <= 0 ||
        !md->md_domain || !md->topckgen || md->md_domain_held ||
        md->lk_modem_gone || md->hif_on || md->irqs_on || md->clks_on ||
        md->ccif_clk_req || md->ccism || md->ccism_exp || md->rt_data ||
        !pm_runtime_suspended(md->dev) ||
        atomic_read(&md->dev->power.usage_count))
        goto unlock;

    WRITE_ONCE(md->tinux_observe, true);
    ret = tinux_ufs_idle_window(tinux_close_lk, md);
    /* Publish STOPPED only after the last storage check and PM restore. */
    if (!ret && (!md->lk_modem_gone || md->ccif_clk_req ||
                 md->tinux_clock_unknown || md->md_domain_held ||
                 !pm_runtime_suspended(md->dev) ||
                 atomic_read(&md->dev->power.usage_count)))
        ret = -EIO;
    if (md->state == MTK_CCCI_FSM_STARTING) {
        if (ret)
            WRITE_ONCE(md->state, MTK_CCCI_FSM_FAILED);
        else
            WRITE_ONCE(md->state, MTK_CCCI_FSM_STOPPED);
    }
unlock:
    mutex_unlock(&md->fsm_lock);
    return ret;
}
