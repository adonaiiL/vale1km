#!/usr/bin/env python3
"""Valida o perfil vertical de um met_em gerado pelo WPS."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Mapping, Sequence


def obter_num_metgrid_levels(
    dimensoes: Mapping[str, int],
    variaveis: Mapping[str, Sequence[str]],
) -> int:
    """Retorna o número de níveis somente se PRES estiver ligado a num_metgrid_levels."""
    if "PRES" not in variaveis:
        disponiveis = ", ".join(sorted(variaveis)) or "(nenhuma)"
        raise ValueError(
            "met_em não contém a variável derivada PRES. "
            "O METGRID.TBL.ARW exige PRESSURE em todos os níveis isobáricos. "
            f"Variáveis disponíveis: {disponiveis}."
        )
    if "num_metgrid_levels" not in dimensoes:
        disponiveis = ", ".join(f"{nome}={tamanho}" for nome, tamanho in sorted(dimensoes.items()))
        raise ValueError(
            "met_em não contém a dimensão num_metgrid_levels, embora PRES devesse criá-la. "
            "Confira se o conversor ICON escreveu PRESSURE para cada nível. "
            f"Dimensões disponíveis: {disponiveis or '(nenhuma)'}."
        )
    if "num_metgrid_levels" not in variaveis["PRES"]:
        raise ValueError(
            "A variável PRES existe, mas não usa a dimensão num_metgrid_levels. "
            f"Dimensões de PRES: {tuple(variaveis['PRES'])}."
        )
    n = int(dimensoes["num_metgrid_levels"])
    if n < 2:
        raise ValueError(f"num_metgrid_levels={n}; são necessários pelo menos dois níveis.")
    return n


def ler_met_em(caminho: str | Path) -> int:
    try:
        import netCDF4
    except ImportError as exc:
        raise RuntimeError("netCDF4 precisa estar instalado para validar met_em.") from exc

    with netCDF4.Dataset(caminho) as nc:
        dimensoes = {nome: int(dim.size) for nome, dim in nc.dimensions.items()}
        variaveis = {nome: tuple(var.dimensions) for nome, var in nc.variables.items()}
    return obter_num_metgrid_levels(dimensoes, variaveis)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("met_em", help="arquivo met_em.d01.*.nc")
    args = parser.parse_args()
    try:
        n = ler_met_em(args.met_em)
    except Exception as exc:
        raise SystemExit(f"ERRO ao validar {args.met_em}: {exc}") from exc
    print(n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
