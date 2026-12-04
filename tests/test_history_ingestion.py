from __future__ import annotations

import io
import sys
import tempfile
import types
import unittest
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts.atualizar_historico_inmet import download_archive, parse_station_csv


class InmetHistoricalParserTests(unittest.TestCase):
    def test_legacy_layout_with_dash_date_colon_hour_and_missing_sentinel(self):
        sample = """REGIAO: S
UF: SC
ESTACAO: INDAIAL
CODIGO (WMO): A817
LATITUDE: -26.897
LONGITUDE: -49.233
ALTITUDE: 80.0
DATA DE FUNDACAO: 01/01/2006
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm);TEMPERATURA DO AR - BULBO SECO, HORARIA (°C);UMIDADE RELATIVA DO AR, HORARIA (%)
2018-02-03;00:00;1.2;-9999;80
2018-02-03;01:00;0.0;24.5;79
"""
        parsed = parse_station_csv(sample, "INMET_S_SC_A817_INDAIAL.CSV")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["id"], "A817")
        self.assertEqual(parsed["name"], "INDAIAL")
        self.assertEqual(len(parsed["records"]), 2)
        first = int(datetime(2018, 2, 3, 0, tzinfo=timezone.utc).timestamp())
        self.assertEqual(parsed["records"][first]["precipitation_mm"], 1.2)
        self.assertNotIn("air_temperature_c", parsed["records"][first])
        self.assertEqual(parsed["records"][first]["relative_humidity_pct"], 80.0)

    def test_modern_layout_with_slash_date_compact_hour_and_blank_missing(self):
        sample = """REGIAO: S
UF: SC
ESTACAO: INDAIAL
CODIGO (WMO): A817
LATITUDE: -26.897
LONGITUDE: -49.233
ALTITUDE: 80.0
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm);TEMPERATURA DO AR - BULBO SECO, HORARIA (°C);VENTO, VELOCIDADE HORARIA (m/s)
2026/10/31;2300;0.0;23.5;1.8
2026/10/31;2330;;23.0;
"""
        parsed = parse_station_csv(sample, "INMET_S_SC_A817_INDAIAL.CSV")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        stamp = int(datetime(2026, 10, 31, 23, tzinfo=timezone.utc).timestamp())
        self.assertEqual(parsed["records"][stamp]["air_temperature_c"], 23.5)
        self.assertEqual(parsed["records"][stamp]["wind_speed_ms"], 1.8)

    def test_stations_from_different_regions_of_sc_are_included(self):
        stations = [
            ("FLORIANOPOLIS", "A806", -27.60, -48.55),
            ("CHAPECO", "A848", -27.10, -52.60),
            ("MAFRA", "A860", -26.12, -49.80),
            ("ARARANGUA", "A867", -28.95, -49.49),
        ]
        for name, code, lat, lon in stations:
            with self.subTest(station=name):
                sample = f"""REGIAO: S
UF: SC
ESTACAO: {name}
CODIGO (WMO): {code}
LATITUDE: {lat}
LONGITUDE: {lon}
ALTITUDE: 5
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm)
2026/10/31;2300;1.0
"""
                parsed = parse_station_csv(sample, f"INMET_S_SC_{code}_{name}.CSV")
                self.assertIsNotNone(parsed)
                assert parsed is not None
                self.assertEqual(parsed["uf"], "SC")
                self.assertEqual(parsed["id"], code)

    def test_impossible_coordinates_are_rejected(self):
        sample = """REGIAO: S
UF: SC
ESTACAO: ESTACAO INVALIDA
CODIGO (WMO): A899
LATITUDE: -127.60
LONGITUDE: -48.55
ALTITUDE: 5
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm)
2026/10/31;2300;1.0
"""
        diagnostics = Counter()
        self.assertIsNone(parse_station_csv(sample, "INMET_S_SC_A899_INVALIDA.CSV", diagnostics))
        self.assertEqual(diagnostics["coordinates_invalid"], 1)

    def test_uf_is_fallback_to_official_filename_when_metadata_is_missing(self):
        sample = """REGIAO: S
ESTACAO: INDAIAL
CODIGO (WMO): A817
LATITUDE: -26.897
LONGITUDE: -49.233
ALTITUDE: 80.0
DATA DE FUNDACAO: 01/01/2006
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm)
2018-02-03;00:00;1.2
"""
        parsed = parse_station_csv(sample, "INMET_S_SC_A817_INDAIAL_01-01-2000_A_31-12-2018.CSV")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["uf"], "SC")
        self.assertEqual(parsed["id"], "A817")

    def test_full_state_name_in_uf_metadata_is_normalized(self):
        sample = """REGIAO: S
UF: Santa Catarina
ESTACAO: INDAIAL
CODIGO (WMO): A817
LATITUDE: -26.897
LONGITUDE: -49.233
ALTITUDE: 80.0
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm)
2018-02-03;00:00;1.2
"""
        parsed = parse_station_csv(sample, "INMET_S_SC_A817_INDAIAL.CSV")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["uf"], "SC")

    def test_conflicting_metadata_and_filename_uf_is_rejected(self):
        sample = """REGIAO: S
UF: PR
ESTACAO: INDAIAL
CODIGO (WMO): A817
LATITUDE: -26.897
LONGITUDE: -49.233
ALTITUDE: 80.0
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm)
2018-02-03;00:00;1.2
"""
        diagnostics = Counter()
        self.assertIsNone(
            parse_station_csv(
                sample,
                "INMET_S_SC_A817_INDAIAL.CSV",
                diagnostics,
            )
        )
        self.assertEqual(diagnostics["uf_metadata_filename_mismatch"], 1)

    def test_official_zip_header_uses_semicolon_after_colon_and_decimal_comma(self):
        sample = """REGIAO:; S
UF:; SC
ESTACAO:; INDAIAL
CODIGO (WMO):; A817
LATITUDE:; -26,897
LONGITUDE:; -49,233
ALTITUDE:; 80,0
DATA DE FUNDACAO:; 01/01/2006
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm);TEMPERATURA DO AR - BULBO SECO, HORARIA (°C)
2018-02-03;00:00;1,2;24,5
"""
        diagnostics = Counter()
        parsed = parse_station_csv(sample, "INMET_S_SC_A817_INDAIAL_01-01-2018_A_31-12-2018.CSV", diagnostics)
        self.assertIsNotNone(parsed, diagnostics)
        assert parsed is not None
        self.assertEqual(parsed["id"], "A817")
        self.assertEqual(parsed["uf"], "SC")
        self.assertAlmostEqual(parsed["lat"], -26.897)
        self.assertAlmostEqual(parsed["lon"], -49.233)
        first = int(datetime(2018, 2, 3, 0, tzinfo=timezone.utc).timestamp())
        self.assertEqual(parsed["records"][first]["precipitation_mm"], 1.2)
        self.assertEqual(parsed["records"][first]["air_temperature_c"], 24.5)

    def test_non_santa_catarina_station_is_ignored(self):
        sample = """REGIAO: S
UF: PR
ESTACAO: CURITIBA
CODIGO (WMO): A807
LATITUDE: -25.43
LONGITUDE: -49.27
ALTITUDE: 900
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm)
2026/10/31;2300;1.0
"""
        diagnostics = Counter()
        self.assertIsNone(parse_station_csv(sample, "INMET_S_PR_A807_CURITIBA.CSV", diagnostics))
        self.assertEqual(diagnostics["not_santa_catarina"], 1)


class InmetDownloadRetryTests(unittest.TestCase):
    def test_retries_when_stream_is_interrupted_mid_download(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("sample.csv", "valid data")
        valid_zip = stream.getvalue()

        class RequestException(Exception):
            pass

        class Response:
            def __init__(self, broken):
                self.broken = broken
                self.headers = {"Content-Length": str(len(valid_zip))}

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def raise_for_status(self):
                return None

            def iter_content(self, chunk_size):
                if self.broken:
                    yield valid_zip[:17]
                    raise RequestException("simulated incomplete read")
                yield valid_zip

        calls = {"count": 0}

        def fake_get(*_args, **_kwargs):
            calls["count"] += 1
            return Response(broken=calls["count"] == 1)

        fake_requests = types.SimpleNamespace(
            get=fake_get,
            exceptions=types.SimpleNamespace(RequestException=RequestException),
        )

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "2012.zip"
            with patch.dict(sys.modules, {"requests": fake_requests}):
                with patch("scripts.atualizar_historico_inmet.time.sleep"):
                    result = download_archive(2012, destination)
            self.assertEqual(calls["count"], 2)
            self.assertEqual(result, destination)
            self.assertTrue(zipfile.is_zipfile(destination))
            self.assertFalse(destination.with_name("2012.zip.part").exists())


if __name__ == "__main__":
    unittest.main()
