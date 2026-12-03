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

# Skills do projeto: ficam em .agents/skills/ (lido por Codex, Gemini,
# opencode e afins) e aparecem em .claude/skills/ por link simbólico. O
# AGENTS.md cita cada uma, para que agentes sem suporte a skills também a
# encontrem.
SKILLS_DIR = ROOT / ".agents" / "skills"
CLAUDE_SKILLS_DIR = ROOT / ".claude" / "skills"
SKILL_PREFIX = "streamworks-"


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


def _check_skills() -> list[str]:
    errors: list[str] = []
    canonical = _read(CANONICAL)
    for skill in sorted(SKILLS_DIR.glob(f"{SKILL_PREFIX}*/SKILL.md")):
        name = skill.parent.name
        rel = skill.relative_to(ROOT).as_posix()
        match = re.match(r"^---\n(.*?)\n---\n", _read(skill), flags=re.DOTALL)
        if match is None or f"name: {name}" not in match.group(1):
            errors.append(f"{rel}: frontmatter sem 'name: {name}'")
        elif "description:" not in match.group(1):
            errors.append(f"{rel}: frontmatter sem description")
        if rel not in canonical:
            errors.append(f"{CANONICAL.name}: não cita {rel}")
        link = CLAUDE_SKILLS_DIR / name
        if not link.is_symlink() or link.resolve() != skill.parent.resolve():
            errors.append(
                f"{link.relative_to(ROOT)}: precisa ser link para {skill.parent.relative_to(ROOT)}"
            )
    return errors


def main() -> int:
    errors = _check_canonical()
    for pointer in POINTERS:
        errors.extend(_check_pointer(pointer))
    errors.extend(_check_cursor_rule())
    errors.extend(_check_skills())
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    total = len(POINTERS) + 1
    print(f"instruções de agentes sincronizadas com AGENTS.md ({total} arquivos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
