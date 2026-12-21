"""Unit tests for Operator and Odin Profiler pure helpers (no GRID Data/ needed).

    python3 -m unittest backend/test_operator.py -v
"""
import unittest

from backend import operator_engine as oe


class TestWeaponCosts(unittest.TestCase):
    # Credits (in-match currency), verified via web search 2026-12-21:
    # wiki.playvalorant.com Credits page + Dot Esports/Mobalytics tables;
    # patch 13.10 left prices unchanged.
    def test_operator_cost_4700_odin_3200(self):
        self.assertEqual(oe.WEAPON_COSTS["operator"], 4700)
        self.assertEqual(oe.WEAPON_COSTS["odin"], 3200)


class TestPossession(unittest.TestCase):
    def _items(self, *ids):
        return [{"id": i} for i in ids]

    def test_inventory_is_primary_evidence(self):
        held = oe.weapons_held(self._items("melee", "classic", "operator"), 6800)
        self.assertEqual(held, {"operator": True})

    def test_credits_corroborate_but_do_not_invent_possession(self):
        # Rifle + armor + abilities can exceed 4,700 loadout without an Operator.
        held = oe.weapons_held(self._items("melee", "vandal"), 5400)
        self.assertEqual(held, {})
        # Operator in inventory but loadout below its 4,700 price => stale flag.
        held = oe.weapons_held(self._items("operator"), 3900)
        self.assertEqual(held, {"operator": False})

    def test_odin_threshold_is_3200(self):
        self.assertEqual(oe.weapons_held(self._items("odin"), 3200), {"odin": True})
        self.assertEqual(oe.weapons_held(self._items("odin"), 3100), {"odin": False})

    def test_partial_delta_inventory_never_possesses(self):
        # Partial states carry delta fragments ([] / [spike]) — no weapon ids.
        self.assertEqual(oe.weapons_held([], 5000), {})
        self.assertEqual(oe.weapons_held(self._items("spike"), 5000), {})


class TestBucketsAndEco(unittest.TestCase):
    def test_bucket_boundaries(self):
        self.assertIsNone(oe.bucket_of(None))
        self.assertIsNone(oe.bucket_of(-0.1))   # freeze time excluded (t0 = freeze-end)
        self.assertEqual(oe.bucket_of(0.0), "0-20")
        self.assertEqual(oe.bucket_of(19.9), "0-20")
        self.assertEqual(oe.bucket_of(20.0), "20-40")
        self.assertEqual(oe.bucket_of(39.9), "20-40")
        self.assertEqual(oe.bucket_of(40.0), "40+")
        self.assertEqual(oe.bucket_of(120.0), "40+")

    def test_eco_bands(self):
        self.assertEqual(oe.eco_band(19500), "full")
        self.assertEqual(oe.eco_band(18000), "full")
        self.assertEqual(oe.eco_band(17999), "force")
        self.assertEqual(oe.eco_band(10000), "force")
        self.assertEqual(oe.eco_band(9999), "eco")
        self.assertEqual(oe.eco_band(None), "unknown")

    def test_normalize_patch_and_eco(self):
        self.assertEqual(oe.normalize_patch_label("Current patch (13.x)"), "13.x")
        self.assertEqual(oe.normalize_patch_label("12.x–13.x"), "12.x-13.x")
        self.assertEqual(oe.normalize_patch_label("13.05"), "13.05")
        self.assertEqual(oe.normalize_patch_label(""), "all")
        self.assertTrue(oe.patch_window_matches("12.x-13.x", "13.02"))
        self.assertFalse(oe.patch_window_matches("12.x-13.x", "11.11"))
        self.assertEqual(oe.normalize_eco("Full-buy rounds only"), "full")
        self.assertEqual(oe.normalize_eco("Force-buy rounds"), "force")
        self.assertEqual(oe.normalize_eco("Eco / half-buy rounds"), "eco")
        self.assertIsNone(oe.normalize_eco("All buy types"))


class TestRepresentativeAndProjection(unittest.TestCase):
    def _s(self, t, x, y, source="full"):
        return {"t_sec": t, "x": x, "y": y, "source": source}

    def test_representative_is_earliest_in_bucket(self):
        samples = [self._s(5, 100, 0), self._s(0, 0, 0, "full_freeze_end"), self._s(25, 9, 9)]
        rep = oe.representative(samples, "0-20")
        self.assertEqual((rep["x"], rep["t_sec"]), (0, 0))
        self.assertEqual(oe.representative(samples, "20-40")["x"], 9)
        self.assertIsNone(oe.representative(samples, "40+"))

    def test_representative_excludes_freeze_time(self):
        samples = [self._s(-3, 1, 1, "supplement"), self._s(2, 2, 2, "partial_actor")]
        self.assertEqual(oe.representative(samples, "0-20")["x"], 2)

    def test_spawn_projection_monotonic(self):
        own, enemy = (0.15, 0.5), (0.85, 0.5)
        self.assertEqual(oe.spawn_projection(0.15, 0.5, own, enemy), 0.0)
        self.assertAlmostEqual(oe.spawn_projection(0.5, 0.5, own, enemy), 0.5)
        self.assertAlmostEqual(oe.spawn_projection(0.85, 0.5, own, enemy), 1.0)
        self.assertLess(oe.spawn_projection(0.3, 0.9, own, enemy),
                        oe.spawn_projection(0.7, 0.1, own, enemy))


class TestBothWeaponAndDirection(unittest.TestCase):
    def test_weapon_list_both_expands(self):
        self.assertEqual(oe.weapon_list("both"), (["operator", "odin"], "both"))
        self.assertEqual(oe.weapon_list("odin"), (["odin"], "odin"))
        self.assertEqual(oe.weapon_list("operator"), (["operator"], "operator"))
        self.assertEqual(oe.weapon_list("nonsense"), (["operator"], "operator"))
        self.assertEqual(oe.weapon_list(""), (["operator"], "operator"))

    def test_circular_mean_dir(self):
        self.assertEqual(oe.circular_mean_dir([]), None)
        d = oe.circular_mean_dir([(1.0, 0.0), (0.0, 1.0)])
        self.assertAlmostEqual(d[0], 0.7071, places=3)
        self.assertAlmostEqual(d[1], 0.7071, places=3)
        self.assertIsNone(oe.circular_mean_dir([(1.0, 0.0), (-1.0, 0.0)]))

    def test_direction_toward(self):
        self.assertEqual(oe.direction_toward(0.5, 0.5, 0.5, 0.5), None)
        self.assertEqual(oe.direction_toward(0.5, 0.5, 1.0, 0.5), (1.0, 0.0))
        d = oe.direction_toward(0.0, 0.0, 3.0, 4.0)
        self.assertAlmostEqual(d[0], 0.6)
        self.assertAlmostEqual(d[1], 0.8)


if __name__ == "__main__":
    unittest.main()
