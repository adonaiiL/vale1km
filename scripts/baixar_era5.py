#!/usr/bin/env python3
"""Vale1Km: baixa um recorte do ERA5 para reconstituir um evento antigo.

Não substitui o ICON da rodada do dia. O CDS só publica o ERA5 com alguns dias
de atraso, e a chave fica no segredo CDS_API_KEY do GitHub (não neste arquivo).

Exemplo:
  baixar_era5.py --ini 2024-10-04T15 --fim 2024-10-05T03 --spinup 6
"""
import argparse
import json
import os
import subprocess
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import dominio as D

FMT = "%Y-%m-%dT%H"
ATRASO = timedelta(days=6)
MAX_HORAS = 36
NIVEIS = ["30", "50", "70", "100", "150", "200", "250", "300", "400", "500",
          "600", "700", "800", "850", "900", "925", "950", "1000"]
PRESSAO = ["geopotential", "temperature", "u_component_of_wind", "v_component_of_wind", "relative_humidity"]
SUPERFICIE = [
    "geopotential", "surface_pressure", "mean_sea_level_pressure",
    "2m_temperature", "2m_dewpoint_temperature", "skin_temperature",
    "10m_u_component_of_wind", "10m_v_component_of_wind",
    "land_sea_mask", "snow_depth",
    "soil_temperature_level_1", "soil_temperature_level_2",
    "soil_temperature_level_3", "soil_temperature_level_4",
    "volumetric_soil_water_layer_1", "volumetric_soil_water_layer_2",
    "volumetric_soil_water_layer_3", "volumetric_soil_water_layer_4",
]


def ler_hora(texto):
    return datetime.strptime(texto, FMT)


def instantes(ini, fim, spinup):
    if fim < ini:
        raise SystemExit("Erro: o fim do evento é anterior ao início.")
    if spinup < 0 or spinup > 12:
        raise SystemExit("Erro: o spin-up precisa ficar entre 0 e 12 horas.")
    grade = []
    t = ini - timedelta(hours=spinup)
    while t <= fim:
        grade.append(t)
        t += timedelta(hours=1)
    horas = int((grade[-1] - grade[0]).total_seconds() // 3600)
    if horas < 3:
        raise SystemExit("Erro: o WRF precisa de pelo menos 3 horas.")
    if horas > MAX_HORAS:
        raise SystemExit(f"Erro: {horas} h com o spin-up passam de {MAX_HORAS} h. "
                         "O GitHub encerra a máquina em 6 h; divida o evento.")
    if grade[0].year < 1940:
        raise SystemExit("Erro: o ERA5 deste fluxo começa em 1940.")
    return grade


def conferir_atraso(fim, agora=None):
    agora = agora or datetime.now(timezone.utc).replace(tzinfo=None)
    if fim > agora - ATRASO:
        limite = (agora - ATRASO).strftime("%Y-%m-%d")
        raise SystemExit(f"Erro: o ERA5 atrasa cerca de 5 dias. Escolha um evento até {limite}.")
    if fim.year < 1940:
        raise SystemExit("Erro: o ERA5 deste fluxo começa em 1940.")


def area_vale():
    oeste, leste, sul, norte = D.RECORTE
    return [norte, oeste, sul, leste]


def pedidos(grade):
    """Um pedido por mês. O CDS aplica a lista de dias a todos os meses juntos,
    então janeiro/31 + fevereiro/01 não pode ir no mesmo pedido."""
    grupos = defaultdict(list)
    for t in grade:
        grupos[(t.year, t.month)].append(t)
    area = area_vale()
    saida = []
    for (ano, mes), horas in sorted(grupos.items()):
        base = {
            "product_type": ["reanalysis"],
            "year": [f"{ano:04d}"],
            "month": [f"{mes:02d}"],
            "day": sorted({f"{t.day:02d}" for t in horas}),
            "time": sorted({t.strftime("%H:00") for t in horas}),
            "area": area,
            "data_format": "netcdf",
            "download_format": "unarchived",
        }
        pl = dict(base, variable=PRESSAO, pressure_level=NIVEIS)
        sfc = dict(base, variable=SUPERFICIE)
        saida.append((f"{ano:04d}{mes:02d}", pl, sfc))
    return saida


def _extrair(caminho):
    dados = caminho.read_bytes()[:16]
    if dados.startswith(b"PK"):
        with zipfile.ZipFile(caminho) as z:
            nome = next(n for n in z.namelist() if n.endswith((".nc", ".grib", ".grb", ".grib2")))
            destino = caminho.with_suffix(Path(nome).suffix)
            destino.write_bytes(z.read(nome))
        caminho.unlink()
        return _extrair(destino)
    if dados.startswith(b"GRIB"):
        nc = caminho.with_suffix(".nc")
        subprocess.run(["cdo", "-f", "nc", "copy", str(caminho), str(nc)], check=True)
        return nc
    return caminho


def baixar_um(client, dataset, pedido, destino):
    destino.parent.mkdir(parents=True, exist_ok=True)
    client.retrieve(dataset, pedido, str(destino))
    return _extrair(destino)


def juntar(partes, destino):
    if len(partes) == 1:
        partes[0].replace(destino)
        return
    subprocess.run(["cdo", "-O", "mergetime", *map(str, partes), str(destino)], check=True)


def gravar_manifesto(grade, ini, spinup, caminho):
    doc = {
        "init": ini.strftime(FMT),
        "fonte": "ERA5",
        "horarios_utc": [t.strftime(FMT) for t in grade],
        "passos": [int((t - grade[0]).total_seconds() // 3600) for t in grade],
        "spinup_h": spinup,
    }
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(doc, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ini", required=True, help="início do evento, AAAA-MM-DDTHH (UTC)")
    ap.add_argument("--fim", required=True, help="fim do evento, AAAA-MM-DDTHH (UTC)")
    ap.add_argument("--spinup", type=int, default=6)
    ap.add_argument("--saida", default="dados/era5")
    ap.add_argument("--manifesto", default="dados/manifesto.json")
    a = ap.parse_args()
    ini, fim = ler_hora(a.ini), ler_hora(a.fim)
    conferir_atraso(fim)
    grade = instantes(ini, fim, a.spinup)
    print(f"ERA5 de {grade[0]:%Y-%m-%d %HZ} a {grade[-1]:%Y-%m-%d %HZ} "
          f"({len(grade)} horários, spin-up {a.spinup} h). Área {area_vale()}.")
    try:
        import cdsapi
    except ImportError:
        sys.exit("Erro: falta o pacote cdsapi. No GitHub ele é instalado pelo workflow do evento.")
    if not os.path.isfile(os.path.expanduser("~/.cdsapirc")):
        sys.exit("Erro: falta ~/.cdsapirc. No GitHub, cadastre o segredo CDS_API_KEY "
                 "(token pessoal em https://cds.climate.copernicus.eu/profile) "
                 "e aceite a licença do ERA5 na página do conjunto de dados.")
    client = cdsapi.Client(quiet=True)
    pasta = Path(a.saida)
    partes_pl, partes_sfc = [], []
    for selo, pl, sfc in pedidos(grade):
        print(f"Pedindo {selo} ao CDS (a fila do Copernicus pode levar vários minutos)...")
        partes_pl.append(baixar_um(client, "reanalysis-era5-pressure-levels", pl, pasta / f"pl_{selo}.download"))
        partes_sfc.append(baixar_um(client, "reanalysis-era5-single-levels", sfc, pasta / f"sfc_{selo}.download"))
    juntar(partes_pl, pasta / "pl.nc")
    juntar(partes_sfc, pasta / "sfc.nc")
    gravar_manifesto(grade, ini, a.spinup, Path(a.manifesto))
    print(f"ERA5 pronto: {pasta / 'pl.nc'} e {pasta / 'sfc.nc'}.")


if __name__ == "__main__":
    main()
