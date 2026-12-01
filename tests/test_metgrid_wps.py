from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import icon2wps
import patch_wps
from metgrid_niveis import obter_num_metgrid_levels


class TestEscritaPRESSUREWPS(unittest.TestCase):
    def test_escreve_PRESSURE_em_pa_para_todos_os_niveis(self):
        niveis = [1000, 850, 500]
        T = np.full((3, 2, 4), 280.0, dtype=np.float32)
        U = np.full_like(T, 4.0)
        V = np.full_like(T, -2.0)
        RH = np.full_like(T, 70.0)
        GHT = np.broadcast_to(np.arange(3, dtype=np.float32)[:, None, None], T.shape).copy()
        lat = np.array([-27.0, -26.0])
        lon = np.array([-50.0, -49.0, -48.0, -47.0])

        with patch.object(icon2wps, "escrever_campo") as escrever:
            icon2wps.escrever_perfil_vertical(
                None, "2026-11-30_18:00:00", niveis, T, U, V, RH, GHT, lat, lon
            )

        chamadas = escrever.call_args_list
        nomes = [chamada.args[2] for chamada in chamadas]
        self.assertEqual(nomes, ["PRESSURE", "TT", "UU", "VV", "RH", "GHT"] * 3)

        chamadas_pressao = [chamada for chamada in chamadas if chamada.args[2] == "PRESSURE"]
        self.assertEqual([c.args[5] for c in chamadas_pressao], [100000.0, 85000.0, 50000.0])
        for chamada, valor in zip(chamadas_pressao, (100000.0, 85000.0, 50000.0)):
            campo = chamada.args[6]
            self.assertEqual(campo.shape, (2, 4))
            np.testing.assert_array_equal(campo, np.full((2, 4), valor, dtype=np.float32))


class TestValidacaoMetgrid(unittest.TestCase):
    def test_aceita_PERFIL_PRES_COM_NUM_METGRID_LEVELS(self):
        n = obter_num_metgrid_levels(
            {"Time": 1, "num_metgrid_levels": 18, "south_north": 12, "west_east": 15},
            {"PRES": ("Time", "num_metgrid_levels", "south_north", "west_east"),
             "TT": ("Time", "num_metgrid_levels", "south_north", "west_east")},
        )
        self.assertEqual(n, 18)

    def test_rejeita_met_em_sem_variavel_PRES(self):
        with self.assertRaisesRegex(ValueError, "não contém a variável derivada PRES"):
            obter_num_metgrid_levels(
                {"Time": 1, "num_metgrid_levels": 18},
                {"TT": ("Time", "num_metgrid_levels")},
            )

    def test_rejeita_dimensao_ausente_com_diagnostico_util(self):
        with self.assertRaisesRegex(ValueError, "escreveu PRESSURE"):
            obter_num_metgrid_levels(
                {"Time": 1, "z-dimension0018": 18, "south_north": 12, "west_east": 15},
                {"PRES": ("Time", "z-dimension0018", "south_north", "west_east"),
                 "TT": ("Time", "z-dimension0018", "south_north", "west_east")},
            )

    def test_rejeita_PRES_desvinculado_da_dimensao_vertical(self):
        with self.assertRaisesRegex(ValueError, "não usa a dimensão num_metgrid_levels"):
            obter_num_metgrid_levels(
                {"Time": 1, "num_metgrid_levels": 18},
                {"PRES": ("Time", "z-dimension0018", "south_north", "west_east")},
            )

    def test_rejeita_apenas_um_nivel(self):
        with self.assertRaisesRegex(ValueError, "pelo menos dois níveis"):
            obter_num_metgrid_levels(
                {"Time": 1, "num_metgrid_levels": 1},
                {"PRES": ("Time", "num_metgrid_levels")},
            )


class TestPatchWPS291(unittest.TestCase):
    def _make_tree(self, root: Path) -> Path:
        geogrid = root / "geogrid" / "src"
        metgrid = root / "metgrid" / "src"
        geogrid.mkdir(parents=True)
        metgrid.mkdir(parents=True)
        source = (
            "subroutine init_output_fields()\n"
            "      logical :: is_subgrid_var, sub_status\n"
            "      ifieldstatus = 0\n"
            "      nfields = 0\n"
            "      optstatus = 0\n"
            "      do while (ifieldstatus == 0)\n"
            "      end do\n"
            "end subroutine init_output_fields\n"
        )
        (geogrid / "output_module.F").write_text(source, encoding="utf-8")
        (metgrid / "output_module.F").symlink_to("../../geogrid/src/output_module.F")
        return root

    def test_applies_upstream_fix_through_metgrid_symlink(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            root = self._make_tree(Path(tmp))
            changed = patch_wps.patch_wps_tree(root)
            self.assertEqual(len(changed), 1)
            geogrid_file = root / "geogrid/src/output_module.F"
            metgrid_file = root / "metgrid/src/output_module.F"
            self.assertEqual(geogrid_file.resolve(), metgrid_file.resolve())
            content = metgrid_file.read_text(encoding="utf-8")
            self.assertIn("      optstatus = 0\n      is_subgrid_var = .false.\n      do while", content)

    def test_patch_is_idempotent(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            root = self._make_tree(Path(tmp))
            self.assertEqual(len(patch_wps.patch_wps_tree(root)), 1)
            self.assertEqual(patch_wps.patch_wps_tree(root), [])
            content = (root / "geogrid/src/output_module.F").read_text(encoding="utf-8")
            self.assertEqual(content.count("is_subgrid_var = .false."), 1)

    def test_rejects_unexpected_upstream_source_layout(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "geogrid/src").mkdir(parents=True)
            (root / "metgrid/src").mkdir(parents=True)
            source = (
                "subroutine init_output_fields()\n"
                "      logical :: is_subgrid_var, sub_status\n"
                "      ifieldstatus = 0\n"
                "      optstatus = 0\n"
                "      do while (different_condition)\n"
                "      end do\n"
                "end subroutine init_output_fields\n"
            )
            (root / "geogrid/src/output_module.F").write_text(source, encoding="utf-8")
            (root / "metgrid/src/output_module.F").symlink_to("../../geogrid/src/output_module.F")
            with self.assertRaisesRegex(ValueError, "exatamente um bloco"):
                patch_wps.patch_wps_tree(root)

    def test_inicializa_os_dois_lacos_do_wps_46(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "geogrid/src").mkdir(parents=True)
            (root / "metgrid/src").mkdir(parents=True)
            source = (
                "subroutine init_output_fields()\n"
                "      logical :: is_subgrid_var, sub_status\n"
                "      ifieldstatus = 0\n"
                "      nfields = 0\n"
                "      optstatus = 0\n"
                "      do while (ifieldstatus == 0)\n"
                "      end do\n"
                "      optstatus = 0\n"
                "      do while (ifieldstatus == 0)  !{\n"
                "      end do\n"
                "end subroutine init_output_fields\n"
            )
            (root / "geogrid/src/output_module.F").write_text(source, encoding="utf-8")
            (root / "metgrid/src/output_module.F").symlink_to("../../geogrid/src/output_module.F")
            changed = patch_wps.patch_wps_tree(root)
            self.assertEqual(len(changed), 1)
            content = (root / "geogrid/src/output_module.F").read_text(encoding="utf-8")
            self.assertEqual(content.count("is_subgrid_var = .false."), 2)
            self.assertLess(content.index("is_subgrid_var = .false."), content.index("do while"))
            self.assertEqual(patch_wps.patch_wps_tree(root), [])


if __name__ == "__main__":
    unittest.main()
