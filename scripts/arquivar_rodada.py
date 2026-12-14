#!/usr/bin/env python3
"""Vale1Km: guarda uma rodada já plotada para consulta posterior.

Os PNG grandes viram WebP e vão para o branch `arquivo`, servido pelo próprio
GitHub. A publicação atual, em site/resultados, continua sendo a mais recente.
Sem token, só prepara a pasta (usado nos testes).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

FMT = "%Y-%m-%dT%H"


def curto(selo):
    return datetime.strptime(selo[:13], FMT).strftime("%d/%m %HZ")


def deve_arquivar(info):
    """Só o evento ERA5 fica salvo. A rodada do dia continua só na publicação atual."""
    return info.get("fonte") == "ERA5"


def identificar(manifesto, rodada=None):
    tempos = manifesto.get("tempos") or []
    if not tempos:
        raise SystemExit("Erro: a rodada não tem horários para arquivar.")
    rodada = rodada or {}
    ini = (rodada.get("janela_ini") or tempos[0]["utc"])[:13]
    fim = (rodada.get("janela_fim") or tempos[-1]["utc"])[:13]
    init = (rodada.get("init") or manifesto.get("init") or ini)[:13]
    fonte = str(rodada.get("fonte") or manifesto.get("fonte") or "ICON").upper()
    fonte = "ERA5" if fonte == "ERA5" else "ICON"
    ident = re.sub(r"[^A-Za-z0-9._-]", "-", f"{fonte.lower()}-{init}-{ini}-{fim}")
    if fonte == "ERA5":
        rotulo = f"ERA5 · {curto(ini)} até {curto(fim)}"
    else:
        rotulo = f"{fonte} · {curto(ini)} até {curto(fim)}"
    return {"id": ident, "fonte": fonte, "init": init, "ini": ini, "fim": fim, "rotulo": rotulo}


def imagem_arquivo(nome):
    return nome[:-4] + ".webp" if str(nome).lower().endswith(".png") else nome


def reescrever_manifesto(manifesto, info):
    doc = json.loads(json.dumps(manifesto))
    doc["fonte"] = info["fonte"]
    doc["init"] = info["init"]
    doc["arquivo_id"] = info["id"]
    for tempo in doc.get("tempos") or []:
        tempo["mapas"] = {k: imagem_arquivo(v) for k, v in (tempo.get("mapas") or {}).items()}
        tempo["sondagens"] = {k: imagem_arquivo(v) for k, v in (tempo.get("sondagens") or {}).items()}
    return doc


def _referencias(manifesto):
    nomes = set()
    for tempo in manifesto.get("tempos") or []:
        nomes.update((tempo.get("mapas") or {}).values())
        nomes.update((tempo.get("sondagens") or {}).values())
        nomes.update((tempo.get("sondagens_csv") or {}).values())
        nomes.update((tempo.get("sondagens_csv_completo") or {}).values())
        if tempo.get("grade"):
            nomes.add(tempo["grade"])
    return {n for n in nomes if n}


def preparar_pasta(origem, destino, manifesto, info):
    """Copia a rodada trocando PNG por WebP. O manifesto de `destino` aponta para os novos nomes."""
    from PIL import Image

    destino.mkdir(parents=True, exist_ok=True)
    novo = reescrever_manifesto(manifesto, info)
    origem_png = {}
    for tempo in manifesto.get("tempos") or []:
        for nome in list((tempo.get("mapas") or {}).values()) + list((tempo.get("sondagens") or {}).values()):
            if str(nome).lower().endswith(".png"):
                origem_png[imagem_arquivo(nome)] = nome
    for nome in _referencias(novo):
        fonte = origem / (origem_png.get(nome) or nome)
        alvo = destino / Path(nome).name
        if not fonte.is_file():
            raise SystemExit(f"Erro: falta {fonte.name} para arquivar a rodada.")
        if fonte.suffix.lower() == ".png":
            imagem = Image.open(fonte).convert("RGB")
            imagem.save(alvo, "WEBP", quality=75, method=4)
        else:
            shutil.copyfile(fonte, alvo)
    (destino / "manifest.json").write_text(json.dumps(novo, ensure_ascii=False, indent=1), encoding="utf-8")
    return novo


def indice_publicado(repositorio):
    """Lê o índice que já está no branch arquivo, sem criar commit na rodada do dia."""
    url = f"https://raw.githubusercontent.com/{repositorio}/arquivo/rodadas/indice.json"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            doc = json.loads(r.read().decode("utf-8"))
    except Exception:
        return {"rodadas": []}
    doc["rodadas"] = [item for item in doc.get("rodadas") or [] if item.get("fonte") == "ERA5"]
    return doc


def indice_de(pasta_rodadas, repositorio):
    rodadas = []
    if not pasta_rodadas.is_dir():
        return {"rodadas": []}
    for meta_path in pasta_rodadas.glob("*/meta.json"):
        info = json.loads(meta_path.read_text(encoding="utf-8"))
        if info.get("fonte") != "ERA5":
            continue
        info["base"] = f"https://raw.githubusercontent.com/{repositorio}/arquivo/rodadas/{info['id']}/"
        rodadas.append(info)
    rodadas.sort(key=lambda r: (r.get("fim") or "", r.get("publicado") or ""), reverse=True)
    return {"rodadas": rodadas}


def _git(pasta, *args, check=True):
    return subprocess.run(["git", "-C", str(pasta), *args], check=check, text=True, capture_output=True)


def publicar_branch(pasta, mensagem):
    repositorio = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not repositorio or not token:
        raise SystemExit("Erro: sem GITHUB_REPOSITORY ou GH_TOKEN para publicar o arquivo.")
    subprocess.run(["gh", "auth", "setup-git"], check=True)
    _git(pasta, "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    _git(pasta, "config", "user.name", "github-actions[bot]")
    _git(pasta, "add", "-A", "rodadas")
    status = _git(pasta, "status", "--porcelain")
    if not status.stdout.strip():
        print("Arquivo já estava em dia.")
        return
    _git(pasta, "commit", "-m", mensagem)
    env = os.environ.copy()
    empurrar = subprocess.run(
        ["git", "-C", str(pasta), "push", "origin", "HEAD:arquivo"],
        check=False, text=True, capture_output=True, env=env)
    if empurrar.returncode != 0:
        sys.stderr.write(empurrar.stderr)
        raise SystemExit("Erro: não consegui publicar o branch arquivo.")


def obter_branch(destino):
    repositorio = os.environ["GITHUB_REPOSITORY"]
    if destino.exists():
        shutil.rmtree(destino)
    clonou = subprocess.run(
        ["git", "clone", "--branch", "arquivo", "--single-branch", "--depth", "1",
         f"https://github.com/{repositorio}.git", str(destino)],
        check=False, text=True, capture_output=True)
    if clonou.returncode != 0:
        if destino.exists():
            shutil.rmtree(destino)
        destino.mkdir(parents=True)
        subprocess.run(["git", "init", "-b", "arquivo", str(destino)], check=True)
        subprocess.run(["git", "-C", str(destino), "remote", "add", "origin",
                        f"https://github.com/{repositorio}.git"], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--resultados", default="site/resultados")
    ap.add_argument("--indice", default="site/rodadas/indice.json")
    ap.add_argument("--meta", default="recuperado/dados/rodada.json")
    ap.add_argument("--atualizar", default="0", help="1 substitui a mesma rodada se ela já existir")
    ap.add_argument("--branch", default="")
    a = ap.parse_args()
    resultados = Path(a.resultados)
    manifesto = json.loads((resultados / "manifest.json").read_text(encoding="utf-8"))
    rodada = {}
    meta = Path(a.meta)
    if meta.is_file():
        rodada = json.loads(meta.read_text(encoding="utf-8"))
    info = identificar(manifesto, rodada)
    repositorio = os.environ.get("GITHUB_REPOSITORY", "adonaiiL/vale1km")
    if not deve_arquivar(info):
        print(f"Rodada {info['fonte']} não é arquivada. A previsão do dia permanece só na publicação atual.")
        doc = indice_publicado(repositorio)
    else:
        proprio = a.branch or os.environ.get("VALE1KM_ARQUIVO_DIR", "")
        pasta = Path(proprio) if proprio else Path("/tmp/vale1km-arquivo")
        if not proprio:
            obter_branch(pasta)
        rodadas = pasta / "rodadas"
        alvo = rodadas / info["id"]
        if alvo.joinpath("manifest.json").is_file() and a.atualizar != "1":
            print(f"Evento {info['id']} já está salvo.")
        else:
            if alvo.exists():
                shutil.rmtree(alvo)
            preparar_pasta(resultados, alvo, manifesto, info)
            info["publicado"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            (alvo / "meta.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"Evento salvo: {info['rotulo']}")
        doc = indice_de(rodadas, repositorio)
        (rodadas / "indice.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        if not proprio and os.environ.get("GH_TOKEN"):
            publicar_branch(pasta, f"Arquiva o evento {info['id']}\n\n[arquivo]")
    indice = Path(a.indice)
    indice.parent.mkdir(parents=True, exist_ok=True)
    indice.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Índice com {len(doc['rodadas'])} evento(s) ERA5.")


if __name__ == "__main__":
    main()
