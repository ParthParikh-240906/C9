"""Unit tests for Utility Engine coordinate alignment and tactical shape geometry.

Runs without the licensed GRID Data/ folder (uses maps.json + minimap PNGs only):
    python3 -m unittest backend/test_utility_alignment.py -v
"""
import math
import unittest

from backend import engine, geometry

MAPS_13 = [
    "haven", "lotus", "split", "ascent", "pearl", "bind", "sunset",
    "icebox", "fracture", "corrode", "breeze", "abyss", "summit",
]
ABILITIES_9 = [
    "trapwire", "spycam", "cyber-cage", "alarmbot", "turret",
    "trademark", "shear", "toxic-screen", "sonic-sensor",
]


class TestUtilityAlignment(unittest.TestCase):
    def test_all_13_maps_calibrated_with_labels(self):
        calibs = geometry.load_map_calibs()
        for slug in MAPS_13:
            self.assertIn(slug, calibs, f"Missing map calibration: {slug}")
            c = calibs[slug]
            self.assertIsNotNone(c.get("xMultiplier"))
            self.assertIsNotNone(c.get("yMultiplier"))
            self.assertIsNotNone(c.get("xScalarToAdd"))
            self.assertIsNotNone(c.get("yScalarToAdd"))
            self.assertAlmostEqual(abs(c["xMultiplier"]), abs(c["yMultiplier"]), places=9)
            labels = c.get("labels") or []
            sites = [l for l in labels if l["kind"] == "site"]
            spawns = [l for l in labels if l["kind"] == "spawn"]
            expected_sites = 3 if slug in ("haven", "lotus") else 2
            self.assertEqual(len(sites), expected_sites, f"{slug} site count")
            self.assertEqual(len(spawns), 2, f"{slug} spawn count")
            for l in labels:
                self.assertGreater(l["u"], 0.0)
                self.assertLess(l["u"], 1.0)
                self.assertGreater(l["v"], 0.0)
                self.assertLess(l["v"], 1.0)

    def test_known_world_coordinates_align_to_sites(self):
        # Haven A Site callout (world x=6309.3, y=-9225.7) should land near top-center A Site
        u, v = geometry.world_to_minimap("haven", 6309.3, -9225.7)
        self.assertTrue(0.30 < u < 0.48 and 0.08 < v < 0.25, f"Haven A Site got ({u}, {v})")
        self.assertEqual(geometry.nearest_callout("haven", u, v), "A Site")

        # Bind Attacker Spawn (x=161.6, y=77.5) -> bottom center; Defender Spawn (x=14641.9, y=-1017.7) -> top center
        au, av = geometry.world_to_minimap("bind", 161.6, 77.5)
        du, dv = geometry.world_to_minimap("bind", 14641.9, -1017.7)
        self.assertGreater(av, 0.85)
        self.assertLess(dv, 0.20)
        self.assertTrue(0.45 < au < 0.65 and 0.45 < du < 0.60)

    def test_all_9_ability_shapes_reconstruct_cleanly(self):
        # Real Haven C Garage playable coordinate
        x, y = -200.0, -7800.0
        expected_kinds = {
            "trapwire": "tripwire",
            "toxic-screen": "toxic-screen",
            "shear": "wall-trap",
            "turret": "cone",
            "spycam": "wall-cone",
            "sonic-sensor": "wall-zone",
            "alarmbot": "radius",
            "trademark": "radius",
            "cyber-cage": "radius",
        }
        for ab in ABILITIES_9:
            sh = geometry.compute_ability_shape("haven", ab, x, y, 0.6, -0.8, 0.1)
            self.assertEqual(sh["kind"], expected_kinds[ab], ab)
            self.assertTrue(0.0 <= sh["u"] <= 1.0 and 0.0 <= sh["v"] <= 1.0, (ab, sh))
            if ab in ("trapwire", "shear", "toxic-screen"):
                self.assertTrue(0.0 <= sh["u1"] <= 1.0 and 0.0 <= sh["v1"] <= 1.0)
                self.assertTrue(0.0 <= sh["u2"] <= 1.0 and 0.0 <= sh["v2"] <= 1.0)
                self.assertGreater(sh["lengthM"], 0.5)
            elif ab in ("alarmbot", "trademark", "cyber-cage"):
                self.assertGreater(sh["radiusUv"], 0.01)
            elif ab in ("turret", "spycam"):
                self.assertAlmostEqual(math.hypot(sh["du"], sh["dv"]), 1.0, places=3)
                self.assertGreater(sh["rangeUv"], 0.02)

    def test_missing_view_vector_and_unknown_map_fallback(self):
        sh1 = geometry.compute_ability_shape("haven", "trapwire", -200.0, -7800.0, None, None, None)
        self.assertEqual(sh1["kind"], "tripwire")
        sh2 = geometry.compute_ability_shape(
            "unknown-map", "toxic-screen", 500.0, 500.0, 1.0, 0.0, 0.0,
            fallback_bounds=(0.0, 0.0, 1000.0, 1000.0),
        )
        self.assertEqual(sh2["kind"], "toxic-screen")
        self.assertTrue(0.0 <= sh2["u1"] <= 1.0)

    def test_directional_dbscan_splits_distinct_toxic_screens(self):
        # 6 casts at the exact same spot: 3 aiming North (0, -1), 3 aiming East (1, 0)
        pts = [
            (1000.0, 1000.0, 0.0, -1.0),
            (1020.0, 990.0, 0.05, -0.998),
            (980.0, 1010.0, -0.05, -0.998),
            (1005.0, 1005.0, 1.0, 0.0),
            (1015.0, 995.0, 0.998, 0.06),
            (995.0, 1015.0, 0.998, -0.06),
        ]
        labels = engine.dbscan(pts, eps=400.0, min_samples=3, min_dir_dot=engine.TOXIC_SCREEN_MIN_DOT)
        self.assertEqual(len(set(labels)), 2)
        self.assertEqual(labels[0], labels[1])
        self.assertEqual(labels[1], labels[2])
        self.assertEqual(labels[3], labels[4])
        self.assertEqual(labels[4], labels[5])
        self.assertNotEqual(labels[0], labels[3])


if __name__ == "__main__":
    unittest.main()
