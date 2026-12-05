#!/usr/bin/env python3
"""Vale1Km, etapa 1: baixa do DWD só os arquivos do ICON Global que a janela pede.

Exemplo:
  baixar_icon.py --init 2026-10-21T12 --ini 2026-10-24T15 --fim 2026-10-24T21
"""
import argparse
import bz2
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

BASE = "https://opendata.dwd.de/weather/nwp/v1/m/icon"
FMT = "%Y-%m-%dT%H"

# (tipo de nível no nome legado, parâmetro, obrigatório)
# O servidor v1 usa o parâmetro em maiúsculas. OMEGA passou a se chamar W e
# não entra na conversão para o WPS, então continua só como opcional ausente.
VARIAVEIS = (
    [("pressure-level", p, True) for p in ("t", "u", "v", "fi", "relhum")]
    + [("pressure-level", p, False) for p in ("qv", "omega")]
    + [("single-level", p, True) for p in ("ps", "pmsl", "t_2m", "u_10m", "v_10m")]
    + [("single-level", p, False)
       for p in ("td_2m", "relhum_2m", "t_g", "w_snow", "h_snow", "qv_s")]
    + [("soil-level", p, False) for p in ("t_so", "w_so")]
    + [("time-invariant", p, True) for p in ("hsurf", "fr_land")]
)

NOME = re.compile(
    r"^icon_global_icosahedral_(?P<tipo>[a-z-]+)_(?P<data>\d{10})"
    r"(?:_(?P<passo>\d{3}))?(?:_(?P<nivel>\d+))?_(?P<par>[A-Z0-9_]+)\.grib2\.bz2$"
)


def http_get(url, tentativas=4):
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "vale1km"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            erro = e
        except Exception as e:  # rede instável: tenta de novo
            erro = e
        time.sleep(2 ** i)
    raise erro


def listar_html(url):
    try:
        return http_get(url).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ""
        raise


def passos_no_html(html):
    horas = set()
    for hora, minuto in re.findall(r'href="PT(\d+)H(\d+)M\.grib2"', html):
        if int(minuto) == 0:
            horas.add(int(hora))
    return horas


def rotulo_pressao(token):
    """O v1 publica a pressão em Pa; o restante do Vale1Km continua em hPa."""
    pa = int(token)
    if pa % 100:
        raise ValueError(f"nível de pressão inesperado no DWD: {token}")
    return pa // 100


def rotulo_solo(par, token):
    """Converte a profundidade em metros para o rótulo inteiro que o icon2wps já usa.

    T_SO em 0,005 m é 0,5 cm. O arquivo antigo não tinha casa decimal e vinha como 5.
    W_SO usa o topo da camada em cm (0, 1, 3, 9, ...).
    """
    metros = float(token)
    if par == "T_SO" and abs(metros - 0.005) < 1e-9:
        return 5
    return int(round(metros * 100.0))


def nome_legado(tipo, carimbo, par, passo=None, nivel=None):
    """Nome antigo, com sufixo .bz2, para o cache e o regrid não mudarem."""
    base = f"icon_global_icosahedral_{tipo}_{carimbo}"
    if tipo != "time-invariant":
        base += f"_{int(passo):03d}"
    if nivel is not None:
        base += f"_{int(nivel)}"
    return base + f"_{par}.grib2.bz2"


def url_v1(par, run, passo, nivel_token=None, lvt=None):
    passo_arq = f"PT{int(passo):03d}H00M.grib2"
    if nivel_token is None:
        return f"{BASE}/p/{par}/r/{run}/s/{passo_arq}"
    return f"{BASE}/p/{par}/lvt1/{lvt}/lv1/{nivel_token}/r/{run}/s/{passo_arq}"


def rodadas_publicadas(hh):
    html = listar_html(f"{BASE}/p/T_2M/r/")
    vistos = []
    for ano, mes, dia, hora in re.findall(r'href="(\d{4})-(\d{2})-(\d{2})T(\d{2})(?:%3A|:)00/"', html):
        if int(hora) == hh:
            vistos.append(f"{ano}{mes}{dia}{hora}")
    return sorted(set(vistos))


def niveis_publicados(par, lvt):
    html = listar_html(f"{BASE}/p/{par}/lvt1/{lvt}/lv1/")
    return re.findall(r'href="(\d+(?:\.\d+)?)/"', html)


def baixar(item, pasta):
    url, nome = item
    destino = os.path.join(pasta, nome[:-4])  # o nome legado termina em .grib2.bz2
    if os.path.exists(destino):
        return os.path.getsize(destino)
    dados = http_get(url)
    if dados[:3] == b"BZh":
        dados = bz2.decompress(dados)
    with open(destino + ".tmp", "wb") as f:
        f.write(dados)
    os.replace(destino + ".tmp", destino)
    return len(dados)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--init", required=True, help="inicialização, AAAA-MM-DDTHH (UTC)")
    ap.add_argument("--ini", required=True, help="primeiro horário válido da janela")
    ap.add_argument("--fim", required=True, help="último horário válido da janela")
    ap.add_argument("--spinup", type=int, default=6,
                    help="horas antes da janela usadas como condição inicial do WRF")
    ap.add_argument("--passo", type=int, default=1,
                    help="intervalo das condições de contorno, em horas")
    ap.add_argument("--saida", default="dados/icon_raw")
    a = ap.parse_args()

    init = datetime.strptime(a.init, FMT)
    t0 = max(datetime.strptime(a.ini, FMT) - timedelta(hours=a.spinup), init)
    t1 = datetime.strptime(a.fim, FMT)
    if t1 < t0:
        sys.exit("Erro: a janela termina antes de começar.")

    validos, t = [], t0
    while True:
        validos.append(t)
        if t >= t1:
            break
        t += timedelta(hours=a.passo)
    if len(validos) < 2:  # o WRF precisa de pelo menos dois horários de contorno
        validos.append(validos[0] + timedelta(hours=a.passo))
    leads = [int((v - init).total_seconds() // 3600) for v in validos]

    limite = 180 if init.hour % 12 == 0 else 120
    if leads[-1] > limite:
        sys.exit(f"Erro: a janela chega a +{leads[-1]} h, e o ICON da rodada {init.hour:02d}Z "
                 f"vai até +{limite} h. Escolha uma janela mais próxima da inicialização.")

    horas_run = int((validos[-1] - validos[0]).total_seconds() // 3600)
    if horas_run > 18:
        print(f"Aviso: a rodada do WRF terá {horas_run} h simuladas; acima de ~18 h pode passar do limite de 6 h do GitHub.")
    agora = datetime.now(timezone.utc).replace(tzinfo=None)
    idade = (agora - init).total_seconds() / 3600
    print(f"Inicialização {a.init}Z, há {idade:.0f} h.")
    if idade > 48:
        print("Aviso: o DWD guarda só cerca de 48 h de dados; essa rodada pode já ter sido apagada.")
    print("Horários necessários (UTC / passo da previsão):")
    for v, l in zip(validos, leads):
        print(f"  {v:%d/%m %HZ}  f{l:03d}")

    caminho = os.path.join(os.path.dirname(a.saida) or ".", "manifesto.json")
    if os.path.exists(caminho):  # tentativa repetida: reaproveita o que o cache devolveu
        try:
            with open(caminho, encoding="utf-8") as f:
                m = json.load(f)
            if (m.get("init") == a.init and m.get("passos") == leads and m["arquivos"]
                    and all(os.path.exists(os.path.join(a.saida, x["arquivo"][:-4]))
                            for x in m["arquivos"])):
                print(f"Usando {len(m['arquivos'])} arquivos já baixados (cache), sem consultar o DWD.")
                return
        except (ValueError, KeyError, OSError):
            pass

    carimbo = init.strftime("%Y%m%d%H")
    hh = init.hour
    run = init.strftime("%Y-%m-%dT%H") + "%3A00"
    itens, resumo, faltam = [], [], []
    datas_vistas = set(rodadas_publicadas(hh))
    for tipo, par, obrig in VARIAVEIS:
        v1 = par.upper()
        sel = []
        if tipo == "pressure-level":
            tokens = niveis_publicados(v1, 100)
            ref = "85000" if "85000" in tokens else (tokens[0] if tokens else None)
            disponiveis = passos_no_html(listar_html(
                f"{BASE}/p/{v1}/lvt1/100/lv1/{ref}/r/{run}/s/")) if ref else set()
            for lead in leads:
                if lead not in disponiveis:
                    continue
                for token in tokens:
                    sel.append({
                        "url": url_v1(v1, run, lead, token, 100),
                        "arquivo": nome_legado(tipo, carimbo, v1, lead, rotulo_pressao(token)),
                        "tipo": tipo, "par": v1, "passo": f"{lead:03d}",
                        "nivel": str(rotulo_pressao(token)),
                    })
        elif tipo == "soil-level":
            tokens = niveis_publicados(v1, 106)
            ref = tokens[0] if tokens else None
            disponiveis = passos_no_html(listar_html(
                f"{BASE}/p/{v1}/lvt1/106/lv1/{ref}/r/{run}/s/")) if ref else set()
            for lead in leads:
                if lead not in disponiveis:
                    continue
                for token in tokens:
                    sel.append({
                        "url": url_v1(v1, run, lead, token, 106),
                        "arquivo": nome_legado(tipo, carimbo, v1, lead, rotulo_solo(v1, token)),
                        "tipo": tipo, "par": v1, "passo": f"{lead:03d}",
                        "nivel": str(rotulo_solo(v1, token)),
                    })
        else:
            disponiveis = passos_no_html(listar_html(f"{BASE}/p/{v1}/r/{run}/s/"))
            if tipo == "time-invariant":
                passos = [0] if 0 in disponiveis else []
            else:
                passos = [lead for lead in leads if lead in disponiveis]
            for lead in passos:
                sel.append({
                    "url": url_v1(v1, run, 0 if tipo == "time-invariant" else lead),
                    "arquivo": nome_legado(tipo, carimbo, v1, None if tipo == "time-invariant" else lead),
                    "tipo": tipo, "par": v1,
                    "passo": None if tipo == "time-invariant" else f"{lead:03d}",
                    "nivel": None,
                })
        if tipo == "time-invariant":
            achou_ok = len(sel) > 0
            ausentes = []
        else:
            achados = {int(s["passo"]) for s in sel}
            ausentes = sorted(set(leads) - achados)
            achou_ok = len(sel) > 0 and not ausentes
        niveis = sorted({int(s["nivel"]) for s in sel if s["nivel"]})
        resumo.append((tipo, par, obrig, len(sel), niveis, ausentes))
        if obrig and not achou_ok:
            faltam.append(f"{tipo}/{par}" + (f" (passos ausentes: {ausentes})" if sel else ""))
        itens.extend(sel)

    print("\nO que existe no servidor para esses horários:")
    for tipo, par, obrig, n, niveis, ausentes in resumo:
        marca = "obrigatório" if obrig else "opcional"
        extra = f", níveis {niveis}" if niveis else ""
        print(f"  {tipo:15s} {par:10s} {marca:11s} {n:4d} arquivos{extra}")

    if faltam:
        if carimbo not in datas_vistas:
            print(f"\nA rodada {carimbo} não está no servidor. Rodadas {hh:02d}Z encontradas: "
                  f"{sorted(datas_vistas) or 'nenhuma'}.")
            print("Ela pode ainda não ter sido publicada (leva algumas horas) ou já ter sido apagada.")
        sys.exit("Erro: faltam dados obrigatórios: " + "; ".join(faltam))

    os.makedirs(a.saida, exist_ok=True)
    print(f"\nBaixando {len(itens)} arquivos...")
    ini_t = time.time()
    with ThreadPoolExecutor(max_workers=8) as ex:
        tamanhos = list(ex.map(lambda it: baixar((it["url"], it["arquivo"]), a.saida), itens))
    mb = sum(tamanhos) / 1e6
    print(f"Pronto: {mb:.0f} MB em {time.time() - ini_t:.0f} s.")

    manifesto = {
        "init": a.init,
        "horarios_utc": [f"{v:%Y-%m-%dT%H}" for v in validos],
        "passos": leads,
        "arquivos": [{k: s[k] for k in ("arquivo", "tipo", "par", "passo", "nivel")} for s in itens],
        "opcionais_ausentes": [f"{t}/{p}" for t, p, o, n, _, _ in resumo if not o and n == 0],
    }
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(manifesto, f, indent=1, ensure_ascii=False)

    resumo_md = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo_md:
        with open(resumo_md, "a", encoding="utf-8") as f:
            f.write(f"### ICON baixado\n\n{len(itens)} arquivos, {mb:.0f} MB. "
                    f"Passos: {', '.join(f'f{l:03d}' for l in leads)}.\n\n")
            if manifesto["opcionais_ausentes"]:
                f.write("Opcionais ausentes: " + ", ".join(manifesto["opcionais_ausentes"]) + "\n")


if __name__ == "__main__":
    main()
