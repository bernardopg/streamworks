"""Gênero do pipeline com menos ruído na origem (CAT-04).

Os casos vêm do run de 2026-12-09 e da medição sobre o run publicado de
2026-12-10, com nomes de canal públicos e URLs sintéticas.
"""

from __future__ import annotations

import pytest

from iptv_catalog import canonical_group_label, classify_category, classify_genre


@pytest.mark.parametrize(
    ("title", "group", "url", "expected"),
    [
        # Grupo que declara filme vence a palavra de luta do título.
        ("Alita Anjo de Combate", "Filmes - Ação", "", "movies"),
        ("Alita Anjo de Combate", "Canais | Filmes", "", "movies"),
        ("UFC Fight Night: Melhores Lutas", "FILMES | LANÇAMENTOS", "", "movies"),
        # VOD por extensão: automobilismo no título não faz esporte.
        (
            "American Thunder: Da NASCAR a Le Mans",
            "Documentários",
            "https://vod.test/american-thunder.mp4",
            "documentary",
        ),
        (
            "American Thunder: Da NASCAR a Le Mans",
            "",
            "https://vod.test/american-thunder.mkv?token=x",
            "unknown",
        ),
        # Canal linear de luta continua esporte.
        ("Combate", "Canais | Esportes", "https://tv.test/combate.m3u8", "sports"),
        ("UFC Fight Pass", "", "https://tv.test/ufc.m3u8", "sports"),
        # Rádio primeiro: o grupo "Technology" punha 27 mil rádios em Ciência.
        ("Radio Apna", "BrightWall Technology (FM Radio)", "", "radio"),
        ("Islam Lectures - 56 kbit/s", "ARABIC Radio", "", "radio"),
        ("Jovem Pan News - 128 kbit/s", "", "", "radio"),
        ("İTÜ JAZZ - BLUES", "*TÜRK_RADYOLAR", "", "radio"),
        # Grupo "Filmes e Séries" junta os dois: o título decide.
        ("TNT Séries", "CANAIS: FILMES E SÉRIES", "", "series"),
        ("TNT", "CANAIS: FILMES E SÉRIES", "", "movies"),
        ("Friends S01E01", "Séries | Comédia", "", "series"),
        # Grupo temático da fonte ainda conta quando o título não diz nada.
        ("Canal 7", "Canais | Notícias", "", "news"),
        # "Série C" do Brasileirão é futebol, não série.
        ("Brasileirão Série C 1 FHD", "Canais | Brasileirão", "", "sports"),
        # MTV de um programa só não é música; a MTV e suas edições são.
        ("MTV Jersey Shore", "", "", "unknown"),
        ("MTV Teen Mom", "Pluto", "", "unknown"),
        ("MTV", "", "", "music"),
        ("MTV Hits", "", "", "music"),
        ("MTV 80s HD", "", "", "music"),
        # Discovery Turbo é automobilismo e oficina, não documentário.
        ("Discovery Turbo", "", "", "lifestyle"),
        ("Discovery Channel", "", "", "documentary"),
    ],
)
def test_pipeline_genre_cases(title: str, group: str, url: str, expected: str) -> None:
    category = classify_category(
        title, {}, source_group_raw=group, source="br-a", url=url
    )
    assert category.genre == expected


def test_title_wins_over_group_and_source_words() -> None:
    # A ordem é rádio, grupo de tipo de conteúdo, título, grupo e fonte; a
    # primeira regra da lista não vence mais em qualquer parte do texto.
    assert classify_genre("ESPN", "Variedades") == "sports"
    assert classify_genre("Canal 7", "Variedades") == "entertainment"
    assert classify_genre("Canal 7", "", "lista-de-noticias") == "news"
    assert classify_genre("Canal 7", "Canais", "br-a") == "unknown"
    # O ``tvg-name`` entra com o título.
    assert classify_category("Canal 7", {"tvg-name": "Canal 7 Kids"}).genre == "kids"


def test_vod_movie_group_is_never_published_as_sports() -> None:
    # Critério de aceite: nenhum VOD do grupo "Filmes" sai como esporte.
    titles = (
        "Rocky: Um Lutador",
        "Ford vs Ferrari",
        "Rush: No Limite da Emoção",
        "Creed III",
        "Nascar: Dias de Trovão",
        "Boxe Pesado",
    )
    for title in titles:
        category = classify_category(
            title,
            {},
            source_group_raw="Filmes | Esportes",
            source="br-a",
            url=f"https://vod.test/{len(title)}.mp4",
        )
        assert category.genre == "movies", title
        assert canonical_group_label(category.genre) == "Filmes"


def test_sports_vod_without_film_words_stays_sports() -> None:
    # Só a palavra de luta ou automobilismo perde força em VOD; um jogo
    # gravado continua esporte.
    category = classify_category(
        "Futebol: Flamengo x Palmeiras (replay)",
        {},
        url="https://vod.test/jogo.mp4",
    )
    assert category.genre == "sports"
