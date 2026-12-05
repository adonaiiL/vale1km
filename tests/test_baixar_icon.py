import unittest

from scripts.baixar_icon import nome_legado, rotulo_pressao, rotulo_solo


class TestIconV1(unittest.TestCase):
    def test_pressao_em_hpa(self):
        self.assertEqual(rotulo_pressao("85000"), 850)
        self.assertEqual(rotulo_pressao("3000"), 30)
        self.assertEqual(rotulo_pressao("100000"), 1000)

    def test_solo_no_rotulo_que_o_wps_ja_entende(self):
        self.assertEqual(rotulo_solo("T_SO", "0.005"), 5)
        self.assertEqual(rotulo_solo("T_SO", "0.06"), 6)
        self.assertEqual(rotulo_solo("W_SO", "0.81"), 81)
        self.assertEqual(rotulo_solo("W_SO", "7.29"), 729)

    def test_nome_legado_compativel_com_o_regrid(self):
        self.assertEqual(
            nome_legado("time-invariant", "2026120512", "HSURF"),
            "icon_global_icosahedral_time-invariant_2026120512_HSURF.grib2.bz2",
        )
        self.assertEqual(
            nome_legado("pressure-level", "2026120512", "T", 51, 850)[:-4],
            "icon_global_icosahedral_pressure-level_2026120512_051_850_T.grib2",
        )


if __name__ == "__main__":
    unittest.main()
