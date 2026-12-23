import sys
import unittest
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import atualizar_previsao as forecast


class RadarQualityTests(unittest.TestCase):
    def test_single_pixel_is_not_rain(self):
        patch = np.full((9, 9), -99.0, dtype=np.float32)
        patch[4, 4] = 45.0
        result = forecast.coherent_reflectivity(patch)
        self.assertFalse(result["echo"])
        self.assertEqual(result["pixels"], 1)

    def test_coherent_echo_is_detected(self):
        patch = np.full((9, 9), -99.0, dtype=np.float32)
        patch[3:5, 3:5] = 28.0
        result = forecast.coherent_reflectivity(patch)
        self.assertTrue(result["echo"])
        self.assertTrue(result["coherent"])

    def test_radar_must_match_sdc_sc_and_requested_station(self):
        accepted = {
            "id": "radar-lontras-cappi",
            "properties": {"owner": "SDC/SC", "radar": "Lontras"},
        }
        wrong_network = {
            "id": "radar-lontras-cappi",
            "properties": {"owner": "CEMADEN", "radar": "Lontras"},
        }
        wrong_station = {
            "id": "radar-unknown-cappi",
            "properties": {"owner": "SDC/SC", "radar": "Outra estação"},
        }
        self.assertTrue(forecast.radar_allowed(accepted))
        self.assertFalse(forecast.radar_allowed(wrong_network))
        self.assertFalse(forecast.radar_allowed(wrong_station))


class ForecastRulesTests(unittest.TestCase):
    def payload(self, now, code=0):
        local = now.astimezone(forecast.LOCAL_TZ).replace(tzinfo=None)
        base = local.replace(minute=0, second=0, microsecond=0)
        times = [(base + timedelta(hours=i)).isoformat(timespec="minutes") for i in range(10)]
        return {
            "hourly": {
                "time": times,
                "weather_code": [code] * len(times),
                "precipitation_probability": [0] * len(times),
                "precipitation": [0] * len(times),
                "rain": [0] * len(times),
                "showers": [0] * len(times),
                "cloud_cover": [5] * len(times),
                "is_day": [1] * len(times),
            }
        }

    def test_stale_radar_never_overrides_forecast(self):
        now = datetime(2026, 12, 23, 2, 10, tzinfo=timezone.utc)
        radar = {"rain_confirmed": True, "radar_fresh": False}
        slots = forecast.forecast_slots(self.payload(now), now, radar, None)
        self.assertEqual(slots[0]["icon"], "clear")

    def test_fresh_confirmed_radar_overrides_current_symbol(self):
        now = datetime(2026, 12, 23, 2, 10, tzinfo=timezone.utc)
        radar = {"rain_confirmed": True, "radar_fresh": True}
        slots = forecast.forecast_slots(self.payload(now), now, radar, None)
        self.assertEqual(slots[0]["icon"], "rain")

    def test_forecast_has_current_hour_plus_six_hours(self):
        now = datetime(2026, 12, 23, 2, 10, tzinfo=timezone.utc)
        slots = forecast.forecast_slots(self.payload(now), now, {}, None)
        self.assertEqual(len(slots), 7)
        self.assertEqual([s["time_label"] for s in slots], ["Agora", "+1 h", "+2 h", "+3 h", "+4 h", "+5 h", "+6 h"])

    def test_forecast_requests_two_days_to_cover_after_midnight(self):
        from unittest.mock import patch
        city = {"lat": -26.9, "lon": -49.0}
        with patch.object(forecast, "get_json", return_value={}) as mocked:
            forecast.fetch_forecast(city)
        self.assertEqual(mocked.call_args.kwargs["params"]["forecast_days"], 2)

    def test_simepar_does_not_treat_http_last_modified_as_scan_time(self):
        from unittest.mock import Mock, patch
        from PIL import Image

        image_buffer = io.BytesIO()
        Image.new("RGB", (12, 12), (0, 0, 0)).save(image_buffer, format="JPEG")
        response = Mock()
        response.headers = {"Last-Modified": "Tue, 22 Dec 2026 23:15:00 GMT"}
        response.content = image_buffer.getvalue()
        response.raise_for_status.return_value = None
        now = datetime(2026, 12, 23, 2, 19, tzinfo=timezone.utc)

        with patch.object(forecast.session, "get", return_value=response):
            result = forecast.analyze_simepar(now)

        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(result["age_min"])
        self.assertIn("horário da varredura não validado", result["detail"])

    def test_morro_da_igreja_is_accepted_under_decea(self):
        item = {
            "id": "radar-morroigreja-cappi",
            "properties": {"owner": "DECEA", "radar": "MorroIgreja"},
        }
        self.assertTrue(forecast.radar_allowed(item))

    def test_morro_da_igreja_rejects_unexpected_operator(self):
        item = {
            "id": "radar-morroigreja-cappi",
            "properties": {"owner": "CEMADEN", "radar": "MorroIgreja"},
        }
        self.assertFalse(forecast.radar_allowed(item))

    def test_lontras_and_joinville_still_require_sdc_sc(self):
        for station in ("Lontras", "Joinville"):
            with self.subTest(station=station):
                item = {"id": "radar-" + station.lower(),
                        "properties": {"owner": "SDC/SC", "radar": station}}
                wrong = {"id": "radar-" + station.lower(),
                         "properties": {"owner": "DECEA", "radar": station}}
                self.assertTrue(forecast.radar_allowed(item))
                self.assertFalse(forecast.radar_allowed(wrong))

    def test_weather_codes_and_precipitation(self):
        self.assertEqual(forecast.symbol_for(0, 0, 0, 0, 0, 0, 1), "clear")
        self.assertEqual(forecast.symbol_for(3, 0, 0, 0, 0, 95, 1), "cloudy")
        self.assertEqual(forecast.symbol_for(61, 0.4, 90, 0.4, 0, 90, 1), "rain")
        self.assertEqual(forecast.symbol_for(95, 0, 0, 0, 0, 10, 1), "storm")


if __name__ == "__main__":
    unittest.main()
