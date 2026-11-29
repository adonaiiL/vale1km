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


class SondagemCsvTests(unittest.TestCase):
    def test_exports_profile_and_parcel_diagnostics(self):
        col = {
            "p": np.array([100000., 90000., 80000.]), "T": np.array([300., 294., 288.]),
            "r": np.array([0.014, 0.010, 0.007]), "zagl": np.array([10., 900., 1900.]),
            "u": np.array([1., 3., 5.]), "v": np.array([2., 4., 6.]),
            "w": np.array([0.1, 0.2, 0.3]), "u10": 1.0, "v10": 2.0,
            "lat": -26.91, "lon": -49.08, "letra": "A", "nome": "Adonai",
            "init": datetime(2026, 11, 24, 6), "val": datetime(2026, 11, 24, 18),
        }
        c = {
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
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sond_A_2026112418.csv"
            sondagem.exportar_csv(col, c, str(path))
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream, delimiter=";"))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["point_id"], "A")
        self.assertEqual(rows[0]["pressure_hPa"], "1000,00")
        self.assertEqual(rows[0]["temperature_C"], "26,85")
        self.assertEqual(rows[0]["wind_speed_kt"], "4,35")
        self.assertEqual(rows[0]["MU_CAPE_J_kg"], "2200,000")
        self.assertEqual(rows[-1]["height_AGL_m"], "1900,0")
        self.assertIn("vertical_velocity_m_s", rows[0])

    def test_missing_diagnostics_export_as_empty_cells(self):
        col = {
            "p": np.array([100000.]), "T": np.array([290.]), "r": np.array([0.005]),
            "zagl": np.array([10.]), "u": np.array([0.]), "v": np.array([0.]),
            "w": np.array([np.nan]), "u10": 0., "v10": 0.,
            "lat": -26., "lon": -49., "letra": "P", "nome": "Ponto",
            "init": datetime(2026, 11, 24, 6), "val": datetime(2026, 11, 24, 18),
        }
        missing = {key: np.nan for key in ("cape", "cin", "lcl", "lfc", "el", "ncape", "hgz", "c03", "c06", "source_z", "parcel_p", "parcel_T", "parcel_r")}
        c = {"SB": missing, "ML": missing, "MU": missing}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.csv"
            sondagem.exportar_csv(col, c, str(path))
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                row = next(csv.DictReader(stream, delimiter=";"))
        self.assertEqual(row["MU_CAPE_J_kg"], "")
        self.assertEqual(row["vertical_velocity_m_s"], "")


if __name__ == "__main__":
    unittest.main()
