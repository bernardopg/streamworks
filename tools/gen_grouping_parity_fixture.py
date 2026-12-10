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

    .venv/bin/python tools/gen_grouping_parity_fixture.py            # mesmos títulos
    .venv/bin/python tools/gen_grouping_parity_fixture.py --resample # nova amostra

Sem ``--resample`` a amostra é a da fixture atual (mais os casos-limite): o
catálogo muda todo dia, e uma amostra nova esconderia no diff o que a regra
mudou.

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

import channel_families  # noqa: E402
import control_room_server as crs  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "channel_grouping_parity.json"

#: Semente fixa: a amostra precisa ser a mesma entre execuções, senão o diff da
#: fixture vira ruído e ninguém revisa.
SEED = 20260823
SAMPLE_SIZE = 400

#: Casos-limite que a amostra aleatória pode não sortear, um por regra.
EDGE_CASES = (
    # Plataforma FAST e link depois da barra; Stingray numerado; FIFA+.
    "XFC TV | Distro TV | link 2",
    "XFC TV | Distro TV",
    "Goal TV | Pluto TV",
    "852 Stingray Hinos de futebol",
    "10025 Fifa Plus (BR)",
    "FIFA+",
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
    # Código e posição do provedor (2026-12-08): o mesmo ESPN em cinco cards.
    "3 ESPN 2._a0u 2",
    "6 ESPN 2 4k_a0ue",
    "3 ESPN2_a08s",
    "1 ESPN 5 HD_a0uh",
    "5 Kids",
    "ESPN 3-IXP",
    "ESPN 5HD",
    # Edição no fim do nome: América Latina e os feeds regionais dela.
    "ESPN 2 Latin America",
    "ESPN 2 SUR",
    "ESPN Centro",
    "ESPN COL",
    "ESPN Premium",
    # Registro de famílias (2026-12-09): marca da família, carimbo "Canais |",
    # emoji e pontuação fora da marca, homônimos fora da família.
    "Canais | PREMIERE 6 ALT",
    "ESPN 3 FHD*",
    "3 ESPN. 4K_a0u1",
    "SporTV 3 🇧🇷 (Op. 3)",
    "ESPN 1 🇦🇷 (Op. 9)",
    "ESPN Premium 🇦🇷 (Op. 8)",
    "ESPN Extra [FHD]",
    "ESPNU (720p)",
    "Premiere FC 🇧🇷 (Op. 1)",
    "Golden Premiere 2 HD",
    "Paris Premiere (720p)",
    "Film1 Premiere",
    "Premiere",
    "Sport TV 2",
    "SPORT TV Türkmenistan",
    "Fox Sports 2 🇦🇷",
    "119 Caze TV",
    "OFF",
    "BAND TV SPORTS",
    "GE Fast",
    "TNT Sports Premiun HD",
    # Nome do card (CAT-08, 2026-12-10): enfeite nas pontas e grafia mais limpa
    # entre as variantes do mesmo grupo.
    "☆ Drive Channel 🇧🇷",
    "Drive Channel",
    "Cazetv 🇧🇷⚽️🎾🏐",
    "CazeTV",
    "Pfc",
    "⭐ Canal+ ⭐",
    "Yes! 🎬",
)


def _catalog_titles() -> list[str]:
    store = crs.ChannelStore()
    store.refresh()
    return [
        variant["title"]
        for group in store._all_channel_groups
        for variant in group["variants"]
    ]


def _current_titles() -> list[str]:
    if not FIXTURE.exists():
        return []
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [case["title"] for case in doc.get("cases", [])]


def main() -> int:
    if "--resample" in sys.argv[1:] or not FIXTURE.exists():
        titles = _catalog_titles()
        if len(titles) < SAMPLE_SIZE:
            print(f"[erro] catálogo com apenas {len(titles)} títulos", file=sys.stderr)
            return 1
        random.seed(SEED)
        sampled = set(random.sample(titles, SAMPLE_SIZE))
    else:
        sampled = set(_current_titles())
    sample = sorted(set(EDGE_CASES) | sampled)
    cases = []
    for title in sample:
        clean = crs._clean_title(title)
        cases.append(
            {
                "title": title,
                "clean_title": clean,
                "group_key": crs._channel_group_key(clean),
                # O país é da fonte, não do card: vira a edição da variante.
                "edition": crs._title_group_country(clean),
                "base_name": crs._channel_base_name(clean),
                "brand": crs._channel_brand(clean),
                # Família do registro (src/channel_families.json), ou vazio.
                "family": getattr(
                    channel_families.family_for_key(crs._channel_group_key(clean)),
                    "id",
                    "",
                ),
                "display_name": crs._channel_display_name(clean),
                # Nome que o card mostra quando o grupo tem só esta variante.
                "card_name": crs._pick_display_name([crs._channel_display_name(clean)]),
            }
        )
    # Grupo com mais de uma variante: o card mostra a grafia mais limpa delas,
    # na ordem em que chegam (aqui, a ordem da amostra).
    by_key: dict[str, list[str]] = {}
    for case in cases:
        by_key.setdefault(case["group_key"], []).append(case["title"])
    groups = [
        {
            "group_key": key,
            "titles": titles,
            "card_name": crs._pick_display_name(
                [crs._channel_display_name(crs._clean_title(t)) for t in titles]
            ),
        }
        for key, titles in sorted(by_key.items())
        if len(titles) > 1
    ]
    doc = {
        "_comment": (
            "Paridade do agrupamento entre control_room_server.py e "
            "ChannelGrouping.kt. Gerado por tools/gen_grouping_parity_fixture.py "
            "a partir do catálogo real; o Android agrupa localmente e divergir "
            "faria o mesmo canal render cards diferentes em cada plataforma."
        ),
        "cases": cases,
        "groups": groups,
    }
    FIXTURE.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{FIXTURE.relative_to(ROOT)}: {len(cases)} casos, {len(groups)} grupos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
