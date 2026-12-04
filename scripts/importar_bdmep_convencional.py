#!/usr/bin/env python3
"""Importa uma série diária INMET/BDMEP para o acervo histórico do Vale1Km."""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

VARIABLES: list[dict[str, Any]] = [
    {"id": "evaporation_piche_mm", "label": "Evaporação do Piche", "unit": "mm", "match": "EVAPORACAO DO PICHE"},
    {"id": "sunshine_hours", "label": "Insolação total", "unit": "h", "match": "INSOLACAO TOTAL"},
    {"id": "precipitation_mm", "label": "Precipitação", "unit": "mm", "match": "PRECIPITACAO TOTAL"},
    {"id": "air_temperature_max_c", "label": "Temperatura máxima diária", "unit": "°C", "match": "TEMPERATURA MAXIMA"},
    {"id": "air_temperature_mean_compensated_c", "label": "Temperatura média compensada", "unit": "°C", "match": "TEMPERATURA MEDIA COMPENSADA"},
    {"id": "air_temperature_min_c", "label": "Temperatura mínima diária", "unit": "°C", "match": "TEMPERATURA MINIMA"},
    {"id": "relative_humidity_mean_pct", "label": "Umidade relativa média diária", "unit": "%", "match": "UMIDADE RELATIVA DO AR MEDIA DIARIA"},
    {"id": "relative_humidity_min_pct", "label": "Umidade relativa mínima diária", "unit": "%", "match": "UMIDADE RELATIVA DO AR MINIMA DIARIA"},
    {"id": "wind_speed_mean_ms", "label": "Velocidade média diária do vento", "unit": "m/s", "match": "VENTO VELOCIDADE MEDIA DIARIA"},
]

# Envelope amplo de validação para as estações catarinenses.
# Não representa o limite político oficial de SC; os CSVs devem ser solicitados
# no BDMEP com o filtro de localidade/UF Santa Catarina.
SC_BOUNDS = {"south": -29.55, "north": -25.85, "west": -54.05, "east": -48.15}


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char)).upper()
    return re.sub(r"[^A-Z0-9]+", "", text)


def parse_number(value: str | None) -> float | None:
    raw = str(value or "").strip().replace("\u00a0", "")
    if not raw or raw.lower() in {"null", "nan", "none", "-", "-9999", "-9999,0", "-9999.0"}:
        return None
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif "," in raw:
        raw = raw.replace(",", ".")
    try:
        number = float(raw)
    except ValueError:
        return None
    return number if math.isfinite(number) and number != -9999 else None


def parse_date(value: str) -> date | None:
    raw = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def decode_csv(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Não foi possível decodificar o arquivo: {path}")


def parse_bdmep_csv(content: str) -> dict[str, Any]:
    lines = content.replace("\ufeff", "").splitlines()
    metadata: dict[str, str] = {}
    header_index = None
    headers: list[str] = []
    for index, line in enumerate(lines):
        cells = next(csv.reader([line], delimiter=";"))
        if cells and normalize(cells[0]) == "DATAMEDICAO":
            header_index = index
            headers = [cell.strip() for cell in cells]
            while headers and not headers[-1]:
                headers.pop()
            break
        match = re.match(r"^\s*([^:]+):\s*;?\s*(.*?)\s*$", line)
        if match:
            metadata[normalize(match.group(1))] = match.group(2).strip().strip(";").strip()
    if header_index is None:
        raise ValueError("Cabeçalho 'Data Medicao' não encontrado no CSV BDMEP.")

    header_norm = [normalize(item) for item in headers]
    variable_columns: list[tuple[int, dict[str, Any]]] = []
    used_ids: set[str] = set()
    for col_index, heading in enumerate(header_norm[1:], start=1):
        for variable in VARIABLES:
            if normalize(variable["match"]) in heading and variable["id"] not in used_ids:
                variable_columns.append((col_index, variable))
                used_ids.add(variable["id"])
                break
    variable_columns.sort(key=lambda pair: next(i for i, item in enumerate(VARIABLES) if item["id"] == pair[1]["id"]))
    if not variable_columns:
        raise ValueError("Nenhuma das variáveis BDMEP esperadas foi reconhecida.")

    code = re.sub(r"\s+", "", metadata.get("CODIGOESTACAO", ""))
    if not code:
        raise ValueError("O código da estação não está informado no cabeçalho BDMEP.")
    name = metadata.get("NOME", "").strip() or f"ESTAÇÃO {code}"
    lat, lon = parse_number(metadata.get("LATITUDE")), parse_number(metadata.get("LONGITUDE"))
    altitude = parse_number(metadata.get("ALTITUDE"))
    status = metadata.get("SITUACAO", "Não informada").strip() or "Não informada"
    first, last = parse_date(metadata.get("DATAINICIAL", "")), parse_date(metadata.get("DATAFINAL", ""))
    if lat is None or lon is None:
        raise ValueError("Latitude/longitude ausentes ou inválidas no cabeçalho BDMEP.")
    if not (SC_BOUNDS["south"] <= lat <= SC_BOUNDS["north"] and SC_BOUNDS["west"] <= lon <= SC_BOUNDS["east"]):
        raise ValueError(
            f"Estação {code} fora do envelope de coordenadas de Santa Catarina "
            f"({lat}, {lon}). Confira se o CSV foi solicitado para a UF correta."
        )

    records: dict[str, dict[str, float | None]] = {}
    for row in csv.reader(io.StringIO("\n".join(lines[header_index + 1:])), delimiter=";"):
        if not row or not row[0].strip():
            continue
        observed = parse_date(row[0])
        if observed is None:
            continue
        values = {}
        for col_index, variable in variable_columns:
            raw = row[col_index] if col_index < len(row) else None
            values[variable["id"]] = parse_number(raw)
        # Uma data só aparece no índice se pelo menos uma variável tiver valor válido.
        if any(value is not None for value in values.values()):
            records[observed.isoformat()] = values
    if not records:
        raise ValueError(f"O CSV da estação {code} não contém observações válidas.")

    return {
        "id": code, "name": name, "uf": "SC", "lat": lat, "lon": lon,
        "altitude_m": altitude, "status": status,
        "metadata_first_date": first.isoformat() if first else None,
        "metadata_last_date": last.isoformat() if last else None,
        "variables": [item for _, item in variable_columns], "records": records,
    }


def day_bitmap(days: list[str], year: int) -> str:
    """Codifica 366 dias/ano em 92 dígitos hexadecimais, bit mais significativo primeiro."""
    bits = [0] * 368
    for value in days:
        observed = date.fromisoformat(value)
        if observed.year == year:
            bits[observed.timetuple().tm_yday - 1] = 1
    return "".join(
        format(sum(bits[offset + bit] << (3 - bit) for bit in range(4)), "x")
        for offset in range(0, 368, 4)
    )


def write_station(parsed: dict[str, Any], output: Path) -> dict[str, Any]:
    by_year: dict[str, list[str]] = defaultdict(list)
    for value in sorted(parsed["records"]):
        by_year[value[:4]].append(value)
    relative_file = f"convencionais/{parsed['id']}/daily.csv.gz"
    header = ["date", *[item["id"] for item in parsed["variables"]]]
    lines = [";".join(header)]
    for day, values in sorted(parsed["records"].items()):
        cells = [day]
        for variable in parsed["variables"]:
            value = values.get(variable["id"])
            cells.append("" if value is None else format(value, ".12g"))
        lines.append(";".join(cells))
    destination = output / relative_file
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), compresslevel=9, mtime=0))

    definitions = [{key: item[key] for key in ("id", "label", "unit")} for item in parsed["variables"]]
    years = {}
    for year_text, days in sorted(by_year.items()):
        year = int(year_text)
        years[year_text] = {
            "file": relative_file, "format": "csv-gzip", "name": parsed["name"],
            "uf": parsed["uf"], "lat": parsed["lat"], "lon": parsed["lon"],
            "altitude_m": parsed["altitude_m"], "status": parsed["status"],
            "source": "INMET BDMEP", "frequency": "daily",
            "timezone": "America/Sao_Paulo", "first_date": days[0],
            "last_date": days[-1], "day_bitmap": day_bitmap(days, year),
            "record_count": len(days), "variables": definitions,
        }
    return years


def merge_manifest(parsed: dict[str, Any], years: dict[str, Any], path: Path) -> dict[str, Any]:
    if path.exists():
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("schema_version") != 1 or not isinstance(manifest.get("stations"), list):
            raise ValueError("Manifesto histórico incompatível; base preservada.")
    else:
        manifest = {"schema_version": 1, "source": "INMET", "timezone": "UTC", "stations": []}
    station = next((item for item in manifest["stations"] if item.get("id") == parsed["id"]), None)
    if station is None:
        station = {"id": parsed["id"], "years": {}}
        manifest["stations"].append(station)
    station.update({
        "name": parsed["name"], "uf": parsed["uf"], "source": "INMET BDMEP",
        "network": "convencional", "status": parsed["status"],
        "lat": parsed["lat"], "lon": parsed["lon"], "altitude_m": parsed["altitude_m"],
        "metadata_first_date": parsed["metadata_first_date"],
        "metadata_last_date": parsed["metadata_last_date"],
    })
    station.setdefault("years", {}).update(years)
    manifest["stations"] = sorted(manifest["stations"], key=lambda item: (item.get("name", ""), item["id"]))
    manifest["station_count"] = len(manifest["stations"])
    manifest["years_included"] = sorted({
        int(year) for item in manifest["stations"] for year in item.get("years", {})
    })
    manifest["generated_at_utc"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    manifest["status"] = "ready"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True, help="CSV diário exportado do BDMEP.")
    parser.add_argument("--output", type=Path, default=Path("data/historico/inmet"))
    args = parser.parse_args()
    parsed = parse_bdmep_csv(decode_csv(args.csv))
    years = write_station(parsed, args.output)
    manifest = merge_manifest(parsed, years, args.output / "manifest.json")
    count = sum(item["record_count"] for item in years.values())
    print(f"{parsed['id']} · {parsed['name']}: {count:,} dias válidos; {len(years)} anos; {len(parsed['variables'])} variáveis.")
    print(f"Catálogo atualizado: {manifest['station_count']} estações.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
