#!/usr/bin/env python3
"""Vale1Km: escreve o ERA5 no formato intermediário do WPS.

O namelist, os domínios e a física continuam os da rodada do dia. Aqui só muda
a origem dos campos: reanálise ERA5 em 0,25°, no recorte do vale.
"""
import argparse
import json
import os
import sys
from datetime import datetime

import numpy as np

import icon2wps as W

FONTE = "ERA5 ECMWF 0.25"
G = W.G
# Camadas do ERA5 (cm) e do Noah, as mesmas que o namelist já pede.
ERA_SOLO = [(0.0, 7.0), (7.0, 28.0), (28.0, 100.0), (100.0, 289.0)]
NOAH = W.NOAH
NOAH_NOME = W.NOAH_NOME


def solo_noah(st_era, sm_era):
    """Leva as 4 camadas do ERA5 para as 4 camadas do Noah.

    A temperatura é interpolada na profundidade do meio da camada. A umidade
    do ERA5 já está em m3/m3, então entra pela espessura, sem a conversão do ICON.
    """
    if len(st_era) < 2 or len(sm_era) < 2:
        raise ValueError("ERA5 sem camadas de solo suficientes")
    meios = np.array([(a + b) / 2.0 for a, b in ERA_SOLO[:len(st_era)]])
    st = []
    for a, b in NOAH:
        alvo = 5.0 if a == 0 else (a + b) / 2.0
        j = int(np.clip(np.searchsorted(meios, alvo) - 1, 0, len(meios) - 2))
        peso = float(np.clip((alvo - meios[j]) / (meios[j + 1] - meios[j]), 0.0, 1.0))
        st.append(st_era[j] * (1.0 - peso) + st_era[j + 1] * peso)
    sm = []
    for a, b in NOAH:
        num = np.zeros_like(sm_era[0])
        den = 0.0
        for (c0, c1), agua in zip(ERA_SOLO, sm_era):
            sobre = max(0.0, min(b, c1) - max(a, c0))
            if sobre:
                num = num + agua * sobre
                den += sobre
        sm.append(num / den if den else np.full_like(sm_era[0], 0.3))
    return st, [np.clip(x, 0.02, 0.6) for x in sm]


def _nome(ds, candidatos):
    nomes = {n.lower(): n for n in ds.variables}
    for c in candidatos:
        if c.lower() in nomes:
            return nomes[c.lower()]
    raise KeyError("não achei %s em %s" % (candidatos, sorted(ds.variables)))


def _tempo(ds):
    import netCDF4
    nome = _nome(ds, ("valid_time", "time"))
    bruto = netCDF4.num2date(ds[nome][:], ds[nome].units,
                             only_use_cftime_datetimes=False, only_use_python_datetimes=True)
    return [datetime(t.year, t.month, t.day, t.hour) for t in np.atleast_1d(bruto)]


def _eixo(ds, nomes):
    nome = _nome(ds, nomes)
    return np.array(ds[nome][:], dtype=float), nome


def _fatiar(var, **marcados):
    """Recorta pelo nome da dimensão (time, level), não pela posição."""
    idx = [slice(None)] * var.ndim
    for i, dim in enumerate(var.dimensions):
        chave = dim.lower()
        if chave in ("valid_time", "time") and "tempo" in marcados:
            idx[i] = marcados["tempo"]
        elif chave in ("pressure_level", "level", "plev", "isobaricinhpa") and "nivel" in marcados:
            idx[i] = marcados["nivel"]
    dado = var[tuple(idx)]
    if np.ma.isMaskedArray(dado):
        dado = np.ma.filled(dado.astype(float), np.nan)
    else:
        dado = np.array(dado, dtype=float)
    dado = np.squeeze(dado)
    dado[np.abs(dado) > 1e15] = np.nan
    return dado


def _grade(lat, lon, campo):
    if lat[0] > lat[-1]:
        lat = lat[::-1]
        campo = np.flip(campo, axis=-2)
    if lon[0] > lon[-1]:
        lon = lon[::-1]
        campo = np.flip(campo, axis=-1)
    return lat, lon, campo


def _unidade_metros(var):
    texto = str(getattr(var, "units", "")).lower().replace(" ", "")
    return "m2" not in texto and "m**2" not in texto and texto not in ("", "unknown")


def converter(pl, sfc, horarios, saida):
    import netCDF4
    os.makedirs(saida, exist_ok=True)
    with netCDF4.Dataset(pl) as atmosfera, netCDF4.Dataset(sfc) as superficie:
        tempos = _tempo(atmosfera)
        lat, _ = _eixo(atmosfera, ("latitude", "lat"))
        lon, _ = _eixo(atmosfera, ("longitude", "lon"))
        pressao, _ = _eixo(atmosfera, ("pressure_level", "level", "plev"))
        if pressao.size and float(np.nanmax(pressao)) > 2000:
            pressao = pressao / 100.0
        ordem = np.argsort(pressao)[::-1]
        niveis = [float(pressao[i]) for i in ordem]
        t_sfc = _tempo(superficie)
        nomes_pl = {c: _nome(atmosfera, opcoes) for c, opcoes in {
            "z": ("z", "geopotential"),
            "t": ("t", "temperature"),
            "u": ("u", "u_component_of_wind"),
            "v": ("v", "v_component_of_wind"),
            "r": ("r", "relative_humidity"),
        }.items()}
        nomes_sfc = {}
        for chave, opcoes in {
            "z": ("z", "geopotential"),
            "sp": ("sp", "surface_pressure"),
            "msl": ("msl", "mean_sea_level_pressure"),
            "t2m": ("t2m", "2m_temperature"),
            "d2m": ("d2m", "2m_dewpoint_temperature"),
            "skt": ("skt", "skin_temperature"),
            "u10": ("u10", "10m_u_component_of_wind"),
            "v10": ("v10", "10m_v_component_of_wind"),
            "lsm": ("lsm", "land_sea_mask"),
            "sd": ("sd", "snow_depth"),
        }.items():
            try:
                nomes_sfc[chave] = _nome(superficie, opcoes)
            except KeyError:
                if chave in ("z", "sp", "msl", "t2m", "u10", "v10", "lsm"):
                    raise
        st_nomes, sm_nomes = [], []
        for i in range(1, 5):
            st_nomes.append(_nome(superficie, (f"stl{i}", f"soil_temperature_level_{i}")))
            sm_nomes.append(_nome(superficie, (f"swvl{i}", f"volumetric_soil_water_layer_{i}")))
        if "sd" in nomes_sfc:
            unidade_sd = str(getattr(superficie[nomes_sfc["sd"]], "units", "")).lower()
            neve_kg = "kg" in unidade_sd
        else:
            neve_kg = False
        z_sfc_altura = _unidade_metros(superficie[nomes_sfc["z"]])
        z_pl_altura = _unidade_metros(atmosfera[nomes_pl["z"]])
        escritos = []
        for hora in horarios:
            ip = tempos.index(hora)
            i_s = t_sfc.index(hora)
            cubos = {}
            for chave, nome in nomes_pl.items():
                fatias = []
                for k in ordem:
                    fatias.append(_fatiar(atmosfera[nome], tempo=ip, nivel=int(k)))
                cubo = np.stack(fatias)
                _, _, cubo = _grade(lat, lon, cubo)
                cubos[chave] = cubo
            la, lo = lat, lon
            if la[0] > la[-1]:
                la = la[::-1]
            if lo[0] > lo[-1]:
                lo = lo[::-1]
            T, U, V, RH = (W.preencher_vertical(cubos[k].copy()) for k in ("t", "u", "v", "r"))
            FI = cubos["z"] if z_pl_altura else cubos["z"] / G
            for k in range(FI.shape[0]):
                FI[k] = W.preencher_vizinho(FI[k])
            for c in (T, U, V, RH):
                for k in range(c.shape[0]):
                    c[k] = W.preencher_vizinho(c[k])
            RH = np.clip(RH, 0.0, 100.0)

            def sfc(chave):
                campo = _fatiar(superficie[nomes_sfc[chave]], tempo=i_s)
                _, _, campo = _grade(lat, lon, campo)
                return W.preencher_vizinho(campo)

            t2, u10, v10 = sfc("t2m"), sfc("u10"), sfc("v10")
            ps, pmsl = sfc("sp"), sfc("msl")
            if "d2m" in nomes_sfc:
                rh2 = np.clip(W.umidade_de_td(t2, sfc("d2m")), 1.0, 100.0)
            else:
                rh2 = np.clip(RH[0], 1.0, 100.0)
            skin = sfc("skt") if "skt" in nomes_sfc else t2
            hsurf = sfc("z") if z_sfc_altura else sfc("z") / G
            terra = (sfc("lsm") >= 0.5).astype(float)
            if "sd" in nomes_sfc:
                neve = sfc("sd")
                neve = neve if neve_kg else neve * 1000.0
            else:
                neve = np.zeros_like(t2)
            st_era = []
            sm_era = []
            for nome in st_nomes:
                campo = _fatiar(superficie[nome], tempo=i_s)
                _, _, campo = _grade(lat, lon, campo)
                st_era.append(W.preencher_vizinho(campo))
            for nome in sm_nomes:
                campo = _fatiar(superficie[nome], tempo=i_s)
                _, _, campo = _grade(lat, lon, campo)
                sm_era.append(W.preencher_vizinho(campo))
            st, sm = solo_noah(st_era, sm_era)
            data = hora.strftime("%Y-%m-%d_%H:00:00")
            caminho = os.path.join(saida, "FILE:" + data[:13])
            with open(caminho, "wb") as f:
                W.escrever_perfil_vertical(f, data, niveis, T, U, V, RH, FI, la, lo, fonte=FONTE)
                s = W.SUPERFICIE
                W.escrever_campo(f, data, "TT", "K", "Temperature at 2 m", s, t2, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "RH", "%", "Relative Humidity at 2 m", s, rh2, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "UU", "m s-1", "U at 10 m", s, u10, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "VV", "m s-1", "V at 10 m", s, v10, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "PSFC", "Pa", "Surface Pressure", s, ps, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "PMSL", "Pa", "Sea-level Pressure", s, pmsl, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "SKINTEMP", "K", "Skin temperature", s, skin, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "SOILHGT", "m", "Terrain field of source analysis", s, hsurf, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "LANDSEA", "0/1 Flag", "Land/Sea flag", s, terra, la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "SEAICE", "proprtn", "Ice flag", s, np.zeros_like(t2), la, lo, fonte=FONTE)
                W.escrever_campo(f, data, "SNOW", "kg m-2", "Water equivalent snow depth", s, neve, la, lo, fonte=FONTE)
                for i, nome in enumerate(NOAH_NOME):
                    W.escrever_campo(f, data, "ST" + nome, "K", "Soil temperature " + nome, s, st[i], la, lo, fonte=FONTE)
                    W.escrever_campo(f, data, "SM" + nome, "m3 m-3", "Soil moisture " + nome, s, sm[i], la, lo, fonte=FONTE)
            escritos.append(caminho)
            print(f"{data}  {len(niveis)} níveis  {os.path.getsize(caminho) / 1e6:.1f} MB")
    return escritos


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pressao", default="dados/era5/pl.nc")
    ap.add_argument("--superficie", default="dados/era5/sfc.nc")
    ap.add_argument("--manifesto", default="dados/manifesto.json")
    ap.add_argument("--saida", default="wps_in")
    a = ap.parse_args()
    man = json.load(open(a.manifesto, encoding="utf-8"))
    if man.get("fonte") != "ERA5":
        sys.exit("ERRO: o manifesto não é de um evento ERA5. A rodada do dia continua no icon2wps.")
    horarios = [datetime.strptime(h, "%Y-%m-%dT%H") for h in man["horarios_utc"]]
    converter(a.pressao, a.superficie, horarios, a.saida)


if __name__ == "__main__":
    main()
