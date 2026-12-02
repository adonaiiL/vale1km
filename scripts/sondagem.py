"""Vale1Km: sondagem (Skew-T, hodógrafa, perfis e tabela) no layout de referência (2240 x 1650)."""
import csv
import os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib import patheffects as pe

import dominio as D
import termo as t
from mapas import RF

W, H = 2240, 1650
KT = 1.943844
P0, PTOP, KSKEW = 1022.0, 100.0, 26.7
XMIN, XMAX = -50.0, 50.0


# ------------------------------------------------------------------ cálculo
def _vento_agl(col, h):
    z = np.concatenate([[10.0], col["zagl"][col["zagl"] > 10.0]])
    u = np.concatenate([[col["u10"]], col["u"][col["zagl"] > 10.0]])
    v = np.concatenate([[col["v10"]], col["v"][col["zagl"] > 10.0]])
    return np.interp(h, z, u), np.interp(h, z, v)


def detectar_inversao_elevada(T, zagl):
    """Detecta uma camada de aquecimento com a altura, elevada acima da camada superficial.

    T deve estar em kelvin e zagl em metros AGL. Para evitar confundir a inversão
    noturna junto ao solo com uma tampa convectiva, a busca fica entre 300 e
    4000 m AGL (topo máximo de 6000 m). Exige aquecimento >= 0,5 °C,
    espessura >= 150 m e gradiente médio >= 0,5 °C/km.
    """
    temp = np.asarray(T, dtype=float) - 273.15
    z = np.asarray(zagl, dtype=float)
    if temp.ndim != 1 or z.ndim != 1 or temp.shape != z.shape:
        raise ValueError("Temperatura e altura da sondagem precisam ser vetores compatíveis.")

    valid = np.isfinite(temp) & np.isfinite(z)
    temp, z = temp[valid], z[valid]
    if z.size < 2:
        return None
    order = np.argsort(z, kind="stable")
    temp, z = temp[order], z[order]
    unique = np.concatenate(([True], np.diff(z) > 1e-6))
    temp, z = temp[unique], z[unique]
    if z.size < 2 or z[-1] <= 300.0 or z[0] >= 6000.0:
        return None

    # Interpola os limites da camada de busca para não perder uma inversão
    # apenas porque o primeiro nível do modelo está acima de 300 m.
    z0, z1 = max(300.0, float(z[0])), min(6000.0, float(z[-1]))
    if z1 <= z0:
        return None
    interior = z[(z > z0) & (z < z1)]
    zg = np.concatenate(([z0], interior, [z1]))
    tg = np.interp(zg, z, temp)
    dz = np.diff(zg)
    dt = np.diff(tg)
    grad = np.divide(dt * 1000.0, dz, out=np.full_like(dt, -np.inf), where=dz > 0)
    segmentos = (dt > 0.0) & (grad >= 0.5)

    candidatos = []
    i = 0
    while i < segmentos.size:
        if not segmentos[i]:
            i += 1
            continue
        inicio = i
        while i + 1 < segmentos.size and segmentos[i + 1]:
            i += 1
        fim = i + 1
        base, topo = float(zg[inicio]), float(zg[fim])
        espessura = topo - base
        delta_t = float(tg[fim] - tg[inicio])
        gradiente_medio = delta_t * 1000.0 / espessura if espessura > 0 else 0.0
        if (300.0 <= base <= 4000.0 and topo <= 6000.0
                and espessura >= 150.0 and delta_t >= 0.5
                and gradiente_medio >= 0.5):
            candidatos.append({
                "base_m": base, "topo_m": topo, "espessura_m": espessura,
                "delta_t_C": delta_t, "gradiente_C_km": gradiente_medio,
            })
        i += 1

    return max(candidatos, key=lambda item: item["delta_t_C"]) if candidatos else None


def calcular(col):
    """Todos os índices e perfis usados na figura. Vento em m/s; alturas em m AGL."""
    p, T, r, z = col["p"], col["T"], col["r"], col["zagl"]
    pe, Te, re, ze = p[:, None], T[:, None], r[:, None], z[:, None]
    c = {}
    c["cap"] = detectar_inversao_elevada(T, z)
    par = {}
    for tipo in ("SB", "ML", "MU"):
        if tipo == "MU":
            p0, T0, r0, idx_mu, ok_mu = t.parcela_mu(pe, Te, re, ze)
            z_origem = float(z[idx_mu[0]]) if bool(ok_mu[0]) else np.nan
        else:
            p0, T0, r0 = t.parcelas(pe, Te, re, ze, tipo)
            z_origem = float(np.interp(-np.log(p0[0]), -np.log(p), z)) if np.isfinite(p0[0]) else np.nan
        o = t.cape_cin(pe, Te, re, ze, p0, T0, r0, dp=250.0)
        par[tipo] = o
        cape = float(o["cape"][0])
        dep = (o["el_z"][0] - o["lfc_z"][0]) if np.isfinite(o["el_z"][0]) and np.isfinite(o["lfc_z"][0]) else np.nan
        c[tipo] = dict(cape=cape, cin=float(o["cin"][0]), lcl=float(o["lcl_z"][0]), lfc=float(o["lfc_z"][0]),
                       el=float(o["el_z"][0]), parcel_p=float(p0[0]), parcel_T=float(T0[0]),
                       parcel_r=float(r0[0]), source_z=z_origem,
                       ncape=(cape / dep if dep and dep > 0 else np.nan),
                       c03=t.area_pos(o, max(0, o["lfc_z"][0] if np.isfinite(o["lfc_z"][0]) else 1e9), 3000.0),
                       c06=t.area_pos(o, max(0, o["lfc_z"][0] if np.isfinite(o["lfc_z"][0]) else 1e9), 6000.0))
    Tc = T - 273.15
    z10, z30 = t.z_da_temperatura(Tc, z, -10.0), t.z_da_temperatura(Tc, z, -30.0)
    for tipo in par:
        c[tipo]["hgz"] = t.area_pos(par[tipo], z10, z30) if np.isfinite(z10) and np.isfinite(z30) else 0.0
    c["par"] = par
    # vento em grade regular
    h = np.arange(0.0, 14001.0, 100.0)
    u, v = _vento_agl(col, h)
    c["h"], c["u"], c["v"] = h, u, v
    h6 = h <= 6000.0
    (um, vm), rm, lm, (sdu, sdv) = t.bunkers(u[h6][:, None], v[h6][:, None], h[h6])
    c["mean"] = (float(um[0]), float(vm[0]))
    c["dtm"] = (float(u[h <= 1000].mean()), float(v[h <= 1000].mean()))  # aproximação: vento médio 0-1 km
    c["rm"] = (float(rm[0][0]), float(rm[1][0]))
    c["lm"] = (float(lm[0][0]), float(lm[1][0]))
    cm = c["lm"]  # hemisfério Sul: tempestade ciclônica = left-mover
    sr = lambda a, b: float(t.srh(u[:, None], v[:, None], h, cm, a, b)[0])
    c["srh05"], c["srh1"], c["srh3"] = sr(0, 500), sr(0, 1000), sr(0, 3000)
    bw = lambda a, b: float(np.hypot(*[float(x[0]) for x in t.shear_vec(u[:, None], v[:, None], h, a, b)]))
    c["bwd6"], c["bwd3"], c["bwd1"] = bw(0, 6000), bw(0, 3000), bw(0, 1000)
    # camada efetiva de entrada
    ks = [k for k in range(len(z)) if z[k] <= 3000.0]
    N = len(ks)
    rep = lambda a: np.repeat(a[:, None], N, axis=1)
    oe = t.cape_cin(rep(p), rep(T), rep(r), rep(z), p[ks], T[ks], r[ks], dp=250.0)
    ok = (oe["cape"] >= 100.0) & (oe["cin"] >= -250.0)
    base = top = None
    if ok.any():
        i0 = int(ok.argmax())
        i1 = i0
        while i1 + 1 < N and ok[i1 + 1]:
            i1 += 1
        base, top = float(z[ks[i0]]), float(z[ks[i1]])
        c["eil_k"] = ks[i0]
    c["eil"] = (base, top)
    if base is not None:
        el_mu = c["MU"]["el"] if np.isfinite(c["MU"]["el"]) else 12000.0
        zt = base + 0.5 * max(el_mu - base, 0.0)
        c["bwd_eff"] = float(np.hypot(*[float(x[0]) for x in t.shear_vec(u[:, None], v[:, None], h, base, zt)]))
        c["srh_eff"] = sr(base, top)
        c["eil_depth"] = top - base
        ke = c["eil_k"]  # parcela efetiva: a do nível de base da camada
        c["par_eff"] = t.cape_cin(pe, Te, re, ze, p[[ke]], T[[ke]], r[[ke]], dp=250.0)
    else:
        c["bwd_eff"], c["srh_eff"], c["eil_depth"], c["par_eff"] = np.nan, np.nan, np.nan, None
    lcl_ml = c["ML"]["lcl"]
    el_ml = c["ML"]["el"]
    c["bwd_cloud"] = (float(np.hypot(*[float(x[0]) for x in t.shear_vec(u[:, None], v[:, None], h, lcl_ml, el_ml)]))
                      if np.isfinite(el_ml) and el_ml > lcl_ml else np.nan)
    # taxas de variação
    zi = lambda pp: float(np.interp(-np.log(pp), -np.log(p), z))
    Ti = lambda pp: float(np.interp(-np.log(pp), -np.log(p), Tc))
    zz = lambda a: float(np.interp(a, z, Tc))
    c["g75"] = (Ti(70000.0) - Ti(50000.0)) / ((zi(50000.0) - zi(70000.0)) / 1000.0)
    c["g85"] = (Ti(85000.0) - Ti(50000.0)) / ((zi(50000.0) - zi(85000.0)) / 1000.0)
    c["g03"] = (zz(0.0) - zz(3000.0)) / 3.0
    c["g36"] = (zz(3000.0) - zz(6000.0)) / 3.0
    camadas = [(a, (zz(a) - zz(a + 2000.0)) / 2.0) for a in range(0, 5001, 250)]
    c["gmax_z0"], c["gmax"] = max(camadas, key=lambda x: x[1])
    # compostos
    mu = c["MU"]; ml = c["ML"]; sb = c["SB"]
    sh6 = c["bwd6"]
    c["scp"] = np.nan
    if base is not None:
        ebwd = c["bwd_eff"]
        eb = 0.0 if ebwd < 10 else (1.0 if ebwd >= 20 else ebwd / 20.0)
        cint = 1.0 if mu["cin"] > -40 else -40.0 / mu["cin"]
        c["scp"] = (mu["cape"] / 1000.0) * (-c["srh_eff"] / 50.0) * eb * cint
        lclt = 1.0 if ml["lcl"] < 1000 else (0.0 if ml["lcl"] > 2000 else (2000.0 - ml["lcl"]) / 1000.0)
        ebs = 0.0 if ebwd < 12.5 else (1.5 if ebwd > 30 else ebwd / 20.0)
        cinm = 1.0 if ml["cin"] > -50 else (0.0 if ml["cin"] < -200 else (200.0 + ml["cin"]) / 150.0)
        c["stp_cin"] = (ml["cape"] / 1500.0) * lclt * (-c["srh_eff"] / 150.0) * ebs * cinm
    else:
        c["stp_cin"] = np.nan
    lcls = 1.0 if sb["lcl"] < 1000 else (0.0 if sb["lcl"] > 2000 else (2000.0 - sb["lcl"]) / 1000.0)
    bs = 0.0 if sh6 < 12.5 else (1.5 if sh6 > 30 else sh6 / 20.0)
    c["stp_fix"] = (sb["cape"] / 1500.0) * lcls * (-c["srh1"] / 150.0) * bs
    mumr = (float(np.clip(c["MU"]["parcel_r"] * 1000.0, 11.0, 13.6))
            if np.isfinite(c["MU"]["parcel_r"]) else 0.0)
    t500 = min(Ti(50000.0), -5.5)
    frz = t.z_da_temperatura(Tc, z, 0.0)
    ship = mu["cape"] * mumr * c["g75"] * (-t500) * float(np.clip(sh6, 7, 27)) / 42e6
    if mu["cape"] < 1300: ship *= mu["cape"] / 1300.0
    if c["g75"] < 5.8: ship *= c["g75"] / 5.8
    if np.isfinite(frz) and frz < 2400: ship *= frz / 2400.0
    c["ship"] = ship
    c["dcape"] = t.dcape(p, T, r, z)
    q = r / (1 + r)
    c["pw"] = float(np.sum(0.5 * (q[1:] + q[:-1]) * -np.diff(p)) / t.G)
    c["frz"] = float(frz)
    # vorticidade horizontal e fluxo relativo à tempestade
    du, dv = np.gradient(u, h), np.gradient(v, h)
    wx, wy = -dv, du
    sru, srv = u - cm[0], v - cm[1]
    spd = np.maximum(np.hypot(sru, srv), 0.5)
    ws = (wx * sru + wy * srv) / spd
    wc = (wx * -srv + wy * sru) / spd
    c["ws"], c["wc"], c["wh"], c["srspd"] = ws, wc, np.hypot(wx, wy), np.hypot(sru, srv)
    c["ws05"] = float(ws[h <= 500].mean())
    # Corfidi
    m = (p >= 30000.0) & (p <= 85000.0)
    ucl, vcl = col["u"][m].mean(), col["v"][m].mean()
    ull, vll = u[h <= 1500].mean(), v[h <= 1500].mean()
    up = (ucl - ull, vcl - vll)
    c["cup"] = up                              # Corfidi upshear: Vcl - Vllj
    c["cdn"] = (ucl + up[0], vcl + up[1])      # Corfidi downshear: Vcl + Vup
    return c


def exportar_csv(col, c, caminho):
    """CSV de perfil pronto para importação: pres,hght,temp,dwpt,drct,sknt.

    Unidades: pressão hPa, altura MSL m, temperatura °C, direção em graus
    meteorológicos e velocidade em nós. Separador vírgula, decimal ponto.
    """
    p = np.asarray(col["p"], dtype=float)
    T = np.asarray(col["T"], dtype=float)
    r = np.asarray(col["r"], dtype=float)
    zagl = np.asarray(col["zagl"], dtype=float)
    hght = np.asarray(col["zasl"], dtype=float) if "zasl" in col else zagl + float(col.get("hgt", 0.0))
    u = np.asarray(col["u"], dtype=float)
    v = np.asarray(col["v"], dtype=float)
    if p.ndim != 1 or any(a.shape != p.shape for a in (T, r, zagl, hght, u, v)):
        raise ValueError("Os campos verticais da sondagem precisam ter a mesma dimensão.")
    if p.size < 2:
        raise ValueError("A sondagem precisa conter pelo menos dois níveis.")

    temp = T - 273.15
    # Remove apenas supersaturação numérica residual: o arquivo de importação
    # não deve apresentar temperatura de ponto de orvalho maior que T.
    dwpt = np.minimum(t.dewpoint(p, r) - 273.15, temp)
    speed_ms = np.hypot(u, v)
    speed_kt = speed_ms * KT
    direction = _ang(u, v)

    valid = np.isfinite(p) & (p > 0) & np.isfinite(hght) & np.isfinite(temp) & np.isfinite(dwpt)
    indices = np.flatnonzero(valid)
    indices = indices[np.argsort(hght[indices], kind="stable")]

    # Perfil da superfície ao topo; elimina níveis repetidos/não monotônicos.
    levels = []
    last_h, last_p = -np.inf, np.inf
    for i in indices:
        if hght[i] <= last_h + 1e-6 or p[i] >= last_p - 1e-6:
            continue
        levels.append(int(i))
        last_h, last_p = float(hght[i]), float(p[i])
    if len(levels) < 2:
        raise ValueError("Não há níveis suficientes com altura crescente e pressão decrescente.")
    depth = float(hght[levels[-1]] - hght[levels[0]])
    if depth < 10000.0:
        raise ValueError(f"A sondagem cobre {depth:.0f} m; o importador exige pelo menos 10 km.")

    def fmt(value, decimals=2):
        return "-9999" if not np.isfinite(value) else f"{float(value):.{decimals}f}"

    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    with open(caminho, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=",", lineterminator="\n")
        writer.writerow(["pres", "hght", "temp", "dwpt", "drct", "sknt"])
        for i in levels:
            if np.isfinite(u[i]) and np.isfinite(v[i]) and speed_ms[i] >= 0.5:
                drct, sknt = fmt(direction[i], 1), fmt(speed_kt[i], 2)
            else:
                drct = sknt = "-9999"
            writer.writerow([
                fmt(p[i] / 100.0, 2), fmt(hght[i], 1),
                fmt(temp[i], 2), fmt(dwpt[i], 2), drct, sknt,
            ])


def exportar_csv_completo(col, c, caminho):
    """Exporta o perfil vertical da sondagem e os diagnósticos usados no Skew-T.

    CSV localizado para pt-BR: separador ';' e casas decimais com vírgula.
    Pressão em hPa, temperatura em °C, alturas em m AGL, vento em m/s ou kt.
    """
    p = np.asarray(col["p"], dtype=float)
    T = np.asarray(col["T"], dtype=float)
    r = np.asarray(col["r"], dtype=float)
    z = np.asarray(col["zagl"], dtype=float)
    u = np.asarray(col["u"], dtype=float)
    v = np.asarray(col["v"], dtype=float)
    w = np.asarray(col.get("w", np.full_like(T, np.nan)), dtype=float)
    if p.ndim != 1 or any(a.shape != p.shape for a in (T, r, z, u, v, w)):
        raise ValueError("Os campos da sondagem precisam ter a mesma dimensão vertical.")
    if np.any(~np.isfinite(p)) or np.any(p <= 0):
        raise ValueError("A sondagem contém pressão inválida.")

    td = t.dewpoint(p, r)
    tv = t.tvirt(T, r)
    theta = T * (1.0e5 / p) ** t.KAPPA
    vapor = r * p / (t.EPS + r)
    saturacao = t.esat(T)
    rh = np.divide(100.0 * vapor, saturacao, out=np.full_like(T, np.nan),
                   where=np.isfinite(saturacao) & (saturacao > 0))
    speed = np.hypot(u, v)
    direction = _ang(u, v)

    def numero(value, casas=3):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return ""
        if not np.isfinite(value):
            return ""
        return f"{value:.{casas}f}".replace(".", ",")

    resumo = {}
    for parcel in ("SB", "ML", "MU"):
        item = c.get(parcel, {})
        for key, suffix in (
            ("cape", "CAPE_J_kg"), ("cin", "CIN_J_kg"),
            ("lcl", "LCL_m_AGL"), ("lfc", "LFC_m_AGL"), ("el", "EL_m_AGL"),
            ("ncape", "NCAPE_J_kg_m"), ("hgz", "CAPE_HGZ_J_kg"),
            ("c03", "CAPE_0_3km_J_kg"), ("c06", "CAPE_0_6km_J_kg"),
            ("source_z", "source_height_m_AGL"), ("parcel_p", "parcel_pressure_hPa"),
            ("parcel_T", "parcel_temperature_C"), ("parcel_r", "parcel_mixing_ratio_g_kg"),
        ):
            value = item.get(key, np.nan)
            if key == "parcel_p":
                value = value / 100.0 if np.isfinite(value) else np.nan
            elif key == "parcel_T":
                value = value - 273.15 if np.isfinite(value) else np.nan
            elif key == "parcel_r":
                value = value * 1000.0 if np.isfinite(value) else np.nan
            resumo[f"{parcel}_{suffix}"] = numero(value)

    for key, label in (
        ("srh05", "SRH_0_0p5km_m2_s2"), ("srh1", "SRH_0_1km_m2_s2"),
        ("srh3", "SRH_0_3km_m2_s2"), ("bwd1", "shear_0_1km_m_s"),
        ("bwd3", "shear_0_3km_m_s"), ("bwd6", "shear_0_6km_m_s"),
        ("bwd_eff", "effective_shear_m_s"), ("srh_eff", "effective_SRH_m2_s2"),
        ("eil_depth", "effective_inflow_depth_m"), ("bwd_cloud", "cloud_layer_shear_m_s"),
        ("scp", "SCP_fixed"), ("stp_cin", "STP_with_CIN"), ("stp_fix", "STP_fixed"),
        ("ship", "SHIP"), ("dcape", "DCAPE_J_kg"), ("pw", "precipitable_water_mm"),
        ("frz", "freezing_level_m_AGL"), ("g75", "lapse_rate_700_500_C_km"),
        ("g85", "lapse_rate_850_500_C_km"), ("g03", "lapse_rate_0_3km_C_km"),
        ("g36", "lapse_rate_3_6km_C_km"), ("gmax", "maximum_2km_lapse_rate_C_km"),
        ("gmax_z0", "maximum_lapse_base_m_AGL"), ("ws05", "storm_relative_wind_mean_0_0p5km_m_s"),
    ):
        resumo[label] = numero(c.get(key, np.nan))
    for key, vector in (("mean", c.get("mean")), ("Bunkers_RM", c.get("rm")),
                        ("Bunkers_LM", c.get("lm")), ("Corfidi_up", c.get("cup")),
                        ("Corfidi_down", c.get("cdn"))):
        if vector is not None:
            resumo[f"{key}_u_m_s"] = numero(vector[0])
            resumo[f"{key}_v_m_s"] = numero(vector[1])
    eil = c.get("eil", (None, None))
    resumo["effective_inflow_base_m_AGL"] = numero(eil[0])
    resumo["effective_inflow_top_m_AGL"] = numero(eil[1])

    base = {
        "model": D.NOME,
        "init_utc": col["init"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "valid_utc": col["val"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "point_id": col.get("letra", ""),
        "point_name": col.get("nome", ""),
        "latitude_deg": numero(col.get("lat")),
        "longitude_deg": numero(col.get("lon")),
        "u10_m_s": numero(col.get("u10")),
        "v10_m_s": numero(col.get("v10")),
    }
    profile_fields = [
        "level_index", "pressure_hPa", "height_AGL_m", "height_MSL_m", "temperature_C",
        "dewpoint_C", "virtual_temperature_C", "potential_temperature_K",
        "mixing_ratio_g_kg", "specific_humidity_g_kg", "relative_humidity_pct",
        "u_wind_m_s", "v_wind_m_s", "wind_speed_kt", "wind_direction_from_deg",
        "vertical_velocity_m_s",
    ]
    fieldnames = list(base) + profile_fields + list(resumo)
    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    with open(caminho, "w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, delimiter=";", lineterminator="\n")
        writer.writeheader()
        for i in range(p.size):
            row = dict(base)
            row.update({
                "level_index": str(i), "pressure_hPa": numero(p[i] / 100.0, 2),
                "height_AGL_m": numero(z[i], 1),
                "height_MSL_m": numero(col.get("zasl", z + float(col.get("hgt", 0.0)))[i], 1),
                "temperature_C": numero(T[i] - 273.15, 2),
                "dewpoint_C": numero(td[i] - 273.15, 2), "virtual_temperature_C": numero(tv[i] - 273.15, 2),
                "potential_temperature_K": numero(theta[i], 2), "mixing_ratio_g_kg": numero(r[i] * 1000.0, 3),
                "specific_humidity_g_kg": numero((r[i] / (1.0 + r[i])) * 1000.0, 3),
                "relative_humidity_pct": numero(rh[i], 2), "u_wind_m_s": numero(u[i], 2),
                "v_wind_m_s": numero(v[i], 2), "wind_speed_kt": numero(speed[i] * KT, 2),
                "wind_direction_from_deg": numero(direction[i], 1),
                "vertical_velocity_m_s": numero(w[i], 3),
            })
            row.update(resumo)
            writer.writerow(row)


# ------------------------------------------------------------------ figura
def _x(Tc, p):
    return Tc + KSKEW * np.log(P0 / p)


def _ang(u, v):
    return (np.degrees(np.arctan2(-u, -v)) + 360.0) % 360.0


def _fmt(v, f="{:.0f}", suf=""):
    if v is None or not np.isfinite(v):
        return "—"
    if f == "{:.0f}" and abs(v) < 0.5:
        v = 0.0
    return f.format(v) + suf


def ponto_orvalho_skewt(p, r):
    """Td direto da razão de mistura do WRF; não achata Td sobre a curva de T."""
    return t.dewpoint(p, r)


def rotulo_lcl(lcl_z, primeiro_nivel_z):
    """Evita precisão falsa quando o LCL cai no/abaixo do primeiro nível do modelo."""
    if not np.isfinite(lcl_z):
        return "—"
    if np.isfinite(primeiro_nivel_z) and lcl_z <= primeiro_nivel_z + 1.0:
        return f"≤{primeiro_nivel_z:.0f}m"
    return f"{lcl_z:.0f}m"


def evitar_sobreposicao_lcl_lfc(fig, ax, lfc, lcl):
    """Move apenas o rótulo LFC para a esquerda quando ele colide com o LCL."""
    if not lfc or not lcl:
        return False
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    caixa_lfc = lfc["texto"].get_window_extent(renderer)
    caixa_lcl = lcl["texto"].get_window_extent(renderer)
    if not caixa_lfc.overlaps(caixa_lcl):
        return False

    # Ancoragem alguns pixels à esquerda do marcador LFC; o rótulo passa a
    # crescer para a esquerda, enquanto o LCL permanece na posição padrão.
    px, py = ax.transData.transform(lfc["ancora"])
    posicao = ax.transData.inverted().transform((px - 10.0, py))
    lfc["texto"].set_position(posicao)
    lfc["texto"].set_ha("right")
    fig.canvas.draw()

    # Em casos de coordenadas muito próximas, garante separação horizontal
    # total entre as caixas de texto, sem alterar os níveis dos marcadores.
    renderer = fig.canvas.get_renderer()
    caixa_lfc = lfc["texto"].get_window_extent(renderer)
    caixa_lcl = lcl["texto"].get_window_extent(renderer)
    if caixa_lfc.overlaps(caixa_lcl):
        px_lcl, py_lcl = ax.transData.transform(lcl["ancora"])
        nova_pos = ax.transData.inverted().transform((max(px_lcl + 10.0, caixa_lfc.x1 + 8.0), py_lcl))
        lcl["texto"].set_position(nova_pos)
        lcl["texto"].set_ha("left")
    return True


def figura(col, c, inset):
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor="white")
    fx = lambda x0, y0, x1, y1: [x0 / W, 1 - y1 / H, (x1 - x0) / W, (y1 - y0) / H]
    p, T, r, z = col["p"], col["T"], col["r"], col["zagl"]
    Td = ponto_orvalho_skewt(p, r)
    Tv = t.tvirt(T, r)
    Tw = np.array([float(t.bulbo_umido(np.array(a), np.array(b), np.array(d))) for a, b, d in zip(p, T, r)])
    ph = p / 100.0
    ptxt = f"{col['letra']} ({col['nome']}) | LON: {col['lon']:.2f} | LAT: {col['lat']:.2f}"
    fig.text(78 / W, 1 - 27 / H, ptxt, fontsize=18, fontweight="bold", va="center")
    fig.text(78 / W, 1 - 51 / H, f"WRF {D.NOME} 1 km", fontsize=18, fontweight="bold", va="center")
    fig.text(2216 / W, 1 - 27 / H, f"Ini: {col['init']:%Y-%m-%d %H}:00:00 UTC", fontsize=18, fontweight="bold", ha="right", va="center")
    brt = (col["val"].hour - 3) % 24
    fig.text(2216 / W, 1 - 51 / H, f"Val: {col['val']:%Y-%m-%d %H}:00:00 UTC ({brt:02d}:00 Brasília)", fontsize=18, fontweight="bold", ha="right", va="center")

    # ---------------- Skew-T
    ax = fig.add_axes(fx(88, 144, 1117, 1255))
    ax.set_yscale("log")
    ax.set_ylim(P0, PTOP)
    ax.set_xlim(XMIN, XMAX)
    pgrade = np.array([P0, PTOP])
    for Ti in range(-140, 51, 10):
        dest = Ti in (-10, -30)
        ax.plot(_x(Ti, pgrade), pgrade, color="#0000ff" if dest else "#e2e2e2", lw=1.8 if dest else 1.1,
                ls=(0, (6, 4)) if dest else "-", zorder=1)
    for pp in range(100, 1001, 100):
        ax.axhline(pp, color="#c8c8c8", lw=1.0, ls=(0, (4, 4)), zorder=1)
    pp = np.linspace(P0, PTOP, 60)
    for th in range(250, 480, 10):
        Tk = th * (pp / 1000.0) ** t.KAPPA - 273.15
        ax.plot(_x(Tk, pp), pp, color="#e9dfc4", lw=0.9, zorder=1)
    for w in (1, 2, 4, 7, 10, 16, 24, 32):
        pm = np.linspace(P0, 600, 20)
        e = w / 1000.0 * pm * 100 / (0.622 + w / 1000.0)
        Tm = 243.5 * np.log(e / 611.2) / (17.67 - np.log(e / 611.2))
        ax.plot(_x(Tm, pm), pm, color="#9ec79a", lw=0.9, ls=(0, (4, 4)), zorder=1)
        ax.text(_x(Tm[-1], pm[-1]), 597, str(w), fontsize=11, color="#4a9a4a", ha="center", va="top")
    # CAPE/CIN (ML): tudo em temperatura virtual, para o preenchimento bater exatamente com o empuxo calculado
    o = c["par"]["ML"]
    pg = o["pg"] / 100.0
    Tve = o["Tve"][:, 0] - 273.15
    Tvp = np.where(np.isfinite(o["Tvp"][:, 0]), o["Tvp"][:, 0] - 273.15, Tve)
    ax.plot(_x(np.where(np.isfinite(o["Tvp"][:, 0]), Tvp, np.nan), pg), pg, color="black", lw=1.8, ls=(0, (6, 4)), zorder=5)
    zg = o["zg"][:, 0]
    bb = o["b"][:, 0]
    lfc_ = c["ML"]["lfc"] if np.isfinite(c["ML"]["lfc"]) else np.nan
    xe, xp = _x(Tve, pg), _x(Tvp, pg)
    ok = np.isfinite(bb)
    pos = ok & (bb > 0) & (zg <= 3000.0) & (zg >= (lfc_ if np.isfinite(lfc_) else 1e9))
    neg = ok & (bb < 0) & (zg <= (lfc_ if np.isfinite(lfc_) else 0.0))
    ax.fill_betweenx(pg, xe, xp, where=pos, color="#f9b8b8", alpha=.95, zorder=3, interpolate=True, lw=0)
    ax.fill_betweenx(pg, xe, xp, where=neg, color="#bdbcf5", alpha=.95, zorder=3, interpolate=True, lw=0)
    # CAPE HGZ: empuxo positivo entre as alturas em que a temperatura ambiente é -10 e -30 °C
    z10 = t.z_da_temperatura(T - 273.15, z, -10.0)
    z30 = t.z_da_temperatura(T - 273.15, z, -30.0)
    if np.isfinite(z10) and np.isfinite(z30):
        hg = ok & (bb > 0) & (zg >= z10) & (zg <= z30) & (zg >= (lfc_ if np.isfinite(lfc_) else 1e9))
        ax.fill_betweenx(pg, xe, xp, where=hg, color="#fff176", alpha=1.0, zorder=3.5, interpolate=True, lw=0)
    if c.get("par_eff") is not None:
        oe = c["par_eff"]
        ax.plot(_x(oe["Tvp"][:, 0] - 273.15, oe["pg"] / 100.0), oe["pg"] / 100.0, color="#f90", lw=1.8, ls=(0, (6, 4)), zorder=5)
    # parcela descendente (aproximação: pseudo-adiabática a partir do bulbo úmido do mínimo theta-e)
    sel = (p >= p[0] - 40000.0) & (p <= p[0] - 10000.0)
    if sel.any():
        k0 = np.where(sel)[0][t.theta_e(p[sel], T[sel], r[sel]).argmin()]
        pd = np.arange(p[k0], p[0] + 1, 500.0)
        Tdp = [float(t.bulbo_umido(np.array(p[k0]), np.array(T[k0]), np.array(r[k0])))]
        for a, b in zip(pd[:-1], pd[1:]):
            Tdp.append(float(t.pseudo_step(np.array(a), np.array(Tdp[-1]), np.array(b))))
        ax.plot(_x(np.array(Tdp) - 273.15, pd / 100.0), pd / 100.0, color="#c0c", lw=1.8, ls=(0, (6, 4)), zorder=5)
    ax.plot(_x(Tv - 273.15, ph), ph, color="#f88", lw=1.4, ls=(0, (4, 3)), zorder=6)
    ax.plot(_x(Tw - 273.15, ph), ph, color="#0bb", lw=1.4, zorder=6)
    ax.plot(_x(Td - 273.15, ph), ph, color="#008000", lw=3.0, zorder=7)
    ax.plot(_x(T - 273.15, ph), ph, color="#e00000", lw=3.0, zorder=8)
    # marcas
    zp = lambda zz: float(np.exp(np.interp(zz, z, np.log(ph))))
    Tp_ = lambda pm: float(np.interp(-np.log(pm), -np.log(ph), T - 273.15))
    halo = [pe.withStroke(linewidth=3, foreground="white")]

    def marca(zz, nome, cor, texto_valor=None):
        if not np.isfinite(zz):
            return None
        pm = zp(zz)
        xc = float(_x(Tp_(pm), pm))
        ax.plot([xc - 6.5, xc + 6.5], [pm, pm], color=cor, lw=2.8, zorder=9)
        valor = texto_valor if texto_valor is not None else f"{zz:.0f}m"
        texto = ax.text(xc + 8, pm, f"{nome} {valor}", color=cor, fontsize=14,
                        fontweight="bold", va="center", ha="left", zorder=9, path_effects=halo)
        return {"texto": texto, "ancora": (xc, pm)}
    # Mantém os marcadores da parcela ML como na versão de referência.
    marca(c["ML"]["el"], "EL", "#9400d3")
    lfc_rotulo = marca(c["ML"]["lfc"], "LFC", "#b8860b")
    lcl_rotulo = marca(c["ML"]["lcl"], "LCL", "#008000", rotulo_lcl(c["ML"]["lcl"], z[0]))
    evitar_sobreposicao_lcl_lfc(fig, ax, lfc_rotulo, lcl_rotulo)
    # colchete do maior lapse rate em 2 km
    za = c["gmax_z0"]
    pa, pb = zp(za), zp(za + 2000.0)
    xl = float(_x(Tp_((pa + pb) / 2), (pa + pb) / 2)) + 8.5
    ax.plot([xl, xl], [pa, pb], color="#a52a2a", lw=2.4, zorder=9)
    for q in (pa, pb):
        ax.plot([xl - 1.6, xl + 1.6], [q, q], color="#a52a2a", lw=2.4, zorder=9)
    ax.text(xl + 2.2, pb, f"{c['gmax']:.1f} °C/km", color="#a52a2a", fontsize=14, fontweight="bold", va="center", zorder=9, path_effects=halo)
    ax.text(xl - 2.2, pa, "2000 m", color="#a52a2a", fontsize=11.5, ha="right", va="center", zorder=9, path_effects=halo)
    b0, b1 = c["eil"]
    if b0 is not None:
        xb = -24
        ax.plot([xb, xb], [zp(b0), zp(b1)], color="#008b8b", lw=2.4, zorder=9)
        for q in (b0, b1):
            ax.plot([xb - 3, xb + 3], [zp(q), zp(q)], color="#008b8b", lw=2.4, zorder=9)
        ax.text(xb, zp(b1) * 0.95, f"{b1 - b0:.0f} m", color="#008b8b", fontsize=14, fontweight="bold", ha="center", va="center", path_effects=halo)
        ax.text(xb, min(zp(b0) * 1.025, 1012), f"{c['srh_eff']:.0f} m²/s²", color="#008b8b", fontsize=13, fontweight="bold", ha="center", va="center", path_effects=halo)
    for km, nm in ((1, "1 km"), (3, "3 km"), (6, "6 km"), (9, "9 km"), (12, "12 km"), (15, "15 km")):
        if km * 1000 <= z.max():
            ax.plot([XMIN, XMIN + 1.5], [zp(km * 1000)] * 2, color="#d00000", lw=1.5, zorder=10)
            ax.text(XMIN + 2.2, zp(km * 1000), nm, color="#d00000", fontsize=14, va="center", zorder=10)
    ax.set_xticks(range(-50, 51, 10)); ax.set_xticklabels([str(i).replace("-", "−") for i in range(-50, 51, 10)], fontsize=16)
    ax.set_yticks(range(100, 1001, 100)); ax.set_yticklabels([str(i) for i in range(100, 1001, 100)], fontsize=16)
    ax.minorticks_off()
    ax.set_xlabel("")
    caixa_skew = ax.get_position()
    temperatura_base = T[0] - 273.15
    orvalho_base = Td[0] - 273.15
    valor_t = f"{temperatura_base:.1f} °C" if np.isfinite(temperatura_base) else "—"
    valor_td = f"{orvalho_base:.1f} °C" if np.isfinite(orvalho_base) else "—"
    fig.text((caixa_skew.x0 + caixa_skew.x1) / 2, caixa_skew.y0 - 0.018,
             f"Temperatura (nível mais baixo): {valor_t}   |   Ponto de orvalho: {valor_td}",
             ha="center", va="top", fontsize=11.5, color="#333333", fontweight="bold")
    ax.set_ylabel("P [hPa]", fontsize=16)
    for s in ax.spines.values():
        s.set_linewidth(1.6)
    # ômega
    ao = fig.add_axes(fx(88, 144, 263, 1255)); ao.patch.set_alpha(0)
    ao.set_yscale("log"); ao.set_ylim(P0, PTOP); ao.set_xlim(10, -10); ao.axis("off")
    ao.axvline(0, color="#e0e", lw=1.5, ls=(0, (6, 4)))
    ao.axvline(-10, color="#e0e", lw=1.0, ls=(0, (6, 4)), alpha=.5)
    rho = p / (t.RD * Tv)
    om = -rho * t.G * col["w"]
    for lev in range(150, 1001, 50):
        w_ = float(np.interp(-np.log(lev * 100.0), -np.log(p), om))
        ao.hlines(lev, 0, np.clip(w_, -10, 10), colors="#e00000" if w_ < 0 else "#1e90ff", lw=2.2)
    fig.text(100 / W, 1 - 138 / H, "+10", color="#1e90ff", fontsize=11, va="center")
    fig.text(146 / W, 1 - 138 / H, "OMEGA", color="#e0e", fontsize=13, fontweight="bold", va="center")
    fig.text(240 / W, 1 - 138 / H, "−10", color="#e0e", fontsize=11, va="center")
    # legenda
    hl = [Rectangle((0, 0), 1, 1, fc="#f9b8b8"), Rectangle((0, 0), 1, 1, fc="#fff59d"), Rectangle((0, 0), 1, 1, fc="#bdbcf5"),
          Line2D([], [], color="#e00000", lw=3), Line2D([], [], color="#008000", lw=3), Line2D([], [], color="#f88", lw=1.5, ls=(0, (4, 3))),
          Line2D([], [], color="#0bb", lw=1.5), Line2D([], [], color="#c0c", lw=1.8, ls=(0, (6, 4))),
          Line2D([], [], color="black", lw=1.8, ls=(0, (6, 4))), Line2D([], [], color="#f90", lw=1.8, ls=(0, (6, 4)))]
    nomes = ["CAPE 0-3 km (ML)", "CAPE HGZ (-10 a -30 °C)", "CIN (ML)", "Temperatura", "Ponto de orvalho", "Temperatura Virtual",
             "Bulbo Úmido", "Parcela Descendente", "Parcela ML", "Parcela Efetiva (eCAPE)"]
    leg = ax.legend(hl, nomes, loc="upper right", fontsize=11.5, framealpha=.95, borderpad=.5, labelspacing=.35, handlelength=2.0)
    leg.set_zorder(30)
    # barbelas
    ab = fig.add_axes(fx(1120, 144, 1225, 1255)); ab.patch.set_alpha(0)
    ab.set_yscale("log"); ab.set_ylim(P0, PTOP); ab.set_xlim(0, 1); ab.axis("off")
    pl = np.array([1000, 950, 900, 850, 800, 750, 700, 650, 600, 550, 500, 450, 400, 350, 300, 250, 200, 150, 100])
    pl = pl[(pl * 100.0 <= p[0]) & (pl * 100.0 >= p[-1])]
    ub = np.interp(-np.log(pl * 100.0), -np.log(p), col["u"]) * KT
    vb = np.interp(-np.log(pl * 100.0), -np.log(p), col["v"]) * KT
    ab.barbs(np.full(pl.size, 0.35), pl, ub, vb, length=8.5, linewidth=1.3, rounding=True, clip_on=False)

    # ---------------- indicador compacto de inversão elevada / tampa convectiva
    cap = c.get("cap")
    cap_cor = "#d32f2f" if cap is not None else "#1b7f3b"
    cap_status = "SIM" if cap is not None else "NÃO"
    ac = fig.add_axes(fx(1232, 430, 1375, 700), zorder=15)
    ac.set_xlim(0, 1); ac.set_ylim(0, 1); ac.axis("off")
    ac.add_patch(Rectangle((0.015, 0.015), 0.97, 0.97, transform=ac.transAxes,
                           fc="#f8fafc", ec="#aab4c0", lw=1.1, zorder=0))
    ac.text(0.5, 0.89, "INVERSÃO", ha="center", va="center",
            fontsize=8.0, fontweight="bold", color="#263238")
    ac.text(0.5, 0.79, "ELEVADA / CAP", ha="center", va="center",
            fontsize=7.1, fontweight="bold", color="#455a64")
    ac.add_patch(Rectangle((0.22, 0.60), 0.56, 0.14, transform=ac.transAxes,
                           fc=cap_cor, ec="none", zorder=1))
    ac.text(0.5, 0.67, cap_status, ha="center", va="center",
            fontsize=10.5, fontweight="bold", color="white", zorder=2)
    if cap is not None:
        ac.text(0.5, 0.47, f"Base: {cap['base_m'] / 1000.0:.1f} km",
                ha="center", va="center", fontsize=7.2, color="#263238")
        ac.text(0.5, 0.36, f"Topo: {cap['topo_m'] / 1000.0:.1f} km",
                ha="center", va="center", fontsize=7.2, color="#263238")
        ac.text(0.5, 0.25, f"ΔT: +{cap['delta_t_C']:.1f} °C",
                ha="center", va="center", fontsize=7.2, color="#263238")
    else:
        ac.text(0.5, 0.42, "Sem camada elevada", ha="center", va="center",
                fontsize=7.0, color="#455a64")
        ac.text(0.5, 0.32, "no critério adotado", ha="center", va="center",
                fontsize=6.7, color="#455a64")
    ac.text(0.5, 0.14, f"CIN ML: {_fmt(c['ML']['cin'], '{:.0f}', ' J/kg')}",
            ha="center", va="center", fontsize=7.0, color="#263238", fontweight="bold")
    ac.text(0.5, 0.065, "CIN é complementar", ha="center", va="center",
            fontsize=6.1, color="#607d8b")

    # ---------------- mini-mapa de refletividade máxima
    fig.patches.append(Rectangle((785 / W, 1 - 650 / H), 325 / W, 266 / H, transform=fig.transFigure, fc="white", ec="#999999", lw=1.2, zorder=20))
    fig.text(947 / W, 1 - 400 / H, f"MAX dBZ ({inset['max']:.0f})", fontsize=11.5, fontweight="bold", ha="center", va="center", zorder=21)
    am = fig.add_axes(fx(797, 410, 1098, 636), zorder=22)
    am.set_facecolor("white")
    am.contourf(inset["lon"], inset["lat"], np.ma.masked_invalid(inset["refl"]), levels=list(range(5, 80, 5)),
                colors=RF, extend="max", zorder=2)
    for ref, aneis in inset["mun"].items():
        dest = ref in D.MUNICIPIOS
        am.add_collection(LineCollection(aneis, colors="black" if dest else "#777777", linewidths=1.6 if dest else 0.8, zorder=5))
    for _ref, pts_, cl_ in inset.get("rod", []):
        am.add_collection(LineCollection([pts_], colors="#b45309", linewidths=1.6 if cl_ in ("motorway", "trunk", "primary") else 0.8, zorder=6))
    for q_, (_nm, la_, lo_) in D.PONTOS.items():
        am.plot([lo_], [la_], "o", ms=5, mfc="#ffe600", mec="black", mew=1.0, zorder=8)
        am.text(lo_ + 0.01, la_ - 0.01, q_, fontsize=9, fontweight="bold", zorder=9, path_effects=[pe.withStroke(linewidth=2, foreground="white")])
    am.plot([col["lon"]], [col["lat"]], "o", ms=14, mfc="none", mec="black", mew=2.2, zorder=10)
    am.plot([col["lon"]], [col["lat"]], "o", ms=4, color="black", zorder=10)
    am.set_xlim(inset["ext"][0], inset["ext"][1]); am.set_ylim(inset["ext"][2], inset["ext"][3])
    am.set_xticks([]); am.set_yticks([])
    for sp in am.spines.values():
        sp.set_linewidth(1.2)

    # ---------------- hodógrafa
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.patches import FancyArrowPatch
    ah = fig.add_axes(fx(1383, 144, 2208, 970), zorder=5)
    pts = np.array([(0, 0), c["rm"], c["lm"], c["mean"], c["dtm"], c["cdn"]]) * KT
    pts = np.vstack([pts, np.column_stack([c["u"][c["h"] <= 12000], c["v"][c["h"] <= 12000]]) * KT])
    cx, cy = (pts[:, 0].min() + pts[:, 0].max()) / 2, (pts[:, 1].min() + pts[:, 1].max()) / 2
    cx, cy = float(np.clip(cx, -15, 45)), float(np.clip(cy, -20, 25))
    ah.set_xlim(cx - 60, cx + 60); ah.set_ylim(cy - 60, cy + 60)
    ah.set_aspect("equal")
    ah.axhline(0, color="#bbbbbb", lw=1); ah.axvline(0, color="#bbbbbb", lw=1)
    th = np.linspace(0, 2 * np.pi, 200)
    for rr in range(10, 130, 10):
        ah.plot(rr * np.cos(th), rr * np.sin(th), color="#cccccc", lw=1.0, zorder=1)
        ah.text(rr + 1.2, 1.5, str(rr), fontsize=13, fontweight="bold", color="#b0b0b0", zorder=2)
    ah.set_xticks([]); ah.set_yticks([])
    cmv = LinearSegmentedColormap.from_list("vort", ["#063a5c", "#2f78a8", "#9fb4dc", "#dcd9f2", "#f6f4fc"])
    lm = (c["lm"][0] * KT, c["lm"][1] * KT)
    for zz in range(500, 3001, 250):  # fluxo relativo à tempestade: do LM aos pontos do hodógrafa (0-3 km)
        i = int(zz / 100)
        wv = float(np.clip(c["ws"][i], -0.05, 0.0))
        cor_ = cmv(1.0 - abs(wv) / 0.05)
        ah.add_patch(FancyArrowPatch(lm, (c["u"][i] * KT, c["v"][i] * KT), arrowstyle="-|>", mutation_scale=18, lw=3.2,
                                     color=cor_, alpha=.85, zorder=3, shrinkA=6, shrinkB=2))
    faixas = [(0, 500, "#ff00ff"), (500, 3000, "#e8101c"), (3000, 6000, "#ff8c00"), (6000, 9000, "#f6d300"), (9000, 14000, "#2e8b2e")]
    for a_, b_, cor in faixas:
        s_ = (c["h"] >= a_) & (c["h"] <= b_)
        ah.plot(c["u"][s_] * KT, c["v"][s_] * KT, color=cor, lw=5.0, zorder=6, solid_capstyle="round", solid_joinstyle="round")
    for km in (0.5, 1, 3, 6, 9, 12):
        i = int(km * 10)
        if i < c["h"].size:
            ah.plot([c["u"][i] * KT], [c["v"][i] * KT], "o", mfc="#fff59d", mec="black", ms=8, mew=1.4, zorder=8)
            ah.text(c["u"][i] * KT + 1.2, c["v"][i] * KT - 3.0, f"{km:g}", fontsize=16, fontweight="bold", zorder=9,
                    path_effects=[pe.withStroke(linewidth=3, foreground="white")])
    rot_ = lambda uv: f"{np.hypot(*uv) * KT:.0f}/{_ang(*uv):.0f}"
    for (u_, v_), cor, mk, ms in ((c["lm"], "#ff0000", "o", 13), (c["rm"], "#0000ff", "o", 13)):
        ah.plot([u_ * KT], [v_ * KT], mk, mfc=cor, mec="black", ms=ms, mew=1.2, zorder=10)
        ah.text(u_ * KT + 2.2, v_ * KT + 1.0, rot_((u_, v_)), fontsize=16, fontweight="bold", zorder=10)
    um, vm = c["mean"]
    ah.plot([um * KT], [vm * KT], "s", mfc="#666666", mec="black", ms=11, zorder=10)
    ah.text(um * KT + 2.2, vm * KT + 2.2, rot_((um, vm)), fontsize=14, fontweight="bold", color="#666666", zorder=10)
    ah.plot([c["cup"][0] * KT], [c["cup"][1] * KT], "^", mfc="#0a5c0a", mec="black", ms=11, zorder=10)
    ah.plot([c["cdn"][0] * KT], [c["cdn"][1] * KT], "v", mfc="#2e8b57", mec="black", ms=11, zorder=10)
    ah.text(c["cdn"][0] * KT + 2.2, c["cdn"][1] * KT + 2.5, rot_(c["cdn"]), fontsize=14, fontweight="bold", color="#0a5c0a", zorder=10)
    ah.plot([c["dtm"][0] * KT], [c["dtm"][1] * KT], "D", mfc="#9400d3", mec="black", ms=10, zorder=10)
    ah.text(c["dtm"][0] * KT + 2.2, c["dtm"][1] * KT - 5.0, rot_(c["dtm"]), fontsize=14, fontweight="bold", color="#9400d3", zorder=10)
    ah.text(0.03, 0.955, D.NOME, transform=ah.transAxes, fontsize=17, fontweight="bold", va="top", zorder=12)
    hh = [Line2D([], [], marker="o", ls="", mfc="#ff0000", mec="black", ms=10), Line2D([], [], marker="o", ls="", mfc="#0000ff", mec="black", ms=10),
          Line2D([], [], marker="s", ls="", mfc="#666", mec="black", ms=9), Line2D([], [], marker="^", ls="", mfc="#0a5c0a", mec="black", ms=9),
          Line2D([], [], marker="v", ls="", mfc="#2e8b57", mec="black", ms=9), Line2D([], [], marker="D", ls="", mfc="#9400d3", mec="black", ms=8)]
    nh = ["left-mover (Bunkers)", "right-mover (Bunkers)", "mean wind 0-6 km", "Corfidi upshear", "Corfidi downshear", "tornado motion (média 0-1 km)"]
    lg2 = ah.legend(hh, nh, loc="upper right", fontsize=11.5, framealpha=.95, borderpad=.5, labelspacing=.4)
    lg2.set_zorder(30)
    for s_ in ah.spines.values():
        s_.set_linewidth(1.6)
    cax = fig.add_axes(fx(1415, 903, 1695, 920), zorder=30)
    sm = plt.cm.ScalarMappable(cmap=cmv, norm=matplotlib.colors.Normalize(-0.05, 0.0))
    cb = fig.colorbar(sm, cax=cax, orientation="horizontal", extend="min")
    cb.ax.tick_params(labelsize=9)
    fig.text(1415 / W, 1 - 957 / H, "0-3 km streamwise vorticity [s⁻¹]", fontsize=10)

    # ---------------- painéis de perfis
    ht = c["h"]
    # θ / θe
    a1 = fig.add_axes(fx(1368, 1013, 1612, 1255))
    th_ = T * (1e5 / p) ** t.KAPPA
    tee = t.theta_e(p, T, r)
    s6 = z <= 6000
    a1.plot(th_[s6], z[s6], color="#f39c12", lw=2.2, label="θ"); a1.plot(tee[s6], z[s6], color="#2e8b57", lw=2.2, label="θe")
    a1.set_ylim(0, 6000); a1.set_xlim(np.floor(th_[s6].min() / 5) * 5 - 5, min(np.ceil(tee[s6].max() / 5) * 5 + 5, 400)); a1.legend(fontsize=10, loc="upper left", framealpha=.9)
    a1.set_title("θ / θe  0-6 km", fontsize=12, fontweight="bold"); a1.set_xlabel("K", fontsize=12); a1.set_ylabel("m AGL", fontsize=12)
    a1.grid(alpha=.3); a1.tick_params(labelsize=10)
    a2 = fig.add_axes(fx(1675, 1013, 1915, 1255))
    s14 = ht <= 14000
    a2.plot(c["srspd"][s14] * KT, ht[s14], color="#483d8b", lw=2.2)
    a2.axvline(15, color="#777", lw=.8, ls=":"); a2.axvline(25, color="#777", lw=.8, ls=":")
    a2.set_ylim(0, 14000); a2.set_xlim(0, 50)
    a2.set_title("Storm-Relative Wind  0-14 km", fontsize=12, fontweight="bold"); a2.set_xlabel("SR wind [kt]", fontsize=12)
    a2.grid(alpha=.3); a2.tick_params(labelsize=10)
    a3 = fig.add_axes(fx(1975, 1013, 2210, 1255))
    s3 = ht <= 3000
    a3.plot(c["ws"][s3] * 100, ht[s3], color="#dc143c", lw=2.0, label="ωs")
    a3.plot(c["wc"][s3] * 100, ht[s3], color="#008b8b", lw=2.0, label="ωc")
    a3.plot(c["wh"][s3] * 100, ht[s3], color="#555", lw=1.6, ls=":", label="|ωh|")
    a3.set_ylim(0, 3000); a3.set_xlim(-1.5, 1.5); a3.axvline(0, color="#777", lw=.8, ls=":")
    a3.legend(fontsize=9, loc="upper right", ncol=3, framealpha=.9, columnspacing=.8, handlelength=1.2)
    a3.set_xlabel("vorticity [s⁻¹]  ×1e-2", fontsize=12); a3.set_ylabel("m AGL", fontsize=12); a3.grid(alpha=.3); a3.tick_params(labelsize=10)
    a3.set_title("streamwiseness", fontsize=11, color="#800080")

    # ---------------- tabela (valores coloridos por categoria, como na referência)
    CORES = ["#6b7280", "#1b7f3b", "#b8860b", "#d35400", "#d32f2f"]  # fraco, notável, elevado, alto, extremo
    cat = lambda v, lim: CORES[0] if v is None or not np.isfinite(v) else CORES[sum(v >= q for q in lim)]
    at = fig.add_axes(fx(75, 1360, 2218, 1648)); at.axis("off")
    at.add_patch(Rectangle((0, 0), 1, 1, transform=at.transAxes, fc="#eef3f8", ec="#cfd9e4", lw=1.2, zorder=0))
    mono = dict(family="DejaVu Sans Mono", fontsize=12.5)
    X = lambda px: (px - 75) / (2218 - 75)

    def cab(x, txt):
        at.text(x, .945, txt, transform=at.transAxes, ha="center", va="center", fontsize=15, fontweight="bold")

    def lin(x0, x1, rows, y0=.79, dy=.082):
        """rows: (nome, texto, cor). Faixas alternadas como na referência."""
        for i, (nm, val, cor) in enumerate(rows):
            y = y0 - i * dy
            if i % 2 == 0:
                at.add_patch(Rectangle((x0 - .004, y - dy * .46), (x1 - x0) + .008, dy * .92, transform=at.transAxes, fc="#f7f9fb", ec="none", zorder=1))
            at.text(x0, y, nm, transform=at.transAxes, va="center", color="#555555", zorder=2, **mono)
            at.text(x1, y, val, transform=at.transAxes, va="center", ha="right", color=cor, fontweight="bold", zorder=2, **mono)

    cab(X(507), "PARCEL"); cab(X(1087), "LAPSE RATES"); cab(X(1382), "WIND SHEAR"); cab(X(1875), "KINEMATICS / COMPOSITES")
    for xc, nm in ((225, "MU"), (512, "ML"), (795, "SB")):
        at.text(X(xc), .865, nm, transform=at.transAxes, ha="center", va="center", fontsize=12.5, fontweight="bold")
    for (x0, x1, tipo) in ((100, 350, "MU"), (385, 640, "ML"), (672, 917, "SB")):
        d = c[tipo]
        lin(X(x0), X(x1), [
            ("CAPE", _fmt(d["cape"], "{:.0f}", " J/kg"), cat(d["cape"], (250, 1000, 2500, 4000))),
            ("ECAPE", "—", CORES[0]),
            ("CIN", _fmt(d["cin"], "{:.0f}", " J/kg"), cat(-d["cin"], (50, 100, 200, 300))),
            ("LCL", rotulo_lcl(d["lcl"], z[0]), cat(-d["lcl"], (-2500, -1500, -1000, 0)) if np.isfinite(d["lcl"]) else CORES[0]),
            ("LFC", _fmt(d["lfc"], "{:.0f}", " m"), cat(-d["lfc"], (-2500, -2000, -1800, -1000)) if np.isfinite(d["lfc"]) else CORES[0]),
            ("0-3 km", _fmt(d["c03"], "{:.0f}", " J/kg"), cat(d["c03"], (100, 250, 500, 1000))),
            ("0-6 km", _fmt(d["c06"], "{:.0f}", " J/kg"), cat(d["c06"], (200, 400, 1000, 2000))),
            ("HGZ", _fmt(d["hgz"], "{:.0f}", " J/kg"), cat(d["hgz"], (100, 600, 1000, 1500))),
            ("NCAPE", _fmt(d["ncape"], "{:.2f}", " m/s²"), cat(d["ncape"], (0.05, 0.105, 0.25, 0.4)))], dy=.0775)
    LR = (5.5, 6.45, 7.5, 8.5)
    lin(X(965), X(1210), [("Γ 700–500", _fmt(c["g75"], "{:.1f}", " °C/km"), cat(c["g75"], LR)),
                          ("Γ 850–500", _fmt(c["g85"], "{:.1f}", " °C/km"), cat(c["g85"], LR)),
                          ("Γ 0–3 km", _fmt(c["g03"], "{:.1f}", " °C/km"), cat(c["g03"], LR)),
                          ("Γ 3–6 km", _fmt(c["g36"], "{:.1f}", " °C/km"), cat(c["g36"], LR)),
                          ("Γ MAX", _fmt(c["gmax"], "{:.1f}", " °C/km"), cat(c["gmax"], LR))], dy=.145)
    SH = (10, 25, 35, 45)
    k_ = lambda v: v * KT if v is not None and np.isfinite(v) else np.nan
    lin(X(1262), X(1502), [("BWD 0–6", _fmt(k_(c["bwd6"]), "{:.1f}", " kt"), cat(k_(c["bwd6"]), SH)),
                           ("BWD 0–3", _fmt(k_(c["bwd3"]), "{:.1f}", " kt"), cat(k_(c["bwd3"]), SH)),
                           ("BWD 0–1", _fmt(k_(c["bwd1"]), "{:.1f}", " kt"), cat(k_(c["bwd1"]), (8, 20, 30, 40))),
                           ("BWD EFF", _fmt(k_(c["bwd_eff"]), "{:.1f}", " kt"), cat(k_(c["bwd_eff"]), SH)),
                           ("BWD CLOUD", _fmt(k_(c["bwd_cloud"]), "{:.1f}", " kt"), cat(k_(c["bwd_cloud"]), SH))], dy=.145)
    srh = lambda v, lim: cat(-v if v is not None and np.isfinite(v) else np.nan, lim)  # SH: ciclônico é negativo
    lin(X(1562), X(1862), [("SRH 0–0.5", _fmt(c["srh05"], "{:.0f}", " m²/s²"), srh(c["srh05"], (30, 75, 150, 250))),
                           ("SRH 0–1", _fmt(c["srh1"], "{:.0f}", " m²/s²"), srh(c["srh1"], (40, 100, 200, 300))),
                           ("SRH 0–3", _fmt(c["srh3"], "{:.0f}", " m²/s²"), srh(c["srh3"], (50, 150, 300, 450))),
                           ("SRH EFF", _fmt(c["srh_eff"], "{:.0f}", " m²/s²"), srh(c["srh_eff"], (50, 150, 300, 450))),
                           ("ωs 0–0.5", _fmt(c["ws05"], "{:.4f}", " /s"), CORES[0]),
                           ("EIL DEPTH", _fmt(c["eil_depth"], "{:.0f}", " m"), "#111111")], dy=.118)
    lin(X(1900), X(2200), [("SHIP", _fmt(c["ship"], "{:.2f}"), cat(c["ship"], (0.5, 1, 2, 4))),
                           ("SCP", _fmt(c["scp"], "{:.2f}"), cat(c["scp"], (1, 2, 5, 10))),
                           ("STP (CIN)", _fmt(c["stp_cin"], "{:.2f}"), cat(c["stp_cin"], (1, 2, 4, 8))),
                           ("STP (FIX)", _fmt(c["stp_fix"], "{:.2f}"), cat(c["stp_fix"], (1, 2, 4, 8))),
                           ("DCAPE", _fmt(c["dcape"], "{:.0f}", " J/kg"), cat(c["dcape"], (300, 800, 1200, 1800))),
                           ("PW", _fmt(c["pw"], "{:.1f}", " mm"), cat(c["pw"], (30, 40, 50, 65))),
                           ("0°C HGT", _fmt(c["frz"], "{:.0f}", " m"), "#111111")], dy=.1)
    for i, (nm, cor) in enumerate((("WEAK", "#d5d8dc"), ("NOTABLE", "#bfe3c9"), ("ELEVATED", "#f0d9b0"), ("HIGH", "#f4c7a8"), ("EXTREME", "#f4b6c8"))):
        x0 = 0.004 + i * 0.1985
        at.add_patch(Rectangle((x0, 0.03), 0.19, 0.012, transform=at.transAxes, fc=cor, ec="none"))
        at.text(x0 + 0.095, 0.012, nm, transform=at.transAxes, ha="center", va="center", fontsize=8, color="#889")
    return fig
