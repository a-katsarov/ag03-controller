"""Демо режим: симулираният миксер (sim.SimDevice) трябва да се държи като истинския.

Пуска се без миксер:  python3 -m unittest discover -s tests
"""
import contextlib
import io
import json
import math
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ag03ctl import cli, dsp, i18n, model, sim  # noqa: E402
from ag03ctl.device import Device  # noqa: E402


def setUpModule():
    i18n.set_lang("bg")      # проверките тук очакват българския текст („демо“, „Готово.“)


def tearDownModule():
    i18n.set_lang(None)


def factory_words() -> dict[int, int]:
    d = json.loads((ROOT / "backups" / "factory-dump-2026-12-22.json").read_text())
    return {int(k, 16): v for k, v in d["words"].items()}


def frames(dev, n: int):
    """n кадъра с нива (всеки придвижва симулацията с 20 ms); връща последния."""
    st = None
    for _ in range(n):
        st = dev.read_status()
    return st


class TempConfig(unittest.TestCase):
    """Пътищата на model сочат към временна папка; демо флагът се връща след теста."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = pathlib.Path(tmp.name) / "ag03ctl"
        for name, val in (("CONFIG_DIR", self.cfg), ("PRESET_DIR", self.cfg / "presets"),
                          ("BACKUP_DIR", self.cfg / "backups"), ("DEMO_DIR", self.cfg / "demo")):
            p = mock.patch.object(model, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(model.set_demo, None)
        model.set_demo(False)


class SimDeviceTest(unittest.TestCase):
    def setUp(self):
        self.dev = sim.SimDevice()
        self.addCleanup(self.dev.close)

    def test_identity(self):
        self.assertIsInstance(self.dev, Device)
        self.assertEqual(self.dev.model_name(), "AG03")
        self.assertEqual(self.dev.model, "AG03")
        self.assertEqual(self.dev.firmware(), "V1.10")
        self.assertEqual(self.dev.usbid, "0499:170d")
        self.assertEqual(self.dev.path, "демо")

    def test_demo_dump_is_factory_dump(self):
        d = json.loads(sim.DEMO_DUMP.read_text())
        self.assertEqual((d["model"], d["fw"]), ("AG03", "V1.10"))
        self.assertEqual({int(k, 16): v for k, v in d["words"].items()}, factory_words())

    def test_read_all_equals_dump(self):
        mem = factory_words()
        self.assertEqual(self.dev.read_all(), {a: mem[a] for a in range(0x2A0)})
        self.assertEqual(self.dev.read_all(len(mem)), mem)

    def test_write_then_read_back(self):
        w = dsp.DspWrite(dsp.LEVEL_ADDR["CH1.OutputLevel"], dsp.level_words("CH1.OutputLevel", -6.0))
        self.dev.write_dsp(w)
        self.assertEqual(tuple(self.dev.read_dsp(w.address, 1)), w.words)
        for op in model.ops_for(self._state_with(("ch2", "comp", "threshold"), -30), "ch2.comp"):
            self.dev.write_dsp(op[1])
            self.assertEqual(tuple(self.dev.read_dsp(op[1].address, len(op[1].words))), op[1].words)

    def _state_with(self, path, value) -> dict:
        st = model.read_state(self.dev)
        d = st
        for p in path[:-1]:
            d = d[p]
        d[path[-1]] = value
        return st

    def test_disallowed_write_raises(self):
        before = self.dev.read_all()
        with self.assertRaises(dsp.SafetyError):
            self.dev.write_dsp(dsp.DspWrite(0x205, dsp.SW_OFF))     # бутоните не се пишат в паметта
        with self.assertRaises(dsp.SafetyError):
            self.dev.write_dsp(dsp.DspWrite(dsp.LEVEL_ADDR["CH1.OutputLevel"], (0x7FFF,)))  # над +3 dB
        with self.assertRaises(dsp.SafetyError):
            self.dev.write_dsp(dsp.DspWrite(dsp.HPF_ADDR[1], (0,) * 3))  # грешен брой думи
        self.assertEqual(self.dev.read_all(), before)

    def test_read_state_factory(self):
        st = model.read_state(self.dev)
        self.assertTrue(st["exact"])
        self.assertEqual(st["ch1"]["hpf"]["freq"], 80.0)
        self.assertEqual(st["ch1"]["comp"]["threshold"], -21)
        self.assertEqual(st["ch1"]["comp"]["ratio"], 2.5)
        self.assertEqual(st["switches"], {"ch1_fx": False, "ch2_fx": True,
                                          "ch1_compeq": True, "ch2_ampsim": False})
        self.assertEqual(st["panel"], {"to_pc": 3, "monitor_mute": False})

    def test_set_switch_flips_bit_and_block(self):
        for name, addr in sim.HW_SWITCH_ADDR.items():
            for on in (True, False, True):
                self.dev.set_switch(name, on)
                st = self.dev.read_status()
                self.assertIs(st.switches[name], on, name)
                self.assertEqual(bool(st.raw_bits >> cli.SWITCHES[name] & 1), on, name)
                self.assertEqual(tuple(self.dev.read_dsp(addr, 2)), dsp.SW_ON if on else dsp.SW_OFF, name)
        with self.assertRaises(KeyError):
            self.dev.set_switch("няма_такъв", True)

    def test_set_panel(self):
        self.dev.set_panel(to_pc=1, monitor_mute=True)
        st = self.dev.read_status()
        self.assertEqual((st.to_pc, st.monitor_mute), (1, True))
        self.assertEqual(st.raw_bits & 0x80, 0)   # на миксера бит 7 е 0 при натиснат MUTE
        self.dev.set_panel(to_pc=2)
        st = self.dev.read_status()
        self.assertEqual((st.to_pc, st.monitor_mute), (2, True))
        self.dev.set_panel(monitor_mute=False)
        self.assertEqual(model.read_state(self.dev)["panel"], {"to_pc": 2, "monitor_mute": False})
        self.assertEqual(self.dev.read_status().raw_bits & 0x80, 0x80)
        with self.assertRaises(ValueError):
            self.dev.set_panel(to_pc=4)

    def test_switch_byte_latched_while_streaming(self):
        # Като AG03 MK1 (проверено на 23.12.2026): докато потокът върви, кадрите носят байта с
        # бутоните отпреди; прясно положение идва чак след спиране и пускане на потока.
        got = []
        self.dev.on_status = got.append
        self.dev.meters(True)
        self.dev.poll(0.1)
        self.dev.set_panel(to_pc=1)
        got.clear()
        self.dev.poll(0.15)
        self.assertTrue(got)
        self.assertEqual({st.to_pc for st in got}, {3})
        self.dev.meters(False)
        self.dev.meters(True)
        got.clear()
        self.dev.poll(0.15)
        self.assertTrue(got)
        self.assertEqual(got[-1].to_pc, 1)
        self.dev.meters(False)

    def test_status_frame_layout(self):
        st = self.dev.read_status()
        self.assertEqual(st.byte1, sim.STATUS_BYTE1)
        self.assertEqual(st.tail, bytes((sim.STATUS_TAIL0, st.raw_bits)))
        self.assertEqual(set(st.meters), {"ch1_in", "ch2_in", "ch1_out", "ch2_out",
                                          "fx_l", "fx_r", "master_l", "master_r"})
        self.assertEqual(set(st.comp_gain), {1, 2})

    def test_comp_gain_loud_input(self):
        # фабрично: CH1 компресор вкл., праг −21, 2.5:1, make-up +2 → при −6 dBFS усилване −7 dB
        self.dev.force_input(1, -6.0)
        self.dev.force_input(2, -3.0)
        st = frames(self.dev, 25)
        self.assertAlmostEqual(st.comp_gain[1], -7.0, delta=0.3)
        self.assertEqual(st.comp_gain[2], 0.0)            # компресорът на CH2 е изключен
        self.assertAlmostEqual(st.meters["ch1_out"], -13.0, delta=0.3)
        self.dev.set_switch("ch1_compeq", False)          # за CH1 и бутонът COMP/EQ
        self.assertEqual(self.dev.read_status().comp_gain[1], 0.0)
        self.dev.set_switch("ch1_compeq", True)
        self.assertLess(frames(self.dev, 10).comp_gain[1], -3.0)

    def test_comp_quiet_input_gets_makeup(self):
        self.dev.force_input(1, -50.0)
        self.assertAlmostEqual(frames(self.dev, 60).comp_gain[1], 2.0, delta=0.1)

    def test_comp_follows_writes(self):
        self.dev.force_input(1, -6.0)
        frames(self.dev, 10)
        st = model.read_state(self.dev)
        model.set_path(st, "ch1.comp.on", "off")
        model.run_ops(self.dev, model.ops_for(st, "ch1.comp.on"))
        self.assertEqual(frames(self.dev, 10).comp_gain[1], 0.0)
        model.set_path(st, "ch1.comp.on", "on")
        model.set_path(st, "ch1.comp.ratio", "inf")
        model.run_ops(self.dev, model.ops_for(st, "ch1.comp.on") + model.ops_for(st, "ch1.comp"))
        # ∞:1 – изходът стои на прага −21 + make-up
        self.assertAlmostEqual(frames(self.dev, 30).meters["ch1_out"],
                               -21 + dsp.comp_makeup_db(-21, math.inf, 1.7), delta=0.5)

    def test_out_level_and_pan(self):
        self.dev.force_input(1, -20.0)
        self.dev.force_input(2, -math.inf)
        st = frames(self.dev, 5)
        self.assertAlmostEqual(st.meters["master_l"], st.meters["master_r"], delta=0.1)
        self.dev.write_dsp(dsp.DspWrite(dsp.LEVEL_ADDR["Pan1"], dsp.pan_words(-63)))
        st = frames(self.dev, 10)
        self.assertGreater(st.meters["master_l"], -20.0)
        self.assertEqual(st.meters["master_r"], -math.inf)
        self.dev.write_dsp(dsp.DspWrite(dsp.LEVEL_ADDR["CH1.OutputLevel"], (0,)))
        st = frames(self.dev, 10)
        self.assertEqual(st.meters["ch1_out"], -math.inf)
        self.assertGreater(st.meters["ch1_in"], -21.0)

    def test_fx_follows_switch_and_decays(self):
        self.dev.force_input(1, -10.0)
        self.assertEqual(frames(self.dev, 10).meters["fx_l"], -math.inf)   # фабрично EFFECT CH1 изкл.
        self.dev.set_switch("ch1_fx", True)
        st = frames(self.dev, 10)
        self.assertGreater(st.meters["fx_l"], -30.0)
        self.assertGreater(st.meters["fx_r"], -30.0)
        self.dev.force_input(1, -math.inf)
        early = frames(self.dev, 5).meters["fx_l"]
        later = frames(self.dev, 40).meters["fx_l"]
        self.assertGreater(early, -math.inf)              # опашката не спира веднага
        self.assertLess(later, early - 10.0)

    def test_simulated_signals_move(self):
        lv = {"ch1_in": [], "ch2_in": []}
        for _ in range(250):                              # 5 s време на симулацията
            st = self.dev.read_status(timeout=0.5)
            for k in lv:
                lv[k].append(st.meters[k])
        speech, guitar = lv["ch1_in"], lv["ch2_in"]
        self.assertTrue(-21.0 < max(speech) <= -5.0, max(speech))   # срички −20…−6 dBFS
        self.assertLess(min(speech), -60.0)                          # паузи около −70
        self.assertTrue(-13.5 < max(guitar) <= -7.0, max(guitar))   # акорд около −10 dBFS
        self.assertLess(min(guitar), -30.0)                          # затихва между акордите

    def test_stream_rate(self):
        got = []
        self.dev.on_status = got.append
        self.dev.meters(True)
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.dev.poll(0.03)
        self.dev.meters(False)
        self.assertTrue(8 <= len(got) <= 20, len(got))    # ~50 кадъра в секунда
        n = len(got)
        self.dev.poll(0.05)
        self.assertEqual(len(got), n)

    def test_closed_device_raises(self):
        self.dev.close()
        with self.assertRaises(cli.DeviceError):
            self.dev.read_all()


class DemoModeTest(TempConfig):
    def test_flag_and_env(self):
        model.set_demo(None)
        with mock.patch.dict("os.environ", {"AG03CTL_DEMO": "1"}):
            self.assertTrue(model.demo_enabled())
        with mock.patch.dict("os.environ", {"AG03CTL_DEMO": "0"}):
            self.assertFalse(model.demo_enabled())
        model.set_demo(True)
        self.assertTrue(model.demo_enabled())

    def test_open_device_in_demo(self):
        model.set_demo(True)
        with sim.open_device() as dev:
            self.assertIsInstance(dev, sim.SimDevice)
            self.assertEqual(dev.model_name(), "AG03")

    def test_demo_state_is_separate(self):
        model.set_demo(True)
        with sim.open_device() as dev:
            st = model.read_state(dev)
        model.save_last(st)
        model.save_settings({"pc_meters": True})
        self.assertTrue((self.cfg / "demo" / "last.json").exists())
        self.assertTrue((self.cfg / "demo" / "settings.json").exists())
        self.assertFalse((self.cfg / "last.json").exists())
        self.assertFalse((self.cfg / "settings.json").exists())
        self.assertIsNone(model.ensure_first_backup(st))
        self.assertFalse(model.PRESET_DIR.exists())
        model.save_preset("Общ", st)                       # пресетите са общи
        self.assertTrue((self.cfg / "presets" / "Общ.json").exists())
        model.set_demo(False)
        self.assertIsNone(model.load_last())
        self.assertEqual(model.load_settings(), {})

    def test_memory_kept_between_runs(self):
        store = self.cfg / "demo" / "memory.json"
        w = dsp.DspWrite(dsp.LEVEL_ADDR["Rev.OutputLevel"], dsp.level_words("Rev.OutputLevel", -12.0))
        with sim.SimDevice(store=store) as dev:
            dev.write_dsp(w)
            dev.set_switch("ch2_ampsim", True)
        with sim.SimDevice(store=store) as dev:
            self.assertEqual(tuple(dev.read_dsp(w.address, 1)), w.words)
            self.assertTrue(dev.read_status().switches["ch2_ampsim"])
        with sim.SimDevice() as dev:                       # без файл – фабричната памет
            self.assertNotEqual(tuple(dev.read_dsp(w.address, 1)), w.words)

    def test_cli_demo_flag(self):
        for argv in (["--demo", "info"], ["info", "--demo"]):
            model.set_demo(None)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(argv), 0)
            self.assertIn("демо", out.getvalue())
            self.assertTrue(model.demo_enabled())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--demo", "set", "ch1.comp.threshold", "-30"]), 0)
            self.assertEqual(cli.main(["--demo", "show", "--json"]), 0)
        shown = json.loads(out.getvalue().split("Готово.\n", 1)[1])
        self.assertEqual(shown["ch1"]["comp"]["threshold"], -30)
        self.assertFalse((self.cfg / "last.json").exists())


if __name__ == "__main__":
    unittest.main()
