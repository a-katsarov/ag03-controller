"""Декодира фабричния дъмп на AG03 и кодира обратно – думите трябва да съвпаднат побитово.

Пуска се без миксер:  python3 -m unittest discover -s tests
"""
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ag03ctl import decode, dsp, model  # noqa: E402


class RoundTrip(unittest.TestCase):
    def setUp(self):
        d = json.loads((ROOT / "backups" / "factory-dump-2026-12-22.json").read_text())
        self.mem = {int(k, 16): v for k, v in d["words"].items()}

    def test_decode_exact(self):
        st = decode.decode_all(self.mem)
        self.assertTrue(st["exact"])
        self.assertEqual(st["ch1"]["hpf"]["freq"], 80.0)
        self.assertEqual(st["ch1"]["comp"]["threshold"], -21)
        self.assertEqual(st["ch1"]["comp"]["ratio"], 2.5)

    def test_reencode_matches_memory(self):
        st = decode.decode_all(self.mem)
        st["switches"] = {}
        checked = 0
        for key in model.all_keys(st):
            for op in model.ops_for(st, key):
                w = op[1]
                dsp.check(w)
                got = tuple(self.mem[w.address + i] for i in range(len(w.words)))
                self.assertEqual(got, w.words, f"{key} @ {w.address:#05x}")
                checked += 1
        self.assertGreater(checked, 25)

    def test_makeup_gain_matches_meter(self):
        # измерено от нивомера на компресора на AG03: 5161/4096 = +2.0 dB, 6509/4096 = +4.0 dB
        self.assertAlmostEqual(dsp.comp_makeup_db(-21, 2.5, 1.7), 2.0, places=1)
        self.assertAlmostEqual(dsp.comp_makeup_db(-25, 4.0, 3.8), 4.0, places=1)

    def test_protocol_pack(self):
        from ag03ctl import protocol as P
        raw = P.build(P.CMD_INFO, P.info_payload(0x10), 0)
        self.assertEqual(raw.hex(" ").upper(), "F0 43 30 3E 1C 78 00 00 00 00 2F 10 00 00 00 00 F7")
        self.assertEqual(P.unpack7(P.pack7(bytes(range(40)))), bytes(range(40)))


if __name__ == "__main__":
    unittest.main()
