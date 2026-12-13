"""不擷取遊戲、不送出滑鼠操作的介面與停止流程驗證。"""
import json
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

import DailyWork as engine
from dailywork_gui import DailyWorkWindow, PARAMETERS, ROI_IMAGES, parse_settings, scale_range


def default_values():
    values = {
        name: str(engine.MONITOR_REGION[name] if group == '畫面' else getattr(engine, name))
        for group, fields in PARAMETERS.items() for name, *_ in fields
    }
    values['TEMPLATE_SCALE_MIN'] = str(min(engine.TEMPLATE_SCALES))
    values['TEMPLATE_SCALE_MAX'] = str(max(engine.TEMPLATE_SCALES))
    return values


class SettingsTests(unittest.TestCase):
    def test_defaults_and_negative_monitor_origin(self):
        values = default_values()
        values['left'] = '-1920'
        parsed = parse_settings(values)
        self.assertEqual(parsed['left'], -1920)
        self.assertEqual(parsed['THRESHOLD'], engine.THRESHOLD)

    def test_invalid_values_cannot_reach_automation(self):
        for name, value in (
            ('THRESHOLD', 'nan'), ('THRESHOLD', '1.1'),
            ('RALLY_ENTRY_DELAY', '-1'), ('width', '0'),
            ('BASE_MISSING_LIMIT', '1.5'), ('HUNT_SCROLL_STEPS', 'inf'),
            ('TEMPLATE_SCALE_MIN', ''), ('TEMPLATE_SCALE_MAX', 'nan'),
            ('TEMPLATE_SCALE_MIN', '1.1'),   # 下限大於上限
            ('TEMPLATE_SCALE_MIN', '0.5'),   # 相差超過 0.4，主迴圈會太慢
        ):
            with self.subTest(name=name, value=value):
                values = default_values()
                values[name] = value
                with self.assertRaises(ValueError):
                    parse_settings(values)


    def test_scale_range_steps_every_percent(self):
        values = default_values()
        values['TEMPLATE_SCALE_MIN'], values['TEMPLATE_SCALE_MAX'] = '0.95', '1.05'
        scales = parse_settings(values)['TEMPLATE_SCALES']
        self.assertEqual(len(scales), 11)
        self.assertEqual((scales[0], scales[5], scales[-1]), (0.95, 1.0, 1.05))
        self.assertEqual(scale_range(1.0, 1.0), (1.0,))
        self.assertEqual(scale_range(0.9, 0.925), (0.9, 0.91, 0.92, 0.925))  # 上限不在整數 % 上也會比對到


class StopTests(unittest.TestCase):
    def tearDown(self):
        engine.STOP_EVENT.clear()

    def test_donate_waits_between_clicks(self):
        steps = [{'name': name} for name in ('同盟', '同盟科技', '推薦科技')]
        with patch.object(engine, 'DONATE_CLICK_INTERVAL', 0.7), \
                patch.object(engine, '_detect_and_click_within', return_value=True) as click, \
                patch.object(engine, '_detect_and_hold_any_within', return_value=True), \
                patch.object(engine, '_sleep'), patch.object(engine.pyautogui, 'press'):
            engine._run_donate_sequence(None, *steps, [{'name': '捐獻'}])
        self.assertEqual([c.args[1] for c in click.call_args_list], steps)
        self.assertEqual([c.kwargs['after_click_delay'] for c in click.call_args_list], [0.7] * 3)

    def test_stop_releases_held_mouse(self):
        template = {'last_clicked': 0}
        with patch.object(engine.pyautogui, 'moveTo'), \
                patch.object(engine.pyautogui, 'mouseDown', side_effect=engine.STOP_EVENT.set), \
                patch.object(engine.pyautogui, 'mouseUp') as release:
            with self.assertRaises(engine.AutomationStopped):
                engine._hold_template(template, (0, 0), {'w': 10, 'h': 10}, 60)
            release.assert_called_once()

    def test_runtime_click_delay_uses_current_setting(self):
        with patch.object(engine, 'SEQUENCE_AFTER_CLICK_DELAY', 0.37), \
                patch.object(engine, '_grab_frame'), \
                patch.object(engine, '_match', return_value=(1, (0, 0), {})), \
                patch.object(engine, '_click_template'), \
                patch.object(engine, '_sleep') as sleep:
            self.assertTrue(engine._detect_and_click_within(None, {'name': 'test'}, 1))
            sleep.assert_called_once_with(0.37)


class AllianceOcrTests(unittest.TestCase):
    def test_codes_are_parsed_from_misread_brackets(self):
        # 實測的 OCR 結果：右括號被讀成 1、l、I、J，左括號被讀成「(」
        for text, code in (('[ZMbY1 Nooufll', 'ZMbY'), ('[Yan8J', 'Yan8'), ('(OppAl Nilsmori', 'OppA'),
                           ('[NZMI S mid', 'NZM'), ('[NEX4] TEHHIJAU', 'NEX4')):
            with self.subTest(text=text):
                self.assertEqual(engine._ocr_alliance_codes([text])[0], code)
        self.assertEqual(engine._ocr_alliance_codes(['ZMbY1 Nooufll']), [])  # 沒讀到左括號不採用
        self.assertEqual(engine._ocr_alliance_codes([]), [])

    def test_matching_tolerates_confusable_characters_only_exactly(self):
        blocked, allowed = ['BTFC'], ['Yan8', 'Clwn', 'ABC1']
        self.assertEqual(engine._ocr_alliance(['[Yang] x'], blocked, allowed)[0], ('allowed', 'Yan8'))
        self.assertEqual(engine._ocr_alliance(['[CIwnl x'], blocked, allowed)[0], ('allowed', 'Clwn'))
        self.assertEqual(engine._ocr_alliance(['[BTFC1 x'], blocked, allowed)[0], ('blocked', 'BTFC'))
        self.assertEqual(engine._ocr_alliance(['[ABC11 x'], blocked, allowed)[0], ('allowed', 'ABC1'))
        self.assertEqual(engine._ocr_alliance(['[Yan x'], blocked, allowed)[0], None)  # 不能只是包含在內
        self.assertEqual(engine._ocr_alliance(['[flp91 Kunal'], blocked, allowed), (None, 'flp9'))
        self.assertEqual(engine._ocr_alliance(None, blocked, allowed), (None, None))

    def test_ocr_result_decides_before_tag_images(self):
        frame = engine.np.zeros((1080, 1920, 3), engine.np.uint8)
        blocked = {'names': ['BTFC'], 'templates': []}
        allowed = {'names': ['Abcd'], 'templates': []}  # 只有打字輸入、沒有標籤圖
        with patch.object(engine._OCR, 'read', return_value=['[Abcd1 Someone']):
            self.assertEqual(engine._classify_applicant(frame, 1013, 259, blocked, allowed)[:2], ('allowed', 'Abcd'))
        with patch.object(engine._OCR, 'read', return_value=['[Wxyz1 Someone']):
            self.assertEqual(engine._classify_applicant(frame, 1013, 259, blocked, allowed),
                             ('unknown', None, 'OCR 讀到 [Wxyz]'))
        with patch.object(engine._OCR, 'read', return_value=None):  # OCR 不能用時改看標籤圖
            self.assertEqual(engine._classify_applicant(frame, 1013, 259, blocked, allowed)[:2], ('unknown', None))

    def test_other_zoom_levels_are_tried_when_ocr_drops_the_tag(self):
        # 實測「[FZO] S mid」放大 3 倍時整個標籤被漏掉，只讀到「S mid」，2 倍、4 倍讀得到
        frame = engine.np.zeros((1080, 1920, 3), engine.np.uint8)
        blocked = {'names': [], 'templates': []}
        allowed = {'names': ['FZO'], 'templates': []}
        first = engine._name_line(frame, 1013, 259).shape

        def read(image):
            return ['S mid'] if image.shape == first else ['[FZOI S mid']

        with patch.object(engine._OCR, 'read', side_effect=read):
            self.assertEqual(engine._classify_applicant(frame, 1013, 259, blocked, allowed)[:2], ('allowed', 'FZO'))

        def read_name(image):  # 第一種倍率漏掉名字、別的倍率才讀到：拒絕玩家仍要擋下
            return ['[FZOI'] if image.shape == first else ['[FZOI Mr KuMqUaT pAnTs']

        with patch.object(engine._OCR, 'read', side_effect=read_name), \
                patch.object(engine, 'MINISTER_BLOCKED_PLAYERS', ('Mr KuMqUaT pAnTs',)):
            self.assertEqual(engine._classify_applicant(frame, 1013, 259, blocked, allowed)[:2],
                             ('player', 'Mr KuMqUaT pAnTs'))

    def test_blocked_player_is_found_by_name_with_ocr_mistakes(self):
        players = ['Mr KuMqUaT pAnTs']
        for lines in (['[FZOI Mr KuMqUaT pAnTs'],          # 手機截圖實測的 OCR 結果是 [FZ01Mr KuMqUaT pAnTs
                      ['[FZ01Mr KuMqUaT pAnTs'],
                      ['[FZO] mr kumquat pants'],          # 大小寫不分
                      ['[FZO] Mr KuMgUaT pAnTs'],          # 讀錯一個字
                      ['[FZO] Mr KuMqUaT', 'pAnTs'],       # 名字太長換行
                      ['[ABCD] Mr KuMqUaT pAnTs']):        # 換了聯盟也一樣
            with self.subTest(lines=lines):
                self.assertEqual(engine._ocr_blocked_player(lines, players)[0], 'Mr KuMqUaT pAnTs')
        for lines in (['[FZO] Mr Kumquat'], ['[FZO] Mr Pants'], ['[FZO] KuMqUaT'], ['[Yan8] Someone Else'], [], None):
            with self.subTest(lines=lines):
                self.assertIsNone(engine._ocr_blocked_player(lines, players))
        self.assertIsNone(engine._ocr_blocked_player(['[FZO] abc'], ['abc']))  # 太短的名字不採用
        self.assertFalse(engine.is_player_name('陳小明'))  # OCR 只讀英文

    def test_blocked_player_is_rejected_even_in_allowed_alliance(self):
        frame = engine.np.zeros((1080, 1920, 3), engine.np.uint8)
        blocked = {'names': [], 'templates': []}
        allowed = {'names': ['FZO'], 'templates': []}
        with patch.object(engine._OCR, 'read', return_value=['[FZO1 Mr KuMqUaT pAnTs']):
            self.assertEqual(engine._classify_applicant(frame, 1013, 259, blocked, allowed)[:2], ('allowed', 'FZO'))
            with patch.object(engine, 'MINISTER_BLOCKED_PLAYERS', ('Mr KuMqUaT pAnTs',)):
                self.assertEqual(engine._classify_applicant(frame, 1013, 259, blocked, allowed)[:2],
                                 ('player', 'Mr KuMqUaT pAnTs'))


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.saved = {name: value for name, value in vars(engine).items() if name.isupper()}
        self.saved['MONITOR_REGION'] = dict(engine.MONITOR_REGION)
        # 設定檔改寫到暫存目錄，避免讀到或覆蓋使用者真正存下的預設。
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings_path = Path(directory.name) / 'settings.json'
        patcher = patch('dailywork_gui.SETTINGS_PATH', self.settings_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = tk.Tk()
        self.window = DailyWorkWindow(self.root, engine)
        self.root.update()

    def tearDown(self):
        engine.STOP_EVENT.set()
        if self.window.worker is not None:
            self.window.worker.join(timeout=3)
        try:
            self.root.after_cancel(self.window.poll_id)
            self.root.destroy()
        except tk.TclError:
            pass
        for name, value in self.saved.items():
            setattr(engine, name, value)
        engine.STOP_EVENT.clear()

    def pump_until(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(predicate())

    def test_start_minimizes_applies_options_and_can_restart(self):
        entered = threading.Event()

        def fake_run():
            entered.set()
            engine._sleep(60)

        for variable in self.window.features.values():
            variable.set(False)
        self.window.features['ENABLE_HELP_DETECTION'].set(True)
        self.window.values['RALLY_ENTRY_DELAY'].set('1.25')
        self.window.minister_mode.set('白名單')
        with patch.object(engine, 'solve_screen_detection', side_effect=fake_run) as run:
            self.window.start()
            self.root.update()
            self.assertEqual(self.root.state(), 'iconic')
            self.assertEqual(engine.TARGET_IMAGES, [engine.HELP_IMAGE])
            self.assertEqual(engine.RALLY_ENTRY_DELAY, 1.25)
            self.assertEqual(engine.MINISTER_REVIEW_MODE, 'whitelist')
            self.window.start()
            self.pump_until(entered.is_set)
            self.assertEqual(run.call_count, 1)
            self.window.stop()
            self.pump_until(lambda: self.window.worker is None)
            self.assertEqual(self.root.state(), 'normal')
            entered.clear()
            self.window.start()
            self.pump_until(entered.is_set)
            self.assertEqual(run.call_count, 2)
            self.window.close()
            self.pump_until(lambda: self.window.worker is None)
            with self.assertRaises(tk.TclError):
                self.root.winfo_exists()

    def test_invalid_input_keeps_window_open_and_engine_unchanged(self):
        self.window.values['THRESHOLD'].set('nan')
        with patch('dailywork_gui.messagebox.showerror') as error:
            self.window.start()
            error.assert_called_once()
        self.assertIsNone(self.window.worker)
        self.assertEqual(self.root.state(), 'normal')
        self.assertEqual(engine.THRESHOLD, self.saved['THRESHOLD'])

    def reopen(self):
        self.root.after_cancel(self.window.poll_id)
        self.root.destroy()
        self.root = tk.Tk()
        self.window = DailyWorkWindow(self.root, engine)
        self.root.update()

    def test_saved_settings_become_next_defaults(self):
        self.window.features['ENABLE_GATHER_SEQUENCE'].set(True)
        self.window.features['ENABLE_HELP_DETECTION'].set(False)
        self.window.values['RALLY_ENTRY_DELAY'].set('2.5')
        self.window.values['left'].set('-1920')
        self.window.values['TEMPLATE_SCALE_MIN'].set('0.9')
        self.window.values['TEMPLATE_SCALE_MAX'].set('1.1')
        self.window.click_mode.set('固定座標')
        self.window.minister_mode.set('黑白名單')
        self.window.save()
        self.assertTrue(self.settings_path.exists())
        self.assertEqual(engine.RALLY_ENTRY_DELAY, self.saved['RALLY_ENTRY_DELAY'])  # 儲存不直接改執行中的設定
        self.reopen()
        self.assertTrue(self.window.features['ENABLE_GATHER_SEQUENCE'].get())
        self.assertFalse(self.window.features['ENABLE_HELP_DETECTION'].get())
        self.assertEqual(self.window.values['RALLY_ENTRY_DELAY'].get(), '2.5')
        self.assertEqual(self.window.values['left'].get(), '-1920')
        self.assertEqual(self.window.values['TEMPLATE_SCALE_MIN'].get(), '0.9')
        self.assertEqual(self.window.values['TEMPLATE_SCALE_MAX'].get(), '1.1')
        self.assertEqual(self.window.click_mode.get(), '固定座標')
        self.assertEqual(self.window.minister_mode.get(), '黑白名單')
        self.assertIn('已載入', self.window.notice.cget('text'))

    def test_alliance_lists_can_be_picked_saved_and_applied(self):
        tags = engine.list_alliance_tags()
        name = next(n for n, (_path, kind) in tags.items() if kind == 'allowed')
        self.assertEqual(self.window.alliances, {n: kind for n, (_path, kind) in tags.items()})  # 預設依資料夾
        self.window.page.set('部長')
        self.window.show_page()
        self.root.update()
        self.window.alliance_buttons['blocked'].invoke()
        self.root.update()
        boxes = {w.cget('text'): w for w in self.window.alliance_panel.winfo_children() if w.winfo_class() == 'TCheckbutton'}
        self.assertEqual(set(boxes), set(tags))  # 兩個資料夾的聯盟都能選
        boxes[name].invoke()
        self.assertIn(name, self.window.alliances_in('blocked'))
        self.assertNotIn(name, self.window.alliances_in('allowed'))
        boxes[name].invoke()
        self.assertEqual(self.window.alliances[name], 'none')
        self.window.alliance_buttons['blocked'].invoke()
        self.assertIsNone(self.window.alliance_panel)
        self.window.alliance_buttons['blocked'].invoke()
        self.window.alliance_panel.winfo_children()[0].event_generate('<Button-1>')
        self.assertIsNotNone(self.window.alliance_panel)  # 點選單裡面不收起
        self.window.log.event_generate('<Button-1>')
        self.assertIsNone(self.window.alliance_panel)  # 點外面收起
        self.window.save()
        self.reopen()
        self.assertEqual(self.window.alliances[name], 'none')
        self.window.choose_alliance(name, 'blocked', True)
        with patch.object(engine, 'solve_screen_detection'):
            self.window.start()
            self.pump_until(lambda: self.window.worker is None)
        loaded = {kind: {Path(t['name']).stem for t in engine._load_alliance_tags(kind)} for kind in ('blocked', 'allowed')}
        self.assertIn(name, loaded['blocked'])
        self.assertNotIn(name, loaded['allowed'])

    def test_typed_alliance_code_is_added_saved_and_applied(self):
        self.window.page.set('部長')
        self.window.show_page()
        self.root.update()
        self.window.alliance_buttons['allowed'].invoke()
        self.root.update()
        entry = self.window.alliance_panel.code_entry
        entry.insert(0, ' [Qw3r] ')
        entry.focus_force()
        self.root.update()
        entry.event_generate('<Return>')
        self.assertEqual(self.window.alliances['Qw3r'], 'allowed')
        self.assertIsNotNone(self.window.alliance_panel)  # 新增後選單重開，顯示新的聯盟
        boxes = [w.cget('text') for w in self.window.alliance_panel.winfo_children() if w.winfo_class() == 'TCheckbutton']
        self.assertIn('Qw3r', boxes)
        for code in ('ab', 'Yan8!', 'YanB', 'yan8'):  # 格式不對、和 Yan8 太像（OCR 分不出來）
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.window.add_alliance('allowed', code)
        self.window.save()
        self.reopen()
        self.assertEqual(self.window.alliances['Qw3r'], 'allowed')
        with patch.object(engine, 'solve_screen_detection'):
            self.window.start()
            self.pump_until(lambda: self.window.worker is None)
        self.assertIn('Qw3r', engine.alliance_names('allowed'))
        self.assertNotIn('Qw3r', engine.alliance_names('blocked'))

    def drag(self, canvas, start, end):
        canvas.event_generate('<ButtonPress-1>', x=start[0], y=start[1])
        canvas.event_generate('<B1-Motion>', x=end[0], y=end[1])
        canvas.event_generate('<ButtonRelease-1>', x=end[0], y=end[1])
        self.root.update()

    def test_search_region_is_framed_by_mouse_saved_and_applied(self):
        frame = engine.np.zeros((1080, 1920, 3), engine.np.uint8)
        region = {'left': 0, 'top': 0, 'width': 1920, 'height': 1080}
        self.root.withdraw()  # pick_roi 會先藏起中控台再截圖
        selector = self.window.open_roi_selector('HELP_IMAGE', frame, region)
        self.root.update()
        canvas = selector.winfo_children()[0]
        self.drag(canvas, (500, 300), (505, 303))  # 比圖示還小：擋下，選取畫面還開著
        self.assertNotIn('HELP_IMAGE', self.window.rois)
        self.assertIsNotNone(self.window.roi_selector)
        self.drag(canvas, (900, 700), (600, 400))  # 往左上拖也可以
        roi = {'top': 400, 'left': 600, 'width': 300, 'height': 300}
        self.assertEqual(self.window.rois['HELP_IMAGE'], roi)
        self.assertIsNone(self.window.roi_selector)
        self.assertEqual(self.root.state(), 'normal')
        self.assertIn('600,400  300×300', self.window.roi_buttons['HELP_IMAGE'].cget('text'))
        # Esc 取消不會改動
        selector = self.window.open_roi_selector('HEAL_START_IMAGE', frame, region)
        selector.event_generate('<Escape>')
        self.root.update()
        self.assertNotIn('HEAL_START_IMAGE', self.window.rois)
        self.window.set_roi('BASE_IMAGE', None)  # 「全畫面」連程式內建的範圍也取消
        self.window.save()
        self.reopen()
        self.assertEqual(self.window.rois, {'HELP_IMAGE': roi, 'BASE_IMAGE': None})
        with patch.object(engine, 'solve_screen_detection'):
            self.window.start()
            self.pump_until(lambda: self.window.worker is None)
        self.assertEqual(engine._load_template(engine.HELP_IMAGE)['roi'], roi)
        self.assertIsNone(engine._load_template(engine.BASE_IMAGE)['roi'])
        self.assertEqual(engine._load_template(engine.RALLY_NOTIFY_IMAGE)['roi'],
                         engine.IMAGE_ROIS[engine.RALLY_NOTIFY_IMAGE])  # 沒框過的維持內建

    def test_sequence_step_images_can_be_framed(self):
        # 引擎裡每張圖都要能在介面框（打叉只在打勾那一列裡找，設範圍反而會壞）
        names = [name for name, _label in ROI_IMAGES]
        images = {name for name in vars(engine) if name.endswith('_IMAGE')}
        self.assertEqual(images - set(names), {'MINISTER_REJECT_IMAGE'})
        self.assertEqual(len(names), len(set(names)))
        names = set(names)
        self.assertEqual(set(self.window.roi_buttons), names)
        for index, title in enumerate(self.window.roi_pages):  # 下拉選單每一項都能切換
            self.window.roi_menu.invoke(index)
            self.root.update()
            self.assertEqual(self.window.roi_group.get(), title)
            self.assertIn(title, self.window.roi_group_button.cget('text'))
        roi = {'top': 800, 'left': 700, 'width': 500, 'height': 200}
        self.window.set_roi('RALLY_CONFIRM_IMAGE', roi)
        self.window.save()
        self.reopen()
        with patch.object(engine, 'solve_screen_detection'):
            self.window.start()
            self.pump_until(lambda: self.window.worker is None)
        self.assertEqual(engine._load_template(engine.RALLY_CONFIRM_IMAGE)['roi'], roi)

    def test_default_button_restores_builtin_region(self):
        builtin = engine.IMAGE_ROIS[engine.DONATE_ALLIANCE_IMAGE]
        self.window.set_roi('DONATE_ALLIANCE_IMAGE', {'top': 1, 'left': 2, 'width': 300, 'height': 300})
        self.window.reset_roi('DONATE_ALLIANCE_IMAGE')
        self.assertEqual(self.window.current_roi('DONATE_ALLIANCE_IMAGE'), builtin)
        self.window.set_roi('HEAL_CONFIRM_IMAGE', {'top': 1, 'left': 2, 'width': 300, 'height': 300})
        self.window.reset_roi('HEAL_CONFIRM_IMAGE')
        self.assertIsNone(self.window.current_roi('HEAL_CONFIRM_IMAGE'))

    def test_approve_region_cannot_cover_two_rows(self):
        frame = engine.np.zeros((1080, 1920, 3), engine.np.uint8)
        region = {'left': -4000, 'top': 0, 'width': 1920, 'height': 1080}
        self.root.withdraw()
        selector = self.window.open_roi_selector('MINISTER_APPROVE_IMAGE', frame, region)
        self.root.update()
        canvas = selector.winfo_children()[0]
        self.drag(canvas, (900, 300), (1100, 500))  # 高 200，包到第二列：擋下
        self.assertNotIn('MINISTER_APPROVE_IMAGE', self.window.rois)
        self.assertIsNotNone(self.window.roi_selector)
        self.drag(canvas, (900, 300), (1100, 390))
        self.assertEqual(self.window.rois['MINISTER_APPROVE_IMAGE']['height'], 90)

    def test_region_selector_shows_the_image_to_frame(self):
        frame = engine.np.zeros((1080, 1920, 3), engine.np.uint8)
        region = {'left': -4000, 'top': 0, 'width': 1920, 'height': 1080}  # 開在螢幕外，測試不干擾畫面
        sample = engine._imread_unicode(engine.HELP_IMAGE)

        def shown_preview(selector):
            canvas = selector.winfo_children()[0]
            items = [item for item in canvas.find_all() if canvas.type(item) == 'image'
                     and canvas.itemcget(item, 'image') == str(selector.preview)]
            self.assertEqual(len(items), 1)  # 「要框的圖」有畫在框選畫面上
            return canvas.coords(items[0])

        self.root.withdraw()
        selector = self.window.open_roi_selector('HELP_IMAGE', frame, region)
        self.root.update()
        self.assertGreaterEqual(selector.preview.height(), sample.shape[0])  # 小圖示會放大顯示
        self.assertLess(shown_preview(selector)[1], 200)  # 提示列預設在上方
        selector.event_generate('<Escape>')
        self.root.update()
        # 目前範圍貼在畫面最上面時，提示列改放下方，免得蓋住藍虛線
        self.window.set_roi('HELP_IMAGE', {'top': 0, 'left': -3900, 'width': 300, 'height': 100})
        self.root.withdraw()
        selector = self.window.open_roi_selector('HELP_IMAGE', frame, region)
        self.root.update()
        self.assertGreater(shown_preview(selector)[1], 900)
        selector.event_generate('<Escape>')
        self.root.update()

    def test_alliance_added_after_saving_uses_its_folder(self):
        self.window.save()
        self.reopen()
        tags = dict(engine.list_alliance_tags(), NEWA=(Path('NEWA.png'), 'allowed'))
        with patch.object(engine, 'list_alliance_tags', return_value=tags):
            self.window.refresh_alliances()
        self.assertIn('NEWA', self.window.alliances_in('allowed'))

    def test_blocked_players_are_saved_and_applied(self):
        self.window.blocked_players.set(' Mr KuMqUaT pAnTs ，Bad Guy99,Mr KuMqUaT pAnTs、 ')
        self.window.save()
        self.reopen()
        self.assertEqual(self.window.blocked_players.get(), 'Mr KuMqUaT pAnTs，Bad Guy99')
        with patch.object(engine, 'solve_screen_detection'):
            self.window.start()
            self.pump_until(lambda: self.window.worker is None)
        self.assertEqual(engine.MINISTER_BLOCKED_PLAYERS, ('Mr KuMqUaT pAnTs', 'Bad Guy99'))
        self.window.blocked_players.set('Mr KuMqUaT pAnTs，ab')  # 太短：擋下不執行
        with patch('dailywork_gui.messagebox.showerror') as error:
            self.window.start()
        error.assert_called_once()
        self.assertIsNone(self.window.worker)

    def test_empty_list_needed_by_mode_blocks_start(self):
        self.window.features['ENABLE_MINISTER_REVIEW_SEQUENCE'].set(True)
        self.window.minister_mode.set('白名單')
        for name in list(self.window.alliances):
            self.window.choose_alliance(name, 'blocked', True)
        with patch('dailywork_gui.messagebox.showerror') as error:
            self.window.start()
        error.assert_called_once()
        self.assertIsNone(self.window.worker)

    def test_invalid_values_are_not_saved(self):
        self.window.values['THRESHOLD'].set('2')
        with patch('dailywork_gui.messagebox.showerror') as error:
            self.window.save()
        error.assert_called_once()
        self.assertFalse(self.settings_path.exists())

    def test_damaged_settings_file_falls_back_to_defaults(self):
        self.settings_path.write_text('{損毀', encoding='utf-8')
        self.reopen()
        self.assertEqual(self.window.values['THRESHOLD'].get(), str(engine.THRESHOLD))
        self.assertIn('無法讀取', self.window.notice.cget('text'))

    def test_saved_values_with_wrong_types_are_ignored(self):
        self.settings_path.write_text(json.dumps({
            'features': {'ENABLE_HELP_DETECTION': 'yes'},
            'values': {'THRESHOLD': 'abc', 'RALLY_ENTRY_DELAY': 1.5, 'TEMPLATE_SCALES': 'x'},
            'click_mode': 'nowhere',
            'minister_mode': 'nowhere',
            'minister_alliances': {'NEX4': ['blocked'], 'BTFC': 3},
            'image_rois': {'HELP_IMAGE': {'top': 1}, 'NOPE_IMAGE': None, 'BASE_IMAGE': None,
                           'EXIT_GAME_IMAGE': {'top': 0, 'left': 0, 'width': 0, 'height': 5}},
        }), encoding='utf-8')
        self.reopen()
        self.assertEqual(self.window.rois, {'BASE_IMAGE': None})
        self.assertEqual(self.window.selected_minister_mode(), engine.MINISTER_REVIEW_MODE)
        self.assertEqual(self.window.alliance_choices, {})
        self.assertEqual(self.window.features['ENABLE_HELP_DETECTION'].get(), engine.ENABLE_HELP_DETECTION)
        self.assertEqual(self.window.values['THRESHOLD'].get(), str(engine.THRESHOLD))
        self.assertEqual(self.window.values['RALLY_ENTRY_DELAY'].get(), '1.5')
        self.assertEqual(self.window.values['TEMPLATE_SCALE_MIN'].get(), str(min(engine.TEMPLATE_SCALES)))
        self.assertEqual(self.window.values['TEMPLATE_SCALE_MAX'].get(), str(max(engine.TEMPLATE_SCALES)))

    def test_worker_error_restores_window_and_reports_failure(self):
        with patch.object(engine, 'solve_screen_detection', side_effect=RuntimeError('測試錯誤')), \
                patch('dailywork_gui.messagebox.showerror') as error:
            self.window.start()
            self.pump_until(lambda: self.window.worker is None)
            self.assertIn('測試錯誤', self.window.failure)
            self.assertEqual(self.root.state(), 'normal')
            error.assert_called_once()


if __name__ == '__main__':
    unittest.main()
