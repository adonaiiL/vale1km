#!/usr/bin/env python3
"""Atualiza a previsão de curtíssimo prazo do Vale1Km.

Combina Open-Meteo (prognóstico horário), CAPPI 3 km da rede SDC/SC catalogada
pelo INPE, GOES-19 ABI B13 e uma verificação regional da imagem do mosaico SIMEPAR.
Falhas ou dados atrasados nunca são convertidos em ausência de chuva.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import requests
from netCDF4 import Dataset
from PIL import Image

STAC = "https://data.inpe.br/bdc/stac/v1"
LOCAL_TZ = ZoneInfo("America/Sao_Paulo")
CITIES = {
    "blumenau": {"name": "Blumenau", "lat": -26.9194, "lon": -49.0661},
    "pomerode": {"name": "Pomerode", "lat": -26.7406, "lon": -49.1769},
}
RADAR_NAMES = ("lontras", "morro", "joinville")
RADAR_MAX_AGE = 22
SAT_MAX_AGE = 25
SIMEPAR_MAX_AGE = 25
HEADERS = {"User-Agent": "Vale1Km-nowcast/1.0", "Accept": "application/json"}

session = requests.Session()
session.headers.update(HEADERS)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def age_minutes(value: datetime | None, now: datetime) -> float | None:
    return None if value is None else max(0.0, (now - value).total_seconds() / 60)


def norm(value) -> str:
    raw = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", raw)


def get_json(url: str, params=None, timeout=18):
    response = session.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    return response.json()


def stac_search(collection: str, bbox, start: datetime, end: datetime, limit=120):
    body = {
        "collections": [collection],
        "bbox": bbox,
        "datetime": start.isoformat().replace("+00:00", "Z") + "/" + end.isoformat().replace("+00:00", "Z"),
        "limit": limit,
    }
    try:
        response = session.post(STAC + "/search", json=body, timeout=24)
        response.raise_for_status()
        obj = response.json()
        features = obj.get("features", [])
        print(f"[STAC] {collection}: {len(features)} item(ns) via POST /search", flush=True)
        return features
    except (requests.RequestException, ValueError) as post_error:
        print(f"[STAC] POST /search falhou para {collection}: {post_error}", flush=True)
        # Fallback para a rota items da coleção quando POST /search estiver indisponível.
        try:
            params = {"bbox": ",".join(map(str, bbox)), "datetime": body["datetime"], "limit": limit}
            features = get_json(STAC + "/collections/" + collection + "/items", params=params).get("features", [])
            print(f"[STAC] {collection}: {len(features)} item(ns) via GET /items", flush=True)
            return features
        except (requests.RequestException, ValueError) as get_error:
            print(f"[STAC] GET /items também falhou para {collection}: {get_error}", flush=True)
            return []


def radar_name(item) -> str:
    p = item.get("properties", {})
    return str(p.get("radar") or p.get("station") or item.get("id") or "")


def radar_allowed(item) -> bool:
    """Aceita somente as estações pedidas, sob seus operadores conhecidos no catálogo INPE."""
    p = item.get("properties", {})
    owner = norm(p.get("owner", ""))
    name = norm(radar_name(item))
    operadores = {
        "lontras": {"sdcsc", "defesacivildesantacatarina"},
        "joinville": {"sdcsc", "defesacivildesantacatarina"},
        # O catálogo do INPE publica Morro da Igreja sob o operador DECEA.
        "morroigreja": {"decea"},
    }
    for station, allowed_owners in operadores.items():
        if station in name:
            return owner in allowed_owners
    return False


def find_var(ds, choices):
    lookup = {name.lower(): name for name in ds.variables}
    for candidate in choices:
        if candidate.lower() in lookup:
            return ds.variables[lookup[candidate.lower()]]
    return None


def coherent_reflectivity(patch):
    """Descarta ecos isolados: exige pelo menos 3 pixels de 22 dBZ e adjacência."""
    values = np.asarray(patch, dtype=np.float32)
    valid = np.isfinite(values) & (values >= 22.0)
    count = int(valid.sum())
    adjacency = int((valid[:, 1:] & valid[:, :-1]).sum() + (valid[1:, :] & valid[:-1, :]).sum())
    peak = float(np.nanmax(values)) if np.isfinite(values).any() else -99.0
    coherent = count >= 3 and adjacency >= 1
    return {"peak_dbz": round(peak, 1), "pixels": count, "coherent": bool(coherent), "echo": bool(coherent and peak >= 22)}


def radar_grid(asset_bytes: bytes, item, city):
    with Dataset("inmemory", mode="r", memory=asset_bytes) as ds:
        var = find_var(ds, ("dbz", "DBZ", "reflectivity"))
        if var is None:
            return None
        arr = np.asarray(var[:], dtype=np.float32)
        arr = np.squeeze(arr)
        if arr.ndim == 3:
            # O CAPPI multinível começa em 2 km; índice 1 corresponde a 3 km.
            arr = arr[1 if arr.shape[0] > 1 else 0]
        if arr.ndim != 2 or min(arr.shape) < 20:
            return None
        fill = getattr(var, "_FillValue", None)
        if fill is not None:
            arr = np.where(arr == fill, np.nan, arr)

        lat_var = find_var(ds, ("latitude", "lat"))
        lon_var = find_var(ds, ("longitude", "lon"))
        iy = ix = None
        if lat_var is not None and lon_var is not None:
            lat_grid = np.asarray(lat_var[:])
            lon_grid = np.asarray(lon_var[:])
            if lat_grid.ndim == lon_grid.ndim == 1:
                iy = int(np.nanargmin(np.abs(lat_grid - city["lat"])))
                ix = int(np.nanargmin(np.abs(lon_grid - city["lon"])))
            elif lat_grid.shape == arr.shape and lon_grid.shape == arr.shape:
                distance = (lat_grid - city["lat"]) ** 2 + (lon_grid - city["lon"]) ** 2
                iy, ix = np.unravel_index(np.nanargmin(distance), distance.shape)

        if iy is None or ix is None:
            bbox = item.get("bbox")
            if not bbox or len(bbox) < 4:
                return None
            west, south, east, north = map(float, bbox[:4])
            if not (west <= city["lon"] <= east and south <= city["lat"] <= north):
                return None
            ix = int(round((city["lon"] - west) / max(east - west, 1e-6) * (arr.shape[1] - 1)))
            iy = int(round((north - city["lat"]) / max(north - south, 1e-6) * (arr.shape[0] - 1)))

        y0, y1 = max(0, iy - 4), min(arr.shape[0], iy + 5)
        x0, x1 = max(0, ix - 4), min(arr.shape[1], ix + 5)
        patch = arr[y0:y1, x0:x1]
        return coherent_reflectivity(patch)


def analyze_radar(now: datetime):
    # Consulta uma janela maior para distinguir um radar atrasado de uma fonte sem dados.
    # Somente as três varreduras mais recentes por estação são baixadas.
    start = now - timedelta(minutes=120)
    raw_items = stac_search("br-weather-radar-cappi-1", [-51.0, -29.5, -47.0, -25.0], start, now, 200)
    metadata = sorted({
        (str(i.get("properties", {}).get("owner", "")),
         radar_name(i),
         str(i.get("properties", {}).get("datetime", "")))
        for i in raw_items
    })
    print("[RADAR] Metadados STAC (owner, radar, datetime): " +
          json.dumps(metadata[:60], ensure_ascii=False), flush=True)
    items = [i for i in raw_items if radar_allowed(i)]
    dated = []
    for item in items:
        observed = parse_time(item.get("properties", {}).get("datetime"))
        age = age_minutes(observed, now)
        if observed is not None and age is not None and age <= 125:
            dated.append((observed, age, item))
    if not dated:
        detail = "Catálogo INPE sem item recente dos radares SDC/SC solicitados"
        print("[RADAR] Nenhum item SDC/SC com radar Lontras, Morro da Igreja ou Joinville na janela de 120 min.", flush=True)
        empty = {k: {"rain_confirmed": False, "peak_dbz": None, "radars_with_echo": [],
                     "fresh_echo_scans": 0, "radar_fresh": False} for k in CITIES}
        return empty, {"status": "unavailable", "age_min": None, "observed_at": None, "detail": detail}

    latest_observed, latest_age, _ = max(dated, key=lambda x: x[0])
    by_station = {}
    for observed, age, item in dated:
        if age <= 45:
            by_station.setdefault(radar_name(item), []).append((observed, age, item))
    selected = []
    for station, scans in by_station.items():
        scans.sort(key=lambda x: x[0])
        selected.extend(scans[-3:])
    print(f"[RADAR] {len(items)} item(ns) de estações selecionadas; {len(selected)} varredura(s) CAPPI para leitura.", flush=True)

    frames = []
    for observed, age, item in selected:
        assets = item.get("assets", {})
        asset = assets.get("cappi3km") or assets.get("cappi15l")
        if not asset or not asset.get("href"):
            continue
        try:
            response = session.get(asset["href"], timeout=24)
            response.raise_for_status()
            payload = response.content
            if len(payload) > 80_000_000:
                print(f"[RADAR] Asset grande demais, ignorado: {radar_name(item)} ({len(payload)} bytes).", flush=True)
                continue
            samples = {}
            for key, city in CITIES.items():
                samples[key] = radar_grid(payload, item, city)
            frames.append({"radar": radar_name(item), "time": observed, "age": age, "samples": samples})
        except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
            print(f"[RADAR] Falha ao ler CAPPI de {radar_name(item)}: {exc}", flush=True)
            continue

    per_city = {}
    for key in CITIES:
        by_radar = {}
        for frame in frames:
            sample = frame["samples"].get(key)
            if sample:
                by_radar.setdefault(frame["radar"], []).append({**sample, "time": frame["time"], "age": frame["age"]})
        confirmed = False
        peaks, fresh_hits, names = [], 0, []
        covered_fresh = False
        for name, scans in by_radar.items():
            scans.sort(key=lambda x: x["time"])
            fresh = [x for x in scans if x["age"] <= RADAR_MAX_AGE]
            covered_fresh = covered_fresh or bool(fresh)
            hits = [x for x in fresh if x["echo"]]
            peaks.extend(x["peak_dbz"] for x in fresh)
            if hits:
                names.append(name)
                fresh_hits += len(hits)
            strong_single = any(x["peak_dbz"] >= 38 and x["pixels"] >= 6 for x in hits)
            temporal_pair = any(
                3 <= abs((hits[j]["time"] - hits[i]["time"]).total_seconds()) / 60 <= 25
                for i in range(len(hits)) for j in range(i + 1, len(hits))
            )
            if strong_single or temporal_pair:
                confirmed = True
        per_city[key] = {
            "rain_confirmed": confirmed,
            "peak_dbz": round(max(peaks), 1) if peaks else None,
            "radars_with_echo": names,
            "fresh_echo_scans": fresh_hits,
            "radar_fresh": covered_fresh,
        }

    sensor_names = sorted({radar_name(item) for _, _, item in dated})
    if not frames:
        status = "error" if latest_age <= RADAR_MAX_AGE else "stale"
        detail = "CAPPI recente listado, mas nenhum arquivo pôde ser analisado" if status == "error" else "Última varredura CAPPI atrasada; não usada"
    else:
        status = "fresh" if latest_age <= RADAR_MAX_AGE else "stale"
        detail = ("CAPPI " + age_text(latest_age) + " · " + (", ".join(sensor_names) or "radar SDC/SC"))
        if status != "fresh":
            detail = "Última varredura CAPPI " + age_text(latest_age) + "; não usada como condição atual"
    return per_city, {
        "status": status,
        "age_min": round(latest_age, 1),
        "observed_at": latest_observed.isoformat(),
        "detail": detail,
    }


def age_text(age):
    return "há " + str(round(age)) + " min" if age is not None else "sem horário"


def analyze_satellite(now: datetime):
    # Mantém histórico suficiente para rotular com precisão "atrasado".
    start = now - timedelta(minutes=180)
    items = stac_search("GOES19-L2-CMI-1", [-51.0, -29.5, -47.0, -25.0], start, now, 24)
    dated = []
    for item in items:
        observed = parse_time(item.get("properties", {}).get("datetime"))
        if observed is not None:
            dated.append((observed, item))
    if not dated:
        return {}, {"status": "unavailable", "age_min": None, "detail": "Catálogo GOES-19 sem imagem na janela de 3 h"}
    with_b13 = [(observed, item) for observed, item in dated if "B13" in item.get("assets", {})]
    if not with_b13:
        return {}, {"status": "error", "age_min": None, "detail": "Itens GOES-19 encontrados, mas sem asset B13"}
    observed, item = max(with_b13, key=lambda x: x[0])
    age = age_minutes(observed, now)
    if age is None or age > SAT_MAX_AGE:
        return {}, {"status": "stale", "age_min": round(age, 1) if age is not None else None,
                    "observed_at": observed.isoformat(), "detail": "Imagem GOES-19 atrasada; não usada"}

    try:
        response = session.get(item["assets"]["B13"]["href"], timeout=30)
        response.raise_for_status()
        with Dataset("inmemory", mode="r", memory=response.content) as ds:
            temp_var = find_var(ds, ("CMI", "CMI_C13", "brightness_temperature"))
            if temp_var is None:
                raise ValueError("variável B13 não encontrada")
            image = np.asarray(temp_var[:], dtype=np.float32).squeeze()
            xvar, yvar = find_var(ds, ("x",)), find_var(ds, ("y",))
            projection = find_var(ds, ("goes_imager_projection",))
            if image.ndim != 2 or xvar is None or yvar is None or projection is None:
                raise ValueError("geometria GOES incompleta")
            from pyproj import CRS, Transformer
            height = float(projection.perspective_point_height)
            crs = CRS.from_cf({k: getattr(projection, k) for k in projection.ncattrs()})
            transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
            result = {}
            xs, ys = np.asarray(xvar[:]), np.asarray(yvar[:])
            for key, city in CITIES.items():
                xm, ym = transformer.transform(city["lon"], city["lat"])
                xv, yv = xm / height, ym / height
                ix = int(np.nanargmin(np.abs(xs - xv)))
                iy = int(np.nanargmin(np.abs(ys - yv)))
                patch = image[max(0, iy-2):min(image.shape[0], iy+3), max(0, ix-2):min(image.shape[1], ix+3)]
                valid = patch[np.isfinite(patch) & (patch > 150) & (patch < 340)]
                if not valid.size:
                    result[key] = None
                else:
                    result[key] = {
                        "cloud_fraction": round(float(np.mean(valid < 280.0)), 2),
                        "cold_cloud_fraction": round(float(np.mean(valid < 240.0)), 2),
                        "mean_bt_k": round(float(np.mean(valid)), 1),
                    }
            return result, {"status": "fresh", "age_min": round(age, 1), "observed_at": observed.isoformat(),
                            "detail": "GOES-19 B13 " + age_text(age) + " · topo de nuvens"}
    except Exception as exc:
        print(f"[SATÉLITE] Falha ao analisar GOES-19 B13: {exc}", flush=True)
        return {}, {"status": "error", "age_min": round(age, 1), "observed_at": observed.isoformat(),
                    "detail": "Imagem recente recebida, mas análise B13 indisponível"}


def analyze_simepar(now: datetime):
    url = "https://lb01.simepar.br/riak/pgw-radar/product1.jpeg"
    try:
        response = session.get(url, timeout=12, headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        last_modified = response.headers.get("Last-Modified")
        server_age = None
        if last_modified:
            try:
                server_time = parsedate_to_datetime(last_modified).astimezone(timezone.utc)
                server_age = age_minutes(server_time, now)
            except (TypeError, ValueError, OverflowError):
                server_age = None
        rgb = np.asarray(Image.open(io.BytesIO(response.content)).convert("RGB"), dtype=np.uint8)
        # Máscara ampla de cores de eco para uma checagem regional.
        # O JPEG não traz georreferenciamento pixel a pixel nesta rota.
        r, g, b = rgb[..., 0].astype(int), rgb[..., 1].astype(int), rgb[..., 2].astype(int)
        green_echo = (g > 125) & (g > r * 1.45) & (g > b * 1.25)
        warm_echo = (r > 175) & (g > 65) & (g < 190) & (b > 80)
        fraction = float(np.mean(green_echo | warm_echo))
        # Last-Modified indica a alteração/entrega do arquivo no servidor, não
        # necessariamente o horário da varredura impresso dentro da imagem.
        # Sem validar o timestamp embutido, nunca marcamos o mosaico como fresco.
        return {
            "status": "unknown",
            "age_min": None,
            "server_modified_age_min": round(server_age, 1) if server_age is not None else None,
            "regional_echo_fraction": round(fraction, 4),
            "detail": "Imagem do mosaico recebida; horário da varredura não validado · ecos regionais estimados em "
                      + str(round(fraction * 100, 2)) + "% da imagem",
        }
    except Exception as exc:
        print(f"[SIMEPAR] Falha ao carregar/analisar mosaico: {exc}", flush=True)
        return {"status": "unavailable", "age_min": None, "detail": "Mosaico indisponível"}


def fetch_forecast(city):
    params = {
        "latitude": city["lat"], "longitude": city["lon"],
        "hourly": "weather_code,precipitation_probability,precipitation,rain,showers,cloud_cover,is_day",
        "forecast_days": 2, "timezone": "America/Sao_Paulo",
    }
    return get_json("https://api.open-meteo.com/v1/forecast", params=params, timeout=16)


def symbol_for(code, precip, probability, rain, showers, cloud, day):
    code = int(code) if code is not None else -1
    p = float(precip or 0)
    pr = float(probability or 0)
    r = float(rain or 0)
    sh = float(showers or 0)
    cc = float(cloud or 0)
    if code in (95, 96, 99):
        return "storm"
    if p >= 0.2 or r >= 0.15 or sh >= 0.15 or (pr >= 70 and code in (51, 53, 55, 61, 63, 65, 80, 81, 82)):
        return "rain"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return "drizzle" if p < 0.2 and r < 0.15 and sh < 0.15 else "rain"
    if code in (45, 48):
        return "fog"
    if cc >= 82 or code == 3:
        return "cloudy"
    if cc >= 55 or code == 2:
        return "mostly"
    if cc >= 25 or code == 1:
        return "partly"
    return "clear" if day else "night"


def forecast_slots(payload, now, radar, satellite):
    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])
    if not times:
        return []
    parsed = []
    for i, value in enumerate(times):
        try:
            parsed.append((datetime.fromisoformat(value), i))
        except ValueError:
            continue
    local_now = now.astimezone(LOCAL_TZ).replace(tzinfo=None)
    base = local_now.replace(minute=0, second=0, microsecond=0)
    slots = []
    for offset in range(7):
        target = base + timedelta(hours=offset)
        candidate = min(parsed, key=lambda x: abs((x[0] - target).total_seconds()), default=None)
        if candidate is None or abs((candidate[0] - target).total_seconds()) > 1800:
            slots.append({"time_label": "Agora" if offset == 0 else f"+{offset} h", "icon": "unknown"})
            continue
        i = candidate[1]
        get = lambda key, default=None: hourly.get(key, [default] * len(times))[i] if i < len(hourly.get(key, [])) else default
        icon = symbol_for(get("weather_code"), get("precipitation"), get("precipitation_probability"),
                          get("rain"), get("showers"), get("cloud_cover"), get("is_day", 1))
        if offset == 0:
            if radar.get("rain_confirmed") and radar.get("radar_fresh"):
                icon = "rain"
            elif icon in ("clear", "night", "partly", "mostly", "cloudy") and satellite:
                cf = satellite.get("cloud_fraction")
                if cf is not None:
                    if cf >= 0.78:
                        icon = "cloudy"
                    elif cf >= 0.42:
                        icon = "mostly"
                    elif cf <= 0.20:
                        icon = "clear" if int(get("is_day", 1) or 1) else "night"
        if offset == 1 and radar.get("rain_confirmed") and radar.get("radar_fresh"):
            if float(get("precipitation_probability", 0) or 0) >= 25:
                icon = "rain"
        slots.append({"time_label": "Agora" if offset == 0 else f"+{offset} h", "valid_time": candidate[0].isoformat(),
                      "icon": icon})
    return slots


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="data/previsao.json")
    args = parser.parse_args()
    now = utc_now()
    now_local = now.astimezone(LOCAL_TZ)
    try:
        radar_city, radar_source = analyze_radar(now)
    except Exception as exc:
        print(f"[RADAR] Falha geral na análise CAPPI: {exc}", flush=True)
        radar_city = {k: {"rain_confirmed": False, "peak_dbz": None, "radars_with_echo": [],
                          "fresh_echo_scans": 0, "radar_fresh": False} for k in CITIES}
        radar_source = {"status": "error", "age_min": None, "detail": "Análise de radar indisponível"}
    try:
        satellite_city, satellite_source = analyze_satellite(now)
    except Exception as exc:
        print(f"[SATÉLITE] Falha geral na análise GOES-19: {exc}", flush=True)
        satellite_city = {}
        satellite_source = {"status": "error", "age_min": None, "detail": "Análise de satélite indisponível"}
    try:
        simepar_source = analyze_simepar(now)
    except Exception:
        simepar_source = {"status": "unavailable", "age_min": None, "detail": "Mosaico indisponível"}

    nwp_source = {"status": "fresh", "detail": "Previsão horária Open-Meteo"}
    output_cities = {}
    for key, city in CITIES.items():
        radar = dict(radar_city.get(key, {}))
        radar["radar_fresh"] = bool(radar.get("radar_fresh"))
        try:
            nwp = fetch_forecast(city)
            slots = forecast_slots(nwp, now, radar, satellite_city.get(key))
            if len(slots) != 7 or any(slot.get("icon") == "unknown" for slot in slots):
                nwp_source = {"status": "stale", "detail": "Open-Meteo não forneceu os sete horários completos"}
        except Exception as exc:
            print(f"[PREVISÃO] Falha Open-Meteo para {city['name']}: {exc}", flush=True)
            slots = [{"time_label": "Agora" if i == 0 else f"+{i} h", "icon": "unknown"} for i in range(7)]
            nwp_source = {"status": "error", "detail": "Previsão horária indisponível"}
        output_cities[key] = {"name": city["name"], "slots": slots}

    # A imagem SIMEPAR é uma checagem regional auxiliar; sua ausência não invalida
    # dados locais válidos do CAPPI/GOES nem o prognóstico horário.
    degraded = any(s != "fresh" for s in (radar_source.get("status"), satellite_source.get("status"), nwp_source.get("status")))
    result = {
        "generated_at": now.isoformat(),
        "generated_local": now_local.isoformat(),
        "refresh_minutes": 10,
        "status": "degraded" if degraded else "ok",
        "cities": output_cities,
        "sources": {
            "radar": radar_source,
            "satellite": satellite_source,
            "simepar": simepar_source,
            "nwp": nwp_source,
        },
    }
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(target), "status": result["status"], "sources": result["sources"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
