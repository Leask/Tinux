"""Fixed bit assignments for the RAM-only TINUX_D5_V1 diagnostic."""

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
