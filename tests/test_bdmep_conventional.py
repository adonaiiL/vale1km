import gzip
import tempfile
import unittest
from pathlib import Path

from scripts.importar_bdmep_convencional import (
    day_bitmap, merge_manifest, parse_bdmep_csv, write_station,
)

SAMPLE = """Nome: INDAIAL
Codigo Estacao: 83872
Latitude: -26,91361111
Longitude: -49,26805554
Altitude: 72,28
Situacao: Desativada
Data Inicial: 1970-10-13
Data Final: 2018-03-30
Periodicidade da Medicao: Diaria

Data Medicao;EVAPORACAO DO PICHE, DIARIA(mm);INSOLACAO TOTAL, DIARIO(h);PRECIPITACAO TOTAL, DIARIO(mm);TEMPERATURA MAXIMA, DIARIA(°C);TEMPERATURA MEDIA COMPENSADA, DIARIA(°C);TEMPERATURA MINIMA, DIARIA(°C);UMIDADE RELATIVA DO AR, MEDIA DIARIA(%);UMIDADE RELATIVA DO AR, MINIMA DIARIA(%);VENTO, VELOCIDADE MEDIA DIARIA(m/s);
2020-01-01;null;null;0;30,5;24,3;19,2;80;60;1,5;
2020-01-02;1,2;8,3;4,5;31,0;24,5;20;78;55;2,0;
2020-01-03;null;null;null;null;null;null;null;null;null;
"""


class BdmepConventionalTests(unittest.TestCase):
    def test_parses_decimal_comma_and_preserves_zero(self):
        parsed = parse_bdmep_csv(SAMPLE)
        self.assertEqual(parsed["id"], "83872")
        self.assertAlmostEqual(parsed["lat"], -26.91361111)
        self.assertEqual(len(parsed["records"]), 2)
        self.assertEqual(parsed["records"]["2020-01-01"]["precipitation_mm"], 0.0)
        self.assertEqual(parsed["records"]["2020-01-02"]["precipitation_mm"], 4.5)
        self.assertNotIn("2020-01-03", parsed["records"])

    def test_writes_daily_csv_gzip_and_manifest_bitmap(self):
        parsed = parse_bdmep_csv(SAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            years = write_station(parsed, root)
            item = years["2020"]
            self.assertEqual(item["frequency"], "daily")
            self.assertEqual(item["format"], "csv-gzip")
            with gzip.open(root / item["file"], "rt", encoding="utf-8") as stream:
                rows = stream.read().splitlines()
            self.assertEqual(len(rows), 3)
            self.assertIn("precipitation_mm", rows[0])
            self.assertIn("2020-01-01", rows[1])
            self.assertEqual(len(item["day_bitmap"]), 92)
            self.assertEqual(item["record_count"], 2)
            manifest = merge_manifest(parsed, years, root / "manifest.json")
            self.assertEqual(manifest["stations"][0]["id"], "83872")
            self.assertEqual(manifest["stations"][0]["network"], "convencional")
            self.assertEqual(manifest["years_included"], [2020])

    def test_bitmap_encodes_days_of_year(self):
        bitmap = day_bitmap(["2020-01-01", "2020-01-03", "2020-12-31"], 2020)
        def has(day_index):
            return bool(int(bitmap[day_index // 4], 16) & (1 << (3 - day_index % 4)))
        self.assertTrue(has(0))
        self.assertFalse(has(1))
        self.assertTrue(has(2))
        self.assertTrue(has(365))

    def test_accepts_station_in_western_santa_catarina_outside_vale(self):
        sample = SAMPLE.replace("-26,91361111", "-27,10000000").replace("-49,26805554", "-52,60000000")
        parsed = parse_bdmep_csv(sample)
        self.assertEqual(parsed["uf"], "SC")
        self.assertAlmostEqual(parsed["lat"], -27.1)
        self.assertAlmostEqual(parsed["lon"], -52.6)

    def test_accepts_station_in_southwestern_santa_catarina(self):
        sample = SAMPLE.replace("-26,91361111", "-28,30000000").replace("-49,26805554", "-49,90000000")
        parsed = parse_bdmep_csv(sample)
        self.assertEqual(parsed["id"], "83872")

    def test_rejects_coordinates_outside_statewide_sc_envelope(self):
        sample = SAMPLE.replace("-26,91361111", "-23,50000000").replace("-49,26805554", "-46,60000000")
        with self.assertRaisesRegex(ValueError, "fora do envelope de coordenadas de Santa Catarina"):
            parse_bdmep_csv(sample)


if __name__ == "__main__":
    unittest.main()
