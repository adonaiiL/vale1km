#!/usr/bin/env bash
# Vale1Km: geogrid, ERA5, metgrid, real e wrf. Uso: rodar_evento.sh AAAA-MM-DDTHH  (fim da janela, UTC)
# A rodada do dia continua em rodar_wrf.sh. Este arquivo só existe para o evento antigo.
set -Eeuo pipefail
trap 'echo "ERRO (código $?) na linha $LINENO: $BASH_COMMAND" >&2' ERR

FIM="$1"
RAIZ="$PWD"
INST="$RAIZ/wrf_install"
GEOG="$RAIZ/geog_mini"
RUN="$RAIZ/run_wrf"
NP="${NP:-$(nproc)}"
ulimit -s unlimited || true

relogio() { echo "$(date -u +%T) $*"; }
falhou() { echo "ERRO: $1"; shift; for f in "$@"; do [ -f "$f" ] && { echo "--- $f (final)"; tail -60 "$f"; }; done; exit 1; }

relogio "bibliotecas de execução"
source "$RAIZ/scripts/apt_seguro.sh"
apt_instalar mpich libnetcdff-dev

rm -rf "$RUN"; mkdir -p "$RUN/wps" "$RUN/wrf"
cp -r "$INST/WPS/." "$RUN/wps/"
cp -a "$INST/WRF/run/." "$RUN/wrf/"
export PYTHONPATH="$RAIZ/scripts"

bash "$RAIZ/scripts/progresso.sh" 22 "Preparando os domínios (geogrid)"
relogio "geogrid"
python scripts/gerar_namelists.py wps --manifesto dados/manifesto.json --fim "$FIM" --geog "$GEOG" --saida "$RUN/wps/namelist.wps"
cd "$RUN/wps"
./geogrid.exe > geogrid.log 2>&1 || true
grep -q "Successful completion of geogrid" geogrid.log || falhou "geogrid não terminou" geogrid.log
NDOM=$(grep -E '^ *max_dom' namelist.wps | head -1 | grep -oE '[0-9]+' | head -1)
FINO=$(printf 'd%02d' "$NDOM")
echo "domínios no namelist.wps: $NDOM (o de 1 km é o $FINO)"
for i in $(seq 1 "$NDOM"); do
  [ -f "geo_em.d0$i.nc" ] || falhou "o geogrid não gerou geo_em.d0$i.nc (confira max_dom, e_we e e_sn no namelist.wps)" geogrid.log namelist.wps
done

relogio "convertendo o ERA5 para o formato do WPS"
cd "$RAIZ"
python scripts/era5_para_wps.py --pressao dados/era5/pl.nc --superficie dados/era5/sfc.nc --manifesto dados/manifesto.json --saida "$RUN/wps"

bash "$RAIZ/scripts/progresso.sh" 25 "Preparando as condições iniciais (metgrid)"
relogio "metgrid"
cd "$RUN/wps"
./metgrid.exe > metgrid.log 2>&1 || true
grep -q "Successful completion of metgrid" metgrid.log || falhou "metgrid não terminou" metgrid.log
for i in $(seq 1 "$NDOM"); do
  ls met_em.d0$i.*.nc > /dev/null || falhou "o metgrid não gerou met_em.d0$i" metgrid.log
done
arq=(met_em.d01.*.nc)
primeiro="${arq[0]}"
echo "validando perfil vertical em $primeiro"
NIVEIS=$(python "$RAIZ/scripts/metgrid_niveis.py" "$primeiro") || \
  falhou "met_em não contém um perfil PRES válido; confira os registros PRESSURE gerados pelo conversor ERA5" metgrid.log
if [[ ! "$NIVEIS" =~ ^[0-9]+$ ]] || (( NIVEIS < 2 )); then
  falhou "número inválido de níveis no met_em: '$NIVEIS'" metgrid.log
fi
echo "níveis do met_em: $NIVEIS"

bash "$RAIZ/scripts/progresso.sh" 28 "Gerando condições de contorno (real)"
relogio "real.exe"
cd "$RAIZ"
python scripts/gerar_namelists.py input --manifesto dados/manifesto.json --fim "$FIM" --niveis "$NIVEIS" --saida "$RUN/wrf/namelist.input"
ln -sf "$RUN"/wps/met_em.d0*.nc "$RUN/wrf/"
cd "$RUN/wrf"

# confere as chaves do namelist.input contra o README.namelist que acompanha o WRF (só avisa)
if [ -f README.namelist ]; then
  for k in $(grep -oE '^ *[a-z_0-9]+ *=' namelist.input | tr -d ' ='); do
    grep -qiw -- "$k" README.namelist || echo "aviso: '$k' não aparece no README.namelist"
  done
fi

# Launcher do MPICH (o mpirun do PATH pode ser o do OpenMPI: aí cada processo vira "task 0 of 1")
MPIRUN="$(command -v mpiexec.mpich || command -v mpirun.mpich || command -v mpirun)"
echo "launcher MPI: $MPIRUN -> $(readlink -f "$MPIRUN")"
"$MPIRUN" --version 2>&1 | sed -n '1,3p' || true

# O MPICH do Ubuntu tenta InfiniBand via UCX e quebra nas máquinas do GitHub
# ("ibv_create_srq() failed"). Testamos configurações até o MPI inicializar.
MPI_ENV=""
for cfg in "UCX_TLS=sm,tcp,self" "MPIR_CVAR_CH4_NETMOD=ofi FI_PROVIDER=tcp" "MPIR_CVAR_CH4_NETMOD=ofi FI_PROVIDER=sockets"; do
  rm -f rsl.error.* rsl.out.* real.log
  echo "MPI: tentando $cfg"
  env $cfg "$MPIRUN" -np 1 ./real.exe > real.log 2>&1 || true
  if grep -q "SUCCESS COMPLETE REAL_EM INIT" rsl.error.0000 2>/dev/null; then MPI_ENV="$cfg"; break; fi
  if grep -q -E "MPI_Init|UCX|internal_Init|Fatal error in" real.log; then
    echo "  o MPI não inicializou com $cfg:"; grep -m 3 -E "ERROR|Fatal|failed" real.log | cut -c1-200
    continue
  fi
  echo "--- bloco &physics usado:"; sed -n '/^&physics/,/^\//p' namelist.input
  falhou "real.exe falhou (não é problema de MPI)" rsl.error.0000 real.log
done
[ -n "$MPI_ENV" ] || falhou "nenhuma configuração do MPI funcionou" real.log
echo "MPI ok com: $MPI_ENV"
for i in $(seq 1 "$NDOM"); do
  [ -f "wrfinput_d0$i" ] || falhou "o real.exe não gerou wrfinput_d0$i" rsl.error.0000 real.log
done
[ -f wrfbdy_d01 ] || falhou "o real.exe não gerou wrfbdy_d01" rsl.error.0000 real.log

relogio "wrf.exe com $NP processos (pode levar de dezenas de minutos a algumas horas)"
# tabelas da microfísica Thompson (levam ~10 min para gerar): reaproveita as do cache, se houver
if [ -d "$RAIZ/thompson_cache" ]; then cp -n "$RAIZ"/thompson_cache/*.dat . 2>/dev/null || true; fi
ls *.dat 2>/dev/null | sort > "$RAIZ/dat_antes.txt" || true
read -r WRF_T0 WRF_T1 < <(python - <<'PY'
import re, datetime
s = open("namelist.input").read()
g = lambda k: int(re.search(rf"{k}\s*=\s*(\d+)", s).group(1))
t0 = datetime.datetime(g("start_year"), g("start_month"), g("start_day"), g("start_hour"), tzinfo=datetime.timezone.utc)
t1 = t0 + datetime.timedelta(hours=g("run_hours"))
print(int(t0.timestamp()), int(t1.timestamp()))
PY
)
(
  n=0
  while sleep 60; do
    n=$((n + 1))
    ts=$(grep -h 'Timing for main: time' rsl.error.0000 2>/dev/null | tail -1 | sed -E 's/.*time ([0-9-]+)_([0-9:]+) on domain.*/\1 \2/' || true)
    if [ -n "$ts" ]; then
      cur=$(date -u -d "$ts" +%s 2>/dev/null || echo "$WRF_T0")
      pct=$(( 28 + 57 * (cur - WRF_T0) / (WRF_T1 - WRF_T0) ))
      [ "$pct" -gt 85 ] && pct=85
      [ "$pct" -lt 28 ] && pct=28
      hs=$(( (cur - WRF_T0) / 3600 )); ht=$(( (WRF_T1 - WRF_T0) / 3600 ))
      bash "$RAIZ/scripts/progresso.sh" "$pct" "WRF rodando: ${hs} de ${ht} h simuladas"
      [ $((n % 5)) -eq 0 ] && echo "$(date -u +%T) WRF em $ts (${hs} de ${ht} h simuladas)"
    fi
  done
) &
MON=$!
env $MPI_ENV "$MPIRUN" -np "$NP" ./wrf.exe > wrf.log 2>&1 &
WPID=$!
if [ "$NP" -gt 1 ]; then
  # confere cedo que o MPI realmente distribuiu os processos, para não gastar horas em cópias soltas
  ULT=$(printf 'rsl.error.%04d' $((NP - 1)))
  for i in $(seq 1 36); do
    [ -f "$ULT" ] && break
    kill -0 "$WPID" 2>/dev/null || break
    sleep 5
  done
  if [ ! -f "$ULT" ]; then
    kill "$WPID" "$MON" 2>/dev/null || true
    falhou "o MPI não distribuiu os $NP processos (faltou $ULT); launcher: $MPIRUN" wrf.log rsl.error.0000
  fi
  echo "WRF distribuído em $NP processos ($(ls rsl.error.* | wc -l) arquivos rsl)"
fi
wait "$WPID" || true
kill "$MON" 2>/dev/null || true
ls *.dat 2>/dev/null | sort > "$RAIZ/dat_depois.txt" || true
mkdir -p "$RAIZ/thompson_cache"
for f in $(comm -13 "$RAIZ/dat_antes.txt" "$RAIZ/dat_depois.txt"); do cp "$f" "$RAIZ/thompson_cache/"; done
if ! grep -q "SUCCESS COMPLETE WRF" rsl.error.0000; then
  grep -h -i -E "cfl|segmentation|fatal|error" rsl.error.* 2>/dev/null | sort | uniq -c | sort -rn | head -15 || true
  falhou "wrf.exe falhou" rsl.error.0000 wrf.log
fi
ls wrfout_${FINO}_* auxhist2_${FINO}_* > /dev/null
relogio "WRF terminou"
bash "$RAIZ/scripts/progresso.sh" 85 "WRF terminou. Gerando mapas e sondagens"
ls -la wrfout_${FINO}_* auxhist2_${FINO}_*
