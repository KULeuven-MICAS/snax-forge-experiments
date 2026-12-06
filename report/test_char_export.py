#!/usr/bin/env python3
"""report/test_char_export.py - char_export.py on the committed clock-gated rows.

  pixi run python report/test_char_export.py

The committed nangate45 CSVs are copied into a temporary results/char/ and char_export.py's main() writes char.json
there. Checked: it equals the committed char.json; flop.area_um2 is the mean of seq_area / seq_cells over the int64
points (a clock gate counts as a sequential cell, so it is below a DFFR's area); the control factor is the mean over
the 48 int64 tier-done forge points (the narrow ones, a types= set, are T7's check) of ctrl's e_dyn
over its cells x e_hold; E_ctrl is that factor x cells x cycles x e_hold; the type axis's rules (X89): copy from a
pair's point at W0, a narrow fold's slope, a narrow LinkBuffer's width, the packer's and the slicer's bits, the check points left out;
the mixed pairs each their own entry (X98).
Standard library only.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import char_export as ce  # noqa: E402
import char_table as ct  # noqa: E402

TECH = "nangate45"
DFFR_UM2 = 5.32                 # NangateOpenCellLibrary's DFFR_X1
NARROW = {"done/vecmul/forge_w8_i8", "done/dot/forge3_w32_i8"}


class TestCharExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(dir=ct.ROOT)
        cls.old = ct.CHAR
        char = Path(cls.tmp.name) / "char"
        (char / TECH).mkdir(parents=True)
        for f in ("char_synth.csv", "char_power.csv"):
            shutil.copy(cls.old / TECH / f, char / TECH / f)
        ct.CHAR = char
        with redirect_stdout(StringIO()) as out:
            ce.main()
        cls.out = out.getvalue()
        cls.j = json.loads(ce.path(TECH).read_text())
        cls.committed = (cls.old / TECH / "char.json").read_text()
        cls.points = ct.table_points()
        cls.d = ct.load(TECH, cls.points)

    @classmethod
    def tearDownClass(cls):
        ct.CHAR = cls.old
        cls.tmp.cleanup()

    def test_equals_the_committed_table(self):
        # the table's own commit is the last one touching its CSVs, which a squash merge rewrites;
        # every other field must match
        got, want = json.loads(ce.path(TECH).read_text()), json.loads(self.committed)
        self.assertRegex(got["source"].pop("snax_forge_experiments"), r"^[0-9a-f]{40}$")
        want["source"].pop("snax_forge_experiments")
        self.assertEqual(got, want)
        self.assertEqual(self.j["source"]["clk_gate"], "1")

    def test_flop_area_is_the_mean(self):
        a = [float(v["synth"]["seq_area_um2"]) / int(v["synth"]["seq_cells"]) for v in self.d.values()
             if int(v["synth"]["seq_cells"]) and ct.is64(v["params"])]
        self.assertAlmostEqual(self.j["flop"]["area_um2"], sum(a) / len(a), places=5)
        self.assertLess(self.j["flop"]["area_um2"], DFFR_UM2)   # a gate is smaller than a DFFR

    def test_flop_leak_is_the_mean(self):
        a = [ce.seq_leak_uw(v["synth"]) / int(v["synth"]["seq_cells"]) for v in self.d.values()
             if int(v["synth"]["seq_cells"]) and ct.is64(v["params"])]
        self.assertAlmostEqual(self.j["flop"]["leak_uw"], sum(a) / len(a), places=6)

    def test_block_leakage_near_dc(self):
        # comb leakage by the lanes rule plus the flops': within 15 % of DC's on every block point, the median within 1 %
        cat = ce.catalogue_at(next(iter(self.d.values()))["synth"]["snax_forge_commit"])
        errs = []
        for p in self.points:
            name, dp = p["point"], p["datapath"]
            if name not in self.d or dp in ce.STREAM or dp in ct.WIRES:
                continue
            params, _ = ce.params_of(self.d, p, cat)
            if ct.check_only(dp, params):
                continue
            est = ce.leak_at(self.j, dp, params)
            errs.append(est / float(self.d[name]["synth"]["leak_power_uw"]) - 1)
        errs.sort()
        self.assertGreater(len(errs), 50)
        self.assertLess(abs(errs[len(errs) // 2]), 0.01)
        self.assertLess(max(abs(e) for e in errs), 0.15)

    def test_counter_factor(self):
        area, hold = self.j["flop"]["area_um2"], self.j["flop"]["e_hold_fj"]
        cf = ce.counter_factor(TECH, area, hold)
        self.assertEqual(cf["n"], ce.FORGE_POINTS)
        self.assertTrue(all(p.startswith("done/") for p in cf["points"]))
        self.assertFalse(NARROW & set(cf["points"]))
        self.assertIn("done/dot/forge4_w32", cf["points"])
        for p, v in cf["points"].items():
            self.assertAlmostEqual(v, cf["e_ctrl"][p] / (cf["bits"][p] * hold / 1000), places=9)
        self.assertEqual(self.j["ctrl"]["counter_factor"], round(sum(cf["points"].values()) / cf["n"], 2))

    def test_ctrl_cells_from_seq_area(self):
        area = self.j["flop"]["area_um2"]
        with (ct.RES / "forge" / TECH / "synth_dc_modules.csv").open(newline="") as fh:
            seq = {r["point"]: float(r["seq_um2"]) for r in csv.DictReader(fh)
                   if r["path"] == "ctrl/ctrl" and r.get("clk_gate") == "1"}
        for p, n in ce.ctrl_bits(TECH, area).items():
            self.assertEqual(n, round(seq[p] / area), p)
            self.assertGreater(n, 0, p)

    def test_e_ctrl(self):
        bits, cycles = 67, 257
        want = self.j["ctrl"]["counter_factor"] * bits * cycles * self.j["flop"]["e_hold_fj"] / 1000
        self.assertAlmostEqual(ce.e_ctrl(self.j, bits, cycles), want, places=12)

    def test_gates_printed_not_failed(self):
        self.assertIn("tree/add_w8: 65 sequential cells, its bits are 64", self.out)

    def test_constants_from_the_int64_points(self):
        self.assertEqual((ce.flop_area(self.d)["n"], ce.e_load(self.d)["n"], ce.e_hold(self.d)["n"]), (21, 17, 14))

    def test_check_points_left_out(self):
        written = {(dp, json.dumps(x["params"], sort_keys=True), q.get("lanes"), q.get("depth"))
                   for dp, es in self.j["blocks"].items() for x in es for q in x["points"]}
        for p in self.points:
            key = ce.table_key(self.j, p["datapath"], p["params"])
            there = (p["datapath"], json.dumps(key, sort_keys=True), p["params"].get("lanes"), p["params"].get("depth"))
            self.assertEqual(there in written, not ct.check_only(p["datapath"], p["params"])
                             and p["datapath"] not in ct.WIRES, p["point"])

    def test_copy_from_the_pair_at_w0(self):
        params = next(p["params"] for p in self.points if p["point"] == "mac/acc_w8_i8_i32")
        at8 = ce.comb_at(self.j, "Mac", params, "comb_um2")
        self.assertAlmostEqual(ce.comb_at(self.j, "Mac", {**params, "lanes": 1}, "comb_um2"), at8 / 8, places=9)
        self.assertAlmostEqual(ce.comb_at(self.j, "Mac", {**params, "lanes": 32}, "comb_um2"), 4 * at8, places=9)

    def test_narrow_fold_slope(self):
        params = next(p["params"] for p in self.points if p["point"] == "tree/add_w8_i8_i32")
        p64 = next(p["params"] for p in self.points if p["point"] == "tree/add_w8")
        for col in ce.COMB:
            s64 = (ce.comb_at(self.j, "TreeAccumulate", {**p64, "lanes": 32}, col)
                   - ce.comb_at(self.j, "TreeAccumulate", p64, col)) / 24
            at8 = ce.comb_at(self.j, "TreeAccumulate", params, col)
            self.assertAlmostEqual(ce.comb_at(self.j, "TreeAccumulate", {**params, "lanes": 32}, col),
                                   at8 + 24 * s64 * 8 / 64, places=4)
            self.assertAlmostEqual(ce.comb_at(self.j, "TreeAccumulate", {**params, "lanes": 2}, col),
                                   at8 - 6 * s64 * 8 / 64, places=4)

    def test_narrow_link_by_width(self):
        p64 = next(p["params"] for p in self.points if p["point"] == "link/d4_w1")
        for col in ce.COMB:
            self.assertAlmostEqual(ce.comb_at(self.j, "LinkBuffer", {**p64, "dtype": "int8"}, col),
                                   ce.comb_at(self.j, "LinkBuffer", p64, col) * 8 / 64, places=9)

    def test_packer_bits(self):
        for r, t, flops in ((2, "int32", 33), (4, "int16", 50), (8, "int8", 59)):
            params = {"inLanes": 1, "laneType": t, "words": 1}
            self.assertEqual(ce.n_bits("FifoPacker", params), flops)
            w = ce.width(t)
            self.assertAlmostEqual(ce.load_bits("FifoPacker", params), (r - 1) / r * w + (r - 1).bit_length(), places=9)

    def test_mixed_pairs_own_entries(self):
        """X98: the int8 x int32 SimdLanes and Mac are each one entry at their exact inTypes, beside the int32 x int32
        one, which pair (the widest input) cannot tell apart and pair_key (both input widths) does; their commit is
        source.snax_forge_mixed."""
        for dp, name, wide in (("Mac", "mac/acc_w8_i8xi32_i32", "mac/acc_w8_i32_i32"),
                               ("SimdLanes", "lanes/mul_w1_i8xi32_i32", "lanes/mul_w1_i32_i32")):
            p = next(q["params"] for q in self.points if q["point"] == name)
            w = next(q["params"] for q in self.points if q["point"] == wide)
            (x, _), (y, _) = ce.entry_of(self.j, dp, p), ce.entry_of(self.j, dp, w)
            self.assertEqual(x["params"]["inTypes"], ["int8", "int32"])
            self.assertEqual(y["params"]["inTypes"], ["int32", "int32"])
            self.assertEqual([e["params"]["inTypes"] for e in self.j["blocks"][dp]].count(["int8", "int32"]), 1)
            self.assertEqual(ct.pair(p), ct.pair(w))
            self.assertEqual((ct.pair_key(p), ct.pair_label(p)), (((8, 32), 32), "i8xi32"))
            self.assertLess(ct.pair_key({**p, "inTypes": ["int8", "int8"], "outType": "int64"}), ct.pair_key(p))
            self.assertLess(ct.pair_key(p), ct.pair_key({**p, "inTypes": ["int16", "int16"]}))
            self.assertEqual(x["points"], [{"lanes": p["lanes"], "comb_um2": float(self.d[name]["synth"]["comb_area_um2"]),
                                            "e_comb_pj": ct.e(self.d, name, "busy", "e_comb_pj"),
                                            "leak_comb_uw": float(self.d[name]["synth"]["leak_comb_uw"])}])
        self.assertEqual(self.j["source"]["snax_forge_mixed"], self.d["mac/acc_w8_i8xi32_i32"]["synth"]["snax_forge_commit"])

    def test_scalar_forms_own_entries(self):
        """X99: each SimdLanes scalar form is one entry at its exact params (snax-forge's lookup key: None values
        dropped, lanes aside), copy over lanes, apart from the plain op at its pair; listed after the plain rows with
        its scalars in the op column; its commit is source.snax_forge_scalar."""
        forms = [q for q in self.points if q["datapath"] == "SimdLanes" and ct.scalar(q["params"])
                 and not ct.e2e1(q["params"])]
        self.assertEqual(len(forms), 7)
        for q in forms:
            p, name = q["params"], q["point"]
            x, scale = ce.entry_of(self.j, "SimdLanes", p)
            want = {k: v for k, v in p.items() if k != "lanes"}
            self.assertEqual((x["params"], x["lanes_rule"], scale), (want, "copy", 1.0))
            self.assertEqual(sum(e["params"] == want for e in self.j["blocks"]["SimdLanes"]), 1)
            self.assertEqual(x["points"], [{"lanes": 1, "comb_um2": float(self.d[name]["synth"]["comb_area_um2"]),
                                            "e_comb_pj": ct.e(self.d, name, "busy", "e_comb_pj"),
                                            "leak_comb_uw": float(self.d[name]["synth"]["leak_comb_uw"])}])
            self.assertAlmostEqual(ce.comb_at(self.j, "SimdLanes", {**p, "lanes": 8}), 8 * x["points"][0]["e_comb_pj"])
            self.assertIn(f"({ct.scalar_label(p)})", ct.op_label(p))
            self.assertEqual(ct.group(self.d[name]), ct.SCALAR)
            self.assertIsNotNone(ct.plain(self.d, name))
        self.assertEqual(ct.pair_label(forms[0]["params"]), "i64")      # one stream: its a alone
        self.assertEqual(ct.pair_label(next(q["params"] for q in forms if q["point"] == "lanes/mul_w1_i8_i32_kcsr")), "i8")
        _, rows = ct.block_rows({TECH: self.d}, "lanes")
        names = [r[0].strip("`") for r in rows]
        first = min(names.index(q["point"]) for q in forms)
        self.assertEqual(set(names[first:first + len(forms)]), {q["point"] for q in forms})   # after every plain row
        self.assertEqual(self.j["source"]["snax_forge_scalar"], self.d[forms[0]["point"]]["synth"]["snax_forge_commit"])

    def test_e2e1_forms_own_entries(self):
        """X116: requant, axpbypcz and threshold each one entry at W = 1 at its exact params and own types, copy over
        lanes, its W = 8 point not written; listed after X99's forms; source.snax_forge_e2e1; no HaloLink entry."""
        forms = [q for q in self.points if ct.e2e1(q["params"]) and q.get("group") not in ("e2e3", "e2e3b")]
        self.assertEqual(len(forms), 10)
        ones = [q for q in forms if q["params"]["lanes"] == 1]
        self.assertEqual(len(ones), 5)
        for q in ones:
            name, want = q["point"], {k: v for k, v in q["params"].items() if k != "lanes"}
            x = [e for e in self.j["blocks"]["SimdLanes"] if e["params"] == want]
            self.assertEqual(len(x), 1, name)
            self.assertEqual((x[0]["lanes_rule"], [p["lanes"] for p in x[0]["points"]]), ("copy", [1]))
            self.assertEqual(x[0]["points"][0]["e_comb_pj"], ct.e(self.d, name, "busy", "e_comb_pj"))
            self.assertEqual(ct.group(self.d[name]), ct.E2E1)
        gray = next(q["params"] for q in ones if q["params"].get("k1") == 77)
        self.assertEqual((gray["inTypes"], gray["opType"]), (["uint8"] * 3, "uint16"))   # types as measured
        self.assertEqual(ct.pair_label(gray), "u8")
        _, rows = ct.block_rows({TECH: self.d}, "lanes")
        names = [r[0].strip("`") for r in rows]
        exact = {q["point"] for q in self.points if q["datapath"] == "SimdLanes" and ct.e2e1(q["params"])}
        self.assertEqual(set(names[-len(exact):]), exact)       # with X132's, after X99's forms
        self.assertNotIn("HaloLink", self.j["blocks"])
        self.assertEqual(self.j["source"]["snax_forge_e2e1"], self.d[ones[0]["point"]]["synth"]["snax_forge_commit"])

    def test_e2e3_forms_own_entries(self):
        """X132: each SimdLanes form one entry at W = 1 at its exact params less those at their default (stages 0,
        narrowMul and the off pins), copy over lanes, recip at RECIP_STAGES alone; the folds at max each one entry at W
        = 8 and 32 with the slope between them; the Mac of int16 x int8 at its own inTypes; source.snax_forge_e2e3."""
        mine = [q for q in self.points if q.get("group") == "e2e3"]
        self.assertEqual(len(mine), 20)
        ones = [q for q in mine if q["datapath"] == "SimdLanes" and q["params"]["lanes"] == 1
                and (q["params"]["op"] != "recip" or q["params"]["stages"] == ct.RECIP_STAGES)]
        self.assertEqual(len(ones), 5)
        for q in ones:
            name = q["point"]
            want = {k: v for k, v in ct.at_default("SimdLanes", q["params"]).items() if k != "lanes"}
            self.assertNotIn("narrowMul", want)
            x = [e for e in self.j["blocks"]["SimdLanes"] if e["params"] == want]
            self.assertEqual(len(x), 1, name)
            self.assertEqual((x[0]["lanes_rule"], [p["lanes"] for p in x[0]["points"]]), ("copy", [1]))
            self.assertEqual(x[0]["points"][0]["e_comb_pj"], ct.e(self.d, name, "busy", "e_comb_pj"))
            self.assertEqual(ct.group(self.d[name]), ct.E2E3)
        recips = [e for e in self.j["blocks"]["SimdLanes"] if e["params"].get("op") == "recip"]
        self.assertEqual([e["params"]["stages"] for e in recips], [ct.RECIP_STAGES])
        for dp in ct.FOLDS:
            x = [e for e in self.j["blocks"][dp] if e["params"].get("op") == "max"]
            self.assertEqual(len(x), 1)
            at = {p["lanes"]: p for p in x[0]["points"]}
            self.assertEqual((x[0]["lanes_rule"], sorted(at)), ("slope", [8, 32]))
            for c in ce.COMB:
                self.assertAlmostEqual(x[0]["slope"][c], (at[32][c] - at[8][c]) / 24, places=5)
            p8 = next(q["params"] for q in mine if q["datapath"] == dp and q["params"]["lanes"] == 8)
            self.assertAlmostEqual(ce.comb_at(self.j, dp, {**p8, "lanes": 16}, "comb_um2"),
                                   at[8]["comb_um2"] + 8 * x[0]["slope"]["comb_um2"], places=4)
        mac = next(q for q in mine if q["datapath"] == "Mac")
        x, _ = ce.entry_of(self.j, "Mac", mac["params"])
        self.assertEqual(x["params"]["inTypes"], ["int16", "int8"])
        self.assertNotIn("narrowMul", x["params"])
        self.assertEqual(self.j["source"]["snax_forge_e2e3"], self.d[ones[0]["point"]]["synth"]["snax_forge_commit"])

    def test_e2e3b_forms_own_entries(self):
        """X133: the int16 x int8 mul and the requant with d, lo and hi from CSRs into int32 each one entry at W = 1
        at its exact params less those at their default, copy over lanes, its W = 8 point not written;
        source.snax_forge_e2e3b."""
        mine = [q for q in self.points if q.get("group") == "e2e3b"]
        self.assertEqual(len(mine), 4)
        ones = [q for q in mine if q["params"]["lanes"] == 1]
        for q in ones:
            name = q["point"]
            want = {k: v for k, v in ct.at_default("SimdLanes", q["params"]).items() if k != "lanes"}
            x = [e for e in self.j["blocks"]["SimdLanes"] if e["params"] == want]
            self.assertEqual(len(x), 1, name)
            self.assertEqual((x[0]["lanes_rule"], [p["lanes"] for p in x[0]["points"]]), ("copy", [1]))
            self.assertEqual(x[0]["points"][0]["e_comb_pj"], ct.e(self.d, name, "busy", "e_comb_pj"))
            self.assertEqual(ct.group(self.d[name]), ct.E2E3B)
        mul = next(e for e in self.j["blocks"]["SimdLanes"] if e["params"].get("inTypes") == ["int16", "int8"])
        self.assertEqual((mul["params"]["op"], mul["params"]["outType"]), ("mul", "int32"))
        rq = next(e for e in self.j["blocks"]["SimdLanes"] if e["params"].get("hiCsr"))
        self.assertEqual((rq["params"]["op"], rq["params"]["outType"], rq["params"]["dCsr"], rq["params"]["loCsr"]),
                         ("requant", "int32", True, True))
        self.assertEqual(self.j["source"]["snax_forge_e2e3b"], self.d[ones[0]["point"]]["synth"]["snax_forge_commit"])

    def test_simd_stage_bits(self):
        """A SimdLanes' flops (blocks.json's): S lanes outputs, recip's per-lane boundaries inside its divider."""
        rc = {"inTypes": ["int32"], "opType": "int32", "outType": "int32", "lanes": 1, "op": "recip"}
        self.assertEqual([ce.n_bits("SimdLanes", {**rc, "stages": s}) for s in (0, 1, 2, 4, 8)], [0, 32, 113, 275, 599])
        self.assertEqual(ce.n_bits("SimdLanes", {**rc, "op": "requant", "outType": "int8", "lanes": 8, "stages": 2}), 128)

    def test_slicer_bits(self):
        """64 + ceil(log2 d_in) + 1 flops (word, counter, full), 64 / d_in + ceil(log2 d_in) loading a pop (X94), one
        entry per lane type and lanes, its one point read whatever the lanes asked."""
        for t, n, d_in, flops in (("int32", 1, 2, 66), ("int16", 1, 4, 67), ("int16", 2, 2, 66), ("int8", 1, 8, 68),
                                  ("int8", 2, 4, 67), ("int8", 4, 2, 66)):
            params = {"words": 1, "laneType": t, "outLanes": n}
            self.assertEqual(ce.slicer_r(params), d_in)
            self.assertEqual(ce.n_bits("FifoSlicer", params), flops)
            self.assertAlmostEqual(ce.load_bits("FifoSlicer", params), 64 / d_in + (d_in - 1).bit_length(), places=9)
            (x,) = [x for x in self.j["blocks"]["FifoSlicer"] if x["params"] == params]
            self.assertEqual((x["lanes_rule"], len(x["points"]), x["points"][0]["flops"]), ("none", 1, flops))
            self.assertEqual(ce.comb_at(self.j, "FifoSlicer", {**params, "lanes": 8}), x["points"][0]["e_comb_pj"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
