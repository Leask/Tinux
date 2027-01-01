# Tinux

[English](README.md) · [專案交接](docs/handoff.zh-Hant.md) · [驅動路線圖](docs/handoff.zh-Hant.md#驅動路線圖) · [主機測試](docs/getting-started.md) · [實機紀錄](docs/usb.md#handset-terminal-results) · [復原紀錄](docs/recovery.md)

**在 Unihertz Titan 2 上原生執行 Debian，從實體鍵盤和終端開始。**
標準版 Titan 2 已從加密內部儲存啟動 Debian 13（trixie，arm64）。機主用實體鍵盤解鎖磁碟、登入，並在方形主螢幕確認 `hostname`、`id` 和 `sudo id` 的結果。啟動 Debian 時不需要 Android 使用者空間。

**目前仍在實驗階段。** 實機已顯示加密安裝完成。安裝會改用整個 Android `userdata`，也會替換 `boot_a`。這版 Fastboot 拒絕了免刷啟動，若無法再進 Fastboot，手機可能無法使用。本倉庫只提供原始碼、測試方法與紀錄，不提供刷機映像。

## 實機驗證

測試機為標準版 Titan 2（MT6878），全球 TEE 韌體 V01.00.14、Android 16、A 槽。
最初六輪實驗開始時都接著 USB 線。這些結果僅適用於這次測試的組合。

| 階段 | 實測結果 |
| --- | --- |
| [啟動](docs/ram.md#first-handset-run) | 測試選單載入 Titan 2 的 Linux 7.2.0 核心，主螢幕顯示兩個 initramfs 標記。測試核心排除了 UFS 驅動，裝置樹也停用了儲存控制器和 PHY。 |
| [Debian](docs/ram.md#debian-13-on-the-handset) | 主機經 USB 傳送壓縮的根檔案系統，手機驗證解壓後的 1 GiB 映像，切到記憶體中的根檔案系統，由 systemd 擔任 PID 1。 |
| [互動終端](docs/usb.md#handset-terminal-results) | Bash 在手機的 `tty1` 以 UID 65534 執行，16 × 32 字型清晰可讀。T、Shift+T、Alt+Q、Sym+F、Alt+H 都通過。USB 回傳固定狀態訊息，終端僅限本機操作。 |
| [內部儲存](docs/ufs-trial.md) | 另一次測試啟用了 MediaTek UFS。原生 Linux 辨識出三個磁碟，77 個分區與備份配置相符。Debian 在關機前再次核對了全部 80 個唯讀旗標。 |
| [USB 救援](docs/rescue.md#handset-inventory) | Mac 傳入獨立 Debian 救援系統。手機在 RAM 中完成分區盤點和唯讀檢查，回傳 `TINUX4 INVENTORY_OK`，全程未掛載內部檔案系統。 |
| [雙入口預檢](docs/preflight.md#handset-results) | 選單沒有 Android 入口。磁碟核心完成唯讀檢查並自行重啟回到選單，再手動選 USB Rescue 後，Mac 收到 `INVENTORY_OK`。 |
| [回到 Android](docs/recovery.md#restore-after-the-two-entry-trial) | 最初六輪都以實體按鍵進入 Fastboot，寫回原機的 `boot_a`。Android 從 A 槽正常啟動，兩槽共 16 個開機相關分區的雜湊均與備份相符。 |

新版[加密安裝器](docs/encryption.md#hardware-boundary)在這台手機上顯示 `TINUX_INSTALL_OK`。接著從實體按鍵進入 Fastboot，寫入同一輪的 Debian 和 USB Rescue 常駐選單。只還原原廠 `boot_a` 無法復原已改為 LUKS2 的 `userdata`。

我們只實際還原過一個分區。整機復原和從實驗選單啟動 Android 仍待驗證。已安裝的 Debian 完成[全程拔線冷啟動](docs/power.md#cold-boot-on-battery)，移除按鍵輪詢後也再次通過。
另一次 [QEMU 模擬](docs/bringup.md) 在 Android 第一階段 init 載入供應商模組時發生核心錯誤。

## USB 終端

已從 Mac 登入實機的 `ttyGS0`，確認加密根目錄、交換檔和服務狀態。更新常駐開機映像後，先在手機解鎖磁碟並登入，再執行 `sudo /run/usb`。每次開機預設關閉。只接可信任的電腦，因為序列埠會明文傳送帳密。在電腦上輸入 `exit` 登出，看到登入提示後用手機執行 `sudo /run/usb off`。詳見[操作與離線更新說明](docs/usb-login.md)。

## 磁碟啟動時間

同一台 Titan 2 在[更新 GPT 讀取工具](docs/encryption.md#delay-before-the-disk-passphrase)前後各量一次，啟動時間從 107.24 秒降到 17.26 秒，兩次都包含手動解鎖。新版保留完整的五段比對，分區定位和 GPT 檢查合計 0.188 秒。

## 已安裝系統的 SELinux

實機已在原有的加密 Debian 補上[預設策略和 auditd](docs/selinux.md)。重啟後，機主在磁碟解鎖到登入之間未再看到策略開啟警告。目前以 permissive 模式記錄可能被拒絕的操作，尚未驗證強制執行。這次更新未修改基礎安裝器。

## 接手專案

先閱讀[最後一次實機狀態與下一步](docs/handoff.zh-Hant.md)。目前 `boot_a` 使用配對的常駐選單，請保留該版本的私有備份。
新的根映像使用主機名稱 `Tinux`。持有私有映像時，可先[離線核對兩份映像](docs/encryption.md#check-an-existing-board-pair)，找出過期的內嵌腳本。

## 不接手機也可以開始

在 Git 工作目錄中，準備 Python 3.11 以上、Git、Bash 和 POSIX shell。Linux 還需要 C 編譯器和 Linux 使用者空間標頭檔。

```sh
sh tools/check.sh
```

測試使用合成資料和 Git 暫存區，不需要手機、韌體、Root 權限或網路。
[主機指南](docs/getting-started.md) 說明如何在 Apple Silicon 上跑 QEMU。
[啟動設計](docs/boot.md)、[記憶體啟動實驗](docs/ram.md) 和
[USB 與鍵盤測試](docs/usb.md) 包含建置方法、固定的上游版本及失敗案例。

[QEMU 持久化測試](docs/persistence.md)使用 Titan 2 專用核心在虛擬硬體上完成六次 Debian 開機。
`@` 包含系統和家目錄，同層的 `@swap` 存放 8 GiB 交換檔。測試確認回退後程式、dpkg 紀錄和家目錄測試檔都回到同一版本，交換檔依然可用。這輪沒有寫入手機。

[USB 救援測試](docs/rescue.md)已在 QEMU 驗證，即使沒有磁碟或 Btrfs 損壞，仍能從 Mac 傳入 Debian，在 RAM 內啟動。基本模式只核對磁碟配置，另選檢查模式才會唯讀掛載並確認兩個子卷。

[安裝器演練](docs/installer.md)已把 Debian 裝進模擬 UFS 分區，透過虛擬 Titan 2 啟動器連續兩次在沒有 USB 的情況下開機。移走根子卷後，獨立救援入口正確回報根系統遺失。選單只有 Debian 和救援兩項。

[加密安裝演練](docs/encryption.md)已在 QEMU 將 Debian 和 8 GiB 交換檔放在同一個 LUKS2 容器內。設定時可自訂使用者名稱，磁碟與首位使用者共用初始密語。root 登入保持鎖定，首位使用者可用 `sudo`。兩份選單都保留 USB RAM 救援。

[加密系統唯讀檢查](docs/inspection.md)使用獨立的診斷選單。從 Mac 取得已核驗的 RAM 工具後，才在本機提示解鎖。它只檢查系統、家目錄和交換檔的結構，不會執行磁碟內的程式或啟用 swap。目前只在 QEMU 完成驗證。

## 後續方向

[實機系統與驅動盤點](docs/system-audit.md)記錄已通過的終端、套件與儲存檢查，以及尚待驗證的功能。

[供電與調頻實測](docs/power.md#cpu-scaling-trial)已確認電量計、23 個 SoC 測溫點與兩組採用 `schedutil` 的 CPU 調頻策略。12 個 CPU 測溫點都有被動降頻連結。保留接線時，可從 Debian [直接重啟至原廠 Fastboot](docs/usb-login.md#restart-directly-into-stock-fastboot)。

磁碟解鎖後，[Wi-Fi 與單一金鑰 SSH](docs/network.md) 會自動啟動。USB 登入保持關閉時，已透過 Wi-Fi 登入，並驗證 DNS、網路校時和 APT 簽章索引更新。第一版會出現韌體逾時，[修正版](docs/network.md#physical-result-with-the-change) 在一次實機重啟中未再出現。

[藍牙實機測試](docs/network.md#bluetooth-on-the-native-display-build)已通過手動啟用、低功耗與傳統藍牙掃描，Wi-Fi 和 SSH 可同時使用。配對、耳機音訊和自動啟動尚待驗證。[數據機偵測](docs/network.md#passive-modem-probe)已確認開機交接和一次定時喚醒，另一次[關閉數據機的 RAM 實驗](docs/ram-window.md#handset-shutdown-attempt)在拔線後黑屏，未確認是否重啟，已還原偵測版。請勿重刷該實驗映像。[CCIF 唯讀檢查](docs/network.md#passive-ccif-preflight)已在實機通過。[接管失敗復原](docs/network.md#partial-handoff-recovery)與[校準請求](docs/network.md#calibration-request-lifetime)僅完成離線測試。[核心測試](docs/network.md#ufs-runtime-pm-and-cancellation)重現閒置檢查期間子裝置喚醒，並用合成裝置驗證命令排空與取消。實機已核對[五條 UFS 電源管理連結](docs/network.md#handset-ufs-power-topology)，裝置移除測試仍限於模擬環境。[新版 RAM 保護測試](docs/ram-window.md#handset-guard-after-apu-initialization)已在實機等到 APU 深度閒置，並通過休眠前後的 UFS 讀回。休眠 18.747 秒，26 MHz 與 Vcore 的關閉計數仍為零。[電源交接離線測試](docs/network.md#replaying-ready-and-system-sleep)已涵蓋數據機啟動至 READY、喚醒中斷與兩次休眠。實機仍由原廠引導程式管理數據機供電。三條中斷設定已在手機核對。[電源域測試](docs/network.md#testing-serlks-md-power-callbacks-with-the-storage-owner)確認 Linux 電源管理回報成功仍可能有匯流排保護逾時。[RAM 觀測程式](docs/ram-window.md#observing-lk-power-without-taking-ownership)會在休眠前後比對數據機供電、隔離與匯流排保護，[實機量測](docs/ram-window.md#handset-lk-status-comparison)顯示休眠 19.619 秒前後狀態一致，兩項關閉計數仍為零。[被動掛接實測](docs/ram-window.md#passive-attachment-on-the-handset)通過兩次儲存讀回，休眠 19.151 秒，兩項關閉計數仍為零。已還原並核對兩項選單版。[UFS 釋放順序](docs/network.md#joining-modem-shutdown-to-ufs-release)與[數據機服務就緒檢查](docs/network.md#checking-the-helpers-before-modem-startup)已在隔離的 ARM64 虛擬機通過。[實機休眠](docs/power.md#passive-debian-entry-votes-on-the-handset)記錄到 13.587 秒 MCUSYS 休眠。[另一次平台讀回](docs/power.md#passive-profile-and-platform-readback)記錄到 17.982 秒，兩次的 26 MHz 與 Vcore 關閉時間都為零。第二次未能取得各 CPU 的變化量。後來一次[17.878 秒的量測](docs/power.md#paired-cpu-and-firmware-sleep-on-the-passive-handset)取得八個 CPU 的 state 5 回呼計數，兩項關閉時間仍為零。[同一輪的交接紀錄](docs/power.md#modem-and-apu-handshakes-on-the-passive-handset)顯示入睡和喚醒時主處理器均未要求數據機時鐘，仍有四組數據機相關振盪器請求。[離線故障測試](docs/network.md#checking-the-request-behind-each-protection-ack)已能識別狀態符合預期但匯流排保護寫入失敗的情況。

[被動掛接實測](docs/ram-window.md#handset-result-with-paired-clock-requests)顯示，入睡與喚醒時數據機側五路時鐘都有 FPM 請求，UFS 則沒有。兩次儲存讀回通過，26 MHz 與 Vcore 關閉計數仍為零。這次無法從韌體紀錄算出數據機睡眠時間。數據機仍由原廠開機程式管理。[後續測試](docs/ram-window.md#handset-attempt-with-separate-sleep-record-states)未能讀到結果，已還原兩項版並核驗。

[Serlk 獨立 RAM 測試](docs/network.md#diskless-serlk-modem-replay)使用不含 UFS 驅動的核心，在 ARM64 虛擬機中把兩個服務、模擬握手和休眠串在同一次開機內。模擬映像只含合成測試資料。[實機測試版](docs/network.md#attended-diskless-modem-handoff)另行打包，臨時保留 USB Rescue，結束後須由 Fastboot 還原 Debian 開機入口。[首次實測](docs/network.md#first-attended-boot-and-recovery)在 USB 傳輸前出現核心錯誤。第二次也在傳輸前停止。已還原開機分區並核對完整雜湊。[USB 檢查](docs/network.md#reusing-the-usb-lab)在虛擬機可重複執行。第三版實機在 USB 握手前重啟。[新版測試裝置樹](docs/network.md#isolating-the-combo-chip)停用 Wi-Fi、藍牙與共用控制器。這次實測發現 Python 在核心隨機數來源就緒前退出，導致核心崩潰。[新版啟動程式](docs/network.md#starting-pid-1-before-the-kernel-rng-is-ready)已通過無開機種子的虛擬機測試。實機已完成[兩輪 USB 檢查](docs/network.md#first-two-pass-return-on-the-handset)並自動回到 Fastboot。沿用同一測試版再啟動，實機數據機首次進入 [READY](docs/network.md#first-ready-on-the-handset)。核心偵測到時鐘仍在運作，於休眠入口中止。已還原並讀回完整開機分區。[第二輪實機測試](docs/network.md#first-result-on-the-original-cable)透過 USB 回傳結果，確認影片編碼時鐘 `venc_sel` 仍占用 `univpll_d5`。[下一輪實測](docs/network.md#preserving-a-cold-ven0)確認影片編碼電源域通過關閉狀態檢查，但休眠入口仍因 `univpll_d4` 忙碌而拒絕。[後續追蹤](docs/network.md#the-multimedia-infrastructure-clock)確認 `top_mminfra_sel` 仍有額外引用，當下 D5 未啟用。[三個電源域的檢查](docs/network.md#reporting-a-blocked-domain)在傳輸前停止。[全程接線的複查](docs/network.md#cable-only-policy-result)顯示 Linux 只把 MM_PROC_DORMANT 標為開啟。手機自動返回 Fastboot，還原後兩次完整讀回開機分區均與穩定版一致。[停用 RAM 版的閒置音訊節點後](docs/network.md#provider-sync-on-the-handset)，三個電源域都已關閉。後續測試在拔線後重啟，未取得休眠結果。[平台測試](docs/network.md#platform-test-on-the-handset)完成裝置關閉及恢復，未進入 CPU 休眠。[被動對照](docs/network.md#restart-after-unplugging-without-modem-startup)沒有傳輸資料或啟動數據機，拔線後也發生重啟。[CPU 閒置對照](docs/network.md#cpu-idle-on-the-handset)成功返回，韌體記錄 19.026 秒，兩項關閉計數仍為零。[主動對照](docs/network.md#ready-across-cpu-idle-on-the-handset)確認數據機在 19.018 秒 CPU 閒置前後均為 READY，數據機自身睡眠時間未知。深度休眠與蜂窩服務尚未驗證。

[唯讀 UFS 閒置對照](docs/power.md#passive-ufs-idle-control)已在實機完成 19.249 秒的 CPU 閒置。前後各五段 GPT 均相符。兩次取樣都沒有 UFS 的 26 MHz 請求，數據機請求仍在，兩項關閉計數均為零。
[完整休眠對照](docs/power.md#ufs-system-suspend-comparison)在拔線後重啟，未取得休眠結果。隨後接線讀到的 SPM 步驟碼 `0.1` 與先前正常開機相同，無法定位重啟。
[平台檢查](docs/power.md#ufs-platform-check-on-the-handset)已通過，入口取樣的八個電源域均已關閉，前後兩次 GPT 比對相符。這次在 CPU 入睡前返回，深睡仍待驗證。
[循序執行裝置回呼的對照版](docs/power.md#serial-device-callbacks-and-the-cpu-handoff)也在拔線後重啟，未取得 CPU 計數或韌體路徑。[接線診斷](docs/power.md#wired-cpu-handoff-probe)發現 GPU 未綁定驅動，電源域仍然開啟。手機已自動返回 Fastboot。[Panthor 對照版](docs/power.md#panthor-and-ufs-on-the-handset)已在實機完成一次 18.707 秒的系統休眠並喚醒。八顆 CPU 都有新的第 5 級紀錄，BL31 確認走系統休眠路徑，前後兩次 GPT 比對相符。數據機仍由原廠開機程式管理，26 MHz 和 Vcore 關閉時間均為零。

[接管數據機的獨立試驗](docs/network.md#ready-across-system-suspend)使用沒有 UFS 主機驅動的 RAM 核心。手機完成 18.817 秒系統休眠，數據機前後都處於 READY。數據機本身的休眠時間未知，兩次取樣都有 UFS 的 26 MHz 請求，兩項關閉計數仍為零。

[CCB 配置](docs/network.md#preparing-ccb-control-headers-before-handoff)已在實機核對，標頭寫入只在虛擬機驗證。[同次開機的時鐘紀錄](docs/power.md#clock-and-power-evidence-from-the-passive-handset)顯示入睡時計入十個已命名的時鐘，仍需確認對深睡的影響。[離線交接測試](docs/network.md#release-the-clock-before-publishing-ready)已在公布 READY 前檢查供電與 CCIF 時鐘回覆。[核心整合測試](docs/network.md#first-start-under-one-ufs-owner)使用模擬儲存與數據機硬體。[共享佇列測試](docs/network.md#delaying-shared-queue-writes)會等模擬的數據機停止存取，才初始化佇列。[傳輸測試](docs/network.md#draining-ccci-after-a-fault)已重現關閉後仍送出封包的情況，離線候選版能擋下該封包。蜂窩網路尚未測試。[感測器實驗版](docs/drivers.md#sensor-preflight)會導致實機反覆重啟，請勿刷入。

[側鍵滑鼠模式](docs/graphics.md#physical-pointer-buttons)已在實機確認左鍵、按住拖曳、右鍵與短按電源鍵。鍵盤觸控板[停用點按](configs/20-pointer)後仍能移動和捲動。移除 20 ms 輪詢後，實機已確認上方側鍵和電源鍵透過 [MT6363 原生中斷](docs/graphics.md#mt6363-key-interrupts)運作。下方側鍵沿用 GPIO。[兩次拔線短暫休眠](docs/power.md#battery-suspend-and-wake)分別由 RTC 鬧鐘和電源鍵喚醒。均未進入最低功耗狀態。測試機登入 GNOME 後可[短按電源鍵休眠](docs/graphics.md#idle-and-lock-defaults)，仍關閉自動休眠。[SSPM、MCUPM](docs/power.md#mcupm-time-base) 和 [UFS 保留狀態版](docs/power.md#ufs-retention-trial)均能定時喚醒。UFS 已通過解鎖前讀回檢查，入睡時也不再阻擋時鐘關閉。最低功耗狀態的累積時間仍為零，待機耗電待測。

[紅外線驅動](docs/drivers.md#infrared-transmitter)已在實機註冊，支援脈衝、載波和占空比控制，尚未實測發射和時序。[相機和 GNSS](docs/drivers.md#camera-and-gnss-compile-check)已通過離線補丁與部分編譯檢查。

[新版開機選單](docs/graphics.md#native-display-with-one-debian-entry)只保留 Debian 13 和 USB Rescue。原有 simpledrm 顯示選項保留在主機的三項回退映像。

[供電與 USB 角色測試](docs/power.md#handset-power-and-usb-results)在 Debian 入口啟用了 Linux 充電控制。手機可從電腦接收 5 V，也能與 PD 充電器協商到 9 V。手機可為外接 USB 鍵盤供電，並已確認能打字，換回電腦後再次出現 USB 登入提示。後續接回電腦，在 5 V 供電下量到 20 秒內淨增加 2 mAh。持續充電仍待驗證。

[顯示與輸入實測](docs/graphics.md)已確認主螢幕雙指觸控、鍵盤觸控板事件與背光調節。首次測試使用 simpledrm。[原生顯示版](docs/graphics.md#verified-native-display-boot)已登入 GNOME Wayland，主螢幕由 MediaTek DRM 驅動，Shell 已開啟 Panthor。移除強制完整重繪設定並重新登入後，已確認游標正常，沒有留下黑點。Mesa 26.3.3 在取得繪圖裝置權限後，已用 Mali-G615 完成繪圖和像素讀回。預設 Mesa 25.0.7 使用軟體繪圖。

加密根映像會帶入原生主螢幕的 [200% 預設縮放](docs/graphics.md#native-panel-scale)。實機的 GDM 登入畫面和 GNOME 桌面均已讀回 200%，可用空間為 720 × 720。使用者仍可自行調整。

[內建喇叭](docs/graphics.md#built-in-speaker-on-debian-13)已在實機播出 ALSA 測試音和 GNOME 桌面上的 Chrome 影片聲音。[內建麥克風](docs/graphics.md#internal-microphone-probe)已通過 ALSA 和 [PipeWire](docs/graphics.md#optional-desktop-input) 雙聲道收音與靜音測試，測後已將輸入靜音。聽筒、耳機和通話音訊尚未驗證。

實機已安裝 [Debian Stable GNOME 48](docs/graphics.md#debian-stable-desktop-preparation)，預設使用 [GDM 密碼登入](docs/graphics.md#installed-login-and-desktop-policy)，已在 simpledrm 版驗證鎖定、解鎖、登出、切回文字終端和鑰匙圈解鎖。UDisks 已確認略過所有內部 UFS 磁碟、分區及解密後的根裝置。

在手機上以 [1440 × 1440 虛擬螢幕](docs/graphics.md#wayland-compositor-and-gtk-on-the-handset)啟動 GNOME Shell，Mutter 已開啟 Panthor，GTK 4 視窗完成 32 次畫面回呼並確認使用 Mali-G615。之後在[實體面板試跑](docs/graphics.md#physical-panel-results)時已看到桌面，實體鍵盤可以輸入。在當時的 simpledrm 版本上，強制完整重繪後，游標經過留下的黑點消失。該次 GNOME Shell 開啟了 Panthor 並載入 Mesa 26.3.3。

[常駐開機選單](docs/graphics.md#installed-boot-menu)正常開機時倒數 3 秒後進入 Debian。倒數期間短按音量鍵會停止倒數並移動選項。第一次按確認鍵也會停止倒數，再按才啟動。仍須在手機上解鎖磁碟，可手動選 USB Rescue。最新核心已[修正 USB PHY 的 7 條重複註冊錯誤](docs/power.md#single-registration-on-the-installed-kernel)，保留全部除錯檔。

系統以 Debian Stable 和安全更新為基礎。裝置核心、模組、裝置樹與 initramfs 分開管理。
當 Stable 的套件確實缺少必要功能，且能測試升級和回退時，才考慮個別重建。

## 致謝與授權

感謝 [Debian](https://www.debian.org/) 和 Serlk 的
[Titan 2 核心](https://github.com/Serlk/titan2-linux)、
[啟動選單](https://github.com/Serlk/titan2-boot) 與
[工具](https://github.com/Serlk/titan2-tools)。
其他移植經驗見[復原方案比較](docs/recovery.md#recovery-and-linux-projects-compared-on-v010014)。

Tinux 原創程式和文件採用 [MIT + NO CLAUDE（MITNC-1.0）](LICENSE)。
這份自訂授權包含額外限制。第三方元件各自沿用原有授權。
分享結果前請閱讀[貢獻指南](CONTRIBUTING.md)和[隱私規則](SECURITY.md)。
