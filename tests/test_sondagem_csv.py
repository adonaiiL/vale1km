from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sondagem


def parcel(cape, cin, lcl, lfc, el):
    return {
        "cape": cape, "cin": cin, "lcl": lcl, "lfc": lfc, "el": el,
        "ncape": 0.1, "hgz": 120, "c03": 220, "c06": 350,
        "source_z": 100, "parcel_p": 99000, "parcel_T": 299, "parcel_r": 0.012,
    }


def sample_data():
    zagl = np.array([10., 5400., 11400.])
    hgt = 500.
    col = {
        "p": np.array([100000., 50000., 20000.]),
        "T": np.array([300., 270., 220.]),
        "r": np.array([0.014, 0.001, 0.0001]),
        "zagl": zagl, "zasl": zagl + hgt, "hgt": hgt,
        "u": np.array([1., 3., 5.]), "v": np.array([2., 4., 6.]),
        "w": np.array([0.1, 0.2, 0.3]), "u10": 1.0, "v10": 2.0,
        "lat": -26.91, "lon": -49.08, "letra": "A", "nome": "Adonai",
        "init": datetime(2026, 11, 24, 6), "val": datetime(2026, 11, 24, 18),
    }
    calc = {
        "SB": parcel(1800, -10, 700, 1000, 12000),
        "ML": parcel(1500, -30, 900, 1400, 11000),
        "MU": parcel(2200, -5, 600, 900, 13000),
        "mean": (4., 5.), "rm": (8., 9.), "lm": (1., 2.),
        "srh05": -12., "srh1": -30., "srh3": -150.,
        "bwd1": 5., "bwd3": 10., "bwd6": 20.,
        "bwd_eff": 18., "srh_eff": -90., "eil_depth": 800.,
        "bwd_cloud": 22., "scp": 1.2, "stp_cin": 0.5, "stp_fix": 0.7,
        "ship": 0.8, "dcape": 400., "pw": 32., "frz": 3200.,
        "g75": 6., "g85": 6.2, "g03": 7., "g36": 6.,
        "gmax": 8., "gmax_z0": 1000., "ws05": 3.,
        "cup": (1., 2.), "cdn": (3., 4.), "eil": (200., 1000.),
    }
    return col, calc


class SondagemCsvTests(unittest.TestCase):
    def test_import_csv_headers_units_and_monotonic_profile(self):
        col, calc = sample_data()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sond_A.csv"
            sondagem.exportar_csv(col, calc, str(path))
            raw = path.read_text(encoding="utf-8")
            with path.open("r", encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
        self.assertFalse(raw.startswith("\ufeff"))
        self.assertNotIn(";", raw.splitlines()[0])
        self.assertEqual(list(rows[0]), ["pres", "hght", "temp", "dwpt", "drct", "sknt"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["pres"], "1000.00")
        self.assertEqual(rows[0]["hght"], "510.0")
        self.assertEqual(rows[0]["temp"], "26.85")
        self.assertTrue(float(rows[0]["dwpt"]) <= float(rows[0]["temp"]))
        self.assertAlmostEqual(float(rows[0]["sknt"]), np.hypot(1, 2) * sondagem.KT, places=2)
        self.assertTrue(0 <= float(rows[0]["drct"]) < 360)
        heights = [float(row["hght"]) for row in rows]
        pressures = [float(row["pres"]) for row in rows]
        self.assertEqual(heights, sorted(heights))
        self.assertTrue(all(b < a for a, b in zip(pressures, pressures[1:])))
        self.assertGreaterEqual(heights[-1] - heights[0], 10000)

    def test_import_csv_uses_minus_9999_for_missing_wind(self):
        col, calc = sample_data()
        col["u"][1] = np.nan
        col["v"][1] = np.nan
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sond.csv"
            sondagem.exportar_csv(col, calc, str(path))
            with path.open("r", encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
        self.assertEqual(rows[1]["drct"], "-9999")
        self.assertEqual(rows[1]["sknt"], "-9999")

    def test_import_csv_rejects_profiles_shorter_than_10km(self):
        col, calc = sample_data()
        col["zagl"] = np.array([10., 1000., 5000.])
        col["zasl"] = col["zagl"] + 500.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "short.csv"
            with self.assertRaisesRegex(ValueError, "10 km"):
                sondagem.exportar_csv(col, calc, str(path))

    def test_full_csv_keeps_diagnostics_and_absolute_height(self):
        col, calc = sample_data()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sond_completo.csv"
            sondagem.exportar_csv_completo(col, calc, str(path))
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream, delimiter=";"))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["point_id"], "A")
        self.assertEqual(rows[0]["pressure_hPa"], "1000,00")
        self.assertEqual(rows[0]["temperature_C"], "26,85")
        self.assertEqual(rows[0]["MU_CAPE_J_kg"], "2200,000")
        self.assertEqual(rows[0]["height_MSL_m"], "510,0")
        self.assertIn("vertical_velocity_m_s", rows[0])


if __name__ == "__main__":
    unittest.main()
