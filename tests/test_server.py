"""Сървърът за Electron (python3 -m ag03ctl serve --demo): протоколът от docs/protocol.md.

Всеки тест пуска отделен процес със симулирания миксер и XDG_CONFIG_HOME във временна папка.
Пуска се без миксер:  python3 -m unittest discover -s tests
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ag03ctl import dsp, service  # noqa: E402

WAIT = 10.0              # s: най-дългото чакане на отговор или събитие
MAX_MESSAGES = 20000     # предпазител: потокът с нивата е безкраен, тестът не трупа без край


def _strict_constant(name):
    raise AssertionError(f"{name} в JSON от сървъра")


class Serve:
    """Процесът на сървъра: изпраща заявки и събира всички редове от stdout."""

    def __init__(self, cfg: pathlib.Path, demo: bool = True, path_env: str | None = None, lang: str = "en"):
        env = dict(os.environ, XDG_CONFIG_HOME=str(cfg), PYTHONDONTWRITEBYTECODE="1", AG03CTL_LANG=lang)
        env.pop("AG03CTL_DEMO", None)
        if path_env is not None:
            env["PATH"] = path_env
        args = [sys.executable, "-m", "ag03ctl", "serve"] + (["--demo"] if demo else [])
        self.proc = subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.msgs: list[dict] = []
        self.times: list[float] = []
        self.bad: list[str] = []
        self.stderr = b""
        self._cv = threading.Condition()
        self._id = 0
        self._readers = [threading.Thread(target=self._read, daemon=True),
                         threading.Thread(target=self._read_err, daemon=True)]
        for t in self._readers:
            t.start()

    def _read(self):
        for raw in self.proc.stdout:
            try:
                text = raw.decode("utf-8")
                msg = json.loads(text, parse_constant=_strict_constant)
                if not isinstance(msg, dict):
                    raise ValueError("не е обект")
            except (ValueError, AssertionError) as e:
                self.bad.append(f"{e}: {raw[:200]!r}")
                continue
            with self._cv:
                self.msgs.append(msg)
                self.times.append(time.monotonic())
                self._cv.notify_all()
                if len(self.msgs) > MAX_MESSAGES:
                    self.proc.kill()
                    return

    def _read_err(self):
        self.stderr = self.proc.stderr.read()

    def send_raw(self, data: bytes):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def wait_for(self, pred, start: int = 0, timeout: float = WAIT):
        """(индекс, съобщение) на първото съобщение от start нататък, за което pred е вярно."""
        end = time.monotonic() + timeout
        i = start
        with self._cv:
            while True:
                while i < len(self.msgs):
                    if pred(self.msgs[i]):
                        return i, self.msgs[i]
                    i += 1
                left = end - time.monotonic()
                if left <= 0 or self.proc.poll() is not None and i >= len(self.msgs):
                    raise AssertionError(f"не дойде очакваното съобщение; последни: {self.msgs[-3:]}")
                self._cv.wait(min(left, 0.2))

    def mark(self) -> int:
        with self._cv:
            return len(self.msgs)

    def request(self, cmd: str, **kw) -> dict:
        self._id += 1
        rid = self._id
        start = self.mark()
        self.send_raw((json.dumps({"id": rid, "cmd": cmd, **kw}, ensure_ascii=False) + "\n").encode())
        return self.wait_for(lambda m: m.get("id") == rid and "ok" in m, start)[1]

    def ok(self, cmd: str, **kw) -> dict:
        r = self.request(cmd, **kw)
        if not r["ok"]:
            raise AssertionError(f"{cmd}: {r}")
        return r

    def event(self, name: str, pred=lambda m: True, start: int = 0, timeout: float = WAIT) -> dict:
        return self.wait_for(lambda m: m.get("event") == name and pred(m), start, timeout)[1]

    def events(self, name: str, start: int = 0) -> list[dict]:
        with self._cv:
            return [m for m in self.msgs[start:] if m.get("event") == name]

    def close(self, timeout: float = 10.0) -> int:
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for t in self._readers:
            t.join(2.0)
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except OSError:
                pass
        return self.proc.returncode


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = pathlib.Path(tmp.name)

    def start(self, wait_connected: bool = True, **kw) -> Serve:
        s = Serve(self.cfg, **kw)
        self.addCleanup(s.close)
        self.addCleanup(lambda: self.assertEqual(s.bad, [], "редове, които не са строг JSON"))
        if wait_connected:
            s.event("connected")
        return s

    # ---- hello и таблиците ---------------------------------------------------
    def test_hello_tables(self):
        s = self.start(wait_connected=False)
        r = s.ok("hello")
        self.assertEqual(r["protocol"], 1)
        self.assertIs(r["demo"], True)
        self.assertEqual((r["lang"], r["langs"]), ("en", ["en", "bg"]))
        self.assertEqual(r["settings"], {"pc_meters": False})
        t = r["tables"]
        self.assertEqual(t["fs"], 48000)
        self.assertEqual(t["bands"], ["Low", "MidLow", "MidHigh", "High"])
        self.assertEqual(len(t["freqs"]), 121)
        self.assertIn(1250.0, t["freqs"])
        self.assertEqual(len(t["hpf_freqs"]), 60)
        self.assertEqual(t["hpf_freqs"][-1], 600.0)
        self.assertEqual(t["qs"][0], 0.1)
        self.assertEqual((len(t["gains"]), t["gains"][0], t["gains"][-1]), (73, -18.0, 18.0))
        self.assertEqual(len(t["faders"]), 824)
        self.assertIsNone(t["faders"][0])                        # −∞
        self.assertEqual((t["faders"][1], t["faders"][-1]), (-138.0, 0.0))
        self.assertEqual(len(t["ratios"]), 16)
        self.assertIsNone(t["ratios"][-1])                       # ∞:1
        self.assertEqual(t["releases"][-1], 15800.0)
        self.assertEqual(t["pan"], {"min": -63, "max": 63, "step": 1})
        self.assertEqual(t["threshold"], {"min": -90, "max": 0, "step": 1})
        self.assertEqual(t["attack"], {"min": 0, "max": 100, "step": 1})
        self.assertEqual(t["comp_gain"], {"min": -74.7, "max": 18.0, "step": 0.1})
        self.assertEqual(t["band_types"]["Low"], [{"value": "peak", "label": "Peak"},
                                                  {"value": "shelf", "label": "Low shelf"}])
        self.assertEqual([x["value"] for x in t["band_types"]["MidLow"]], ["peak"])
        self.assertEqual([x["id"] for x in t["rev_types"]], ["Default", "Hall", "Room", "Stage", "factory"])
        self.assertEqual(t["rev_types"][-1]["label"], "AG03 factory")
        self.assertEqual(t["rev_times"][0], 1.0)
        self.assertEqual(t["reverb_params"]["Hall"]["RevTime"], 3.2)
        self.assertEqual(t["amp_types"][0], {"id": "E. Guitar – Clean", "label": "E. Guitar – Clean"})
        self.assertEqual(t["amp_types"][-1], {"id": "factory", "label": "AG03 factory"})
        self.assertEqual(t["custom_type"], {"id": "custom", "label": "Custom (from the mixer)"})
        self.assertEqual(t["original_preset"], {"id": "original", "names": ["original", "Оригинални настройки"],
                                                "label": "Original settings"})
        self.assertEqual(t["switches"], ["ch1_fx", "ch2_fx", "ch1_compeq", "ch2_ampsim"])
        self.assertEqual(t["to_pc_names"], {"1": "DRY CH1-2G", "2": "INPUT MIX", "3": "LOOPBACK"})
        self.assertEqual(t["meter_names"], ["ch1_in", "ch2_in", "ch1_out", "ch2_out",
                                            "fx_l", "fx_r", "master_l", "master_r"])
        self.assertIn("ch1.eq.MidHigh.freq", t["paths"])
        self.assertIn("switch.ch2_ampsim", t["paths"])

    # ---- get_state -------------------------------------------------------------
    def test_get_state(self):
        s = self.start()
        c = s.event("connected")
        self.assertEqual((c["model"], c["firmware"], c["demo"]), ("AG03", "V1.10", True))
        r = s.ok("get_state")
        self.assertIs(r["connected"], True)
        self.assertGreaterEqual(r["seq"], c["seq"])
        st = r["state"]
        self.assertNotIn("raw", st)
        self.assertEqual(st["ch1"]["hpf"], {"freq": 80.0, "on": True})
        self.assertEqual((st["ch1"]["comp"]["threshold"], st["ch1"]["comp"]["ratio"]), (-21, 2.5))
        self.assertEqual(st["switches"], {"ch1_fx": False, "ch2_fx": True, "ch1_compeq": True, "ch2_ampsim": False})
        self.assertEqual(st["panel"], {"to_pc": 3, "monitor_mute": False})
        self.assertIsNone(st["ch2"]["fx_send"])                 # фабрично −∞
        self.assertEqual(st["reverb"]["type"], "factory")       # неутрален id, не „AG03 фабрична“
        self.assertEqual(st["amp"]["type"], "factory")
        for ch in ("ch1", "ch2"):
            for b in st[ch]["eq"]["bands"].values():
                self.assertIn(b["type"], ("peak", "shelf"))
        # графиките: коефициентите са тези от dsp.design (както в gui.EqGraph)
        g = st["graph"]["ch1"]
        self.assertEqual([f["name"] for f in g["eq"]], ["hpf", "Low", "MidLow", "MidHigh", "High"])
        hpf = dsp.design(dsp.HPF2, 80.0, 0.0, dsp.HPF_Q)
        self.assertAlmostEqual(g["eq"][0]["b0"], hpf.b0, places=12)
        self.assertAlmostEqual(g["eq"][0]["a2"], hpf.a2, places=12)
        self.assertIs(g["eq"][0]["on"], True)
        self.assertAlmostEqual(g["comp"]["makeup_db"], dsp.comp_makeup_db(-21, 2.5, 1.7), places=3)
        self.assertIs(g["comp"]["active"], True)
        # в демо режим оригиналните настройки не се пазят като пресет
        self.assertEqual(s.events("first_backup"), [])
        self.assertFalse((self.cfg / "ag03ctl" / "presets").exists())

    # ---- set --------------------------------------------------------------------
    def test_set_snaps_and_broadcasts(self):
        s = self.start()
        seq0 = s.ok("get_state")["seq"]
        m = s.mark()
        r = s.ok("set", path="ch1.eq.MidHigh.freq", value=1234)
        self.assertEqual((r["path"], r["value"]), ("ch1.eq.MidHigh.freq", 1250.0))
        ev = s.event("state", start=m)
        self.assertEqual(ev["cause"], "set")
        self.assertGreater(ev["seq"], seq0)
        self.assertEqual(ev["state"]["ch1"]["eq"]["bands"]["MidHigh"]["freq"], 1250.0)
        self.assertEqual(s.ok("get_state")["state"]["ch1"]["eq"]["bands"]["MidHigh"]["freq"], 1250.0)

        self.assertEqual(s.ok("set", path="ch1.comp.gain", value=1.73)["value"], 1.7)
        self.assertEqual(s.ok("set", path="ch1.eq.Low.type", value="shelf")["value"], "shelf")
        m = s.mark()
        self.assertIsNone(s.ok("set", path="ch1.out_level", value=None)["value"])      # −∞
        self.assertIsNone(s.event("state", start=m)["state"]["ch1"]["out_level"])
        self.assertIsNone(s.ok("set", path="ch1.comp.ratio", value=None)["value"])     # ∞:1
        self.assertEqual(s.ok("set", path="reverb.dry_wet", value=-6.37)["value"], -6.35)

        for path, value, code in (("ch1.nope", 1, "unknown_path"), ("ch1.eq.MidLow.type", "shelf", "invalid_value"),
                                  ("ch1.pan", "много", "invalid_value"), ("ch1.hpf.freq", None, "invalid_value")):
            r = s.request("set", path=path, value=value)
            self.assertIs(r["ok"], False, path)
            self.assertEqual(r["code"], code, path)
            self.assertIsInstance(r["error"], str)
        self.assertEqual(s.ok("get_state")["state"]["ch1"]["eq"]["bands"]["MidLow"]["type"], "peak")

    # ---- бутони -----------------------------------------------------------------
    def test_switch(self):
        s = self.start()
        m = s.mark()
        self.assertEqual(s.ok("switch", name="ch1_fx", on=True), {"id": 1, "ok": True, "name": "ch1_fx", "on": True})
        ev = s.event("state", start=m)
        self.assertEqual(ev["cause"], "switch")
        self.assertIs(ev["state"]["switches"]["ch1_fx"], True)
        # след предпазителя кадрите от миксера също показват бутона включен
        time.sleep(1.0)
        m = s.mark()
        st = s.event("status", start=m)
        self.assertIs(st["switches"]["ch1_fx"], True)
        self.assertIs(s.ok("get_state")["state"]["switches"]["ch1_fx"], True)
        self.assertEqual(s.request("switch", name="няма", on=True)["code"], "unknown_switch")
        self.assertEqual(s.request("switch", name="ch1_fx", on="да")["code"], "invalid_param")

    def test_switch_does_not_flip_back(self):
        # Миксерът (и демото) опреснява байта с бутоните само при рестарт на потока. Докато
        # кадрите са отпреди записа, бутонът не бива да се връща назад нито за миг.
        s = self.start()
        s.ok("switch", name="ch1_fx", on=True)
        m = s.mark()
        time.sleep(2.5)
        with s._cv:
            msgs = s.msgs[m:]
        seen = [e["switches"]["ch1_fx"] for e in msgs if e.get("event") == "status"]
        seen += [e["state"]["switches"]["ch1_fx"] for e in msgs if e.get("event") == "state"]
        self.assertGreater(len(seen), 20)
        self.assertNotIn(False, seen)

    # ---- реверберация ------------------------------------------------------------
    def test_reverb_type_and_time(self):
        s = self.start()
        m = s.mark()
        s.ok("reverb_type", name="Hall")
        ev = s.event("state", start=m)
        self.assertEqual(ev["cause"], "reverb")
        self.assertEqual((ev["state"]["reverb"]["type"], ev["state"]["reverb"]["time"]), ("Hall", 3.2))
        m = s.mark()
        self.assertEqual(s.ok("reverb_time", seconds=2.3)["seconds"], 2.5)
        rv = s.event("state", start=m)["state"]["reverb"]
        self.assertEqual((rv["type"], rv["time"]), ("Default", 2.5))
        self.assertEqual(s.request("reverb_type", name="Пещера")["code"], "unknown_reverb_type")
        m = s.mark()
        s.ok("reverb_type", name="factory")
        self.assertEqual(s.event("state", start=m)["state"]["reverb"]["type"], "factory")

    # ---- пресети ------------------------------------------------------------------
    def test_presets(self):
        s = self.start()
        r = s.ok("preset_save", name="Тест")
        entry = {"name": "Тест", "label": "Тест", "original": False}
        self.assertIn(entry, r["presets"])
        self.assertTrue((self.cfg / "ag03ctl" / "presets" / "Тест.json").exists())
        self.assertIn(entry, s.ok("preset_list")["presets"])
        s.ok("set", path="ch1.comp.threshold", value=-40)
        s.ok("switch", name="ch1_fx", on=True)
        m = s.mark()
        s.ok("preset_load", name="Тест")
        ev = s.event("state", start=m)
        self.assertEqual(ev["cause"], "preset")
        self.assertEqual(ev["state"]["ch1"]["comp"]["threshold"], -21)
        self.assertIs(ev["state"]["switches"]["ch1_fx"], False)
        r = s.ok("preset_delete", name="Тест")
        self.assertNotIn("Тест", [p["name"] for p in r["presets"]])
        self.assertEqual(s.ok("preset_list")["presets"], [])
        self.assertEqual(s.request("preset_load", name="Няма такъв")["code"], "preset_not_found")
        (self.cfg / "ag03ctl" / "presets" / "Счупен.json").write_text("{не е json")
        self.assertEqual(s.request("preset_load", name="Счупен")["code"], "preset_corrupt")
        (self.cfg / "ag03ctl" / "presets" / "Счупен.json").unlink()
        self.assertEqual(s.request("preset_save", name="../лошо")["code"], "invalid_name")
        for name in ("original", "Оригинални настройки"):
            self.assertEqual(s.request("preset_save", name=name)["code"], "preset_protected")
            self.assertEqual(s.request("preset_delete", name=name)["code"], "preset_protected")

    # ---- панелът в демо режим --------------------------------------------------------
    def test_sim_panel(self):
        s = self.start()
        m = s.mark()
        s.ok("sim_panel", to_pc=1, monitor_mute=True)
        st = s.event("status", lambda e: e["to_pc"] == 1, start=m)
        self.assertIs(st["monitor_mute"], True)
        ev = s.event("state", lambda e: e["cause"] == "device", start=m)
        self.assertEqual(ev["state"]["panel"], {"to_pc": 1, "monitor_mute": True})
        s.ok("sim_panel", to_pc=2)
        self.assertIs(s.event("status", lambda e: e["to_pc"] == 2, start=m)["monitor_mute"], True)
        self.assertEqual(s.request("sim_panel", to_pc=4)["code"], "invalid_value")

    # ---- поток с нивата ------------------------------------------------------------
    def test_status_events_valid(self):
        s = self.start()
        m = s.mark()
        time.sleep(1.5)
        n = s.mark()
        stats = s.events("status", m)
        self.assertGreater(len(stats), 20)
        names = {"ch1_in", "ch2_in", "ch1_out", "ch2_out", "fx_l", "fx_r", "master_l", "master_r"}
        seen_null = False
        for e in stats:
            self.assertEqual(set(e["meters"]), names)
            for v in e["meters"].values():
                seen_null |= v is None
                self.assertTrue(v is None or (isinstance(v, float) and -200.0 < v <= 0.0), v)
            self.assertEqual(set(e["comp_gain"]), {"ch1", "ch2"})
            self.assertEqual(set(e["switches"]), {"ch1_fx", "ch2_fx", "ch1_compeq", "ch2_ampsim"})
            self.assertIn(e["to_pc"], (1, 2, 3))
            self.assertIsInstance(e["monitor_mute"], bool)
        self.assertTrue(seen_null, "−∞ трябва да е null")     # ефектът е изключен: fx_l е −∞
        # най-много 30 събития в секунда
        ts = [t for msg, t in zip(s.msgs[m:n], s.times[m:n]) if msg.get("event") == "status"]
        rate = (len(ts) - 1) / (ts[-1] - ts[0])
        self.assertLessEqual(rate, 31.0)
        # meters off спира потока, on го пуска отново
        s.ok("meters", on=False)
        time.sleep(0.1)
        m = s.mark()
        time.sleep(0.5)
        self.assertEqual(s.events("status", m), [])
        s.ok("meters", on=True)
        s.event("status", start=s.mark())

    # ---- грешни заявки --------------------------------------------------------------
    def test_bad_requests(self):
        s = self.start(wait_connected=False)
        m = s.mark()
        s.send_raw(b"{not json\n")
        r = s.wait_for(lambda x: "ok" in x, m)[1]
        self.assertEqual((r["id"], r["ok"], r["code"]), (None, False, "bad_json"))
        m = s.mark()
        s.send_raw(b'{"id": 7, "cmd": "set", "path": "ch1.pan", "value": NaN}\n')
        self.assertEqual(s.wait_for(lambda x: "ok" in x, m)[1]["code"], "bad_json")
        r = s.request("няма_такава")
        self.assertEqual((r["ok"], r["code"]), (False, "unknown_command"))
        self.assertIn("Unknown command", r["error"])
        r = s.request("set", path="ch1.pan")
        self.assertEqual(r["code"], "missing_param")
        self.assertIn("Missing parameter", r["error"])

    def test_pc_without_pactl(self):
        empty = self.cfg / "празен-path"
        empty.mkdir()
        s = self.start(wait_connected=False, path_env=str(empty))
        for cmd, kw in (("pc_get", {}), ("pc_set_volume", {"kind": "sink", "percent": 50}),
                        ("pc_set_mute", {"kind": "source", "on": True})):
            r = s.request(cmd, **kw)
            self.assertIs(r["ok"], False, cmd)
            self.assertEqual(r["code"], "pactl_missing")
            self.assertIn("pactl", r["error"])

    # ---- изход ------------------------------------------------------------------------
    def test_clean_exit_on_eof(self):
        s = self.start()
        s.ok("set", path="ch1.pan", value=10)
        t0 = time.monotonic()
        self.assertEqual(s.close(), 0)
        self.assertLess(time.monotonic() - t0, 5.0)
        demo = self.cfg / "ag03ctl" / "demo"
        last = json.loads((demo / "last.json").read_text())   # чакащият запис е направен при изхода
        self.assertEqual(last["ch1"]["pan"], 10)
        # промяната точно преди изхода е записана и в миксера, а той е затворен чисто
        words = json.loads((demo / "memory.json").read_text())["words"]
        pan = dsp.LEVEL_ADDR["Pan1"]
        self.assertEqual((words[f"0x{pan:03x}"], words[f"0x{pan + 1:03x}"]), dsp.pan_words(10))
        self.assertIn(b"serve: exit", s.stderr)

    def test_shutdown_command(self):
        s = self.start()
        self.assertIs(s.request("shutdown")["ok"], True)
        self.assertEqual(s.proc.wait(10), 0)

    # ---- език ---------------------------------------------------------------------------
    def test_set_lang_switches_messages(self):
        s = self.start()
        r = s.request("set", path="ch1.nope", value=1)
        self.assertEqual((r["code"], r["error"]), ("unknown_path", "Unknown parameter: ch1.nope"))
        r = s.ok("set_lang", lang="bg")
        self.assertEqual(r["lang"], "bg")
        self.assertEqual(r["tables"]["rev_types"][-1], {"id": "factory", "label": "AG03 фабрична"})
        self.assertEqual(r["tables"]["custom_type"]["label"], "Своя (от миксера)")
        self.assertEqual(r["tables"]["original_preset"]["label"], "Оригинални настройки")
        self.assertEqual(r["tables"]["band_types"]["High"][1]["label"], "High shelf (рафт)")
        r = s.request("set", path="ch1.nope", value=1)
        self.assertEqual((r["code"], r["error"]), ("unknown_path", "Непознат параметър: ch1.nope"))
        self.assertEqual(s.request("preset_delete", name="original")["error"], "Оригиналните настройки не се изтриват")
        self.assertEqual(s.request("set_lang", lang="de")["code"], "invalid_lang")
        self.assertEqual(s.ok("hello", lang="en")["lang"], "en")
        self.assertEqual(s.request("set", path="ch1.nope", value=1)["error"], "Unknown parameter: ch1.nope")
        self.assertEqual(s.request("hello", lang="fr")["code"], "invalid_lang")

    def test_lang_from_environment(self):
        s = self.start(lang="bg_BG.UTF-8")
        r = s.ok("hello")
        self.assertEqual(r["lang"], "bg")
        self.assertEqual(r["tables"]["amp_types"][-1]["label"], "AG03 фабричен")
        self.assertEqual(r["tables"]["rev_types"][-1]["label"], "AG03 фабрична")
        self.assertEqual(s.request("switch", name="x", on=True)["error"], "Непознат бутон: x")

    # ---- старите български стойности -----------------------------------------------------
    def test_legacy_preset_values_migrate(self):
        presets = self.cfg / "ag03ctl" / "presets"
        s = self.start()
        s.ok("preset_save", name="Стар")
        data = json.loads((presets / "Стар.json").read_text())
        self.assertEqual((data["reverb"]["type"], data["amp"]["type"]), ("factory", "factory"))
        data["reverb"]["type"], data["amp"]["type"] = "AG03 фабрична", "AG03 фабричен"   # както до 0.1.0
        (presets / "Стар.json").write_text(json.dumps(data, ensure_ascii=False))
        s.ok("reverb_type", name="Hall")
        m = s.mark()
        s.ok("preset_load", name="Стар")
        st = s.event("state", lambda e: e["cause"] == "preset", start=m)["state"]
        self.assertEqual((st["reverb"]["type"], st["amp"]["type"]), ("factory", "factory"))

    def test_legacy_original_preset_recognised(self):
        presets = self.cfg / "ag03ctl" / "presets"
        presets.mkdir(parents=True)
        s = self.start()
        s.ok("preset_save", name="Подкаст")
        (presets / "Оригинални настройки.json").write_bytes((presets / "Подкаст.json").read_bytes())
        r = s.ok("preset_list")["presets"]
        self.assertEqual(r[0], {"name": "Оригинални настройки", "label": "Original settings", "original": True})
        self.assertEqual(r[1], {"name": "Подкаст", "label": "Подкаст", "original": False})
        s.ok("preset_load", name="Оригинални настройки")
        self.assertEqual(s.request("preset_delete", name="Оригинални настройки")["code"], "preset_protected")
        self.assertTrue((presets / "Оригинални настройки.json").exists())


class EventTest(unittest.TestCase):
    def test_event_data_may_have_name_field(self):
        # first_backup носи поле „name“; на 23.12.2026 това сриваше първото свързване с миксера
        from ag03ctl import server
        sent = []
        server.Server.event(types.SimpleNamespace(send=sent.append), "first_backup",
                            name="original", label="Original settings")
        self.assertEqual(sent, [{"event": "first_backup", "name": "original", "label": "Original settings"}])


class PcLevelsTest(unittest.TestCase):
    """Нивата на компютъра (без GStreamer): ограничението до 30 в секунда и пропуснатите посоки."""

    def test_levels_throttle_and_repeat(self):
        got = []
        pc = service.PcAudio(on_levels=lambda sink, source: got.append((sink, source)))
        self.addCleanup(pc.close)
        sink, source = pc._level_cb("sink", pc._gen), pc._level_cb("source", pc._gen)
        sink([-10.0, -12.0])
        self.assertEqual(got, [([-10.0, -12.0], None)])        # източникът още няма данни
        source([-20.0])                                          # моно; веднага след това – чака
        sink([-30.0, -30.0])
        self.assertEqual(len(got), 1)
        time.sleep(0.05)
        sink([-11.0, -13.0])
        self.assertEqual(got[-1], ([-11.0, -13.0], [-20.0, -20.0]))   # пикът от прозореца
        time.sleep(0.05)
        source([-21.0, -22.0])
        self.assertEqual(got[-1], ([-11.0, -13.0], [-21.0, -22.0]))   # sink повтаря последното
        pc._stop_meters()                                        # старите нивомери вече не пращат
        time.sleep(0.05)
        sink([-1.0, -1.0])
        self.assertEqual(len(got), 3)


if __name__ == "__main__":
    unittest.main()
