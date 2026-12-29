# Tinux 專案交接

[English](handoff.md) · [主機環境](getting-started.md) · [復原紀錄](recovery.md)

## 從這裡接手

上一次實機工作結束時，標準版 Titan 2 已從 A 槽進入原廠 Android。手機上沒有等待確認的安裝程序。當時的一次性授權已作廢，後來重建的映像只供離線核對。接手時請重新確認實際狀態。

目標是在 `userdata` 安裝一套 Debian 13 Stable（arm64）。保留原廠 Bootloader、Fastboot、GPT 和其餘分區，Debian 預設不掛載 Android 分區。一個 LUKS2 容器內用 Btrfs 的 `@` 放系統和家目錄，同層的 `@swap` 放 8 GiB 交換檔。預設主機名稱為 `Tinux`。首位使用者以自己的密碼使用 sudo，root 保持鎖定。磁碟和使用者只在初始設定時共用密語，日後改其中一個不會自動更新另一個。

安裝器會先[檢查來源映像的主機名稱](encryption.md#default-hostname)，舊版小寫名稱會在詢問帳號前被拒絕。這項檢查不影響安裝後自行更名。

常駐選單規劃為 Debian 和 USB RAM 救援。暫不做 Debian 雙槽或 Android 雙啟動。待冷啟動、充電和救援可靠後，再評估 Phosh、GNOME、定時快照和 zram。

## 證據和限制

| 驗證環境 | 已觀察到的結果 | 尚待驗證 |
| --- | --- | --- |
| [實機](../README.zh-Hant.md) | 全球 TEE 版 V01.00.14。六次接線啟動涵蓋 RAM、Debian、實體鍵盤、唯讀 UFS、救援盤點和雙入口預檢。 | 拔線冷啟動、充電和實機加密登入。 |
| [備份和恢復](recovery.md) | 23 個指定分區和五段 GPT 各讀兩次，測過還原 `boot_a`。 | 未做全機恢復，沒有驗證 B 槽可獨立啟動。 |
| [加密虛擬機](encryption.md#observed-results) | 合成 UFS 上的安裝、兩次磁碟開機、登入、sudo、交換檔和安裝中斷。 | 實機安裝傳輸、解鎖鍵盤、寫入和斷電行為。 |
| [USB 救援](rescue.md#handset-inventory) | 手機從 RAM 回報 `INVENTORY_OK`，成功盤點。 | 解鎖、讀取或修復損壞的實機加密系統。 |

後續正式安裝嘗試曾把臨時選單寫入 `boot_a`。主機端的操作審核拒絕了重啟和傳送授權的步驟。安裝器沒有啟動，未傳送安裝資料或授權。還原原機 `boot_a` 後，16 個開機分區、vbmeta 摘要、五段 GPT 和原始 `userdata` 最前面的 4096 bytes 均與嘗試前相符。當時 Bootloader 已解鎖，`init_boot_a` 也已因備份而修補。比對範圍沒有涵蓋整個 `userdata`，也不能證明手機回復出廠狀態。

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
