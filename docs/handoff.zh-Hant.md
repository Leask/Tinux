# Tinux 專案交接

[English](handoff.md) · [主機環境](getting-started.md) · [復原紀錄](recovery.md)

## 從這裡接手

標準版 Titan 2 已使用新版輸入流程完成安裝，機主確認看見 `TINUX_INSTALL_OK`。從實體按鍵回到 Fastboot 後，同機 A 槽已回報配對的 Debian 與 USB Rescue 常駐選單寫入成功並重啟。未獨立讀回 `boot_a`。請保留本輪常駐版映像的私有備份，其他輪次的映像預期不同的磁碟識別碼。一次性授權已消耗。請勿重新格式化或啟動 Android。

目標是在 `userdata` 安裝一套 Debian 13 Stable（arm64）。保留原廠 Bootloader、Fastboot、GPT 和其餘分區，Debian 預設不掛載 Android 分區。一個 LUKS2 容器內用 Btrfs 的 `@` 放系統和家目錄，同層的 `@swap` 放 8 GiB 交換檔。預設主機名稱為 `Tinux`。首位使用者以自己的密碼使用 sudo，root 保持鎖定。磁碟和使用者只在初始設定時共用密語，日後改其中一個不會自動更新另一個。

安裝器會先[檢查來源映像的主機名稱](encryption.md#default-hostname)，舊版小寫名稱會在詢問帳號前被拒絕。這項檢查不影響安裝後自行更名。

[新選單](graphics.md#native-display-with-one-debian-entry)只顯示 Debian 13（原生 DRM）和 USB Rescue。主機保留含 simpledrm 的三項回退映像。實機使用 GDM 與 GNOME，不做 Debian 雙槽或 Android 雙啟動。定時快照和 zram 留待後續。

首次磁碟開機時，機主已在手機解鎖磁碟並登入，確認主機名稱為 `Tinux`、一般帳號 UID 為 1000，`sudo id` 回報 UID 0。登入後的組合鍵仍待逐項確認，請看[實機紀錄](encryption.md#completed-handset-installer)。

新版支援[手動開啟 USB 登入](usb-login.md)，每次開機預設關閉。保留原先配對映像和更新版兩套紀錄。檢查舊版時要用對應的程式版本。不要為了升級 USB 工具重跑安裝器。

更新後已從 Mac 透過 [USB 終端](usb-login.md#handset-observations)登入實機，核對 LUKS2、兩個掛載點、交換檔與失敗服務數為零。優先釐清供電。當時裝置樹中的 MT6375 父節點與 SH366100 電量計都停用。後續電量計更新見下文。

實機已載入 [Debian SELinux 預設策略](selinux.md)，目前為 permissive。新安裝仍須另外部署。正常開機後先檢查 PID 1 的安全上下文，接著核對 USB 登入與交換檔的稽核事件。強制執行先在可拋棄的虛擬機測試，保留獨立救援入口。請勿發布稽核原始記錄。

第二次單獨更新 `boot_a` 時，加入[專用 GPT 讀取工具](encryption.md#delay-before-the-disk-passphrase)並保留手動 USB 登入。請分開保留本版、前一版 USB 選單與原始配對映像。新版 `crypto.tar` 必須包含 ARM64 版 GNU dd。舊映像用對應版本檢查，已更新的選單不應重複套用。

接手前先看[實機系統與驅動盤點](system-audit.md)。新登入已驗證 C.UTF-8。目前實測的 Debian 入口具備[電量計、LVTS 與 CPU 調頻](power.md#cpu-scaling-trial)、[修正版 Wi-Fi](network.md) 和 [USB 供電與角色切換](power.md#handset-power-and-usb-results)。目前的 [3 秒選單](graphics.md#installed-boot-menu)包含 USB PHY 修正，和修正前的 3 秒選單均已保留兩份核驗過的映像，供電版可供停用 GPU 時回退。最早的無線版在開機時會重設無線晶片一次。若要回到無 Wi-Fi 的版本，可用調頻版。

這台完成設定的手機在磁碟解鎖後會自動連線並啟動單一金鑰 SSH。登入前核對主機金鑰，登入後檢查 MT7921 逾時有沒有再出現。校準檔、網路設定與金鑰不可公開。USB 終端維持手動啟用。接線時可[直接重啟至原廠 Fastboot](usb-login.md#restart-directly-into-stock-fastboot)，仍須保留實體按鍵救援路徑。寫入新映像須另外取得授權。

本輪在同一次開機中測過電腦供電、固定 9 V PD、外接鍵盤打字與接回電腦後的 USB 登入提示。保留休眠充電關閉的設定。接回電腦後已量到電池短時間淨充電，9 V PD 下的淨充電仍需另外量測。已完成[全程拔線冷啟動](power.md#cold-boot-on-battery)，待機耗電、持續充電和 IPv6 端對端連線仍待驗證。請先核對[圖形與輸入](graphics.md)。GNOME 採用 Debian 13 穩定庫。

已在手機另裝可單獨選用的 Mesa 26.3.3，系統預設維持 25.0.7。實機已確認 Panthor 可用，只有測試程序暫時以 render 群組完成 Mali-G615 繪圖。後續已在 GNOME Shell 確認 Panthor 和 Mesa 26.3.3。已測過倒數自動進 Debian 和音量鍵停止倒數。保留磁碟解鎖及手動 USB 救援。[USB PHY 重複註冊](power.md#single-registration-on-the-installed-kernel)已修正，實機的 7 個除錯檔均保留，重複訊息為零。

實機已完成 [GNOME 套件和儲存規則設定](graphics.md#debian-stable-desktop-preparation)，保留文字登入和 SSH。啟動桌面前核對本機登入狀態和 UDisks 的 81 個內部裝置提示。

實機已完成 [GNOME Shell 與 GTK 4 的虛擬螢幕測試](graphics.md#wayland-compositor-and-gtk-on-the-handset)，[實體面板](graphics.md#physical-panel-results)能顯示桌面，實體鍵盤可用。早期的 simpledrm 版本改用完整重繪後，游標經過的黑點消失。GDM 已通過登入、鎖定、解鎖、登出和文字回退測試，並設為預設密碼登入。SSH 可用。已驗證短時間喚醒，維持關閉自動休眠。[舊版三項選單](graphics.md#native-display-with-a-simpledrm-fallback)保存在主機，實機選單已移除第三項 simpledrm。[原生顯示版](graphics.md#verified-native-display-boot)保留四項 Mesa 設定，已移除 `CLUTTER_PAINT`。重新登入後確認游標正常，沿用 GNOME 預設重繪方式。請保留兩版回退映像。另見[待補驅動](graphics.md#driver-inventory-after-the-first-trial)。

[音訊版首次開機](graphics.md#first-audio-boot)後，實機已確認 Chrome 可以透過[內建喇叭](graphics.md#built-in-speaker-on-debian-13)播放。暫時的 WirePlumber video-only 設定已移除。調整增益前核對 Titan2 UCM、軟體混音器、應用程式和系統各自的靜音狀態。切換設定前先暫停播放。保留原生顯示版及音訊版兩套映像。ALSA 和 [PipeWire](graphics.md#optional-desktop-input) 都已測得雙聲道收音，桌面輸入目前靜音。重新啟動並登入後，麥克風保持靜音，喇叭音量如前。尚未驗證語音清晰度與通話。

實機和後續加密根映像共用[主螢幕設定](graphics.md#native-panel-scale)。已從 GDM 登入畫面和返回後的使用者桌面分別讀到 200%。日後驗證請啟動真正的 GDM 登入畫面，鎖定桌面只會測到使用者設定。

## 驅動路線圖

[紅外線版](drivers.md#infrared-transmitter)已在實機開機，保留前一版兩項選單的 USB 修正版以便回退。已讀取發射能力，沒有發射。[感測器模組](drivers.md#testing-module-loading-without-a-device)、[數據機模擬測試](drivers.md#offline-modem-replay)與[相機及定位編譯](drivers.md#camera-and-gnss-compile-check)僅有離線結果。NFC 和背面螢幕可能共用 GPIO35，須先[辨識實際元件和電路](drivers.md#board-identification-before-powering-peripherals)。

[側鍵版](graphics.md#physical-pointer-buttons)將上方 Func1 對應為左鍵，下方 Func2 對應為右鍵。保留原來的紅外線版。只改裝置樹的版本只能用右鍵。[MT6363 按鍵中斷修正](graphics.md#mt6363-key-interrupts)在兩組按下和放開中斷就緒後完成一次 RCS 通知。實機從 Fastboot 重啟後，無輪詢版已收到 Func1 和電源鍵成對的按下及放開中斷。保留已核驗、鍵位相同的診斷版以便回退。若要還原成原始鍵碼，請先恢復觸控板點按。

無輪詢版拔線冷啟動後，兩鍵中斷均正常。[兩次短暫休眠](power.md#battery-suspend-and-wake)分別由 RTC 鬧鐘和電源鍵喚醒，實際休眠 29.036 和 16.579 秒。兩次的 26 MHz 時鐘與核心供電都未關閉。先核對[休眠深度](power.md#sleep-depth)再延長測試。維持關閉閒置休眠。登入 GNOME 後已選用[短按電源鍵直接休眠](graphics.md#idle-and-lock-defaults)，GDM 保留選單。準備休眠時和喚醒後三秒內的短按可能沒有反應。[SSPM 版](power.md#sspm-and-scmi)已通過一次 20 秒鬧鐘測試，實際休眠 17.619 秒，仍未進入最低功耗狀態。[MCUPM 版](power.md#mcupm-time-base)和 [UFS 保留狀態版](power.md#ufs-retention-trial)也各通過一次定時喚醒。實機目前在開放 userdata 寫入前等待 UFS 控制器休眠，再以直接讀取方式核對五段 GPT。請保留已簽署的回退映像。入睡時已無 UFS 時鐘阻擋，但 26 MHz 和核心供電仍未關閉。下一步[核對數據機請求](power.md#next-sleep-comparison)，先不強制關閉時鐘、不切換數據機供電、不遮蔽硬體請求。目前的 [CCCI 偵測版](network.md#passive-modem-probe)已通過一次開機及[一次拔線定時喚醒](power.md#passive-ccci-sleep-result)。入睡與喚醒時數據機均為 `lk-owned`，兩項關閉時間仍是零。保留前一版 UFS 映像供回退。實測數據機供電前先核對[原廠模組對 UFS 的依賴](network.md#modem-power-and-ufs)。此偵測版由原廠開機程式維持數據機供電，尚未測試入網。

用[完整驗收清單](drivers.md)追蹤標準版 Titan 2，這一輪排除 DisplayLink。保留已實測的三項藍牙版作為回退映像。每次只改一組可回退的功能，記下測試條件、實際結果與缺口。編譯通過、實機辨認、應用程式可用分開記錄。

1. **藍牙與操作體驗**。[藍牙](network.md#bluetooth-on-the-native-display-build)已完成手動綁定、同機地址比對、低功耗和傳統藍牙掃描，Wi-Fi 與 SSH 共存通過。已確認鍵盤背光及短震動。配對、重連和藍牙耳機測試延後，側鍵與完整鍵盤對照仍待驗證。
2. **收音和感測器**。[麥克風實測](graphics.md#internal-microphone-probe)包括五秒 ALSA 及獨立的桌面靜音和收音驗證。下一步驗證聽筒與 USB 音訊。[感測器實驗版](drivers.md#sensor-preflight)雖通過離線與加密虛擬機檢查，實機會反覆重啟，已用原廠 Fastboot 寫回前一版。保留模組設定，禁止重刷該實驗映像。重啟發生在選單倒數之後、首個 `UFS_OK` 之前。已核對回退核心與桌面。虛擬機重現驅動初始化順序問題，尚不能確定整機重啟的原因。[離線對照](drivers.md#checking-initialization-order-offline)確認調整後的驅動在缺少 SCP 時會停止註冊，未打包成手機映像。用[獨立的 SCP 測試](drivers.md#isolating-the-sensor-provider)分離驅動。實機再試前須能取得早期日誌，分別確認信箱、記憶體和韌體就緒訊號。
3. **蜂窩與定位**。配套的 [ModemManager 與外掛](network.md#arm64-plugin-baseline)已在 Debian 13 ARM64 隔離環境通過 10 組測試。套件安裝、升級與移除尚待測試。實機先測 SIM1 LTE，再測簡訊、雙卡、VoLTE 與 5G。GNSS 獨立評估。禁止撥打緊急電話測試。
4. **待機與網路**。先測耗電和短時間喚醒，再測各無線裝置的重連、熱點、Wi-Fi Direct、無線投影與 USB 網路分享。尚未通過前維持自動休眠關閉。
5. **相機和其餘硬體**。三顆鏡頭、影音編解碼、副螢幕、NFC、紅外線、FM、指紋分項處理。先核對通知燈是否為獨立元件。定位與指紋涉及原廠服務，先審查依賴與授權，維持磁碟解鎖方式。

## 證據和限制

| 驗證環境 | 已觀察到的結果 | 尚待驗證 |
| --- | --- | --- |
| [實機](../README.zh-Hant.md) | 全球 TEE 版 V01.00.14。六次接線啟動涵蓋 RAM、Debian、實體鍵盤、唯讀 UFS、救援盤點和雙入口預檢。 | 重複冷啟動、持續充電和桌面輸入。 |
| [備份和恢復](recovery.md) | 23 個指定分區和五段 GPT 各讀兩次，測過還原 `boot_a`。 | 未做全機恢復，沒有驗證 B 槽可獨立啟動。 |
| [加密虛擬機](encryption.md#observed-results) | 合成 UFS 上的安裝、兩次磁碟開機、登入、sudo、交換檔和安裝中斷。 | 實機輸入重試和安裝途中斷電的行為。 |
| [USB 救援](rescue.md#handset-inventory) | 手機從 RAM 回報 `INVENTORY_OK`，成功盤點。 | 解鎖、讀取或修復損壞的實機加密系統。 |

較早一次安裝嘗試曾把臨時選單寫入 `boot_a`。主機端的操作審核拒絕了重啟和傳送授權的步驟。安裝器沒有啟動，未傳送安裝資料或授權。還原原機 `boot_a` 後，16 個開機分區、vbmeta 摘要、五段 GPT 和原始 `userdata` 最前面的 4096 bytes 均與嘗試前相符。當時 Bootloader 已解鎖，`init_boot_a` 也已因備份而修補。比對範圍沒有涵蓋整個 `userdata`，也不能證明手機回復出廠狀態。

之後的[實機嘗試](encryption.md#hardware-boundary)已驗證安裝傳輸並到達本機帳號和密語輸入。第一次被拒後，另一次唯讀觀察確認原始登記區塊和 GPT 檢查通過。下一次拒絕發生在這次觀察之後。升級到新版安裝器後，手機再次檢查原始區塊和 GPT，才接收根映像並完成安裝。舊版共用的錯誤標籤無法判斷是否輸入有誤。

[新版輸入流程](encryption.md#correcting-input-before-installation)讓帳號和密語各有三次機會。初始密語可用 6 至 256 個可列印 ASCII 字元。建議使用較長的密語，避免短數字 PIN。三次限制僅適用於本次輸入。只在手機提示重新輸入時修正，不重新傳送授權。終端、來源檔案和暫存密鑰錯誤會直接停止。新版需要重建並核對安裝映像，不能只更換 Mac 的傳送程式。

## 第一次接手可以直接做的事

1. 先看[貢獻指南](../CONTRIBUTING.md)和[隱私規則](../SECURITY.md)。以下檢查不需手機、私人備份或網路。

   ```sh
   git status -sb
   git log -1 --oneline
   sh tools/check.sh
   ```

2. 調整加密安裝流程時，使用[QEMU 測試](encryption.md#reproduce-the-guest-checks)。每一組使用全新的合成磁碟。缺少輸入檔就記錄缺口，避免把前一次的測試報告當成新版本的結果。
3. 若持有私有映像，使用[離線核對工具](encryption.md#check-an-existing-board-pair)確認映像內的腳本與目前原始碼相符，再獨立檢查簽章。過期腳本也可能有有效簽章。
4. 先在合成磁碟重現[加密系統唯讀檢查](inspection.md#reproduce-on-synthetic-ufs)。這個實驗使用獨立選單，原有的實機 USB 救援仍只做盤點。已測過 LUKS 識別碼不符和傳輸內容損壞，兩者都在要求密語前停止。接下來可測試中途拔線及解鎖逾時，確認磁碟沒有寫入且正常關機。

## 進入下一輪實機工作前

重新核對機型、韌體、槽位、電量、實體 Fastboot 入口與同機備份。這版 Fastboot 曾拒絕免刷啟動，連 RAM 測試也曾需要暫寫 `boot_a`。若狀態不明、恢復材料不符或操作遭拒，先停下並說明。交接文件和舊測試紀錄不代表下一輪操作授權。

安裝器第一次覆寫註冊區塊時就已改動 Android 資料，之後即使 LUKS 建立失敗也一樣。無法判斷是否已寫入時，先保留證據並唯讀診斷。不要重試格式化、直接進入 Android 或假設只還原 `boot_a` 就夠了。原廠 Recovery 也依賴開機核心。

## 如何判定完成

實機需觀察到安裝完成，能用本機鍵盤解鎖、一般帳號登入並通過 sudo 驗證。再做第二次啟動，確認根子卷、swap 和本機名稱解析都保留。充電與拔線冷啟動要另外記錄。[英文版的檢查清單](handoff.md#what-would-close-the-milestone)列有開機後可在手機端執行的唯讀查詢。

只發布去識別化摘要。請勿公開帳號、密語、裝置識別碼、個人路徑、私有映像、原始日誌或個人資料的雜湊。

## RAM 供電對照

[被動掛接實測](ram-window.md#handset-result-with-paired-clock-requests)兩次儲存讀回均通過。入睡與喚醒時，兩個 INFRA 保護啟用位均為零，數據機側五路 FPM 請求都有置位，UFS 沒有。26 MHz、Vcore 關閉計數均為零。舊版的 `TINUX_LP invalid` 無法定位哪次取樣失敗。新版會分別顯示兩端的狀態，並依[原廠電源驅動](network.md#checking-the-request-behind-each-protection-ack)核對兩個 EMI 請求位。[後續實機測試](ram-window.md#handset-attempt-with-separate-sleep-record-states)未能讀到最後結果，無法判定休眠是否完成，也無法確認 EMI 和韌體取樣狀態。已還原兩項版並核驗。延長顯示及定期複查電池的版本只通過離線測試。請勿啟用之前的斷電映像。

[實機保護版](ram-window.md#handset-control-result)已通過。電池供電、加密磁碟未解鎖，休眠 19.061 秒，前後兩次 GPT 重讀成功。26 MHz 與 Vcore 的關閉計數均為零。該版只在喚醒時記下數據機資源請求，無法判定整段休眠期間的狀態。這次已還原兩項選單的 CCCI 偵測版，並以 SSH 核對原核心與系統狀態。

另一次[關閉數據機的 RAM 對照](ram-window.md#handset-shutdown-attempt)在拔線後黑屏。當時可能正在休眠，無法確認是否曾重啟。沒有確認最後完成的階段，也沒有可歸因的崩潰紀錄。無法確認數據機是否已斷電或系統是否已休眠。已用 Fastboot 還原兩項選單版，並透過 SSH 核對原核心、被動 CCCI、GNOME、UFS 重讀和 Btrfs 裝置錯誤計數。

請勿重試失敗映像。建置工具已拒絕產生該實機版本。新版保護測試已分別核對入睡和喚醒時的請求。維持數據機供電控制關閉，不啟動數據機、不讀 SIM、不註冊行動網路。

還原後已在實機通過 [CCIF 唯讀檢查](network.md#passive-ccif-preflight)。三區的空間及邊界均符合需求。六組時鐘沒有 Linux 引用，硬體閘門狀態仍未知。原廠模組使用的閒置請求與 Serlk 一致。主機與 ARM64 虛擬機已完成[首次接管模擬](network.md#offline-first-handoff)，原版 17 個情境，候選版 27 個情境。兩個後期故障中，UFS 已回報失敗並釋放鎖，數據機狀態仍停在 STARTING，且仍持有 CCIF 時鐘請求。後續的[復原模擬](network.md#partial-handoff-recovery)在主機和 ARM64 虛擬機通過 49 個情境。先前兩個故障都能結束在 FAILED，釋放一次時鐘請求。若韌體未確認釋放，仍會保留未完成標記。另有獨立的[校準請求測試](network.md#calibration-request-lifetime)，在單核心和四核心 ARM64 虛擬機各通過四個 KUnit 情境，尚未接入實際 UFS 或數據機。

[原廠模組檢查](network.md#ccif-clock-return-values)確認兩種時鐘操作都記錄回傳值，數值的實際含義尚未確定。[UFS 核心測試](network.md#ufs-runtime-pm-and-cancellation)在單核心和四核心 ARM64 虛擬機各通過 35 個情境，重現主控制器看似閒置時子裝置仍能喚醒。保留休眠狀態檢查供 RAM 診斷。校準改在合成裝置保持清醒時測試，已核對命令排空、取消與恢復派送。

[實機唯讀核對](network.md#handset-ufs-power-topology)確認五條 UFS 電源管理連結都存在，需從 `/sys/class/devlink` 讀取。這台手機缺少個別裝置的捷徑，先前只查捷徑會漏報。[合成裝置測試](network.md#active-wlun-admission)涵蓋 WLUN 引用、解除驅動綁定、移除與鎖衝突。兩種模擬情境中，驅動回報成功，但時鐘沒有開啟的證據，測試流程都拒絕放行。RAM 測試版改用驅動最後一次讀值，只有請求和回覆位都清零且連線進入 Hibern8，才承認時鐘已關閉。新版 RAM 保護測試已在實機通過這項檢查。下一步仍需驗證實際裝置移除、排空以外的等待上限與時鐘穩定性。實機測試結果未確認，不重試切換數據機電源。

[重啟調查](ram-window.md#checking-for-a-reset-after-recovery)已核對兩次還原開機。35 次 Debian 開機的 SPM 初始紀錄完全相同，沒有可歸屬到這次測試的崩潰紀錄。舊 RAM 測試可能早於 APU 自動初始化要求休眠。新版在提示拔線之前等候 APU 完成深度閒置，並在後續三處複查。新版核心完成 19 次虛擬開機。請先讀[電源域對照](network.md#runtime-pm-versus-modem-power)，保持數據機電源切換停用。

[新版 RAM 實測](ram-window.md#handset-guard-after-apu-initialization)在 APU 就緒後才提示拔線，休眠 18.747 秒，兩次 UFS 讀回都通過。26 MHz 和 Vcore 關閉計數與 `deepest` 均為零。數據機仍由原廠引導程式管理。Fastboot 已寫回兩項版，測試前後的完整 `boot_a` 雜湊均與兩份備份一致。已透過 SSH 核對原核心、加密掛載、交換檔及 GNOME，沒有殘留鬧鐘或失敗服務。

[離線交接測試](network.md#replaying-ready-and-system-sleep)已涵蓋電源域綁定、兩階段握手、READY 和連續兩次休眠。原版與候選版在主機和 Debian ARM64 虛擬機各通過 42 個合成情境。[核心電源管理測試](network.md#keeping-the-modem-domain-on-during-sleep)確認，僅持有執行期電源管理引用，仍可能在休眠期間斷電。Serlk 同時設定電源域的主動喚醒標記及裝置喚醒路徑。實機三條中斷與偵測版裝置樹相符，裝置喚醒已啟用，仍待驗證實際喚醒。

[電源域測試](network.md#testing-serlks-md-power-callbacks-with-the-storage-owner)已在虛擬機結合 Serlk 的驅動程式、Linux 電源域管理與模擬的 UFS 保護。Linux 裝置暫停成功仍可能有斷電逾時。確認位或 EMI 保護狀態讀取失敗、結果不一致時，模擬流程維持 UFS 保護。新版 RAM 測試會顯示[單次代碼](ram-window.md#recognizing-a-single-ram-test)、休眠返回及關機倒數，尚未在實機驗證。下一步需確認實際電源狀態，並處理系統與驅動狀態不一致時的復原。保留實機偵測版與兩份回退映像。仍不重試先前的關閉實驗，不在實機開啟數據機控制。

[RAM 觀測程式](ram-window.md#observing-lk-power-without-taking-ownership)沿用手動保護測試入口，在每次 UFS 讀回後檢查數據機電源請求、確認、隔離及三組匯流排保護。測試只比較休眠前後的清醒狀態。若出現 `md-status-before` 或 `md-status-after`，保留最後一組欄位及拒絕階段，還原兩項版。這次不會接管或重啟數據機。

[實機比對](ram-window.md#handset-lk-status-comparison)已通過。19.619 秒休眠前後，電源請求與確認都是 1，隔離和三組保護都是 0。進入和喚醒記錄都有數據機請求，兩個關閉計數與 deepest 仍為 0。已還原兩項版並比對整個 boot_a 和兩份回退檔。這組資料只代表兩個清醒時間點，不能推斷接管後可安全斷電。

[隔離位故障對照](network.md#checking-md-isolation-before-changing-power)只在無磁碟虛擬機執行。第一次接手時隔離位可能原本就已清除，事後讀值相符仍可能漏掉一次寫入錯誤。關閉時驅動可能已報錯，上層卻仍回傳成功。[CCCI 聯合測試](network.md#joining-ccci-to-the-provider-test)已涵蓋同步關閉、前一輪成功紀錄和另一個尚未釋放的電源引用，九個故障案例都在模擬飛航模式和時鐘操作前停下，保留儲存保護。實機尚無對應到每次電源切換的回報介面，暫不切換數據機供電。

[關閉工作佇列測試](network.md#cancellation-and-late-power-changes)已覆蓋取消先後順序、另一個使用者重新取得電源、過期通知、韌體回覆異常和時鐘操作失敗。只有持有者等工作結束並確認整個流程成功，才釋放模擬的 UFS 保護。取消時供電可能已改變。下一步仍須驗證最後檢查到切換完成期間的獨占控制，以及部分失敗後如何復原。[合成檔案測試](drivers.md#offline-modem-replay)與私人備份檢查分開進行，實機維持被動偵測。

[電源域通知測試](network.md#distinguishing-domain-notifications-from-hardware-state)已區分上電失敗回退和正常關閉，兩種情況都可能收到 OFF。手動選單的 [RAM MD attach](ram-window.md#attaching-the-modem-domain-without-switching-it) 只驗證被動掛接。電源控制器和通知程式都會阻止數據機切換，保留 PLL 和 UFS 保護。實驗核心已移除舊版關閉指令。保留兩份可開機的兩項版以便還原。

[實機掛接](ram-window.md#passive-attachment-on-the-handset)已通過兩次 UFS 讀回和定時喚醒。數據機請求仍在，兩項關閉計數均為零。還原後已核對兩份回退檔及實機整個 `boot_a`。下一步先離線驗證電源切換期間的控制權和失敗復原。主動啟動數據機仍待驗證。

[無磁碟核心測試](network.md#holding-the-domain-through-storage-release)已重現確認斷電後又被另一個工作喚醒。單一裝置的執行期電源管理保護加上電源域通知攔截能阻止這次競爭。在交還儲存前發現故障，模擬保護會保留。交還後才發現錯誤，則禁止再次釋放與啟動。[整合測試](network.md#joining-modem-shutdown-to-ufs-release)已用 Linux 實際的 UFS 釋放流程驗證鎖、佇列與最後一次電源管理釋放失敗。[檔案與 RPC 服務](network.md#checking-the-helpers-before-modem-startup)已在 ARM64 虛擬機回覆合成資料請求。硬體與校準資料都由測試環境模擬，部分切換失敗後如何安全恢復實體儲存仍待解決。

[Serlk 獨立 RAM 測試](network.md#diskless-serlk-modem-replay)已在無磁碟、無網路的 ARM64 虛擬機完成。兩個實際服務在模擬握手期間處理請求，隨後核對休眠與喚醒。另一次離線相容性檢查通過。同機校準資料不在測試包內。

[首次實機啟動](network.md#first-attended-boot-and-recovery)在 USB 傳輸前發生核心指令中止，未送出校準資料。Fastboot 已寫回原版，讀回整個開機分區並核對成功，Debian 與 GNOME 正常。請勿重用故障映像。第二輪也在傳輸前停止，還原後完整讀回正確。兩份失敗映像都停用。新的 [USB 檢查](network.md#reusing-the-usb-lab)可在一次 RAM 啟動內重查三次，預設不傳送校準資料。批次間保留穩定版，確認實際回到 Fastboot 後才可換版，批次結束再還原核驗。新一輪須更新一次性識別值，重新核對兩份回退檔並取得操作確認。實機的舊數據機能否停止寫入共享記憶體、UFS 是否安全和深睡效果都仍待確認。

[實機量測](power.md#passive-debian-entry-votes-on-the-handset)記錄到一次 13.587 秒的 MCUSYS 休眠。電源管理器在入睡前採納了數據機的八項請求，其他裝置也在請求資源。26 MHz 與 Vcore 的關閉計數仍為零。[校準封包測試](network.md#calibration-packets-and-ambiguous-delivery)已在無磁碟虛擬機驗證跨封包的鎖定和回覆遺失處理，實機韌體是否需要這個操作碼還不確定。[啟動流程測試](network.md#release-the-clock-before-publishing-ready)已涵蓋五處電源讀回失敗、時鐘回覆不明和握手逾時，失敗後拒絕重試。[核心整合測試](network.md#first-start-under-one-ufs-owner)已在同一個 UFS 保護範圍內執行電源驅動與數據機狀態機。[共享佇列測試](network.md#delaying-shared-queue-writes)等模擬的數據機停止存取才寫入。[競爭寫入模擬](network.md#a-peer-write-between-two-checks)重現了檢查間隔內的三筆寫入，獨佔模型可阻擋這三筆。實機尚無法保證整段寫入期間獨佔記憶體，離線物件仍拒絕啟動。[同次開機的核心紀錄](power.md#clock-and-power-evidence-from-the-passive-handset)已核對。入睡時有十個已命名的時鐘被計入，BL31 沒有列出 PERI 或硬體時鐘阻擋項目。MFG0 的回覆差異仍待確認。請保留原有遮罩。佇列重新啟動後偵測到故障仍能阻止握手，但實際磁碟已送出的請求無法撤回，[傳輸測試](network.md#draining-ccci-after-a-fault)重現了關閉後仍寫入佇列的時序，候選版已擋下該封包。[另一次平台讀回](power.md#passive-profile-and-platform-readback)記錄到 17.982 秒，兩項關閉計數仍為零。15 項低功耗參數均符合預設值，未取得逐核心差值。後來一次[配對量測](power.md#paired-cpu-and-firmware-sleep-on-the-passive-handset)取得八個 CPU 的 state 5 回呼計數，MCUSYS 共 17.878 秒，兩項關閉時間仍為零。以此為被動對照。

[交接紀錄](power.md#modem-and-apu-handshakes-on-the-passive-handset)來自同一次休眠。入睡及喚醒時，主處理器均未要求數據機時鐘，振盪器仍有四組數據機相關請求，APU 的 ARE ACK 也為高。這兩次讀值無法證明整段休眠期間的狀態。[離線核心測試](network.md#checking-the-request-behind-each-protection-ack)在核對保護寫入、啟用位和回覆後，五種關閉故障都能在隔離前停止。另五種上電故障被識別時，供電命令已送出。狀態不明時必須繼續阻止 UFS 傳輸，實機復原方法仍待驗證。ARM64 離線編譯版與 KUnit 現在共用[隔離位即時讀回](network.md#checking-md-isolation-before-changing-power)。兩個判定舊數據機能否繼續寫入的檢查仍保留阻止啟動的預設值。

[CCB 配置](network.md#preparing-ccb-control-headers-before-handoff)已核對，實際標頭寫入僅在無磁碟虛擬機測試。後續請保留量測失敗階段，`--last-seq` 只能補讀同次開機的平台紀錄。[退出測試](network.md#closing-exception-work-at-driver-exit)已涵蓋 Linux 端的例外工作。數據機端的 DMA、驅動移除和供電切換失敗後的復原仍待驗證。保留被動偵測、兩份回退檔與原有兩項選單。安裝版仍只做被動偵測，尚未驗證行動網路。

獨立的 RAM 測試曾在實機達到[數據機 READY](network.md#first-ready-on-the-handset)，但休眠入口因時鐘忙碌而中止。[後續追蹤](network.md#the-multimedia-infrastructure-clock)找到 `univpll_d4` 到 `top_mminfra_sel` 的路徑。[全程接線的診斷](network.md#cable-only-policy-result)回報 `001`，Linux 顯示 VEN0 和 VDE0 關閉，MM_PROC_DORMANT 開啟。這次未傳送韌體或校準資料，也未接管數據機或嘗試休眠。手機自動返回 Fastboot，主機還原穩定版 `boot_a` 後兩次完整讀回均相符。本輪已結束。[新診斷版](network.md#checking-the-handoff-to-linux-power-management)只在 RAM 測試環境停用缺少驅動的音訊控制器及音效卡。[實機核對](network.md#provider-sync-on-the-handset)確認控制器已同步，三個子域都關閉。還原後兩次讀回均相符。後續 RAM 傳輸成功一次，拔線後重啟，沒有可核對的休眠結果。再次開機沒有重傳。[平台檢查](network.md#platform-test-on-the-handset)已驗證裝置關閉與恢復，沒有可用的前次開機記錄。手機自動回到 Fastboot。[被動對照](network.md#passive-cpu-sleep-control)沒有傳輸或啟動數據機，拔線幾秒後也重啟，未能確認最後階段。已核對 Fastboot。[CPU 閒置對照](network.md#cpu-idle-on-the-handset)在 19.026 秒後返回。入睡和喚醒時，SPM 都採納 UFS 和數據機的 26 MHz 請求，兩項關閉計數均為零。已再次確認 Fastboot。[數據機 READY 對照](network.md#ready-across-cpu-idle-on-the-handset)在 19.018 秒後返回。數據機入睡前清醒，恢復後仍為 READY，無可核對的數據機睡眠時間。操作者已回到原廠 Fastboot，主機核對同機、原埠和 A 槽。當時的選單只有救援和 RAM MD ready。保留共用電源域、顯示和時鐘保護設定。

另一個[唯讀 UFS 閒置對照](power.md#passive-ufs-idle-control)保留原廠開機程式對數據機的控制。實機閒置 19.249 秒後返回，兩次 GPT 讀回通過，UFS 的 26 MHz 請求在前後取樣均已消失，數據機請求不變。主機已確認手機自動回到原廠 Fastboot。當時的暫時選單為救援和 RAM UFS idle。

[完整休眠對照](power.md#ufs-system-suspend-comparison)在拔線後重啟，沒有收到結果，請勿重跑。另經同意保持接線重啟一次，讀到 [SPM 步驟碼 0.1](network.md#reading-the-spm-probe-after-a-restart)，與先前 35 次 Debian 開機相同，無法定位重啟。主機已驗證手機自動回到原埠 Fastboot，仍為 A 槽。

[UFS 平台檢查](power.md#ufs-platform-check-on-the-handset)已在實機通過。兩次 GPT 比對相符，入口取樣的八個電源域均已關閉。這次在 CPU 入睡前返回，沒有深睡計數。主機確認手機自動回到原埠 Fastboot，仍為 A 槽。最後核對的選單只有 USB Rescue 和 RAM UFS platform。進 Debian 前須還原已驗證的穩定版開機映像。下一步查 CPU 與韌體交接及喚醒初期，重啟原因尚未確定。
[循序對照版](power.md#serial-device-callbacks-and-the-cpu-handoff)採用 Serlk 診斷工具的裝置回呼順序，須使用獨立選單與 USB 協定，保留原廠數據機管理。
