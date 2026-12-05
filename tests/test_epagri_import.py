from __future__ import annotations
import unittest
from scripts.importar_epagri_horaria import parse_station_csv

class EpagriHourlyImportTests(unittest.TestCase):
    def test_single_datetime_column_and_missing_sentinel(self):
        sample="""1006,Florianópolis - Cetre/Epagri,Florianópolis,-27.58,-48.51,10,
Codigo,Data Horario,TempArInst(C),Precipitacao(mm),Altura da Maré(cm)
1006,01/12/2024 00:00:00,22.38,0,9999.9,
1006,01/12/2024 01:00:00,9999.9,1.2,105.4,
"""
        parsed=parse_station_csv(sample,"dados_download1006.csv")
        self.assertEqual(parsed["id"],"EPAGRI-1006")
        self.assertEqual(parsed["raw_first_date"],"2024-12-01")
        records=parsed["records_by_year"][2024]
        self.assertEqual(len(records),2)
        self.assertEqual(records[0][1],22.38)
        self.assertIsNone(records[0][3])
        self.assertIsNone(records[1][1])
        self.assertEqual(records[1][2:], [1.2,105.4])

    def test_separate_date_and_time_columns(self):
        sample="""1016,Videira - CE_Epagri,Videira,-27.04,-51.14,828,
Codigo,Data,Horario,TempArInst(C),UmidRelMedia(%)
1016,01/12/2024,00:00:00,20.5,80
"""
        parsed=parse_station_csv(sample,"dados_download1016.csv")
        self.assertEqual(len(parsed["records_by_year"][2024]),1)
        self.assertEqual(parsed["records_by_year"][2024][0][1:], [20.5,80.0])

    def test_station_outside_sc_validation_envelope_is_rejected(self):
        sample="""1006,Local inválido,Local,-24.0,-48.51,10,
Codigo,Data Horario,TempArInst(C)
1006,01/12/2024 00:00:00,22.38
"""
        with self.assertRaisesRegex(ValueError,"fora do envelope"):
            parse_station_csv(sample,"dados_download1006.csv")

    def test_filename_code_must_match_metadata(self):
        sample="""1006,Florianópolis - Cetre/Epagri,Florianópolis,-27.58,-48.51,10,
Codigo,Data Horario,TempArInst(C)
1006,01/12/2024 00:00:00,22.38
"""
        with self.assertRaisesRegex(ValueError,"não corresponde"):
            parse_station_csv(sample,"dados_download9999.csv")

if __name__=="__main__": unittest.main()
