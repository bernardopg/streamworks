"""AUD-41: ``IPTV_COUNTRY_SCOPE`` deixa só canais lineares dos países aceitos.

Decisão do dono em 2026-12-10: os runs cuidam só de canais brasileiros. O
filtro por fonte manteria 90% do pool, porque canais BR exclusivos vêm de
listas globais; o corte real é por entrada, no normalize.
"""

from __future__ import annotations

import iptv_catalog
import iptv_pipeline as pipeline

BR = '#EXTINF:-1 iptv-source="fonte-br" tvg-country="BR" group-title="Abertos",Canal Brasil {n}\nhttps://br{n}.example/live.m3u8\n'
AR = '#EXTINF:-1 iptv-source="fonte-ar" tvg-country="AR" group-title="Deportes",Canal Argentina {n}\nhttps://ar{n}.example/live.m3u8\n'
SEM_PAIS = '#EXTINF:-1 iptv-source="fonte-neutra" group-title="Geral",Canal Neutro {n}\nhttps://neutro{n}.example/live.m3u8\n'
FILME_AR = (
    '#EXTINF:-1 tvg-country="AR" group-title="Filmes",Pelicula {n}\n'
    "https://vod.example/movie/u/p/{n}.mp4\n"
)


def _master(*blocks: str) -> None:
    pipeline.CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    (pipeline.CURRENT_DIR / "master.m3u").write_text(
        "#EXTM3U\n" + "".join(blocks), encoding="utf-8"
    )


def _linear_urls() -> list[str]:
    text = (pipeline.CURRENT_DIR / "normalized.m3u").read_text(encoding="utf-8")
    return sorted(line for line in text.splitlines() if line.startswith("https://"))


def test_scope_br_keeps_only_brazilian_linear(project_env, monkeypatch) -> None:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")
    _master(BR.format(n=1), AR.format(n=1), SEM_PAIS.format(n=1))

    report = pipeline.normalize_playlist(scope="linear")

    assert _linear_urls() == ["https://br1.example/live.m3u8"]
    assert report["country_scope"] == ["br"]
    assert report["dropped_country_scope"] == 2
    assert report["dropped_country_counts"] == {"ar": 1, "unknown": 1}
    assert report["entries_out"] == 1


def test_scope_does_not_touch_vod(project_env, monkeypatch) -> None:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    _master(BR.format(n=1), FILME_AR.format(n=1))

    report = pipeline.normalize_playlist(scope="all")

    assert report["vod_entries"] == 1
    assert report["dropped_country_scope"] == 0
    assert _linear_urls() == ["https://br1.example/live.m3u8"]


def test_scope_can_keep_entries_without_country(project_env, monkeypatch) -> None:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", " BR , unknown ")
    _master(BR.format(n=1), AR.format(n=1), SEM_PAIS.format(n=1))

    report = pipeline.normalize_playlist(scope="linear")

    assert _linear_urls() == [
        "https://br1.example/live.m3u8",
        "https://neutro1.example/live.m3u8",
    ]
    assert report["country_scope"] == ["br", "unknown"]
    assert report["dropped_country_counts"] == {"ar": 1}


def test_without_scope_nothing_changes(project_env, monkeypatch) -> None:
    monkeypatch.delenv("IPTV_COUNTRY_SCOPE", raising=False)
    _master(BR.format(n=1), AR.format(n=1), SEM_PAIS.format(n=1))

    report = pipeline.normalize_playlist(scope="linear")

    assert len(_linear_urls()) == 3
    assert report["country_scope"] == []
    assert report["dropped_country_scope"] == 0


def test_scope_works_without_canonical_groups(project_env, monkeypatch) -> None:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")
    monkeypatch.setattr(pipeline, "DEFAULT_CANONICAL_GROUPS", False)
    _master(BR.format(n=1), AR.format(n=1))

    report = pipeline.normalize_playlist(scope="linear")

    assert _linear_urls() == ["https://br1.example/live.m3u8"]
    assert report["canonical_groups_applied"] == 0


def test_country_curation_wins_over_automatic_signals(
    project_env, monkeypatch, tmp_path
) -> None:
    curation = tmp_path / "channel_countries.txt"
    curation.write_text("br|argentina\n", encoding="utf-8")
    monkeypatch.setattr(iptv_catalog, "COUNTRY_CURATION_PATH", curation)
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")
    _master(
        '#EXTINF:-1 tvg-country="AR" group-title="Abertos",Argentina\n'
        "https://curado.example/live.m3u8\n",
        AR.format(n=2),
    )

    pipeline.normalize_playlist(scope="linear")

    assert _linear_urls() == ["https://curado.example/live.m3u8"]


def test_unknown_entry_inherits_dominant_country_of_its_source(
    project_env, monkeypatch
) -> None:
    """Canal sem sinal de país numa lista de provedor BR é o feed brasileiro."""
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")

    def entry(source: str, title: str, url: str, country: str = "") -> str:
        attr = f' tvg-country="{country}"' if country else ""
        return (
            f'#EXTINF:-1 iptv-source="{source}"{attr} group-title="Geral",{title}\n'
            f"https://{url}.example/live.m3u8\n"
        )

    _master(
        entry("lista-br", "Globo", "globo", "BR"),
        entry("lista-br", "SBT", "sbt", "BR"),
        entry("lista-br", "Telefe", "telefe", "AR"),
        entry("lista-br", "Canal Sem Sinal", "herdado"),
        entry("lista-ar", "TyC", "tyc", "AR"),
        entry("lista-ar", "Otro Sin Senal", "descartado"),
    )

    report = pipeline.normalize_playlist(scope="linear")

    assert _linear_urls() == [
        "https://globo.example/live.m3u8",
        "https://herdado.example/live.m3u8",
        "https://sbt.example/live.m3u8",
    ]
    assert report["country_from_source"] == 2
    assert report["dropped_country_counts"] == {"ar": 3}


def test_source_share_threshold_blocks_weak_majority(project_env, monkeypatch) -> None:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE_SOURCE_SHARE", "0.9")
    _master(
        '#EXTINF:-1 iptv-source="mista" tvg-country="BR",Globo\n'
        "https://globo.example/live.m3u8\n",
        '#EXTINF:-1 iptv-source="mista" tvg-country="AR",TyC\n'
        "https://tyc.example/live.m3u8\n",
        '#EXTINF:-1 iptv-source="mista",Canal Sem Sinal\n'
        "https://neutro.example/live.m3u8\n",
    )

    report = pipeline.normalize_playlist(scope="linear")

    assert _linear_urls() == ["https://globo.example/live.m3u8"]
    assert report["country_from_source"] == 0

    # Valor inválido cai no padrão de 0,5: o empate BR/AR favorece a ordem
    # estável e o canal sem sinal herda o país da fonte.
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE_SOURCE_SHARE", "metade")
    report = pipeline.normalize_playlist(scope="linear")
    assert report["country_from_source"] == 1


def test_index_country_rescues_brazilian_channel_without_entry_signal(
    project_env, monkeypatch
) -> None:
    """Regressão do daily 22af809b: 173 variantes BR saíram do índice.

    "TV Cultura" de uma lista sem sinal de país ficava ``unknown`` no
    normalize, mas o índice do Hub a resolve como BR pelo catálogo de
    referência. O filtro agora pergunta o país ao mesmo código do índice.
    O exemplo é sintético: a TV Cultura passou a ser reconhecida antes (CAT-11).
    """
    import control_room_server

    real = control_room_server._channel_from_entry

    def channel(entry, metadata):
        found = real(entry, metadata)
        if found is not None and entry.title == "TV Exemplo":
            found["catalog"]["country"] = "br"
        return found

    monkeypatch.setattr(control_room_server, "_channel_from_entry", channel)
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")
    _master(
        '#EXTINF:-1 iptv-source="lista-mista" group-title="Abertos",TV Exemplo\n'
        "https://exemplo.example/live.m3u8\n",
        SEM_PAIS.format(n=1),
        AR.format(n=1),
    )

    report = pipeline.normalize_playlist(scope="linear")

    assert _linear_urls() == ["https://exemplo.example/live.m3u8"]
    assert report["country_from_index"] == 1
    assert report["dropped_country_scope"] == 2


def test_index_country_reads_the_hub_inference() -> None:
    def entry(url: str, title: str, attrs: dict[str, str]) -> pipeline.Entry:
        return pipeline.Entry("s", "", "g", "", url, title, attrs)

    assert (
        pipeline._index_country(
            entry("https://x.example/a.m3u8", "Canal", {"tvg-country": "BR"})
        )
        == "br"
    )
    # Entrada que o índice nem aceita (esquema sem player) não tem país.
    assert pipeline._index_country(entry("udp://239.0.0.1:1234", "Canal", {})) == ""


def test_us_sports_is_opt_in_and_preserves_br(project_env, monkeypatch) -> None:
    names = [
        "NFL Channel",
        "UFC",
        "ESPN 2 HD",
        "Paramount+ Picks",
        "Prime Video",
        "The NBA Channel",
        "ESPN 2 Latin America Argentina",
        "ABC News",
        "Paramount Movie Channel",
        "NFLix",
        "ESPN Australia",
    ]
    _master(
        BR.format(n=1),
        AR.format(n=2).replace("Canal Argentina 2", "ESPN"),
        *(
            f'#EXTINF:-1 tvg-country="US" group-title="USA",{name}\nhttps://us{i}.example/live.m3u8\n'
            for i, name in enumerate(names)
        ),
    )
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br")
    pipeline.normalize_playlist(scope="linear")
    assert _linear_urls() == ["https://br1.example/live.m3u8"]
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    report = pipeline.normalize_playlist(scope="linear")
    assert report["dropped_country_scope"] == 6
    assert _linear_urls() == [
        "https://br1.example/live.m3u8",
        *(f"https://us{i}.example/live.m3u8" for i in range(6)),
    ]


def test_us_id_precedes_source_majority_and_index(project_env, monkeypatch) -> None:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    monkeypatch.setattr(pipeline, "_index_country", lambda entry: "br")
    _master(
        BR.format(n=1),
        BR.format(n=2),
        *(
            f'#EXTINF:-1 iptv-source="fonte-br" tvg-id="{i}.us@HD",{title}\nhttps://id{i}.example/live.m3u8\n'
            for i, title in enumerate(
                ["ESPN 2 HD", "ESPN 3 Latin America", "Local News"]
            )
        ),
    )
    pipeline.normalize_playlist(scope="linear")
    assert _linear_urls() == [
        "https://br1.example/live.m3u8",
        "https://br2.example/live.m3u8",
        "https://id0.example/live.m3u8",
    ]


def test_brazilian_edition_of_us_network_is_preserved(project_env, monkeypatch) -> None:
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    _master(
        '#EXTINF:-1 tvg-id="Kids.us@Brazil" group-title="Kids",Infantil\nhttps://kids.example/live.m3u8\n',
        '#EXTINF:-1 tvg-id="Music.us@BR" group-title="Music",Music\nhttps://music.example/live.m3u8\n',
    )
    pipeline.normalize_playlist(scope="linear")
    assert _linear_urls() == [
        "https://kids.example/live.m3u8",
        "https://music.example/live.m3u8",
    ]


def test_edition_survives_serialization_and_rejects_mixed_sources(
    project_env, monkeypatch
):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    monkeypatch.setattr(pipeline, "_index_country", lambda entry: "br")
    rows = [
        ('tvg-country="BR"', "ESPN"),
        ('tvg-country="US"', "ESPN"),
        ('tvg-country="BR"', "ESPN LATAM"),
        ('tvg-country="US"', "ESPN Deportes"),
        ('tvg-id="ESPN.us@Mexico"', "ESPN"),
        ('tvg-country="US" group-title="Argentina"', "ESPN"),
        ('tvg-country="US" tvg-id="ESPN.br"', "ESPN"),
        ('tvg-country="MX"', "ESPN"),
        ('tvg-country="US"', "Local News"),
        ('tvg-country="BR" tvg-name="ESPN Panregional"', "ESPN"),
        ('tvg-id="ESPN.us@BR" tvg-country="US"', "ESPN"),
        ("", "ESPN"),
        ('group-title="Filmes - Drama"', "Filme sem país"),
        ('group-title="Filmes - Drama"', "ESPN"),
        ('tvg-country="BR"', "Esporte local"),
        ('tvg-country="BR"', "Outro canal"),
        ('tvg-country="BR"', "Canal nacional"),
        ('tvg-country="BR"', "TV aberta"),
        ('tvg-country="BR"', "TV regional"),
    ]
    _master(
        *(
            f'#EXTINF:-1 iptv-source="mix" {attrs},{title}\nhttps://mix.example/{i}.m3u8\n'
            for i, (attrs, title) in enumerate(rows)
        )
    )
    pipeline.normalize_playlist(scope="linear")
    lines = (pipeline.CURRENT_DIR / "normalized.m3u").read_text().splitlines()
    countries = {
        line: pipeline.parse_extinf(lines[i - 1])[0]["tvg-country"]
        for i, line in enumerate(lines)
        if line.startswith("https://")
    }
    assert countries == {
        f"https://mix.example/{i}.m3u8": ("US" if i == 1 else "BR")
        for i in (0, 1, 12, 14, 15, 16, 17, 18)
    }


def test_edition_recovers_local_networks_without_guessing_shared_brands(
    project_env, monkeypatch
):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    names = [
        "SporTV 2",
        "Premiere 1 HD",
        "Combate",
        "BandSports",
        "ESPN",
        "UFC",
        "DAZN",
        "Sport TV 2",
        "NBA",
    ]
    _master(
        *(
            f'#EXTINF:-1 iptv-source="mix" group-title="Esportes",{name}\nhttps://sports.example/{i}.m3u8\n'
            for i, name in enumerate(names)
        )
    )
    pipeline.normalize_playlist(scope="linear")
    assert _linear_urls() == [f"https://sports.example/{i}.m3u8" for i in range(4)]


def test_curated_foreign_network_cannot_return_by_id_or_group(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    monkeypatch.setattr(
        iptv_catalog, "channel_countries", lambda: {"motorvision": "de"}
    )
    _master(
        BR.format(n=1),
        '#EXTINF:-1 tvg-id="motorvision.br" group-title="Brasil",Motorvision\nhttps://de.example/live.m3u8\n',
    )
    pipeline.normalize_playlist(scope="linear")
    assert _linear_urls() == ["https://br1.example/live.m3u8"]


def test_brazilian_catalogue_groups_preserve_local_programming_only(
    project_env, monkeypatch
):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    rows = [
        ("Canais | Series [24H]", "Maratona", ""),
        ("Canais | 24 Horas", "ESPN", ""),
        ("Animes Dublados", "Desenhos", ""),
        ("Canais | Filmes e Séries", "Cinema LATAM", ""),
        ("Canais | Filmes e Séries", "Cinema", "Cinema.us@Mexico"),
        ("Canais | Filmes e Séries", "Novelas", "Novelas.br"),
    ]
    _master(
        *(
            f'#EXTINF:-1 iptv-source="mix" tvg-id="{code}" group-title="{group}",{title}\nhttps://tv.example/{i}.m3u8\n'
            for i, (group, title, code) in enumerate(rows)
        )
    )
    pipeline.normalize_playlist(scope="linear")
    assert set(_linear_urls()) == {f"https://tv.example/{i}.m3u8" for i in (0, 2, 5)}


def test_reimported_sports_titles_keep_edition_without_guessing(
    project_env, monkeypatch
):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    names = [
        "PREMIERE 2 FHD ¹ • Esportes",
        "COMBATE HD • Esportes",
        "Canais | PREMIERE 6 ALT",
        "ESPN • Esportes",
        "COMBATE • LATAM",
        "Golden Premiere • Filmes",
    ]
    _master(
        *(
            f'#EXTINF:-1 iptv-source="mix" group-title="Esportes",{name}\nhttps://tv.example/{i}.m3u8\n'
            for i, name in enumerate(names)
        )
    )
    pipeline.normalize_playlist(scope="linear")
    assert set(_linear_urls()) == {f"https://tv.example/{i}.m3u8" for i in (0, 1, 2)}


def test_variant_curated_by_url_and_title_cannot_leak_to_another_edition(
    project_env, monkeypatch
):
    import hashlib

    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    cases = [
        # título, dados da fonte, país curado
        ("ESPN", "", "br"),
        ("ESPN", "", "us"),
        ("ESPN", "", "xx"),
        ("ESPN", "", "br"),  # URL reaproveitada com outro título
        ("ESPN LATAM", "", "br"),
        ("News", "", "us"),
        ("ESPN", 'tvg-country="MX"', "br"),
        ("ESPN", 'tvg-id="ESPN.us@Mexico"', "br"),
        ("ESPN", "", "br"),  # duas curadorias discordam
        ("ESPN", 'tvg-country="US"', "br"),
    ]
    rows = ["malformed"]
    blocks = []
    for i, (name, attrs, cc) in enumerate(cases):
        url = f"https://tv.example/{i}"
        blocks.append(
            f'#EXTINF:-1 iptv-source="mix" group-title="Sports" {attrs},{name}\n{url}\n'
        )
        title = "old" if i == 3 else name.casefold()
        key = hashlib.sha256(f"{url}\n{title}".encode()).hexdigest()
        rows.append(f"{cc}|{key}")
        if i == 8:
            rows.append(f"us|{key}")
    _master(*blocks)
    pipeline.CONFIG_DIR.mkdir(exist_ok=True, parents=True)
    (pipeline.CONFIG_DIR / "variant_countries.txt").write_text("\n".join(rows))
    result = pipeline.normalize_playlist(scope="linear")
    assert _linear_urls() == [f"https://tv.example/{i}" for i in (0, 1, 9)]
    assert result["country_from_variant"] == 2
    entries = list(pipeline.iter_playlist_file(pipeline.CURRENT_DIR / "normalized.m3u"))
    assert {e.url: e.attrs["tvg-country"] for e in entries} == {
        f"https://tv.example/{i}": cc for i, cc in [(0, "BR"), (1, "US"), (9, "US")]
    }


def test_reviewed_film_place_is_not_the_broadcast_country(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    cases = [
        ("Viagem ao Caribe (Dublado)", "Filmes - Drama", ""),
        (
            "Dias em Cuba (Legendado - Opção 2)",
            "Filmes - Drama",
            'tvg-name="Dias em Cuba"',
        ),
        ("Viagem ao Caribe (Dublado)", "Filmes - Drama", 'tvg-country="MX"'),
        ("Viagem ao Caribe (Dublado)", "Filmes - Drama", 'tvg-id="Canal.mx"'),
        ("Viagem ao Caribe (Dublado)", "Esportes", ""),
        ("ESPN Caribe (Dublado)", "Filmes - Drama", ""),
        ("Viagem ao Caribe (Dublado)", "Filmes - Drama", 'tvg-name="Canal LATAM"'),
        ("Viagem ao Caribe", "Filmes - Drama", ""),
        ("Viagem ao Caribe (Dublado)", "Filmes - Drama", ""),
        ("Viagem ao Caribe (Dublado)", "Filmes - México", ""),
    ]
    blocks, rows = [], []
    for i, (title, group, attrs) in enumerate(cases):
        url = f"https://films.example/{i}"
        blocks.append(f'#EXTINF:-1 group-title="{group}" {attrs},{title}\n{url}\n')
        if i != 8:
            rows.append("br|" + pipeline._variant_country_key(url, title))
    _master(*blocks)
    pipeline.CONFIG_DIR.mkdir(exist_ok=True, parents=True)
    (pipeline.CONFIG_DIR / "variant_countries.txt").write_text("\n".join(rows))
    result = pipeline.normalize_playlist(scope="linear")
    assert _linear_urls() == ["https://films.example/0", "https://films.example/1"]
    assert result["country_from_variant"] == 2


def test_reviewed_states_do_not_override_other_countries(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_COUNTRY_SCOPE", "br,us-sports")
    rows = [
        ("TV Local • Brasil", 'group-title="Pe"'),
        ("TV Brasil Local", 'group-title="Es"'),
        ("TV Local | GO Brasil", 'tvg-country="BR" tvg-id="local.go"'),
        ("TV Local • Brasil", 'group-title="Pe" tvg-country="PE"'),
        ("TV Local • Brasil", 'group-title="Pe" tvg-id="local.es"'),
        ("TV Local • Brasil", 'group-title="Pe"'),
        ("TV Local LATAM", 'group-title="Pe"'),
        ("Globo PE HD", 'tvg-country="BR"'),
        ("Globo ES", 'tvg-country="ES"'),
        ("ESPN", 'group-title="PE"'),
    ]
    blocks, curated = [], []
    for i, (name, attrs) in enumerate(rows):
        url = f"https://state.example/{i}"
        blocks.append(f"#EXTINF:-1 {attrs},{name}\n{url}\n")
        if i < 7 and i != 5:
            curated.append("br|" + pipeline._variant_country_key(url, name))
    _master(*blocks)
    pipeline.CONFIG_DIR.mkdir(exist_ok=True, parents=True)
    (pipeline.CONFIG_DIR / "variant_countries.txt").write_text("\n".join(curated))
    pipeline.normalize_playlist(scope="linear")
    entries = list(pipeline.iter_playlist_file(pipeline.CURRENT_DIR / "normalized.m3u"))
    assert {
        e.url: (e.attrs["tvg-country"], e.attrs.get("tvg-state")) for e in entries
    } == {
        f"https://state.example/{i}": ("BR", uf)
        for i, uf in [(0, "PE"), (1, "ES"), (2, "GO"), (7, "PE")]
    }
