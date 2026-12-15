import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import baixar_era5 as B
import era5_para_wps as E


class TestEra5Evento(unittest.TestCase):
    def test_periodo_cruza_o_mes_sem_misturar_os_dias(self):
        grade = B.instantes(datetime(2024, 1, 31, 18), datetime(2024, 2, 1, 6), 0)
        pedidos = B.pedidos(grade)
        self.assertEqual([p[0] for p in pedidos], ["202401", "202402"])
        janeiro, fevereiro = pedidos[0][1], pedidos[1][1]
        self.assertEqual(janeiro["day"], ["31"])
        self.assertEqual(fevereiro["day"], ["01"])
        self.assertNotIn("31", fevereiro["day"])
        self.assertEqual(janeiro["area"], [-19.0, -58.0, -34.0, -40.0])

    def test_rejeita_evento_que_o_era5_ainda_nao_publicou(self):
        agora = datetime(2026, 12, 11, 12)
        with self.assertRaises(SystemExit):
            B.conferir_atraso(agora - timedelta(days=1), agora)

    def test_solo_era5_vira_as_camadas_do_noah(self):
        base = np.ones((2, 2))
        st = [base * t for t in (280.0, 282.0, 284.0, 286.0)]
        sm = [base * w for w in (0.40, 0.35, 0.30, 0.25)]
        temperatura, umidade = E.solo_noah(st, sm)
        self.assertAlmostEqual(float(temperatura[0][0, 0]), 280.2142857, places=4)
        self.assertAlmostEqual(float(umidade[0][0, 0]), 0.385, places=4)
        self.assertTrue(all(0.02 <= float(c[0, 0]) <= 0.6 for c in umidade))

    def test_rodada_salva_ganha_nome_estavel_e_webp(self):
        import arquivar_rodada as A
        manifesto = {"init": "2024-10-04T12", "tempos": [
            {"utc": "2024-10-04T18", "mapas": {"rf": "rf_2024100418.png"}, "sondagens": {"A": "sond_A_2024100418.png"}, "grade": "grade_2024100418.json"},
            {"utc": "2024-10-04T21", "mapas": {"rf": "rf_2024100421.png"}, "sondagens": {}},
        ]}
        info = A.identificar(manifesto, {"fonte": "ERA5", "init": "2024-10-04T12", "janela_ini": "2024-10-04T18", "janela_fim": "2024-10-04T21"})
        self.assertEqual(info["id"], "era5-2024-10-04T12-2024-10-04T18-2024-10-04T21")
        self.assertIn("ERA5", info["rotulo"])
        self.assertTrue(A.deve_arquivar(info))
        diaria = A.identificar(manifesto, {})
        self.assertEqual(diaria["fonte"], "ICON")
        self.assertFalse(A.deve_arquivar(diaria))
        novo = A.reescrever_manifesto(manifesto, info)
        self.assertEqual(novo["tempos"][0]["mapas"]["rf"], "rf_2024100418.webp")
        self.assertEqual(novo["tempos"][0]["grade"], "grade_2024100418.json")
        self.assertEqual(manifesto["tempos"][0]["mapas"]["rf"], "rf_2024100418.png")
        diario = (ROOT / "scripts" / "rodar_wrf.sh").read_text(encoding="utf-8")
        self.assertNotIn("arquivar_rodada", diario)


        runner = (ROOT / "scripts" / "rodar_wrf.sh").read_text(encoding="utf-8")
        diario = (ROOT / ".github" / "workflows" / "vale1km.yml").read_text(encoding="utf-8")
        evento = (ROOT / "scripts" / "rodar_evento.sh").read_text(encoding="utf-8")
        self.assertIn("icon2wps.py", runner)
        self.assertNotIn("era5", runner.lower())
        self.assertNotIn("ERA5", diario)
        self.assertIn("era5_para_wps.py", evento)
        self.assertNotIn("icon2wps.py", evento)
        fluxo = (ROOT / ".github" / "workflows" / "evento-era5.yml").read_text(encoding="utf-8")
        self.assertIn("CDS_API_KEY", fluxo)
        self.assertIn("rodar_evento.sh", fluxo)
        site = (ROOT / ".github" / "workflows" / "deploy-site.yml").read_text(encoding="utf-8")
        self.assertIn("Vale1Km - evento ERA5", site)
        self.assertIn("site/evento", site)
        self.assertIn("workflows: ['Vale1Km', 'Vale1Km - evento ERA5']", site)
        progresso = (ROOT / "scripts/progresso.sh").read_text(encoding="utf-8")
        self.assertIn("${VALE1KM_PROGRESS_TAG:-vale1km}", progresso)
        self.assertIn("VALE1KM_PROGRESS_TAG: vale1km-evento", fluxo)
        self.assertNotIn("vale1km-evento", diario)
        viewer = (ROOT / "viewer.js").read_text(encoding="utf-8")
        self.assertIn("vale1km-evento", viewer)
        self.assertIn("Evento ERA5", viewer)
        self.assertIn('startswith("icon-raw-")', diario)
        self.assertIn('startswith("icon-raw-")', fluxo)


if __name__ == "__main__":
    unittest.main()
