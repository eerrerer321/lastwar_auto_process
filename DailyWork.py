import atexit
import base64
import difflib
import queue
import re
import subprocess
import cv2
import numpy as np
import mss
import pyautogui
import time
import random
import sys
import threading
from pathlib import Path

# 關閉 PyAutoGUI 角落緊急停止機制（避免滑鼠路徑經過 (0,0) 時被誤觸停止）
# 副作用：失去「滑鼠甩角落停腳本」這個熱鍵，要中止請用 Ctrl+C
pyautogui.FAILSAFE = False
# 降低 PyAutoGUI 每次 click / move / press 後的內建停頓，避免序列動作疊出遲鈍感。
pyautogui.PAUSE = 0.02

# 讓主控台能正確輸出 log 中的 emoji（✅⚠️ℹ️）與中文。
# 打包成 exe 後主控台預設常為 cp950 等非 UTF-8 編碼，直接 print emoji 會丟
# UnicodeEncodeError 導致整個程式崩潰閃退；這裡先切到 UTF-8，並對無法編碼的
# 字元改為替換而非報錯，確保在任何使用者的環境都不會因為輸出而中斷。
if sys.platform == 'win32':
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    except Exception:
        pass
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass

# ================= 配置設定 =================
# 圖片路徑解析：
# - 一般以 .py 執行時，以本檔所在資料夾為基準（icon/ 與本檔同層）。
# - 打包成單一 exe（PyInstaller frozen）後，icon 以資料檔內嵌在 exe 內，
#   執行時由 PyInstaller 解壓到 sys._MEIPASS 暫存目錄，故從該處讀取。
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
else:
    BASE_DIR = Path(__file__).resolve().parent
ICON_DIR = BASE_DIR / 'icon'


def _icon_path(*parts):
    """icon/ 依用途分子資料夾（共用、普通偵測、集結序列…），parts 為相對路徑片段。"""
    return ICON_DIR.joinpath(*parts)


# 功能開關：要停用某項功能時，將 True 改成 False。
ENABLE_TAKEMYHEAL_DETECTION = True
ENABLE_TAKEMYHEAL8LV_DETECTION = True
ENABLE_HELP_DETECTION = True
ENABLE_EXIT_GAME_DETECTION = True
ENABLE_RALLY_SEQUENCE = True
ENABLE_HEAL_SEQUENCE = True
ENABLE_GATHER_SEQUENCE = False
ENABLE_HUNT_ZOMBIE_SEQUENCE = False
ENABLE_BASE_MONITORING = True
ENABLE_DONATE_SEQUENCE = True
ENABLE_MINISTER_REVIEW_SEQUENCE = True

# 普通偵測圖片
TAKEMYHEAL_IMAGE = _icon_path('普通偵測', 'takemyheal.png')
TAKEMYHEAL8LV_IMAGE = _icon_path('普通偵測', 'takemyheal8lv.png')
HELP_IMAGE = _icon_path('普通偵測', 'help.png')
EXIT_GAME_IMAGE = _icon_path('普通偵測', '退出遊戲.png')
TARGET_IMAGES = []
if ENABLE_TAKEMYHEAL_DETECTION:
    TARGET_IMAGES.append(TAKEMYHEAL_IMAGE)
if ENABLE_TAKEMYHEAL8LV_DETECTION:
    TARGET_IMAGES.append(TAKEMYHEAL8LV_IMAGE)
if ENABLE_HELP_DETECTION:
    TARGET_IMAGES.append(HELP_IMAGE)
if ENABLE_EXIT_GAME_DETECTION:
    TARGET_IMAGES.append(EXIT_GAME_IMAGE)

THRESHOLD = 0.80
# 模板縮放倍率：每多一階就多一次全螢幕 matchTemplate，成本幾乎線性成長。
# 原本 80%~120% 共 9 階，單張圖比對就要約 2 秒，主迴圈一輪累積到 13 秒以上，
# 導致集結提醒從出現到進入序列可能延遲 20 秒。遊戲視窗解析度固定的前提下，
# 只需保留 1.0 與前後各一階容錯即可。
TEMPLATE_SCALES = (0.95, 1.0, 1.05)
# 個別圖片改用不同的縮放倍率（未列出的一律用 TEMPLATE_SCALES）。
# 頭像驚嘆號會一縮一放地跳動，放寬到 85%～115% 才能在動畫各階段都對得上。
TEMPLATE_SCALE_OVERRIDES = {}

MONITOR_REGION = {"top": 0, "left": 0, "width": 1920, "height": 1080}

CLICK_MODE = 'center' 
FIXED_CLICK_X = 1000  
FIXED_CLICK_Y = 1000

# 獨立冷卻時間設定（秒）
INDIVIDUAL_COOLDOWN = 1.0

# 集結序列圖片
RALLY_NOTIFY_IMAGE = _icon_path('集結序列', '集結提醒.png')
RALLY_JOIN_IMAGE = _icon_path('集結序列', '加入集結+.png')
RALLY_CONFIRM_IMAGE = _icon_path('共用', '出征確定.png')
RALLY_BACK_IMAGE = _icon_path('集結序列', '返回.png')

# 集結序列冷卻：序列結束後 N 秒內不再進入序列（期間其他偵測照常運作）
RALLY_SEQUENCE_COOLDOWN = 10.0

# 集結序列進入前延遲：初次偵測到集結提醒後，等待 N 秒再確認仍存在才進入序列
RALLY_ENTRY_DELAY = 0.3

# 集結序列硬性超時：序列若未透過正常路徑結束，超過 N 秒強制中止
RALLY_SEQUENCE_TIMEOUT = 8.0

# 採集序列相關圖片
GATHER_FIND_IMAGE = _icon_path('採集序列', '尋找.png')
GATHER_SELECT_GATHER_IMAGE = _icon_path('採集序列', '選擇採集.png')
GATHER_GOLD_MINE_IMAGE = _icon_path('採集序列', '灰色金礦.png')
GATHER_MINUS_IMAGE = _icon_path('採集序列', '減號.png')
GATHER_PLUS_IMAGE = _icon_path('採集序列', '加號.png')
GATHER_SEARCH_IMAGE = _icon_path('採集序列', '搜索.png')
GATHER_PICKAXE_IMAGE = _icon_path('採集序列', '十字鎬.png')
GATHER_SQUAD3_IMAGE = _icon_path('共用', '閒置三隊.png')
GATHER_SQUAD2_IMAGE = _icon_path('共用', '閒置二隊.png')
GATHER_QUEUE_IMAGE = _icon_path('採集序列', '出征隊列.png')

# 採集序列配置
GATHER_CHECK_INTERVAL = 60.0   # 1 分鐘檢查一次
GATHER_STEP_TIMEOUT = 2.0      # 每一步驟的逾時時間
GATHER_SLOW_STEP_TIMEOUT = 2.0 # 搜索後、出征頁等較慢換頁步驟的逾時時間
GATHER_FAST_STEP_DELAY = 0.30  # 採集序列一般點擊後的換頁緩衝
GATHER_SLOW_STEP_DELAY = 0.80  # 採集序列較慢換頁按鈕點擊後的緩衝
GATHER_QUANTITY_CLICK_RATIO = 0.50

# 狩獵金幣小殭屍序列相關圖片
HUNT_STAMINA_IMAGE = _icon_path('狩獵金幣小殭屍序列', '體力108.png')
HUNT_WORLD_IMAGE = _icon_path('狩獵金幣小殭屍序列', '世界.png')
HUNT_ZOOMED_ZOMBIE_IMAGE = _icon_path('狩獵金幣小殭屍序列', '縮小15段後金幣殭屍.png')
HUNT_WORLD_BASE_IMAGE = _icon_path('狩獵金幣小殭屍序列', '世界視角基地.png')
HUNT_SPECIAL_EVENT_IMAGE = _icon_path('狩獵金幣小殭屍序列', '特殊事件.png')
HUNT_DAILY_TASK_IMAGE = _icon_path('狩獵金幣小殭屍序列', '每日任務.png')
HUNT_ATTACK_IMAGE = _icon_path('狩獵金幣小殭屍序列', '攻擊按鈕.png')

# 狩獵金幣小殭屍序列配置
HUNT_CHECK_INTERVAL = 60.0
HUNT_STEP_TIMEOUT = 2.0
HUNT_EVENT_MIDPOINT_TIMEOUT = 10.0
HUNT_SCROLL_STEPS = 15
HUNT_SCROLL_INTERVAL = 0.2

# 治療序列圖片
HEAL_START_IMAGE = _icon_path('治療序列', 'startmyheal.png')
HEAL_CONFIRM_IMAGE = _icon_path('治療序列', 'confirmheal_PC.png')
HEAL_LOOKFORHELP_IMAGE = _icon_path('治療序列', 'lookforhelp.png')

# 治療序列冷卻與硬性超時
HEAL_SEQUENCE_COOLDOWN = 5.0
HEAL_SEQUENCE_TIMEOUT = 8.0

# 序列中偵測頻率與點擊後緩衝。
SEQUENCE_POLLING_INTERVAL = 0.10
SEQUENCE_AFTER_CLICK_DELAY = 0.10

# 基地監測：每隔 BASE_CHECK_INTERVAL 秒檢查畫面是否出現「基地」，
# 連續 BASE_MISSING_LIMIT 次未出現就按一下 ESC 並把計數歸零重新開始
BASE_IMAGE = _icon_path('共用', '基地.png')
BASE_CHECK_INTERVAL = 10.0
BASE_MISSING_LIMIT = 5

# 同盟捐獻序列圖片
DONATE_ALLIANCE_IMAGE = _icon_path('同盟捐獻序列', '同盟.png')
DONATE_ALLIANCE_TECH_IMAGE = _icon_path('同盟捐獻序列', '同盟科技.png')
DONATE_RECOMMEND_TECH_IMAGE = _icon_path('同盟捐獻序列', '推薦科技.png')
DONATE_BUTTON_IMAGE = _icon_path('同盟捐獻序列', '捐獻.png')
DONATE_BUTTON_500_IMAGE = _icon_path('同盟捐獻序列', '捐獻500.png')

# 同盟捐獻序列配置：每 DONATE_INTERVAL 秒執行一次。
# 這裡採用「到期就標記為待執行，直到真的執行完才清除」的方式排隊：主迴圈每一輪
# 都會檢查是否到期，但集結/治療/採集/狩獵任一序列若在同一輪搶先觸發，主迴圈會
# 直接 continue 到下一輪，這一輪就不會檢查到同盟捐獻——不會被判定「已執行」，
# 下一輪還是到期狀態，所以會在目前序列結束後的第一個空檔補上，而不是被跳過或
# 等到下一個 2 小時週期。
DONATE_INTERVAL = 7200.0
# 前三步驟（同盟／同盟科技／推薦科技）各自的偵測逾時
DONATE_STEP_TIMEOUT = 2.0
# 按住「捐獻」持續秒數
DONATE_HOLD_SECONDS = 5.0
# 放開「捐獻」後、開始按 ESC 前的等待
DONATE_AFTER_HOLD_DELAY = 0.5
# 結束序列前按 ESC 的次數與間隔
DONATE_ESC_COUNT = 4
DONATE_ESC_INTERVAL = 0.5

# 審核部長序列圖片（頭像 → #1194 → 有驚嘆號的部長 → 列表 → 逐列同意／拒絕）
MINISTER_AVATAR_IMAGE = _icon_path('審核部長序列', '頭像.png')
MINISTER_SERVER_IMAGE = _icon_path('審核部長序列', '伺服器1194.png')
MINISTER_BADGE_IMAGE = _icon_path('審核部長序列', '部長驚嘆號.png')
MINISTER_LIST_IMAGE = _icon_path('審核部長序列', '列表.png')
MINISTER_APPROVE_IMAGE = _icon_path('審核部長序列', '打勾.png')
MINISTER_REJECT_IMAGE = _icon_path('審核部長序列', '打叉.png')
MINISTER_CONFIRM_IMAGE = _icon_path('審核部長序列', '確定.png')
# 聯盟名單：資料夾裡每一張圖都是一個聯盟標籤（例如 BTFC.png 是「[BTFC]」），
# 申請者名字前的標籤符合任一張就算該聯盟。新增聯盟只要放圖進去；圖必須從電腦版
# 申請列表裁（列表是粗體，名片、手機版字形不同，匹配度不夠）。
MINISTER_BLOCKED_ALLIANCE_DIR = _icon_path('審核部長序列', '拒絕聯盟')   # 黑名單
MINISTER_ALLOWED_ALLIANCE_DIR = _icon_path('審核部長序列', '放行聯盟')   # 白名單
# 各聯盟要放哪份名單（介面「部長」分頁勾選）：{聯盟: 'blocked'|'allowed'|'none'}，
# 'none' 是兩份都不放；沒列在這裡的聯盟依圖片所在資料夾決定。
MINISTER_ALLIANCE_CHOICES = {}
# 拒絕玩家（介面「部長」分頁填寫）：OCR 讀到這些名字就打叉，不管他在哪個聯盟、哪種審核模式。
# 比對不分大小寫、忽略空白與符號，容許 OCR 讀錯少數字（相似度 MINISTER_PLAYER_MATCH_RATIO 以上）。
# 只能靠 OCR 認，名字要有至少 MINISTER_PLAYER_MIN_LENGTH 個英文或數字（OCR 只讀英文）。
MINISTER_BLOCKED_PLAYERS = ()
MINISTER_PLAYER_MATCH_RATIO = 0.85
MINISTER_PLAYER_MIN_LENGTH = 4
# 聯盟代號先用 Windows 內建 OCR 讀文字比對名單（與畫面縮放無關），讀不出來或不在名單再用標籤圖。
# 名單裡只有打字輸入、沒有標籤圖的聯盟，只能靠 OCR 認出來。
MINISTER_OCR_ENABLED = True
MINISTER_OCR_START_TIMEOUT = 15.0   # 第一次啟動 OCR 程序最多等幾秒
MINISTER_OCR_TIMEOUT = 3.0          # 每張圖最多等幾秒；逾時就本次執行停用 OCR
# 每一列名字放大成這幾種倍率各讀一次：Windows OCR 偶爾在某個倍率整個漏掉標籤
# （實測「[FZO] S mid」放大 3 倍只讀到「S mid」，2 倍、4 倍正常）。排前面的結果優先。
MINISTER_OCR_SCALES = (3, 2, 4)
# 審核模式（介面「部長」分頁可選）：
#   'blacklist' 黑名單：拒絕聯盟打叉，其餘一律打勾
#   'whitelist' 白名單：放行聯盟打勾，其餘一律打叉
#   'both'      黑白名單：拒絕聯盟打叉、放行聯盟打勾，其餘留在列表不處理
MINISTER_REVIEW_MODE = 'blacklist'
MINISTER_REVIEW_MODES = ('blacklist', 'whitelist', 'both')
# 觸發條件：主畫面左上角頭像的左上出現驚嘆號（只有部長申請會出現），主迴圈每一輪都檢查
MINISTER_AVATAR_BADGE_IMAGE = _icon_path('審核部長序列', '頭像驚嘆號.png')

# 審核部長序列配置：跑完一次後 MINISTER_REVIEW_COOLDOWN 秒內不再進入，
# 避免驚嘆號還沒消失（例如剛好又有新申請）時每一輪都重新進入。
MINISTER_REVIEW_COOLDOWN = 180.0
# 每個步驟偵測的逾時；申請列表在這段時間內找不到打勾鈕就視為已審完
MINISTER_STEP_TIMEOUT = 2.0
# 每次打勾／打叉後等列表更新的時間
MINISTER_DECISION_DELAY = 0.8
# 確認畫面停穩（彈窗放大、列表滑動動畫已結束）的截圖間隔：同一個按鈕連續兩次
# 截圖位置不變才點
MINISTER_SETTLE_CHECK_DELAY = 0.2
# 序列內任兩次點擊之間的最短間隔：給遊戲時間換頁，比較不會在畫面還沒反應時誤判
MINISTER_CLICK_INTERVAL = 0.5
# 結束時按 ESC 的間隔（申請列表 → 部長頁 → 部長總覽 → 個人頁 → 主畫面）
MINISTER_ESC_INTERVAL = 1.0
# 部長卡左上角的驚嘆號到卡片頭像的位移（實測驚嘆號中心約 (652,636)，點擊卡片 (721,713)）
MINISTER_CARD_OFFSET = (70, 80)
# 副總統（部長總覽左上角那張卡）的申請一律打叉，不看聯盟。驚嘆號落在這塊區域內
# 就判定為副總統：涵蓋副總統卡的驚嘆號位置（約 (636,401)），但碰不到下方建設部長
# (636,619) 與右側戰略部長（x≥800）的驚嘆號。螢幕絕對座標。
MINISTER_VICE_PRESIDENT_REGION = {"top": 350, "left": 600, "width": 140, "height": 170}
# 判斷申請者聯盟時每隔 MINISTER_TAG_CONFIRM_INTERVAL 秒看一次，連續
# MINISTER_TAG_CONFIRM_COUNT 次結果相同才採用，避免公告等突發畫面遮住標籤造成誤判；
# 看了 MINISTER_TAG_CONFIRM_MAX_SAMPLES 次仍不一致就停止審核該職位
MINISTER_TAG_CONFIRM_COUNT = 3
MINISTER_TAG_CONFIRM_INTERVAL = 0.5
MINISTER_TAG_CONFIRM_MAX_SAMPLES = 12
# 申請列表相鄰兩列打勾鈕的垂直距離，與一次完整看得到的列數。黑白名單模式中
# 不處理的申請者會留在列表上方，之後改判斷下面那一列；整頁都不處理時就停止。
MINISTER_ROW_PITCH = 103
MINISTER_VISIBLE_ROWS = 6
# 一輪最多處理幾個部長職位、每個職位最多審幾筆，避免畫面異常時無限循環
MINISTER_MAX_POSITIONS = 6
MINISTER_MAX_APPLICATIONS = 50

# 需要「彩色」比對的圖片。
# 灰階比對只有單通道，速度約為彩色的 4 倍，但會丟失顏色資訊；靠顏色區分同形狀
# UI 的圖片（例如灰色金礦與其他顏色的礦點）轉灰階會誤判，必須留在這份清單裡。
# 不在清單內的圖片一律以灰階比對。採集序列所有步驟都列入，包含與其他序列共用的
# 「出征確定」「閒置三隊/二隊」「基地」（採集進入條件會用到）。
COLOR_REQUIRED_IMAGES = {
    GATHER_FIND_IMAGE,
    GATHER_SELECT_GATHER_IMAGE,
    GATHER_GOLD_MINE_IMAGE,
    GATHER_MINUS_IMAGE,
    GATHER_PLUS_IMAGE,
    GATHER_SEARCH_IMAGE,
    GATHER_PICKAXE_IMAGE,
    GATHER_SQUAD3_IMAGE,
    GATHER_SQUAD2_IMAGE,
    GATHER_QUEUE_IMAGE,
    RALLY_CONFIRM_IMAGE,
    BASE_IMAGE,
}

# 圖示搜尋區域（ROI）：固定出現在畫面某一塊的圖示，只比對那一塊即可，
# 比對成本與面積成正比，縮小範圍是目前效益最大的加速手段。
# - 座標為螢幕絕對座標，格式同 MONITOR_REGION；超出畫面的部分會自動裁掉。
# - 未列在這裡的圖片一律搜尋整個 MONITOR_REGION。
# - 用 roi_finder.py 量測：python roi_finder.py 集結提醒.png
# 目前的值 = 實測圖示位置四周各放寬 200px，容納每次開視窗的位置偏移。
# 若遊戲視窗位置變動超過這個範圍會直接偵測不到，屆時重新量測或再放寬。
IMAGE_ROIS = {
    # 實測位置 (1710,652)-(1742,681)，±200px
    RALLY_NOTIFY_IMAGE: {"top": 452, "left": 1510, "width": 410, "height": 429},
    # 實測位置 (1660,945)-(1776,984)，±200px（右下角，往右往下已到畫面邊界）
    BASE_IMAGE: {"top": 745, "left": 1460, "width": 460, "height": 335},
    # 實測位置 (22,796)-(60,831)，±200px（左下角，往左已到畫面邊界）
    GATHER_FIND_IMAGE: {"top": 596, "left": 0, "width": 260, "height": 435},
    # 實測位置 (12,220)-(130,246)，±200px（左側，往左已到畫面邊界）
    GATHER_QUEUE_IMAGE: {"top": 20, "left": 0, "width": 330, "height": 426},
    # 實測位置 (1708,111)-(1747,171)，±200px（右上角，往上往右已到畫面邊界）
    HUNT_SPECIAL_EVENT_IMAGE: {"top": 0, "left": 1508, "width": 412, "height": 371},
    # 實測位置 (15,870)-(43,924)，±200px（左下角，往左往下已到畫面邊界）
    HUNT_DAILY_TASK_IMAGE: {"top": 670, "left": 0, "width": 243, "height": 410},
    # 實測位置 (11,113)-(52,133)，±200px（左上角，往左往上已到畫面邊界）
    # 註：體力數字會變動，匹配度本來就會浮動（實測 0.69~0.83），但位置固定
    HUNT_STAMINA_IMAGE: {"top": 0, "left": 0, "width": 252, "height": 333},
    # 閒置三隊 (904,907)-(918,966)、閒置二隊 (788,906)-(802,966)，兩者共用同一個
    # 涵蓋範圍：它們是出征頁隊伍列表中相鄰的項目，某隊出征中時列表可能重排位置，
    # 用同一塊涵蓋兩者的區域比各自抓緊來得安全（代價只是少 3 倍加速）。
    GATHER_SQUAD3_IMAGE: {"top": 706, "left": 588, "width": 530, "height": 374},
    GATHER_SQUAD2_IMAGE: {"top": 706, "left": 588, "width": 530, "height": 374},
    # 採集數量列的左右兩端，位置固定不會互換，各自抓緊。
    # 這裡刻意讓兩塊區域互不涵蓋對方的按鈕（減號止於 x=941，加號起於 x=842，
    # 而減號在 x=703、加號在 x=1042），順便避免這兩個外觀相似的圓鈕互相誤判。
    # 實測位置 (703,877)-(741,912)，±200px
    GATHER_MINUS_IMAGE: {"top": 677, "left": 503, "width": 438, "height": 403},
    # 實測位置 (1042,876)-(1078,913)，±200px
    GATHER_PLUS_IMAGE: {"top": 676, "left": 842, "width": 436, "height": 404},
    # 實測位置 (839,938)-(948,979)，±200px（與加號減號同一頁，往下已到畫面邊界）
    GATHER_SEARCH_IMAGE: {"top": 738, "left": 639, "width": 509, "height": 342},
    # 實測位置 (1010,598)-(1119,718)，±200px（搜索頁的礦種圖示）
    GATHER_GOLD_MINE_IMAGE: {"top": 398, "left": 810, "width": 509, "height": 520},
    # 實測位置 (868,512)-(913,532)，±200px
    GATHER_SELECT_GATHER_IMAGE: {"top": 312, "left": 668, "width": 445, "height": 420},
    # 實測位置 (1586,725)-(1633,767)，±200px
    DONATE_ALLIANCE_IMAGE: {"top": 525, "left": 1386, "width": 447, "height": 442},
    # 實測位置 (848,671)-(1039,732)，±200px
    DONATE_ALLIANCE_TECH_IMAGE: {"top": 471, "left": 648, "width": 591, "height": 461},
    # 實測位置 (596,266)-(785,587)，±500px（推薦科技的位置可能變動較大，緩衝放寬到
    # ±500；等於畫面上半部幾乎整塊，加速倍率因此有限，但比全畫面仍快）
    DONATE_RECOMMEND_TECH_IMAGE: {"top": 0, "left": 96, "width": 1189, "height": 1080},
    # 實測位置 (893,763)-(1001,797)，±200px（捐獻 / 捐獻500 共用同一區域）
    DONATE_BUTTON_IMAGE: {"top": 563, "left": 693, "width": 508, "height": 434},
    DONATE_BUTTON_500_IMAGE: {"top": 563, "left": 693, "width": 508, "height": 434},
    # 審核部長序列：以下位置都量自 2026-11-28 的錄製截圖（遊戲視窗最大化）。
    # 實測位置 (36,46)-(68,84)，±200px。部長頁的副總統卡也是同一張頭像，
    # 只搜左上角才不會在部長頁誤判。
    MINISTER_AVATAR_IMAGE: {"top": 0, "left": 0, "width": 268, "height": 284},
    # 實測位置 (1060,345)-(1125,372)，±200px
    MINISTER_SERVER_IMAGE: {"top": 145, "left": 860, "width": 465, "height": 427},
    # 六張部長卡所在的面板（驚嘆號可能出現在任一張卡的左上角）
    MINISTER_BADGE_IMAGE: {"top": 350, "left": 600, "width": 570, "height": 550},
    # 實測位置 (1074,868)-(1112,916)，±200px
    MINISTER_LIST_IMAGE: {"top": 668, "left": 874, "width": 438, "height": 412},
    # 只看官員申請列表的「第一列」打勾鈕（實測 (995,240)-(1031,278)）：每處理一位，
    # 下一位會遞補到第一列，所以一直判斷這個高度直到列表清空即可。
    # 左右預留視窗偏移：左邊約 65px；右邊到 1070 為止，再過去就是打叉鈕 (1069~)
    MINISTER_APPROVE_IMAGE: {"top": 220, "left": 930, "width": 140, "height": 80},
    # 實測位置 (940,705)-(1025,742)，±200px
    MINISTER_CONFIRM_IMAGE: {"top": 505, "left": 740, "width": 485, "height": 437},
    # 頭像左上的驚嘆號，實測位置 (6~9,35~37)-(29,58)；只看頭像那一角
    MINISTER_AVATAR_BADGE_IMAGE: {"top": 0, "left": 0, "width": 120, "height": 130},
}
# 介面「範圍」分頁用滑鼠框選的搜尋區域，優先於 IMAGE_ROIS：{圖片路徑: ROI 或 None}，
# None 表示改回整個畫面搜尋。按「執行」時由介面寫入。
CUSTOM_IMAGE_ROIS = {}
TEMPLATE_SCALE_OVERRIDES[MINISTER_AVATAR_BADGE_IMAGE] = (0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15)
# 拒絕確認框的「確定」字邊銳利，大小差 1% 分數就掉很多：視窗寬約 1770→1780px 時，
# 預設的 0.95／1.0／1.05 只剩 0.77（按了打叉卻不按確定），每 1% 試一次為 0.86；其他畫面最高 0.35。
TEMPLATE_SCALE_OVERRIDES[MINISTER_CONFIRM_IMAGE] = tuple(round(0.95 + 0.01 * i, 2) for i in range(11))
# 聯盟標籤（拒絕聯盟／放行聯盟資料夾內每一張）的縮放：名字太長時遊戲會把整行
# 「[標籤] 名字」縮小塞進欄位（實測 [ZMbY] Faisal Al shammari 縮成約 0.9 倍，只有 0.76）。
# 反過來名字短時標籤是原尺寸，可能比模板大：ZMbY.png 裁自長名字那列，短名字
# [ZMbY] Nooouf11 的標籤是模板的 1.11 倍，上限只到 1.05 時只有 0.79 而被白名單拒絕。
# 0.7～1.25 時，真實列＋整行縮放 0.75～1.15 倍＋視窗偏移共 168 例全對：
# 自己那列最低 0.84，誤認別的聯盟最高 0.72。
MINISTER_TAG_SCALES = tuple(round(0.7 + 0.05 * i, 2) for i in range(12))
# ===========================================


STOP_EVENT = threading.Event()


class AutomationStopped(Exception):
    """使用者要求停止目前執行。"""


def _check_stopped():
    if STOP_EVENT.is_set():
        raise AutomationStopped()


def _sleep(seconds):
    if STOP_EVENT.wait(seconds):
        raise AutomationStopped()


def _imread_unicode(path):
    """支援含中文路徑的圖片讀取（cv2.imread 在 Windows 不支援非 ASCII 路徑）。"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except (FileNotFoundError, OSError):
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _load_template(path):
    _check_stopped()
    img = _imread_unicode(path)
    if img is None:
        print(f"【警告】找不到圖片檔案: {path}")
        return None
    use_gray = path not in COLOR_REQUIRED_IMAGES
    if use_gray:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = img.shape[:2]
    variants = []
    seen_sizes = set()
    for scale in TEMPLATE_SCALE_OVERRIDES.get(path, TEMPLATE_SCALES):
        scaled_w = max(1, int(round(w * scale)))
        scaled_h = max(1, int(round(h * scale)))
        if (scaled_w, scaled_h) in seen_sizes:
            continue
        seen_sizes.add((scaled_w, scaled_h))
        if scale == 1.0:
            scaled_img = img
        else:
            scaled_img = cv2.resize(img, (scaled_w, scaled_h), interpolation=cv2.INTER_AREA)
        variants.append({'img': scaled_img, 'w': scaled_w, 'h': scaled_h, 'scale': scale})
    roi = CUSTOM_IMAGE_ROIS[path] if path in CUSTOM_IMAGE_ROIS else IMAGE_ROIS.get(path)
    if roi is not None:
        # ROI 比模板還小的話，該圖示會永遠比對不到，且不會有任何錯誤訊息，
        # 這裡先擋下來，避免設錯 ROI 後功能靜默失效。
        max_w = max(v['w'] for v in variants)
        max_h = max(v['h'] for v in variants)
        if roi['width'] < max_w or roi['height'] < max_h:
            print(f"【警告】{path} 的 ROI ({roi['width']}x{roi['height']}) 小於模板 "
                  f"({max_w}x{max_h})，已忽略 ROI 改為全畫面搜尋")
            roi = None
    return {'variants': variants, 'name': path, 'last_clicked': 0, 'gray': use_gray, 'roi': roi}


def _grab_frame(sct):
    _check_stopped()
    screenshot = sct.grab(MONITOR_REGION)
    frame = np.array(screenshot)
    return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)


def _click_template(t, max_loc, matched_variant):
    _check_stopped()
    if matched_variant is None:
        return
    if CLICK_MODE == 'center':
        target_x = MONITOR_REGION["left"] + max_loc[0] + matched_variant['w'] // 2
        target_y = MONITOR_REGION["top"] + max_loc[1] + matched_variant['h'] // 2
    else:
        target_x = FIXED_CLICK_X
        target_y = FIXED_CLICK_Y
    final_x = target_x + random.randint(-3, 3)
    final_y = target_y + random.randint(-3, 3)
    pyautogui.click(final_x, final_y)
    pyautogui.moveTo(10, 10)
    t['last_clicked'] = time.time()


def _hold_template(t, max_loc, matched_variant, hold_seconds):
    """在偵測到的位置按住滑鼠左鍵 hold_seconds 秒後放開（例如長按捐獻）。"""
    if matched_variant is None:
        return
    target_x = MONITOR_REGION["left"] + max_loc[0] + matched_variant['w'] // 2
    target_y = MONITOR_REGION["top"] + max_loc[1] + matched_variant['h'] // 2
    final_x = target_x + random.randint(-3, 3)
    final_y = target_y + random.randint(-3, 3)
    pyautogui.moveTo(final_x, final_y)
    _check_stopped()
    pyautogui.mouseDown()
    try:
        _sleep(hold_seconds)
    finally:
        pyautogui.mouseUp()
    pyautogui.moveTo(10, 10)
    t['last_clicked'] = time.time()


def _match(frame, t):
    _check_stopped()
    # 灰階模板需要單通道畫面；呼叫端一律傳 BGR，這裡就地轉換（約 1ms），
    # 讓所有呼叫端不必關心自己手上的圖是哪種模板要用的。
    if t['gray'] and frame.ndim == 3:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    # 有設 ROI 就只比對那一塊；裁切後座標會位移，最後把偏移量加回去，
    # 讓回傳的 loc 仍然是相對 MONITOR_REGION 的座標，呼叫端不必知道 ROI 存在。
    offset_x = offset_y = 0
    roi = t['roi']
    if roi is not None:
        x0 = max(0, roi['left'] - MONITOR_REGION["left"])
        y0 = max(0, roi['top'] - MONITOR_REGION["top"])
        x1 = min(frame.shape[1], x0 + roi['width'])
        y1 = min(frame.shape[0], y0 + roi['height'])
        if x1 > x0 and y1 > y0:
            frame = frame[y0:y1, x0:x1]
            offset_x, offset_y = x0, y0

    frame_h, frame_w = frame.shape[:2]
    best_val = -1.0
    best_loc = (0, 0)
    best_variant = None
    for variant in t['variants']:
        if variant['w'] > frame_w or variant['h'] > frame_h:
            continue
        result = cv2.matchTemplate(frame, variant['img'], cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)
        if max_val > best_val:
            best_val = max_val
            best_loc = max_loc
            best_variant = variant
    return best_val, (best_loc[0] + offset_x, best_loc[1] + offset_y), best_variant


def _detect_and_click_within(sct, t, timeout, after_click_delay=None):
    """在 timeout 秒內持續偵測 t，偵測到就立即點擊；回傳是否點擊成功。"""
    if after_click_delay is None:
        after_click_delay = SEQUENCE_AFTER_CLICK_DELAY
    start = time.time()
    while time.time() - start < timeout:
        frame = _grab_frame(sct)
        max_val, max_loc, matched_variant = _match(frame, t)
        if max_val >= THRESHOLD:
            print(f"✅ {t['name']} 偵測到 (匹配度: {max_val:.2f})")
            _click_template(t, max_loc, matched_variant)
            _sleep(after_click_delay)
            return True
        _sleep(SEQUENCE_POLLING_INTERVAL)
    return False


def _fallback_press_back(sct, back_t, total_seconds=2):
    """在 total_seconds 秒內以序列頻率持續偵測「返回」，偵測到就點。

    回傳是否曾偵測並點擊過「返回」。
    """
    print(f"--- Fallback：連續偵測 {back_t['name']} 共 {total_seconds} 秒 ---")
    clicked = False
    start = time.time()
    while time.time() - start < total_seconds:
        frame = _grab_frame(sct)
        max_val, max_loc, matched_variant = _match(frame, back_t)
        if max_val >= THRESHOLD:
            print(f"✅ {back_t['name']} 偵測到 (匹配度: {max_val:.2f})")
            _click_template(back_t, max_loc, matched_variant)
            clicked = True
        _sleep(SEQUENCE_POLLING_INTERVAL)
    return clicked


def _run_rally_sequence(sct, notify_t, join_t, confirm_t, back_t, notify_loc, notify_variant):
    """集結提醒 → 加入集結+ → 出征確定 流程。

    - 加入集結+ 失敗：fallback 連續按返回 3 秒
    - 出征確定 失敗：先 fallback 連續按返回 3 秒；若 3 秒內也沒按到返回才按 ESC
    - 整體 RALLY_SEQUENCE_TIMEOUT 秒內未透過正常路徑結束，強制中止
    """
    start = time.time()

    def _expired():
        return time.time() - start >= RALLY_SEQUENCE_TIMEOUT

    print("=== 進入集結序列 ===")
    # 步驟 1：點擊集結提醒
    _click_template(notify_t, notify_loc, notify_variant)
    print(f"✅ 已點擊 {notify_t['name']}")

    # 步驟 2：3 秒內偵測「加入集結+」
    if _detect_and_click_within(sct, join_t, timeout=3):
        # 步驟 3：2 秒內偵測「出征確定」
        if not _expired() and not _detect_and_click_within(sct, confirm_t, timeout=2):
            # 步驟 3.5：連續 2 秒偵測「返回」；若期間從未偵測到才按 ESC
            if not _expired() and not _fallback_press_back(sct, back_t, total_seconds=2):
                if not _expired():
                    print(f"⚠️ 2 秒內未偵測到 {back_t['name']}，按 ESC 結束序列")
                    pyautogui.press('esc')
    elif not _expired():
        _fallback_press_back(sct, back_t, total_seconds=3)

    if _expired():
        print(f"⚠️ 集結序列超過 {RALLY_SEQUENCE_TIMEOUT:.0f} 秒未正常結束，強制中止")
        pyautogui.press('esc')

    # 序列結束時刷新時間戳，後續以此為冷卻起點
    notify_t['last_clicked'] = time.time()
    print(f"=== 集結序列結束（{RALLY_SEQUENCE_COOLDOWN:.0f} 秒內不再進入序列）===")


def _run_gather_sequence(sct, find_t, select_t, gold_t, minus_t, plus_t, search_t, pickaxe_t, squad3_t, squad2_t, confirm_t):
    """採集序列：尋找 → 選擇採集 → 灰色金礦 → 數量位置 → 搜索 → 十字鎬 → 閒置隊伍 → 出征確定。"""

    def _seconds_label(seconds):
        return f"{seconds:g} 秒"

    def _abort(message):
        print(f"⚠️ {message}，按 ESC 結束採集序列")
        pyautogui.press('esc')
        return False

    def _click_required(t, timeout=GATHER_STEP_TIMEOUT, after_click_delay=GATHER_FAST_STEP_DELAY):
        if _detect_and_click_within(sct, t, timeout=timeout, after_click_delay=after_click_delay):
            return True
        return _abort(f"{_seconds_label(timeout)}內未偵測到 {t['name']}")

    def _click_quantity_point():
        start = time.time()
        while time.time() - start < GATHER_STEP_TIMEOUT:
            frame = _grab_frame(sct)
            minus_val, minus_loc, minus_variant = _match(frame, minus_t)
            plus_val, plus_loc, plus_variant = _match(frame, plus_t)
            if minus_val >= THRESHOLD and plus_val >= THRESHOLD:
                minus_x = MONITOR_REGION["left"] + minus_loc[0] + minus_variant['w'] // 2
                plus_x = MONITOR_REGION["left"] + plus_loc[0] + plus_variant['w'] // 2
                minus_y = MONITOR_REGION["top"] + minus_loc[1] + minus_variant['h'] // 2
                plus_y = MONITOR_REGION["top"] + plus_loc[1] + plus_variant['h'] // 2
                left_x = min(minus_x, plus_x)
                right_x = max(minus_x, plus_x)
                target_x = int(round(left_x + (right_x - left_x) * GATHER_QUANTITY_CLICK_RATIO))
                target_y = int(round((minus_y + plus_y) / 2))
                print(f"✅ 減號/加號偵測到 (匹配度: {minus_val:.2f}/{plus_val:.2f})")
                pyautogui.click(target_x, target_y)
                pyautogui.moveTo(10, 10)
                _sleep(GATHER_FAST_STEP_DELAY)
                return True
            _sleep(SEQUENCE_POLLING_INTERVAL)
        return _abort(f"{_seconds_label(GATHER_STEP_TIMEOUT)}內未同時偵測到 {minus_t['name']} 與 {plus_t['name']}")

    def _click_idle_squad(timeout=GATHER_SLOW_STEP_TIMEOUT):
        start = time.time()
        while time.time() - start < timeout:
            frame = _grab_frame(sct)
            squad3_val, squad3_loc, squad3_variant = _match(frame, squad3_t)
            squad2_val, squad2_loc, squad2_variant = _match(frame, squad2_t)
            if squad3_val >= THRESHOLD:
                print(f"✅ {squad3_t['name']} 偵測到 (匹配度: {squad3_val:.2f})")
                _click_template(squad3_t, squad3_loc, squad3_variant)
                _sleep(GATHER_FAST_STEP_DELAY)
                return True
            if squad2_val >= THRESHOLD:
                print(f"✅ {squad2_t['name']} 偵測到 (匹配度: {squad2_val:.2f})")
                _click_template(squad2_t, squad2_loc, squad2_variant)
                _sleep(GATHER_FAST_STEP_DELAY)
                return True
            _sleep(SEQUENCE_POLLING_INTERVAL)
        return _abort(f"{_seconds_label(timeout)}內未偵測到 {squad3_t['name']} 或 {squad2_t['name']}")

    print("=== 進入採集序列 ===")

    if not _click_required(find_t):
        return
    if not _click_required(select_t):
        return

    if gold_t is None:
        print("ℹ️ 灰色金礦圖片未載入，跳過可選步驟")
    elif _detect_and_click_within(sct, gold_t, timeout=GATHER_STEP_TIMEOUT, after_click_delay=GATHER_FAST_STEP_DELAY):
        print(f"✅ 已點擊可選步驟 {gold_t['name']}")
    else:
        print(f"ℹ️ 2 秒內未偵測到 {gold_t['name']}，跳過可選步驟")

    if not _click_quantity_point():
        return
    if not _click_required(search_t, after_click_delay=GATHER_SLOW_STEP_DELAY):
        return
    if not _click_required(pickaxe_t, timeout=GATHER_SLOW_STEP_TIMEOUT, after_click_delay=GATHER_FAST_STEP_DELAY):
        return
    if not _click_idle_squad():
        return
    if not _click_required(confirm_t, timeout=GATHER_SLOW_STEP_TIMEOUT):
        return

    print("=== 採集序列結束 ===")


def _run_hunt_zombie_sequence(sct, base_t, world_t, zoomed_zombie_t, world_base_t, special_event_t, daily_task_t, idle_squad_ts, attack_t, confirm_t):
    """狩獵金幣小殭屍序列：基地 → 世界 → 縮小 → 金幣殭屍 → 攻擊 → 出征確定。"""

    def _abort(message):
        print(f"⚠️ {message}，按 ESC 結束狩獵金幣小殭屍序列")
        pyautogui.press('esc')
        return False

    def _click_required(t):
        if _detect_and_click_within(sct, t, timeout=HUNT_STEP_TIMEOUT):
            return True
        return _abort(f"2 秒內未偵測到 {t['name']}")

    def _click_event_midpoint_required():
        start = time.time()
        while time.time() - start < HUNT_EVENT_MIDPOINT_TIMEOUT:
            frame = _grab_frame(sct)
            special_val, special_loc, special_variant = _match(frame, special_event_t)
            daily_val, daily_loc, daily_variant = _match(frame, daily_task_t)
            if special_val >= THRESHOLD and daily_val >= THRESHOLD:
                special_x = MONITOR_REGION["left"] + special_loc[0] + special_variant['w'] // 2
                special_y = MONITOR_REGION["top"] + special_loc[1] + special_variant['h'] // 2
                daily_x = MONITOR_REGION["left"] + daily_loc[0] + daily_variant['w'] // 2
                daily_y = MONITOR_REGION["top"] + daily_loc[1] + daily_variant['h'] // 2
                target_x = int(round((special_x + daily_x) / 2))
                target_y = int(round((special_y + daily_y) / 2))
                print(f"✅ 特殊事件/每日任務偵測到 (匹配度: {special_val:.2f}/{daily_val:.2f})，點擊中心連線 50% 位置")
                pyautogui.click(target_x, target_y)
                pyautogui.moveTo(10, 10)
                _sleep(SEQUENCE_AFTER_CLICK_DELAY)
                return True
            _sleep(SEQUENCE_POLLING_INTERVAL)
        return _abort(f"{HUNT_EVENT_MIDPOINT_TIMEOUT:.0f} 秒內未同時偵測到 {special_event_t['name']} 與 {daily_task_t['name']}")

    def _click_optional_idle_squad():
        if not idle_squad_ts:
            print("ℹ️ 閒置隊伍圖片未載入，跳過狩獵出征前隊伍選擇")
            return

        start = time.time()
        while time.time() - start < HUNT_STEP_TIMEOUT:
            frame = _grab_frame(sct)
            for idle_t in idle_squad_ts:
                max_val, max_loc, matched_variant = _match(frame, idle_t)
                if max_val >= THRESHOLD:
                    print(f"✅ {idle_t['name']} 偵測到 (匹配度: {max_val:.2f})")
                    _click_template(idle_t, max_loc, matched_variant)
                    _sleep(SEQUENCE_AFTER_CLICK_DELAY)
                    return
            _sleep(SEQUENCE_POLLING_INTERVAL)

        print("ℹ️ 2 秒內未偵測到閒置三隊或閒置二隊，跳過狩獵出征前隊伍選擇")

    def _scroll_down_from_center():
        target_x = MONITOR_REGION["left"] + MONITOR_REGION["width"] // 2
        target_y = MONITOR_REGION["top"] + MONITOR_REGION["height"] // 2
        pyautogui.moveTo(target_x, target_y)
        for _ in range(HUNT_SCROLL_STEPS):
            pyautogui.scroll(-1)
            _sleep(HUNT_SCROLL_INTERVAL)

    print("=== 進入狩獵金幣小殭屍序列 ===")

    if not _click_required(base_t):
        return
    if not _click_required(world_t):
        return

    _scroll_down_from_center()

    if not _detect_and_click_within(sct, zoomed_zombie_t, timeout=HUNT_STEP_TIMEOUT):
        print(f"ℹ️ 2 秒內未偵測到 {zoomed_zombie_t['name']}，嘗試返回世界視角基地並結束序列")
        if not _detect_and_click_within(sct, world_base_t, timeout=HUNT_STEP_TIMEOUT):
            _abort(f"2 秒內未偵測到 {world_base_t['name']}")
            return
        print("=== 狩獵金幣小殭屍序列結束 ===")
        return

    if not _click_event_midpoint_required():
        return
    if not _click_required(attack_t):
        return
    _click_optional_idle_squad()
    if not _click_required(confirm_t):
        return

    print("=== 狩獵金幣小殭屍序列結束 ===")


def _run_heal_sequence(sct, start_t, confirm_t, lookforhelp_t, start_loc, start_variant):
    """治療序列：startmyheal → confirmheal → lookforhelp。

    任一步驟失敗（偵測不到下一張圖）就直接結束序列。
    整體 HEAL_SEQUENCE_TIMEOUT 秒內若未透過正常路徑結束，強制中止。
    """
    start = time.time()

    def _expired():
        return time.time() - start >= HEAL_SEQUENCE_TIMEOUT

    print("=== 進入治療序列 ===")
    # 步驟 1：點擊 startmyheal
    _click_template(start_t, start_loc, start_variant)
    print(f"✅ 已點擊 {start_t['name']}")

    # 步驟 2：2 秒內偵測 confirmheal
    if not _expired() and _detect_and_click_within(sct, confirm_t, timeout=2):
        # 步驟 3：2 秒內偵測 lookforhelp
        if not _expired():
            _sleep(0.5)
            _detect_and_click_within(sct, lookforhelp_t, timeout=2)

    if _expired():
        print(f"⚠️ 治療序列超過 {HEAL_SEQUENCE_TIMEOUT:.0f} 秒未正常結束，強制中止")

    # 序列結束時刷新時間戳，後續以此為冷卻起點
    start_t['last_clicked'] = time.time()
    print(f"=== 治療序列結束（{HEAL_SEQUENCE_COOLDOWN:.0f} 秒內不再進入序列）===")


def _detect_and_hold_within(sct, t, timeout, hold_seconds):
    """在 timeout 秒內持續偵測 t，偵測到就按住 hold_seconds 秒後放開；回傳是否執行成功。"""
    start = time.time()
    while time.time() - start < timeout:
        frame = _grab_frame(sct)
        max_val, max_loc, matched_variant = _match(frame, t)
        if max_val >= THRESHOLD:
            print(f"✅ {t['name']} 偵測到 (匹配度: {max_val:.2f})，按住 {hold_seconds:.0f} 秒")
            _hold_template(t, max_loc, matched_variant, hold_seconds)
            return True
        _sleep(SEQUENCE_POLLING_INTERVAL)
    return False


def _detect_and_hold_any_within(sct, templates, timeout, hold_seconds):
    """在 timeout 秒內持續偵測 templates 中任一模板，命中就按住 hold_seconds 秒後放開；回傳是否執行成功。"""
    start = time.time()
    while time.time() - start < timeout:
        frame = _grab_frame(sct)
        for t in templates:
            max_val, max_loc, matched_variant = _match(frame, t)
            if max_val >= THRESHOLD:
                print(f"✅ {t['name']} 偵測到 (匹配度: {max_val:.2f})，按住 {hold_seconds:.0f} 秒")
                _hold_template(t, max_loc, matched_variant, hold_seconds)
                return True
        _sleep(SEQUENCE_POLLING_INTERVAL)
    return False


def _run_donate_sequence(sct, alliance_t, tech_t, recommend_t, donate_ts):
    """同盟捐獻序列：同盟 → 同盟科技 → 推薦科技 → 按住捐獻 5 秒 → 連按 4 下 ESC。

    捐獻按鈕支援二擇一：捐獻.png / 捐獻500.png 任一匹配即按住。
    任一前三步驟在 DONATE_STEP_TIMEOUT 內偵測不到就按 ESC 中止；捐獻按鈕皆偵測不到
    同樣中止（此時尚未按下滑鼠，不需要額外收尾）。
    """
    # 相容舊呼叫：若傳入單一 template 則包成 list
    if not isinstance(donate_ts, (list, tuple)):
        donate_ts = [donate_ts]
    donate_ts = [t for t in donate_ts if t is not None]
    donate_names = " / ".join(str(t['name']) for t in donate_ts) if donate_ts else "捐獻按鈕"

    def _abort(message):
        print(f"⚠️ {message}，按 ESC 結束同盟捐獻序列")
        pyautogui.press('esc')

    print("=== 進入同盟捐獻序列 ===")

    if not _detect_and_click_within(sct, alliance_t, timeout=DONATE_STEP_TIMEOUT):
        _abort(f"{DONATE_STEP_TIMEOUT:.0f} 秒內未偵測到 {alliance_t['name']}")
        return
    if not _detect_and_click_within(sct, tech_t, timeout=DONATE_STEP_TIMEOUT):
        _abort(f"{DONATE_STEP_TIMEOUT:.0f} 秒內未偵測到 {tech_t['name']}")
        return
    if not _detect_and_click_within(sct, recommend_t, timeout=DONATE_STEP_TIMEOUT):
        _abort(f"{DONATE_STEP_TIMEOUT:.0f} 秒內未偵測到 {recommend_t['name']}")
        return
    if not donate_ts:
        _abort(f"{DONATE_STEP_TIMEOUT:.0f} 秒內未偵測到 {donate_names}（模板未載入）")
        return
    if not _detect_and_hold_any_within(sct, donate_ts, timeout=DONATE_STEP_TIMEOUT, hold_seconds=DONATE_HOLD_SECONDS):
        _abort(f"{DONATE_STEP_TIMEOUT:.0f} 秒內未偵測到 {donate_names}")
        return

    _sleep(DONATE_AFTER_HOLD_DELAY)
    for i in range(DONATE_ESC_COUNT):
        pyautogui.press('esc')
        if i < DONATE_ESC_COUNT - 1:
            _sleep(DONATE_ESC_INTERVAL)

    print(f"=== 同盟捐獻序列結束（下次約 {DONATE_INTERVAL / 3600:.0f} 小時後）===")


_last_click_time = 0.0


def _click_at(x, y):
    """點擊螢幕絕對座標 (x, y)，加上與 _click_template 相同的 ±3px 隨機偏移。

    距離上一次點擊不足 MINISTER_CLICK_INTERVAL 秒時，先等滿再點。
    """
    global _last_click_time
    _check_stopped()
    remaining = MINISTER_CLICK_INTERVAL - (time.time() - _last_click_time)
    if remaining > 0:
        _sleep(remaining)
    pyautogui.click(x + random.randint(-3, 3), y + random.randint(-3, 3))
    pyautogui.moveTo(10, 10)
    _last_click_time = time.time()


def _wait_for_stable(sct, t, timeout, exclude=()):
    """在 timeout 秒內偵測 t，且要連續兩次截圖位置不變（畫面已停穩）才算找到。

    遊戲彈窗會有放大／滑動動畫，動畫中點下去常常沒反應或按到別的東西（實測：
    名片彈窗放大中點 #1194 沒生效；申請列表滑動中按到別列）。
    exclude：已處理過的中心點（相對 frame），比對前塗掉，避免重複找到同一個目標。
    回傳 (frame, 中心點相對 frame 的座標, 匹配度)，找不到回傳 None。
    """
    start = time.time()
    previous = None
    while time.time() - start < timeout:
        frame = _grab_frame(sct)
        search = frame
        if exclude:
            search = frame.copy()
            w = max(v['w'] for v in t['variants'])
            h = max(v['h'] for v in t['variants'])
            for x, y in exclude:
                cv2.rectangle(search, (x - w, y - h), (x + w, y + h), (0, 0, 0), -1)
        max_val, max_loc, variant = _match(search, t)
        if max_val >= THRESHOLD:
            center = (max_loc[0] + variant['w'] // 2, max_loc[1] + variant['h'] // 2)
            if previous is not None and abs(center[0] - previous[0]) <= 2 and abs(center[1] - previous[1]) <= 2:
                return frame, center, max_val
            previous = center
        else:
            previous = None
        _sleep(MINISTER_SETTLE_CHECK_DELAY)
    return None


def _click_stable(sct, t, timeout):
    """等 t 停穩後點擊中心；回傳是否點擊成功。"""
    found = _wait_for_stable(sct, t, timeout)
    if found is None:
        return False
    _, (x, y), value = found
    print(f"✅ {t['name']} 偵測到 (匹配度: {value:.2f})")
    _click_at(MONITOR_REGION["left"] + x, MONITOR_REGION["top"] + y)
    _sleep(SEQUENCE_AFTER_CLICK_DELAY)
    return True

# ---------------------------------------------------------------- 聯盟 OCR --
# 申請者名字前的「[聯盟代號]」先用 Windows 內建 OCR（Windows.Media.Ocr，系統自帶、免安裝）
# 讀成文字再比對名單，跟畫面縮放無關；讀不出來或讀到的不在名單，才改用標籤圖比對。
# Python 端沒有 WinRT 套件，所以開一個常駐的 PowerShell 程序負責 OCR：每次傳一行 base64 的 PNG，讀回一行文字。
_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
[Console]::InputEncoding = $utf8
[Console]::OutputEncoding = $utf8
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
    $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
    function Await($operation, $type) {
        $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation)); $task.Wait(); $task.Result
    }
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
    if ($null -eq $engine) { throw '系統沒有英文（en-US）OCR 語言' }
} catch {
    [Console]::Out.WriteLine('ERR ' + $_.Exception.Message); [Console]::Out.Flush(); exit 1
}
[Console]::Out.WriteLine('READY'); [Console]::Out.Flush()
while ($null -ne ($data = [Console]::In.ReadLine())) {
    try {
        $memory = New-Object System.IO.MemoryStream(, [Convert]::FromBase64String($data))
        $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
        try {
            $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        } finally { $stream.Dispose(); $memory.Dispose() }
        [Console]::Out.WriteLine('OK ' + (($result.Lines | ForEach-Object { $_.Text }) -join "`t"))
    } catch {
        [Console]::Out.WriteLine('ERR ' + $_.Exception.Message)
    }
    [Console]::Out.Flush()
}
"""


class _WindowsOcr:
    """常駐的 PowerShell OCR 程序。任何錯誤或逾時都回傳 None，並在本次執行中停用（改用標籤圖）。"""

    def __init__(self):
        self.process = None
        self.lines = None
        self.disabled = None  # 停用原因；None 表示可用

    def reset(self):
        """每次按「執行」重新給 OCR 一次機會。"""
        self.disabled = None

    def _start(self):
        script = base64.b64encode(_OCR_SCRIPT.encode('utf-16-le')).decode('ascii')
        self.process = subprocess.Popen(
            ['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', script],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding='utf-8', errors='replace', bufsize=1,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, args=(self.process, self.lines), daemon=True).start()
        first = self._next_line(MINISTER_OCR_START_TIMEOUT)
        if first != 'READY':
            raise RuntimeError(first or f'{MINISTER_OCR_START_TIMEOUT:.0f} 秒內沒有啟動')

    @staticmethod
    def _pump(process, lines):
        for line in process.stdout:
            lines.put(line.rstrip('\r\n'))
        lines.put(None)

    def _next_line(self, timeout):
        try:
            return self.lines.get(timeout=timeout)
        except queue.Empty:
            return None

    def read(self, image):
        """回傳辨識出的各行文字（list）；無法使用時回傳 None。"""
        if self.disabled is not None:
            return None
        try:
            if self.process is None or self.process.poll() is not None:
                self._start()
            encoded, buffer = cv2.imencode('.png', image)
            if not encoded:
                raise RuntimeError('無法編碼圖片')
            self.process.stdin.write(base64.b64encode(buffer.tobytes()).decode('ascii') + '\n')
            self.process.stdin.flush()
            line = self._next_line(MINISTER_OCR_TIMEOUT)
            if line is None or not line.startswith('OK'):
                raise RuntimeError(line or f'{MINISTER_OCR_TIMEOUT:.0f} 秒內沒有回應')
            return [text for text in line[3:].split('\t') if text]
        except Exception as error:  # OCR 只是輔助，任何問題都不能讓審核中斷
            self.disabled = str(error)
            print(f"⚠️ Windows OCR 無法使用（{error}），本次執行改用聯盟標籤圖比對")
            self.close()
            return None

    def close(self):
        if self.process is not None:
            try:
                self.process.kill()
                self.process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
            self.process = None


_OCR = _WindowsOcr()
atexit.register(_OCR.close)

# OCR 容易混淆的字視為同一個字；比對前名單與辨識結果都先轉換，大小寫也不分。
# 實測 Yan8 的 8 常被讀成 g，所以 G 也併入 8/B。
_OCR_CONFUSABLE = str.maketrans({'0': 'O', '1': 'I', 'L': 'I', '8': 'B', 'G': 'B', '5': 'S', '2': 'Z'})
_ALLIANCE_CODE = re.compile(r'[A-Za-z0-9]{3,4}')
_OCR_OPEN_BRACKET = re.compile(r'[\[(]')  # 左括號常被讀成「(」


def is_alliance_code(code):
    """聯盟代號是 3～4 碼英文或數字。"""
    return bool(_ALLIANCE_CODE.fullmatch(code))


def normalize_alliance(code):
    """轉成 OCR 比對用的形式：大寫，並把容易認錯的字（0/O、1/I/l、8/B/g、5/S、2/Z）統一。"""
    return code.upper().translate(_OCR_CONFUSABLE)


def _ocr_alliance_codes(lines):
    """從 OCR 結果取出可能的聯盟代號。

    畫面一定是「[代號] 名字」：取左括號（「[」或被讀成的「(」）後到第一個空白的那段，
    右括號常被讀成 1、l、I、J，所以固定去掉最後一個字；萬一右括號沒被讀出來，
    不去掉的那個也列為候選。沒有讀到左括號（例如被裁掉）就不採用，避免把名字誤當代號。
    """
    for line in lines:
        bracket = _OCR_OPEN_BRACKET.search(line)
        if bracket is None:
            continue
        token = line[bracket.end():].split(' ', 1)[0]
        candidates = [token[:-1]] if token.endswith(']') else [token[:-1], token]
        return [code for code in candidates if is_alliance_code(code)]
    return []


def _ocr_alliance(lines, blocked_names, allowed_names):
    """回傳 (名單結果, 讀到的代號)；名單結果為 (類別, 聯盟) 或 None（不在名單、讀不出來、對到兩個以上）。"""
    codes = _ocr_alliance_codes(lines or [])
    listed = {}
    for kind, names in (('blocked', blocked_names), ('allowed', allowed_names)):
        for name in names:
            listed.setdefault(normalize_alliance(name), (kind, name))
    hits = {listed[key] for key in map(normalize_alliance, codes) if key in listed}
    return (hits.pop() if len(hits) == 1 else None), (codes[0] if codes else None)


def normalize_player(name):
    """玩家名字轉成 OCR 比對用的形式：只留英文與數字、大寫，容易認錯的字統一（同 normalize_alliance）。"""
    return re.sub(r'[^0-9A-Z]', '', normalize_alliance(name))


def is_player_name(name):
    """拒絕玩家的名字要有足夠的英數字元，太短容易誤判到別人。"""
    return len(normalize_player(name)) >= MINISTER_PLAYER_MIN_LENGTH


def _ocr_blocked_player(lines, players):
    """OCR 讀到的那一列文字裡有拒絕玩家的名字就回傳 (名字, 相似度)，否則 None。

    整列文字（含聯盟標籤、名字換行的第二行）正規化後，找與名字最像的一段；
    名字長度前後各容許差 2 個字，讓 OCR 多讀、漏讀一兩個字也比得到。
    """
    text = normalize_player(' '.join(lines or []))
    best = None
    for name in players:
        target = normalize_player(name)
        if len(target) < MINISTER_PLAYER_MIN_LENGTH:
            continue
        score = 0.0
        for width in range(max(1, len(target) - 2), len(target) + 3):
            for start in range(max(1, len(text) - width + 1)):
                score = max(score, difflib.SequenceMatcher(None, target, text[start:start + width]).ratio())
        if score >= MINISTER_PLAYER_MATCH_RATIO and (best is None or score > best[1]):
            best = (name, score)
    return best


def _name_line(frame, ax, ay, scale=MINISTER_OCR_SCALES[0]):
    """打勾鈕 (ax, ay) 那一列的「[代號] 名字」那行，放大 scale 倍給 OCR。

    標籤左緣約在打勾鈕左側 266px（名字太長整行縮小時更靠左），左邊多留到 305px 以容許縮放；
    讀到頭像框也沒關係，解析時只看「[」之後。
    """
    line = frame[max(0, ay - 36):ay + 7, max(0, ax - 305):max(0, ax - 40)]
    line = cv2.resize(line, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(line, 30, 30, 30, 30, cv2.BORDER_REPLICATE)


def list_alliance_tags():
    """列出兩個聯盟資料夾內所有標籤圖：{聯盟: (圖片路徑, 資料夾對應的預設名單)}。

    同一個聯盟兩邊都有圖時以拒絕聯盟為準。
    """
    tags = {}
    for kind, folder in (('blocked', MINISTER_BLOCKED_ALLIANCE_DIR), ('allowed', MINISTER_ALLOWED_ALLIANCE_DIR)):
        for path in sorted(folder.glob('*.png')) if folder.is_dir() else []:
            tags.setdefault(path.stem, (path, kind))
    return tags


def alliance_names(kind):
    """屬於 kind（'blocked'／'allowed'）的聯盟代號：標籤圖與介面打字輸入的都算。"""
    tags = list_alliance_tags()
    names = sorted(set(tags) | set(MINISTER_ALLIANCE_CHOICES), key=str.lower)
    return [name for name in names
            if MINISTER_ALLIANCE_CHOICES.get(name, tags[name][1] if name in tags else 'none') == kind]


def _load_alliance_list(kind):
    """一份名單：{'names': 聯盟代號（給 OCR）, 'templates': 有標籤圖的聯盟模板（備援）}。"""
    return {'names': alliance_names(kind), 'templates': _load_alliance_tags(kind)}


def _load_alliance_tags(kind):
    """載入屬於 kind（'blocked' 黑名單／'allowed' 白名單）的聯盟標籤圖，縮放用 MINISTER_TAG_SCALES。"""
    paths = [path for name, (path, default) in list_alliance_tags().items()
             if MINISTER_ALLIANCE_CHOICES.get(name, default) == kind]
    for path in paths:
        TEMPLATE_SCALE_OVERRIDES[path] = MINISTER_TAG_SCALES
    return [t for t in (_load_template(path) for path in paths) if t is not None]


def _classify_applicant(frame, ax, ay, blocked, allowed):
    """看打勾鈕 (ax, ay) 那一列的聯盟，回傳 ('player'|'blocked'|'allowed'|'unknown', 名字或聯盟, 判斷依據說明)。

    blocked／allowed 是 _load_alliance_list 的名單。OCR 先看是不是拒絕玩家（'player'，
    不管聯盟一律拒絕），再讀代號比對名單，讀不出來或不在名單才用標籤圖比對
    （兩種任一認出名單內的聯盟就算）。
    """
    reads = []  # 各倍率的 OCR 結果；OCR 不能用就是空的
    for scale in MINISTER_OCR_SCALES if MINISTER_OCR_ENABLED else ():
        lines = _OCR.read(_name_line(frame, ax, ay, scale))
        if lines is None:
            break
        reads.append(lines)
    for lines in reads:
        player = _ocr_blocked_player(lines, MINISTER_BLOCKED_PLAYERS)
        if player is not None:
            return 'player', player[0], f"OCR 讀到「{' '.join(lines)}」，相似度 {player[1]:.2f}"
    code = None  # 沒有一個在名單時，紀錄裡顯示第一個讀到的代號
    for lines in reads:
        found, read_code = _ocr_alliance(lines, blocked['names'], allowed['names'])
        if found is not None:
            return found[0], found[1], f"OCR 讀到 [{read_code}]"
        code = code or read_code
    # 只看標籤那一塊：標籤靠左對齊，左緣固定在打勾鈕左側約 266px，正常寬約 71px
    # （名字太長整行縮小時更窄），上下在打勾鈕中心上方約 4～21px。
    # 以打勾鈕為基準，視窗整個偏移時會一起移動；前後再多留約 15～25px 誤差。
    tag_band = frame[max(0, ay - 45):ay + 10, max(0, ax - 295):max(0, ax - 170)]
    for kind, templates in (('blocked', blocked['templates']), ('allowed', allowed['templates'])):
        for t in templates:
            value, _, _ = _match(tag_band, t)
            if value >= THRESHOLD:
                return kind, Path(t['name']).stem, f"標籤圖匹配度 {value:.2f}"
    if not reads:
        return 'unknown', None, '標籤圖也比對不到'
    return 'unknown', None, f"OCR 讀到 [{code}]" if code else 'OCR 讀不出聯盟代號'


def _read_applicant(sct, row_t, blocked, allowed):
    """確認一列申請者：每 MINISTER_TAG_CONFIRM_INTERVAL 秒看一次，連續
    MINISTER_TAG_CONFIRM_COUNT 次打勾鈕位置與聯盟判斷都相同才採用（防公告遮擋）。

    回傳 (frame, (ax, ay), (類別, 聯盟, 判斷依據))；這一列沒有申請者回傳 None；
    一直無法連續一致回傳 'unstable'。
    """
    # 列表剛打開或剛刪掉一列時會滑動，停穩才判斷，避免看 A 的聯盟、按到 B 的鈕
    if _wait_for_stable(sct, row_t, timeout=MINISTER_STEP_TIMEOUT) is None:
        return None
    streak = []
    for i in range(MINISTER_TAG_CONFIRM_MAX_SAMPLES):
        if i:
            _sleep(MINISTER_TAG_CONFIRM_INTERVAL)
        frame = _grab_frame(sct)
        value, loc, variant = _match(frame, row_t)
        if value < THRESHOLD:
            streak = []
            continue
        center = (loc[0] + variant['w'] // 2, loc[1] + variant['h'] // 2)
        result = _classify_applicant(frame, *center, blocked, allowed)
        if streak:
            _, last_center, last_result = streak[-1]
            if (result[:2] != last_result[:2] or abs(center[0] - last_center[0]) > 2
                    or abs(center[1] - last_center[1]) > 2):
                streak = []
        streak.append((frame, center, result))
        if len(streak) >= MINISTER_TAG_CONFIRM_COUNT:
            return streak[-1]
    return 'unstable'


def _review_applications(sct, approve_t, reject_t, confirm_t, blocked, allowed, reject_all=False):
    """官員申請視窗：依 MINISTER_REVIEW_MODE 逐一打勾／打叉。處理完的人會從列表
    消失、下一位遞補上來，所以一直判斷同一列，直到那一列沒有打勾鈕（列表清空）。

    黑白名單模式中不在名單內的人不處理、留在原位，改判斷它下面那一列。
    reject_all=True（副總統）時不看聯盟，每一列都打叉。

    以「打勾」定位每一列：打勾只出現在官員申請視窗，內政部長頁的自動上任列表
    也有打叉（那是移除鍵），所以只點「同一列有打勾」的打叉，避免誤刪上任排隊。
    """
    approved = rejected = skipped = 0
    left, top = MONITOR_REGION["left"], MONITOR_REGION["top"]
    for _ in range(MINISTER_MAX_APPLICATIONS):
        if skipped >= MINISTER_VISIBLE_ROWS:
            print(f"ℹ️ 畫面上 {skipped} 位申請者都不在黑白名單內，其餘留待手動處理")
            break
        roi = approve_t['roi']
        row_t = approve_t if not skipped or roi is None else dict(
            approve_t, roi=dict(roi, top=roi['top'] + skipped * MINISTER_ROW_PITCH))
        row = _read_applicant(sct, row_t, blocked, allowed)
        if row is None:
            break
        if row == 'unstable':
            print(f"⚠️ 第 {skipped + 1} 列申請者連續判斷結果不一致（可能被公告遮擋），停止審核這個職位")
            break
        frame, (ax, ay), (kind, alliance, detail) = row
        if reject_all:
            decision, reason = 'reject', '應徵副總統（一律拒絕）'
        elif kind == 'player':
            decision, reason = 'reject', f"是拒絕玩家 {alliance}（{detail}）"
        elif kind == 'blocked':
            decision, reason = 'reject', f"屬於拒絕聯盟 {alliance}（{detail}）"
        elif kind == 'allowed':
            decision, reason = 'approve', f"屬於放行聯盟 {alliance}（{detail}）"
        elif MINISTER_REVIEW_MODE == 'blacklist':
            decision, reason = 'approve', f'不在拒絕名單（{detail}）'
        elif MINISTER_REVIEW_MODE == 'whitelist':
            decision, reason = 'reject', f'不在放行名單（{detail}）'
        else:
            decision, reason = 'skip', f'不在黑白名單內（{detail}）'
        if decision == 'skip':
            print(f"⏭️ 申請者{reason}，不處理（列位置 y={top + ay}）")
            skipped += 1
            continue
        if decision == 'approve':
            print(f"✅ 申請者{reason}，打勾（列位置 y={top + ay}）")
            _click_at(left + ax, top + ay)
            approved += 1
        else:
            reject_band = frame[max(0, ay - 30):ay + 30, ax + 20:ax + 140]
            reject_value, reject_loc, reject_variant = _match(reject_band, reject_t)
            if reject_value < THRESHOLD:
                print(f"⚠️ 申請者{reason}，但同一列找不到打叉鈕，停止審核")
                break
            print(f"❌ 申請者{reason}，打叉（列位置 y={top + ay}）")
            _click_at(left + ax + 20 + reject_loc[0] + reject_variant['w'] // 2,
                      top + max(0, ay - 30) + reject_loc[1] + reject_variant['h'] // 2)
            rejected += 1
            # 拒絕會跳「是否取消…的申請？」確認框；勾過「今日不再提示」就不會出現
            if not _click_stable(sct, confirm_t, timeout=MINISTER_STEP_TIMEOUT):
                print("ℹ️ 沒有出現拒絕確認框（可能已勾選今日不再提示）")
        _sleep(MINISTER_DECISION_DELAY)
    kept = f"、未處理 {skipped} 筆" if skipped else ''
    print(f"--- 本職位審核完成：同意 {approved} 筆、拒絕 {rejected} 筆{kept} ---")


def _run_minister_review_sequence(sct, avatar_t, server_t, badge_t, list_t, approve_t, reject_t, confirm_t,
                                  blocked, allowed):
    """審核部長序列：頭像 → #1194 → 逐一處理左上角有驚嘆號的部長 → 每秒一下 ESC 回主畫面。

    depth 記錄目前開了幾層畫面，中途失敗時按對應次數的 ESC 退回主畫面；
    主畫面多按 ESC 會跳出退出遊戲視窗，所以不能固定按 4 下。
    """
    depth = 0

    def _back(times):
        for i in range(times):
            pyautogui.press('esc')
            if i < times - 1:
                _sleep(MINISTER_ESC_INTERVAL)

    def _abort(message):
        print(f"⚠️ {message}，按 {depth} 次 ESC 結束審核部長序列")
        _back(depth)

    print("=== 進入審核部長序列 ===")
    if not _click_stable(sct, avatar_t, timeout=MINISTER_STEP_TIMEOUT):
        _abort(f"{MINISTER_STEP_TIMEOUT:.0f} 秒內未偵測到 {avatar_t['name']}")
        return
    depth = 1
    if not _click_stable(sct, server_t, timeout=MINISTER_STEP_TIMEOUT):
        _abort(f"{MINISTER_STEP_TIMEOUT:.0f} 秒內未偵測到 {server_t['name']}")
        return
    depth = 2

    positions = 0
    # 已處理過的職位：黑白名單模式留下未處理的人、或中途停止審核時驚嘆號不會消失，
    # 要排除掉，否則會一直重進同一個職位
    handled = []
    for _ in range(MINISTER_MAX_POSITIONS):
        found = _wait_for_stable(sct, badge_t, timeout=MINISTER_STEP_TIMEOUT, exclude=handled)
        if found is None:
            break
        _, (bx, by), value = found
        handled.append((bx, by))
        region = MINISTER_VICE_PRESIDENT_REGION
        abs_x, abs_y = MONITOR_REGION["left"] + bx, MONITOR_REGION["top"] + by
        vice_president = (region['left'] <= abs_x < region['left'] + region['width']
                          and region['top'] <= abs_y < region['top'] + region['height'])
        label = '副總統（申請一律打叉）' if vice_president else '部長職位'
        print(f"✅ 偵測到有申請的{label}（匹配度: {value:.2f}）")
        _click_at(MONITOR_REGION["left"] + bx + MINISTER_CARD_OFFSET[0],
                  MONITOR_REGION["top"] + by + MINISTER_CARD_OFFSET[1])
        depth = 3
        _sleep(SEQUENCE_AFTER_CLICK_DELAY)
        if not _click_stable(sct, list_t, timeout=MINISTER_STEP_TIMEOUT):
            _abort(f"{MINISTER_STEP_TIMEOUT:.0f} 秒內未偵測到 {list_t['name']}")
            return
        depth = 4
        _review_applications(sct, approve_t, reject_t, confirm_t, blocked, allowed,
                             reject_all=vice_president)
        positions += 1
        # 退回部長總覽，再找下一個有驚嘆號的職位
        _back(2)
        depth = 2
        _sleep(MINISTER_ESC_INTERVAL)
    if positions == 0:
        print("ℹ️ 目前沒有待審核的部長申請")

    _back(depth)
    print(f"=== 審核部長序列結束（處理 {positions} 個職位；{MINISTER_REVIEW_COOLDOWN / 60:.0f} 分鐘內不再進入）===")


def solve_screen_detection():
    if not (
        TARGET_IMAGES
        or ENABLE_RALLY_SEQUENCE
        or ENABLE_HEAL_SEQUENCE
        or ENABLE_GATHER_SEQUENCE
        or ENABLE_HUNT_ZOMBIE_SEQUENCE
        or ENABLE_BASE_MONITORING
        or ENABLE_DONATE_SEQUENCE
        or ENABLE_MINISTER_REVIEW_SEQUENCE
    ):
        print("【錯誤】所有功能開關皆為 False，沒有可執行項目。")
        return

    # 預先讀取圖片並初始化每個圖片的「上次點擊時間」為 0
    templates = []
    for path in TARGET_IMAGES:
        t = _load_template(path)
        if t is not None:
            templates.append(t)

    # 載入集結序列圖片
    rally_notify = None
    rally_join = None
    rally_confirm = None
    rally_back = None
    if ENABLE_RALLY_SEQUENCE or ENABLE_GATHER_SEQUENCE or ENABLE_HUNT_ZOMBIE_SEQUENCE:
        rally_confirm = _load_template(RALLY_CONFIRM_IMAGE)
    if ENABLE_RALLY_SEQUENCE:
        rally_notify = _load_template(RALLY_NOTIFY_IMAGE)
        rally_join = _load_template(RALLY_JOIN_IMAGE)
        rally_back = _load_template(RALLY_BACK_IMAGE)
    rally_ready = ENABLE_RALLY_SEQUENCE and all(x is not None for x in (rally_notify, rally_join, rally_confirm, rally_back))

    # 載入治療序列圖片
    heal_start = None
    heal_confirm = None
    heal_lookforhelp = None
    if ENABLE_HEAL_SEQUENCE:
        heal_start = _load_template(HEAL_START_IMAGE)
        heal_confirm = _load_template(HEAL_CONFIRM_IMAGE)
        heal_lookforhelp = _load_template(HEAL_LOOKFORHELP_IMAGE)
    heal_ready = ENABLE_HEAL_SEQUENCE and all(x is not None for x in (heal_start, heal_confirm, heal_lookforhelp))

    # 載入基地監測圖片
    base_t = None
    if ENABLE_BASE_MONITORING or ENABLE_GATHER_SEQUENCE or ENABLE_HUNT_ZOMBIE_SEQUENCE:
        base_t = _load_template(BASE_IMAGE)
    base_ready = base_t is not None
    base_monitor_ready = ENABLE_BASE_MONITORING and base_ready

    # 載入採集序列圖片
    gather_find = None
    gather_select = None
    gather_gold = None
    gather_minus = None
    gather_plus = None
    gather_search = None
    gather_pickaxe = None
    gather_s3 = None
    gather_s2 = None
    gather_queue = None
    if ENABLE_GATHER_SEQUENCE:
        gather_find = _load_template(GATHER_FIND_IMAGE)
        gather_select = _load_template(GATHER_SELECT_GATHER_IMAGE)
        gather_gold = _load_template(GATHER_GOLD_MINE_IMAGE)
        gather_minus = _load_template(GATHER_MINUS_IMAGE)
        gather_plus = _load_template(GATHER_PLUS_IMAGE)
        gather_search = _load_template(GATHER_SEARCH_IMAGE)
        gather_pickaxe = _load_template(GATHER_PICKAXE_IMAGE)
        gather_queue = _load_template(GATHER_QUEUE_IMAGE)
    if ENABLE_GATHER_SEQUENCE or ENABLE_HUNT_ZOMBIE_SEQUENCE:
        gather_s3 = _load_template(GATHER_SQUAD3_IMAGE)
        gather_s2 = _load_template(GATHER_SQUAD2_IMAGE)
    gather_ready = ENABLE_GATHER_SEQUENCE and base_ready and all(x is not None for x in (
        gather_find,
        gather_select,
        gather_minus,
        gather_plus,
        gather_search,
        gather_pickaxe,
        gather_s3,
        gather_s2,
        gather_queue,
        rally_confirm,
    ))
    idle_squads = [x for x in (gather_s3, gather_s2) if x is not None]

    # 載入狩獵金幣小殭屍序列圖片
    hunt_stamina = None
    hunt_world = None
    hunt_zoomed_zombie = None
    hunt_world_base = None
    hunt_special_event = None
    hunt_daily_task = None
    hunt_attack = None
    if ENABLE_HUNT_ZOMBIE_SEQUENCE:
        hunt_stamina = _load_template(HUNT_STAMINA_IMAGE)
        hunt_world = _load_template(HUNT_WORLD_IMAGE)
        hunt_zoomed_zombie = _load_template(HUNT_ZOOMED_ZOMBIE_IMAGE)
        hunt_world_base = _load_template(HUNT_WORLD_BASE_IMAGE)
        hunt_special_event = _load_template(HUNT_SPECIAL_EVENT_IMAGE)
        hunt_daily_task = _load_template(HUNT_DAILY_TASK_IMAGE)
        hunt_attack = _load_template(HUNT_ATTACK_IMAGE)
    hunt_ready = ENABLE_HUNT_ZOMBIE_SEQUENCE and base_ready and all(x is not None for x in (
        hunt_stamina,
        hunt_world,
        hunt_zoomed_zombie,
        hunt_world_base,
        hunt_special_event,
        hunt_daily_task,
        hunt_attack,
        rally_confirm,
    ))

    # 載入同盟捐獻序列圖片（捐獻按鈕二擇一：捐獻.png / 捐獻500.png）
    donate_alliance = None
    donate_tech = None
    donate_recommend = None
    donate_button = None
    donate_button_500 = None
    if ENABLE_DONATE_SEQUENCE:
        donate_alliance = _load_template(DONATE_ALLIANCE_IMAGE)
        donate_tech = _load_template(DONATE_ALLIANCE_TECH_IMAGE)
        donate_recommend = _load_template(DONATE_RECOMMEND_TECH_IMAGE)
        donate_button = _load_template(DONATE_BUTTON_IMAGE)
        donate_button_500 = _load_template(DONATE_BUTTON_500_IMAGE)
    donate_button_ts = [t for t in (donate_button, donate_button_500) if t is not None]
    donate_ready = ENABLE_DONATE_SEQUENCE and all(x is not None for x in (
        donate_alliance, donate_tech, donate_recommend,
    )) and len(donate_button_ts) > 0

    # 載入審核部長序列圖片；模式需要的名單一張都沒有時停用
    # （黑名單空了會全部打勾、白名單空了會全部打叉）
    minister_ts = [None] * 7
    minister_blocked = minister_allowed = {'names': [], 'templates': []}
    minister_badge_t = None
    minister_problem = None
    if ENABLE_MINISTER_REVIEW_SEQUENCE:
        minister_badge_t = _load_template(MINISTER_AVATAR_BADGE_IMAGE)
        minister_ts = [_load_template(path) for path in (
            MINISTER_AVATAR_IMAGE, MINISTER_SERVER_IMAGE, MINISTER_BADGE_IMAGE, MINISTER_LIST_IMAGE,
            MINISTER_APPROVE_IMAGE, MINISTER_REJECT_IMAGE, MINISTER_CONFIRM_IMAGE,
        )]
        minister_blocked = _load_alliance_list('blocked')
        minister_allowed = _load_alliance_list('allowed')
        _OCR.reset()
        if MINISTER_REVIEW_MODE not in MINISTER_REVIEW_MODES:
            minister_problem = f"未知的審核模式 {MINISTER_REVIEW_MODE!r}"
        elif minister_badge_t is None or any(t is None for t in minister_ts):
            minister_problem = "必要圖片不齊全"
        elif MINISTER_REVIEW_MODE != 'whitelist' and not minister_blocked['names']:
            minister_problem = "黑名單沒有任何聯盟"
        elif MINISTER_REVIEW_MODE != 'blacklist' and not minister_allowed['names']:
            minister_problem = "白名單沒有任何聯盟"
    minister_ready = ENABLE_MINISTER_REVIEW_SEQUENCE and minister_problem is None

    print(f"--- 獨立冷卻模式啟動 ---")
    print(f"每張圖片獨立冷卻: {INDIVIDUAL_COOLDOWN} 秒")
    print(f"模板縮放倍率: {min(TEMPLATE_SCALES) * 100:.0f}%～{max(TEMPLATE_SCALES) * 100:.0f}%（共 {len(TEMPLATE_SCALES)} 種）")
    if TARGET_IMAGES:
        if templates:
            print(f"--- 普通偵測功能已啟用（{len(templates)}/{len(TARGET_IMAGES)} 張圖片載入）---")
        else:
            print("【警告】普通偵測圖片皆無法載入，已停用普通偵測")
    else:
        print("--- 普通偵測功能已全部停用 ---")
    if not ENABLE_RALLY_SEQUENCE:
        print("--- 集結序列功能已停用 ---")
    elif rally_ready:
        print("--- 集結序列功能已啟用 ---")
    else:
        print("【警告】集結序列圖片不齊全，已停用該功能")
    if not ENABLE_HEAL_SEQUENCE:
        print("--- 治療序列功能已停用 ---")
    elif heal_ready:
        print("--- 治療序列功能已啟用 ---")
    else:
        print("【警告】治療序列圖片不齊全，已停用該功能")
    if not ENABLE_GATHER_SEQUENCE:
        print("--- 採集序列功能已停用 ---")
    elif gather_ready:
        print("--- 採集序列功能已啟用 ---")
    else:
        print("【警告】採集序列必要圖片不齊全，已停用該功能")
    if not ENABLE_HUNT_ZOMBIE_SEQUENCE:
        print("--- 狩獵金幣小殭屍序列功能已停用 ---")
    elif hunt_ready:
        print("--- 狩獵金幣小殭屍序列功能已啟用 ---")
    else:
        print("【警告】狩獵金幣小殭屍序列必要圖片不齊全，已停用該功能")
    if not ENABLE_BASE_MONITORING:
        print("--- 基地監測功能已停用 ---")
    elif base_monitor_ready:
        print(f"--- 基地監測功能已啟用（每 {BASE_CHECK_INTERVAL:.0f} 秒檢查，連續 {BASE_MISSING_LIMIT} 次未出現按 ESC）---")
    else:
        print("【警告】找不到基地圖片，已停用基地監測")
    if not ENABLE_DONATE_SEQUENCE:
        print("--- 同盟捐獻序列功能已停用 ---")
    elif donate_ready:
        print(f"--- 同盟捐獻序列功能已啟用（每 {DONATE_INTERVAL / 3600:.0f} 小時執行一次）---")
    else:
        print("【警告】同盟捐獻序列必要圖片不齊全，已停用該功能")
    if not ENABLE_MINISTER_REVIEW_SEQUENCE:
        print("--- 審核部長序列功能已停用 ---")
    elif minister_ready:
        mode_name = {'blacklist': '黑名單', 'whitelist': '白名單', 'both': '黑白名單'}[MINISTER_REVIEW_MODE]
        lists = []
        if MINISTER_REVIEW_MODE != 'whitelist':
            lists.append('拒絕聯盟：' + '、'.join(minister_blocked['names']))
        if MINISTER_REVIEW_MODE != 'blacklist':
            lists.append('放行聯盟：' + '、'.join(minister_allowed['names']))
        lists.append('聯盟辨識：Windows OCR，讀不出來再用標籤圖' if MINISTER_OCR_ENABLED else '聯盟辨識：標籤圖')
        if MINISTER_BLOCKED_PLAYERS:
            lists.append('拒絕玩家：' + '、'.join(MINISTER_BLOCKED_PLAYERS))
            if not MINISTER_OCR_ENABLED:
                print("【警告】OCR 已關閉，認不出拒絕玩家的名字，他們會照聯盟名單處理")
        print(f"--- 審核部長序列功能已啟用（{mode_name}模式，頭像出現驚嘆號時執行，"
              f"冷卻 {MINISTER_REVIEW_COOLDOWN / 60:.0f} 分鐘；{'；'.join(lists)}）---")
    else:
        print(f"【警告】審核部長序列{minister_problem}，已停用該功能")

    if not templates and not any((rally_ready, heal_ready, gather_ready, hunt_ready, base_monitor_ready, donate_ready, minister_ready)):
        print("【錯誤】沒有任何已啟用且可載入的功能。")
        return


    # 基地監測狀態：上次檢查時間 + 連續未出現次數
    last_base_check = time.time()
    base_missing_count = 0
    last_gather_check = time.time() - GATHER_CHECK_INTERVAL
    last_hunt_check = time.time() - HUNT_CHECK_INTERVAL
    # 同盟捐獻序列的到期時間戳：只有序列「真正執行完」才會更新，若當輪被更高優先
    # 序的序列搶走（continue 到下一輪），這裡維持到期狀態，下一輪會繼續嘗試，
    # 等於排隊補做，不會被跳過或延到下一個 2 小時整點。
    last_donate_run = time.time() - DONATE_INTERVAL
    last_minister_run = time.time() - MINISTER_REVIEW_COOLDOWN

    with mss.mss() as sct:
        while True:
            _check_stopped()
            current_time = time.time()  # 取得當前系統時間

            # 1. 擷取螢幕
            screenshot = sct.grab(MONITOR_REGION)
            frame = np.array(screenshot)
            frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

            # 1.4 基地監測：每隔 BASE_CHECK_INTERVAL 秒檢查一次「基地」是否出現，
            #     連續 BASE_MISSING_LIMIT 次未出現就按 ESC 並把計數歸零重新開始
            if base_monitor_ready and current_time - last_base_check >= BASE_CHECK_INTERVAL:
                last_base_check = current_time
                base_val, _, _ = _match(frame, base_t)
                if base_val >= THRESHOLD:
                    # 只在計數從非 0 歸零時記錄；基地一直都在就不印，避免每 10 秒洗一次紀錄
                    if base_missing_count > 0:
                        print(f"🏠 偵測到 {base_t['name']}（匹配度: {base_val:.2f}），基地計數歸零（先前連續未出現 {base_missing_count} 次）")
                    base_missing_count = 0
                else:
                    base_missing_count += 1
                    print(f"⚠️ 未偵測到 {base_t['name']}（匹配度: {base_val:.2f}），連續未出現 {base_missing_count}/{BASE_MISSING_LIMIT}")
                    if base_missing_count >= BASE_MISSING_LIMIT:
                        print(f"🔄 連續 {BASE_MISSING_LIMIT} 次未偵測到基地，按下 ESC 並重置計數")
                        pyautogui.press('esc')
                        base_missing_count = 0

            # 1.45 審核部長序列（優先度最高的序列）：頭像左上有驚嘆號（有部長申請）且已過
            #      冷卻就先跑，排在集結、治療等序列之前。驚嘆號在審核完之前會一直存在，
            #      所以就算當下有其他序列在跑，結束後的下一輪也會看到驚嘆號而補跑；
            #      跳動到某一幀對不上也只是晚一輪觸發。
            if (minister_ready and current_time - last_minister_run >= MINISTER_REVIEW_COOLDOWN
                    and _match(frame, minister_badge_t)[0] >= THRESHOLD):
                print("🔔 頭像出現驚嘆號，有部長申請")
                _run_minister_review_sequence(sct, *minister_ts, minister_blocked, minister_allowed)
                last_minister_run = time.time()
                continue

            # 1.5 集結序列優先檢查：偵測到「集結提醒」後延遲確認，仍存在才進入序列
            #     這裡不沿用迴圈開頭的 frame，改重抓一張最新畫面：迴圈開頭那張在跑完
            #     前面步驟後已經過期，集結提醒若在本輪中途才彈出就會被漏掉，必須等下
            #     一輪才看得到。重抓一次約 30ms，遠小於漏掉一輪的代價。
            if rally_ready and current_time - rally_notify['last_clicked'] >= RALLY_SEQUENCE_COOLDOWN:
                rally_frame = _grab_frame(sct)
                max_val, _, _ = _match(rally_frame, rally_notify)
                if max_val >= THRESHOLD:
                    print(f"✅ 偵測到 {rally_notify['name']} (匹配度: {max_val:.2f})，等待 {RALLY_ENTRY_DELAY:.0f} 秒後再次確認")
                    _sleep(RALLY_ENTRY_DELAY)
                    frame2 = _grab_frame(sct)
                    max_val2, max_loc2, matched_variant2 = _match(frame2, rally_notify)
                    if max_val2 >= THRESHOLD:
                        print(f"✅ {rally_notify['name']} 延遲確認成功 (匹配度: {max_val:.2f} -> {max_val2:.2f})")
                        _run_rally_sequence(sct, rally_notify, rally_join, rally_confirm, rally_back, max_loc2, matched_variant2)
                        continue
                    else:
                        print(f"⚠️ {rally_notify['name']} 延遲確認失敗 (首次: {max_val:.2f}, 延遲後: {max_val2:.2f})")
                        continue

            # 1.6 治療序列優先檢查：偵測到 startmyheal 就進入序列，期間不偵測其他動作
            if heal_ready and current_time - heal_start['last_clicked'] >= HEAL_SEQUENCE_COOLDOWN:
                max_val, _, _ = _match(frame, heal_start)
                if max_val >= THRESHOLD:
                    _sleep(0.1)
                    frame2 = _grab_frame(sct)
                    max_val2, max_loc2, matched_variant2 = _match(frame2, heal_start)
                    if max_val2 >= THRESHOLD:
                        print(f"✅ {heal_start['name']} 二次確認成功 (匹配度: {max_val:.2f} -> {max_val2:.2f})")
                        _run_heal_sequence(sct, heal_start, heal_confirm, heal_lookforhelp, max_loc2, matched_variant2)
                        continue
                    else:
                        print(f"⚠️ {heal_start['name']} 二次確認失敗 (首次: {max_val:.2f}, 二次: {max_val2:.2f})")

            # 1.7 採集序列檢查：每 1 分鐘偵測一次，基地存在且沒有出征隊列時進入序列
            if gather_ready and current_time - last_gather_check >= GATHER_CHECK_INTERVAL:
                last_gather_check = current_time
                val_base, _, _ = _match(frame, base_t)
                val_queue, _, _ = _match(frame, gather_queue)

                if val_base >= THRESHOLD and val_queue < THRESHOLD:
                    print(f"✅ 採集條件成立：偵測到基地 ({val_base:.2f}) 且未偵測到出征隊列 ({val_queue:.2f})")
                    _run_gather_sequence(
                        sct,
                        gather_find,
                        gather_select,
                        gather_gold,
                        gather_minus,
                        gather_plus,
                        gather_search,
                        gather_pickaxe,
                        gather_s3,
                        gather_s2,
                        rally_confirm,
                    )
                    continue

            # 1.8 狩獵金幣小殭屍序列檢查：每 1 分鐘偵測一次體力入口
            if hunt_ready and current_time - last_hunt_check >= HUNT_CHECK_INTERVAL:
                last_hunt_check = current_time
                max_val, _, _ = _match(frame, hunt_stamina)
                if max_val >= THRESHOLD:
                    _sleep(0.1)
                    frame2 = _grab_frame(sct)
                    max_val2, max_loc2, matched_variant2 = _match(frame2, hunt_stamina)
                    if max_val2 >= THRESHOLD:
                        print(f"✅ {hunt_stamina['name']} 二次確認成功 (匹配度: {max_val:.2f} -> {max_val2:.2f})")
                        _run_hunt_zombie_sequence(
                            sct,
                            base_t,
                            hunt_world,
                            hunt_zoomed_zombie,
                            hunt_world_base,
                            hunt_special_event,
                            hunt_daily_task,
                            idle_squads,
                            hunt_attack,
                            rally_confirm,
                        )
                        continue
                    else:
                        print(f"⚠️ {hunt_stamina['name']} 二次確認失敗 (首次: {max_val:.2f}, 二次: {max_val2:.2f})")

            # 1.9 同盟捐獻序列檢查：每 DONATE_INTERVAL 秒到期一次。
            #     只有序列實際執行完才會更新 last_donate_run；若這一輪被上面任何
            #     優先序更高的序列搶走（各自 continue），到期狀態會留到下一輪，
            #     在目前序列結束後的第一個空檔補做，不會被跳過。
            if donate_ready and current_time - last_donate_run >= DONATE_INTERVAL:
                _run_donate_sequence(sct, donate_alliance, donate_tech, donate_recommend, donate_button_ts)
                last_donate_run = time.time()
                continue

            # 2. 檢查清單中的每一張圖
            for t in templates:
                # 檢查冷卻時間：如果現在時間距離上次點擊還不到 3 秒，直接跳過這張圖不偵測
                if current_time - t['last_clicked'] < INDIVIDUAL_COOLDOWN:
                    continue

                max_val, _, _ = _match(frame, t)

                if max_val >= THRESHOLD:
                    # 二次確認機制：短暫等待後再次檢測，避免誤判
                    _sleep(0.1)

                    # 重新擷取螢幕並進行第二次匹配
                    screenshot2 = sct.grab(MONITOR_REGION)
                    frame2 = np.array(screenshot2)
                    frame2 = cv2.cvtColor(frame2, cv2.COLOR_BGRA2BGR)

                    max_val2, max_loc2, matched_variant2 = _match(frame2, t)

                    # 只有兩次都檢測到才點擊
                    if max_val2 >= THRESHOLD:
                        print(f"✅ {t['name']} 二次確認成功 (匹配度: {max_val:.2f} -> {max_val2:.2f})")
                        _click_template(t, max_loc2, matched_variant2)

                        _sleep(0.1)  # 點擊後短暫等待，避免連續點擊過快
                    else:
                        print(f"⚠️ {t['name']} 二次確認失敗 (首次: {max_val:.2f}, 二次: {max_val2:.2f})") 
            
            # 降低 CPU 負擔
            _sleep(1)   # 每次迴圈結束後等待 3 秒，這樣每張圖的冷卻時間就不會被過度觸發

if __name__ == "__main__":
    try:
        if '--console' in sys.argv:
            solve_screen_detection()
        else:
            from dailywork_gui import run_gui
            run_gui(sys.modules[__name__])
    except KeyboardInterrupt:
        print("\n--- 腳本已停止 ---")
