#!/usr/bin/env python3
"""Importa dados horários ambientais da rede Epagri/Ciram para o Vale1Km.

Os horários do CSV são mantidos exatamente como aparecem na origem. Como a
exportação não informa o fuso, são codificados como relógio neutro UTC apenas
para preservar o calendário e a hora exibidos no arquivo.
"""
from __future__ import annotations
import argparse, csv, gzip, io, json, math, re, unicodedata, zipfile
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

SOURCE = "Epagri/Ciram — Dados Ambientais de Santa Catarina"
TIME_BASIS = "Hora registrada no CSV; o arquivo não informa explicitamente o fuso horário."
SC_BOUNDS = {"south": -29.55, "north": -25.85, "west": -54.05, "east": -48.15}
VARIABLES: list[dict[str, str]] = [
    {"id":"air_temperature_c","label":"Temperatura do ar","unit":"°C","header":"TEMPARINSTC"},
    {"id":"air_temperature_min_c","label":"Temperatura mínima","unit":"°C","header":"TEMPMINC"},
    {"id":"air_temperature_max_c","label":"Temperatura máxima","unit":"°C","header":"TEMPMAXC"},
    {"id":"wind_speed_mean_ms","label":"Velocidade média do vento","unit":"m/s","header":"VELMEDIAVENTOMS"},
    {"id":"wind_direction_deg","label":"Direção média do vento","unit":"°","header":"DIRMEDIAVENTOGRAUS"},
    {"id":"wind_gust_max_ms","label":"Velocidade máxima do vento","unit":"m/s","header":"VENTOMAXMS"},
    {"id":"station_pressure_mb","label":"Pressão atmosférica","unit":"mB","header":"PRESSAOATMMB"},
    {"id":"relative_humidity_mean_pct","label":"Umidade relativa média","unit":"%","header":"UMIDRELMEDIAPCT"},
    {"id":"precipitation_mm","label":"Precipitação","unit":"mm","header":"PRECIPITACAOMM"},
    {"id":"tide_height_cm","label":"Altura da maré","unit":"cm","header":"ALTURADAMARECM"},
]

def normalize(value: str) -> str:
    raw=unicodedata.normalize("NFKD",str(value or ""))
    raw="".join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r"[^A-Z0-9]+","",raw.upper())

def parse_number(value: str | None) -> float | None:
    raw=str(value or "").strip().replace("\u00a0","")
    if not raw or raw.lower() in {"null","nan","none","-"}: return None
    if "," in raw and "." in raw: raw=raw.replace(".","").replace(",",".")
    elif "," in raw: raw=raw.replace(",",".")
    try: number=float(raw)
    except ValueError: return None
    if not math.isfinite(number) or number in {9999.9,-9999.0,-9999.9}: return None
    return number

def parse_datetime(date_value: str, time_value: str | None = None) -> datetime | None:
    raw=str(date_value or "").strip()
    if time_value is not None: raw=f"{raw} {str(time_value).strip()}"
    for fmt in ("%d/%m/%Y %H:%M:%S","%d/%m/%Y %H:%M","%Y-%m-%d %H:%M:%S","%Y-%m-%d %H:%M","%Y/%m/%d %H:%M:%S","%Y/%m/%d %H:%M"):
        try: return datetime.strptime(raw,fmt)
        except ValueError: pass
    return None

def day_bitmap(days: set[str], year: int) -> str:
    bits=[0]*368
    for value in days:
        observed=date.fromisoformat(value)
        if observed.year==year: bits[observed.timetuple().tm_yday-1]=1
    return "".join(format(sum(bits[o+b] << (3-b) for b in range(4)),"x") for o in range(0,368,4))

def parse_station_csv(content: str, filename: str) -> dict[str, Any]:
    reader=csv.reader(io.StringIO(content))
    try: metadata=next(reader); headers=next(reader)
    except StopIteration as exc: raise ValueError(f"{filename}: CSV sem as duas linhas iniciais esperadas.") from exc
    while metadata and not metadata[-1].strip(): metadata.pop()
    while headers and not headers[-1].strip(): headers.pop()
    if len(metadata)<6: raise ValueError(f"{filename}: metadados da estação incompletos.")
    code=metadata[0].strip()
    if not code.isdigit(): raise ValueError(f"{filename}: código da estação inválido: {code!r}.")
    match=re.search(r"dados_download(\d+)\.csv$",Path(filename).name,re.I)
    if match and match.group(1)!=code: raise ValueError(f"{filename}: código no nome do arquivo não corresponde ao metadado {code}.")
    name,municipality=metadata[1].strip(),metadata[2].strip()
    lat,lon,altitude=parse_number(metadata[3]),parse_number(metadata[4]),parse_number(metadata[5])
    if lat is None or lon is None: raise ValueError(f"{filename}: latitude/longitude ausentes ou inválidas.")
    if not (SC_BOUNDS["south"]<=lat<=SC_BOUNDS["north"] and SC_BOUNDS["west"]<=lon<=SC_BOUNDS["east"]):
        raise ValueError(f"{filename}: estação {code} fora do envelope de validação de SC ({lat}, {lon}).")
    normalized=[normalize(x) for x in headers]
    date_time_index=next((i for i,x in enumerate(normalized) if x in {"DATAHORARIO","DATAHORA"}),None)
    date_index=next((i for i,x in enumerate(normalized) if x=="DATA"),None)
    time_index=next((i for i,x in enumerate(normalized) if x=="HORARIO"),None)
    if date_time_index is None and (date_index is None or time_index is None):
        raise ValueError(f"{filename}: coluna Data Horario (ou Data + Horario) não encontrada.")
    columns=[]
    for variable in VARIABLES:
        index=next((i for i,x in enumerate(normalized) if x==variable["header"]),None)
        if index is not None: columns.append((index,variable))
    if not columns: raise ValueError(f"{filename}: nenhuma variável meteorológica reconhecida.")
    records_by_year: dict[int,list[list[float|int|None]]]=defaultdict(list)
    days_by_year: dict[int,set[str]]=defaultdict(set)
    raw_days_by_year: dict[int,set[str]]=defaultdict(set)
    seen=set(); data_rows=valid_rows=0
    time_index_for_length=date_time_index if date_time_index is not None else max(date_index or 0,time_index or 0)
    for line_number,row in enumerate(reader,start=3):
        if not row or len(row)<=time_index_for_length: continue
        observed=parse_datetime(row[date_time_index]) if date_time_index is not None else parse_datetime(row[date_index],row[time_index])
        if observed is None:
            if any(cell.strip() for cell in row): raise ValueError(f"{filename}:{line_number}: data/hora não reconhecida: {row[:3]!r}.")
            continue
        data_rows+=1; raw_days_by_year[observed.year].add(observed.date().isoformat())
        # Codificação neutra: preserva literalmente a hora do CSV sem afirmar UTC.
        stamp=int(observed.replace(tzinfo=timezone.utc).timestamp())
        if stamp in seen: raise ValueError(f"{filename}:{line_number}: horário duplicado {observed!s}.")
        seen.add(stamp)
        values=[parse_number(row[i] if i<len(row) else None) for i,_ in columns]
        if not any(v is not None for v in values): continue
        records_by_year[observed.year].append([stamp,*values])
        days_by_year[observed.year].add(observed.date().isoformat()); valid_rows+=1
    raw_days=[d for group in raw_days_by_year.values() for d in group]
    return {
        "id":f"EPAGRI-{code}","code":code,"name":name,"municipality":municipality,"uf":"SC",
        "lat":lat,"lon":lon,"altitude_m":altitude,
        "variables":[dict(v) for _,v in columns],"records_by_year":records_by_year,"days_by_year":days_by_year,
        "data_rows":data_rows,"valid_rows":valid_rows,
        "raw_first_date":min(raw_days) if raw_days else None,"raw_last_date":max(raw_days) if raw_days else None,
    }

def write_station(parsed: dict[str,Any], output: Path) -> dict[str,dict[str,Any]]:
    years={}
    definitions=[{k:v[k] for k in ("id","label","unit")} for v in parsed["variables"]]
    for year,records in sorted(parsed["records_by_year"].items()):
        records.sort(key=lambda row:int(row[0])); relative=f"{year}/{parsed['code']}.json.gz"
        payload={"schema_version":1,"source":SOURCE,"station_id":parsed["id"],"code":parsed["code"],"year":year,
                 "frequency":"hourly","timestamp_encoding":"source_wall_clock_encoded_as_utc_without_offset_conversion",
                 "time_basis":TIME_BASIS,"variables":definitions,"records":records}
        encoded=json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode("utf-8")
        destination=output/relative; destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_bytes(gzip.compress(encoded,compresslevel=6,mtime=0))
        days=parsed["days_by_year"][year]
        years[str(year)]={"file":relative,"storage":"epagri","format":"json-gzip","name":parsed["name"],"uf":"SC",
          "lat":parsed["lat"],"lon":parsed["lon"],"altitude_m":parsed["altitude_m"],"source":SOURCE,
          "frequency":"hourly","timezone":None,"time_label":"Horário indicado no CSV; fuso não informado pela fonte",
          "timestamp_encoding":"source_wall_clock_encoded_as_utc_without_offset_conversion",
          "first_date":min(days),"last_date":max(days),"day_bitmap":day_bitmap(days,year),
          "record_count":len(records),"variables":definitions}
    return years

def import_zip(zip_path: Path, output: Path, manifest_path: Path) -> dict[str,int]:
    if not zip_path.is_file(): raise FileNotFoundError(f"ZIP não encontrado: {zip_path}")
    if manifest_path.exists():
        manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("schema_version")!=1 or not isinstance(manifest.get("stations"),list):
            raise ValueError("Manifesto histórico incompatível; base preservada.")
    else: manifest={"schema_version":1,"source":"INMET","timezone":"UTC","stations":[]}
    indexed={item["id"]:item for item in manifest["stations"] if isinstance(item,dict) and item.get("id")}
    imported_codes=set(); total_rows=total_valid=0; output.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        members=[m for m in archive.infolist() if not m.is_dir() and m.filename.lower().endswith(".csv")]
        if not members: raise ValueError("O ZIP não contém arquivos CSV.")
        for member in sorted(members,key=lambda m:m.filename.lower()):
            raw=archive.read(member)
            try: content=raw.decode("utf-8-sig")
            except UnicodeDecodeError: content=raw.decode("cp1252")
            parsed=parse_station_csv(content,member.filename)
            if parsed["code"] in imported_codes: raise ValueError(f"Código Epagri duplicado no ZIP: {parsed['code']}.")
            imported_codes.add(parsed["code"]); station_years=write_station(parsed,output)
            station=indexed.setdefault(parsed["id"],{"id":parsed["id"],"years":{}})
            station.update({"code":parsed["code"],"name":parsed["name"],"municipality":parsed["municipality"],
              "uf":"SC","network":"epagri",
              "station_type":"maregráfica" if any(v["id"]=="tide_height_cm" for v in parsed["variables"]) else "meteorológica",
              "source":SOURCE,"lat":parsed["lat"],"lon":parsed["lon"],"altitude_m":parsed["altitude_m"],
              "time_basis":TIME_BASIS,"data_rows_in_received_file":parsed["data_rows"],
              "valid_rows_in_received_file":parsed["valid_rows"],"received_first_date":parsed["raw_first_date"],
              "received_last_date":parsed["raw_last_date"]})
            station.setdefault("years",{}).update(station_years)
            total_rows+=parsed["data_rows"]; total_valid+=parsed["valid_rows"]
            if not parsed["valid_rows"]: print(f"Aviso: estação {parsed['code']} sem valores válidos; mantida apenas no inventário.")
    manifest["stations"]=sorted(indexed.values(),key=lambda x:(x.get("name",""),x["id"]))
    manifest["station_count"]=len(manifest["stations"])
    manifest["years_included"]=sorted({int(y) for s in manifest["stations"] for y in s.get("years",{})})
    sources=set(manifest.get("sources",[])); sources.add(SOURCE); manifest["sources"]=sorted(sources)
    manifest["generated_at_utc"]=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
    manifest["status"]="ready"
    manifest_path.parent.mkdir(parents=True,exist_ok=True)
    tmp=manifest_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8"); tmp.replace(manifest_path)
    print(f"Importação Epagri: {len(imported_codes)} estações; {total_rows:,} linhas horárias; {total_valid:,} com ao menos uma variável válida. Catálogo: {manifest['station_count']} estações.")
    return {"stations":len(imported_codes),"data_rows":total_rows,"valid_rows":total_valid}

def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip",type=Path,required=True,help="ZIP com um CSV por estação Epagri/Ciram.")
    parser.add_argument("--output",type=Path,default=Path("data/historico/epagri"))
    parser.add_argument("--manifest",type=Path,default=Path("data/historico/inmet/manifest.json"))
    args=parser.parse_args(); import_zip(args.zip,args.output,args.manifest); return 0

if __name__=="__main__": raise SystemExit(main())
