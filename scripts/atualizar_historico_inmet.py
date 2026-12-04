#!/usr/bin/env python3
"""Baixa e compacta séries horárias automáticas de todas as estações do INMET em Santa Catarina.

A UF é confirmada pelos metadados e/ou pelo nome oficial do CSV. Coordenadas
são validadas numericamente, sem restringir a coleta a uma região do estado.
O download ocorre somente quando este script é executado pelo GitHub Actions.
Os ZIPs brutos ficam no runner; apenas séries normalizadas de SC são versionadas.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import re
import sys
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

SOURCE_URL = "https://portal.inmet.gov.br/uploads/dadoshistoricos/{year}.zip"
MIN_YEAR = 2000
MAX_YEAR = datetime.now(timezone.utc).year

VARIABLES: list[dict[str, Any]] = [
    {"id": "precipitation_mm", "label": "Precipitação", "unit": "mm", "match": ["PRECIPITACAO TOTAL HORARIO"]},
    {"id": "station_pressure_hpa", "label": "Pressão atmosférica na estação", "unit": "hPa", "match": ["PRESSAO ATMOSFERICA AO NIVEL DA ESTACAO HORARIA"]},
    {"id": "pressure_max_hpa", "label": "Pressão máxima na hora anterior", "unit": "hPa", "match": ["PRESSAO ATMOSFERICA MAX NA HORA ANT"]},
    {"id": "pressure_min_hpa", "label": "Pressão mínima na hora anterior", "unit": "hPa", "match": ["PRESSAO ATMOSFERICA MIN NA HORA ANT"]},
    {"id": "global_radiation_kj_m2", "label": "Radiação global", "unit": "kJ/m²", "match": ["RADIACAO GLOBAL"]},
    {"id": "air_temperature_c", "label": "Temperatura do ar", "unit": "°C", "match": ["TEMPERATURA DO AR BULBO SECO HORARIA"]},
    {"id": "air_temperature_max_c", "label": "Temperatura máxima na hora anterior", "unit": "°C", "match": ["TEMPERATURA MAXIMA NA HORA ANT"]},
    {"id": "air_temperature_min_c", "label": "Temperatura mínima na hora anterior", "unit": "°C", "match": ["TEMPERATURA MINIMA NA HORA ANT"]},
    {"id": "dew_point_c", "label": "Temperatura do ponto de orvalho", "unit": "°C", "match": ["TEMPERATURA DO PONTO DE ORVALHO"]},
    {"id": "relative_humidity_pct", "label": "Umidade relativa", "unit": "%", "match": ["UMIDADE RELATIVA DO AR HORARIA"]},
    {"id": "relative_humidity_max_pct", "label": "Umidade relativa máxima", "unit": "%", "match": ["UMIDADE REL MAX NA HORA ANT"]},
    {"id": "relative_humidity_min_pct", "label": "Umidade relativa mínima", "unit": "%", "match": ["UMIDADE REL MIN NA HORA ANT"]},
    {"id": "wind_direction_deg", "label": "Direção do vento", "unit": "°", "match": ["VENTO DIRECAO HORARIA"]},
    {"id": "wind_gust_ms", "label": "Rajada máxima do vento", "unit": "m/s", "match": ["VENTO RAJADA MAXIMA"]},
    {"id": "wind_speed_ms", "label": "Velocidade do vento", "unit": "m/s", "match": ["VENTO VELOCIDADE HORARIA"]},
]
VARIABLE_BY_ID = {item["id"]: item for item in VARIABLES}


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(char for char in text if not unicodedata.combining(char)).upper().strip()


def parse_number(value: str | None) -> float | None:
    raw = str(value or "").strip().replace("\u00a0", "")
    # O ZIP oficial usa "LATITUDE:; -26,897" — o valor chega com o ';' do separador.
    raw = raw.lstrip(";").strip().replace(" ", "").rstrip("°º")
    if not raw or raw in {"-9999", "-9999.0", "-9999,0", "-"}:
        return None
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif "," in raw:
        raw = raw.replace(",", ".")
    try:
        result = float(raw)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def parse_date(value: str) -> date | None:
    raw = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def parse_hour(value: str) -> tuple[int, int] | None:
    raw = re.sub(r"\s*UTC\s*$", "", str(value or "").strip(), flags=re.I)
    match = re.match(r"^(\d{1,2}):(\d{2})$", raw)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
    else:
        match = re.match(r"^(\d{3,4})$", raw)
        if not match:
            return None
        digits = match.group(1).zfill(4)
        hour, minute = int(digits[:2]), int(digits[2:])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def valid_coordinates(lat: float, lon: float) -> bool:
    """Reject impossible geographic coordinates without excluding any part of SC."""
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def normalize_uf(value: str | None) -> str | None:
    """Normaliza a UF sem confundir o código da região com a unidade federativa."""
    raw = normalize(str(value or ""))
    raw = re.sub(r"\s+", " ", raw).strip(" .;")
    if not raw:
        return None
    if "SANTA CATARINA" in raw:
        return "SC"
    return raw if re.fullmatch(r"[A-Z]{2}", raw) else None


def uf_from_filename(filename: str) -> str | None:
    """Extrai a UF do padrão oficial INMET_<região>_<UF>_<código>_..."""
    basename = Path(filename).name.upper()
    match = re.match(r"^INMET_[A-Z]{1,2}_([A-Z]{2})_", basename)
    return match.group(1) if match else None


def parse_station_csv(
    content: str,
    filename: str = "estacao.csv",
    diagnostics: Counter[str] | None = None,
) -> dict[str, Any] | None:
    """Interpreta layouts históricos do INMET (até 2018 e a partir de 2019).

    Quando informado, diagnostics conta explicitamente o motivo pelo qual
    cada arquivo foi descartado, facilitando auditar anos sem séries regionais.
    """
    def reject(reason: str) -> None:
        if diagnostics is not None:
            diagnostics[reason] += 1
        return None

    lines = content.replace("\ufeff", "").splitlines()
    metadata: dict[str, str] = {}
    header_index = -1
    headers: list[str] = []
    delimiter = ";"

    for index, line in enumerate(lines[:50]):
        if ":" in line and index < 30:
            key, value = line.split(":", 1)
            metadata[normalize(key).strip(";")] = value.strip().lstrip(";").strip()
        candidate_delimiter = ";" if ";" in line else ("," if "," in line else ";")
        try:
            cells = next(csv.reader([line], delimiter=candidate_delimiter))
        except (csv.Error, StopIteration):
            continue
        if len(cells) >= 3 and normalize(cells[0]).startswith("DATA") and normalize(cells[1]).startswith("HORA"):
            header_index = index
            headers = [cell.strip().strip('"') for cell in cells]
            delimiter = candidate_delimiter
            break

    if header_index < 0:
        return reject("header_not_found")

    metadata_uf = normalize_uf(metadata.get("UF"))
    filename_uf = uf_from_filename(filename)

    # O nome oficial do CSV também codifica a UF. Use-o quando o metadado
    # estiver ausente ou fora do padrão, mas nunca oculte uma divergência
    # entre dois códigos válidos.
    if metadata_uf and filename_uf and metadata_uf != filename_uf:
        return reject("uf_metadata_filename_mismatch")
    uf = metadata_uf or filename_uf
    if uf is None:
        return reject("uf_unresolved")
    if uf != "SC":
        return reject("not_santa_catarina")

    lat = parse_number(metadata.get("LATITUDE"))
    lon = parse_number(metadata.get("LONGITUDE"))
    if lat is None or lon is None:
        return reject("coordinates_missing")
    if not valid_coordinates(lat, lon):
        return reject("coordinates_invalid")

    code = (
        metadata.get("CODIGO (WMO)")
        or metadata.get("CODIGO")
        or metadata.get("ID ESTACAO")
        or ""
    ).strip().upper()
    if not code:
        match = re.search(r"_([A-Z]\d{3})_", filename.upper())
        if match:
            code = match.group(1)
    if not code:
        return reject("station_code_missing")

    name = metadata.get("ESTACAO", "").strip() or filename.rsplit(".", 1)[0]
    altitude = parse_number(metadata.get("ALTITUDE"))
    # Remove punctuation for robust matching across INMET header variants.
    normalized_headers = [re.sub(r"[^A-Z0-9]+", "", normalize(item)) for item in headers]
    recognized: dict[str, int] = {}
    for column_index, header in enumerate(normalized_headers):
        for variable in VARIABLES:
            aliases = (re.sub(r"[^A-Z0-9]+", "", alias) for alias in variable["match"])
            if any(alias in header for alias in aliases):
                recognized[variable["id"]] = column_index
                break

    date_index = next((i for i, name_ in enumerate(normalized_headers) if name_.startswith("DATA")), None)
    hour_index = next((i for i, name_ in enumerate(normalized_headers) if name_.startswith("HORA")), None)
    if date_index is None or hour_index is None or not recognized:
        return reject("observation_columns_not_recognized")

    records: dict[int, dict[str, float]] = {}
    data_text = "\n".join(lines[header_index + 1 :])
    reader = csv.reader(io.StringIO(data_text), delimiter=delimiter)
    for cells in reader:
        if len(cells) <= max(date_index, hour_index):
            continue
        observed_day = parse_date(cells[date_index])
        clock = parse_hour(cells[hour_index])
        if observed_day is None or clock is None:
            continue
        try:
            stamp = int(datetime(
                observed_day.year, observed_day.month, observed_day.day,
                clock[0], clock[1], tzinfo=timezone.utc
            ).timestamp())
        except ValueError:
            continue
        values: dict[str, float] = {}
        for variable_id, column_index in recognized.items():
            if column_index < len(cells):
                value = parse_number(cells[column_index])
                if value is not None:
                    values[variable_id] = value
        if values:
            records.setdefault(stamp, {}).update(values)

    if not records:
        return reject("no_valid_observations")
    return {
        "id": code,
        "name": name,
        "uf": uf,
        "lat": lat,
        "lon": lon,
        "altitude_m": altitude,
        "variables": sorted({key for row in records.values() for key in row}),
        "records": records,
    }


def merge_station(target: dict[str, Any], parsed: dict[str, Any]) -> None:
    if parsed["id"] not in target:
        target[parsed["id"]] = {
            key: parsed[key] for key in ("id", "name", "uf", "lat", "lon", "altitude_m")
        }
        target[parsed["id"]]["records"] = {}
    station = target[parsed["id"]]
    # Preserva a metadata mais recente encontrada dentro do ZIP.
    for key in ("name", "lat", "lon", "altitude_m"):
        if parsed.get(key) is not None:
            station[key] = parsed[key]
    for stamp, values in parsed["records"].items():
        station["records"].setdefault(stamp, {}).update(values)


def download_archive(year: int, destination: Path) -> Path:
    """Baixa um ZIP completo, repetindo transferências interrompidas.

    O arquivo parcial nunca é usado pelo processador: só é promovido após
    conferir Content-Length (quando fornecido), integridade ZIP e CRC dos membros.
    """
    try:
        import requests
    except ImportError as exc:
        raise RuntimeError("A dependência requests não está instalada.") from exc

    url = SOURCE_URL.format(year=year)
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; Vale1Km-Historical-Collector/1.0)",
        "Accept": "application/zip,application/octet-stream,*/*",
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    max_attempts = 6

    for attempt in range(1, max_attempts + 1):
        received = 0
        try:
            print(
                f"Baixando arquivo anual do INMET: {year} "
                f"(tentativa {attempt}/{max_attempts}) — {url}",
                flush=True,
            )
            with requests.get(
                url, headers=headers, stream=True, timeout=(30, 300)
            ) as response:
                response.raise_for_status()
                try:
                    expected = int(response.headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    expected = 0

                with partial.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            handle.write(chunk)
                            received += len(chunk)

            if expected and received != expected:
                raise OSError(
                    f"transferência incompleta: recebidos {received} de {expected} bytes"
                )
            if not zipfile.is_zipfile(partial):
                raise zipfile.BadZipFile("o conteúdo recebido não é um ZIP válido")
            with zipfile.ZipFile(partial) as archive:
                damaged_member = archive.testzip()
                if damaged_member:
                    raise zipfile.BadZipFile(
                        f"CRC inválido no membro {damaged_member!r}"
                    )

            partial.replace(destination)
            size_mb = destination.stat().st_size / (1024 * 1024)
            print(f"Arquivo {year} recebido e validado: {size_mb:.1f} MiB", flush=True)
            return destination

        except (requests.exceptions.RequestException, OSError, zipfile.BadZipFile) as exc:
            partial.unlink(missing_ok=True)
            if attempt >= max_attempts:
                raise RuntimeError(
                    f"Não foi possível baixar/validar o ZIP do INMET de {year} "
                    f"após {max_attempts} tentativas. Último erro: {exc}"
                ) from exc
            delay = min(60, 5 * (2 ** (attempt - 1)))
            print(
                f"Falha temporária no ZIP de {year}: {exc}. "
                f"Nova tentativa em {delay}s.",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(delay)

    raise RuntimeError(f"Falha inesperada ao baixar o arquivo do INMET de {year}.")


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "schema_version": 1,
            "source": "INMET",
            "source_url": "https://portal.inmet.gov.br/dadoshistoricos",
            "timezone": "UTC",
            "region": {
                "name": "Santa Catarina — cobertura estadual",
                "state": "SC",
                "coverage": "statewide",
                "filter": "UF=SC nos metadados ou no nome oficial do CSV; coordenadas geográficas válidas",
                "is_official_boundary": False,
            },
            "stations": [],
        }
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if document.get("schema_version") != 1 or not isinstance(document.get("stations"), list):
            raise ValueError("schema incompatível")
        return document
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"Manifesto anterior inválido; interrompendo para não sobrescrever a base: {exc}") from exc


def process_year(year: int, archive: Path, output: Path) -> dict[str, dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    diagnostics: Counter[str] = Counter()
    with zipfile.ZipFile(archive) as zipped:
        csv_files = [item for item in zipped.infolist() if not item.is_dir() and item.filename.lower().endswith(".csv")]
        if not csv_files:
            raise RuntimeError(f"O ZIP de {year} não contém CSVs.")
        for number, item in enumerate(csv_files, start=1):
            try:
                raw = zipped.read(item)
                try:
                    content = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    content = raw.decode("cp1252", errors="replace")
                parsed = parse_station_csv(content, Path(item.filename).name, diagnostics)
                if parsed:
                    diagnostics["accepted"] += 1
                    merge_station(grouped, parsed)
            except (UnicodeDecodeError, csv.Error, OSError) as exc:
                diagnostics["file_read_error"] += 1
                print(f"Aviso: arquivo ignorado ({item.filename}): {exc}", file=sys.stderr)
            if number % 100 == 0:
                print(f"{year}: {number}/{len(csv_files)} arquivos analisados", flush=True)

    summary = ", ".join(f"{key}={value}" for key, value in sorted(diagnostics.items()))
    print(
        f"{year}: {len(csv_files)} CSVs analisados; "
        f"{len(grouped)} estações de SC reconhecidas. Diagnóstico: {summary or 'sem arquivos CSV'}",
        flush=True,
    )

    year_entries: dict[str, dict[str, Any]] = {}
    for station_id, station in sorted(grouped.items()):
        stamps = sorted(station["records"])
        variable_ids = [
            item["id"] for item in VARIABLES
            if any(item["id"] in station["records"][stamp] for stamp in stamps)
        ]
        if not variable_ids:
            continue
        records = [
            [stamp, *[station["records"][stamp].get(variable_id) for variable_id in variable_ids]]
            for stamp in stamps
        ]
        days = sorted({datetime.fromtimestamp(stamp, timezone.utc).date().isoformat() for stamp in stamps})
        station_dir = output / str(year)
        station_dir.mkdir(parents=True, exist_ok=True)
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", station_id)
        relative_file = f"{year}/{safe_id}.json.gz"
        payload = {
            "schema_version": 1,
            "source": "INMET",
            "station_id": station_id,
            "year": year,
            "timezone": "UTC",
            "variables": [
                {key: item[key] for key in ("id", "label", "unit")}
                for item in VARIABLES if item["id"] in variable_ids
            ],
            "records": records,
        }
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = gzip.compress(encoded, compresslevel=9, mtime=0)
        target_file = output / relative_file
        target_file.write_bytes(compressed)
        year_entries[station_id] = {
            "file": relative_file,
            "name": station["name"],
            "uf": station["uf"],
            "lat": station["lat"],
            "lon": station["lon"],
            "altitude_m": station["altitude_m"],
            "first_utc": datetime.fromtimestamp(stamps[0], timezone.utc).isoformat().replace("+00:00", "Z"),
            "last_utc": datetime.fromtimestamp(stamps[-1], timezone.utc).isoformat().replace("+00:00", "Z"),
            "days": days,
            "record_count": len(records),
            "variables": variable_ids,
        }
        print(f"{year} · {station_id} {station['name']}: {len(records):,} observações", flush=True)
    if not year_entries:
        print(f"Aviso: nenhum CSV de SC teve observações válidas em {year}.")
    return year_entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-year", type=int, required=True)
    parser.add_argument("--end-year", required=True, help="Ano final ou 'current'.")
    parser.add_argument("--output", type=Path, default=Path("data/historico/inmet"))
    args = parser.parse_args()

    end_year = MAX_YEAR if str(args.end_year).lower() in {"current", "atual"} else int(args.end_year)
    if args.start_year < MIN_YEAR or end_year > MAX_YEAR or args.start_year > end_year:
        parser.error(f"Intervalo inválido. Use {MIN_YEAR} a {MAX_YEAR}, com início <= fim.")

    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    manifest = load_manifest(manifest_path)
    indexed = {item["id"]: item for item in manifest["stations"] if isinstance(item, dict) and item.get("id")}
    years_without_sc_series = set(
        manifest.get("years_without_sc_series", manifest.get("years_without_regional_series", []))
    )
    years_checked = set(manifest.get("years_checked", []))

    import tempfile
    with tempfile.TemporaryDirectory(prefix="vale1km-inmet-") as temp:
        temp_dir = Path(temp)
        # Antes da importação longa, valide o parser em 2018 quando esse ano
        # fizer parte do intervalo. É um ano com cobertura automática ampla e
        # evita baixar todos os ZIPs caso a identificação da UF esteja quebrada.
        validation_year = 2018 if args.start_year <= 2018 <= end_year else None
        validation_data: dict[str, dict[str, Any]] | None = None
        if validation_year is not None:
            validation_archive = download_archive(
                validation_year, temp_dir / f"{validation_year}.zip"
            )
            validation_data = process_year(validation_year, validation_archive, output)
            if not validation_data:
                raise RuntimeError(
                    f"Pré-validação do INMET falhou em {validation_year}: "
                    "nenhuma estação de SC foi reconhecida. "
                    "A importação completa foi interrompida antes de baixar os demais anos."
                )
            print(
                f"Pré-validação aprovada: {len(validation_data)} estações regionais "
                f"reconhecidas em {validation_year}.",
                flush=True,
            )

        for year in range(args.start_year, end_year + 1):
            if year == validation_year and validation_data is not None:
                year_data = validation_data
            else:
                archive = download_archive(year, temp_dir / f"{year}.zip")
                year_data = process_year(year, archive, output)
            years_checked.add(year)
            if not year_data:
                years_without_sc_series.add(year)
            else:
                years_without_sc_series.discard(year)
            for station_id, year_entry in year_data.items():
                item = indexed.setdefault(station_id, {
                    "id": station_id,
                    "name": year_entry["name"],
                    "uf": year_entry["uf"],
                    "years": {},
                })
                item["name"] = year_entry["name"]
                item["uf"] = year_entry["uf"]
                item.setdefault("years", {})[str(year)] = year_entry

    if not indexed:
        raise RuntimeError(
            "Nenhuma estação de SC foi reconhecida em todo o intervalo. "
            "A coleta foi interrompida para não publicar um catálogo vazio; "
            "consulte os diagnósticos por ano acima."
        )
    manifest["region"] = {
        "name": "Santa Catarina — cobertura estadual",
        "state": "SC",
        "coverage": "statewide",
        "filter": "UF=SC nos metadados ou no nome oficial do CSV; coordenadas geográficas válidas",
        "is_official_boundary": False,
    }
    manifest["years_without_sc_series"] = sorted(years_without_sc_series)
    manifest.pop("years_without_regional_series", None)
    manifest["stations"] = sorted(indexed.values(), key=lambda item: (item.get("name", ""), item["id"]))
    manifest["status"] = "ready"
    manifest["years_checked"] = sorted(years_checked)
    manifest["years_without_regional_series"] = sorted(years_without_regional_series)
    manifest["generated_at_utc"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    manifest["years_included"] = sorted({
        int(year) for station in manifest["stations"] for year in station.get("years", {})
    })
    manifest["station_count"] = len(manifest["stations"])
    temporary = manifest_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(manifest_path)
    print(
        f"Manifesto atualizado: {manifest['station_count']} estações; "
        f"anos {manifest['years_included'][0] if manifest['years_included'] else '—'}–"
        f"{manifest['years_included'][-1] if manifest['years_included'] else '—'}.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
