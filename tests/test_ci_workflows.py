"""Regras de coerência dos workflows do GitLab CI."""

from __future__ import annotations

from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".gitlab" / "workflows"


def test_instrumentation_guard_matches_am_instrument_format() -> None:
    """`INSTRUMENTATION_CODE` só aparece com `am instrument -r`.

    Sem `-r` a saída é legível e o grep nunca casa, reprovando um job cujos
    testes passaram — foi exatamente o que derrubou `android-emulator-smoke`.
    """
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        # Comentários citam o guard errado para explicar por que ele saiu.
        text = "\n".join(
            line
            for line in workflow.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        )
        if "am instrument" not in text:
            continue
        if "am instrument -r" in text or "am instrument\n      -r" in text:
            continue
        assert "INSTRUMENTATION_CODE" not in text, (
            f"{workflow.name} verifica INSTRUMENTATION_CODE sem `am instrument -r`"
        )
