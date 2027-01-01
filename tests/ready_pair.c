/* Appended to the pinned standby replay. All hardware remains simulated. */
int main(int argc, char **argv)
{
    assert(argc == 2);
    if (!strcmp(argv[1], "rom"))
        fault = FIRST_ROM;
    else if (!strcmp(argv[1], "hs1"))
        fault = HS1_LOST;
    else if (!strcmp(argv[1], "hs2"))
        fault = HS2_LOST;
    else if (!strcmp(argv[1], "release"))
        fault = CLOCK_PUT;
    else if (!strcmp(argv[1], "wake"))
        fault = WAKE_B;
    else if (!strcmp(argv[1], "disarm"))
        fault = DISARM;
    else
        assert(!strcmp(argv[1], "clean"));

    device.wake = true;
    md = (struct mtk_ccci){
        .dev = &device, .irq_ccif = {1, 2}, .irq_wdt = 3,
        .state = MTK_CCCI_FSM_LK_OWNED,
    };
    assert(!mtk_ccci_md_domain_attach(&md));
    assert(md.md_domain && !gets_pm && !puts_pm);
    exchange("lk-owned", "start\n");
    assert(mutex_trylock(&md.fsm_lock));
    int ret = mtk_ccci_fsm_start(&md);
    mutex_unlock(&md.fsm_lock);
    if (ret) {
        assert(!cycles && !arms);
        puts("start-failed");
        return 0;
    }
    assert(md.state == MTK_CCCI_FSM_READY && md.lk_modem_gone);
    assert(md.md_domain_held && gets_pm == 2 && puts_pm == 1);
    assert(md.hs1_valid && md.hs2_seen && md.hif_on && !md.exception);
    assert(!md.ccif_clk_req && releases == 1 && !md.sleep.suspends);
    exchange("ready", "suspend\n");
    ret = sleep_once();
    if (ret || armed || md.sleep.wake_irqs) {
        puts("suspend-failed");
        return 0;
    }
    assert(cycles == 1 && md.sleep.suspends == 1);
    assert(arms == 3 && disarms == 3 && !md.ccif_clk_req);
    assert(md.state == MTK_CCCI_FSM_READY && !md.exception);
    assert(md.md_domain_held && gets_pm == 2 && puts_pm == 1);
    printf("resumed %u\n", md.sleep.suspends);
    return 0;
}
