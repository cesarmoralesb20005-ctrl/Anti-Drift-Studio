"""Automated unit and offscreen PySide6 UI tests for Anti-Drift Studio."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from antidrift.clips.clips_config import (
    ClipsConfig,
    load_clips_config,
    save_clips_config,
)
from antidrift.clips.hotkey_listener import (
    parse_combo_evdev,
    qt_seq_to_xdg_trigger,
)
from antidrift.clips.recorder import (
    GsrBackend,
    build_gsr_args,
    detect_gsr_backend,
    resolve_capture_target,
)
from antidrift.clips.voice_trigger import (
    find_vosk_model_dir,
    match_wake_phrase,
    parse_wake_phrases,
    validate_phrase_words,
    vosk_is_available,
)
from antidrift.config import (
    DEFAULT_VIRTUAL_NAME,
    AntiDriftConfig,
    apply_axial_deadzone,
    apply_hair_trigger,
    compute_corrected_stick,
    deadzone_raw_bounds,
    load_config,
    load_device_config,
    normalize_axis,
    sanitize_virtual_name,
    save_config,
    save_device_config,
    scale_hw_to_i16,
    scale_trig_to_1023,
)
from antidrift.evdev_reader import ControllerState
from antidrift.macros import (
    MacroDef,
    MacroStep,
    create_preset_macro,
    load_macros,
    save_macros,
)
from antidrift.main_window import MainWindow
from antidrift.profiles import (
    detect_matching_profile,
    load_profile_store,
    save_profile_store,
)
from antidrift.service_ctrl import (
    check_sdl_ignore_env,
    check_uinput_access,
    get_service_status,
)
from antidrift.widgets.circularity_dialog import CircularityTestDialog


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class ConfigAndUniversalMathTests(unittest.TestCase):
    def test_default_neutral_config_and_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "nonexistent.conf"
            defaults = load_config(missing)
            self.assertEqual((defaults.center_lx, defaults.center_ly), (0, 0))
            self.assertEqual((defaults.center_rx, defaults.center_ry), (0, 0))

            path = Path(tmp) / "xbox-antidrift.conf"
            cfg = AntiDriftConfig(
                center_lx=1700,
                center_ly=250,
                dz_l=0.15,
                center_rx=3000,
                center_ry=-10350,
                dz_r=0.18,
                dz_mode="hybrid",
                outer_comp_l=0.12,
                outer_comp_r=0.08,
                low_latency=True,
                response_curve=0.78,
                hair_trigger=True,
                debounce_ms=15,
                rumble_gain=65,
                swap_nintendo=True,
                multi_controller=False,
                device_path="/dev/input/event12",
                virtual_name="Mando de Cesar",
            )
            save_config(cfg, path)
            loaded = load_config(path)
            self.assertEqual(loaded, cfg)

    def test_virtual_name_and_multipad_device_configs(self) -> None:
        self.assertEqual(sanitize_virtual_name("   "), DEFAULT_VIRTUAL_NAME)
        self.assertEqual(sanitize_virtual_name("Mando   de\nCesar"), "Mando de Cesar")
        self.assertLessEqual(len(sanitize_virtual_name("á" * 60).encode("utf-8")), 79)

        with tempfile.TemporaryDirectory() as tmp:
            dev_conf = Path(tmp) / "devices.conf"
            base = AntiDriftConfig(virtual_name="Global Pad", dz_l=0.14, multi_controller=True)

            pad1_cfg = AntiDriftConfig(
                center_lx=-1200,
                dz_l=0.16,
                virtual_name="Mando de Cesar",
                swap_nintendo=False,
            )
            pad2_cfg = AntiDriftConfig(
                center_rx=2400,
                dz_r=0.22,
                virtual_name="Mando Switch Ana",
                swap_nintendo=True,
            )
            save_device_config("045e:02d1|usb-1", pad1_cfg, label="Xbox Pad", path=dev_conf)
            save_device_config("057e:2009|uniq:aa:bb", pad2_cfg, label="Pro Pad", path=dev_conf)

            r1 = load_device_config("045e:02d1|usb-1", base, path=dev_conf)
            r2 = load_device_config("057e:2009|uniq:aa:bb", base, path=dev_conf)
            r_unknown = load_device_config("1234:5678|usb-9", base, path=dev_conf)

            self.assertEqual(r1.virtual_name, "Mando de Cesar")
            self.assertEqual(r1.center_lx, -1200)
            self.assertEqual(r2.virtual_name, "Mando Switch Ana")
            self.assertEqual(r2.center_rx, 2400)
            self.assertTrue(r2.swap_nintendo)
            self.assertEqual(r_unknown.virtual_name, "Global Pad")

    def test_daemon_c_compiles_cleanly(self) -> None:
        import shutil
        import subprocess

        gcc = shutil.which("gcc")
        if gcc is None:
            self.skipTest("gcc not installed")
        daemon_c = Path(__file__).resolve().parent.parent / "daemon" / "xbox-antidrift.c"
        with tempfile.TemporaryDirectory() as tmp:
            out_bin = Path(tmp) / "xbox-antidrift"
            res = subprocess.run(
                [gcc, "-O2", "-Wall", "-Wextra", "-Werror", str(daemon_c), "-o", str(out_bin), "-lm"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(out_bin.exists())

    def test_bluetooth_uhid_not_virtual(self) -> None:
        from antidrift.evdev_reader import _is_virtual_sys_device

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Simulated BlueZ uhid Bluetooth Joy-Con: /virtual/misc/uhid/... must NOT be treated as virtual uinput
            bt_real = root / "devices" / "virtual" / "misc" / "uhid" / "0005:057E:2006.0007" / "input" / "input50"
            bt_real.mkdir(parents=True)
            (bt_real / "uevent").write_text('PHYS="00:1a:7d:da:71:11"\n', encoding="utf-8")
            (bt_real / "phys").write_text("00:1a:7d:da:71:11\n", encoding="utf-8")
            ev_bt = root / "class_input" / "event257"
            ev_bt.mkdir(parents=True)
            (ev_bt / "device").symlink_to(bt_real)
            self.assertFalse(_is_virtual_sys_device(ev_bt, "Joy-Con (L)", "00:1a:7d:da:71:11"))

            # Simulated uinput virtual pad: /virtual/input/... MUST be treated as virtual
            virt_real = root / "devices" / "virtual" / "input" / "input60"
            virt_real.mkdir(parents=True)
            (virt_real / "uevent").write_text('PHYS="antidrift:event257"\n', encoding="utf-8")
            ev_virt = root / "class_input" / "event258"
            ev_virt.mkdir(parents=True)
            (ev_virt / "device").symlink_to(virt_real)
            self.assertTrue(_is_virtual_sys_device(ev_virt, "Custom Joy-Con", "antidrift:event257"))

    def test_universal_axis_scaling(self) -> None:
        self.assertEqual(scale_hw_to_i16(0, 0, 255), -32768)
        self.assertEqual(scale_hw_to_i16(255, 0, 255), 32767)
        self.assertLess(abs(scale_hw_to_i16(128, 0, 255)), 260)
        self.assertEqual(scale_hw_to_i16(-12345, -32768, 32767), -12345)
        self.assertEqual(scale_trig_to_1023(0, 0, 255), 0)
        self.assertEqual(scale_trig_to_1023(255, 0, 255), 1023)

    def test_deadzone_shapes_and_outer_compensation(self) -> None:
        # Axial deadzone
        ox, oy = compute_corrected_stick(3000, -10350, 3000, -10350, 0.18, dz_mode="axial")
        self.assertEqual((ox, oy), (0, 0))

        # Radial deadzone zeros diagonal inside radius 0.20
        rx, ry = compute_corrected_stick(4000, 4000, 0, 0, 0.20, dz_mode="radial")
        self.assertEqual((rx, ry), (0, 0))

        # Hybrid deadzone snaps small off-axis tilt onto axis
        hx, hy = compute_corrected_stick(16000, 1200, 0, 0, 0.20, dz_mode="hybrid")
        self.assertGreater(hx, 8000)
        self.assertEqual(hy, 0)

        # Anti-Slowturn outer compensation: 85% physical throw reaches full 32767 when outer_comp=0.15
        ox_comp, _ = compute_corrected_stick(
            round(0.85 * 32767), 0, 0, 0, 0.12, dz_mode="axial", outer_comp=0.15
        )
        self.assertEqual(ox_comp, 32767)

        # Response curve & hair-trigger
        self.assertGreater(
            apply_axial_deadzone(0.45, 0.12, curve=0.78),
            apply_axial_deadzone(0.45, 0.12, curve=1.0),
        )
        self.assertEqual(apply_hair_trigger(50, True), 0)
        self.assertEqual(apply_hair_trigger(150, True), 1023)
        self.assertEqual(normalize_axis(32767, 3000), 1.0)

    def test_deadzone_raw_bounds(self) -> None:
        lo, hi = deadzone_raw_bounds(0, 0.20)
        self.assertLess(lo, -6000)
        self.assertGreater(hi, 6000)

    def test_macros_and_profiles_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mpath = Path(tmp) / "xbox-antidrift-macros.conf"
            m1 = create_preset_macro("rl_half_flip", trigger_code=704)
            m2 = MacroDef(
                id="m2",
                name="Extra Share Turbo",
                enabled=False,
                trigger_code=167,
                mode="hold_repeat",
                intercept=True,
                repeat_ms=40,
                steps=[
                    MacroStep("KEY", "B", 1),
                    MacroStep("WAIT", v1=20),
                    MacroStep("KEY", "B", 0),
                ],
            )
            save_macros([m1, m2], mpath)
            self.assertEqual(load_macros(mpath), [m1, m2])

            ppath = Path(tmp) / "xbox-antidrift-profiles.json"
            store = load_profile_store(ppath)
            store.auto_switch = True
            store.minimize_to_tray = True
            save_profile_store(store, ppath)
            reloaded = load_profile_store(ppath)
            self.assertTrue(reloaded.auto_switch)
            self.assertTrue(reloaded.minimize_to_tray)

            matched = detect_matching_profile(
                reloaded.profiles, process_lines=["wine64 RocketLeague.exe"]
            )
            self.assertIsNotNone(matched)
            self.assertEqual(matched.id, "rocket_league")

            base = AntiDriftConfig(center_lx=1700, center_ry=-10350)
            applied = matched.apply_to_config(base)
            self.assertEqual(applied.center_lx, 1700)
            self.assertEqual(applied.center_ry, -10350)
            self.assertTrue(applied.low_latency)


class ServiceAndUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = _get_app()

    def test_service_uinput_and_sdl_queries(self) -> None:
        st = get_service_status()
        self.assertIsInstance(st.state, str)
        u_ok, _ = check_uinput_access()
        self.assertIsInstance(u_ok, bool)
        sdl_ok, sdl_msg = check_sdl_ignore_env()
        self.assertIsInstance(sdl_ok, bool)
        self.assertTrue(len(sdl_msg) > 0)

        from antidrift.service_ctrl import ensure_sdl_ignore_device

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "xbox-antidrift.conf"
            env_file.write_text(
                "SDL_GAMECONTROLLER_IGNORE_DEVICES=0x045E/0x02D1\n",
                encoding="utf-8",
            )
            ok_missing, _ = check_sdl_ignore_env("054c:09cc", env_path=env_file)
            self.assertFalse(ok_missing)

            ok_fix, _ = ensure_sdl_ignore_device("054c:09cc", env_path=env_file)
            self.assertTrue(ok_fix)
            ok_sony, _ = check_sdl_ignore_env("054c:09cc", env_path=env_file)
            self.assertTrue(ok_sony)
            env_text = env_file.read_text(encoding="utf-8")
            self.assertIn("SDL_GAMECONTROLLER_IGNORE_DEVICES=0x045E/0x02D1,0x054C/0x09CC", env_text)
            self.assertIn("PROTON_DISABLE_HIDRAW=0x045E/0x02D1,0x054C/0x09CC", env_text)

    def test_app_autostart_desktop_toggle(self) -> None:
        from antidrift.service_ctrl import is_app_autostart_enabled, set_app_autostart

        with tempfile.TemporaryDirectory() as tmp:
            desktop_path = Path(tmp) / "autostart" / "xbox-antidrift-gui.desktop"
            # Disabled by default when no .desktop entry exists
            self.assertFalse(is_app_autostart_enabled(desktop_path))

            ok, _msg = set_app_autostart(True, autostart_path=desktop_path)
            self.assertTrue(ok)
            self.assertTrue(desktop_path.exists())
            self.assertTrue(is_app_autostart_enabled(desktop_path))
            txt = desktop_path.read_text(encoding="utf-8")
            self.assertIn("[Desktop Entry]", txt)
            self.assertIn("X-GNOME-Autostart-enabled=true", txt)

            ok2, _msg2 = set_app_autostart(False, autostart_path=desktop_path)
            self.assertTrue(ok2)
            self.assertFalse(desktop_path.exists())
            self.assertFalse(is_app_autostart_enabled(desktop_path))

    def test_circularity_dialog_metrics(self) -> None:
        dlg = CircularityTestDialog(0, 0, 0, 0)
        # Sweep 36 sectors around 85% radius -> suggests ~15% outer comp
        for deg in range(5, 360, 10):
            rad = math.radians(deg)
            rx = round(math.cos(rad) * 0.85 * 32767)
            ry = round(math.sin(rad) * 0.85 * 32767)
            dlg.feed_state(ControllerState(mode="virtual", raw_lx=rx, raw_ly=ry))
        cov, _err, min_r, sug = dlg._l_canvas.metrics()
        self.assertEqual(cov, 36)
        self.assertLess(min_r, 88.0)
        self.assertGreater(sug, 0.10)
        dlg.close()

    def test_main_window_full_features_and_rendering(self) -> None:
        from antidrift.clips import clips_tab as clips_tab_mod

        orig_save = clips_tab_mod.save_clips_config
        orig_load = clips_tab_mod.load_clips_config
        orig_xdg = os.environ.get("XDG_CONFIG_HOME")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_clips_cfg = Path(tmp) / "clips_test.json"
            os.environ["XDG_CONFIG_HOME"] = str(Path(tmp) / "xdg")
            clips_tab_mod.save_clips_config = lambda cfg, path=tmp_clips_cfg: orig_save(cfg, tmp_clips_cfg)
            clips_tab_mod.load_clips_config = lambda path=tmp_clips_cfg: orig_load(tmp_clips_cfg)
            try:
                self._run_main_window_test_body()
            finally:
                clips_tab_mod.save_clips_config = orig_save
                clips_tab_mod.load_clips_config = orig_load
                if orig_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = orig_xdg

    def _run_main_window_test_body(self) -> None:
        win = MainWindow(start_reader=False, enable_tray=False)
        win.resize(1200, 780)
        win.show()
        self._app.processEvents()

        img = QImage(QSize(1200, 780), QImage.Format_ARGB32)
        win.render(img)
        self.assertFalse(img.isNull())

        state = ControllerState(
            mode="virtual",
            controller_family="playstation",
            physical_path="/dev/input/event30",
            physical_name="DualSense Wireless Controller",
            physical_vid_pid="054c:0ce6",
            virtual_path="/dev/input/event31",
            virtual_name="Microsoft X-Box 360 pad",
            raw_lx=1750,
            raw_ly=300,
            raw_rx=14000,
            raw_ry=-10300,
            out_lx=0,
            out_ly=0,
            out_rx=11200,
            out_ry=0,
            lt=1023,
            rt=512,
            hat_x=-1,
            hat_y=0,
            poll_hz=250.0,
            extra_buttons={704: True, 705: False},
            supported_extra_keys=[704, 705],
        )
        state.buttons["A"] = True
        win._on_controller_state(state)
        self._app.processEvents()

        self.assertIn("250 Hz", win._hz_badge.text())
        self.assertIn("P1", win._active_buttons_label.text())
        self.assertEqual(win._controller_widget.active_family(), "playstation")
        for fam in ("xbox", "playstation", "nintendo_pro", "joycon", "wheel"):
            win._set_preview_family(fam)
            self._app.processEvents()
            win._controller_widget.grab()
        win._set_preview_family(None)

        win._dz_mode_btns["radial"].click()
        self.assertEqual(win._config.dz_mode, "radial")
        win._adv_toggle.setChecked(True)
        win._ls_controls.outer_slider.setValue(14)
        win._debounce_slider.setValue(18)
        win._rumble_slider.setValue(60)
        win._swap_nintendo_chk.setChecked(True)
        self._app.processEvents()

        # Verify gamepad triggers panel (LT/RT max limiters) on gamepad page
        self.assertEqual(win._mode_stack.currentIndex(), 0)
        win._trig_widgets["LT"]["max_slider"].setValue(50)
        self._app.processEvents()
        self.assertAlmostEqual(win._config.lt_max, 0.50, places=2)
        self.assertEqual(win._trig_widgets["LT"]["badge"].text(), "Tope: 50%")

        # Verify steering wheel full mode switch + shifter + handbrake + clutch UI
        win._on_controller_state(
            ControllerState(
                mode="virtual",
                controller_family="wheel",
                is_wheel=True,
                physical_name="Thrustmaster T80 Ferrari",
                physical_vid_pid="044f:b668",
                physical_stable_id="044f:b668|wheel-test",
                out_lx=16384,
                lt=0,
                rt=820,
                handbrake=700,
                shifter_gear="3",
                poll_hz=250.0,
            )
        )
        self._app.processEvents()
        self.assertEqual(win._mode_stack.currentIndex(), 1)
        self.assertEqual(win._family_btn.text(), "Auto: Volante ▾")
        self.assertIn("Giro", win._active_buttons_label.text())
        self.assertIn("Gas", win._active_buttons_label.text())
        self.assertIn("F.Mano", win._active_buttons_label.text())
        self.assertIn("Marcha 3", win._active_buttons_label.text())
        win._wheel_rot_btns[240].click()
        self.assertEqual(win._config.wheel_rotation_deg, 240)
        win._wheel_shifter_btns["h_shifter"].click()
        self.assertEqual(win._config.wheel_shifter_mode, "h_shifter")
        win._wheel_hb_dz_slider.setValue(30)
        self.assertAlmostEqual(win._config.wheel_handbrake_dz, 0.30, places=2)
        win._wheel_inv_gas_chk.setChecked(True)
        self.assertTrue(win._config.wheel_invert_gas)
        win._wheel_combo_chk.setChecked(True)
        self.assertTrue(win._config.wheel_combined_pedals)
        win._wheel_inv_gas_chk.setChecked(False)
        win._wheel_combo_chk.setChecked(False)
        win._trig_widgets["LT"]["max_slider"].setValue(100)
        win._on_controller_state(
            ControllerState(
                mode="virtual",
                controller_family="xbox",
                is_wheel=False,
                physical_name="Xbox Wireless Controller",
                physical_stable_id="045e:0b13|back-pad",
                poll_hz=250.0,
            )
        )
        self._app.processEvents()
        self.assertEqual(win._mode_stack.currentIndex(), 0)

        self.assertAlmostEqual(win._config.outer_comp_l, 0.14, places=2)
        self.assertEqual(win._config.debounce_ms, 18)
        self.assertEqual(win._config.rumble_gain, 60)
        self.assertTrue(win._config.swap_nintendo)

        # Verify Clips & Moments tab integration (simplified layout & safe hotkeys)
        ctab = win._clips_tab
        ctab._phrase_edit.setText("graba eso")
        ctab._on_apply_voice_phrase()
        self.assertEqual(ctab._config.voice_phrase, "graba eso")
        ctab._dur_combo.setCurrentIndex(3)  # 60s
        self.assertEqual(ctab._config.replay_seconds, 60)
        # Saving when buffer is off must show visible warning text instead of staying silent
        ctab._trigger_save_clip("Rápido", 10)
        self.assertIn("Activar Replay", ctab._rec_status_lbl.text())
        # Ctrl+Alt+F1..F12 must be rejected so TTY doesn't open on Linux
        from PySide6.QtGui import QKeySequence
        ctab._hotkey_edit.setKeySequence(QKeySequence("Ctrl+Alt+F10"))
        self.assertNotEqual(ctab._config.hotkey_combo, "Ctrl+Alt+F10")

        # Verify FitWidthScrollArea prevents horizontal blowout with expanded options & logs
        ctab._adv_toggle.setChecked(True)
        for idx in range(5):
            ctab._on_recorder_log(
                f"gsr info: update fps: 60, damage fps: 60 very long diagnostic log line #{idx} xxxxxxxxxxxxxxxxxxxxx"
            )
        self._app.processEvents()
        self.assertLessEqual(
            ctab._scroll.widget().width(),
            ctab._scroll.viewport().width() + 2,
        )

        # Verify GitHub update manager UI button visibility toggles properly
        from antidrift.updater import UpdateCheckResult

        self.assertTrue(win._update_btn.isHidden())
        self.assertTrue(win._btn_apply_update.isHidden())
        win._on_update_checked(
            UpdateCheckResult(
                update_available=True,
                local_version="1.0.0",
                local_sha="1111111abcdef",
                remote_sha="2222222abcdef",
                remote_message="feat: nueva mejora",
                ahead_by=2,
                commits=["2222222 · feat: nueva mejora", "3333333 · fix: detalle"],
            )
        )
        self._app.processEvents()
        self.assertTrue(win._update_btn.isVisible())
        self.assertFalse(win._btn_apply_update.isHidden())
        self.assertFalse(win._upd_changes_lbl.isHidden())
        self.assertIn("Actualizar disponible", win._update_btn.text())

        win._on_update_checked(
            UpdateCheckResult(
                update_available=False,
                local_version="1.0.0",
                local_sha="2222222abcdef",
                remote_sha="2222222abcdef",
            )
        )
        self._app.processEvents()
        self.assertTrue(win._update_btn.isHidden())
        self.assertTrue(win._btn_apply_update.isHidden())

        # Verify PC startup desktop autostart toggle defaults to False and writes XDG entry
        from antidrift.service_ctrl import is_app_autostart_enabled

        self.assertFalse(win._app_autostart_chk.isChecked())
        win._app_autostart_chk.setChecked(True)
        self._app.processEvents()
        self.assertTrue(is_app_autostart_enabled())
        win._app_autostart_chk.setChecked(False)
        self._app.processEvents()
        self.assertFalse(is_app_autostart_enabled())

        # Verify custom virtual controller name + multi-controller settings & pill updates
        win._virtual_name_edit.setText("Mando de Cesar")
        self._app.processEvents()
        self.assertEqual(win._config.virtual_name, "Mando de Cesar")
        self.assertIn("Mando de Cesar", win._vname_pill_btn.text())
        self.assertTrue(win._multi_pad_chk.isChecked())
        win._multi_pad_chk.setChecked(False)
        self._app.processEvents()
        self.assertFalse(win._config.multi_controller)

        multi_state = ControllerState(
            mode="virtual",
            controller_family="xbox",
            physical_path="/dev/input/event20",
            physical_name="Xbox Pad P1",
            physical_vid_pid="045e:02d1",
            virtual_path="/dev/input/event21",
            virtual_name="Mando de Cesar",
            connected_count=2,
        )
        win._on_controller_state(multi_state)
        self._app.processEvents()
        self.assertIn("2 mandos", win._hw_pill.text())

        win.close()


class ClipsSubsystemTests(unittest.TestCase):
    def test_clips_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clips.json"
            cfg = ClipsConfig(
                buffer_enabled=True,
                replay_seconds=60,
                fps=120,
                quality="ultra",
                codec="hevc",
                record_desktop_audio=True,
                record_mic_audio=True,
                voice_enabled=True,
                voice_phrase="guarda clip, momentazo",
                hotkey_combo="Alt+Shift+C",
                controller_shortcut="VIEW+RB",
            )
            save_clips_config(cfg, path)
            loaded = load_clips_config(path)
            self.assertEqual(loaded, cfg)

            # Verify unsafe Linux TTY hotkeys sanitize cleanly to Alt+Shift+C
            bad_cfg = ClipsConfig(hotkey_combo="Ctrl+Alt+F10")
            save_clips_config(bad_cfg, path)
            sanitized = load_clips_config(path)
            self.assertEqual(sanitized.hotkey_combo, "Alt+Shift+C")

    def test_universal_gsr_command_and_backend(self) -> None:
        old_session = os.environ.get("XDG_SESSION_TYPE")
        try:
            os.environ["XDG_SESSION_TYPE"] = "wayland"
            user_fp = GsrBackend(
                kind="flatpak_user",
                base_cmd=["flatpak", "run", "--user", "--command=gpu-screen-recorder", "com.dec05eba.gpu_screen_recorder"],
                is_user_flatpak=True,
                label="Flatpak (usuario)",
            )
            cfg = ClipsConfig(replay_seconds=30, record_desktop_audio=True, record_mic_audio=True)
            self.assertEqual(resolve_capture_target(cfg, user_fp), "portal")
            prog, args = build_gsr_args(cfg, user_fp)
            self.assertEqual(prog, "flatpak")
            self.assertIn("-restore-portal-session", args)
            # Clean default avoids multi-monitor DSP echo by using default_output
            self.assertIn("default_output|default_input", args)

            # Explicit all_outputs mode combines physical hardware monitors cleanly
            cfg_all = ClipsConfig(
                replay_seconds=30,
                record_desktop_audio=True,
                desktop_audio_source="all_outputs",
                record_mic_audio=True,
            )
            _, args_all = build_gsr_args(
                cfg_all,
                user_fp,
                desktop_monitors=["sink1.monitor", "sink2.monitor"],
            )
            self.assertIn(
                "device:sink1.monitor|device:sink2.monitor|default_input",
                args_all,
            )
            _, fallback_args = build_gsr_args(cfg_all, user_fp, desktop_monitors=[])
            self.assertIn("default_output|default_input", fallback_args)

            from antidrift.clips.recorder import is_virtual_audio_monitor

            self.assertTrue(is_virtual_audio_monitor("easyeffects_sink.monitor"))
            self.assertTrue(is_virtual_audio_monitor("combine_sink.monitor"))
            self.assertFalse(is_virtual_audio_monitor("alsa_output.pci-0000_07_00.6.analog-stereo.monitor"))

            native = GsrBackend(
                kind="native",
                base_cmd=["/usr/bin/gpu-screen-recorder"],
                is_user_flatpak=False,
                label="Nativo",
            )
            self.assertEqual(resolve_capture_target(cfg, native), "screen")

            # On X11, multi-monitor 'auto' or stale 'portal' resolves to primary monitor cleanly
            from antidrift.clips.recorder import match_primary_monitor

            os.environ["XDG_SESSION_TYPE"] = "x11"
            mons = [("HDMI-A-1", "1920x1080"), ("DP-2", "2560x1440")]
            self.assertEqual(match_primary_monitor(mons, "DisplayPort-2", "2560x1440"), "DP-2")
            self.assertEqual(match_primary_monitor(mons, "HDMI-1", "1920x1080"), "HDMI-A-1")
            self.assertEqual(
                resolve_capture_target(
                    ClipsConfig(capture_target="auto"),
                    user_fp,
                    gsr_monitors=mons,
                    primary_hint=("DP-2", "2560x1440"),
                ),
                "DP-2",
            )
            self.assertEqual(
                resolve_capture_target(
                    ClipsConfig(capture_target="portal"),
                    user_fp,
                    gsr_monitors=mons,
                    primary_hint=("DP-2", "2560x1440"),
                ),
                "DP-2",
            )
            _, focused_args = build_gsr_args(
                ClipsConfig(capture_target="focused"),
                native,
                desktop_monitors=["sink1.monitor"],
            )
            self.assertIn("-s", focused_args)

            self.assertIsNotNone(detect_gsr_backend())
        finally:
            if old_session is None:
                os.environ.pop("XDG_SESSION_TYPE", None)
            else:
                os.environ["XDG_SESSION_TYPE"] = old_session

    def test_voice_and_hotkey_parsers(self) -> None:
        self.assertTrue(vosk_is_available())
        self.assertIsNotNone(find_vosk_model_dir())
        phrases = parse_wake_phrases("Guarda Clip, Graba Eso")
        self.assertEqual(phrases, ["guarda clip", "graba eso"])
        self.assertEqual(match_wake_phrase("por favor guarda clip ahora", phrases), "guarda clip")
        self.assertEqual(match_wake_phrase("haz clic ahora", ["clip"]), "clip")
        self.assertEqual(match_wake_phrase("oye cli", ["clip"]), "clip")
        self.assertIsNone(match_wake_phrase("el clima hoy", ["clip"]))
        self.assertIsNone(match_wake_phrase("hola mundo", phrases))
        ok, unk = validate_phrase_words("guarda clip")
        self.assertTrue(ok)
        self.assertEqual(unk, [])

        # Accents, uppercase, phonetics, filler connectors, and compound forms
        self.assertEqual(match_wake_phrase("haz una GRABACIÓN rápida", ["grabacion rapida"]), "grabacion rapida")
        self.assertEqual(match_wake_phrase("Guarda el Clip ahora", ["guarda clip"]), "guarda clip")
        self.assertEqual(match_wake_phrase("saca un momento increíble", ["saca momento"]), "saca momento")
        self.assertEqual(match_wake_phrase("por favor grava eso ya", ["graba eso"]), "graba eso")
        self.assertEqual(match_wake_phrase("guardaclip", ["guarda clip"]), "guarda clip")
        self.assertEqual(match_wake_phrase("Cámara", ["camara"]), "camara")
        self.assertIsNone(match_wake_phrase("buenos días amigo", ["grabacion rapida", "saca momento"]))

        ok_acc, unk_acc = validate_phrase_words("Grabacion Rapida Guardalo")
        self.assertTrue(ok_acc, f"Unexpected unknown words: {unk_acc}")

        self.assertEqual(qt_seq_to_xdg_trigger("Alt+Shift+C"), "ALT+SHIFT+C")
        mods, main_k = parse_combo_evdev("Alt+Shift+C")
        self.assertEqual(len(mods), 2)
        self.assertEqual(main_k, 46)

        from PySide6.QtGui import QKeySequence
        from antidrift.clips.hotkey_listener import (
            _x11_keycode_pressed,
            parse_combo_x11_names,
            qt_seq_to_combined_int,
        )

        x_mods, x_main = parse_combo_x11_names("Alt+Shift+C")
        self.assertEqual(len(x_mods), 2)
        self.assertEqual(x_main, "c")
        kbuf = bytearray(32)
        kbuf[54 >> 3] |= 1 << (54 & 7)
        self.assertTrue(_x11_keycode_pressed(bytes(kbuf), 54))
        self.assertFalse(_x11_keycode_pressed(bytes(kbuf), 55))

        for combo_str in ("Alt+Shift+C", "Ctrl+Shift+F9", "Meta+Alt+Space", "Esc", "Pause"):
            self.assertEqual(
                qt_seq_to_combined_int(combo_str),
                QKeySequence(combo_str)[0].toCombined(),
            )

    def test_kde_globalaccel_sets_present_flag_and_x11_companion(self) -> None:
        from contextlib import contextmanager
        from unittest import mock

        from antidrift.clips.hotkey_listener import GlobalHotkeyThread

        calls: list[tuple[str, object]] = []

        class _FakeReply:
            def __init__(self, body):
                self.body = body

        class _FakeMsg:
            def __init__(self, body):
                self.body = body

        class _FakeConn:
            def send_and_get_reply(self, msg):
                member = msg.header.fields.get(3)  # HeaderFields.member
                calls.append((member, msg.body))
                if member == "NameHasOwner":
                    return _FakeReply([True])
                if member == "getComponent":
                    return _FakeReply(["/component/xbox_antidrift_gui"])
                return _FakeReply([])

            @contextmanager
            def filter(self, _rule):
                yield object()

            def recv_until_filtered(self, _q, timeout=0.25):
                # Emit one globalShortcutPressed then request stop
                th._stop_requested = True
                return _FakeMsg(("xbox-antidrift-gui", "save_clip", 1))

            def close(self):
                calls.append(("close", None))

        th = GlobalHotkeyThread("Alt+Shift+C")
        triggered: list[tuple[str, int]] = []
        th.hotkey_triggered.connect(lambda src, sec: triggered.append((src, sec)))

        with mock.patch("jeepney.io.blocking.open_dbus_connection", return_value=_FakeConn()):
            ok = th._run_kde_globalaccel_loop()

        self.assertTrue(ok)
        set_sc = [body for name, body in calls if name == "setShortcut"]
        self.assertTrue(set_sc)
        self.assertEqual(set_sc[0][2], 6)  # SetPresent (2) | NoAutoloading (4)
        self.assertTrue(any(name == "setInactive" for name, _ in calls))
        self.assertEqual(triggered, [("Atajo global (Alt+Shift+C)", 0)])

        # Verify run() runs XQueryKeymap companion with emit_status=False when DISPLAY is set
        x11_kwargs: list[dict] = []
        th2 = GlobalHotkeyThread("Alt+Shift+C")
        th2._stop_requested = True
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":1", "XDG_SESSION_TYPE": "wayland"}, clear=False),
            mock.patch.object(th2, "_run_ipc_server", return_value=None),
            mock.patch.object(th2, "_readable_keyboards", return_value=[]),
            mock.patch.object(th2, "_kde_kglobalaccel_available", return_value=True),
            mock.patch.object(th2, "_run_kde_globalaccel_loop", return_value=True),
            mock.patch.object(
                th2,
                "_run_x11_loop",
                side_effect=lambda emit_status=True: x11_kwargs.append({"emit_status": emit_status}) or True,
            ),
        ):
            th2.run()
        self.assertEqual(x11_kwargs, [{"emit_status": False}])

    def test_clickable_clip_notification_and_selection(self) -> None:
        from types import SimpleNamespace
        from jeepney import HeaderFields, MessageType
        from antidrift.clips.desktop_notifier import DesktopClipNotifier
        from antidrift.main_window import MainWindow

        notifier = DesktopClipNotifier()
        addr_dummy = SimpleNamespace(
            bus_name="org.freedesktop.Notifications",
            object_path="/org/freedesktop/Notifications",
            interface="org.freedesktop.Notifications",
        )
        msg = notifier._build_notify_call(
            addr_dummy, "Clip guardado", "Replay_1.mp4", "/tmp/Replay_1.mp4", 5000
        )
        actions = msg.body[5]
        self.assertIn("default", actions)
        self.assertIn("open_clip", actions)
        self.assertIn("Ver en Studio", actions)

        notifier._record_notification(41, "/tmp/Replay_1.mp4")
        notifier._record_notification(42, "/tmp/Replay_2.mp4")

        opened: list[tuple[str, str]] = []
        notifier.open_clip_requested.connect(lambda p, tok: opened.append((p, tok)))

        def _sig(member: str, body: tuple):
            return SimpleNamespace(
                header=SimpleNamespace(
                    message_type=MessageType.signal,
                    fields={
                        HeaderFields.interface: "org.freedesktop.Notifications",
                        HeaderFields.member: member,
                    },
                ),
                body=body,
            )

        notifier._handle_incoming(_sig("ActivationToken", (41, "tok-41")))
        notifier._handle_incoming(_sig("ActionInvoked", (41, "open_clip")))
        notifier._handle_incoming(_sig("ActionInvoked", (42, "default")))
        self.assertEqual(
            opened,
            [("/tmp/Replay_1.mp4", "tok-41"), ("/tmp/Replay_2.mp4", "")],
        )

        # Verify MainWindow selects the exact notification clip and switches to Clips tab
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication

        _app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            clip1 = Path(tmp) / "Replay_older.mp4"
            clip2 = Path(tmp) / "Replay_newer.mp4"
            clip1.write_bytes(b"0" * 1024)
            clip2.write_bytes(b"0" * 2048)
            os.utime(clip1, (1000, 1000))
            os.utime(clip2, (2000, 2000))

            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                win = MainWindow(start_reader=False, enable_tray=False)
                win._clips_tab._config.output_dir = tmp
                win._main_tabs.setCurrentIndex(0)
                win._on_open_clip_from_notification(str(clip1), "xdg-tok-1")

                self.assertEqual(win._main_tabs.currentIndex(), win._clips_tab_idx)
                cur = win._clips_tab._clips_list.currentItem()
                self.assertIsNotNone(cur)
                self.assertEqual(cur.data(Qt.UserRole), str(clip1))
                self.assertEqual(os.environ.get("XDG_ACTIVATION_TOKEN"), "xdg-tok-1")
                win.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_xbox_share_preview_and_custom_pad_combo(self) -> None:
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        from unittest import mock

        from antidrift.clips.clips_config import (
            controller_shortcut_matches,
            extract_pressed_pad_tokens,
            format_controller_shortcut_label,
            normalize_controller_shortcut,
        )
        from antidrift.clips.clips_tab import ClipsTabWidget
        from antidrift.widgets.controller_widget import ControllerWidget

        # 1. Token normalization, label formatting & multi-button matching
        self.assertEqual(normalize_controller_shortcut("rb + view"), "VIEW+RB")
        self.assertEqual(normalize_controller_shortcut("Captura"), "SHARE")
        self.assertEqual(normalize_controller_shortcut("A+X+LB+RB"), "LB+RB+A+X")
        self.assertEqual(
            format_controller_shortcut_label("LT+RT+Y"),
            "LT + RT + Y",
        )

        st_share = ControllerState(mode="live", extra_buttons={167: True})
        self.assertEqual(extract_pressed_pad_tokens(st_share), ["SHARE"])
        self.assertTrue(controller_shortcut_matches("SHARE", st_share))

        st_chord = ControllerState(
            mode="live",
            buttons={**ControllerState().buttons, "LB": True, "RB": True, "A": True},
            lt=800,
            hat_y=-1,
            extra_buttons={710: True},
        )
        self.assertTrue(controller_shortcut_matches("LB+RB+A", st_chord))
        self.assertTrue(controller_shortcut_matches("LT+UP+KEY_710", st_chord))
        self.assertFalse(controller_shortcut_matches("LB+RB+B", st_chord))

        # 2. Xbox Share button exists on ControllerWidget preview and toggles 167 in simulator
        _app = QApplication.instance() or QApplication([])
        cw = ControllerWidget()
        cw.resize(int(cw.LOGICAL_W), int(cw.LOGICAL_H))
        cw.set_simulator_enabled(True)
        share_pt = cw._layout_spec().share
        self.assertIsNotNone(share_pt)
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(share_pt.x(), share_pt.y()),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        cw.mousePressEvent(ev)
        self.assertTrue(cw._state.extra_buttons.get(167, False))

        # 3. Interactive peak-hold capture & edge-triggered save on ClipsTabWidget
        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                tab = ClipsTabWidget(start_background=False)
                tab._btn_capture_pad.setChecked(True)
                self.assertTrue(tab._capturing_pad)

                tab.process_controller_state(
                    ControllerState(
                        mode="live",
                        buttons={**ControllerState().buttons, "LB": True},
                    )
                )
                tab.process_controller_state(
                    ControllerState(
                        mode="live",
                        buttons={**ControllerState().buttons, "LB": True, "RB": True, "A": True},
                    )
                )
                # Still capturing until released
                self.assertTrue(tab._capturing_pad)
                # Release all -> finalizes combo even with Replay off
                tab.process_controller_state(ControllerState(mode="live"))
                self.assertFalse(tab._capturing_pad)
                self.assertEqual(tab._config.controller_shortcut, "LB+RB+A")
                self.assertEqual(tab._pad_sc_combo.currentData(), "LB+RB+A")

                # Edge-triggered clip trigger fires once per hold while Replay is active
                saved_calls: list[str] = []
                with (
                    mock.patch.object(tab._recorder, "is_running", return_value=True),
                    mock.patch.object(
                        tab, "_trigger_save_clip", side_effect=lambda src: saved_calls.append(src)
                    ),
                ):
                    chord_state = ControllerState(
                        mode="live",
                        buttons={**ControllerState().buttons, "LB": True, "RB": True, "A": True},
                    )
                    tab.process_controller_state(chord_state)
                    tab.process_controller_state(chord_state)  # held -> no repeat
                    tab.process_controller_state(ControllerState(mode="live"))  # release
                    tab._last_ctrl_combo_fire = 0.0
                    tab.process_controller_state(chord_state)  # second press -> fires again
                self.assertEqual(len(saved_calls), 2)
                tab.shutdown()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_distro_deps_detection(self) -> None:
        from unittest import mock

        from antidrift.deps import (
            DistroInfo,
            _check_system_pkgs,
            build_distro_install_command,
            check_dependencies,
            detect_distro,
        )

        d = detect_distro()
        self.assertNotEqual(d.pkg_manager, "")
        self.assertEqual(
            build_distro_install_command(["gcc", "flatpak"], DistroInfo("arch", "Arch", "pacman")),
            ["pacman", "-S", "--needed", "--noconfirm", "gcc", "flatpak"],
        )
        self.assertEqual(
            build_distro_install_command(["gcc", "flatpak"], DistroInfo("cachyos", "CachyOS", "pacman")),
            ["pacman", "-S", "--needed", "--noconfirm", "gcc", "flatpak"],
        )
        with (
            mock.patch("antidrift.deps.shutil.which", side_effect=lambda cmd: "/usr/bin/pacman" if cmd == "pacman" else None),
            mock.patch("antidrift.deps._pkg_installed_pacman", side_effect=lambda pkg: pkg != "speexdsp"),
        ):
            missing_pacman = _check_system_pkgs(
                DistroInfo("cachyos", "CachyOS", "pacman"),
                ["audio_tools"],
            )
        self.assertEqual(missing_pacman, ["speexdsp"])
        self.assertEqual(
            build_distro_install_command(["gcc", "flatpak"], DistroInfo("fedora", "Fedora", "dnf")),
            ["dnf", "install", "-y", "gcc", "flatpak"],
        )
        self.assertEqual(
            build_distro_install_command(["gcc"], DistroInfo("opensuse", "openSUSE", "zypper")),
            ["zypper", "--non-interactive", "install", "gcc"],
        )
        rep = check_dependencies()
        self.assertTrue(rep.all_ok)

    def test_sound_chimes_and_dnd_guard(self) -> None:
        import wave
        from antidrift.clips.sound_fx import ensure_sound_assets
        from antidrift.clips.recorder import ensure_notifications_not_inhibited

        cue, saved = ensure_sound_assets()
        self.assertTrue(cue.exists() and saved.exists())
        for wav_path in (cue, saved):
            with wave.open(str(wav_path), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getframerate(), 48000)
                self.assertGreater(wf.getnframes(), 3000)
        ensure_notifications_not_inhibited()

    def test_controller_family_detection(self) -> None:
        from antidrift.evdev_reader import detect_controller_family

        self.assertEqual(
            detect_controller_family("Microsoft X-Box One pad", "045e:02d1"),
            "xbox",
        )
        self.assertEqual(
            detect_controller_family("Xbox Wireless Controller", "045e:0b13"),
            "xbox",
        )
        self.assertEqual(
            detect_controller_family("Xbox Wireless Controller", None),
            "xbox",
        )
        self.assertEqual(
            detect_controller_family("PowerA Wireless Controller", "20d6:2002"),
            "xbox",
        )
        self.assertEqual(
            detect_controller_family("Wireless Controller", "054c:0ce6"),
            "playstation",
        )
        self.assertEqual(
            detect_controller_family("DualSense Wireless Controller", "054c:0ce6"),
            "playstation",
        )
        self.assertEqual(
            detect_controller_family("Sony Interactive Entertainment DualShock 4", "054c:09cc"),
            "playstation",
        )
        # GameSir Nova 2 Lite / compatible Xbox-layout pads in DS4 mode spoof 054c:09cc
        # with Foxconn/receiver OUI (00:01:6c:*), while real Sony DS4 keeps Sony OUI.
        self.assertEqual(
            detect_controller_family(
                "Sony Computer Entertainment Wireless Controller",
                "054c:09cc",
                "00:01:6c:ee:95:de",
            ),
            "xbox",
        )
        self.assertEqual(
            detect_controller_family(
                "Sony Computer Entertainment Wireless Controller",
                "054c:09cc",
                "054c:09cc|uniq:00:01:6c:ee:95:de",
            ),
            "xbox",
        )
        self.assertEqual(
            detect_controller_family(
                "Sony Computer Entertainment Wireless Controller",
                "054c:09cc",
                "a4:53:85:11:22:33",
            ),
            "playstation",
        )
        self.assertEqual(
            detect_controller_family("Nintendo Switch Pro Controller", "057e:2009"),
            "nintendo_pro",
        )
        self.assertEqual(
            detect_controller_family("Nintendo Switch Joy-Con (L)", "057e:2006"),
            "joycon",
        )
        self.assertEqual(
            detect_controller_family("Combined Joy-Cons", "057e:200e"),
            "joycon",
        )
        self.assertEqual(
            detect_controller_family("Generic USB Gamepad", "1234:5678"),
            "xbox",
        )
        self.assertEqual(
            detect_controller_family("Thrustmaster T80 Ferrari Racing Wheel", "044f:b668"),
            "wheel",
        )
        self.assertEqual(
            detect_controller_family("Logitech G29 Driving Force Racing Wheel", "046d:c24f"),
            "wheel",
        )
        self.assertEqual(
            detect_controller_family("Fanatec CSL Elite Wheel Base", "0eb7:0e03"),
            "wheel",
        )


class SteeringWheelTests(unittest.TestCase):
    def test_wheel_config_roundtrip_math_and_profile(self) -> None:
        from antidrift.config import (
            AntiDriftConfig,
            compute_wheel_pedal,
            compute_wheel_steering,
            load_config,
            save_config,
            split_combined_pedals,
        )
        from antidrift.profiles import default_profiles

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "wheel.conf"
            cfg = AntiDriftConfig(
                center_lx=420,
                wheel_mode="wheel",
                wheel_rotation_deg=240,
                wheel_steer_dz=0.05,
                wheel_steer_sat=0.80,
                wheel_linearity=1.25,
                wheel_dz_gas=0.04,
                wheel_dz_brake=0.06,
                wheel_max_gas=0.90,
                wheel_max_brake=0.85,
                wheel_invert_gas=True,
                wheel_invert_brake=False,
                wheel_combined_pedals=True,
            )
            save_config(cfg, path=cfg_path)
            loaded = load_config(path=cfg_path)
            self.assertEqual(loaded.wheel_mode, "wheel")
            self.assertEqual(loaded.wheel_rotation_deg, 240)
            self.assertAlmostEqual(loaded.wheel_steer_dz, 0.05, places=3)
            self.assertAlmostEqual(loaded.wheel_steer_sat, 0.80, places=2)
            self.assertAlmostEqual(loaded.wheel_linearity, 1.25, places=2)
            self.assertAlmostEqual(loaded.wheel_dz_gas, 0.04, places=3)
            self.assertAlmostEqual(loaded.wheel_dz_brake, 0.06, places=3)
            self.assertAlmostEqual(loaded.wheel_max_gas, 0.90, places=2)
            self.assertAlmostEqual(loaded.wheel_max_brake, 0.85, places=2)
            self.assertTrue(loaded.wheel_invert_gas)
            self.assertFalse(loaded.wheel_invert_brake)
            self.assertTrue(loaded.wheel_combined_pedals)

        self.assertEqual(compute_wheel_steering(420, 420, 0.05, 1.0, 1.0), 0)
        self.assertEqual(compute_wheel_steering(26500, 0, 0.05, 0.80, 1.0), 32767)
        self.assertEqual(compute_wheel_steering(-26500, 0, 0.05, 0.80, 1.0), -32767)
        lin_mid = compute_wheel_steering(16384, 0, 0.0, 1.0, 1.0)
        soft_mid = compute_wheel_steering(16384, 0, 0.0, 1.0, 1.5)
        self.assertLess(soft_mid, lin_mid)

        self.assertEqual(compute_wheel_pedal(20, dz=0.05), 0)
        self.assertEqual(compute_wheel_pedal(900, dz=0.0, max_reach=0.80), 1023)
        self.assertEqual(compute_wheel_pedal(1023, dz=0.03, invert=True), 0)
        self.assertEqual(compute_wheel_pedal(0, dz=0.03, invert=True), 1023)
        self.assertEqual(compute_wheel_pedal(200, dz=0.0, hair_trigger=True), 1023)

        self.assertEqual(split_combined_pedals(0), (0, 0))
        self.assertEqual(split_combined_pedals(-32768), (0, 1023))
        self.assertEqual(split_combined_pedals(32767), (1023, 0))
        self.assertEqual(split_combined_pedals(-32768, swap_polarity=True), (1023, 0))

        profs = {p.id: p for p in default_profiles()}
        self.assertIn("racing_wheel", profs)
        wprof = profs["racing_wheel"]
        self.assertEqual(wprof.wheel_mode, "wheel")
        self.assertEqual(wprof.wheel_rotation_deg, 270)
        applied = wprof.apply_to_config(AntiDriftConfig())
        self.assertEqual(applied.wheel_mode, "wheel")
        self.assertEqual(applied.wheel_rotation_deg, 270)

    def test_wheel_hardware_probe_separate_and_combined(self) -> None:
        from unittest.mock import patch
        from antidrift import evdev_reader as er

        self.assertEqual(er.GENERIC_JOY_BUTTON_MAP[300], "GUIDE")
        self.assertEqual(er.WHEEL_SHIFTER_MAP[er.BTN_GEAR_DOWN], "LB")
        self.assertEqual(er.WHEEL_SHIFTER_MAP[er.BTN_GEAR_UP], "RB")

        def _make_fake_ioctl(abs_codes: set[int], key_codes: set[int]):
            def fake_ioctl(_fd, req, buf):
                if req == er.EVIOCGBIT_ABS_8:
                    for c in abs_codes:
                        buf[c >> 3] |= 1 << (c & 7)
                    return len(buf)
                if req == er.EVIOCGBIT_KEY_96:
                    for c in key_codes:
                        buf[c >> 3] |= 1 << (c & 7)
                    return len(buf)
                return 0

            return fake_ioctl

        with (
            patch.object(
                er.fcntl,
                "ioctl",
                side_effect=_make_fake_ioctl(
                    {er.ABS_X, er.ABS_GAS, er.ABS_BRAKE, er.ABS_HAT0X},
                    {er.BTN_TRIGGER, er.BTN_GEAR_DOWN, er.BTN_GEAR_UP},
                ),
            ),
            patch.object(er, "read_abs_info", return_value=None),
        ):
            hm = er.probe_hardware_map(99, "Thrustmaster T80 Ferrari")
        self.assertTrue(hm.is_wheel)
        self.assertEqual(hm.lx_code, er.ABS_X)
        self.assertEqual(hm.ly_code, -1)
        self.assertEqual(hm.rt_code, er.ABS_GAS)
        self.assertEqual(hm.lt_code, er.ABS_BRAKE)
        self.assertEqual(hm.combo_pedal_code, -1)
        self.assertTrue(hm.use_generic_joy_btns)
        self.assertTrue(hm.wheel_use_gear_shifters)

        with (
            patch.object(
                er.fcntl,
                "ioctl",
                side_effect=_make_fake_ioctl(
                    {er.ABS_X, er.ABS_Y, er.ABS_HAT0X},
                    {er.BTN_SOUTH},
                ),
            ),
            patch.object(er, "read_abs_info", return_value=None),
        ):
            hm_combo = er.probe_hardware_map(99, "Thrustmaster T80 Combined")
        self.assertTrue(hm_combo.is_wheel)
        self.assertEqual(hm_combo.lx_code, er.ABS_X)
        self.assertEqual(hm_combo.ly_code, -1)
        self.assertEqual(hm_combo.combo_pedal_code, er.ABS_Y)

        # Xbox Series / One Bluetooth controller reports triggers as ABS_GAS/ABS_BRAKE
        # alongside dual XY + RXRY thumbsticks: must stay a gamepad, NEVER a wheel.
        with (
            patch.object(
                er.fcntl,
                "ioctl",
                side_effect=_make_fake_ioctl(
                    {er.ABS_X, er.ABS_Y, er.ABS_RX, er.ABS_RY, er.ABS_GAS, er.ABS_BRAKE, er.ABS_HAT0X},
                    {er.BTN_SOUTH},
                ),
            ),
            patch.object(er, "read_abs_info", return_value=None),
        ):
            hm_xbox = er.probe_hardware_map(99, "Xbox Wireless Controller")
        self.assertFalse(hm_xbox.is_wheel)
        self.assertEqual(hm_xbox.lx_code, er.ABS_X)
        self.assertEqual(hm_xbox.ly_code, er.ABS_Y)
        self.assertEqual(hm_xbox.rx_code, er.ABS_RX)
        self.assertEqual(hm_xbox.ry_code, er.ABS_RY)
        self.assertEqual(hm_xbox.lt_code, er.ABS_BRAKE)
        self.assertEqual(hm_xbox.rt_code, er.ABS_GAS)
        self.assertEqual(er.detect_controller_family("Xbox Wireless Controller", "045e:0b13"), "xbox")

        # Thrustmaster T80 PS4 (044f:b668): ABS_X (128), idle ABS_Z/ABS_RZ (128),
        # real pedals on ABS_RX/ABS_RY (0..255 resting at 0), and 14 DS4 hid-generic keys (304..317).
        def _fake_t80_abs(_fd, code):
            if code in (er.ABS_RX, er.ABS_RY):
                return (0, 0, 255)
            return (128, 0, 255)

        with (
            patch.object(
                er.fcntl,
                "ioctl",
                side_effect=_make_fake_ioctl(
                    {er.ABS_X, er.ABS_Y, er.ABS_Z, er.ABS_RX, er.ABS_RY, er.ABS_RZ, er.ABS_HAT0X},
                    set(range(304, 318)),
                ),
            ),
            patch.object(er, "read_abs_info", side_effect=_fake_t80_abs),
        ):
            hm_t80 = er.probe_hardware_map(99, "Thrustmaster Thrustmaster T80")
        self.assertTrue(hm_t80.is_wheel)
        self.assertEqual(hm_t80.lx_code, er.ABS_X)
        self.assertEqual(hm_t80.lt_code, er.ABS_RX)
        self.assertEqual(hm_t80.rt_code, er.ABS_RY)
        self.assertTrue(hm_t80.use_ds4_hid_btns)
        self.assertNotIn(310, er.DS4_HID_BUTTON_MAP)
        self.assertNotIn(311, er.DS4_HID_BUTTON_MAP)

        # Sony DS4 / DualSense (hid-playstation): 307=BTN_NORTH (Triangle -> Y),
        # 308=BTN_WEST (Square -> X), while virtual Xbox output keeps 307=X, 308=Y.
        def _fake_ds4_ioctl(fd, req, buf):
            if req == er.EVIOCGID:
                import struct as _st

                buf[:8] = _st.pack("4H", 0x0003, 0x054C, 0x09CC, 0x8111)
                return 8
            return _make_fake_ioctl(
                {er.ABS_X, er.ABS_Y, er.ABS_Z, er.ABS_RX, er.ABS_RY, er.ABS_RZ, er.ABS_HAT0X},
                {304, 305, 307, 308, 310, 311, 314, 315, 316, 317, 318},
            )(fd, req, buf)

        with (
            patch.object(er.fcntl, "ioctl", side_effect=_fake_ds4_ioctl),
            patch.object(er, "read_abs_info", return_value=(128, 0, 255)),
        ):
            hm_ds4 = er.probe_hardware_map(99, "Sony Computer Entertainment Wireless Controller")
        self.assertFalse(hm_ds4.is_wheel)
        self.assertFalse(hm_ds4.use_ds4_hid_btns)
        self.assertTrue(hm_ds4.use_playstation_btns)
        phys_map = er.button_map_for_hardware(hm_ds4, is_virtual=False)
        virt_map = er.button_map_for_hardware(hm_ds4, is_virtual=True)
        self.assertEqual(phys_map[307], "Y")
        self.assertEqual(phys_map[308], "X")
        self.assertEqual(virt_map[307], "X")
        self.assertEqual(virt_map[308], "Y")

    def test_wheel_visualizer_simulator_and_main_window_controls(self) -> None:
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        from antidrift.config import AntiDriftConfig
        from antidrift.evdev_reader import ControllerState
        from antidrift.widgets.controller_widget import ControllerWidget, _SPECS

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])

        w = ControllerWidget()
        w.resize(600, 492)
        w.set_family_override("wheel")
        w.set_config_preview(AntiDriftConfig(wheel_mode="wheel", wheel_rotation_deg=240))
        w.set_simulator_enabled(True)

        scale, ox, oy = w._transform_params()
        spec = _SPECS["wheel"]

        def _logical_to_widget(pt: QPointF) -> QPointF:
            return QPointF(ox + pt.x() * scale, oy + pt.y() * scale)

        wheel_right = _logical_to_widget(QPointF(438.0, 212.0))
        press_ev = QMouseEvent(
            QMouseEvent.MouseButtonPress,
            wheel_right,
            wheel_right,
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        w.mousePressEvent(press_ev)
        self.assertGreater(w._state.raw_lx, 15000)
        self.assertGreater(w._state.out_lx, 15000)

        rel_ev = QMouseEvent(
            QMouseEvent.MouseButtonRelease,
            wheel_right,
            wheel_right,
            Qt.LeftButton,
            Qt.NoButton,
            Qt.NoModifier,
        )
        w.mouseReleaseEvent(rel_ev)
        self.assertEqual(w._state.raw_lx, 0)
        self.assertEqual(w._state.out_lx, 0)

        gas_pt = _logical_to_widget(spec.rt_rect.center())
        w.mousePressEvent(
            QMouseEvent(
                QMouseEvent.MouseButtonPress,
                gas_pt,
                gas_pt,
                Qt.LeftButton,
                Qt.LeftButton,
                Qt.NoModifier,
            )
        )
        self.assertEqual(w._state.raw_rt, 1023)
        self.assertEqual(w._state.rt, 1023)
        w.grab()

        st = ControllerState(
            mode="virtual",
            controller_family="wheel",
            is_wheel=True,
            physical_name="Thrustmaster T80 Ferrari",
            out_lx=16384,
            lt=0,
            rt=800,
            clutch=450,
            handbrake=720,
            shifter_gear="4",
        )
        w.set_simulator_enabled(False)
        w.set_controller_state(st)
        self.assertEqual(w.active_family(), "wheel")
        w.grab()
        app.processEvents()

    def test_gamepad_triggers_and_shifter_handbrake_roundtrip(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        from antidrift.config import (
            AntiDriftConfig,
            compute_trigger_output,
            load_config,
            save_config,
        )
        from antidrift.profiles import default_profiles
        from antidrift.widgets.controller_widget import ControllerWidget, _SPECS

        self.assertEqual(compute_trigger_output(1023, dz=0.0, max_out=0.50, curve=1.0), 512)
        self.assertEqual(compute_trigger_output(512, dz=0.0, max_out=0.50, curve=1.0), 256)
        self.assertEqual(compute_trigger_output(80, dz=0.10, max_out=0.50, curve=1.0), 0)
        self.assertEqual(compute_trigger_output(500, dz=0.0, max_out=0.50, hair_trigger=True), 512)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "trig_sim.conf"
            cfg = AntiDriftConfig(
                lt_dz=0.05,
                rt_dz=0.02,
                lt_max=0.50,
                rt_max=0.85,
                lt_curve=1.35,
                rt_curve=0.90,
                wheel_shifter_mode="h_shifter",
                wheel_shifter_device="/dev/input/event22",
                wheel_shifter_down_btn="X",
                wheel_shifter_up_btn="Y",
                wheel_handbrake_enabled=True,
                wheel_handbrake_device="/dev/input/event23",
                wheel_handbrake_target="B",
                wheel_handbrake_dz=0.30,
                wheel_handbrake_invert=True,
                wheel_clutch_mode="x_btn",
            )
            save_config(cfg, path=p)
            loaded = load_config(path=p)
            self.assertAlmostEqual(loaded.lt_max, 0.50, places=2)
            self.assertAlmostEqual(loaded.rt_max, 0.85, places=2)
            self.assertAlmostEqual(loaded.lt_curve, 1.35, places=2)
            self.assertEqual(loaded.wheel_shifter_mode, "h_shifter")
            self.assertEqual(loaded.wheel_shifter_device, "/dev/input/event22")
            self.assertEqual(loaded.wheel_shifter_down_btn, "X")
            self.assertEqual(loaded.wheel_shifter_up_btn, "Y")
            self.assertEqual(loaded.wheel_handbrake_device, "/dev/input/event23")
            self.assertEqual(loaded.wheel_handbrake_target, "B")
            self.assertAlmostEqual(loaded.wheel_handbrake_dz, 0.30, places=2)
            self.assertTrue(loaded.wheel_handbrake_invert)
            self.assertEqual(loaded.wheel_clutch_mode, "x_btn")

        profs = {p.id: p for p in default_profiles()}
        self.assertIn("racing_gamepad", profs)
        self.assertAlmostEqual(profs["racing_gamepad"].lt_max, 0.60, places=2)

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        cw = ControllerWidget()
        cw.resize(600, 492)
        cw.set_family_override("xbox")
        cw.set_config_preview(AntiDriftConfig(lt_max=0.50))
        cw.set_simulator_enabled(True)
        scale, ox, oy = cw._transform_params()
        from PySide6.QtCore import QPointF
        lt_center = _SPECS["xbox"].lt_rect.center()
        pt = QPointF(ox + lt_center.x() * scale, oy + lt_center.y() * scale)
        cw.mousePressEvent(
            QMouseEvent(
                QMouseEvent.MouseButtonPress,
                pt,
                pt,
                Qt.LeftButton,
                Qt.LeftButton,
                Qt.NoModifier,
            )
        )
        self.assertEqual(cw._state.raw_lt, 1023)
        self.assertEqual(cw._state.lt, 512)
        cw.grab()
        app.processEvents()


class UpdaterTests(unittest.TestCase):
    def test_github_url_version_and_api_checks(self) -> None:
        from antidrift.updater import (
            check_for_updates,
            is_newer_version,
            parse_github_remote_url,
        )

        self.assertEqual(
            parse_github_remote_url("https://github.com/user1/Repo-Test.git"),
            ("user1", "Repo-Test"),
        )
        self.assertEqual(
            parse_github_remote_url("git@github.com:user1/Repo-Test.git"),
            ("user1", "Repo-Test"),
        )
        self.assertTrue(is_newer_version("v1.2.0", "1.0.9"))
        self.assertFalse(is_newer_version("v1.0.0", "1.0.0"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('version = "1.0.0"\n', encoding="utf-8")
            stamp = root / "stamp.txt"
            stamp.write_text("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n", encoding="utf-8")

            def _mock_fetch_ahead(url: str, _timeout: float):
                if url.endswith("/releases/latest"):
                    raise RuntimeError("404")
                if "/commits/" in url:
                    return {
                        "sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                        "commit": {
                            "message": "feat: add update check\nextended body",
                            "committer": {"date": "2026-11-17T06:00:00Z"},
                        },
                    }
                if "/compare/" in url:
                    return {
                        "status": "ahead",
                        "ahead_by": 2,
                        "commits": [
                            {"sha": "cccccccc", "commit": {"message": "fix: first"}},
                            {"sha": "bbbbbbbb", "commit": {"message": "feat: add update check"}},
                        ],
                    }
                return {}

            res = check_for_updates(
                project_root=root,
                stamp_path=stamp,
                fetcher=_mock_fetch_ahead,
            )
            self.assertTrue(res.update_available)
            self.assertEqual(res.ahead_by, 2)
            self.assertEqual(res.remote_short_sha, "bbbbbbb")
            self.assertEqual(res.commits[0], "bbbbbbb · feat: add update check")

            # Local ahead of GitHub ('behind' in compare/{local}...{remote}) must NOT flag update
            def _mock_fetch_local_ahead(url: str, _timeout: float):
                if url.endswith("/releases/latest"):
                    raise RuntimeError("404")
                if "/commits/" in url:
                    return {
                        "sha": "1111111111111111111111111111111111111111",
                        "commit": {"message": "old remote commit"},
                    }
                if "/compare/" in url:
                    return {"status": "behind", "ahead_by": 0}
                return {}

            res2 = check_for_updates(
                project_root=root,
                stamp_path=stamp,
                fetcher=_mock_fetch_local_ahead,
            )
            self.assertFalse(res2.update_available)

    def test_git_clone_check_and_apply_update(self) -> None:
        import subprocess
        from antidrift.updater import apply_update, check_for_updates

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote = base / "remote.git"
            work = base / "work"
            client = base / "client"

            git_env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(remote), str(work)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "checkout", "-b", "main"], check=True, capture_output=True)
            (work / "pyproject.toml").write_text('version = "1.0.0"\n', encoding="utf-8")
            subprocess.run(["git", "-C", str(work), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "commit", "-m", "initial"], check=True, env=git_env, capture_output=True)
            subprocess.run(["git", "-C", str(work), "push", "-u", "origin", "main"], check=True, capture_output=True)

            subprocess.run(["git", "clone", "-b", "main", str(remote), str(client)], check=True, capture_output=True)

            # Push a new commit to remote from work
            (work / "pyproject.toml").write_text('version = "1.1.0"\n', encoding="utf-8")
            subprocess.run(["git", "-C", str(work), "commit", "-am", "feat: version 1.1.0"], check=True, env=git_env, capture_output=True)
            subprocess.run(["git", "-C", str(work), "push", "origin", "main"], check=True, capture_output=True)

            # Check via git fallback (offline HTTP fetcher)
            res = check_for_updates(
                project_root=client,
                fetcher=lambda _u, _t: (_ for _ in ()).throw(RuntimeError("offline")),
            )
            self.assertTrue(res.update_available)
            self.assertEqual(res.ahead_by, 1)
            self.assertIn("feat: version 1.1.0", res.remote_message)

            # Apply update
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = str(base / "xdg_cfg")
            try:
                ok, msg, restart_rec = apply_update(
                    project_root=client,
                    stamp_path=base / "stamp",
                )
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg
            self.assertTrue(ok, msg)
            self.assertTrue(restart_rec)
            self.assertIn('version = "1.1.0"', (client / "pyproject.toml").read_text(encoding="utf-8"))


class EqualizerSubsystemTests(unittest.TestCase):
    def test_eq_config_math_presets_and_roundtrip(self) -> None:
        from antidrift.audio.eq_config import (
            EQ_BAND_FREQS,
            EQ_PRESETS,
            EqualizerConfig,
            biquad_coefficients,
            compute_eq_curve_db,
            effective_preamp_db,
            load_eq_config,
            save_eq_config,
        )

        flat_curve = compute_eq_curve_db([0.0] * 10, 0.0, False, freqs_hz=[31.0, 1000.0, 16000.0])
        self.assertEqual(flat_curve, [0.0, 0.0, 0.0])

        fps_bands = list(EQ_PRESETS["Gaming / Pasos FPS"]["bands"])
        self.assertEqual(effective_preamp_db(fps_bands, 0.0, True), -5.5)
        self.assertEqual(effective_preamp_db(fps_bands, 2.0, False), 2.0)
        self.assertEqual(effective_preamp_db(fps_bands, 2.0, True, bypass=True), 0.0)

        self.assertIn("Motores / Racing", EQ_PRESETS)
        engine_bands = list(EQ_PRESETS["Motores / Racing"]["bands"])
        self.assertGreater(engine_bands[1], 3.0)
        self.assertGreater(engine_bands[7], 3.0)

        bass_bands = list(EQ_PRESETS["Graves Potentes"]["bands"])
        bass_curve = compute_eq_curve_db(bass_bands, 0.0, False, freqs_hz=[31.0, 1000.0, 16000.0])
        self.assertGreater(bass_curve[0], 4.0)
        self.assertGreater(bass_curve[0], bass_curve[1])
        self.assertEqual(
            compute_eq_curve_db(bass_bands, 0.0, False, freqs_hz=[31.0, 1000.0], bypass=True),
            [0.0, 0.0],
        )

        # Unity coefficients when gain is zero
        self.assertEqual(biquad_coefficients("peaking", 1000.0, 1.4, 0.0), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "eq.json"
            cfg = EqualizerConfig(
                enabled=True,
                bypass=False,
                output_sink="alsa_output.pci-0000_07_00.6.analog-stereo",
                preamp_db=1.5,
                auto_preamp=True,
                balance=-0.35,
                band_gains=[3.5, 2.0, 0.0, -1.5, 0.0, 1.0, 2.5, 4.0, 2.0, 1.5],
                active_preset="Mi EQ",
                custom_presets={"Mi EQ": {"preamp_db": 1.5, "bands": [3.5] + [0.0] * 9}},
                previous_default_sink="alsa_output.pci-0000_07_00.6.analog-stereo",
            )
            save_eq_config(cfg, p)
            loaded = load_eq_config(p)
            self.assertTrue(loaded.enabled)
            self.assertEqual(len(loaded.band_gains), len(EQ_BAND_FREQS))
            self.assertEqual(loaded.balance, -0.35)
            self.assertIn("Mi EQ", loaded.custom_presets)

    def test_eq_pipewire_backend_and_mixer(self) -> None:
        import json
        from unittest import mock
        from antidrift.audio.eq_backend import (
            EQ_PLAYBACK_NAME,
            EQ_SINK_NAME,
            apply_eq_live_params,
            generate_pipewire_eq_conf,
            list_physical_sinks,
            list_sink_inputs,
            set_sink_volume_and_balance,
        )
        from antidrift.audio.eq_config import EqualizerConfig

        cfg = EqualizerConfig(
            enabled=True,
            preamp_db=0.0,
            auto_preamp=True,
            band_gains=[4.0, 2.0, 0.0, 0.0, 0.0, 0.0, 1.0, 3.0, 2.0, 0.0],
        )
        conf_txt = generate_pipewire_eq_conf(cfg, "alsa_output.test")
        self.assertIn("libpipewire-module-filter-chain", conf_txt)
        self.assertIn('label = bq_lowshelf', conf_txt)
        self.assertIn('label = bq_peaking', conf_txt)
        self.assertIn('label = bq_highshelf', conf_txt)
        self.assertIn(f'node.name        = "{EQ_SINK_NAME}"', conf_txt)
        self.assertIn('target.object = "alsa_output.test"', conf_txt)
        self.assertIn('label = bq_lowshelf control = { "Freq" = 31.0 "Q" = 0.707 "Gain" = 4.00 }', conf_txt)
        # Auto preamp = -4.0 dB => Mult ~ 0.630957
        self.assertIn('"Mult" = 0.630957', conf_txt)
        # Stereo Mid/Side + Haas nodes present (off by default -> raw passthrough)
        self.assertIn('name = st_haas label = delay config = { "max-delay" = 1 }', conf_txt)
        self.assertIn('"Gain 1" = 0.0000 "Gain 2" = 0.0000 "Gain 3" = 1.0000', conf_txt)

        from antidrift.audio.eq_config import (
            compute_stereo_dsp_params,
            compute_surround_dsp_params,
        )

        st_on = compute_stereo_dsp_params(True, 0.5, bypass=False)
        self.assertEqual(st_on["side_gain"], 1.75)
        self.assertEqual(st_on["haas_delay_ms"], 10.0)
        self.assertEqual(st_on["raw_side_gain"], 0.0)

        self.assertTrue(
            "name = surround_sofa_l label = spatializer" in conf_txt
            or "name = surround_apL label = bq_allpass" in conf_txt
        )
        self.assertIn("name = surround_blendL label = mixer", conf_txt)
        sr_off = compute_surround_dsp_params(False, bypass=False)
        self.assertEqual(sr_off["direct_gain"], 1.0)
        self.assertEqual(sr_off["sofa_gain"], 0.0)
        sr_on = compute_surround_dsp_params(True, bypass=False)
        self.assertGreater(sr_on["sofa_gain"], 0.0)
        self.assertGreater(sr_on["wrap_gain"], 0.0)
        self.assertEqual(st_on["exciter_16k_db"], 5.0)
        cfg_st = cfg.copy()
        cfg_st.stereo_enabled = True
        cfg_st.stereo_width = 0.5
        st_txt = generate_pipewire_eq_conf(cfg_st, "alsa_output.test")
        self.assertIn('"Gain 1" = 1.7500', st_txt)
        self.assertIn('"Delay (s)" = 0.0100', st_txt)

        # Bypass zeroes gains & preamp multiplier cleanly
        cfg_bp = cfg.copy()
        cfg_bp.bypass = True
        bp_txt = generate_pipewire_eq_conf(cfg_bp, "alsa_output.test")
        self.assertIn('"Mult" = 1.000000', bp_txt)
        self.assertIn('"Gain" = 0.00', bp_txt)

        fake_sinks_json = json.dumps([
            {
                "name": EQ_SINK_NAME,
                "description": "Anti-Drift Studio EQ",
                "mute": False,
                "volume": {"front-left": {"value_percent": "100%"}},
                "balance": 0.0,
                "properties": {"device.description": "Anti-Drift Studio EQ"},
                "ports": [],
            },
            {
                "name": "alsa_output.test_hw",
                "description": "(null)",
                "mute": False,
                "volume": {"front-left": {"value_percent": "80%"}, "front-right": {"value_percent": "80%"}},
                "balance": 0.0,
                "properties": {"device.description": "Ryzen HD Audio"},
                "active_port": "analog-output-headphones",
                "ports": [{"name": "analog-output-headphones", "description": "Auriculares"}],
            },
        ])
        fake_inputs_json = json.dumps([
            {
                "index": 10,
                "sink": 1,
                "mute": False,
                "volume": {"front-left": {"value_percent": "100%"}},
                "properties": {"node.name": EQ_PLAYBACK_NAME, "media.name": "Anti-Drift Studio EQ"},
            },
            {
                "index": 22,
                "sink": 1,
                "mute": False,
                "volume": {"front-left": {"value_percent": "72%"}},
                "properties": {"application.name": "Spotify", "application.process.binary": "spotify"},
            },
        ])

        def _fake_run(args, timeout=4.0):
            if args == ["pactl", "get-default-sink"]:
                return 0, "alsa_output.test_hw", ""
            if args == ["pactl", "-f", "json", "list", "sinks"]:
                return 0, fake_sinks_json, ""
            if args == ["pactl", "-f", "json", "list", "sink-inputs"]:
                return 0, fake_inputs_json, ""
            return 0, "", ""

        with mock.patch("antidrift.audio.eq_backend._run", side_effect=_fake_run):
            phys = list_physical_sinks()
            self.assertEqual(len(phys), 1)
            self.assertEqual(phys[0].name, "alsa_output.test_hw")
            self.assertEqual(phys[0].description, "Ryzen HD Audio · Auriculares")
            self.assertEqual(phys[0].volume_pct, 80)

            streams = list_sink_inputs()
            self.assertEqual(len(streams), 1)
            self.assertEqual(streams[0].index, 22)
            self.assertEqual(streams[0].name, "Spotify")

        calls: list[list[str]] = []
        with mock.patch(
            "antidrift.audio.eq_backend._run",
            side_effect=lambda a, timeout=4.0: (calls.append(a) or (0, "", "")),
        ):
            set_sink_volume_and_balance("sink_x", 100, -0.5)
            set_sink_volume_and_balance("sink_x", 80, 0.5)
        self.assertEqual(calls[0], ["pactl", "set-sink-volume", "sink_x", "100%", "50%"])
        self.assertEqual(calls[1], ["pactl", "set-sink-volume", "sink_x", "40%", "80%"])

        pw_calls: list[list[str]] = []
        pw_dump_out = json.dumps([
            {"id": 99, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": EQ_SINK_NAME}}}
        ])

        def _fake_pw(args, timeout=4.0):
            pw_calls.append(args)
            if args == ["pw-dump"]:
                return 0, pw_dump_out, ""
            return 0, "", ""

        with mock.patch("antidrift.audio.eq_backend._run", side_effect=_fake_pw):
            ok_live = apply_eq_live_params(cfg)
        self.assertTrue(ok_live)
        self.assertEqual(pw_calls[-1][:4], ["pw-cli", "s", "99", "Props"])
        self.assertIn('"b1:Gain" 4.00', pw_calls[-1][4])

        # Verify EQ monitor is treated as virtual (prevents clip echo on Wayland & X11)
        from antidrift.clips.recorder import is_virtual_audio_monitor
        from antidrift.clips.hotkey_listener import GlobalHotkeyThread
        from antidrift.audio.eq_backend import _bands_10_to_mbeq15, start_or_update_eq

        self.assertTrue(is_virtual_audio_monitor(f"{EQ_SINK_NAME}.monitor"))
        self.assertEqual(len(_bands_10_to_mbeq15(cfg.band_gains)), 15)

        # Verify PulseAudio LADSPA fallback on legacy X11 sessions without PipeWire
        pa_cmds: list[list[str]] = []

        def _fake_pa_run(args, timeout=4.0):
            pa_cmds.append(args)
            if args == ["pactl", "list", "short", "sinks"]:
                return 0, f"1\t{EQ_SINK_NAME}\tmodule-ladspa-sink\tfloat32le\tRUNNING\n", ""
            return 0, "", ""

        with (
            mock.patch("antidrift.audio.eq_backend._run", side_effect=_fake_pa_run),
            mock.patch("antidrift.audio.eq_backend.shutil.which", side_effect=lambda b: "/usr/bin/pactl" if b == "pactl" else None),
            mock.patch("antidrift.audio.eq_backend.is_pipewire_session", return_value=False),
            mock.patch("antidrift.audio.eq_backend._has_ladspa_mbeq", return_value=True),
            mock.patch("antidrift.audio.eq_backend.resolve_target_sink", return_value="alsa_output.test_hw"),
            mock.patch("antidrift.audio.eq_backend.eq_sink_exists", return_value=True),
        ):
            pa_st = start_or_update_eq(cfg)
        self.assertTrue(pa_st.active)
        self.assertEqual(pa_st.backend, "pulseaudio")
        self.assertTrue(any("module-ladspa-sink" in c for c in pa_cmds))

        # Verify GlobalHotkeyThread pure-X11 (non-KDE X11) triggers XQueryKeymap primary
        x11_direct: list[bool] = []
        th_x11 = GlobalHotkeyThread("Alt+Shift+C")
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": ""}, clear=False),
            mock.patch.object(th_x11, "_run_ipc_server", return_value=None),
            mock.patch.object(th_x11, "_readable_keyboards", return_value=[]),
            mock.patch.object(th_x11, "_kde_kglobalaccel_available", return_value=False),
            mock.patch.object(th_x11, "_run_kde_globalaccel_loop", return_value=False),
            mock.patch.object(th_x11, "_run_x11_loop", side_effect=lambda emit_status=True: x11_direct.append(emit_status) or True),
        ):
            th_x11.run()
        self.assertEqual(x11_direct, [True])

    def test_eq_tab_ui_and_main_window_integration(self) -> None:
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from antidrift.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                win = MainWindow(start_reader=False, enable_tray=False)
                win.resize(1180, 770)
                win._main_tabs.setCurrentIndex(win._eq_tab_idx)
                app.processEvents()

                eq_tab = win._eq_tab
                eq_tab._apply_preset_by_name("Graves Potentes")
                self.assertEqual(eq_tab._config.active_preset, "Graves Potentes")
                self.assertEqual(eq_tab._band_sliders[0].value(), 65)
                self.assertEqual(eq_tab._preamp_lbl.text(), "-6.5")

                # Manual band change updates preset to Personalizado and reset restores 0.0 dB
                eq_tab._band_sliders[2].setValue(55)
                self.assertEqual(eq_tab._config.band_gains[2], 5.5)
                self.assertEqual(eq_tab._config.active_preset, "Personalizado")
                eq_tab._band_sliders[2].reset_requested.emit()
                self.assertEqual(eq_tab._config.band_gains[2], 0.0)

                # Balance readout
                eq_tab._bal_slider.setValue(-40)
                self.assertEqual(eq_tab._bal_lbl.text(), "I 40%")
                eq_tab._bal_slider.reset_requested.emit()
                self.assertEqual(eq_tab._bal_lbl.text(), "Centro")

                # Stereo Amplification quick pill auto-enables both stereo and DSP
                eq_tab._config.enabled = False
                eq_tab._config.stereo_enabled = False
                eq_tab._apply_stereo_quick_pct(80)
                self.assertTrue(eq_tab._config.stereo_enabled)
                self.assertTrue(eq_tab._config.enabled)
                self.assertEqual(eq_tab._config.stereo_width, 0.8)
                self.assertIn("80%", eq_tab._stereo_val_lbl.text())

                # Non-disruptive in-place app mixer auto-refresh
                from antidrift.audio.eq_backend import AudioAppStream

                eq_tab.refresh_app_streams([
                    AudioAppStream(index=22, name="Spotify", app_binary="spotify", sink_id="68", volume_pct=16, muted=False)
                ])
                self.assertIn(22, eq_tab._app_rows)
                sl_spot = eq_tab._app_rows[22][3]
                self.assertEqual(sl_spot.value(), 16)

                # External update updates slider in-place without recreating widget
                eq_tab.refresh_app_streams([
                    AudioAppStream(index=22, name="Spotify", app_binary="spotify", sink_id="68", volume_pct=48, muted=False),
                    AudioAppStream(index=30, name="Discord", app_binary="Discord", sink_id="68", volume_pct=90, muted=False),
                ])
                self.assertIs(eq_tab._app_rows[22][3], sl_spot)
                self.assertEqual(sl_spot.value(), 48)
                self.assertIn(30, eq_tab._app_rows)

                # While user is actively dragging slider, external refresh does not yank it
                sl_spot.setSliderDown(True)
                sl_spot.setValue(60)
                eq_tab.refresh_app_streams([
                    AudioAppStream(index=22, name="Spotify", app_binary="spotify", sink_id="68", volume_pct=20, muted=False),
                ])
                self.assertEqual(sl_spot.value(), 60)
                self.assertNotIn(30, eq_tab._app_rows)
                sl_spot.setSliderDown(False)

                # Render tab cleanly offscreen
                img = QImage(QSize(1180, 770), QImage.Format_ARGB32)
                win.render(img)
                self.assertFalse(img.isNull())
                win.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg


class MangoHudAndOptionalDepsTests(unittest.TestCase):
    def test_optional_deps_distro_commands_and_installer(self) -> None:
        from unittest import mock
        from antidrift.deps import (
            DistroInfo,
            check_optional_dependencies,
            install_optional_dependency,
        )

        for mgr, expected_pkg in (
            ("apt", "mangohud"),
            ("pacman", "mangohud"),
            ("dnf", "mangohud"),
            ("zypper", "mangohud"),
            ("xbps", "MangoHud"),
            ("apk", "mangohud"),
        ):
            items = {
                d.id: d
                for d in check_optional_dependencies(DistroInfo(mgr, f"Test {mgr}", mgr))
            }
            self.assertIn("mangohud", items)
            self.assertIn(expected_pkg, items["mangohud"].packages)
            self.assertIn(expected_pkg, items["mangohud"].install_cmd)

        ran_cmds: list[list[str]] = []

        def _fake_elev(cmd, _log):
            ran_cmds.append(cmd)
            return True

        with (
            mock.patch(
                "antidrift.deps.detect_distro",
                return_value=DistroInfo("arch", "Arch Linux", "pacman"),
            ),
            mock.patch("antidrift.deps._run_elevated", side_effect=_fake_elev),
        ):
            ok, _msg = install_optional_dependency("mangohud")
        self.assertTrue(ok)
        self.assertEqual(ran_cmds, [["pacman", "-S", "--needed", "--noconfirm", "mangohud"]])

    def test_mangohud_config_sync_and_process_resolution(self) -> None:
        from antidrift.mangohud.mh_backend import (
            extract_process_name_from_cmdline,
            sync_mangohud_system_files,
        )
        from antidrift.mangohud.mh_config import (
            MangoHudConfig,
            MangoHudWindowRule,
            apply_mangohud_preset,
            load_mangohud_app_config,
            render_mangohud_conf,
            save_mangohud_app_config,
        )

        self.assertEqual(
            extract_process_name_from_cmdline(["S:\\Games\\fh2\\azimuth.exe", "--game=fh2"], "/usr/bin/wine64-preloader"),
            "azimuth.exe",
        )
        self.assertEqual(
            extract_process_name_from_cmdline(["/usr/bin/vkcube"], "/usr/bin/vkcube"),
            "vkcube",
        )

        cfg = apply_mangohud_preset(MangoHudConfig(), "Barra Horizontal")
        self.assertTrue(cfg.horizontal)
        self.assertTrue(cfg.fps)
        cfg.session_mode = "selective"
        cfg.fps_limit = 60
        cfg.window_rules = [
            MangoHudWindowRule(
                id="r1",
                title="Forza Horizon 2",
                process_name="azimuth.exe",
                enabled=True,
                override_position="top-right",
                override_fps_limit=60,
            ),
            MangoHudWindowRule(
                id="r2",
                title="Desactivado",
                process_name="glxgears",
                enabled=False,
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_json = root / "mh.json"
            mh_dir = root / "MangoHud"
            env_file = root / "env" / "xbox-antidrift-mangohud.conf"
            sys_dir = root / "systemd" / "user"

            save_mangohud_app_config(cfg, app_json)
            loaded = load_mangohud_app_config(app_json)
            self.assertEqual(loaded.session_mode, "selective")
            self.assertEqual(len(loaded.window_rules), 2)
            self.assertEqual(loaded.window_rules[0].override_position, "top-right")

            sync_mangohud_system_files(loaded, mh_dir=mh_dir, env_file=env_file, systemd_user_dir=sys_dir)
            main_txt = (mh_dir / "MangoHud.conf").read_text(encoding="utf-8")
            az_txt = (mh_dir / "azimuth.exe.conf").read_text(encoding="utf-8")
            wine_az_txt = (mh_dir / "wine-azimuth.conf").read_text(encoding="utf-8")
            self.assertIn("no_display\n", main_txt)
            self.assertIn("blacklist=plasmashell,kwin_wayland", main_txt)
            self.assertIn("no_display=0\n", az_txt)
            self.assertIn("no_display=0\n", wine_az_txt)
            self.assertIn("position=top-right\n", az_txt)
            self.assertIn("fps_limit=60\n", az_txt)
            self.assertFalse((mh_dir / "glxgears.conf").exists())
            self.assertEqual(env_file.read_text(encoding="utf-8"), "MANGOHUD=1\n")

            plasma_dropin = sys_dir / "plasma-plasmashell.service.d" / "90-antidrift-no-mangohud.conf"
            kwin_dropin = sys_dir / "plasma-kwin_wayland.service.d" / "90-antidrift-no-mangohud.conf"
            self.assertTrue(plasma_dropin.exists())
            self.assertTrue(kwin_dropin.exists())
            self.assertIn("UnsetEnvironment=MANGOHUD MANGOHUD_DLSYM", plasma_dropin.read_text(encoding="utf-8"))

            # Removing/disabling a managed rule cleans up all managed .conf aliases
            loaded.window_rules[0].enabled = False
            loaded.session_mode = "off"
            sync_mangohud_system_files(loaded, mh_dir=mh_dir, env_file=env_file, systemd_user_dir=sys_dir)
            self.assertFalse((mh_dir / "azimuth.exe.conf").exists())
            self.assertFalse((mh_dir / "wine-azimuth.conf").exists())
            self.assertFalse((mh_dir / "wine-azimuth.exe.conf").exists())
            self.assertFalse(env_file.exists())
            self.assertFalse(plasma_dropin.exists())
            self.assertFalse(kwin_dropin.exists())

            rendered = render_mangohud_conf(apply_mangohud_preset(MangoHudConfig(), "Sim Racing / Debug"))
            self.assertIn("gpu_power", rendered)
            self.assertIn("cpu_power", rendered)

    def test_mangohud_tab_ui_and_main_window_integration(self) -> None:
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from antidrift.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                win = MainWindow(start_reader=False, enable_tray=False)
                win.resize(1180, 770)
                win._main_tabs.setCurrentIndex(win._mh_tab_idx)
                app.processEvents()

                mh_tab = win._mangohud_tab
                self.assertTrue(mh_tab._advanced_panel.isHidden())
                mh_tab._adv_toggle_btn.setChecked(True)
                self.assertFalse(mh_tab._advanced_panel.isHidden())
                mh_tab._adv_toggle_btn.setChecked(False)
                self.assertTrue(mh_tab._advanced_panel.isHidden())
                mh_tab._on_preset_clicked("Sim Racing / Debug")
                self.assertTrue(mh_tab._config.gpu_power)
                self.assertTrue(mh_tab._config.cpu_power)

                mh_tab._on_position_selected("bottom-right")
                self.assertEqual(mh_tab._config.position, "bottom-right")
                mh_tab._preview._on_tick()
                lines_preview = mh_tab._preview._hud_lines()
                self.assertTrue(any(k == "GPU" for k, _, _ in lines_preview))
                self.assertTrue(any(k == "GAMEMODE" for k, _, _ in lines_preview))
                self.assertTrue(any(k == "HORA" for k, _, _ in lines_preview))
                mh_tab._preview.hide()

                mh_tab._add_or_enable_rule("Forza Horizon 2", "azimuth.exe", "")
                self.assertEqual(len(mh_tab._config.window_rules), 1)
                self.assertEqual(mh_tab._rules_container.count(), 1)
                from unittest import mock
                from antidrift.mangohud.mh_backend import DetectedWindow

                fake_open = [
                    DetectedWindow(
                        pid=99999,
                        title="Azimuth",
                        process_name="azimuth.exe",
                        exec_cmd="",
                        api_hint="Vulkan",
                        hud_loaded=False,
                    )
                ]
                with (
                    mock.patch("antidrift.mangohud.mh_tab.discover_open_windows", return_value=fake_open),
                    mock.patch("antidrift.mangohud.mh_backend.subprocess.run"),
                ):
                    mh_tab.save_and_apply()
                self.assertTrue((Path(tmp) / "MangoHud" / "azimuth.exe.conf").exists())
                self.assertTrue((Path(tmp) / "MangoHud" / "wine-azimuth.conf").exists())
                self.assertTrue(
                    (
                        Path(tmp)
                        / "systemd"
                        / "user"
                        / "plasma-plasmashell.service.d"
                        / "90-antidrift-no-mangohud.conf"
                    ).exists()
                )
                self.assertIn("azimuth.exe", mh_tab._save_status_lbl.text())
                self.assertIn("sin MangoHud", mh_tab._save_status_lbl.text())

                img = QImage(QSize(1180, 770), QImage.Format_ARGB32)
                win.render(img)
                self.assertFalse(img.isNull())
                self.assertGreater(win._opt_deps_rows.count(), 0)
                win.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg


class GameSirExtraButtonsTests(unittest.TestCase):
    def test_gamesir_uses_xbox_family_and_two_extra_buttons(self) -> None:
        from antidrift.evdev_reader import (
            ControllerState,
            default_extra_keys_for_device,
            detect_controller_family,
        )
        from antidrift.widgets.controller_widget import ControllerWidget
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication

        self.assertEqual(detect_controller_family("Generic X-Box pad", "3537:1098"), "xbox")
        self.assertEqual(detect_controller_family("GameSir-Nova 2 Lite", "3537:100f"), "xbox")
        self.assertEqual(default_extra_keys_for_device("Generic X-Box pad", "3537:1098"), [704, 705])
        self.assertEqual(default_extra_keys_for_device("GameSir-Nova 2 Lite", "3537:100f"), [704, 705])
        self.assertEqual(default_extra_keys_for_device("Xbox Wireless Controller", "045e:0b12"), [])

        app = QApplication.instance() or QApplication([])
        preview = ControllerWidget()
        preview.resize(620, 480)
        preview.set_controller_state(
            ControllerState(
                mode="direct",
                controller_family="xbox",
                physical_name="Generic X-Box pad",
                physical_vid_pid="3537:1098",
                supported_extra_keys=[704, 705],
                extra_buttons={704: False, 705: True},
                battery_level=52,
                battery_charging=False,
            )
        )
        rects = preview._extra_badge_rects()
        self.assertEqual([code for code, _ in rects], [704, 705])
        img = QImage(QSize(620, 480), QImage.Format_ARGB32)
        preview.render(img)
        self.assertFalse(img.isNull())
        preview.set_controller_state(
            ControllerState(
                mode="direct",
                controller_family="xbox",
                battery_level=100,
                battery_charging=True,
            )
        )
        preview.render(img)
        app.processEvents()

    def test_main_window_has_no_dedicated_gamesir_tab(self) -> None:
        from PySide6.QtWidgets import QApplication
        from antidrift.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                win = MainWindow(start_reader=False, enable_tray=False)
                tab_titles = [
                    win._main_tabs.tabText(i) for i in range(win._main_tabs.count())
                ]
                self.assertNotIn("GameSir", tab_titles)
                self.assertFalse(hasattr(win, "_gamesir_tab"))

                # Top tabs anchored above workspace; controller ONLY on Arreglar Drift,
                # MangoHud preview ONLY on MangoHud (HUD).
                win.show()
                app.processEvents()
                self.assertTrue(win._left_drawer.isVisibleTo(win))
                self.assertFalse(win._mh_drawer.isVisibleTo(win))
                self.assertLess(win._main_tabs.mapTo(win, win._main_tabs.rect().topLeft()).y(), win._pages_stack.mapTo(win, win._pages_stack.rect().topLeft()).y())

                for tab_idx in range(1, win._main_tabs.count()):
                    win._main_tabs.setCurrentIndex(tab_idx)
                    app.processEvents()
                    self.assertFalse(win._left_drawer.isVisibleTo(win))
                    self.assertEqual(win._mh_drawer.isVisibleTo(win), tab_idx == win._mh_tab_idx)

                win._main_tabs.setCurrentIndex(0)
                app.processEvents()
                self.assertTrue(win._left_drawer.isVisibleTo(win))
                self.assertFalse(win._mh_drawer.isVisibleTo(win))

                # Also test animated drawer & page crossfade transition explicitly
                old_qpa = os.environ.pop("QT_QPA_PLATFORM", None)
                try:
                    win._main_tabs.setCurrentIndex(win._mh_tab_idx)
                    self.assertIsNotNone(win._pages_stack._page_anim)
                    self.assertIsNotNone(win._mh_drawer._anim_group)
                    win._pages_stack._page_anim.setCurrentTime(250)
                    win._mh_drawer._anim_group.setCurrentTime(300)
                    app.processEvents()

                    win._apply_controller_panel_visibility(False, animate=True)
                    self.assertIsNotNone(win._panel_anim_group)
                    win._panel_anim_group.setCurrentTime(300)
                    app.processEvents()
                    win._apply_controller_panel_visibility(True, animate=True)
                    self.assertIsNotNone(win._panel_anim_group)
                    win._panel_anim_group.setCurrentTime(300)
                    app.processEvents()
                finally:
                    if old_qpa is not None:
                        os.environ["QT_QPA_PLATFORM"] = old_qpa

                # Verify reader background throttle toggle & live preview gating
                from antidrift.evdev_reader import ControllerReaderThread
                from antidrift.config import AntiDriftConfig

                rd = ControllerReaderThread(AntiDriftConfig())
                self.assertFalse(rd._background_throttled)
                rd.set_background_throttled(True)
                self.assertTrue(rd._background_throttled)
                rd.set_background_throttled(False)
                self.assertFalse(rd._background_throttled)

                win.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg


    def test_battery_charging_indicator_and_sound_transitions(self) -> None:
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication
        from antidrift.clips.sound_fx import (
            ensure_battery_sound_assets,
            ensure_connection_sound_assets,
        )
        from antidrift.evdev_reader import ControllerState, read_controller_battery
        from antidrift.main_window import MainWindow

        conn_assets = ensure_connection_sound_assets()
        for key in ("connected", "disconnected"):
            self.assertIn(key, conn_assets)
            self.assertTrue(conn_assets[key].exists())
            self.assertGreater(conn_assets[key].stat().st_size, 100)

        with tempfile.TemporaryDirectory() as ps_tmp:
            ps_root = Path(ps_tmp)
            sys_bat = ps_root / "BAT0"
            sys_bat.mkdir()
            (sys_bat / "type").write_text("Battery\n", encoding="utf-8")
            (sys_bat / "scope").write_text("System\n", encoding="utf-8")
            (sys_bat / "capacity").write_text("90\n", encoding="utf-8")

            xb_bat = ps_root / "hid-00:11:22:33:44:55-battery"
            xb_bat.mkdir()
            (xb_bat / "type").write_text("Battery\n", encoding="utf-8")
            (xb_bat / "scope").write_text("Device\n", encoding="utf-8")
            (xb_bat / "model_name").write_text("Xbox Wireless Controller\n", encoding="utf-8")
            (xb_bat / "status").write_text("Discharging\n", encoding="utf-8")
            (xb_bat / "capacity_level").write_text("Low\n", encoding="utf-8")

            self.assertEqual(
                read_controller_battery(
                    "Xbox Wireless Controller", "045e:0b13", power_supply_root=ps_root
                ),
                (15, False),
            )
            (xb_bat / "capacity_level").write_text("Normal\n", encoding="utf-8")
            self.assertEqual(
                read_controller_battery(
                    "Xbox Wireless Controller", "045e:0b13", power_supply_root=ps_root
                ),
                (50, False),
            )

        # UPower D-Bus fallback for Bluetooth Xbox controllers lacking sysfs power_supply
        from types import SimpleNamespace
        from antidrift.evdev_reader import _query_upower_battery

        fake_devices = [
            "/org/freedesktop/UPower/devices/DisplayDevice",
            "/org/freedesktop/UPower/devices/battery_BAT0",
            "/org/freedesktop/UPower/devices/gaming_input_dev_AA_BB_CC_DD_EE_FF",
        ]
        fake_props = {
            fake_devices[0]: {"PowerSupply": ("b", True), "Type": ("u", 0), "Percentage": ("d", 100.0)},
            fake_devices[1]: {"PowerSupply": ("b", True), "Type": ("u", 2), "Percentage": ("d", 95.0)},
            fake_devices[2]: {
                "PowerSupply": ("b", False),
                "IsPresent": ("b", True),
                "Type": ("u", 12),
                "Model": ("s", "Xbox Wireless Controller"),
                "NativePath": ("s", "bluez/hci0/dev_AA_BB_CC_DD_EE_FF"),
                "Serial": ("s", "AA:BB:CC:DD:EE:FF"),
                "Percentage": ("d", 77.0),
                "State": ("u", 2),
            },
        }

        class _FakeConn:
            def send_and_get_reply(self, msg, timeout=1.0):
                if msg.header.fields.get(3) == "EnumerateDevices":
                    return SimpleNamespace(body=(fake_devices,))
                path = msg.header.fields.get(1)
                return SimpleNamespace(body=(fake_props.get(path, {}),))

            def close(self):
                pass

        with patch("jeepney.io.blocking.open_dbus_connection", return_value=_FakeConn()):
            self.assertEqual(
                _query_upower_battery("Xbox Wireless Controller", "045e:0b13"),
                (77, False),
            )
            fake_props[fake_devices[2]]["State"] = ("u", 1)
            fake_props[fake_devices[2]]["Percentage"] = ("d", 82.0)
            self.assertEqual(
                _query_upower_battery("Xbox Wireless Controller", "045e:0b13"),
                (82, True),
            )

        assets = ensure_battery_sound_assets()
        for key in ("charging", "unplugged", "full", "low"):
            self.assertIn(key, assets)
            self.assertTrue(assets[key].exists())
            self.assertGreater(assets[key].stat().st_size, 100)

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                win = MainWindow(start_reader=False, enable_tray=False)
                events: list[str] = []
                with (
                    patch("antidrift.main_window.play_battery_charging_chime", side_effect=lambda: events.append("charging")),
                    patch("antidrift.main_window.play_battery_unplugged_chime", side_effect=lambda: events.append("unplugged")),
                    patch("antidrift.main_window.play_battery_full_chime", side_effect=lambda: events.append("full")),
                    patch("antidrift.main_window.play_battery_low_chime", side_effect=lambda: events.append("low")),
                ):
                    def feed(lvl: int, chg: bool) -> None:
                        win._check_battery_sounds(
                            ControllerState(
                                physical_stable_id="pad1",
                                battery_level=lvl,
                                battery_charging=chg,
                            )
                        )

                    feed(60, False)
                    self.assertEqual(events, [])
                    feed(18, False)
                    feed(15, False)  # should not spam low alert twice
                    feed(15, True)   # plugged in
                    feed(100, True)  # reached 100%
                    feed(100, True)  # should not spam full alert twice
                    feed(100, False) # unplugged
                    self.assertEqual(events, ["low", "charging", "full", "unplugged"])

                conn_events: list[str] = []
                with (
                    patch("antidrift.main_window.play_controller_connected_chime", side_effect=lambda: conn_events.append("connected")),
                    patch("antidrift.main_window.play_controller_disconnected_chime", side_effect=lambda: conn_events.append("disconnected")),
                ):
                    win._check_connection_sounds(ControllerState(mode="direct"))
                    win._check_connection_sounds(ControllerState(mode="disconnected"))
                    win._check_connection_sounds(ControllerState(mode="disconnected"))
                    win._check_connection_sounds(ControllerState(mode="virtual"))
                    self.assertEqual(conn_events, ["disconnected", "connected"])

                from antidrift.clips.sound_fx import (
                    SOUND_PROFILES,
                    ensure_profile_sound_assets,
                    get_sound_profile,
                )
                from antidrift.profiles import load_profile_store

                profile_ids = [pid for pid, _ in SOUND_PROFILES]
                for required in ("frutiger", "switch", "ps2"):
                    self.assertIn(required, profile_ids)
                    p_assets = ensure_profile_sound_assets(required)
                    self.assertEqual(
                        set(p_assets.keys()),
                        {"charging", "unplugged", "full", "low", "connected", "disconnected"},
                    )
                    for wav in p_assets.values():
                        self.assertTrue(wav.exists())
                        self.assertGreater(wav.stat().st_size, 100)

                ps2_idx = win._sound_profile_combo.findData("ps2")
                self.assertGreaterEqual(ps2_idx, 0)
                win._sound_profile_combo.setCurrentIndex(ps2_idx)
                self.assertEqual(get_sound_profile(), "ps2")
                reloaded = load_profile_store()
                self.assertEqual(reloaded.sound_profile, "ps2")

                from antidrift.main_window import UI_THEME_OPTIONS, build_app_stylesheet

                for tid, _ in UI_THEME_OPTIONS:
                    qss = build_app_stylesheet(tid)
                    self.assertIn("QMainWindow", qss)
                nord_idx = win._theme_combo.findData("nord_slate")
                self.assertGreaterEqual(nord_idx, 0)
                win._theme_combo.setCurrentIndex(nord_idx)
                reloaded2 = load_profile_store()
                self.assertEqual(reloaded2.ui_theme, "nord_slate")
                app.processEvents()
                win.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_mic_console_config_dsp_and_ui_knobs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "mic_console.json"
            from antidrift.audio.mic_backend import (
                AudioSourceInfo,
                MIC_SOURCE_NAME,
                MicBackendStatus,
                generate_pipewire_mic_conf,
            )
            from antidrift.audio.mic_config import (
                MIC_EQ_FREQS,
                MIC_PRESETS,
                MIC_VOCAL_EQ_PRESETS,
                MicConsoleConfig,
                apply_preset_to_config,
                compute_mic_dsp_params,
                compute_mic_eq_curve_db,
                compute_mic_eq_headroom_db,
                load_mic_config,
                macro_to_eq_bands,
                save_mic_config,
            )

            cfg = MicConsoleConfig(
                enabled=True,
                target_source="alsa_input.usb-MV-SILICON_V8S_20190808-00.analog-stereo",
                mic_gain_pct=250,   # clamps to 200
                treble_db=15.0,     # clamps to 12.0
                bass_db=-18.0,      # clamps to -12.0
                eq_bands=macro_to_eq_bands(-12.0, 0.0, 12.0),
                echo_pct=40,
                record_pct=120,
                monitor_pct=35,
                gate_threshold_db=-42,
                noise_reduction=True,
            ).sanitized()
            self.assertEqual(cfg.mic_gain_pct, 200)
            self.assertEqual(cfg.treble_db, 12.0)
            self.assertEqual(cfg.bass_db, -12.0)
            self.assertEqual(len(cfg.eq_bands), len(MIC_EQ_FREQS))
            self.assertLess(compute_mic_eq_headroom_db(cfg.eq_bands, True, False), 0.0)
            self.assertEqual(compute_mic_eq_headroom_db(cfg.eq_bands, True, True), 0.0)

            save_mic_config(cfg, cfg_path)
            loaded = load_mic_config(cfg_path)
            self.assertEqual(loaded.mic_gain_pct, 200)
            self.assertEqual(loaded.treble_db, 12.0)
            self.assertEqual(loaded.monitor_pct, 35)

            dsp_nr = compute_mic_dsp_params(loaded)
            self.assertEqual(dsp_nr["hp_freq"], 65.0)
            self.assertEqual(dsp_nr["rnnoise_dry_mix"], 0.0)
            self.assertEqual(dsp_nr["speex_bypass"], 1.0)
            self.assertEqual(dsp_nr["gate_bypass"], 0.0)
            self.assertGreater(dsp_nr["output_mult"], 1.5)
            self.assertGreater(dsp_nr["pre_gain_mult"], 1.0)
            self.assertLess(dsp_nr["eq_trim_mult"], 1.0)
            self.assertGreater(dsp_nr["echo_wet"], 0.0)
            self.assertGreater(dsp_nr["monitor_mult"], 0.0)

            # Manual HPF & EQ Bypass checks
            loaded.eq_hpf_hz = 110
            loaded.eq_bypass = True
            dsp_byp = compute_mic_dsp_params(loaded)
            self.assertEqual(dsp_byp["hp_freq"], 110.0)
            self.assertEqual(dsp_byp["eq_bands"], [0.0] * len(MIC_EQ_FREQS))
            self.assertEqual(dsp_byp["eq_trim_mult"], 1.0)
            loaded.eq_hpf_hz = 0
            loaded.eq_bypass = False

            # Curve evaluation reflects high-pass attenuation at 30 Hz and presence boost at 2.8 kHz
            curve = compute_mic_eq_curve_db(
                [0.0, 0.0, -4.0, 0.0, 6.0, 0.0, 0.0],
                hpf_hz=100.0,
                auto_headroom=False,
                freqs_hz=[30.0, 350.0, 2800.0],
            )
            self.assertLess(curve[0], -15.0)
            self.assertLess(curve[1], -3.0)
            self.assertGreater(curve[2], 5.0)

            # Legacy 3-band JSON without eq_bands migrates cleanly
            legacy_path = Path(td) / "legacy_mic.json"
            legacy_path.write_text(
                '{"enabled":true,"voice_mode":"Personalizado","bass_db":-2.0,"mid_db":-4.0,"treble_db":6.0}',
                encoding="utf-8",
            )
            migrated = load_mic_config(legacy_path)
            self.assertGreater(migrated.eq_bands[6], 4.0)
            self.assertLess(migrated.eq_bands[3], -2.0)

            loaded.nr_mode = "speex"
            loaded.speex_level_db = -35
            dsp_sp = compute_mic_dsp_params(loaded)
            self.assertEqual(dsp_sp["rnnoise_dry_mix"], 1.0)
            self.assertEqual(dsp_sp["speex_bypass"], 0.0)
            self.assertEqual(dsp_sp["speex_suppress_db"], -35.0)
            loaded.nr_mode = "rnnoise"

            loaded.noise_reduction = False
            loaded.gate_enabled = False
            dsp_raw = compute_mic_dsp_params(loaded)
            self.assertEqual(dsp_raw["hp_freq"], 25.0)
            self.assertEqual(dsp_raw["rnnoise_dry_mix"], 1.0)
            self.assertEqual(dsp_raw["speex_bypass"], 1.0)
            self.assertEqual(dsp_raw["obs_gate_bypass"], 1.0)
            self.assertEqual(dsp_raw["gate_bypass"], 1.0)
            loaded.gate_enabled = True

            loaded.muted = True
            self.assertEqual(compute_mic_dsp_params(loaded)["output_mult"], 0.0)
            loaded.muted = False
            loaded.noise_reduction = True

            # Test V8S modes
            for mode in ("Primal Sound", "Pro", "Pop", "Karaoke", "EMC"):
                self.assertIn(mode, MIC_PRESETS)
                apply_preset_to_config(loaded, mode)
                self.assertEqual(loaded.voice_mode, mode)

            conf_nr = generate_pipewire_mic_conf(
                loaded, target_source="alsa_input.usb-MV-SILICON_V8S_20190808-00.analog-stereo"
            )
            self.assertIn(MIC_SOURCE_NAME, conf_nr)
            self.assertIn("mic_rnnoise", conf_nr)
            self.assertIn("mic_speex", conf_nr)
            self.assertIn("mic_obs_gate", conf_nr)
            self.assertIn("mic_pre", conf_nr)
            self.assertIn("mic_eq_trim", conf_nr)
            self.assertIn("mic_eq_0", conf_nr)
            self.assertIn('"Freq" = 2800.0', conf_nr)
            self.assertIn("mic_eq_6", conf_nr)
            self.assertIn("mic_echo_dly", conf_nr)
            self.assertIn("mic_echo_mix", conf_nr)
            if "mic_comp" in conf_nr:
                self.assertLess(conf_nr.index("mic_comp"), conf_nr.index("mic_eq_trim"))
                self.assertLess(conf_nr.index("mic_eq_trim"), conf_nr.index("mic_eq_0"))
                self.assertLess(conf_nr.index("mic_eq_6"), conf_nr.index("mic_echo_in"))
            self.assertIn("antidrift_mic_monitor_out", conf_nr)

            loaded.noise_reduction = False
            loaded.monitor_pct = 0
            conf_direct = generate_pipewire_mic_conf(loaded, target_source="usb-mic")
            self.assertNotIn("libpipewire-module-echo-cancel", conf_direct)
            self.assertNotIn("antidrift_mic_monitor_out", conf_direct)

            # Verify "(null)" pactl descriptions fall back cleanly to device.description & skip internal capture nodes
            from unittest.mock import patch
            from antidrift.audio import mic_backend

            mock_sources_json = (
                '[{"name":"alsa_input.usb-MV-SILICON_V8S_20190808-00.analog-stereo",'
                '"description":"(null)","properties":{"device.description":"Speedio"}},'
                '{"name":"alsa_output.pci.monitor","description":"(null)","properties":{"device.description":"Monitor"}},'
                '{"name":"antidrift_mic_source","description":"Anti-Drift V8S Mic","properties":{}}]'
            )
            mock_outputs_json = (
                '[{"index":11,"properties":{"node.name":"antidrift_mic_raw_cap"}},'
                '{"index":12,"properties":{"node.name":"antidrift_mic_cap"}},'
                '{"index":15,"properties":{"node.name":"webrtc-discord","media.name":"RecordStream"}}]'
            )
            moved: list[tuple[str, str]] = []

            def fake_run(cmd, timeout=4.0):
                if cmd == ["pactl", "get-default-source"]:
                    return 0, "antidrift_mic_source", ""
                if cmd == ["pactl", "-f", "json", "list", "sources"]:
                    return 0, mock_sources_json, ""
                if cmd == ["pactl", "-f", "json", "list", "source-outputs"]:
                    return 0, mock_outputs_json, ""
                if len(cmd) == 4 and cmd[:2] == ["pactl", "move-source-output"]:
                    moved.append((cmd[2], cmd[3]))
                    return 0, "", ""
                return 0, "", ""

            with patch("antidrift.audio.mic_backend._run", side_effect=fake_run):
                phys = mic_backend.list_physical_sources()
                self.assertEqual(len(phys), 1)
                self.assertEqual(phys[0].description, "Speedio")
                mic_backend.move_all_source_outputs_to(MIC_SOURCE_NAME)
                self.assertEqual(moved, [("15", MIC_SOURCE_NAME)])

            # GUI widget + EqTabWidget sub-tab integration + RotaryKnobWidget test
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from PySide6.QtCore import QEvent, QPointF, Qt
            from PySide6.QtGui import QMouseEvent
            from PySide6.QtWidgets import QApplication
            from antidrift.audio.eq_tab import EqTabWidget

            app = QApplication.instance() or QApplication([])
            fake_sources = [
                AudioSourceInfo(
                    name="alsa_input.usb-MV-SILICON_V8S_20190808-00.analog-stereo",
                    description="V8S Sound Card",
                    is_default=True,
                )
            ]
            with (
                patch("antidrift.audio.mic_tab.load_mic_config", return_value=MicConsoleConfig()),
                patch("antidrift.audio.mic_tab.save_mic_config"),
                patch("antidrift.audio.mic_tab.list_physical_sources", return_value=fake_sources),
                patch(
                    "antidrift.audio.mic_tab.start_or_update_mic",
                    return_value=MicBackendStatus(True, "pipewire", MIC_SOURCE_NAME, "usb", "OK"),
                ),
                patch("antidrift.audio.eq_tab.load_eq_config") as mock_eq_load,
                patch("antidrift.audio.eq_tab.save_eq_config"),
            ):
                from antidrift.audio.eq_config import EqualizerConfig

                mock_eq_load.return_value = EqualizerConfig()
                eq_tab = EqTabWidget(start_background=False)
                eq_tab.resize(900, 700)
                self.assertEqual(eq_tab._sub_stack.currentIndex(), 0)
                eq_tab._subtab_mic_btn.click()
                self.assertEqual(eq_tab._sub_stack.currentIndex(), 1)
                self.assertTrue(eq_tab._subtab_mic_btn.isChecked())

                mic_ui = eq_tab._mic_tab
                mic_ui._mode_buttons["Karaoke"].click()
                self.assertEqual(mic_ui._config.voice_mode, "Karaoke")
                self.assertEqual(mic_ui._knob_echo.value(), 52)
                self.assertEqual(
                    mic_ui._config.eq_bands,
                    MIC_PRESETS["Karaoke"]["eq_bands"],
                )

                # Test 7-band Vocal EQ preset & slider -> macro knob sync
                mic_ui._vocal_eq_preset_btns["Discord Nítido"].click()
                self.assertEqual(
                    mic_ui._config.eq_bands,
                    MIC_VOCAL_EQ_PRESETS["Discord Nítido"]["bands"],
                )
                self.assertEqual(
                    mic_ui._config.eq_hpf_hz,
                    MIC_VOCAL_EQ_PRESETS["Discord Nítido"]["hpf_hz"],
                )
                mic_ui._eq_band_sliders[4].setValue(12)  # +6.0 dB at 2.8 kHz presence
                self.assertAlmostEqual(mic_ui._config.eq_bands[4], 6.0, places=1)
                mic_ui._eq_bypass_btn.click()
                self.assertTrue(mic_ui._config.eq_bypass)
                mic_ui._eq_bypass_btn.click()
                self.assertFalse(mic_ui._config.eq_bypass)

                # Test rotary knob adjustment & double-click reset (updates 7-band EQ too)
                mic_ui._knob_bass.setValue(65)  # +6.5 dB
                self.assertAlmostEqual(mic_ui._config.bass_db, 6.5, places=1)
                self.assertAlmostEqual(mic_ui._config.eq_bands[1], 6.5, places=1)
                dbl = QMouseEvent(
                    QEvent.Type.MouseButtonDblClick,
                    QPointF(20.0, 20.0),
                    QPointF(20.0, 20.0),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
                mic_ui._knob_bass.mouseDoubleClickEvent(dbl)
                self.assertEqual(mic_ui._knob_bass.value(), 0)

                # Test circular clockwise rotary drag (up+right then down+right around the right side)
                knob = mic_ui._knob_mic
                knob.setValue(100)
                cx, cy = knob._dial_center()
                pts = [
                    QPointF(cx, cy - 30.0),          # 12 o'clock
                    QPointF(cx + 21.0, cy - 21.0),   # 1:30 (up-right)
                    QPointF(cx + 30.0, cy),          # 3 o'clock
                    QPointF(cx + 21.0, cy + 21.0),   # 4:30 (down-right clockwise!)
                ]
                knob.mousePressEvent(
                    QMouseEvent(
                        QEvent.Type.MouseButtonPress,
                        pts[0],
                        pts[0],
                        Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                    )
                )
                vals: list[int] = []
                for pt in pts[1:]:
                    knob.mouseMoveEvent(
                        QMouseEvent(
                            QEvent.Type.MouseMove,
                            pt,
                            pt,
                            Qt.MouseButton.NoButton,
                            Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier,
                        )
                    )
                    vals.append(knob.value())
                knob.mouseReleaseEvent(
                    QMouseEvent(
                        QEvent.Type.MouseButtonRelease,
                        pts[-1],
                        pts[-1],
                        Qt.MouseButton.LeftButton,
                        Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier,
                    )
                )
                # Every step clockwise (including down-right on the right side) must increase!
                self.assertGreater(vals[0], 100)
                self.assertGreater(vals[1], vals[0])
                self.assertGreater(vals[2], vals[1])

                # Switch between OBS Advanced (RNNoise) and OBS Normal (Speex)
                self.assertEqual(mic_ui._obs_nr_stack.currentIndex(), 0)
                mic_ui._nr_speex_btn.click()
                self.assertEqual(mic_ui._config.nr_mode, "speex")
                self.assertEqual(mic_ui._obs_nr_stack.currentIndex(), 1)
                mic_ui._knob_speex.setValue(-42)
                self.assertEqual(mic_ui._config.speex_level_db, -42)
                mic_ui._nr_rnnoise_btn.click()
                self.assertEqual(mic_ui._config.nr_mode, "rnnoise")
                self.assertEqual(mic_ui._obs_nr_stack.currentIndex(), 0)

                # Test dedicated Puerta Antirruidos (OBS Hysteresis Noise Gate) knobs & toggle
                mic_ui._knob_gate_open.setValue(-24)
                mic_ui._knob_gate_close.setValue(-10)  # must clamp <= open - 2 (-26)
                self.assertEqual(mic_ui._config.gate_open_db, -24)
                self.assertEqual(mic_ui._config.gate_close_db, -26)
                mic_ui._knob_gate_attack.setValue(15)
                mic_ui._knob_gate_hold.setValue(250)
                mic_ui._knob_gate_release.setValue(120)
                self.assertEqual(mic_ui._config.gate_attack_ms, 15)
                self.assertEqual(mic_ui._config.gate_hold_ms, 250)
                self.assertEqual(mic_ui._config.gate_release_ms, 120)

                mic_ui._gate_btn.setChecked(False)
                self.assertFalse(mic_ui._config.gate_enabled)
                self.assertFalse(mic_ui._knob_gate_open.isEnabled())

                # Toggle noise reduction & mute
                mic_ui._nr_btn.setChecked(False)
                self.assertFalse(mic_ui._config.noise_reduction)
                self.assertFalse(mic_ui._obs_nr_stack.isEnabled())
                mic_ui._mute_btn.setChecked(True)
                self.assertTrue(mic_ui._config.muted)

                eq_tab.grab()  # exercises paintEvent on knobs & meter cleanly
                eq_tab.shutdown()
                app.processEvents()

    def test_clips_daemon_ipc_and_headless_isolation(self) -> None:
        """Verify ClipsDaemon IPC protocol and zero PySide6 imports in pure-Python cores."""
        import socket
        import subprocess
        import sys
        import time
        from unittest import mock
        from antidrift.clips.clips_config import ClipsConfig, save_clips_config
        from antidrift.clips.daemon import ClipsDaemon
        from antidrift.clips.daemon_client import (
            is_clips_daemon_reachable,
            query_daemon_state,
            send_daemon_command,
        )

        # 1. Fresh interpreter check: core daemon modules must never import PySide6
        chk = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys; "
                    "import antidrift.clips.daemon; "
                    "import antidrift.clips.daemon_client; "
                    "assert 'PySide6' not in sys.modules, 'PySide6 leaked into daemon!'"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        self.assertEqual(chk.returncode, 0, msg=chk.stderr or chk.stdout)

        # 2. Isolated daemon IPC + external trigger socket compatibility
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            cfg_path = t / "clips.json"
            sock_path = t / "daemon.sock"
            trig_path = t / "trigger.sock"
            save_clips_config(ClipsConfig(buffer_enabled=False, voice_enabled=False), cfg_path)

            daemon = ClipsDaemon(
                config_path=cfg_path,
                socket_path=sock_path,
                trigger_socket_path=trig_path,
                gui_socket_path=t / "gui.sock",
                enable_notifier=False,
            )
            with (
                mock.patch("antidrift.clips.hotkey_core.HeadlessHotkeyRunner._readable_keyboards", return_value=[]),
                mock.patch("antidrift.clips.hotkey_core.HeadlessHotkeyRunner._run_kde_globalaccel_loop", return_value=False),
                mock.patch("antidrift.clips.hotkey_core.HeadlessHotkeyRunner._run_x11_loop", return_value=False),
            ):
                daemon.start()
                try:
                    self.assertTrue(is_clips_daemon_reachable(socket_path=sock_path))
                    st = query_daemon_state(socket_path=sock_path)
                    self.assertIsNotNone(st)
                    assert st is not None
                    self.assertEqual(st["rec_state"], "stopped")
                    self.assertFalse(st["buffer_running"])

                    r1 = send_daemon_command("reload_config", socket_path=sock_path)
                    self.assertEqual(r1, {"ok": True})
                    r2 = send_daemon_command("set_pad_capture", socket_path=sock_path, capturing=True)
                    self.assertEqual(r2, {"ok": True})

                    # Exercise legacy plain-text CLI socket trigger (antidrift-save-clip)
                    deadline = time.monotonic() + 2.0
                    while not trig_path.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(trig_path.exists())
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cs:
                        cs.settimeout(1.5)
                        cs.connect(str(trig_path))
                        cs.sendall(b"save 15\n")
                        self.assertEqual(cs.recv(64), b"ok\n")

                    st2 = query_daemon_state(socket_path=sock_path)
                    self.assertIsNotNone(st2)
                    assert st2 is not None
                    self.assertGreaterEqual(st2["error_seq"], 1)
                finally:
                    daemon.stop()

    def test_clips_service_unit_and_multi_service_ui(self) -> None:
        """Verify antidrift-clips.service unit writer and 4-service UI dashboard."""
        from PySide6.QtWidgets import QApplication
        from antidrift.main_window import MainWindow
        from antidrift.service_ctrl import (
            CLIPS_SERVICE_NAME,
            EQ_SERVICE_NAME,
            MIC_SERVICE_NAME,
            SERVICE_NAME,
            STUDIO_SERVICES,
            ensure_clips_systemd_unit,
        )

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            unit_path = ensure_clips_systemd_unit(
                project_root=Path("/opt/fake-antidrift"),
                unit_dir=t,
                python_bin=Path("/opt/fake-antidrift/.venv/bin/python"),
                daemon_reload=False,
                enable=False,
            )
            self.assertEqual(unit_path.name, CLIPS_SERVICE_NAME)
            unit_txt = unit_path.read_text(encoding="utf-8")
            self.assertIn("WorkingDirectory=/opt/fake-antidrift", unit_txt)
            self.assertIn("-m antidrift.clips.daemon", unit_txt)

            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                _app = QApplication.instance() or QApplication([])
                win = MainWindow(start_reader=False, enable_tray=False)
                self.assertEqual(
                    set(win._svc_status_labels.keys()),
                    {SERVICE_NAME, EQ_SERVICE_NAME, MIC_SERVICE_NAME, CLIPS_SERVICE_NAME},
                )
                self.assertEqual(win._log_svc_combo.count(), len(STUDIO_SERVICES))
                self.assertFalse(win._clips_tab._remote_mode)
                # Ensure GUI close leaves clips shutdown cleanly
                win.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_controller_3d_widget_and_custom_colors(self) -> None:
        """Verify QtQuick3D Xbox Series visualizer, animations, custom colors & 2D/3D toggle."""
        from PySide6.QtQuickWidgets import QQuickWidget
        from PySide6.QtWidgets import QApplication
        from antidrift.evdev_reader import ControllerState
        from antidrift.main_window import MainWindow
        from antidrift.profiles import load_profile_store
        from antidrift.widgets.controller_3d_widget import (
            CONTROLLER_3D_PRESETS,
            CONTROLLER_3D_ZONES,
            Controller3DWidget,
            ControllerColorsDialog,
            merge_3d_palette,
        )

        Controller3DWidget.ensure_graphics_api()
        _app = QApplication.instance() or QApplication([])

        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            try:
                win = MainWindow(start_reader=False, enable_tray=False)
                # Default starts in 2D without forcing QtQuick3D creation
                self.assertEqual(win._ctrl_view_stack.currentWidget(), win._controller_widget)
                self.assertIsNone(win._controller_3d_widget)

                # Switch to 3D Gunsmith mode via header pill: expands across full Arreglar Drift
                win._view_3d_btn.click()
                w3d = win._controller_3d_widget
                gs = win._gunsmith_stage
                self.assertIsNotNone(w3d)
                self.assertIsNotNone(gs)
                assert w3d is not None and gs is not None
                self.assertEqual(win._drift_root_stack.currentWidget(), gs)
                self.assertFalse(win._left_drawer._target_visible)
                self.assertEqual(w3d.parentWidget(), gs)
                self.assertEqual(w3d._quick.status(), QQuickWidget.Status.Ready, w3d._quick.errors())
                self.assertEqual(win._view_mode_combo.currentData(), "3d")
                self.assertTrue(bool(w3d._quick.rootObject().property("gunsmithMode")))

                # Drive live ControllerState into 3D QML scene & Gunsmith HUD
                st = ControllerState(
                    mode="direct",
                    raw_lx=24000,
                    raw_ly=-16000,
                    raw_rx=-18000,
                    raw_ry=12000,
                    raw_lt=700,
                    raw_rt=950,
                    hat_x=1,
                    hat_y=-1,
                    buttons={
                        "A": True,
                        "B": True,
                        "LB": True,
                        "GUIDE": True,
                    },
                    extra_buttons={167: True},
                )
                win._on_controller_state(st)
                root = w3d._quick.rootObject()
                self.assertIsNotNone(root)
                self.assertTrue(bool(root.property("btnA")))
                self.assertTrue(bool(root.property("btnB")))
                self.assertTrue(bool(root.property("btnLB")))
                self.assertTrue(bool(root.property("btnGuide")))
                self.assertTrue(bool(root.property("btnShare")))
                self.assertTrue(bool(root.property("dpadUp")))
                self.assertTrue(bool(root.property("dpadRight")))
                self.assertGreater(float(root.property("lx")), 0.5)
                self.assertLess(float(root.property("ly")), -0.3)
                self.assertGreater(float(root.property("rt")), 0.8)

                # Verify smooth 1..100% physical trigger animation even when hair_trigger=True
                w3d.set_config_preview(AntiDriftConfig(hair_trigger=True, lt_max=0.62))
                w3d.set_controller_state(
                    ControllerState(
                        mode="virtual",
                        physical_path="/dev/input/event99",
                        raw_lt=100,
                        lt=1023,
                        raw_rt=512,
                        rt=1023,
                    )
                )
                self.assertAlmostEqual(float(root.property("lt")), 100.0 / 1023.0, places=3)
                self.assertAlmostEqual(float(root.property("rt")), 512.0 / 1023.0, places=3)

                # Switch 3D families cleanly (PlayStation DualSense & Switch Joy-Con pair)
                win._set_preview_family("playstation")
                self.assertEqual(w3d.active_family(), "playstation")
                self.assertEqual(str(root.property("controllerFamily")), "playstation")
                win._set_preview_family("joycon")
                self.assertEqual(w3d.active_family(), "joycon")
                self.assertEqual(str(root.property("controllerFamily")), "joycon")
                win._set_preview_family(None)

                # Test camera presets & full component color customization + persistence
                for preset_cam in ("triggers", "rear", "iso", "front"):
                    w3d.set_camera_preset(preset_cam)

                dlg = ControllerColorsDialog(w3d._palette, win)
                self.assertEqual(set(dlg._swatch_btns.keys()), {k for k, _ in CONTROLLER_3D_ZONES})
                dlg._apply_preset("Shock Blue")
                custom = merge_3d_palette(dlg.palette)
                custom["battery_cover"] = "#10B981"
                w3d.set_palette(custom, emit_signal=True)

                reloaded = load_profile_store()
                self.assertEqual(reloaded.controller_view_mode, "3d")
                self.assertEqual(reloaded.controller_3d_colors["shell_front"], CONTROLLER_3D_PRESETS["Shock Blue"]["shell_front"])
                self.assertEqual(reloaded.controller_3d_colors["battery_cover"], "#10B981")

                # Verify Gunsmith attachment slots & bidirectional calibration config sync
                gs.select_slot("stick_l")
                self.assertEqual(gs._selected_slot, "stick_l")
                self.assertEqual(str(root.property("selectedSlot")), "stick_l")
                gs._stick_ui["L"]["dz_s"].setValue(18)
                self.assertAlmostEqual(win._config.dz_l, 0.18, places=2)
                self.assertEqual(win._ls_controls.dz_slider.value(), 18)
                self.assertAlmostEqual(float(root.property("dzL")), 0.18, places=2)
                gs._stick_ui["L"]["plot"].center_changed.emit(1200, -900)
                self.assertEqual(win._config.center_lx, 1200)
                self.assertEqual(win._config.center_ly, -900)

                gs.select_slot("trigger_r")
                self.assertEqual(gs._selected_slot, "trigger_r")
                gs._trig_ui["RT"]["max_s"].setValue(72)
                self.assertAlmostEqual(win._config.rt_max, 0.72, places=2)

                # Verify 3D Edge Test Hologram sweep & Anti-Slowturn apply
                gs.set_edge_test_active(True)
                self.assertTrue(bool(root.property("edgeTestActive")))
                for step in range(36):
                    ang = (step / 36.0) * (2.0 * math.pi)
                    win._on_controller_state(
                        ControllerState(
                            mode="passthrough",
                            controller_family="xbox",
                            raw_lx=round(math.cos(ang) * 0.86 * 32767),
                            raw_ly=round(math.sin(ang) * 0.86 * 32767),
                            raw_rx=round(math.cos(ang) * 0.99 * 32767),
                            raw_ry=round(math.sin(ang) * 0.99 * 32767),
                        )
                    )
                gs._apply_edge_test_comp()
                self.assertFalse(bool(root.property("edgeTestActive")))
                self.assertGreaterEqual(win._config.outer_comp_l, 0.10)

                # Switch back to 2D cleanly via Settings combo -> restores classic drawer
                win._view_mode_combo.setCurrentIndex(0)
                self.assertEqual(win._drift_root_stack.currentWidget(), win._classic_drift_widget)
                self.assertTrue(win._left_drawer._target_visible)
                self.assertEqual(win._ctrl_view_stack.currentWidget(), win._controller_widget)
                self.assertFalse(win._view_3d_btn.isChecked())
                self.assertEqual(load_profile_store().controller_view_mode, "2d")

                # Persist manual 3D model preference across MainWindow restarts
                win._apply_controller_view_mode("3d", persist=True)
                win._set_preview_family("xbox")
                self.assertEqual(load_profile_store().controller_family_override, "xbox")
                win.close()

                win2 = MainWindow(start_reader=False, enable_tray=False)
                self.assertEqual(win2._family_override, "xbox")
                self.assertEqual(win2._family_btn.text(), "Xbox ▾")
                self.assertEqual(win2._profile_store.controller_view_mode, "3d")
                self.assertIsNotNone(win2._controller_3d_widget)
                self.assertEqual(win2._controller_3d_widget.active_family(), "xbox")
                self.assertIsNotNone(win2._gunsmith_stage)
                self.assertEqual(win2._gunsmith_stage._family_btn.text(), "Xbox ▾")
                win2.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_cachyos_gsr_and_stale_venv_recovery(self) -> None:
        from unittest import mock
        from antidrift import deps

        cachy = deps.DistroInfo("cachyos", "CachyOS", "pacman")
        with (
            mock.patch("antidrift.deps._has_gsr", return_value=False),
            mock.patch("antidrift.deps._pkg_available_pacman", return_value=True),
            mock.patch("antidrift.deps.shutil.which", side_effect=lambda cmd: "/usr/bin/pacman" if cmd == "pacman" else "/bin/ok" if cmd != "flatpak" else None),
            mock.patch("antidrift.deps.detect_distro", return_value=cachy),
            mock.patch("antidrift.deps._check_system_pkgs", return_value=[]),
            mock.patch("antidrift.deps._has_speexdsp", return_value=True),
            mock.patch("antidrift.deps._has_vosk_model", return_value=True),
        ):
            opts = {o.id: o for o in deps.check_optional_dependencies(cachy)}
            self.assertEqual(opts["gsr"].packages, ["gpu-screen-recorder"])
            self.assertEqual(
                opts["gsr"].install_cmd,
                ["pacman", "-S", "--needed", "--noconfirm", "gpu-screen-recorder"],
            )
            rep = deps.check_dependencies()
            self.assertNotIn("flatpak", rep.missing_system_cmds)

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            stale_venv = proj / ".venv"
            (stale_venv / "bin").mkdir(parents=True)
            stale_marker = stale_venv / "stale_marker"
            stale_marker.write_text("old", encoding="utf-8")

            fake_rep = deps.DependencyReport(
                distro=cachy,
                missing_python_pkgs=["PySide6"],
            )
            ok_rep = deps.DependencyReport(distro=cachy)
            run_calls: list[list[str]] = []

            def fake_run(cmd, **_kw):
                run_calls.append(list(cmd))
                if "-m" in cmd and "venv" in cmd:
                    (stale_venv / "bin").mkdir(parents=True, exist_ok=True)
                    (stale_venv / "bin" / "pip").write_text("#!/bin/sh\n", encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with (
                mock.patch("antidrift.deps.PROJECT_DIR", proj),
                mock.patch("antidrift.deps.check_dependencies", side_effect=[fake_rep, ok_rep]),
                mock.patch("antidrift.deps._is_venv_healthy", return_value=False),
                mock.patch("antidrift.deps.subprocess.run", side_effect=fake_run),
            ):
                ok, _msg = deps.install_missing_dependencies()
            self.assertTrue(ok)
            self.assertFalse(stale_marker.exists())
            self.assertTrue(any("-m" in c and "venv" in c for c in run_calls))

    def test_ensure_antidrift_unit_and_profile_update_applies_config(self) -> None:
        from unittest import mock
        from PySide6.QtWidgets import QApplication
        from antidrift.config import load_config
        from antidrift.main_window import MainWindow
        from antidrift.service_ctrl import ensure_antidrift_systemd_unit

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unit_dir = tmp_path / "systemd"
            daemon_bin = tmp_path / "xbox-antidrift"
            daemon_bin.write_text("", encoding="utf-8")
            unit_path = ensure_antidrift_systemd_unit(
                daemon_bin=daemon_bin,
                unit_dir=unit_dir,
                daemon_reload=False,
                enable=False,
            )
            txt = unit_path.read_text(encoding="utf-8")
            self.assertIn(f"ExecStart={daemon_bin}", txt)

            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = str(tmp_path / "cfg")
            try:
                app = QApplication.instance() or QApplication([])
                win = MainWindow(start_reader=False, enable_tray=False)
                win._config.dz_l = 0.27
                with mock.patch("antidrift.main_window.run_service_action", return_value=(True, "ok")):
                    win._on_update_current_profile()
                saved = load_config()
                self.assertAlmostEqual(saved.dz_l, 0.27, places=2)
                win.close()
                app.processEvents()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_clips_daemon_boot_env_wait_and_unit_ordering(self) -> None:
        import threading
        from unittest import mock
        from antidrift.clips import daemon as clips_daemon
        from antidrift.service_ctrl import build_clips_service_unit

        unit_txt = build_clips_service_unit(project_root=Path("/opt/antidrift"))
        self.assertIn("plasma-workspace.target", unit_txt)
        self.assertIn("wireplumber.service", unit_txt)
        self.assertIn("Environment=PATH=%h/.local/bin", unit_txt)

        fake_env = {
            "DISPLAY": "",
            "WAYLAND_DISPLAY": "",
            "XDG_SESSION_TYPE": "",
            "XDG_CURRENT_DESKTOP": "",
            "PATH": "/usr/bin",
        }
        calls = {"n": 0}

        def fake_run(cmd, **_kw):
            calls["n"] += 1
            if calls["n"] >= 2:
                return mock.Mock(
                    returncode=0,
                    stdout="WAYLAND_DISPLAY=wayland-1\nDISPLAY=:0\nXDG_SESSION_TYPE=wayland\nXDG_CURRENT_DESKTOP=KDE\n",
                )
            return mock.Mock(returncode=0, stdout="HOME=/home/vm\n")

        stop_ev = threading.Event()
        with (
            mock.patch.dict(os.environ, fake_env, clear=True),
            mock.patch("antidrift.clips.daemon.shutil.which", return_value="/usr/bin/systemctl"),
            mock.patch("antidrift.clips.daemon.subprocess.run", side_effect=fake_run),
            mock.patch("antidrift.clips.daemon._kde_kglobalaccel_owned", return_value=True),
        ):
            clips_daemon._wait_for_graphical_session_env(stop_ev, timeout_sec=3.0)
            self.assertEqual(os.environ.get("WAYLAND_DISPLAY"), "wayland-1")
            self.assertEqual(os.environ.get("XDG_CURRENT_DESKTOP"), "KDE")


class B7rlOverlayTests(unittest.TestCase):
    def test_b7rl_config_presets_stats_ini_kwin_and_tab_ui(self) -> None:
        from unittest import mock
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from antidrift.b7rl.b7rl_backend import (
            build_b7rl_service_unit,
            check_stats_ini_status,
            configure_kde_kwin_for_overlay,
            configure_rocket_league_stats_ini,
            resolve_customizer_url,
        )
        from antidrift.b7rl.b7rl_config import (
            HUD_LAYER_META,
            HUD_PRESETS,
            B7rlOverlayPrefs,
            apply_hud_preset,
            load_hud_config,
            save_hud_config,
        )
        from antidrift.main_window import MainWindow

        cfg = apply_hud_preset("emerald-street", streamer_mode=True)
        self.assertEqual(cfg.color_mode, "custom")
        self.assertEqual(cfg.blue_override, "#059669")
        self.assertEqual(cfg.boost_style, "bar")
        self.assertTrue(cfg.streamer_mode)
        self.assertAlmostEqual(cfg.layers["boostGauge"].scale, 1.15, places=2)
        self.assertEqual(len(HUD_LAYER_META), 11)
        self.assertGreaterEqual(len(HUD_PRESETS), 4)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_file = root / "hud-config.json"
            save_hud_config(cfg, path=cfg_file)
            reloaded = load_hud_config(path=cfg_file)
            self.assertEqual(reloaded.to_b7rl_dict(), cfg.to_b7rl_dict())

            rl_cfg_dir = (
                root
                / ".local/share/Steam/steamapps/compatdata/252950/pfx/drive_c/users/steamuser/Documents/My Games/Rocket League/TAGame/Config"
            )
            rl_cfg_dir.mkdir(parents=True)
            (rl_cfg_dir / "TAStatsAPI.ini").write_text("[Other]\nFoo=1\n", encoding="utf-8")

            ok_ini, _msg, paths = configure_rocket_league_stats_ini(home=root)
            self.assertTrue(ok_ini)
            self.assertEqual(len(paths), 1)
            ini_text = (rl_cfg_dir / "TAStatsAPI.ini").read_text(encoding="utf-8")
            self.assertIn("[Other]\nFoo=1", ini_text)
            self.assertIn("Port=49123", ini_text)
            ok_chk, found_paths = check_stats_ini_status(home=root)
            self.assertTrue(ok_chk)
            self.assertEqual(len(found_paths), 1)

            kcfg = root / "kde_cfg"
            kcfg.mkdir()
            (kcfg / "kwinrc").write_text("[Effect-glass]\nWindowClasses=konsole\n", encoding="utf-8")
            ok_kw, _ = configure_kde_kwin_for_overlay(config_dir=kcfg)
            self.assertTrue(ok_kw)
            self.assertIn("b7rl-overlay", (kcfg / "kwinrc").read_text(encoding="utf-8"))
            self.assertIn("b7rl-0001-overlay-rule", (kcfg / "kwinrulesrc").read_text(encoding="utf-8"))

            unit_txt = build_b7rl_service_unit(
                binary_path=Path("/opt/bin/b7rl-overlay"),
                prefs=B7rlOverlayPrefs(scoreboard_btn="308", ui_port=49126),
            )
            self.assertIn("B7RL_SCOREBOARD_BTN=308", unit_txt)
            self.assertIn("B7RL_UI_PORT=49126", unit_txt)
            self.assertIn("ExecStart=/opt/bin/b7rl-overlay", unit_txt)

            with mock.patch(
                "antidrift.b7rl.b7rl_backend.is_b7rl_http_reachable",
                side_effect=lambda port, timeout=0.35: port == 49125,
            ):
                self.assertEqual(
                    resolve_customizer_url(49125),
                    "http://127.0.0.1:49125/personalizar",
                )

            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = str(root / "xdg")
            try:
                app = QApplication.instance() or QApplication([])
                win = MainWindow(start_reader=False, enable_tray=False)
                b7 = win._b7rl_tab
                with mock.patch(
                    "antidrift.b7rl.b7rl_tab.resolve_customizer_url",
                    return_value=None,
                ):
                    b7.refresh_status()
                    self.assertEqual(b7._stack.currentWidget(), b7._standby_page)

                with mock.patch(
                    "antidrift.b7rl.b7rl_tab.resolve_customizer_url",
                    return_value="http://127.0.0.1:49125/personalizar",
                ):
                    b7.refresh_status()
                    self.assertIn("Conectado", b7._conn_pill.text())

                win.resize(1200, 780)
                win._main_tabs.setCurrentIndex(win._b7rl_tab_idx)
                app.processEvents()
                img = QImage(QSize(1200, 780), QImage.Format_ARGB32)
                win.render(img)
                win.close()
                app.processEvents()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg


class BigPictureTests(unittest.TestCase):
    def test_game_discovery_filtering_and_prefs_roundtrip(self) -> None:
        from antidrift.bigpicture.game_library import (
            BigPicturePrefs,
            discover_games,
            load_big_picture_prefs,
            save_big_picture_prefs,
            suggest_profile_for_game,
        )
        from antidrift.profiles import default_profiles

        profiles = default_profiles()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steam_root = root / "steam"
            (steam_root / "steamapps").mkdir(parents=True)
            (steam_root / "steamapps" / "appmanifest_322170.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"322170"\n\t"name"\t\t"Geometry Dash"\n\t"installdir"\t\t"Geometry Dash"\n\t"LastPlayed"\t\t"1700000100"\n}\n',
                encoding="utf-8",
            )
            # Runtime / Proton tools must be excluded
            (steam_root / "steamapps" / "appmanifest_1070560.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"1070560"\n\t"name"\t\t"Steam Linux Runtime 1.0 (scout)"\n}\n',
                encoding="utf-8",
            )

            heroic_root = root / "heroic"
            (heroic_root / "legendaryConfig" / "legendary").mkdir(parents=True)
            (heroic_root / "legendaryConfig" / "legendary" / "installed.json").write_text(
                '{"Sugar": {"app_name": "Sugar", "title": "Rocket League", "executable": "RocketLeague.exe", "install_path": "/games/RL", "is_dlc": false}}',
                encoding="utf-8",
            )

            desktop_dir = root / "apps"
            desktop_dir.mkdir()
            (desktop_dir / "forza_custom.desktop").write_text(
                "[Desktop Entry]\nName=Forza Horizon\nExec=/opt/forza.sh\nCategories=Game;\n",
                encoding="utf-8",
            )
            (desktop_dir / "non_game.desktop").write_text(
                "[Desktop Entry]\nName=Text Editor\nExec=kate\nCategories=Utility;\n",
                encoding="utf-8",
            )

            prefs = BigPicturePrefs(
                favorites=["heroic:legendary:Sugar"],
                game_mangohud={"heroic:legendary:Sugar": True},
                glass_mode="transparent",
            )
            prefs_file = root / "games.json"
            save_big_picture_prefs(prefs, prefs_file)
            loaded = load_big_picture_prefs(prefs_file)
            self.assertEqual(loaded.glass_mode, "transparent")
            self.assertEqual(loaded.favorites, ["heroic:legendary:Sugar"])

            games = discover_games(
                profiles=profiles,
                prefs=loaded,
                steam_roots=[steam_root],
                heroic_roots=[heroic_root],
                desktop_dirs=[desktop_dir],
            )
            titles = [g.title for g in games]
            self.assertIn("Geometry Dash", titles)
            self.assertIn("Rocket League", titles)
            self.assertIn("Forza Horizon", titles)
            self.assertNotIn("Steam Linux Runtime 1.0 (scout)", titles)
            self.assertNotIn("Text Editor", titles)

            # Favorite sorted first + suggested profiles
            self.assertEqual(games[0].title, "Rocket League")
            self.assertTrue(games[0].favorite)
            self.assertTrue(games[0].mangohud)
            self.assertEqual(games[0].profile_id, "rocket_league")
            self.assertEqual(
                suggest_profile_for_game("Geometry Dash", "", profiles),
                "geometry_dash",
            )
            self.assertEqual(
                suggest_profile_for_game("Overwatch", "", profiles),
                "fps_shooters",
            )

    def test_big_picture_button_trigger_and_no_guide_auto_open(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = str(Path(tmp) / "xdg")
            try:
                app = _get_app()
                win = MainWindow(start_reader=False, enable_tray=False)
                self.assertTrue(hasattr(win, "_big_picture_btn"))
                self.assertIn("Big Picture", win._big_picture_btn.text())

                # Pressing Xbox GUIDE button while Big Picture is closed MUST NOT open it
                guide_state = ControllerState(
                    mode="virtual",
                    physical_name="Xbox Wireless Controller",
                    buttons={"GUIDE": True},
                )
                win._on_controller_state(guide_state)
                app.processEvents()
                self.assertIsNone(win._big_picture_win)

                # Clicking the Big Picture button opens the Liquid Glass Big Picture UI
                with mock.patch("antidrift.bigpicture.window.discover_games", return_value=[]):
                    win._big_picture_btn.click()
                    app.processEvents()
                    self.assertIsNotNone(win._big_picture_win)
                    bp = win._big_picture_win
                    self.assertTrue(bp.isVisible())

                    # Switch through all 5 tabs & toggle Control Center drawer
                    for idx in range(5):
                        bp._tabs.set_current_index(idx, animate=False)
                        app.processEvents()
                        self.assertEqual(bp._stack.currentIndex(), idx)

                    bp.toggle_control_center(force=True)
                    app.processEvents()
                    self.assertTrue(bp._drawer_open)
                    bp.toggle_control_center(force=False)
                    app.processEvents()

                    bp.resize(1280, 720)
                    bp._tabs.set_current_index(0, animate=False)
                    app.processEvents()
                    img = QImage(QSize(1280, 720), QImage.Format_ARGB32)
                    bp.render(img)

                    bp.close_big_picture()
                    app.processEvents()
                    self.assertFalse(bp.isVisible())

                win.close()
                app.processEvents()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg


class AttackSharkX8SETests(unittest.TestCase):
    """Tests for Attack Shark X8 SE (1d57:fa60) HID protocol and Mouse Studio UI."""

    def test_real_hardware_reports_decode_and_roundtrip(self) -> None:
        from antidrift.mouse.x8se import (
            X8SEMouseConfig,
            decode_report_04_dpi,
            decode_report_05_misc,
            decode_report_06_polling_hz,
            decode_report_08_buttons,
            encode_report_04_dpi,
            encode_report_05_misc,
            encode_report_06_polling_hz,
            encode_report_08_buttons,
        )

        # Exact hex captures read from live /dev/hidraw4 (Attack Shark X8 SE 1d57:fa60)
        raw_r06 = bytes.fromhex("06 09 01 01 fe 00 00 00 00")
        raw_r05 = bytes.fromhex("05 0f 01 00 03 a8 00 ff 00 01 04 01 af 00 00")
        raw_r04 = bytes.fromhex(
            "04 38 01 00 01 3f 00 20 12 25 38 4b bc c7 00 00 "
            "00 00 00 00 00 00 00 00 02 ff 00 00 00 ff 00 00 "
            "00 ff ff ff 00 00 ff ff ff 00 ff ff 40 00 ff ff ff 02 0f d4 00 00 00 00"
        )
        raw_r08 = bytes.fromhex(
            "08 3b 01 02 00 00 03 00 00 04 00 00 0d 00 00 05 00 00 06 00 00 3c 00 00 "
            "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
            "0a 00 00 09 00 00 00 70"
        )

        cfg = decode_report_04_dpi(raw_r04)
        cfg = decode_report_05_misc(raw_r05, cfg)
        cfg.polling_rate_hz = decode_report_06_polling_hz(raw_r06)
        cfg.buttons = decode_report_08_buttons(raw_r08)

        self.assertEqual(cfg.polling_rate_hz, 1000)
        self.assertEqual(cfg.dpi_stages[:6], [800, 1600, 2400, 3200, 8000, 25000])
        self.assertEqual(cfg.dpi_enabled, [True, True, True, True, True, True, False, False])
        self.assertEqual(cfg.active_dpi_stage, 2)
        self.assertFalse(cfg.angle_snap)
        self.assertTrue(cfg.ripple_control)
        self.assertEqual(cfg.debounce_ms, 8)
        self.assertEqual(cfg.sleep_minutes, 10)
        self.assertEqual(cfg.light_mode, 0)
        self.assertEqual(cfg.light_color, (0, 255, 0))
        self.assertEqual(len(cfg.buttons), 18)
        self.assertEqual(cfg.buttons[6], (0x3C, 0, 0))
        self.assertEqual(cfg.buttons[16], (0x0A, 0, 0))
        self.assertEqual(cfg.buttons[17], (0x09, 0, 0))

        # Re-encoding produces valid checksummed reports matching hardware byte-for-byte
        self.assertEqual(encode_report_06_polling_hz(cfg.polling_rate_hz), raw_r06)
        self.assertEqual(encode_report_05_misc(cfg), raw_r05)
        self.assertEqual(encode_report_08_buttons(cfg.buttons), raw_r08)
        re_04 = encode_report_04_dpi(cfg)
        self.assertEqual(len(re_04), 56)
        cfg2 = decode_report_04_dpi(re_04)
        self.assertEqual(cfg2.dpi_stages[:6], [800, 1600, 2400, 3200, 8000, 25000])

        # Stale / mismatched report ID or bad checksum is rejected cleanly
        with self.assertRaises(ValueError):
            decode_report_04_dpi(bytes([0xA0] + [0] * 55))
        bad_05 = bytearray(raw_r05)
        bad_05[12] ^= 0xFF
        with self.assertRaises(ValueError):
            decode_report_05_misc(bytes(bad_05))

    def test_dpi_conversion_and_input_events_and_config_io(self) -> None:
        from antidrift.mouse.x8se import (
            X8SEMouseConfig,
            dpi_from_raw,
            dpi_to_raw,
            load_x8se_config,
            parse_input_event,
            save_x8se_config,
        )

        for target_dpi in (50, 400, 800, 1600, 2400, 3200, 6400, 8000, 10000, 12000, 16000, 25000):
            rb, hb, gt = dpi_to_raw(target_dpi)
            decoded = dpi_from_raw(rb, hb, gt)
            self.assertAlmostEqual(decoded, target_dpi, delta=250)

        ev3 = parse_input_event(bytes.fromhex("03 02 50 00 06"))
        self.assertIsNotNone(ev3)
        self.assertEqual(ev3.kind, "battery")
        self.assertEqual(ev3.value, 80)
        self.assertEqual(ev3.ack_report_id, 0x06)

        ev7 = parse_input_event(bytes.fromhex("07 10 04"))
        self.assertIsNotNone(ev7)
        self.assertEqual(ev7.kind, "dpi_stage")
        self.assertEqual(ev7.value, 4)

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "x8se.json"
            cfg = X8SEMouseConfig(polling_rate_hz=500, debounce_ms=4, sleep_minutes=15, angle_snap=True)
            cfg.dpi_stages[0] = 1200
            save_x8se_config(cfg, cfg_path)
            loaded = load_x8se_config(cfg_path)
            self.assertEqual(loaded.polling_rate_hz, 500)
            self.assertEqual(loaded.debounce_ms, 4)
            self.assertEqual(loaded.sleep_minutes, 15)
            self.assertTrue(loaded.angle_snap)
            self.assertEqual(loaded.dpi_stages[0], 1200)

    def test_sysfs_discovery_prefers_feature_interface(self) -> None:
        from antidrift.mouse.x8se import find_x8se_hidraw_devices

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Non-feature interface (hidraw2)
            h2 = root / "hidraw2" / "device"
            h2.mkdir(parents=True)
            (h2 / "uevent").write_text("HID_ID=0003:00001D57:0000FA60\nHID_NAME=X8SE\n", encoding="utf-8")
            (h2 / "report_descriptor").write_bytes(b"\x05\x01\x09\x06\xa1\x01\xc0")

            # Vendor Feature interface (hidraw4, advertises Feature 0xB1 and Report ID 0xA0/0x04)
            h4 = root / "hidraw4" / "device"
            h4.mkdir(parents=True)
            (h4 / "uevent").write_text("HID_ID=0003:00001D57:0000FA60\nHID_NAME=X8SE\n", encoding="utf-8")
            (h4 / "report_descriptor").write_bytes(b"\x06\x00\xff\x85\x04\xb1\x02\x85\xa0\xb1\x02")

            devs = find_x8se_hidraw_devices(sysfs_root=root)
            self.assertEqual(len(devs), 2)
            self.assertEqual(devs[0].hidraw_path, "/dev/hidraw4")
            self.assertTrue(devs[0].is_feature_interface)

    def test_mouse_tab_integrated_in_main_window(self) -> None:
        from PySide6.QtWidgets import QApplication
        from antidrift.main_window import MainWindow
        from antidrift.mouse.registry import MouseCompatibilityScan, UnsupportedMouseDevice

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            fake_scan = MouseCompatibilityScan(
                compatible=[],
                unsupported_mice=[
                    UnsupportedMouseDevice(
                        hidraw_path="/dev/hidraw7",
                        vendor_id=0x046D,
                        product_id=0xC08B,
                        name="Logitech G502 Mock",
                    )
                ],
            )
            try:
                with (
                    mock.patch("antidrift.mouse.mouse_tab.find_x8se_hidraw_devices", return_value=[]),
                    mock.patch("antidrift.mouse.mouse_tab.scan_mouse_compatibility", return_value=fake_scan),
                ):
                    win = MainWindow(start_reader=False, enable_tray=False)
                    titles = [win._main_tabs.tabText(i) for i in range(win._main_tabs.count())]
                    self.assertIn("Mouse Studio 2D", titles)
                    self.assertTrue(hasattr(win, "_mouse_tab"))

                    win._main_tabs.setCurrentIndex(win._mouse_tab_idx)
                    app.processEvents()
                    self.assertEqual(win._main_tabs.currentIndex(), win._mouse_tab_idx)

                    # Default landing view is 2D Gunsmith vector stage, and with no compatible mouse
                    # the compatibility model selector appears while hardware I/O stays locked.
                    self.assertEqual(win._mouse_tab._view_stack.currentIndex(), 0)
                    self.assertIsNotNone(win._mouse_tab._gunsmith)
                    self.assertIsNotNone(win._mouse_tab._mouse_2d)
                    self.assertFalse(win._mouse_tab._gunsmith._compat_card.isHidden())
                    self.assertFalse(win._mouse_tab._btn_apply.isEnabled())
                    self.assertFalse(win._mouse_tab._btn_read.isEnabled())
                    self.assertFalse(win._mouse_tab._btn_bat.isEnabled())
                    self.assertFalse(win._mouse_tab._can_control_hardware())

                    # Switching to classic list panel and back to 2D Gunsmith works smoothly
                    win._mouse_tab._set_view_mode("2d")
                    self.assertEqual(win._mouse_tab._view_stack.currentIndex(), 1)
                    win._mouse_tab._set_view_mode("gunsmith")
                    self.assertEqual(win._mouse_tab._view_stack.currentIndex(), 0)

                    # Exercising all 2D vector views & slot focus works without QML/3D overhead
                    for preset in ("studio", "top", "side", "bottom", "front"):
                        win._mouse_tab._mouse_2d.set_view_preset(preset)
                        win._mouse_tab._mouse_2d.repaint()
                    win._mouse_tab._gunsmith.select_slot("power_led")
                    self.assertEqual(win._mouse_tab._gunsmith._selected_slot, "power_led")
                    self.assertFalse(win._mouse_tab._gunsmith._inspector_card.isHidden())

                    # Exercise polling button, debounce slider (4..50 ms), DPI spinbox
                    win._mouse_tab._rate_btns[500].click()
                    self.assertEqual(win._mouse_tab._cfg.polling_rate_hz, 500)
                    win._mouse_tab._deb_slider.setValue(2)
                    self.assertEqual(win._mouse_tab._cfg.debounce_ms, 4)
                    win._mouse_tab._deb_slider.setValue(25)
                    self.assertEqual(win._mouse_tab._cfg.debounce_ms, 50)
                    win._mouse_tab._dpi_spins[0].setValue(1600)
                    self.assertEqual(win._mouse_tab._cfg.dpi_stages[0], 1600)

                    # Button combos are indexed by hardware slot (including slot 5 Forward & slot 4 Back)
                    self.assertEqual(set(win._mouse_tab._btn_combos.keys()), {0, 1, 2, 3, 4, 5})
                    with mock.patch("antidrift.mouse.mouse_tab.QMessageBox.warning") as warn_mock:
                        idx_right = win._mouse_tab._btn_combos[0].findData("right_click")
                        self.assertGreaterEqual(idx_right, 0)
                        win._mouse_tab._btn_combos[0].setCurrentIndex(idx_right)
                        warn_mock.assert_called_once()
                        self.assertEqual(win._mouse_tab._cfg.buttons[0], (0x02, 0x00, 0x00))

                    win.close()
                    app.processEvents()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_x8se_button_codes_debounce_bounds_and_safety_guards(self) -> None:
        from antidrift.mouse.x8se import (
            DEFAULT_BUTTON_SLOTS_18,
            MOUSE_BUTTON_SLOTS,
            X8SEClient,
            X8SEDeviceInfo,
            X8SEMouseConfig,
            action_to_button_triplet,
            button_triplet_to_action,
            decode_report_05_misc,
            diff_report_packets,
            encode_report_05_misc,
            encode_report_06_polling_hz,
            encode_report_08_buttons,
            validate_safe_feature_packet,
        )

        # Official AttackShark.exe wire descriptors & slot indices (slot 5=Forward, slot 4=Back, slot 3=DPI)
        self.assertEqual([s for s, _ in MOUSE_BUTTON_SLOTS], [0, 1, 2, 5, 4, 3])
        self.assertEqual(button_triplet_to_action((0x01, 0x00, 0x00)), "disabled")
        self.assertEqual(button_triplet_to_action((0x02, 0x00, 0x00)), "left_click")
        self.assertEqual(button_triplet_to_action((0x03, 0x00, 0x00)), "right_click")
        self.assertEqual(button_triplet_to_action((0x04, 0x00, 0x00)), "middle_click")
        self.assertEqual(button_triplet_to_action((0x05, 0x00, 0x00)), "back")
        self.assertEqual(button_triplet_to_action((0x06, 0x00, 0x00)), "forward")
        self.assertEqual(button_triplet_to_action((0x0D, 0x00, 0x00)), "dpi_loop")
        self.assertEqual(action_to_button_triplet("left_click"), (0x02, 0x00, 0x00))

        # Full official debounce range: 4..50 ms (raw 2..25)
        low_clamped = X8SEMouseConfig(debounce_ms=2).normalized()
        self.assertEqual(low_clamped.debounce_ms, 4)
        high_cfg = X8SEMouseConfig(debounce_ms=50).normalized()
        self.assertEqual(high_cfg.debounce_ms, 50)
        pkt50 = encode_report_05_misc(high_cfg)
        self.assertEqual(pkt50[10], 25)
        self.assertEqual(decode_report_05_misc(pkt50).debounce_ms, 50)

        # Left-click lock invariant (AttackShark.exe 0x421620): never allow removing all Left Clicks
        no_left = [(0x03, 0x00, 0x00)] * 16 + [(0x0A, 0x00, 0x00), (0x09, 0x00, 0x00)]
        with self.assertRaises(ValueError):
            encode_report_08_buttons(no_left)

        # Dangerous / unknown Feature Report IDs, bad lengths, bad checksums, unsafe debounce blocked
        for bad_rid in (0x09, 0x0C, 0x10, 0x22, 0xA1, 0xA2, 0xA9, 0xFF):
            with self.assertRaises(ValueError):
                validate_safe_feature_packet(bytes([bad_rid] + [0] * 15))
        with self.assertRaises(ValueError):
            validate_safe_feature_packet(bytes([0xA0, 0x0C, 0x0A, 0x00, 0x01, 0x00, 0x00, 0x00]))
        with self.assertRaises(ValueError):
            validate_safe_feature_packet(bytes([0x06, 0x09, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00]))

        bad_deb = bytearray(pkt50)
        bad_deb[10] = 1  # 2 ms (< min=2 / 4ms)
        hi = (sum(bad_deb[3:11]) >> 8) & 0xFF
        lo = sum(bad_deb[3:11]) & 0xFF
        bad_deb[11], bad_deb[12] = hi, lo
        with self.assertRaises(ValueError):
            validate_safe_feature_packet(bytes(bad_deb))

        # Dirty-check sends only modified report(s) and verifies EEPROM readback
        base = X8SEMouseConfig(buttons=list(DEFAULT_BUTTON_SLOTS_18))
        edited = X8SEMouseConfig(polling_rate_hz=500, buttons=list(DEFAULT_BUTTON_SLOTS_18))
        self.assertEqual([r for r, _ in diff_report_packets(edited, base)], [0x06])

        with tempfile.TemporaryDirectory() as sysfs_tmp:
            from pathlib import Path

            sysfs_root = Path(sysfs_tmp)
            dev_dir = sysfs_root / "hidraw99" / "device"
            dev_dir.mkdir(parents=True)
            (dev_dir / "uevent").write_text(
                "HID_ID=0003:00001D57:0000FA60\nHID_NAME=Attack Shark X8 SE\n",
                encoding="utf-8",
            )
            (dev_dir / "report_descriptor").write_bytes(b"\x06\x00\xff\x85\xa0\xb1\x02")

            cli = X8SEClient("/dev/hidraw99", sysfs_root=sysfs_root)
            sent_pkts: list[bytes] = []
            fake_dev = X8SEDeviceInfo("/dev/hidraw99", 0x1D57, 0xFA60, "X8SE", "p", "u", True, True)
            with (
                mock.patch.object(cli, "resolve_device", return_value=fake_dev),
                mock.patch("os.open", return_value=123),
                mock.patch("os.close"),
                mock.patch("select.select", return_value=([], [], [])),
                mock.patch.object(cli, "_acquire_flock"),
                mock.patch.object(cli, "_release_flock"),
                mock.patch.object(cli, "_set_feature", side_effect=lambda _fd, p: sent_pkts.append(bytes(p))),
                mock.patch.object(cli, "_wait_irq_ack", return_value=None),
                mock.patch.object(cli, "_cmd_a0", return_value=True),
                mock.patch.object(cli, "_get_feature", return_value=encode_report_06_polling_hz(500)),
            ):
                cli.apply_to_mouse(edited, baseline=base, verify=True)
            self.assertEqual(len(sent_pkts), 1)
            self.assertEqual(sent_pkts[0], encode_report_06_polling_hz(500))

    def test_mouse_compatibility_scan_and_strict_hardware_safety_block(self) -> None:
        from pathlib import Path
        from antidrift.mouse.registry import (
            list_supported_mouse_models,
            scan_mouse_compatibility,
            verify_write_target_safety,
        )
        from antidrift.mouse.x8se import (
            X8SEClient,
            X8SEDeviceInfo,
            X8SEMouseConfig,
            load_x8se_config,
            save_x8se_config,
        )

        models = list_supported_mouse_models()
        self.assertGreaterEqual(len(models), 1)
        self.assertEqual(models[0].model_id, "attack_shark_x8_se")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "hidraw"
            # hidraw0: Unsupported Logitech mouse (Generic Desktop Mouse 05 01 09 02)
            d0 = root / "hidraw0" / "device"
            d0.mkdir(parents=True)
            (d0 / "uevent").write_text(
                "HID_ID=0003:0000046D:0000C08B\nHID_NAME=Logitech G502 HERO\n",
                encoding="utf-8",
            )
            (d0 / "report_descriptor").write_bytes(b"\x05\x01\x09\x02\xa1\x01\x81\x02\xc0")

            # hidraw1: Matching VID/PID boot mouse interface WITHOUT vendor Feature reports (blocked for write)
            d1 = root / "hidraw1" / "device"
            d1.mkdir(parents=True)
            (d1 / "uevent").write_text(
                "HID_ID=0003:00001D57:0000FA60\nHID_NAME=Attack Shark X8 SE\n",
                encoding="utf-8",
            )
            (d1 / "report_descriptor").write_bytes(b"\x05\x01\x09\x02\xa1\x01\x81\x02\xc0")

            # hidraw2: Genuine Attack Shark X8 SE vendor Feature interface
            d2 = root / "hidraw2" / "device"
            d2.mkdir(parents=True)
            (d2 / "uevent").write_text(
                "HID_ID=0003:00001D57:0000FA60\nHID_NAME=Attack Shark X8 SE\n",
                encoding="utf-8",
            )
            (d2 / "report_descriptor").write_bytes(b"\x06\x00\xff\x85\xa0\xb1\x02\xc0")

            scan = scan_mouse_compatibility(sysfs_root=root)
            self.assertTrue(scan.has_compatible)
            self.assertEqual(len(scan.unsupported_mice), 1)
            self.assertEqual(scan.unsupported_mice[0].vid_pid, "046d:c08b")
            primary = scan.primary_for_model("attack_shark_x8_se")
            self.assertIsNotNone(primary)
            self.assertEqual(primary.hidraw_path, "/dev/hidraw2")
            self.assertTrue(primary.is_feature_interface)

            # Strict I/O safety blocks: wrong VID/PID, boot interface, and unknown model ID must raise ValueError
            with self.assertRaises(ValueError):
                verify_write_target_safety("attack_shark_x8_se", "/dev/hidraw0", sysfs_root=root)
            with self.assertRaises(ValueError):
                verify_write_target_safety("attack_shark_x8_se", "/dev/hidraw1", sysfs_root=root)
            with self.assertRaises(ValueError):
                verify_write_target_safety("unknown_model", "/dev/hidraw2", sysfs_root=root)

            verified = verify_write_target_safety("attack_shark_x8_se", "/dev/hidraw2", sysfs_root=root)
            self.assertEqual(verified.spec.model_id, "attack_shark_x8_se")

            # X8SEClient._open_fd must refuse before calling os.open if sysfs fails verification
            unsafe_cli = X8SEClient("/dev/hidraw0", sysfs_root=root)
            spoof_dev = X8SEDeviceInfo("/dev/hidraw0", 0x1D57, 0xFA60, "Fake", "p", "u", True, True)
            with (
                mock.patch.object(unsafe_cli, "resolve_device", return_value=spoof_dev),
                mock.patch("os.open") as mock_open,
            ):
                with self.assertRaises(ValueError):
                    unsafe_cli.apply_to_mouse(X8SEMouseConfig(), verify=False)
                mock_open.assert_not_called()

            # Config persistence for 3D selected_mouse_model and mouse_3d_colors
            cfg_path = Path(tmp) / "x8se_test.json"
            cfg = X8SEMouseConfig(
                selected_mouse_model="attack_shark_x8_se",
                mouse_3d_colors={"shell": "#1b1d22", "accent": "#f59e0b"},
            ).normalized()
            save_x8se_config(cfg, cfg_path)
            loaded = load_x8se_config(cfg_path)
            self.assertEqual(loaded.selected_mouse_model, "attack_shark_x8_se")
            self.assertEqual(loaded.mouse_3d_colors.get("accent"), "#f59e0b")

            # UI worker threads must also refuse non-X8SE model_id before instantiating X8SEClient
            from antidrift.mouse.mouse_tab import _MouseBatteryPingThread, _MouseReadThread, _MouseWriteThread

            with mock.patch("antidrift.mouse.mouse_tab.X8SEClient") as cli_mock:
                w_err = []
                wt = _MouseWriteThread(X8SEMouseConfig(), hidraw_path="/dev/hidraw2", model_id="otro_mouse")
                wt.finished_write.connect(lambda _n, _e, err: w_err.append(err))
                wt.run()
                rt = _MouseReadThread(hidraw_path="/dev/hidraw2", model_id="otro_mouse")
                rt.finished_read.connect(lambda _c, _o, _e, err: w_err.append(err))
                rt.run()
                bt = _MouseBatteryPingThread(1000, hidraw_path="/dev/hidraw2", model_id="otro_mouse")
                bt.finished_ping.connect(lambda _e, err: w_err.append(err))
                bt.run()
                cli_mock.assert_not_called()
                self.assertEqual(len(w_err), 3)
                self.assertTrue(all("BLOQUEO DE SEGURIDAD" in e for e in w_err))

    def test_atk_catalog_detection_collision_trap_and_wrong_model_lockout(self) -> None:
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        from antidrift.mouse.mouse_2d_widget import Mouse2DWidget
        from antidrift.mouse.mouse_gunsmith_stage import MouseGunsmithStageWidget
        from antidrift.mouse.mouse_tab import MouseTabWidget
        from antidrift.mouse.registry import (
            BLOCKED_BOOTLOADER_VID_PIDS,
            BLOCKED_NON_MOUSE_VID_PIDS,
            list_supported_mouse_models,
            scan_mouse_compatibility,
            verify_write_target_safety,
        )

        models = list_supported_mouse_models()
        self.assertEqual(models[0].model_id, "attack_shark_x8_se")
        self.assertEqual(len(models), 183)
        self.assertIn((0x3554, 0xF400), BLOCKED_BOOTLOADER_VID_PIDS)
        self.assertIn((0x373B, 0x3010), BLOCKED_NON_MOUSE_VID_PIDS)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "hidraw"
            # hidraw0: ATK F1 PRO (COMPX 0x373B:0x1014, UsagePage=0xFF04, Usage=2)
            d0 = root / "hidraw0" / "device"
            d0.mkdir(parents=True)
            (d0 / "uevent").write_text("HID_ID=0003:0000373B:00001014\nHID_NAME=ATK F1 PRO\n", encoding="utf-8")
            (d0 / "report_descriptor").write_bytes(b"\x06\x04\xff\x09\x02\xa1\x01\x81\x02\xc0")

            # hidraw1: 0x373B:0x12AF with BitMouse Dongle UsagePage=0xFF05:1 (must NOT match Compx Y9 Ultimate +)
            d1 = root / "hidraw1" / "device"
            d1.mkdir(parents=True)
            (d1 / "uevent").write_text(
                "HID_ID=0003:0000373B:000012AF\nHID_NAME=Wireless mouse 8k NANO dongle-L\n", encoding="utf-8"
            )
            (d1 / "report_descriptor").write_bytes(b"\x06\x05\xff\x09\x01\xa1\x01\x81\x02\xc0")

            # hidraw2: ATK Prism Monitor 27 (0x373B:0x3010, UsagePage=0xFF05:1) -> non-mouse trap, must be ignored
            d2 = root / "hidraw2" / "device"
            d2.mkdir(parents=True)
            (d2 / "uevent").write_text(
                "HID_ID=0003:0000373B:00003010\nHID_NAME=ATK Prism Monitor 27\n", encoding="utf-8"
            )
            (d2 / "report_descriptor").write_bytes(b"\x06\x05\xff\x09\x01\xa1\x01\x81\x02\xc0")

            # hidraw3: Compx Bootloader (0x3554:0xF400) -> must be blocked in unsupported_mice
            d3 = root / "hidraw3" / "device"
            d3.mkdir(parents=True)
            (d3 / "uevent").write_text("HID_ID=0003:00003554:0000F400\nHID_NAME=Compx Boot\n", encoding="utf-8")
            (d3 / "report_descriptor").write_bytes(b"\x06\x02\xff\x09\x02\xa1\x01\x81\x02\xc0")

            scan = scan_mouse_compatibility(sysfs_root=root)
            comp_ids = {m.spec.model_id for m in scan.compatible}
            self.assertIn("atk_compx_atk_f1_pro", comp_ids)
            self.assertNotIn("atk_compx_atk_y9_ultimate", comp_ids)
            self.assertEqual(len(scan.detected_dongles), 1)
            self.assertEqual(scan.detected_dongles[0].provider, "BITMOUSE")
            self.assertEqual(len(scan.unsupported_mice), 1)
            self.assertIn("Bootloader", scan.unsupported_mice[0].reason)

            # ATK COMPX device passes ONLY for its own model & driver_id, NEVER for X8SE or BITMOUSE
            ok_compx = verify_write_target_safety(
                "atk_compx_atk_f1_pro",
                "/dev/hidraw0",
                sysfs_root=root,
                expected_driver_id="atk_compx",
            )
            self.assertEqual(ok_compx.spec.model_id, "atk_compx_atk_f1_pro")
            with self.assertRaises(ValueError):
                verify_write_target_safety(
                    "atk_compx_atk_f1_pro",
                    "/dev/hidraw0",
                    sysfs_root=root,
                    expected_driver_id="x8se",
                )
            with self.assertRaises(ValueError):
                verify_write_target_safety(
                    "atk_compx_atk_f1_pro",
                    "/dev/hidraw0",
                    sysfs_root=root,
                    expected_driver_id="atk_bitmouse",
                )
            with self.assertRaises(ValueError):
                verify_write_target_safety("attack_shark_x8_se", "/dev/hidraw0", sysfs_root=root)
            with self.assertRaises(ValueError):
                verify_write_target_safety("attack_shark_x8_se", "/dev/hidraw3", sysfs_root=root)
            pending_model = next(m for m in models if not m.supports_native_control)
            with self.assertRaises(ValueError):
                verify_write_target_safety(pending_model.model_id, "/dev/hidraw0", sysfs_root=root)

            # ATK wireless dongle matching: BitMouse model binds to its matching BitMouse dongle on hidraw1,
            # while COMPX and X8 SE remain strictly rejected on that dongle endpoint.
            bm_dongle_model = next(m for m in models if m.driver_id == "atk_bitmouse" and m.supports_native_control)
            with mock.patch("os.access", return_value=True):
                scan_with_perm = scan_mouse_compatibility(sysfs_root=root)
                bm_match = scan_with_perm.primary_for_model(bm_dongle_model.model_id)
                self.assertIsNotNone(bm_match)
                self.assertEqual(bm_match.hidraw_path, "/dev/hidraw1")
                self.assertIsNone(scan_with_perm.primary_for_model("atk_compx_atk_y9_ultimate"))
                ok_dongle = verify_write_target_safety(
                    bm_dongle_model.model_id,
                    "/dev/hidraw1",
                    sysfs_root=root,
                    expected_driver_id="atk_bitmouse",
                )
                self.assertEqual(ok_dongle.hidraw_path, "/dev/hidraw1")
                with self.assertRaises(ValueError):
                    verify_write_target_safety(
                        "atk_compx_atk_f1_pro",
                        "/dev/hidraw1",
                        sysfs_root=root,
                        expected_driver_id="atk_compx",
                    )
                with self.assertRaises(ValueError):
                    verify_write_target_safety(
                        "attack_shark_x8_se",
                        "/dev/hidraw1",
                        sysfs_root=root,
                        expected_driver_id="x8se",
                    )

        # Searchable compatibility selector & compact model popover work smoothly for 183 models
        _app = QApplication.instance() or QApplication([])
        stage = MouseGunsmithStageWidget(Mouse2DWidget(gunsmith_mode=True))
        stage._cm_search.setText("VXE R1 PRO")
        _app.processEvents()
        self.assertGreater(stage._cm_list_lay.count(), 1)
        self.assertLessEqual(stage._model_popover.width(), 460)
        self.assertLessEqual(stage._model_popover.height(), 480)
        stage._set_model_popover_filter("compx")
        stage._mp_search.setText("F1 PRO")
        _app.processEvents()
        self.assertGreater(stage._mp_list.count(), 0)
        stage.close()

        # Selecting an incorrect/non-matching model in UI keeps hardware writes 100% locked
        with tempfile.TemporaryDirectory() as cfg_tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = cfg_tmp
            try:
                with (
                    mock.patch("antidrift.mouse.mouse_tab.find_x8se_hidraw_devices", return_value=[]),
                    mock.patch("antidrift.mouse.mouse_tab.scan_mouse_compatibility") as scan_mock,
                ):
                    from antidrift.mouse.registry import CompatibleMouseMatch, get_mouse_model_spec
                    x8_spec = get_mouse_model_spec("attack_shark_x8_se")
                    scan_mock.return_value = scan_mouse_compatibility(sysfs_root=Path("/nonexistent_sysfs_test"))
                    tab = MouseTabWidget()
                    tab._matched_compat = CompatibleMouseMatch(
                        spec=x8_spec,
                        hidraw_path="/dev/hidraw99",
                        vendor_id=0x1D57,
                        product_id=0xFA60,
                        name="Attack Shark X8 SE",
                        phys="",
                        uniq="",
                        has_permission=True,
                        is_feature_interface=True,
                    )
                    tab._on_model_selected("atk_compx_atk_f1_pro")
                    self.assertFalse(tab._can_control_hardware())
                    self.assertFalse(tab._btn_apply.isEnabled())
                    tab.close()
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg

    def test_atk_drivers_isolation_protocol_validation_and_roundtrips(self) -> None:
        from pathlib import Path
        from antidrift.mouse import x8se as x8se_mod
        from antidrift.mouse.drivers import bitmouse as bitmouse_mod
        from antidrift.mouse.drivers import common as common_mod
        from antidrift.mouse.drivers import compx as compx_mod
        from antidrift.mouse.drivers.bitmouse import (
            ATKBitMouseClient,
            BITMOUSE_ACTION_TO_5B,
            BITMOUSE_RATE_TO_CODE,
            bitmouse_checksum,
            build_bitmouse_packet,
            validate_safe_bitmouse_packet,
        )
        from antidrift.mouse.drivers.common import ATKMouseConfig
        from antidrift.mouse.drivers.compx import (
            ATKCompxClient,
            COMPX_ACTION_TO_TRIPLET,
            COMPX_RATE_TO_CODE,
            build_compx_packet,
            compx_checksum,
            decode_compx_dpi,
            encode_compx_dpi,
            validate_safe_compx_packet,
        )
        from antidrift.mouse.mouse_tab import _MouseBatteryPingThread, _MouseReadThread, _MouseWriteThread
        from antidrift.mouse.registry import list_supported_mouse_models
        from antidrift.mouse.x8se import X8SEClient, X8SEMouseConfig

        # 1. Zero AST import crossover between Attack Shark X8 SE and ATK driver modules
        import ast

        def _imported_targets(mod) -> set[str]:
            tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
            targets: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    targets.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    targets.add(node.module)
            return targets

        self.assertFalse(any("drivers" in t for t in _imported_targets(x8se_mod)))
        for drv_mod in (common_mod, compx_mod, bitmouse_mod):
            self.assertFalse(any("x8se" in t for t in _imported_targets(drv_mod)))

        # 2. Sensor DPI math parity checks across COMPX sensors
        for sensor, dpi in (
            ("PAW3950Ultra", 1600),
            ("PAW3950Ultra", 14500),
            ("PAW3950Ultra", 42000),
            ("PAW3395", 800),
            ("PAW3395", 26000),
            ("PAW3950", 30000),
            ("CORE26K", 6400),
            ("PAW3395SE", 3200),
            ("PAW3395SE", 14000),
            ("PAW3315", 1600),
            ("PAW3315", 16000),
        ):
            xb, yb, ex = encode_compx_dpi(dpi, dpi, sensor=sensor)
            dx, dy = decode_compx_dpi(xb, yb, ex, sensor=sensor)
            self.assertEqual((dx, dy), (dpi, dpi), f"DPI mismatch for {sensor} @ {dpi}")

        # 3. Packet security guards: COMPX & BITMOUSE hard-block dangerous opcodes
        for bad_cmd in (1, 2, 5, 9, 13, 19):
            raw = bytearray(17)
            raw[0] = 0x08
            raw[1] = bad_cmd
            raw[16] = compx_checksum(raw[1:16])
            with self.assertRaises(ValueError):
                validate_safe_compx_packet(bytes(raw))
        with self.assertRaises(ValueError):
            build_compx_packet(7, eeprom_addr=0xFFFF, valid_len=4, data=b"\x01\x02\x03\x04")

        for bad_bm in (19, 24, 128, 130, 131, 144, 185):
            raw = bytearray(64)
            raw[0] = 0x08
            raw[2] = 0x72
            raw[6] = bad_bm
            raw[1] = bitmouse_checksum(raw[1:])
            with self.assertRaises(ValueError):
                validate_safe_bitmouse_packet(bytes(raw))
        # MouseCidMid write (cmd=74, operate=1) must be blocked
        raw_cid = bytearray(64)
        raw_cid[0] = 0x08
        raw_cid[2] = 0x72
        raw_cid[6] = 74
        raw_cid[8] = 1
        raw_cid[1] = bitmouse_checksum(raw_cid[1:])
        with self.assertRaises(ValueError):
            validate_safe_bitmouse_packet(bytes(raw_cid))

        # Verify COMPX vs BITMOUSE protocol difference in button codes & polling rate codes
        self.assertEqual(COMPX_ACTION_TO_TRIPLET["left_click"], (1, 1, 0))
        self.assertEqual(BITMOUSE_ACTION_TO_5B["left_click"], (1, 0, 0, 0, 0))
        self.assertEqual(COMPX_RATE_TO_CODE[8000], 64)
        self.assertEqual(BITMOUSE_RATE_TO_CODE[8000], 4)

        # 4. Cross-device hardware isolation on fake sysfs tree
        bm_model = next(
            m for m in list_supported_mouse_models() if m.driver_id == "atk_bitmouse" and m.cid_mids
        )
        bm_vid, bm_pid = bm_model.vid_pids[0]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "hidraw"
            # hidraw0: X8SE
            d0 = root / "hidraw0" / "device"
            d0.mkdir(parents=True)
            (d0 / "uevent").write_text("HID_ID=0003:00001D57:0000FA60\nHID_NAME=Attack Shark X8 SE\n", encoding="utf-8")
            (d0 / "report_descriptor").write_bytes(b"\x06\x00\xff\x09\x01\xa1\x01\x09\x01\x85\xb1\xb1\x02\xc0")

            # hidraw1: ATK F1 PRO (COMPX 0x373B:0x1014, CID/MID = 1,2, UsagePage=0xFF04:2)
            d1 = root / "hidraw1" / "device"
            d1.mkdir(parents=True)
            (d1 / "uevent").write_text("HID_ID=0003:0000373B:00001014\nHID_NAME=ATK F1 PRO\n", encoding="utf-8")
            (d1 / "report_descriptor").write_bytes(b"\x06\x04\xff\x09\x02\xa1\x01\x81\x02\xc0")

            # hidraw2: BITMOUSE device
            d2 = root / "hidraw2" / "device"
            d2.mkdir(parents=True)
            (d2 / "uevent").write_text(
                f"HID_ID=0003:{bm_vid:08X}:{bm_pid:08X}\nHID_NAME={bm_model.display_name}\n", encoding="utf-8"
            )
            (d2 / "report_descriptor").write_bytes(b"\x06\x05\xff\x09\x01\xa1\x01\x81\x02\xc0")

            # X8SEClient refuses ATK devices; ATK clients refuse X8SE & each other before opening fd
            with mock.patch("os.open") as m_open, mock.patch("os.access", return_value=True):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    X8SEClient("/dev/hidraw1", sysfs_root=root)._open_fd()
                with self.assertRaises((ValueError, FileNotFoundError)):
                    ATKCompxClient("atk_compx_atk_f1_pro", "/dev/hidraw0", sysfs_root=root)._open_fd()
                with self.assertRaises(ValueError):
                    ATKCompxClient("atk_compx_atk_f1_pro", "/dev/hidraw2", sysfs_root=root)._open_fd()
                with self.assertRaises(ValueError):
                    ATKBitMouseClient(bm_model.model_id, "/dev/hidraw0", sysfs_root=root)._open_fd()
                with self.assertRaises(ValueError):
                    ATKBitMouseClient(bm_model.model_id, "/dev/hidraw1", sysfs_root=root)._open_fd()
                m_open.assert_not_called()

            # 5. Mocked COMPX read + CID/MID mismatch trap + write roundtrip
            compx_eeprom: dict[int, bytearray] = {
                0: bytearray([COMPX_RATE_TO_CODE[1000], 84, 4, 81, 1, 84, 0, 85, 0, 85]),
                12: bytearray([15, 15, 0, (85 - 30) & 0xFF, 31, 31, 0, (85 - 62) & 0xFF]),
                20: bytearray([47, 47, 0, (85 - 94) & 0xFF, 63, 63, 0, (85 - 126) & 0xFF]),
                28: bytearray([15, 15, 0, 55, 15, 15, 0, 55]),
                36: bytearray([15, 15, 0, 55, 15, 15, 0, 55]),
                44: bytearray([255, 0, 0, 86, 0, 255, 0, 86]),
                52: bytearray([0, 0, 255, 86, 255, 255, 0, 87]),
                60: bytearray([0, 255, 255, 87, 255, 0, 255, 87]),
                68: bytearray([255, 64, 0, 22, 255, 255, 255, 88]),
                76: bytearray([1, 84, 5, 80, 3, 82, 1, 84]),
                96: bytearray([1, 1, 0, 83, 1, 2, 0, 82]),
                104: bytearray([1, 4, 0, 80, 1, 8, 0, 76]),
                112: bytearray([1, 16, 0, 68, 2, 1, 0, 82]),
                169: bytearray([4, 81, 1, 84, 30, 55, 0, 85, 0, 85]),
                181: bytearray([1, 84, 30, 55, 1, 84]),
            }
            compx_sent: list[bytes] = []

            def make_compx_exchange(cid: int, mid: int):
                def _fake_exchange(_fd, tx: bytes, _parse, **_kw) -> bytes:
                    compx_sent.append(tx)
                    validate_safe_compx_packet(tx)
                    cmd = tx[1]
                    addr = (tx[3] << 8) | tx[4]
                    vlen = tx[5]
                    rx = bytearray(16)
                    rx[0] = cmd
                    rx[1] = 0
                    rx[2], rx[3], rx[4] = tx[3], tx[4], vlen
                    if cmd == 3:
                        rx[5] = 1  # online
                    elif cmd == 4:
                        rx[5], rx[6] = 88, 0
                    elif cmd == 16:
                        rx[5], rx[6] = cid, mid
                    elif cmd == 8:
                        data = compx_eeprom[addr]
                        rx[5 : 5 + len(data)] = data[:10]
                    elif cmd == 7:
                        compx_eeprom[addr] = bytearray(tx[6 : 6 + vlen])
                    return bytes(rx)
                return _fake_exchange

            f1_spec = next(m for m in list_supported_mouse_models() if m.model_id == "atk_compx_atk_f1_pro")
            f1_cid, f1_mid = [int(x) for x in f1_spec.cid_mids[0].split(",")]
            with (
                mock.patch("os.access", return_value=True),
                mock.patch("os.open", return_value=999),
                mock.patch("os.close"),
                mock.patch("antidrift.mouse.drivers.common.fcntl.flock"),
            ):
                # Mismatched hardware CID,MID must abort before read or write!
                with mock.patch("antidrift.mouse.drivers.compx.hidraw_exchange", side_effect=make_compx_exchange(99, 99)):
                    with self.assertRaises(ValueError):
                        ATKCompxClient("atk_compx_atk_f1_pro", "/dev/hidraw1", sysfs_root=root).read_from_mouse()

                with mock.patch(
                    "antidrift.mouse.drivers.compx.hidraw_exchange", side_effect=make_compx_exchange(f1_cid, f1_mid)
                ):
                    cli_cx = ATKCompxClient("atk_compx_atk_f1_pro", "/dev/hidraw1", sysfs_root=root)
                    cfg_cx, online_cx, ev_cx = cli_cx.read_from_mouse()
                    self.assertTrue(online_cx)
                    self.assertIsNotNone(cfg_cx)
                    self.assertEqual(ev_cx.value, 88)
                    self.assertEqual(cfg_cx.polling_rate_hz, 1000)

                    updated_cx = ATKMouseConfig(
                        dpi_stages=list(cfg_cx.dpi_stages),
                        dpi_enabled=list(cfg_cx.dpi_enabled),
                        dpi_colors=list(cfg_cx.dpi_colors),
                        active_dpi_stage=cfg_cx.active_dpi_stage,
                        polling_rate_hz=4000,
                        debounce_ms=2,
                        sleep_minutes=5,
                        button_actions=list(cfg_cx.button_actions),
                        selected_mouse_model="atk_compx_atk_f1_pro",
                    )
                    norm_cx, _ = cli_cx.apply_to_mouse(updated_cx, baseline=cfg_cx, verify=True)
                    self.assertEqual(norm_cx.polling_rate_hz, 4000)
                    self.assertEqual(compx_eeprom[0][0], COMPX_RATE_TO_CODE[4000])

            # 6. Mocked BITMOUSE read + write roundtrip
            bm_cid, bm_mid = [int(x) for x in bm_model.cid_mids[0].split(",")]
            bm_state = {"rate": BITMOUSE_RATE_TO_CODE[1000], "deb": 4}
            bm_sent: list[bytes] = []

            def fake_bm_exchange(_fd, tx: bytes, _parse, **_kw) -> bytes:
                bm_sent.append(tx)
                validate_safe_bitmouse_packet(tx)
                cmd = tx[6]
                v = bytearray(64)
                v[2] = 0
                v[5] = cmd
                if cmd in (129, 35):
                    v[7] = 1
                elif cmd == 74:
                    v[8] = bm_cid
                    v[9:13] = bm_mid.to_bytes(4, "little")
                elif cmd == 9:
                    v[9] = bm_state["rate"]
                    v[18] = bm_state["deb"]
                elif cmd == 23:
                    addr = int.from_bytes(tx[8:10], "little")
                    if addr == 1:
                        v[10] = 1
                        v[11] = 4
                        v[12:14] = (800).to_bytes(2, "little")
                    elif addr in (82, 92, 102):
                        # Default left/right/middle/back/forward/dpi
                        chunk = bytes([1, 0, 0, 0, 0, 1, 0, 1, 0, 0]) if addr == 82 else bytes([1, 0, 2, 0, 0, 1, 0, 3, 0, 0]) if addr == 92 else bytes([1, 0, 4, 0, 0, 10, 0, 0, 0, 0])
                        v[10:20] = chunk
                elif cmd == 1:
                    bm_state["rate"] = tx[8]
                elif cmd == 22:
                    bm_state["deb"] = tx[8]
                elif cmd == 7:
                    v[7] = 77
                elif cmd == 15:
                    v[7] = 0
                return bytes(v)

            with (
                mock.patch("os.access", return_value=True),
                mock.patch("os.open", return_value=999),
                mock.patch("os.close"),
                mock.patch("antidrift.mouse.drivers.common.fcntl.flock"),
                mock.patch("antidrift.mouse.drivers.bitmouse.hidraw_exchange", side_effect=fake_bm_exchange),
            ):
                cli_bm = ATKBitMouseClient(bm_model.model_id, "/dev/hidraw2", sysfs_root=root)
                cfg_bm, on_bm, ev_bm = cli_bm.read_from_mouse()
                self.assertTrue(on_bm)
                self.assertEqual(ev_bm.value, 77)
                up_bm = ATKMouseConfig(
                    dpi_stages=list(cfg_bm.dpi_stages),
                    dpi_enabled=list(cfg_bm.dpi_enabled),
                    dpi_colors=list(cfg_bm.dpi_colors),
                    active_dpi_stage=cfg_bm.active_dpi_stage,
                    polling_rate_hz=8000 if 8000 in bm_model.polling_rates else 1000,
                    debounce_ms=2,
                    button_actions=list(cfg_bm.button_actions),
                    selected_mouse_model=bm_model.model_id,
                )
                norm_bm, _ = cli_bm.apply_to_mouse(up_bm, baseline=cfg_bm, verify=True)
                self.assertEqual(bm_state["deb"], 2)
                if 8000 in bm_model.polling_rates:
                    self.assertEqual(bm_state["rate"], BITMOUSE_RATE_TO_CODE[8000])
                    self.assertEqual(norm_bm.polling_rate_hz, 8000)

        # 7. UI Worker thread dispatch strictly routes ATK without touching X8SEClient
        with (
            mock.patch("antidrift.mouse.mouse_tab.X8SEClient") as m_x8,
            mock.patch("antidrift.mouse.mouse_tab.ATKCompxClient") as m_cx,
            mock.patch("antidrift.mouse.mouse_tab.ATKBitMouseClient") as m_bm,
        ):
            m_cx.return_value.read_from_mouse.return_value = (ATKMouseConfig(), True, None)
            rt_cx = _MouseReadThread("/dev/hidraw1", model_id="atk_compx_atk_f1_pro")
            rt_cx.run()
            m_cx.assert_called_once()
            m_x8.assert_not_called()
            m_bm.assert_not_called()

            m_cx.reset_mock()
            m_bm.return_value.query_battery_sync.return_value = None
            bt_bm = _MouseBatteryPingThread(1000, "/dev/hidraw2", model_id=bm_model.model_id)
            bt_bm.run()
            m_bm.assert_called_once()
            m_x8.assert_not_called()
            m_cx.assert_not_called()

            m_bm.reset_mock()
            m_cx.return_value.apply_to_mouse.return_value = (ATKMouseConfig(), None)
            wt_cx = _MouseWriteThread(X8SEMouseConfig(), hidraw_path="/dev/hidraw1", model_id="atk_compx_atk_f1_pro")
            wt_cx.run()
            m_cx.assert_called_once()
            m_x8.assert_not_called()
            m_bm.assert_not_called()


class TestMouseTelemetryPrivacyAndHybrid(unittest.TestCase):
    def test_opt_in_disabled_by_default_and_pii_stripped(self) -> None:
        from antidrift.mouse.telemetry import (
            MouseTelemetryConfig,
            collect_anonymous_mouse_diagnostics,
            load_telemetry_config,
            save_telemetry_config,
            unseen_auto_telemetry_devices,
        )

        tmp = Path(tempfile.mkdtemp(prefix="antidrift_tlm_"))
        try:
            cfg_path = tmp / "telemetry.json"
            # Missing config defaults strictly to enabled=False
            cfg0 = load_telemetry_config(cfg_path)
            self.assertFalse(cfg0.enabled)
            self.assertEqual(cfg0.relay_url, "")
            self.assertEqual(cfg0.sent_signatures, {})

            # Fake sysfs with sensitive HID_UNIQ, HID_PHYS, and PII in HID_NAME
            sysfs = tmp / "sysfs"
            d0 = sysfs / "hidraw0" / "device"
            d0.mkdir(parents=True)
            # Generic Desktop Mouse (0x01:0x02) + Feature report 0x85 0x09 (unknown 0xFF99 vendor mouse)
            rdesc = bytes.fromhex("05010902a101850181020699ff09018509b102c0")
            (d0 / "report_descriptor").write_bytes(rdesc)
            (d0 / "uevent").write_text(
                "HID_ID=0003:00001234:0000ABCD\n"
                "HID_NAME=SuperMouse user@secret.com AA:BB:CC:DD:EE:FF /home/secretuser/mouse\n"
                "HID_PHYS=usb-0000:08:00.3-2.1/input0\n"
                "HID_UNIQ=SECRET-SERIAL-9988776655\n",
                encoding="utf-8",
            )

            report = collect_anonymous_mouse_diagnostics(sysfs_root=sysfs, allow_safe_hw_probe=False)
            raw_json = json.dumps(report)
            self.assertNotIn("SECRET-SERIAL-9988776655", raw_json)
            self.assertNotIn("0000:08:00.3", raw_json)
            self.assertNotIn("hidraw0", raw_json)
            self.assertNotIn("user@secret.com", raw_json)
            self.assertNotIn("AA:BB:CC:DD:EE:FF", raw_json)
            self.assertNotIn("/home/secretuser", raw_json)

            self.assertEqual(len(report["devices"]), 1)
            dev = report["devices"][0]
            self.assertEqual(dev["vid_pid"], "1234:ABCD")
            self.assertEqual(dev["classification"], "unsupported_mouse")
            self.assertEqual(dev["interfaces"][0]["report_ids"]["input"], [1])
            self.assertEqual(dev["interfaces"][0]["report_ids"]["feature"], [9])

            # Deduplication cache check
            unseen = unseen_auto_telemetry_devices(report, cfg0)
            self.assertEqual(len(unseen), 1)
            cfg0.sent_signatures[dev["signature"]] = "relay@2026-12-25T00:00:00Z"
            save_telemetry_config(cfg0, cfg_path)
            cfg_loaded = load_telemetry_config(cfg_path)
            self.assertEqual(unseen_auto_telemetry_devices(report, cfg_loaded), [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_hybrid_relay_post_and_github_issue_fallback(self) -> None:
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading
        from antidrift.mouse.telemetry import (
            MouseTelemetryConfig,
            build_github_issue_url,
            submit_report_hybrid,
        )

        received_bodies: list[dict] = []

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                ln = int(self.headers.get("Content-Length", "0"))
                received_bodies.append(json.loads(self.rfile.read(ln).decode("utf-8")))
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"ok": True, "issue_url": "https://github.com/cesarmoralesb20005-ctrl/Anti-Drift-Studio/issues/999"}).encode("utf-8")
                )

            def log_message(self, *_args):
                pass

        report = {
            "schema_version": 1,
            "app_commit": "abc123",
            "devices": [
                {
                    "vid_pid": "1234:ABCD",
                    "hid_name": "Test Unknown Mouse",
                    "classification": "unsupported_mouse",
                    "matched_models": [],
                    "matched_drivers": [],
                    "hw_probe": {},
                    "interfaces": [
                        {
                            "is_boot_mouse": True,
                            "usage_pairs": ["0x0001:0x0002"],
                            "report_ids": {"input": [1], "output": [], "feature": []},
                            "rdesc_len": 10,
                            "rdesc_sha16": "0123456789abcdef",
                            "rdesc_hex": "05010902",
                            "rdesc_truncated": False,
                        }
                    ],
                    "signature": "1234:abcd:0123456789ab",
                }
            ],
        }

        # 1. Without relay URL -> falls back cleanly to pre-filled GitHub Issue URL
        no_relay = submit_report_hybrid(report, MouseTelemetryConfig(enabled=True, relay_url=""))
        self.assertTrue(no_relay.ok)
        self.assertEqual(no_relay.method, "github_issue_url")
        self.assertIn("https://github.com/cesarmoralesb20005-ctrl/Anti-Drift-Studio/issues/new?", no_relay.issue_url)
        self.assertIn("1234%3AABCD", no_relay.issue_url)

        # Background auto-send with allow_issue_url_fallback=False must NOT emit a browser URL
        auto_no_relay = submit_report_hybrid(
            report,
            MouseTelemetryConfig(enabled=True, relay_url=""),
            allow_issue_url_fallback=False,
        )
        self.assertFalse(auto_no_relay.ok)

        # 2. With Relay server -> posts clean JSON and receives issue URL
        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            res = submit_report_hybrid(
                report,
                MouseTelemetryConfig(enabled=True, relay_url=f"http://127.0.0.1:{port}"),
            )
            self.assertTrue(res.ok)
            self.assertEqual(res.method, "relay")
            self.assertEqual(res.issue_url, "https://github.com/cesarmoralesb20005-ctrl/Anti-Drift-Studio/issues/999")
            self.assertEqual(len(received_bodies), 1)
            self.assertEqual(received_bodies[0]["devices"][0]["vid_pid"], "1234:ABCD")
        finally:
            srv.shutdown()
            srv.server_close()

        url_direct = build_github_issue_url(report)
        self.assertIn("labels=mouse-telemetry", url_direct)

    def test_ui_telemetry_dialog_defaults_off_and_safe_probe_guard(self) -> None:
        from antidrift.mouse.mouse_tab import MouseTabWidget
        from antidrift.mouse.telemetry import collect_anonymous_mouse_diagnostics
        from antidrift.mouse.telemetry_dialog import MouseTelemetryDialog

        app = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp(prefix="antidrift_tlm_ui_"))
        try:
            # Mocked sysfs with bootloader VID:PID (3554:F40C) and unknown mouse: probe MUST NOT be called
            sysfs = tmp / "sysfs"
            d_boot = sysfs / "hidraw0" / "device"
            d_boot.mkdir(parents=True)
            (d_boot / "report_descriptor").write_bytes(bytes.fromhex("0602ff0902a1018508b102c0"))
            (d_boot / "uevent").write_text("HID_ID=0003:00003554:0000F40C\nHID_NAME=Bootloader\n", encoding="utf-8")

            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp)}),
                mock.patch("antidrift.mouse.telemetry._probe_safe_readonly_identity") as m_probe,
                mock.patch("antidrift.mouse.telemetry.Path.exists", return_value=True),
            ):
                rep = collect_anonymous_mouse_diagnostics(sysfs_root=sysfs, allow_safe_hw_probe=True)
                m_probe.assert_not_called()
                self.assertEqual(rep["devices"][0]["classification"], "bootloader_blocked")

            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp)}),
                mock.patch("antidrift.mouse.telemetry_dialog.collect_anonymous_mouse_diagnostics", return_value={"schema_version": 1, "app_commit": "t", "devices": []}),
            ):
                tab = MouseTabWidget(start_background=False)
                self.assertFalse(tab._telemetry_cfg.enabled)
                self.assertEqual(tab._btn_telemetry_2d.text(), "Telemetría: OFF")
                self.assertEqual(tab._gunsmith._btn_telemetry.text(), "Telemetría: OFF")

                dlg = MouseTelemetryDialog(tab)
                self.assertFalse(dlg._chk_optin.isChecked())
                dlg._chk_optin.setChecked(True)
                app.processEvents()
                self.assertTrue((tmp / "xbox-antidrift-telemetry.json").exists())
                saved = json.loads((tmp / "xbox-antidrift-telemetry.json").read_text(encoding="utf-8"))
                self.assertTrue(saved["enabled"])
                dlg.close()
                tab.shutdown()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMouseProfilesAndLayoutCleanup(unittest.TestCase):
    def test_strict_profile_sanitization_and_model_clamping(self) -> None:
        from antidrift.mouse.profiles import (
            MouseProfileStore,
            load_mouse_profile_store,
            save_mouse_profile_store,
        )
        from antidrift.mouse.registry import get_mouse_model_spec
        from antidrift.mouse.x8se import LEFT_CLICK_TRIPLET, X8SEMouseConfig, load_x8se_config

        tmp = Path(tempfile.mkdtemp(prefix="antidrift_mprof_"))
        try:
            pfile = tmp / "mouse_profiles.json"
            # Manually corrupted / dangerous values in JSON must clamp strictly without crashing
            pfile.write_text(
                json.dumps(
                    {
                        "active_id": "loco",
                        "profiles": [
                            {
                                "id": "loco",
                                "name": "Perfil Corrupto",
                                "dpi_stages": ["abc", -500, 9999999, True, None, 1600, 800, 800],
                                "dpi_enabled": [False, False, False, False, False, False, False, False],
                                "active_dpi_stage": 99,
                                "polling_rate_hz": 123456,
                                "debounce_ms": -50,
                                "sleep_minutes": 999,
                                "light_mode": 42,
                                "light_brightness": 0,
                                "angle_snap": "not_bool",
                                "button_actions": ["disabled", "disabled", "hacker_cmd", "back", "forward", "dpi_loop"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            store = load_mouse_profile_store(pfile)
            prof = store.active_profile()
            self.assertEqual(prof.dpi_stages[0], 800)  # fallback for "abc"
            self.assertEqual(prof.dpi_stages[1], 50)   # clamped min
            self.assertEqual(prof.dpi_stages[2], 60000)
            self.assertTrue(any(prof.dpi_enabled[:6]))
            self.assertEqual(prof.active_dpi_stage, 8)
            self.assertEqual(prof.polling_rate_hz, 1000)
            self.assertEqual(prof.debounce_ms, 0)
            self.assertEqual(prof.sleep_minutes, 60)
            self.assertEqual(prof.light_mode, 11)
            self.assertEqual(prof.light_brightness, 1)
            self.assertFalse(prof.angle_snap)
            self.assertIn("left_click", prof.button_actions)

            # Applying high-rate profile to 1K X8 SE clamps rate to 1000 Hz and max DPI to 25000
            x8_spec = get_mouse_model_spec("attack_shark_x8_se")
            x8_cfg = prof.to_x8se_config(x8_spec, X8SEMouseConfig())
            self.assertEqual(x8_cfg.polling_rate_hz, 1000)
            self.assertLessEqual(max(x8_cfg.dpi_stages), 25000)
            self.assertGreaterEqual(x8_cfg.debounce_ms, 4)
            self.assertEqual(x8_cfg.buttons[0], LEFT_CLICK_TRIPLET)

            # Hand-corrupted x8se config JSON also stays safe
            x8file = tmp / "xbox-antidrift-x8se.json"
            x8file.write_text(
                json.dumps({"polling_rate_hz": "loco", "dpi_stages": ["nan", 999999], "buttons": [[9, 9, 9]]}),
                encoding="utf-8",
            )
            loaded_x8 = load_x8se_config(x8file)
            self.assertEqual(loaded_x8.polling_rate_hz, 1000)
            self.assertEqual(loaded_x8.buttons[0], LEFT_CLICK_TRIPLET)
            self.assertLessEqual(max(loaded_x8.dpi_stages), 25000)

            # Create & delete custom profile persistence
            st2 = MouseProfileStore()
            created = st2.create_from_config("Valorant Pro", x8_cfg)
            save_mouse_profile_store(st2, pfile)
            reloaded = load_mouse_profile_store(pfile)
            self.assertEqual(reloaded.active_id, created.id)
            self.assertTrue(reloaded.delete_profile(created.id))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_gunsmith_layout_callouts_noncrossing_and_profiles_wired(self) -> None:
        from antidrift.mouse.mouse_tab import MouseTabWidget

        app = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp(prefix="antidrift_ui_lay_"))
        try:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp)}):
                tab = MouseTabWidget(start_background=False)
                tab.resize(1280, 720)
                tab.show()
                gs = tab._gunsmith
                gs._compat_dismissed = True
                gs._compat_force_open = False
                gs._update_compat_overlay_visibility()
                app.processEvents()
                gs._relayout_hud()
                gs.view2d.repaint()
                app.processEvents()

                # Redundant buttons & unused camera presets removed from HUD
                self.assertFalse(hasattr(gs, "_btn_compat_list"))
                self.assertFalse(hasattr(gs, "_btn_2d"))
                self.assertTrue(hasattr(gs, "_profile_combo"))
                self.assertGreaterEqual(gs._profile_combo.count(), 3)

                # Polling must be on the left, buttons on the right -> zero spiderweb crossing
                tgts = gs.view2d._last_targets
                ancs = gs.view2d._anchor_pts_widget
                self.assertLess(tgts["power_led"]["x"], 620)
                self.assertLess(tgts["polling"]["x"], 620)
                self.assertLess(tgts["sensor"]["x"], 620)
                self.assertGreater(tgts["dpi"]["x"], 620)
                self.assertGreater(tgts["buttons"]["x"], 620)
                self.assertGreater(tgts["colors"]["x"], 620)
                self.assertLess(ancs["polling"].x(), ancs["buttons"].x())
                self.assertLess(ancs["power_led"].y(), ancs["polling"].y())
                self.assertLess(ancs["polling"].y(), ancs["sensor"].y())
                self.assertLess(ancs["dpi"].y(), ancs["buttons"].y())
                self.assertLess(ancs["buttons"].y(), ancs["colors"].y())

                # Switching profile updates UI config safely
                idx_saver = gs._profile_combo.findData("battery_saver")
                self.assertGreaterEqual(idx_saver, 0)
                gs._profile_combo.setCurrentIndex(idx_saver)
                app.processEvents()
                self.assertEqual(tab._cfg.polling_rate_hz, 250)
                tab.hide()
                tab.shutdown()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mouse_studio_animations_clean_states(self) -> None:
        from PySide6.QtCore import QRect
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QWidget
        from antidrift.mouse import animations
        from antidrift.mouse.mouse_tab import MouseTabWidget

        app = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp(prefix="antidrift_anim_"))
        try:
            # Verify animation helpers run cleanly when animations are enabled
            parent = QWidget()
            parent.resize(800, 600)
            parent.show()
            panel = QWidget(parent)
            panel.hide()
            with mock.patch("antidrift.mouse.animations._animations_disabled", return_value=False):
                animations.animate_panel_visibility(
                    panel, True, target_rect=QRect(40, 40, 220, 120), slide_dx=20, duration_ms=40
                )
                self.assertTrue(panel.isVisible())
                for _ in range(30):
                    app.processEvents()
                    if getattr(panel, "_ad_anim_group", None) is None:
                        break
                    QTest.qWait(10)
                self.assertIsNone(getattr(panel, "_ad_anim_group", None))
                self.assertEqual(panel.geometry(), QRect(40, 40, 220, 120))
                eff = getattr(panel, "_ad_opacity_eff", None)
                self.assertIsNotNone(eff)
                self.assertFalse(eff.isEnabled())

                animations.animate_panel_visibility(
                    panel, False, target_rect=QRect(40, 40, 220, 120), slide_dx=20, duration_ms=40
                )
                for _ in range(40):
                    app.processEvents()
                    if getattr(panel, "_ad_anim_group", None) is None:
                        break
                    QTest.qWait(10)
                self.assertIsNone(getattr(panel, "_ad_anim_group", None))
                self.assertTrue(panel.isHidden())
            parent.close()

            # Verify Gunsmith + Mouse2D animation states & offscreen fallback
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp)}):
                tab = MouseTabWidget(start_background=False)
                tab.resize(1280, 720)
                tab.show()
                gs = tab._gunsmith
                gs._compat_dismissed = True
                gs._compat_force_open = False
                gs._update_compat_overlay_visibility()
                app.processEvents()

                self.assertTrue(gs._inspector_card.isHidden())
                gs.select_slot("dpi")
                app.processEvents()
                self.assertFalse(gs._inspector_card.isHidden())
                self.assertEqual(gs.view2d._shift_factor, 1.0)

                gs.select_slot("sensor")
                app.processEvents()
                self.assertFalse(gs._inspector_card.isHidden())
                self.assertEqual(gs._selected_slot, "sensor")

                gs.select_slot("")
                app.processEvents()
                self.assertTrue(gs._inspector_card.isHidden())
                self.assertEqual(gs.view2d._shift_factor, 0.0)

                gs.view2d.set_callout_lines_visible(False)
                self.assertEqual(gs.view2d._callout_progress, 0.0)
                gs.view2d.set_callout_lines_visible(True)
                self.assertEqual(gs.view2d._callout_progress, 1.0)

                tab.hide()
                tab.shutdown()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
