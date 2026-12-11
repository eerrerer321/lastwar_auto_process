# LastWar 日常自動化

這個專案使用螢幕截圖與圖片模板比對，自動處理 LastWar 的日常操作，例如參加集結、幫助盟友、分批治療與採集。

## 執行環境

- Windows
- Python 3
- 依賴套件列在 `requirements.txt`

第一次使用前安裝依賴：

```bat
py -3 -m pip install -r requirements.txt
```

如果系統沒有 `py -3`，可改用：

```bat
python -m pip install -r requirements.txt
```

## 啟動方式

先檢查 Python 與依賴是否可用：

```bat
start_dailywork.bat --check
```

開啟操作視窗：雙擊 `start_dailywork.vbs`（全程不出現命令視窗）。也可以執行：

```bat
start_dailywork.bat
```

1. 勾選要啟用的功能（包含集結、幫助盟友、治療、採集、狩獵、捐獻與基地監測）。
2. 在參數分頁手動填入數值；時間單位皆為秒，擷取範圍單位為像素。
3. 按「執行」，操作視窗會自動最小化到 Windows 工作列。
4. 要停止時，從工作列還原視窗，按「停止」。關閉操作視窗也會先停止腳本。

執行期間設定會鎖定，停止後可修改並重新執行。錯誤輸入會在執行前提示；執行紀錄顯示於視窗下方。
按「儲存為預設」會先驗證所有參數，再把功能開關與參數存到程式旁的 `dailywork_settings.json`（打包成 exe 時存在 exe 旁），之後開啟視窗會自動載入；沒有存過或檔案損毀時使用 `DailyWork.py` 的預設值。要恢復程式預設，刪除該檔即可。畫面範圍可在「畫面」分頁調整，但既有圖片 ROI 仍採螢幕絕對座標。

### 圖片搜尋範圍（「範圍」分頁）

主迴圈每一輪都會比對幫助盟友、分批治療、領取治療（一般／8 級）、退出遊戲、集結提醒、基地這幾張圖。沒設搜尋範圍的圖要搜整個畫面，是主迴圈變慢的主因（前五張預設就是全畫面），框出一小塊範圍可以大幅加速。

1. 到「範圍」分頁，按某張圖的範圍欄位。
2. 中控台會先藏起來，截一張目前的畫面全螢幕顯示：綠框是目前偵測到這張圖的位置（畫面上有的話），藍虛線是目前的範圍。提示列左邊會放大顯示「要框的圖」，也就是程式實際拿來比對的那張圖，照著它在畫面上找位置；提示列預設在上方，若會蓋住綠框或藍虛線就改到下方。
3. 用滑鼠拖曳框出這張圖可能出現的範圍，放開就完成；Esc 或右鍵取消。範圍至少要比圖示本身大，建議大一圈，容納視窗偏移。
4. 「清除」按鈕會取消範圍（連程式內建的也取消），改回搜尋整個畫面。
5. 按「儲存為預設」保留，按「執行」套用（對應 `DailyWork.py` 的 `CUSTOM_IMAGE_ROIS`，優先於程式內建的 `IMAGE_ROIS`）。

範圍是螢幕絕對座標，遊戲視窗搬了位置就要重新框。
介面使用 Python 內建 Tkinter，不需新增 pip 套件。`start_dailywork.bat` 檢查通過後會用 `pyw`／`pythonw` 開啟介面，不會留下命令視窗（批次檔本身的視窗只會短暫閃一下就關閉）；缺少套件時則會停在命令視窗顯示提示。`start_dailywork.vbs` 會以隱藏模式（`--hidden`，不暫停）執行同一個批次檔，因此連閃一下都沒有；檢查失敗時改跳出提示框，請改執行 `start_dailywork.bat` 查看詳細訊息。

若要使用原本無操作介面的模式：

```bat
python DailyWork.py --console
```

命令列模式可按 `Ctrl+C` 停止。

要打包成單一 exe（icon 內嵌、不開命令視窗）時，執行 `build.bat`，成品在 `dist\DailyWork.exe`。exe 版只有操作介面；因為沒有命令視窗，不要用 `--console` 啟動 exe。

> 注意：程式已關閉 PyAutoGUI 的滑鼠角落緊急停止機制，避免滑鼠經過螢幕左上角時誤停。

## 主要行為

程式會擷取 `MONITOR_REGION` 設定的畫面範圍，使用 `icon/` 內的圖片模板進行比對。預設比對門檻為 `0.80`，模板會以 95%、100%、105% 三種縮放倍率比對（`TEMPLATE_SCALES`）。用介面執行時，「一般」分頁的「模板倍率」填下限與上限，程式每隔 1% 比對一次（例如 0.95～1.05 共 11 種）。倍率越多主迴圈越慢（實測每輪 3 種約 0.8 秒、11 種約 1.9 秒、21 種約 4.1 秒），所以上下限最多相差 0.4。確定、頭像驚嘆號、聯盟標籤這幾張圖有各自的倍率，不受這個設定影響。

## 功能開關

操作視窗可直接勾選功能；預設開關集中在 `DailyWork.py` 頂端。Python 布林值請使用 `True` / `False`。

- `ENABLE_TAKEMYHEAL_DETECTION`：啟用 `takemyheal.png` 普通偵測
- `ENABLE_TAKEMYHEAL8LV_DETECTION`：啟用 `takemyheal8lv.png` 普通偵測
- `ENABLE_HELP_DETECTION`：啟用 `help.png` 普通偵測
- `ENABLE_EXIT_GAME_DETECTION`：啟用 `退出遊戲.png` 普通偵測
- `ENABLE_RALLY_SEQUENCE`：啟用集結序列
- `ENABLE_HEAL_SEQUENCE`：啟用治療序列
- `ENABLE_GATHER_SEQUENCE`：啟用採集序列
- `ENABLE_HUNT_ZOMBIE_SEQUENCE`：啟用狩獵金幣小殭屍序列
- `ENABLE_BASE_MONITORING`：啟用基地監測
- `ENABLE_DONATE_SEQUENCE`：啟用同盟捐獻序列
- `ENABLE_MINISTER_REVIEW_SEQUENCE`：啟用審核部長序列

### 一般圖片點擊

一般偵測清單：

- `takemyheal.png`
- `takemyheal8lv.png`
- `help.png`
- `退出遊戲.png`

每張圖有獨立 3 秒冷卻。偵測到圖片後會二次確認，兩次都達到門檻才點擊圖片中心。

序列內標示的 `2 秒內`、`3 秒內`、`10 秒內` 都是最大等待時間；一旦偵測到目標圖片會立即點擊，不會等滿秒數才執行。
序列內的輪詢間隔由 `SEQUENCE_POLLING_INTERVAL` 控制，點擊後短暫緩衝由 `SEQUENCE_AFTER_CLICK_DELAY` 控制。

### 基地監測

每 10 秒檢查一次 `基地.png`。如果連續 5 次未偵測到基地，就按一次 `ESC`，並重置計數。

基地監測不會阻擋同一輪後續偵測。

### 集結序列

觸發條件：偵測到 `集結提醒.png` 後等待 `RALLY_ENTRY_DELAY` 設定秒數，再次偵測仍存在才進入序列。

流程：

1. 偵測到 `集結提醒.png`
2. 等待 `RALLY_ENTRY_DELAY` 設定秒數後再次確認 `集結提醒.png` 仍存在
3. 點擊 `集結提醒.png`
4. 3 秒內尋找並點擊 `加入集結+.png`
5. 2 秒內尋找並點擊 `出征確定.png`
6. 如果找不到出征確定，會嘗試連續偵測 `返回.png`
7. 序列超過 8 秒未正常結束時按 `ESC`

集結序列結束後 10 秒內不會再次進入。

### 治療序列

觸發條件：偵測到 `startmyheal.png`。

流程：

1. 點擊 `startmyheal.png`
2. 2 秒內尋找並點擊 `confirmheal_PC.png`
3. 2 秒內尋找並點擊 `lookforhelp.png`

治療序列結束後 5 秒內不會再次進入。

### 採集序列

每 1 分鐘檢查一次進入條件。以下條件成立就進入採集序列：

- 偵測到 `基地.png`，且未偵測到 `出征隊列.png`

流程：

1. 點擊 `尋找.png`
2. 點擊 `選擇採集.png`
3. 2 秒內若偵測到 `灰色金礦.png` 就點擊，否則跳過
4. 同時偵測 `減號.png` 與 `加號.png`，點擊兩者水平距離由左到右 60% 的位置
5. 點擊 `搜索.png`
6. 點擊 `十字鎬.png`
7. 點擊閒置隊伍，`閒置三隊.png` 優先於 `閒置二隊.png`
8. 點擊 `出征確定.png`

除灰色金礦可跳過外，任何必要步驟在設定時間內偵測不到需要的圖片，都會按 `ESC` 並結束採集序列。一般步驟使用 `GATHER_STEP_TIMEOUT`，搜索後結果、閒置隊伍與出征確認等較慢畫面使用 `GATHER_SLOW_STEP_TIMEOUT`；十字鎬後到閒置隊伍頁面的固定緩衝則使用較短的 `GATHER_FAST_STEP_DELAY`。

### 狩獵金幣小殭屍序列

每 1 分鐘檢查一次入口。偵測到 `體力108.png` 就進入狩獵金幣小殭屍序列。

流程：

1. 點擊 `基地.png`
2. 點擊 `世界.png`
3. 將滑鼠移動到螢幕中央，向下滾動 15 段，每段間隔 0.2 秒
4. 2 秒內若偵測到 `縮小15段後金幣殭屍.png` 就點擊並繼續；若沒有偵測到，就點擊 `世界視角基地.png` 並結束序列
5. 10 秒內同時偵測 `特殊事件.png` 與 `每日任務.png`，點擊兩圖中心點連線的 50% 位置
6. 點擊 `攻擊按鈕.png`
7. 2 秒內若偵測到 `閒置三隊.png` 或 `閒置二隊.png` 就先點擊，三隊優先；若沒有偵測到就跳過
8. 點擊 `出征確定.png`

除「縮小15段後金幣殭屍」可走返回基地分支外，任何步驟 2 秒內偵測不到需要的圖片，都會按 `ESC` 並結束狩獵序列。

### 同盟捐獻序列

每 `DONATE_INTERVAL` 秒執行一次（預設 7200 秒＝2 小時）；開始執行後的第一個空檔會先跑一次。

流程：

1. 點擊 `同盟.png`
2. 點擊 `同盟科技.png`
3. 點擊 `推薦科技.png`
4. 偵測 `捐獻.png` 或 `捐獻500.png`（任一張即可），按住 `DONATE_HOLD_SECONDS` 秒（預設 5 秒）
5. 放開後等待 `DONATE_AFTER_HOLD_DELAY` 秒，再連按 `DONATE_ESC_COUNT` 次 `ESC`（預設 4 次，間隔 `DONATE_ESC_INTERVAL` 秒）離開

任何步驟在 `DONATE_STEP_TIMEOUT` 秒（預設 2 秒）內偵測不到需要的圖片，都會按 `ESC` 並結束捐獻序列；中途結束也會重新計時，下次同樣等滿間隔。到期時若其他序列正在執行，會在該序列結束後的第一個空檔補做，不會被跳過。

### 審核部長序列

觸發條件：主畫面左上角頭像的左上出現驚嘆號（有部長申請時才會出現），主迴圈每一輪都檢查；沒有驚嘆號就略過。跑完一次後 `MINISTER_REVIEW_COOLDOWN` 秒內不再進入（預設 180 秒＝3 分鐘）。驚嘆號會跳動，這張模板的縮放倍率放寬到 85%～115%（`TEMPLATE_SCALE_OVERRIDES`）。圖片放在 `icon/審核部長序列/`。

流程：

1. 點擊左上角 `頭像.png`
2. 點擊 `伺服器1194.png`
3. 找部長卡左上角的 `部長驚嘆號.png`，點擊該部長卡
4. 點擊 `列表.png` 開啟官員申請
5. 依審核模式（介面「部長」分頁選擇，`MINISTER_REVIEW_MODE`）逐一處理申請者；打叉後會按 `確定.png`：
   - 黑名單（`blacklist`，預設）：聯盟在 `拒絕聯盟/` 打叉，其餘一律打勾
   - 白名單（`whitelist`）：聯盟在 `放行聯盟/` 打勾，其餘一律打叉
   - 黑白名單（`both`）：`拒絕聯盟/` 打叉、`放行聯盟/` 打勾，其餘不處理、留在列表上

   處理完的人會從列表消失、下一位遞補上來，所以一直判斷同一列，直到列表清空。黑白名單模式中，不處理的人會留在上方，程式改看下一列（列距 `MINISTER_ROW_PITCH`）。如果畫面上 `MINISTER_VISIBLE_ROWS` 列都不處理，就停止，剩下的留給你手動處理。這些人還在，驚嘆號就不會消失，冷卻時間過後會再進來檢查一次。

   判斷聯盟前要先等列表停止滑動。之後每 `MINISTER_TAG_CONFIRM_INTERVAL` 秒（0.5）看一次，連續 `MINISTER_TAG_CONFIRM_COUNT` 次（3）打勾鈕位置和聯盟都一樣才點，避免公告突然蓋住聯盟標籤時判錯。看了 `MINISTER_TAG_CONFIRM_MAX_SAMPLES` 次都湊不到連續一致，就不點並停止審核這個職位。遮擋超過約 1 秒的話，會被當成沒有聯盟代號（不在任何名單），依模式打勾、打叉或略過。
   - 例外：驚嘆號在左上角的副總統卡時，申請一律打叉，不看聯盟（範圍由 `MINISTER_VICE_PRESIDENT_REGION` 設定）
6. 按 2 次 `ESC` 回部長總覽，還有其他驚嘆號就重複步驟 3～5（已處理過的職位不會再進去）
7. 每 `MINISTER_ESC_INTERVAL` 秒按一次 `ESC` 回到主畫面（從申請列表算起共 4 下）

#### 聯盟辨識：OCR 為主、標籤圖備援

申請者名字前的「[聯盟代號]」先用 Windows 內建的 OCR（`Windows.Media.Ocr`，系統自帶、不用安裝）讀成文字再比對名單，跟視窗大小、名字長短造成的縮放無關。讀不出來或讀到的不在名單，才改用標籤圖比對；兩種任一認出名單內的聯盟就算。

- Python 沒有 WinRT 套件，所以程式會開一個背景的 PowerShell 程序負責 OCR（不會跳出視窗），每次讀取約 20ms。
- 同一列名字會放大成 3、2、4 倍各讀一次（`MINISTER_OCR_SCALES`）：Windows OCR 偶爾在某個倍率整個漏掉標籤，實測「[FZO] S mid」放大 3 倍只讀到「S mid」。任一倍率讀到拒絕玩家或名單內的聯盟就算。
- OCR 常把右括號讀成 1、l、I、J，左括號讀成「(」：程式取左括號後到空白的那段，固定去掉最後一個字，並把容易認錯的字視為同一個（0/O、1/I/l、8/B/g、5/S、2/Z），大小寫不分，最後要和名單**完全相同**才算，不接受「包含在內」。
- OCR 啟動失敗或逾時（`MINISTER_OCR_TIMEOUT`），這次執行就只用標籤圖，紀錄會顯示原因；`MINISTER_OCR_ENABLED = False` 可關掉 OCR。
- 實測（真實申請列＋整個視窗縮放 0.93～1.07 倍＋長名字整行縮到 0.7 倍＋視窗偏移，共 266 例）：OCR＋標籤圖全對；只靠 OCR 252 例正確，其餘都是「讀不出來」，沒有一次認成別的聯盟。
- 每次判斷的紀錄會寫出依據，例如「屬於放行聯盟 ZMbY（OCR 讀到 [ZMbY]）」或「不在放行名單（OCR 讀到 [flp9]）」。

#### 聯盟名單

介面「部長」分頁的「黑名單聯盟」「白名單聯盟」可以點開勾選：
- 選單列出所有已截圖的聯盟，以及打字新增的代號。一個聯盟只會在一份名單，勾到另一份會自動移過去；取消勾選就是兩份都不放。
- 選單下方「新增代號」可以直接打聯盟代號（3～4 碼英文或數字）加入，**不用截圖**；這種聯盟只靠 OCR 辨識。和已有聯盟在 OCR 眼中分不出來的代號（例如已有 Yan8 又加 YanB）會被擋下。
- 按「儲存為預設」會記住勾選與新增的代號；勾選結果對應 `DailyWork.py` 的 `MINISTER_ALLIANCE_CHOICES`，按「執行」時套用。

標籤圖放在 `icon/審核部長序列/` 底下兩個資料夾，資料夾決定沒勾選過時的預設名單：黑名單 `拒絕聯盟/`（BTFC、Clwn），白名單 `放行聯盟/`（Yan8、OppA、ZMbY、NZM、NEX4）。一張圖代表一個聯盟標籤，例如 `BTFC.png` 是「[BTFC]」，檔名就是聯盟代號。

標籤圖請從電腦版真實的申請列表裁切。其他畫面字形不同，做出來的圖匹配度不夠：
- 名片等畫面的字是細體，申請列表是粗體。從名片合成的 `[Clwn]` 實測只有 0.76，達不到門檻。
- 手機版字距不同，手機截圖縮小後的 `[ZMbY]` 只有 0.53。

名字太長時，遊戲會把整行「[標籤] 名字」縮小塞進欄位（實測 `[ZMbY] Faisal Al shammari` 縮成約 0.9 倍），名字短時標籤則是原尺寸，可能比裁圖時大（實測 `[ZMbY] Nooouf11` 是模板的 1.11 倍）。所以聯盟標籤圖用 `MINISTER_TAG_SCALES`（0.7～1.25 倍）比對。搜尋範圍只看標籤那一塊，以打勾鈕位置為基準，視窗偏移時會跟著移動。

#### 拒絕玩家（指定的人不分聯盟都打叉）

介面「部長」分頁的「拒絕玩家」欄位填玩家名字，多個用逗號（全形、半形都可）或頓號分隔，例如 `Mr KuMqUaT pAnTs`。審核時 OCR 讀到這些名字就打叉，**比聯盟判斷優先**：就算他的聯盟在白名單、或換到別的聯盟，在任何審核模式都一樣拒絕。

- 比對不分大小寫，忽略空白與符號，容易認錯的字比照聯盟代號視為同一個；整列文字裡有一段和名字相似度達 `MINISTER_PLAYER_MATCH_RATIO`（0.85）就算，所以 OCR 讀錯一兩個字、名字太長換行也認得出來。
- 只能靠 OCR 認，OCR 只讀英文：名字至少要有 `MINISTER_PLAYER_MIN_LENGTH`（4）個英文或數字，太短或中文名字會在按「執行」時擋下。OCR 不能用時這些人會照聯盟名單處理，啟動紀錄會警告。
- 紀錄會寫出依據，例如「是拒絕玩家 Mr KuMqUaT pAnTs（OCR 讀到「[FZO] Mr KuMqUaT pAnTs」，相似度 1.00）」。
- 按「儲存為預設」會記住名單；對應 `DailyWork.py` 的 `MINISTER_BLOCKED_PLAYERS`，按「執行」時套用。

目前模式需要的名單一個聯盟都沒有時，介面會擋下「執行」並提示；略過介面直接執行引擎時，序列會自動停用，避免把所有人都打勾或打叉。

每一次點擊都要等目標連續兩次截圖位置不變（彈窗放大、列表滑動動畫已結束）才點，且兩次點擊至少間隔 `MINISTER_CLICK_INTERVAL` 秒。任何步驟在 `MINISTER_STEP_TIMEOUT` 秒內偵測不到需要的圖片，會依目前開到第幾層按對應次數的 `ESC` 退回主畫面。打叉只會點「同一列有打勾」的那顆，避免誤點內政部長頁自動上任列表的移除鍵。

## 偵測優先順序

每一輪主迴圈的順序如下：

1. 基地監測
2. 審核部長序列（頭像有驚嘆號時最優先；其他序列正在跑時，等它結束後的下一輪就會補跑）
3. 集結序列
4. 治療序列
5. 採集序列
6. 狩獵金幣小殭屍序列
7. 同盟捐獻序列
8. 一般圖片點擊

集結、治療、採集、狩獵、捐獻、審核部長序列執行期間不會進行其他偵測；序列結束後進入下一輪主迴圈。

## 圖片模板

所有模板圖片都放在 `icon/`，依用途分在子資料夾（例如 `icon/集結序列/`、`icon/共用/`）。如果遊戲 UI 有更新、解析度改變或辨識不穩，優先更新對應圖片。

新增或替換模板時，請保持檔名與 `DailyWork.py` 內設定一致。

要新增序列或重新裁模板時，可以用 `click_recorder.py` 錄一次手動操作：每次按下滑鼠左鍵的瞬間會擷取整個畫面並記下座標，`F8` 只截圖、`F9` 結束，輸出在 `recordings/`（不進版本控制）。

```bat
python click_recorder.py --delay 3
```

## 常見調整點

- `THRESHOLD`：圖片匹配門檻
- `TEMPLATE_SCALES`：模板縮放倍率（介面填下限～上限，每 1% 一種）
- `MONITOR_REGION`：螢幕擷取範圍
- `INDIVIDUAL_COOLDOWN`：一般圖片點擊冷卻
- `SEQUENCE_POLLING_INTERVAL` / `SEQUENCE_AFTER_CLICK_DELAY`：序列內偵測頻率與每次點擊後緩衝
- `BASE_CHECK_INTERVAL` / `BASE_MISSING_LIMIT`：基地監測頻率與容錯次數
- `RALLY_ENTRY_DELAY` / `RALLY_SEQUENCE_COOLDOWN` / `RALLY_SEQUENCE_TIMEOUT`：集結進入前的確認延遲、序列結束後冷卻與整體逾時
- `GATHER_CHECK_INTERVAL` / `GATHER_STEP_TIMEOUT` / `GATHER_SLOW_STEP_TIMEOUT`：採集檢查間隔、一般步驟逾時與慢換頁步驟逾時
- `GATHER_FAST_STEP_DELAY` / `GATHER_SLOW_STEP_DELAY` / `GATHER_QUANTITY_CLICK_RATIO`：採集序列點擊後緩衝與減號/加號點擊比例
- `HUNT_CHECK_INTERVAL` / `HUNT_STEP_TIMEOUT` / `HUNT_EVENT_MIDPOINT_TIMEOUT`：狩獵金幣小殭屍檢查間隔、一般步驟逾時與特殊事件/每日任務中心點逾時
- `HUNT_SCROLL_STEPS` / `HUNT_SCROLL_INTERVAL`：狩獵序列縮小滾輪段數與每段間隔
- `DONATE_INTERVAL` / `DONATE_STEP_TIMEOUT` / `DONATE_HOLD_SECONDS`：捐獻間隔、每步驟逾時與按住捐獻的秒數
- `DONATE_AFTER_HOLD_DELAY` / `DONATE_ESC_COUNT` / `DONATE_ESC_INTERVAL`：放開捐獻後的等待、結束時按 ESC 的次數與間隔
- `MINISTER_REVIEW_MODE`：審核模式 `blacklist` / `whitelist` / `both`（介面「部長」分頁的「審核模式」）
- `MINISTER_OCR_ENABLED` / `MINISTER_OCR_START_TIMEOUT` / `MINISTER_OCR_TIMEOUT`：是否用 Windows OCR 辨識聯盟代號、OCR 程序啟動與每張圖的逾時秒數
- `MINISTER_BLOCKED_PLAYERS` / `MINISTER_PLAYER_MATCH_RATIO` / `MINISTER_PLAYER_MIN_LENGTH`：不分聯盟都拒絕的玩家名字、名字相似度門檻與最少英數字元數
- `MINISTER_TAG_CONFIRM_COUNT` / `MINISTER_TAG_CONFIRM_INTERVAL` / `MINISTER_TAG_CONFIRM_MAX_SAMPLES`：判斷聯盟要連續一致的次數、間隔與最多取樣次數
- `MINISTER_REVIEW_COOLDOWN` / `MINISTER_STEP_TIMEOUT` / `MINISTER_DECISION_DELAY` / `MINISTER_ESC_INTERVAL` / `MINISTER_CLICK_INTERVAL`：審核部長冷卻、步驟逾時、打勾／打叉後等待、ESC 間隔與點擊最短間隔（預設 0.5 秒）
