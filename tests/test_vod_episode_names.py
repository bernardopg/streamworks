"""Nome do episódio na página da série (ATV-23): fonte, TMDB e ausência."""

from __future__ import annotations

import pytest
import vod_episode_names as names


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Minha Série S01E02 - A Chegada", "A Chegada"),
        ("Minha Série S01E02 A Chegada", "A Chegada"),
        ("Minha Série T01E02: A Chegada [L]", "A Chegada"),
        ("Minha Série 1x02 - A Chegada (Dublado) FHD", "A Chegada"),
        ("Minha Série S01E02 - Minha Série - A Chegada", "A Chegada"),
        ("Minha Série S01E02 - Minha Série S01E02 - A Chegada", "A Chegada"),
        ('Minha Série S01E02 - "Minha Série" - A Chegada', "A Chegada"),
        ("Outra Grafia [L] S01E02 - Outra Grafia - A Chegada", "A Chegada"),
        ("4x4 Sob Medida S01E02 - Rampa", "Rampa"),
        ("Episódio 2 - A Chegada", "A Chegada"),
        ("Minha Série S01E02 - Minha Série Favorita", "Minha Série Favorita"),
        ("Minha Série S01E02 - E agora...", "E agora..."),
        ("Minha Série S01E02 - 2x1 na Praia", "2x1 na Praia"),
        # Só marcas, o número outra vez ou nome de arquivo: não há nome.
        ("Minha Série S01E02", None),
        ("Minha Série S01E02 [L]", None),
        ("Minha Série S01E02 1080p", None),
        ("Minha Série S01E02 - Legendado", None),
        ("Minha Série S01E02 - Episódio 2", None),
        ("Minha Série S01E02 - Capítulo 02", None),
        ("Minha Série S01E02 - 02", None),
        ("Minha Série S01E02 - Minha Série S01E02", None),
        ("Minha.Serie.S01E02.A.Chegada.1080p.WEB-DL.x264", None),
        # O código é de outro episódio ou não existe.
        ("Minha Série S01E03 - Outro", None),
        ("Minha Série S02E02 - Outro", None),
        ("Minha Série - A Chegada", None),
    ],
)
def test_source_name_reads_only_what_the_source_wrote(
    title: str, expected: str | None
) -> None:
    assert names.source_name(title, 1, 2, ["Minha Série"]) == expected


def test_source_name_without_number_or_season() -> None:
    assert names.source_name("Minha Série S01E02 - A Chegada", 1, None) is None
    # Sem temporada no catálogo vale a primeira, como no resto da página.
    assert names.source_name("Minha Série S01E02 - A Chegada", None, 2) == "A Chegada"


def test_attach_takes_the_name_from_any_copy() -> None:
    items = [
        {
            "title": "Minha Série S01E01",
            "episode": 1,
            "sources": [
                {"title": "Minha Série S01E01"},
                {"title": "My Show S01E01 - My Show - A Chegada"},
            ],
        },
        {"title": "Minha Série S01E02", "episode": 2},
    ]
    series = {"title": "Minha Série", "meta": {"original_title": "My Show"}}
    names.attach(items, series, 1)
    assert [item["episode_title"] for item in items] == ["A Chegada", None]
