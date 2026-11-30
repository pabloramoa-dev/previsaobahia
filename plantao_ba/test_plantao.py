import unittest
from plantao_ba.coletar import locais, tipo_hidro, sinais, TZ
import datetime as dt

class TestPlantao(unittest.TestCase):
    def test_cobertura(self):
        self.assertEqual(len({x["ibge"] for x in locais()}),417)
    def test_hidrologia(self):
        self.assertEqual(tipo_hidro("Risco de transbordamento"),"inundacao")
        self.assertEqual(tipo_hidro("Alagamento"),"alagamento")
        self.assertEqual(tipo_hidro("Tornado"),"tornado")
    def test_limiares(self):
        h=dt.datetime.now(TZ)
        a=sinais({h:{"precipitation":20,"wind_gusts_10m":60,"weather_code":96}})
        self.assertEqual({x["tipo"] for x in a},{"chuva","vento","granizo","temporal"})
