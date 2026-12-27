#!/usr/bin/env python3
"""Regere com python tools/gen_catalog_parity_fixture.py e revise o diff."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import channel_families  # noqa: E402
import control_room_server as server  # noqa: E402
import iptv_pipeline as pipeline  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/catalog_parity.json"


def channel(
    i: int,
    title: str,
    group: str = "",
    source: str = "local",
    logo: bool = False,
    country: str = "",
) -> dict:
    return dict(
        id=str(i),
        title=title,
        url=f"https://example.invalid/{i}",
        group=group,
        source=source,
        logo="https://example.invalid/logo" if logo else "",
        country=country,
        quality=server._detect_quality(title),
        tvg_id="",
    )


def shape(groups: list[dict]) -> dict:
    return {g["key"]: [v["id"] for v in g["variants"]] for g in groups}


def catalog(name: str, channels: list[dict], profiles: list[dict]) -> dict:
    # Injeta só a entrada já limpa e as dependências de disco. A ordem, os
    # tetos, a repescagem, o destaque e os cards saem do refresh de produção.
    store = server.ChannelStore()
    store._path = Path(__file__)
    rows = [
        dict(
            ch,
            catalog={"country": ch["country"]},
            nsfw=channel_families.is_adult(ch["title"], ch["group"]),
        )
        for ch in channels
    ]
    entries = [
        pipeline.Entry("", "", "", "", ch["url"], ch["title"]) for ch in channels
    ]
    with (
        patch.object(store, "_sync"),
        patch.object(store, "_load_profiles", return_value=profiles),
        patch.object(store, "_catalog_metadata", return_value={}),
        patch.object(server, "parse_playlist_file", return_value=entries),
        patch.object(server, "_channel_from_entry", side_effect=rows),
    ):
        store.refresh()
    return dict(
        name=name,
        channels=channels,
        profiles=profiles,
        categories=store._categories,
        cards={
            cat["slug"]: shape(store._by_category_groups[cat["slug"]])
            for cat in store._categories
        },
    )


def catalogs() -> list[dict]:
    slugs = list(reversed(server._CATEGORY_MAP))
    return [
        catalog(
            "mapa",
            [channel(i, f"Canal {i}", source=f"origem{i}") for i in range(len(slugs))],
            [dict(slug=s, sources=[f"origem{i}"]) for i, s in enumerate(slugs)],
        ),
        catalog(
            "repescagem",
            [
                channel(1, "AÇÃO Azul"),
                channel(2, "Canal", "Ação e Música"),
                channel(3, "Ação local", "Bloqueado"),
                channel(4, "Reação"),
                channel(5, "", "MÚSICA"),
                channel(6, "Rádio Ação"),
                channel(7, "Ação XXX"),
                channel(8, "Música", "", "outra"),
            ],
            [
                dict(
                    slug="brasil-esportes",
                    sources=["curada"],
                    include=["ação"],
                    exclude=["bloq"],
                ),
                dict(slug="brasil-musica", sources=["curada"], include=["música"]),
                dict(slug="europa", sources=["curada"], include=["azul"]),
            ],
        ),
        catalog(
            "destaque",
            [channel(i, f"Canal {i}", logo=i > 1) for i in range(1, 8)],
            [dict(slug="brasil-infantil"), dict(slug="brasil-noticias")],
        ),
        # A fonte 2 traz o logo, mas o perfil não a lista: fica fora da prateleira.
        catalog(
            "logo de fonte excluída",
            [
                channel(1, "Canal Azul"),
                channel(2, "Canal Azul", source="outra", logo=True),
                channel(3, "Canal Verde"),
                channel(4, "Canal Verde", logo=True),
            ],
            [dict(slug="brasil-esportes", sources=["local"])],
        ),
        catalog(
            "teto",
            [
                channel(1, "Azul"),
                channel(2, "Verde"),
                channel(3, "Roxo", source="outra"),
            ],
            [
                dict(slug="brasil-esportes", sources=["local"], max_entries=1),
                dict(slug="mexico-esportes", sources=["outra"], max_entries=1),
            ],
        ),
        catalog(
            "teto por marca",
            [
                channel(1, "Azul", country="BR"),
                channel(2, "Azul", country="US"),
                channel(3, "Verde", group="ação", source="outra"),
            ],
            [
                dict(slug="brasil-esportes", sources=["local"], max_entries=2),
                dict(
                    slug="mexico-esportes",
                    sources=["curada"],
                    include=["ação"],
                    max_entries=2,
                ),
            ],
        ),
        catalog(
            "qualidades",
            [
                channel(1, "Azul SD"),
                channel(2, "Azul 4K"),
                channel(3, "Azul HD"),
                channel(4, "Azul FHD"),
            ],
            [dict(slug="brasil-musica")],
        ),
        catalog(
            "edições",
            [
                channel(i, "Canal Azul", country=c)
                for i, c in enumerate(["BR", "US", "", "US"])
            ],
            [dict(slug="brasil-noticias")],
        ),
    ]


def playlist(root: Path) -> dict:
    sources = "# comentário\n local | https://example.invalid/lista | geral | nota\nsem-url|\nruim\n|https://example.invalid/b"
    specs = [
        s for line in sources.splitlines() if (s := pipeline.parse_source_line(line))
    ]
    content = (
        "\ufeff#EXTM3U\r\n"
        + r"""#EXTINF:-1 tvg-name="A, \"B\"" group-title="Notícias",Canal, Azul HD
#EXTGRP:Outro
#EXTVLCOPT:http-user-agent=Teste
https://example.invalid/a
#EXTINF:-1 iptv-source="outra" iptv-group="Especial" group-title="Grupo",Canal Verde
https://example.invalid/b|User-Agent=Teste
#EXTINF:-1,Descartar
inválida
https://example.invalid/c?x=1
https://example.invalid/
#EXTINF:-1,Oculto
https://example.invalid/d
#EXTINF:-1,[inválido
https://example.invalid/e
https://example.com/f
#EXTINF:-1 tvg-country="BR",Canal 4K [ALTER]
https://example.invalid/g
#EXTINF:-1 tvg-country="US",Canal 1080p
https://example.invalid/h
#EXTINF:-1,Canal",vazou
https://example.invalid/i
https://example.invalid
"""
    )
    path = root / "lista.m3u"
    path.write_text(content, encoding="utf-8")
    entries = pipeline._parse_m3u_file(path, specs[0])
    filters = "# comentário\nOCULTO\n[inválido"
    (root / "filters.txt").write_text(filters, encoding="utf-8")
    with patch.object(pipeline, "CONFIG_DIR", root), patch.object(pipeline, "feedback"):
        patterns = pipeline.load_filters()
    return dict(
        sources=sources,
        specs=[[s.name, s.url, s.group, s.notes] for s in specs],
        content=content,
        filters=filters,
        entries=[
            dict(
                title=e.title,
                url=e.url,
                source=e.source,
                group=e.source_group,
                attrs=e.attrs,
                headers=pipeline.entry_playback_headers(e),
                country=server._catalog_country(e.attrs.get("tvg-country")),
                label=server._variant_label(
                    dict(
                        title=e.title,
                        source=e.source,
                        quality=server._detect_quality(e.title),
                    )
                ),
                id=server._channel_id(e.url),
                quality=server._detect_quality(e.title),
                garbage=server._is_garbage_title(e.title),
            )
            for e in entries
        ],
        accepted=[
            e.url
            for e in entries
            if not pipeline._filtered_origin(e, patterns, merged=False)
        ],
    )


def generate() -> dict:
    with TemporaryDirectory() as tmp:
        countries = []
        for raw in [" br ", "ar", "cl", "co", "es", "GB", "mx", "pt", "us", "", "123"]:
            code = server._catalog_country(raw)
            countries.append(
                dict(
                    raw=raw,
                    code=code or None,
                    label=server.COUNTRY_LABELS.get(code.lower()),
                )
            )
        return dict(
            catalogs=catalogs(), countries=countries, playlist=playlist(Path(tmp))
        )


if __name__ == "__main__":
    FIXTURE.write_text(
        json.dumps(generate(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
