from __future__ import annotations

import unittest
from datetime import datetime, timezone

from scripts.atualizar_historico_inmet import parse_station_csv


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

    def test_station_outside_regional_window_is_ignored(self):
        sample = """REGIAO: S
UF: SC
ESTACAO: FLORIANOPOLIS
CODIGO (WMO): A806
LATITUDE: -27.60
LONGITUDE: -48.55
ALTITUDE: 5
DATA;HORA UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm)
2026/10/31;2300;1.0
"""
        self.assertIsNone(parse_station_csv(sample, "INMET_S_SC_A806_FLORIANOPOLIS.CSV"))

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
        self.assertIsNone(parse_station_csv(sample, "INMET_S_PR_A807_CURITIBA.CSV"))


if __name__ == "__main__":
    unittest.main()
