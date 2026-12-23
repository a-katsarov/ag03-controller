"""Езикът на съобщенията (ag03ctl.i18n) и преходът от старите български id.

Пуска се без миксер:  python3 -m unittest discover -s tests
"""
import ast
import copy
import json
import pathlib
import string
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ag03ctl import i18n, model, sim  # noqa: E402


def msgids() -> set[str]:
    """Всички текстове в кода, подадени на _() и pgettext() (с контекста: "контекст|текст")."""
    out = set()
    for f in (ROOT / "ag03ctl").glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)):
                continue
            a = [x.value for x in n.args if isinstance(x, ast.Constant) and isinstance(x.value, str)]
            if n.func.id == "_" and a:
                out.add(a[0])
            elif n.func.id == "pgettext" and len(a) >= 2:
                out.add(f"{a[0]}|{a[1]}")
    return out


class LangTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_lang, None)

    def test_detect(self):
        env = {"AG03CTL_LANG": "", "LC_ALL": "", "LC_MESSAGES": "", "LANG": ""}
        for over, want in (({}, "en"), ({"LANG": "bg_BG.UTF-8"}, "bg"), ({"LANG": "de_DE.UTF-8"}, "en"),
                           ({"LANG": "C.UTF-8"}, "en"),
                           ({"LC_MESSAGES": "en_US.UTF-8", "LANG": "bg_BG.UTF-8"}, "en"),
                           ({"LC_ALL": "bg_BG.UTF-8", "LC_MESSAGES": "en_US.UTF-8"}, "bg"),
                           ({"AG03CTL_LANG": "en", "LC_ALL": "bg_BG.UTF-8"}, "en"),
                           ({"AG03CTL_LANG": "bg", "LANG": "en_US.UTF-8"}, "bg")):
            with mock.patch.dict("os.environ", {**env, **over}):
                self.assertEqual(i18n.detect(), want, over)

    def test_set_lang_wins_over_environment(self):
        with mock.patch.dict("os.environ", {"AG03CTL_LANG": "bg"}):
            self.assertEqual(i18n.current(), "bg")
            i18n.set_lang("en")
            self.assertEqual(i18n.current(), "en")
            self.assertEqual(i18n._("Not connected to the mixer"), "Not connected to the mixer")
            i18n.set_lang("bg")
            self.assertEqual(i18n._("Not connected to the mixer"), "Няма връзка с миксера")
            self.assertEqual(i18n._("Unknown switch: {name}", name="x"), "Непознат бутон: x")
            i18n.set_lang(None)
            self.assertEqual(i18n.current(), "bg")
        with self.assertRaises(ValueError):
            i18n.set_lang("de")

    def test_catalog_covers_every_message(self):
        ids = msgids()
        bg = i18n.CATALOG["bg"]
        self.assertGreater(len(ids), 80)
        self.assertEqual(sorted(ids - set(bg)), [], "липсва български превод")
        self.assertEqual(sorted(set(bg) - ids), [], "преводи на текстове, които вече ги няма")
        fields = lambda t: {x[1] for x in string.Formatter().parse(t) if x[1]}   # noqa: E731
        self.assertEqual([k for k, v in bg.items() if fields(k.split("|")[-1]) != fields(v)], [])

    def test_messages_from_lower_layers(self):
        i18n.set_lang("en")
        with self.assertRaises(ValueError) as cm:
            model._num("x")
        self.assertEqual(str(cm.exception), "expected a number, got 'x'")
        dev = sim.SimDevice()
        dev.close()
        with self.assertRaises(sim.DeviceError) as cm:
            dev.read_all()
        self.assertEqual((str(cm.exception), cm.exception.code), ("The demo mixer is closed", "closed"))
        i18n.set_lang("bg")
        with self.assertRaises(sim.DeviceError) as cm:
            dev.read_all()
        self.assertEqual(str(cm.exception), "Демо миксерът е затворен")

    def test_type_labels(self):
        i18n.set_lang("bg")
        self.assertEqual(model.type_label("factory"), "AG03 фабрична")
        self.assertEqual(model.type_label("factory", "amp"), "AG03 фабричен")
        self.assertEqual(model.type_label("custom"), "Своя (от миксера)")
        self.assertEqual(model.type_label("Hall"), "Hall")
        i18n.set_lang("en")
        self.assertEqual(model.type_label("factory", "amp"), "AG03 factory")


class MigrationTest(unittest.TestCase):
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
        model.set_demo(True)
        with sim.SimDevice() as dev:
            self.state = model.read_state(dev)

    def test_ids_are_neutral(self):
        self.assertEqual((self.state["reverb"]["type"], self.state["amp"]["type"]), ("factory", "factory"))
        self.assertIn("factory", model.REV_TYPES)
        self.assertIn("factory", model.AMP_TYPES)
        rec = model.recorded()
        self.assertIn("factory", rec["reverb_types"])
        self.assertIn("factory", rec["amp_presets"])
        for d in (rec["reverb_types"], rec["amp_presets"], rec["reverb_params"]):
            self.assertFalse([k for k in d if any("а" <= c <= "я" for c in k.lower())])

    def _legacy(self) -> dict:
        st = copy.deepcopy(self.state)
        st["reverb"]["type"], st["amp"]["type"] = "AG03 фабрична", "AG03 фабричен"
        return st

    def test_last_json_migrates(self):
        d = model.state_dir()
        d.mkdir(parents=True)
        (d / "last.json").write_text(json.dumps(self._legacy(), ensure_ascii=False))
        last = model.load_last()
        self.assertEqual((last["reverb"]["type"], last["amp"]["type"]), ("factory", "factory"))
        st = self._legacy()
        st["reverb"]["type"] = st["amp"]["type"] = "Своя"
        (d / "last.json").write_text(json.dumps(st, ensure_ascii=False))
        last = model.load_last()
        self.assertEqual((last["reverb"]["type"], last["amp"]["type"]), ("custom", "custom"))

    def test_preset_migrates(self):
        model.PRESET_DIR.mkdir(parents=True)
        (model.PRESET_DIR / "Стар.json").write_text(json.dumps(self._legacy(), ensure_ascii=False))
        st = model.load_preset("Стар")
        self.assertEqual((st["reverb"]["type"], st["amp"]["type"]), ("factory", "factory"))

    def test_original_preset_not_duplicated(self):
        model.set_demo(False)
        model.PRESET_DIR.mkdir(parents=True)
        legacy = model.PRESET_DIR / "Оригинални настройки.json"
        legacy.write_text("{}")
        self.assertIsNone(model.ensure_first_backup(self.state))
        self.assertEqual(model.list_presets(), ["Оригинални настройки"])
        self.assertTrue(model.is_original_preset("Оригинални настройки"))
        legacy.unlink()
        p = model.ensure_first_backup(self.state)
        self.assertEqual(p.name, "original.json")                   # новите инсталации: стабилен id
        self.assertIsNone(model.ensure_first_backup(self.state))
        self.assertEqual(model.list_presets(), ["original"])
        i18n.set_lang("bg")
        self.addCleanup(i18n.set_lang, None)
        self.assertEqual(model.preset_label("original"), "Оригинални настройки")


if __name__ == "__main__":
    unittest.main()
