"""Копчетата на AMP SIM: таблиците от официалния софтуер, разпознаване, запис и пътищата amp.*.

Пуска се без миксер:  python3 -m unittest discover -s tests
"""
import pathlib
import random
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ag03ctl import amp, dsp, model, sim  # noqa: E402

# Стойностите на копчетата в трите пресета за китара, от вградените таблици на AG Controller
# (0–100; PRESENCE 0–78; OUTPUT 0–127), и HIGH/LOW, както ги записва програмата (Clean е LOW).
VOICES = {
    "E. Guitar – Clean":      dict(high=False, gain=50, master=49, treble=30, middle=50, bass=40, presence=15, output=85),
    "E. Guitar – Crunch":     dict(high=True, gain=39, master=49, treble=62, middle=23, bass=49, presence=17, output=44),
    "E. Guitar – Distortion": dict(high=True, gain=90, master=50, treble=36, middle=62, bass=20, presence=17, output=42),
}


def expected(v: dict) -> dict:
    out = {"high": v["high"]}
    for k in amp.KNOBS:
        out[k] = amp.to_value(k, v[k])
    return out


class TablesTest(unittest.TestCase):
    def test_steps(self):
        for k in ("gain", "bass", "middle", "treble", "master"):
            self.assertEqual(amp.steps(k), 101, k)
        self.assertEqual(amp.steps("presence"), 79)       # 0–78, като плъзгача на AG Controller
        self.assertEqual(amp.steps("output"), 128)

    def test_all_blocks_allowed(self):
        # всичко, което amp.apply пише, е в списъка с разрешени записи
        raw = {}
        amp.apply(raw, {"high": True, **{k: 7.3 for k in amp.KNOBS}})
        for addr, words in raw.items():
            dsp.check(dsp.DspWrite(int(addr, 16), tuple(words)))


class DecodeTest(unittest.TestCase):
    def test_official_voices(self):
        for name, v in VOICES.items():
            raw = {k: list(w) for k, w in model.recorded()["amp_presets"][name]["blocks"].items()}
            self.assertEqual(amp.decode(raw), expected(v), name)

    def test_factory_voice_is_known(self):
        raw = {k: list(w) for k, w in model.recorded()["amp_presets"]["factory"]["blocks"].items()}
        d = amp.decode(raw)
        self.assertTrue(all(d[k] is not None for k in amp.KNOBS), d)
        self.assertIs(d["high"], True)

    def test_unknown_blocks_are_none(self):
        self.assertEqual(amp.decode({})["gain"], None)
        self.assertEqual(amp.decode({"0x08c": [1, 2, 3, 4, 5, 6]})["gain"], None)

    def test_round_trip(self):
        rnd = random.Random(7)
        for _ in range(200):
            knobs = {k: rnd.randrange(0, 101) / 10 for k in amp.KNOBS}
            knobs["high"] = rnd.random() < 0.5
            raw = {}
            amp.apply(raw, knobs)
            want = {k: amp.snap(k, v) for k, v in knobs.items() if k != "high"}
            want["high"] = knobs["high"]
            self.assertEqual(amp.decode(raw), want)


class PathsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(model, "CONFIG_DIR", pathlib.Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.dev = sim.SimDevice()
        self.addCleanup(self.dev.close)
        self.state = model.read_state(self.dev)

    def test_state_has_knobs(self):
        a = self.state["amp"]
        self.assertEqual(a["type"], "factory")
        for k in amp.KNOBS:
            self.assertIsNotNone(a[k], k)

    def test_set_knob_writes_and_snaps(self):
        key = model.set_path(self.state, "amp.gain", 7.34)
        self.assertEqual(key, "raw.amp")
        self.assertEqual(self.state["amp"]["gain"], 7.3)
        self.assertEqual(self.state["raw"]["0x08c"], amp.tables()["gain"]["values"][73])
        self.assertEqual(self.state["amp"]["type"], model.CUSTOM)
        model.run_ops(self.dev, model.ops_for(self.state, key))
        self.assertEqual(model.read_state(self.dev)["amp"]["gain"], 7.3)

    def test_output_has_128_steps(self):
        model.set_path(self.state, "amp.output", 6.75)
        self.assertEqual(self.state["amp"]["output"], 6.8)
        self.assertEqual(self.state["raw"]["0x0c5"], amp.tables()["output"]["values"][86])

    def test_bass_keeps_middle(self):
        model.set_path(self.state, "amp.middle", 2.3)
        model.set_path(self.state, "amp.bass", 8.1)
        d = amp.decode(self.state["raw"])
        self.assertEqual((d["middle"], d["bass"]), (2.3, 8.1))

    def test_high_low(self):
        model.set_path(self.state, "amp.high", False)
        self.assertEqual(self.state["raw"]["0x089"], amp.tables()["high_low"]["low"])
        self.assertIs(self.state["amp"]["high"], False)

    def test_voice_sets_knobs_and_matching_knobs_find_voice(self):
        model.set_amp_type(self.state, "E. Guitar – Crunch")
        self.assertEqual({k: self.state["amp"][k] for k in ("high", *amp.KNOBS)},
                         expected(VOICES["E. Guitar – Crunch"]))
        model.set_path(self.state, "amp.gain", 5.0)
        self.assertEqual(self.state["amp"]["type"], model.CUSTOM)
        model.set_path(self.state, "amp.gain", 3.9)          # обратно на стойността на звука
        self.assertEqual(self.state["amp"]["type"], "E. Guitar – Crunch")

    def test_bad_values(self):
        with self.assertRaises(ValueError):
            model.set_path(self.state, "amp.gain", "много")
        with self.assertRaises(KeyError):
            model.set_path(self.state, "amp.volume", 3)
        model.set_path(self.state, "amp.treble", 15)          # над 10 -> 10
        self.assertEqual(self.state["amp"]["treble"], 10.0)


if __name__ == "__main__":
    unittest.main()
