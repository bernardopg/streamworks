#!/usr/bin/env python3
"""Regenera a fixture de paridade do agrupamento de canais.

O Android agrupa o catálogo localmente (`Categorizer` + `ChannelGrouping.kt`),
então a lógica de `control_room_server.py` existe duas vezes. Sem um contrato
executável, uma correção aplicada só de um lado faz o mesmo canal render cards
diferentes em cada plataforma — foi assim que o port Kotlin ficou para trás em
país, carimbo antes da barra, número com zero à esquerda e apelidos de marca.

A fixture guarda o veredito do produtor (Python) para uma amostra do catálogo
real mais os casos-limite conhecidos. `tests/test_channel_groups.py` e
`ChannelGroupingTest.kt` leem o mesmo arquivo: divergir quebra os dois.

Uso::

    .venv/bin/python tools/gen_grouping_parity_fixture.py

Rode ao mudar qualquer regra de agrupamento e confira o diff — ele mostra
exatamente quais canais mudaram de card.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import control_room_server as crs  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "channel_grouping_parity.json"

#: Semente fixa: a amostra precisa ser a mesma entre execuções, senão o diff da
#: fixture vira ruído e ninguém revisa.
SEED = 20260823
SAMPLE_SIZE = 400

#: Casos-limite que a amostra aleatória pode não sortear, um por regra.
EDGE_CASES = (
    # Numeração técnica FAST, sem apagar números que fazem parte do nome.
    "802 Desimpedidos",
    "2312 Desimpedidos (BR) alt H265",
    "10022 Desimpedidos H265 (BR)",
    "805 CANAL GOAT",
    "1073 Glory Kick Boxing (BR)",
    "2328 Tennis TV Classics (BR)",
    "360 TuneBox",
    "1001 Noites",
    "24 Kitchen",
    "ESPN 2",
    "Canal Goat 3",
    # Número com zero à esquerda (canal-base e numerado).
    "Sportv 01 UHD",
    "Sportv 02 FHD",
    # Número sem zero é nome próprio: "Arte 1" não é o "arte".
    "Arte 1 HD",
    "arte (720p)",
    # Sufixo de país separa a edição sem quebrar a marca.
    "Dazn 01 Br HD",
    "Dazn 01 Pt HD",
    "Dazn 1",
    # Apelidos do Premiere Clubes.
    "Premiere 01 Clubes FHD",
    "Premiere 1 HD²",
    "Premiere FC HD",
    "Premiere HD",
    "Universal Premiere HD",
    # Carimbo de idioma/gênero/provedor antes da barra.
    "MIXER | ESPN",
    "EN | Play TV",
    "AR | SEE TV",
    "ADN | CL",
    "24/7 | Friends",
    # Prefixo de país.
    "BR: ESPN 2 HD",
    # Grafias da mesma marca.
    "Cazé TV FHD",
    "BandSports HD",
    "Band Esporte HD",
    "ESPN2 HD",
    # Pontuação que precisa sobreviver e emoji que precisa sumir.
    "MeTV+ HD",
    "XSport Ⓢ",
    "Cazetv 🇧🇷⚽️",
    # Feed alternativo solto.
    "Canal Goat (BR) alt H265",
    # Nome por extenso não é país.
    "TV Brasil",
    "RTP Portugal",
)


def _catalog_titles() -> list[str]:
    store = crs.ChannelStore()
    store.refresh()
    return [
        variant["title"]
        for group in store._all_channel_groups
        for variant in group["variants"]
    ]


def main() -> int:
    titles = _catalog_titles()
    if len(titles) < SAMPLE_SIZE:
        print(f"[erro] catálogo com apenas {len(titles)} títulos", file=sys.stderr)
        return 1
    random.seed(SEED)
    sample = sorted(set(EDGE_CASES) | set(random.sample(titles, SAMPLE_SIZE)))
    cases = []
    for title in sample:
        clean = crs._clean_title(title)
        cases.append(
            {
                "title": title,
                "clean_title": clean,
                "group_key": crs._channel_group_key(clean),
                "base_name": crs._channel_base_name(clean),
                "brand": crs._channel_brand(clean),
                "display_name": crs._channel_display_name(clean),
            }
        )
    doc = {
        "_comment": (
            "Paridade do agrupamento entre control_room_server.py e "
            "ChannelGrouping.kt. Gerado por tools/gen_grouping_parity_fixture.py "
            "a partir do catálogo real; o Android agrupa localmente e divergir "
            "faria o mesmo canal render cards diferentes em cada plataforma."
        ),
        "cases": cases,
    }
    FIXTURE.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{FIXTURE.relative_to(ROOT)}: {len(cases)} casos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
