#!/usr/bin/env python3
"""Aplica a correção upstream WPS PR #291 para a saída vazia do metgrid."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


def patch_wps_tree(wps_root: str | Path) -> list[Path]:
    """Inicializa is_subgrid_var em init_output_fields para geogrid/metgrid.

    No WPS 4.6.0, metgrid/src/output_module.F é um symlink para
    geogrid/src/output_module.F. Resolver ambos os caminhos evita deixar
    um dos executáveis com o bug. Também suporta cópias independentes.
    """
    root = Path(wps_root).resolve()
    candidates = (
        root / "geogrid" / "src" / "output_module.F",
        root / "metgrid" / "src" / "output_module.F",
    )
    targets = sorted({path.resolve() for path in candidates}, key=str)
    if not targets or any(not path.is_file() for path in targets):
        missing = [str(path) for path in targets if not path.is_file()]
        raise FileNotFoundError(
            "WPS não contém output_module.F para geogrid/metgrid: "
            + (", ".join(missing) or str(root))
        )

    changed: list[Path] = []
    for path in targets:
        source = path.read_text(encoding="utf-8")
        start = re.search(r"(?im)^\s*subroutine\s+init_output_fields\b", source)
        if not start:
            raise ValueError(f"{path}: subroutine init_output_fields não encontrada")
        end = re.search(
            r"(?im)^\s*end\s+subroutine\s+init_output_fields\b",
            source[start.end():],
        )
        if not end:
            raise ValueError(f"{path}: fim de init_output_fields não encontrado")
        end_pos = start.end() + end.start()
        section = source[start.start():end_pos]

        if not re.search(r"(?im)^\s*logical\s*::[^\n]*\bis_subgrid_var\b", section):
            raise ValueError(f"{path}: declaração local de is_subgrid_var não encontrada")

        if re.search(r"(?im)^\s*is_subgrid_var\s*=\s*\.false\.\s*$", section):
            continue

        pattern = re.compile(
            r"(?m)^([ \t]*optstatus[ \t]*=[ \t]*0[ \t]*\r?\n)"
            r"([ \t]*do while[ \t]*\([ \t]*ifieldstatus[ \t]*==[ \t]*0[ \t]*\))"
        )
        matches = list(pattern.finditer(section))
        if not matches:
            raise ValueError(
                f"{path}: esperado exatamente um bloco optstatus/do while "
                f"em init_output_fields; encontrados {len(matches)}"
            )

        # O WPS 4.6 conta os campos num laço e preenche noutro. Os dois leem
        # is_subgrid_var, então a inicialização precisa existir antes de cada um.
        patched_section = section
        for match in reversed(matches):
            indent = re.match(r"[ \t]*", match.group(1)).group(0)
            replacement = match.group(1) + indent + "is_subgrid_var = .false.\n" + match.group(2)
            patched_section = patched_section[:match.start()] + replacement + patched_section[match.end():]
        patched_source = source[:start.start()] + patched_section + source[end_pos:]
        path.write_text(patched_source, encoding="utf-8")
        changed.append(path)

    # Final invariant: the output selection routine initializes this flag before reading fields.
    for path in targets:
        text = path.read_text(encoding="utf-8")
        begin = re.search(r"(?im)^\s*subroutine\s+init_output_fields\b", text)
        finish = re.search(
            r"(?im)^\s*end\s+subroutine\s+init_output_fields\b",
            text[begin.end():],
        )
        section = text[begin.start():begin.end() + finish.start()]
        init = re.search(r"(?im)^\s*is_subgrid_var\s*=\s*\.false\.\s*$", section)
        loop = re.search(r"(?im)^\s*do while\s*\(\s*ifieldstatus\s*==\s*0\s*\)", section)
        if not init or not loop or init.start() > loop.start():
            raise ValueError(f"{path}: correção de is_subgrid_var não foi aplicada corretamente")

    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wps_root", nargs="?", default=".", help="raiz do código-fonte WPS")
    args = parser.parse_args()
    try:
        changed = patch_wps_tree(args.wps_root)
    except Exception as exc:
        raise SystemExit(f"ERRO ao corrigir WPS PR #291: {exc}") from exc

    if changed:
        for path in changed:
            print(f"Correção WPS PR #291 aplicada: {path}")
    else:
        print("Correção WPS PR #291 já estava aplicada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
