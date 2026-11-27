"""點擊錄製工具（開發輔助用，不影響 DailyWork 主程式）。

用途：新增序列前，自己手動操作一次，這個工具會在「每次按下滑鼠左鍵的瞬間」
擷取整個畫面並記下點擊座標，之後就能從原始解析度的截圖裁出模板圖片、量 ROI。

用法：
    python click_recorder.py            # 開始錄製，按 F9 結束
    python click_recorder.py --delay 3  # 倒數 3 秒再開始

錄製中：
    滑鼠左鍵  按下瞬間擷取畫面（此時遊戲還沒反應，畫面就是「要點的那一頁」）
    ESC       只記錄按下的時間，不截圖
    F8        不點擊、只截一張圖（用來補拍某個畫面，例如特定聯盟的申請者）
    F9        結束錄製

輸出：recordings/<日期時間>/ 內的 NN_click_x_y.png、NN_snap.png 與 log.txt。
座標皆為螢幕絕對座標（實體像素），與 DailyWork 的 IMAGE_ROIS 相同。
"""
import ctypes
import ctypes.wintypes
import sys
import time
from datetime import datetime
from pathlib import Path

import mss
import mss.tools

VK_LBUTTON, VK_ESCAPE, VK_F8, VK_F9 = 0x01, 0x1B, 0x77, 0x78
POLL_SECONDS = 0.01

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # 座標與截圖都用實體像素
except (AttributeError, OSError):
    user32.SetProcessDPIAware()


def _down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _cursor():
    point = ctypes.wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def _grab(sct, path):
    monitor = sct.monitors[0]  # 所有螢幕合成的虛擬桌面
    shot = sct.grab(monitor)
    mss.tools.to_png(shot.rgb, shot.size, output=str(path))
    return monitor


def record(delay=0):
    base = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
    folder = base / 'recordings' / datetime.now().strftime('%Y%m%d_%H%M%S')
    folder.mkdir(parents=True)
    for remaining in range(int(delay), 0, -1):
        print(f'{remaining} 秒後開始錄製…')
        time.sleep(1)
    print(f'開始錄製，輸出到 {folder}')
    print('左鍵＝截圖並記錄點擊；ESC＝記錄；F8＝只截圖；F9＝結束')

    start = time.time()
    count = 0
    previous = {vk: False for vk in (VK_LBUTTON, VK_ESCAPE, VK_F8, VK_F9)}
    with mss.mss() as sct, open(folder / 'log.txt', 'w', encoding='utf-8') as log:
        def write(line):
            stamp = f'{time.time() - start:7.2f}s'
            print(f'{stamp}  {line}')
            log.write(f'{stamp}  {line}\n')
            log.flush()

        monitor = sct.monitors[0]
        write(f"虛擬桌面 left={monitor['left']} top={monitor['top']} width={monitor['width']} height={monitor['height']}")
        while True:
            pressed = {vk: _down(vk) for vk in previous}
            if pressed[VK_LBUTTON] and not previous[VK_LBUTTON]:
                x, y = _cursor()
                count += 1
                name = f'{count:02d}_click_{x}_{y}.png'
                _grab(sct, folder / name)
                write(f'左鍵 ({x}, {y}) → {name}')
            if pressed[VK_ESCAPE] and not previous[VK_ESCAPE]:
                write('ESC')
            if pressed[VK_F8] and not previous[VK_F8]:
                count += 1
                name = f'{count:02d}_snap.png'
                _grab(sct, folder / name)
                write(f'F8 截圖 → {name}')
            if pressed[VK_F9] and not previous[VK_F9]:
                write('F9 結束錄製')
                break
            previous = pressed
            time.sleep(POLL_SECONDS)
    print(f'完成，共 {count} 張截圖：{folder}')


if __name__ == '__main__':
    args = sys.argv[1:]
    record(float(args[args.index('--delay') + 1]) if '--delay' in args else 0)
