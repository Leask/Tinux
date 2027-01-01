"""Fixed wire labels for the RAM-only clock diagnostics."""

# Legacy TINUX_D5_V1 masks.
# Serlk fbb73db MT6878 topckgen muxes, factors and selected gates.
# Keep top_mminfra_sel distinct from the factor's named parent mminfra_sel.
# Bit zero is always set. The last bit groups all unlisted descendants.
CLOCKS = (
    'univpll_d5', 'top_mminfra_sel', 'mminfra_sel', 'mminfra_ck',
    'mminfra_gce_d', 'mminfra_gce_m', 'mminfra_gce_26m',
    'img_vcore_gals_disp', 'img_vcore_main', 'img_vcore_sub0',
    'img_vcore_sub1', 'venc_sel', 'venc_ck', 'ven1_larb', 'ven1_venc',
    'ven1_jpgenc', 'ven1_gals', 'mem_sub_sel', 'mem_sub_ck',
    'mem_subp_sel', 'mem_subp_ck', 'mem_sub_ufs_sel', 'mem_sub_ufs_ck',
    'ufspdn_UFSHCI_axi', 'emi_n_sel', 'emi_n_ck', 'cam_sel', 'cam_ck',
    'dsp_sel', 'dsp_ck', 'seninf_sel', 'seninf_ck', 'seninf1_sel',
    'seninf1_ck', 'seninf2_sel', 'seninf2_ck', 'seninf3_sel', 'seninf3_ck',
    'other',
)


# TINUX_UNIV_V1. Preserve this order for decoding old reports. Index 0
# represents any unnamed clock. Serlk fbb73db topckgen has 29 direct
# factors and 54 muxes that can select one of those factors.
UNIV_CHILDREN = (
    'univpll_ck', 'univpll_d2', 'univpll_d3', 'univpll_d4', 'univpll_d4_d2',
    'univpll_d4_d4', 'univpll_d4_d8', 'univpll_d5', 'univpll_d5_d2',
    'univpll_d5_d4', 'univpll_d5_d8', 'univpll_d5_d16', 'univpll_d6',
    'univpll_d6_d2', 'univpll_d6_d4', 'univpll_d6_d8', 'univpll_d6_d16',
    'univpll_d7', 'univpll_d7_d2', 'uvpll192m_ck', 'uvpll192m_d2',
    'uvpll192m_d4', 'uvpll192m_d8', 'uvpll192m_d10', 'uvpll192m_d16',
    'uvpll192m_d32', 'usb20_192m_ck', 'usb20_pll_d2', 'usb20_pll_d4',
)
UNIV_NAMES = ('other',) + UNIV_CHILDREN + (
    'top_disp0_sel', 'top_mminfra_sel', 'mmup_sel', 'camtg_sel', 'camtg2_sel',
    'camtg3_sel', 'camtg4_sel', 'camtg5_sel', 'camtg6_sel', 'uart_sel',
    'spi0_sel', 'spi1_sel', 'spi2_sel', 'spi3_sel', 'spi4_sel', 'spi5_sel',
    'spi6_sel', 'spi7_sel', 'msdc_0p_sel', 'msdc50_0_sel', 'msdc_1p_sel',
    'msdc30_1_sel', 'disp_pwm_sel', 'usb_sel', 'usb_xhci_sel', 'i2c_sel',
    'seninf_sel', 'seninf1_sel', 'seninf2_sel', 'seninf3_sel',
    'aes_ufsfde_sel', 'ufs_sel', 'ufs_mbist_sel', 'dpmaif_main_sel',
    'venc_sel', 'vdec_sel', 'pwm_sel', 'audio_h_sel', 'mcupm_sel',
    'mem_sub_sel', 'mem_subp_sel', 'mem_sub_ufs_sel', 'emi_n_sel',
    'dsi_occ_sel', 'img1_sel', 'ipe_sel', 'cam_sel', 'ccusys_sel',
    'camtm_sel', 'ccutm_sel', 'msdc_1p_rx_sel', 'dsp_sel', 'mfg_ref_sel',
    'mfgsc_ref_sel',
    # Corresponding factors and selected downstream display, video,
    # memory and peripheral clocks.
    'mmup_ck', 'camtg_ck', 'camtg2_ck', 'camtg3_ck', 'camtg4_ck', 'camtg5_ck',
    'camtg6_ck', 'uart_ck', 'spi0_ck', 'spi1_ck', 'spi2_ck', 'spi3_ck',
    'spi4_ck', 'spi5_ck', 'spi6_ck', 'spi7_ck', 'msdc_0p_ck', 'msdc50_0_ck',
    'msdc_1p_ck', 'msdc30_1_ck', 'disp_pwm_ck', 'usb_ck', 'usb_xhci_ck',
    'i2c_ck', 'seninf_ck', 'seninf1_ck', 'seninf2_ck', 'seninf3_ck',
    'aes_ufsfde_ck', 'ufs_ck', 'ufs_mbist_ck', 'dpmaif_main_ck', 'venc_ck',
    'vdec_ck', 'pwm_ck', 'audio_h_ck', 'mcupm_ck', 'mem_sub_ck',
    'mem_subp_ck', 'mem_sub_ufs_ck', 'emi_n_ck', 'dsi_occ_ck', 'img1_ck',
    'ipe_ck', 'cam_ck', 'ccusys_ck', 'camtm_ck', 'ccutm_ck', 'msdc_1p_rx_ck',
    'dsp_ck', 'mfg_ref_ck', 'mfgsc_ref_ck', 'disp0_sel', 'disp0_ck',
    'mminfra_sel', 'mminfra_ck', 'img_vcore_gals_disp', 'img_vcore_main',
    'img_vcore_sub0', 'img_vcore_sub1', 'mminfra_gce_26m', 'mminfra_gce_d',
    'mminfra_gce_m', 'ufspdn_UFSHCI_axi', 'ven1_gals', 'ven1_jpgenc',
    'ven1_larb', 'ven1_venc', 'mdp_aal0', 'mdp_apb_bus', 'mdp_hdr0',
    'mdp_mutex0', 'mdp_rdma0', 'mdp_rdma1', 'mdp_rsz0', 'mdp_rsz1',
    'mdp_smi0', 'mdp_tdshp0', 'mdp_wrot0', 'mdp_wrot1', 'mm_26m_ck',
    'mm_CLK0', 'mm_CLK1', 'mm_disp_aal0', 'mm_disp_apb_bus', 'mm_disp_c3d0',
    'mm_disp_c3d1', 'mm_disp_ccorr0', 'mm_disp_ccorr1', 'mm_disp_ccorr2',
    'mm_disp_ccorr3', 'mm_disp_color0', 'mm_disp_dither0', 'mm_disp_dither1',
    'mm_disp_dsc_wrap0', 'mm_disp_fake_eng0', 'mm_disp_fake_eng1',
    'mm_disp_gamma0', 'mm_disp_gamma1', 'mm_disp_mutex0', 'mm_disp_ovl0_2l',
    'mm_disp_ovl1_2l', 'mm_disp_ovl2_2l', 'mm_disp_ovl3_2l',
    'mm_disp_postmask0', 'mm_disp_rsz0', 'mm_disp_rsz1', 'mm_disp_splitter0',
    'mm_disp_tdshp0', 'mm_disp_tdshp1', 'mm_disp_ufbc_wdma0', 'mm_disp_wdma1',
    'mm_dsi0_ck', 'mm_dsi1_ck', 'mm_smi_common', 'vde2_larb_cken',
    'vde2_vdec_active', 'vde2_vdec_cken',
)
