#!/usr/bin/env python3
"""Garante que as instruções de agentes apontem para ``AGENTS.md``.

``AGENTS.md`` é a fonte única. Cada ferramenta lê um nome de arquivo próprio
(``CLAUDE.md``, ``GEMINI.md``, ``.github/copilot-instructions.md``,
``.cursor/rules/*.mdc``), então esses arquivos existem apenas como ponteiros.
Sem este guard, eles divergem silenciosamente e cada agente passa a obedecer um
conjunto de regras diferente — exatamente o retrabalho que este check evita.

Uso:
    python tools/check_agent_instructions.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "AGENTS.md"

# Marcadores obrigatórios: o gate de cobertura e o gate de formatação. Ambos já
# reprovaram o pipeline, e ambos são os mais fáceis de esquecer numa sessão de
# agente.
REQUIRED_MARKERS = ("--cov-fail-under=93", "ruff format --check")

# Cada ponteiro precisa citar AGENTS.md e repetir os marcadores críticos.
POINTERS = (
    ROOT / "CLAUDE.md",
    ROOT / "GEMINI.md",
    ROOT / ".github" / "copilot-instructions.md",
)

# Regras de Cursor: um .mdc precisa declarar os campos de frontmatter usados
# pelo repositório, senão a regra é ignorada (ou aplicada sempre).
CURSOR_RULES = ROOT / ".cursor" / "rules" / "streamworks.mdc"
REQUIRED_FRONTMATTER = ("alwaysApply:", "description:")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"não foi possível ler {path}: {exc}") from exc


def _check_canonical() -> list[str]:
    errors: list[str] = []
    text = _read(CANONICAL)
    for marker in REQUIRED_MARKERS:
        if marker not in text:
            errors.append(f"{CANONICAL.name}: marcador ausente: {marker}")
    return errors


def _check_pointer(path: Path) -> list[str]:
    errors: list[str] = []
    if not path.is_file():
        return [f"{path.relative_to(ROOT)}: ponteiro ausente"]
    text = _read(path)
    if "AGENTS.md" not in text:
        errors.append(f"{path.relative_to(ROOT)}: não referencia AGENTS.md")
    for marker in REQUIRED_MARKERS:
        if marker not in text:
            errors.append(
                f"{path.relative_to(ROOT)}: marcador crítico ausente: {marker}"
            )
    return errors


def _check_cursor_rule() -> list[str]:
    if not CURSOR_RULES.is_file():
        return [f"{CURSOR_RULES.relative_to(ROOT)}: regra ausente"]
    text = _read(CURSOR_RULES)
    if not text.startswith("---"):
        return [f"{CURSOR_RULES.relative_to(ROOT)}: frontmatter YAML ausente"]
    # O bloco termina no segundo delimitador.
    match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.DOTALL)
    if match is None:
        return [f"{CURSOR_RULES.relative_to(ROOT)}: frontmatter malformado"]
    frontmatter = match.group(1)
    errors = [
        f"{CURSOR_RULES.relative_to(ROOT)}: frontmatter sem {field}"
        for field in REQUIRED_FRONTMATTER
        if field not in frontmatter
    ]
    if "AGENTS.md" not in text:
        errors.append(f"{CURSOR_RULES.relative_to(ROOT)}: não referencia AGENTS.md")
    return errors


def main() -> int:
    errors = _check_canonical()
    for pointer in POINTERS:
        errors.extend(_check_pointer(pointer))
    errors.extend(_check_cursor_rule())
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    total = len(POINTERS) + 1
    print(f"instruções de agentes sincronizadas com AGENTS.md ({total} arquivos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
