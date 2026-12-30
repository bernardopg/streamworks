"""Fontes, hosts bloqueados e filtros como itens editáveis."""

from __future__ import annotations

import json
import os
import stat
import threading
from pathlib import Path

import pytest

import config_entities as ce
import control_room_server as crs
from test_control_room_http_contracts import payload, request, server_for

SOURCES = """# name|url|group|notes
# ════════ BRASIL ════════

iptv-org-br|https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u|country/br/official|BRASIL abertos
br-pluto|https://example.org/br_pluto.m3u|country/br/fast|Pluto (reativado 2026-09-04: amostra 4/12 ok)
# br-tenorio|https://example.org/t.m3u|country/br/community|tenorio (quarentena: 2% valido, cofre 12 2026-05-20)
# br-velho|https://example.org/velho.m3u|country/br/community|desligada à mão
# só um comentário qualquer
"""
HOSTS = """# Hosts bloqueados na etapa normalize.
# Uma entrada por linha; comentario inline com '#'.

xown.site                # 663 streams, 0% ok
www.goodiptv.club  # auto: colapso 759->1 (2026-09-05 expira 2026-09-19)
# liberado.example.com  # voltou a responder
10.16.100.202
"""
FILTERS = """# Regex patterns usados para remover lixo
example\\.com
#off test\\s*stream
"""


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    for filename in ce.FILES.values():
        (tmp_path / filename).touch()
    (tmp_path / "sources.txt").write_text(SOURCES, encoding="utf-8")
    (tmp_path / "blocked_hosts.txt").write_text(HOSTS, encoding="utf-8")
    (tmp_path / "filters.txt").write_text(FILTERS, encoding="utf-8")
    return tmp_path


def _by_id(result: dict) -> dict[str, dict]:
    return {item["id"]: item for item in result["items"]}


def test_sources_are_parsed_with_state_reason_and_date(cfg: Path) -> None:
    result = ce.list_items("sources", cfg)
    items = _by_id(result)
    assert list(items) == ["iptv-org-br", "br-pluto", "br-tenorio", "br-velho"]
    assert result["counts"] == {"active": 2, "quarantine": 1, "disabled": 1}
    assert result["total"] == 4 and result["modified_at"]
    assert items["iptv-org-br"]["group"] == "country/br/official"
    pluto = items["br-pluto"]
    assert pluto["state"] == "active" and pluto["state_date"] == "2026-09-04"
    assert pluto["reason"] == "reativado: amostra 4/12 ok" and pluto["notes"] == "Pluto"
    tenorio = items["br-tenorio"]
    assert tenorio["state"] == "quarantine" and tenorio["auto"] is True
    assert tenorio["state_date"] == "2026-05-20" and tenorio["notes"] == "tenorio"
    assert items["br-velho"]["state"] == "disabled"


def test_stacked_state_notes_do_not_leak_into_the_description(tmp_path: Path) -> None:
    (tmp_path / "sources.txt").write_text(
        "# br-billy|https://example.org/b.m3u|country/br/community|Billy "
        "(reativado 2026-10-23: amostra 3/12 ok) "
        "(quarentena: 6% valido, cofre 12 2026-10-30)\n",
        encoding="utf-8",
    )
    item = ce.list_items("sources", tmp_path)["items"][0]
    assert item["notes"] == "Billy" and item["state"] == "quarantine"
    assert item["state_date"] == "2026-10-30"
    ce.apply(
        "sources", tmp_path, {"action": "state", "id": "br-billy", "state": "active"}
    )
    line = (tmp_path / "sources.txt").read_text(encoding="utf-8").strip()
    assert line.startswith("br-billy|") and line.count("(") == 1
    assert "(reativado 20" in line and line.endswith(": manual)")


def test_hosts_and_filters_are_parsed(cfg: Path) -> None:
    hosts = _by_id(ce.list_items("blocked_hosts", cfg))
    assert list(hosts) == [
        "xown.site",
        "www.goodiptv.club",
        "liberado.example.com",
        "10.16.100.202",
    ]
    assert hosts["xown.site"]["streams"] == "663"
    auto = hosts["www.goodiptv.club"]
    assert auto["auto"] is True and auto["expires"] == "2026-09-19"
    assert auto["state_date"] == "2026-09-05"
    assert hosts["liberado.example.com"]["state"] == "ignored"
    filters = ce.list_items("filters", cfg)
    assert filters["counts"] == {"active": 1, "disabled": 1}
    assert _by_id(filters)["test\\s*stream"]["state"] == "disabled"


def test_missing_file_and_unknown_kind(tmp_path: Path) -> None:
    empty = ce.list_items("filters", tmp_path)
    assert empty["items"] == [] and empty["modified_at"] == ""
    with pytest.raises(ce.ConfigItemError, match="desconhecido"):
        ce.list_items("unknown", tmp_path)
    assert ce.read_audit(tmp_path) == []


def test_add_update_state_and_delete_keep_the_rest_of_the_file(
    cfg: Path, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    added = ce.apply(
        "sources",
        cfg,
        {
            "action": "add",
            "fields": {
                "name": "br-nova",
                "url": "https://example.org/nova.m3u",
                "group": "country/br/community",
                "notes": "  lista   nova ",
            },
        },
        data_dir=data,
    )
    assert added["item"]["notes"] == "lista nova" and added["item"]["state"] == "active"
    text = (cfg / "sources.txt").read_text(encoding="utf-8")
    assert text.startswith("# name|url|group|notes\n# ════════ BRASIL ════════\n")
    assert "# só um comentário qualquer\n" in text
    assert text.endswith(
        "br-nova|https://example.org/nova.m3u|country/br/community|lista nova\n"
    )
    assert (cfg / "sources.txt.bak").read_text(encoding="utf-8") == SOURCES

    ce.apply(
        "sources",
        cfg,
        {"action": "update", "id": "br-pluto", "fields": {"notes": "Pluto TV"}},
        data_dir=data,
    )
    pluto = _by_id(ce.list_items("sources", cfg, data_dir=data))["br-pluto"]
    # Editar não apaga a nota de reativação.
    assert pluto["notes"] == "Pluto TV" and pluto["state_date"] == "2026-09-04"
    assert pluto["updated_at"] and pluto["updated_by"] == "ui"

    quarantined = ce.apply(
        "sources",
        cfg,
        {"action": "state", "id": "br-nova", "state": "quarantine", "reason": "fora"},
        data_dir=data,
    )
    assert quarantined["item"]["state"] == "quarantine"
    assert quarantined["item"]["reason"].startswith("fora 20")
    line = (cfg / "sources.txt").read_text(encoding="utf-8").splitlines()[-1]
    assert line.startswith("# br-nova|") and "(quarentena: fora 20" in line

    revived = ce.apply(
        "sources", cfg, {"action": "state", "id": "br-tenorio", "state": "active"}
    )
    assert revived["item"]["state"] == "active"
    assert revived["item"]["reason"] == "reativado: manual"
    with_reason = ce.apply(
        "sources",
        cfg,
        {"action": "state", "id": "br-velho", "state": "active", "reason": "voltou"},
    )
    assert with_reason["item"]["reason"] == "reativado: voltou"
    # Desfazer devolve o motivo lido, que já traz o prefixo: não pode duplicar.
    undone = ce.apply(
        "sources",
        cfg,
        {
            "action": "state",
            "id": "br-velho",
            "state": "active",
            "reason": with_reason["item"]["reason"],
        },
    )
    assert undone["item"]["reason"] == "reativado: voltou"
    disabled = ce.apply(
        "sources", cfg, {"action": "state", "id": "br-velho", "state": "disabled"}
    )
    assert disabled["item"]["state"] == "disabled"

    ce.apply("sources", cfg, {"action": "delete", "id": "br-nova"}, data_dir=data)
    assert "br-nova" not in _by_id(ce.list_items("sources", cfg))
    audit = ce.read_audit(data, "sources")
    assert [record["action"] for record in audit] == [
        "delete",
        "state",
        "update",
        "add",
    ]
    assert audit[0]["after"] is None and audit[0]["before"]["id"] == "br-nova"
    assert ce.read_audit(data, "filters") == []
    assert len(ce.read_audit(data, limit=2)) == 2


def test_hosts_and_filters_operations(cfg: Path) -> None:
    added = ce.apply(
        "blocked_hosts",
        cfg,
        {
            "action": "add",
            "fields": {"host": "https://Ruim.Example.com:8080/x", "note": "morto # ok"},
        },
    )
    assert added["id"] == "ruim.example.com"
    assert added["item"]["note"] == "morto ok" and added["item"]["state"] == "blocked"
    bare = ce.apply(
        "blocked_hosts", cfg, {"action": "add", "fields": {"host": "sem.nota.tv"}}
    )
    assert bare["item"]["note"] == ""
    ignored = ce.apply(
        "blocked_hosts",
        cfg,
        {"action": "state", "id": "xown.site", "state": "ignored", "reason": "testar"},
    )
    assert ignored["item"]["state"] == "ignored" and ignored["item"]["note"] == "testar"
    assert "# xown.site  # testar" in (cfg / "blocked_hosts.txt").read_text("utf-8")
    back = ce.apply(
        "blocked_hosts", cfg, {"action": "state", "id": "xown.site", "state": "blocked"}
    )
    assert back["item"]["state"] == "blocked"

    ce.apply("filters", cfg, {"action": "add", "fields": {"pattern": "placeholder"}})
    off = ce.apply(
        "filters", cfg, {"action": "state", "id": "placeholder", "state": "disabled"}
    )
    assert off["item"]["state"] == "disabled"
    assert "#off placeholder\n" in (cfg / "filters.txt").read_text("utf-8")
    renamed = ce.apply(
        "filters",
        cfg,
        {"action": "update", "id": "placeholder", "fields": {"pattern": "sample"}},
    )
    assert renamed["id"] == "sample" and renamed["item"]["state"] == "disabled"


@pytest.mark.parametrize(
    ("kind", "payload_", "message"),
    [
        (
            "sources",
            {"action": "add", "fields": {"name": "x y", "url": "https://a/b"}},
            "nome inválido",
        ),
        (
            "sources",
            {"action": "add", "fields": {"name": "ok", "url": "ftp://a/b"}},
            "http://",
        ),
        (
            "sources",
            {
                "action": "add",
                "fields": {
                    "name": "ok",
                    "url": "https://github.com/a/b/blob/main/x.m3u",
                },
            },
            "raw",
        ),
        (
            "sources",
            {"action": "add", "fields": {"name": "ok", "url": "https://a/b|c"}},
            "não pode conter",
        ),
        (
            "sources",
            {
                "action": "add",
                "fields": {"name": "ok", "url": "https://a/b", "group": "a b"},
            },
            "grupo inválido",
        ),
        (
            "sources",
            {"action": "add", "fields": {"name": "br-pluto", "url": "https://novo/x"}},
            "já existe",
        ),
        (
            "sources",
            {
                "action": "add",
                "fields": {"name": "outra", "url": "https://example.org/br_pluto.m3u"},
            },
            "já usa esta URL",
        ),
        (
            "sources",
            {
                "action": "add",
                "state": "blocked",
                "fields": {"name": "ok", "url": "https://a/b"},
            },
            "estado inválido",
        ),
        (
            "sources",
            {"action": "state", "id": "br-pluto", "state": "x"},
            "estado inválido",
        ),
        ("sources", {"action": "update", "id": "nao-existe"}, "não encontrado"),
        ("sources", {"action": "explodir", "id": "br-pluto"}, "ação desconhecida"),
        ("sources", {"id": "br-pluto"}, "ação desconhecida"),
        (
            "blocked_hosts",
            {"action": "add", "fields": {"host": "sem ponto"}},
            "host inválido",
        ),
        (
            "blocked_hosts",
            {"action": "add", "fields": {"host": "xown.site"}},
            "já existe",
        ),
        ("filters", {"action": "add", "fields": {"pattern": ""}}, "vazia"),
        ("filters", {"action": "add", "fields": {"pattern": "#x"}}, "'#'"),
        ("filters", {"action": "add", "fields": {"pattern": "a\nb"}}, "uma linha"),
        (
            "filters",
            {"action": "add", "fields": {"pattern": "(aberto"}},
            "regular inválida",
        ),
        ("unknown", {"action": "add"}, "desconhecido"),
    ],
)
def test_invalid_operations_are_rejected_without_touching_the_file(
    cfg: Path, kind: str, payload_: dict, message: str
) -> None:
    before = {
        name: (cfg / name).read_text(encoding="utf-8") for name in ce.FILES.values()
    }
    with pytest.raises(ce.ConfigItemError, match=message):
        ce.apply(kind, cfg, payload_)
    after = {
        name: (cfg / name).read_text(encoding="utf-8") for name in ce.FILES.values()
    }
    assert after == before


def test_github_blob_check_compares_the_exact_host(cfg: Path) -> None:
    """Só github.com recusa /blob/; domínio parecido ou citado no caminho passa."""
    for index, url in enumerate(
        [
            "https://github.com.exemplo.net/a/blob/x.m3u",
            "https://exemplo.net/github.com/a/blob/x.m3u",
            "https://raw.githubusercontent.com/a/b/main/blob/x.m3u",
        ]
    ):
        ce.apply(
            "sources",
            cfg,
            {"action": "add", "fields": {"name": f"ok-{index}", "url": url}},
        )
    with pytest.raises(ce.ConfigItemError, match="raw"):
        ce.apply(
            "sources",
            cfg,
            {
                "action": "add",
                "fields": {
                    "name": "pagina",
                    "url": "https://WWW.GitHub.com/a/b/blob/m/x.m3u",
                },
            },
        )


def test_duplicate_lines_stay_editable_and_bad_audit_lines_are_skipped(
    tmp_path: Path,
) -> None:
    (tmp_path / "filters.txt").write_text("a\na\n", encoding="utf-8")
    assert [item["id"] for item in ce.list_items("filters", tmp_path)["items"]] == [
        "a",
        "a@2",
    ]
    ce.apply("filters", tmp_path, {"action": "delete", "id": "a@2"})
    assert (tmp_path / "filters.txt").read_text(encoding="utf-8") == "a\n"
    data = tmp_path / "data"
    data.mkdir()
    (data / ce.AUDIT_FILE).write_text('lixo\n[1]\n{"kind": "filters", "id": "a"}\n')
    assert ce.read_audit(data) == [{"kind": "filters", "id": "a"}]


def test_write_failure_leaves_no_temp_file(cfg: Path, monkeypatch) -> None:
    def boom(*_args, **_kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(ce.runtime_config.os, "replace", boom)
    with pytest.raises(OSError, match="disco cheio"):
        ce.apply("filters", cfg, {"action": "add", "fields": {"pattern": "novo"}})
    assert [path.name for path in cfg.glob(".filters.txt.*")] == []


def test_stats_are_joined_by_id(cfg: Path) -> None:
    result = ce.list_items(
        "sources", cfg, stats={"br-pluto": {"success_rate": 81.5, "valid": 40}}
    )
    items = _by_id(result)
    assert items["br-pluto"]["stats"] == {"success_rate": 81.5, "valid": 40}
    assert "stats" not in items["iptv-org-br"]


def test_config_items_http_endpoints(cfg: Path, monkeypatch, tmp_path: Path) -> None:
    data = tmp_path / "data"
    stats_file = tmp_path / "latest.json"
    stats_file.write_text(
        json.dumps(
            {
                "validation": {
                    "source_ranking": [
                        {"source": "br-pluto", "valid": 9, "success_rate": 90.0},
                        "lixo",
                    ]
                },
                "fetch": [{"name": "br-pluto", "status": "ok", "lines": 30}, 3],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(crs, "CONFIG_DIR", cfg)
    monkeypatch.setattr(crs, "DATA_DIR", data)
    monkeypatch.setattr(crs, "LATEST_STATS_FILE", stats_file)
    line = next(
        i for i in ce.list_items("sources", cfg)["items"] if i["id"] == "br-pluto"
    )
    row = {"linear": 1, "vod": 9, "measured_at": "2026-12-27"}
    monkeypatch.setattr(
        crs.iptv_vod_sources,
        "measurements",
        lambda: {crs.iptv_vod_sources.url_fingerprint(line["url"]): row},
    )
    with server_for() as (port, _store):
        listed = payload(request(port, "GET", "/api/config-items?kind=sources")[2])
        pluto = next(item for item in listed["items"] if item["id"] == "br-pluto")
        assert pluto["stats"]["success_rate"] == 90.0
        assert (pluto["type"], pluto["linear"], pluto["vod"]) == ("vod", 1, 9)
        assert {i["type"] for i in listed["items"]} == {"vod", "unknown"}
        assert pluto["stats"]["fetch_status"] == "ok" and pluto["stats"]["lines"] == 30
        status, _, body = request(port, "GET", "/api/config-items?kind=unknown")
        assert status == 400 and payload(body)["ok"] is False

        body_ = {"kind": "filters", "action": "add", "fields": {"pattern": "novo"}}
        assert request(port, "POST", "/api/config-items", body_)[0] == 401
        saved = payload(
            request(port, "POST", "/api/config-items", body_, token=True)[2]
        )
        assert saved["ok"] is True and saved["item"]["pattern"] == "novo"
        status, _, body = request(
            port,
            "POST",
            "/api/config-items",
            {"kind": "filters", "action": "add", "fields": {"pattern": "("}},
            token=True,
        )
        assert status == 400 and "regular inválida" in payload(body)["error"]
        audit = payload(
            request(port, "GET", "/api/config-items?kind=filters&audit=1")[2]
        )
        assert [change["id"] for change in audit["changes"]] == ["novo"]

    stats_file.write_text("{quebrado", encoding="utf-8")
    assert crs._source_run_stats() == {}
    stats_file.write_text("[]", encoding="utf-8")
    assert crs._source_run_stats() == {}


@pytest.mark.parametrize(
    ("kind", "line"),
    [
        ("logo_aliases", "BR | canal | https://logo.test/a.png"),
        ("epgs", "# guia|https://guia.test/x|br|teste (quarentena: 2026-12-01)"),
        (
            "discovery_seeds",
            "seed|https://seed.test/x|br|teste|crawl|https://seed.test/y",
        ),
    ],
)
def test_list_roundtrip(tmp_path, kind, line):
    path = tmp_path / f"{kind}.txt"
    original = f"# seção\r\n{line}\r\n\r\n# fim".encode()
    path.write_bytes(original)
    listed = ce.list_items(kind, tmp_path)
    (item,) = listed["items"]
    edit = {
        "id": item["id"],
        "action": "update",
        "revision": listed["revision"],
        "fields": {"url": item["url"]},
    }
    ce.apply(kind, tmp_path, edit)
    assert path.read_bytes() == original
    edit["fields"]["url"] = "https://novo.test/a"
    result = ce.apply(kind, tmp_path, edit, data_dir=tmp_path)
    assert path.read_bytes() == original.replace(
        item["url"].encode(), b"https://novo.test/a"
    )
    assert ce.read_audit(tmp_path, kind)[0]["after"]["url"] == "https://novo.test/a"
    with pytest.raises(ce.ConfigItemError, match="revisão"):
        ce.apply(kind, tmp_path, edit)
    ce.apply(
        kind, tmp_path, {"action": "state", "id": result["id"], "state": "disabled"}
    )
    assert ce.list_items(kind, tmp_path)["items"][0]["state"] == "disabled"


def test_alias_fallback(tmp_path):
    fields = {"country": "br", "slug": "canal", "url": "https://logo.test/a"}
    for url in ("https://logo.test/a", "https://logo.test/b"):
        ce.apply(
            "logo_aliases", tmp_path, {"action": "add", "fields": dict(fields, url=url)}
        )
    assert ce.list_items("logo_aliases", tmp_path)["total"] == 2
    with pytest.raises(ce.ConfigItemError, match="já existe"):
        ce.apply("logo_aliases", tmp_path, {"action": "add", "fields": fields})


def test_legacy_seed_preserves_extra_columns(tmp_path):
    path = tmp_path / "discovery_seeds.txt"
    line = "seed|https://seed.test/a|br|antiga|texto legado|crawl\n"
    path.write_text(line)
    ce.apply(
        "discovery_seeds",
        tmp_path,
        {"action": "update", "id": "seed", "fields": {"notes": "nova"}},
    )
    assert path.read_text() == line.replace("antiga", "nova")


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        (
            "logo_aliases",
            {"country": "br", "slug": "canal", "url": "https://logo.test/a"},
        ),
        ("epgs", {"name": "guia", "url": "https://guia.test/a"}),
        (
            "discovery_seeds",
            {"name": "seed", "url": "https://seed.test/a", "mode": "crawl"},
        ),
    ],
)
def test_lists_http_revision_and_audit(cfg, monkeypatch, kind, fields):
    monkeypatch.setattr(crs, "CONFIG_DIR", cfg)
    monkeypatch.setattr(crs, "DATA_DIR", cfg)
    with server_for() as (port, _):
        endpoint = "/api/config-items"
        listing = f"{endpoint}?kind={kind}"
        revision = payload(request(port, "GET", listing)[2])["revision"]
        add = {"kind": kind, "action": "add", "revision": revision, "fields": fields}
        result = payload(request(port, "POST", endpoint, add, token=True)[2])
        assert result["ok"] and result["revision"] != revision
        assert request(port, "POST", endpoint, add, token=True)[0] == 400
        listed = payload(request(port, "GET", listing)[2])
        assert listed["items"][0]["url"] == fields["url"]
        delete = {
            "kind": kind,
            "action": "delete",
            "id": result["id"],
            "revision": result["revision"],
        }
        assert request(port, "POST", endpoint, delete, token=True)[0] == 200
        audit = payload(request(port, "GET", listing + "&audit=1")[2])
        assert [event["action"] for event in audit["changes"]] == ["delete", "add"]
        # A URL pode levar credencial; o registro completo fica no arquivo.
        assert audit["changes"][1]["before"] is None
        assert audit["changes"][1]["after"]["url"] == "••••"
        assert fields["url"] in (crs.DATA_DIR / ce.AUDIT_FILE).read_text()
        assert not payload(request(port, "GET", listing)[2])["items"]


def test_seed_only_edits_changed_columns(tmp_path):
    path = tmp_path / "discovery_seeds.txt"
    line = "# seed|https://seed.test/a|br|duas  palavras (reativado 2026-01-01: ok) (quarentena: 2026-12-01)|crawl\n"
    path.write_text(line)
    ce.apply(
        "discovery_seeds",
        tmp_path,
        {"action": "update", "id": "seed", "fields": {"group": "pt"}},
    )
    assert path.read_text() == line.replace("|br|", "|pt|")


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        ("logo_aliases", {"country": "#br", "slug": "a", "url": "https://logo.test/a"}),
        (
            "logo_aliases",
            {"country": "br", "slug": "a|b", "url": "https://logo.test/a"},
        ),
        ("logo_aliases", {"country": "br", "slug": "a", "url": "file:///a"}),
        ("logo_aliases", {"country": "br", "slug": "a", "url": "http://[x"}),
        ("epgs", {"name": "guia", "url": "https://guia.test/a b"}),
        (
            "discovery_seeds",
            {"name": "seed", "url": "https://seed.test/a", "mode": "outro"},
        ),
        (
            "discovery_seeds",
            {
                "name": "seed",
                "url": "https://seed.test/a",
                "mirror": "ftp://seed.test/b",
            },
        ),
    ],
)
def test_lists_reject_invalid_fields(tmp_path, kind, fields):
    with pytest.raises(ce.ConfigItemError):
        ce.apply(kind, tmp_path, {"action": "add", "fields": fields})
    assert not (tmp_path / ce.FILES[kind]).exists()


def test_vod_sources_are_a_separate_schedule(tmp_path: Path) -> None:
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "sources.txt").write_text(
        "diaria|https://a.test/l|mix|\n# parada|https://b.test/l|mix|\n",
        encoding="utf-8",
    )

    def add(kind: str, name: str, url: str) -> dict:
        fields = {"name": name, "url": url, "group": "mix"}
        return ce.apply(kind, cfg, {"action": "add", "fields": fields})

    with pytest.raises(ce.ConfigItemError, match="diaria já usa esta URL em sources"):
        add("vod_sources", "cinema", "https://a.test/l")
    # Desligada na diária não coleta: a URL pode viver na semanal.
    add("vod_sources", "cinema", "https://b.test/l")
    assert (cfg / "sources-vod.txt").read_text() == "cinema|https://b.test/l|mix|\n"
    reactivate = {"action": "state", "id": "parada", "state": "active"}
    with pytest.raises(ce.ConfigItemError, match="cinema já usa esta URL"):
        ce.apply("sources", cfg, reactivate)
    move = {"action": "update", "id": "diaria", "fields": {"url": "https://b.test/l"}}
    with pytest.raises(ce.ConfigItemError, match="já usa esta URL"):
        ce.apply("sources", cfg, move)
    rename = {"action": "update", "id": "diaria", "fields": {"notes": "nova"}}
    assert ce.apply("sources", cfg, rename)["item"]["notes"] == "nova"


def test_seed_mirror_and_missing_columns_round_trip(tmp_path):
    path = tmp_path / "discovery_seeds.txt"
    path.write_text("seed|https://seed.test/a|br|original (quarentena: 2026-12-01)")
    mirror = "https://seed.test/copia"
    fields = dict(name="nova", url="https://seed.test/b", mirror=mirror)
    with pytest.raises(ce.ConfigItemError, match="espelho"):
        ce.apply(
            "discovery_seeds",
            tmp_path,
            {"action": "add", "fields": dict(fields, mirror=mirror + " ruim")},
        )
    ce.apply("discovery_seeds", tmp_path, {"action": "add", "fields": fields})
    ce.apply(
        "discovery_seeds",
        tmp_path,
        {
            "action": "update",
            "id": "seed",
            "fields": {"notes": "editada", "mode": "crawl", "mirror": mirror},
        },
    )
    first, second = path.read_text().splitlines()
    assert first.endswith(f"|editada (quarentena: 2026-12-01)|crawl|{mirror}")
    assert second.endswith(f"|fetch|{mirror}")


SECRET_URL = "https://ana:senha@h.test/l.m3u?pass=senha"
SHOWN_URL = "https://***@h.test/l.m3u?pass=***"


@pytest.mark.parametrize("kind", ["sources", "vod_sources", "epgs", "discovery_seeds"])
def test_credentials_never_reach_the_editor_and_survive_it(tmp_path, monkeypatch, kind):
    config, data = tmp_path / "config", tmp_path / "data"
    monkeypatch.setattr(crs, "CONFIG_DIR", config)
    monkeypatch.setattr(crs, "DATA_DIR", data)
    # Host que só publica: a operação segue para a máquina dos jobs.
    (data / "run-state").mkdir(parents=True)
    (data / "run-state" / "publish-source.json").write_text("{}")
    monkeypatch.setattr(crs.config_sync, "is_publish_target", lambda _data: True)
    path = config / ce.FILES[kind]
    seen = b""
    with server_for() as (port, _):

        def call(body=None, query="", expected=200):
            nonlocal seen
            method = "POST" if body else "GET"
            target = "/api/config-items" + ("" if body else f"?kind={kind}{query}")
            sent = {"kind": kind, **body} if body else None
            status, _head, data_ = request(port, method, target, sent, token=True)
            seen += data_
            assert status == expected, data_
            return payload(data_)

        fields = {"name": "a", "url": SECRET_URL, "group": "br", "notes": "n"}
        extra = kind in ("vod_sources", "discovery_seeds")
        if extra:
            fields["mirror"] = "https://m.test/?t=senha-espelho"
        added = call({"action": "add", "fields": fields})
        original = path.read_text()
        assert added["item"]["url"] == SHOWN_URL and "senha" in original
        (row,) = call()["items"]
        assert row["url"] == SHOWN_URL
        if extra:
            assert row["mirror"] == "https://m.test/?t=***"

        # A máscara intocada mantém o valor; o resto muda.
        shown = {key: row[key] for key in fields}
        call({"action": "update", "id": "a", "fields": {**shown, "notes": "nova"}})
        assert path.read_text() == original.replace("|n", "|nova")
        call({"action": "restore", "id": "a"})
        assert path.read_text() == original
        for url in (SHOWN_URL.replace("h.test", "x.test"), SHOWN_URL + "&b=1"):
            refused = call(
                {"action": "update", "id": "a", "fields": {"url": url}}, expected=400
            )
            assert "endereço completo" in refused["error"]
        refused = call(
            {"action": "add", "fields": {**shown, "name": "b"}}, expected=400
        )
        assert "endereço completo" in refused["error"]
        assert path.read_text() == original

        # Trocar o endereço e desfazer: a credencial anterior volta do servidor.
        call({"action": "update", "id": "a", "fields": {"url": "https://novo.test/l"}})
        assert "senha@" not in path.read_text()
        call({"action": "restore", "id": "a"})
        assert path.read_text() == original
        call({"action": "state", "id": "a", "state": "quarantine", "reason": "ruim"})
        quarantined = path.read_text()
        call({"action": "delete", "id": "a"})
        assert "senha" not in path.read_text()
        back = call({"action": "restore", "id": "a"})
        assert back["action"] == "add" and back["item"]["url"] == SHOWN_URL
        assert path.read_text() == quarantined
        call({"action": "restore", "id": "nunca-existiu"}, expected=400)
        call(query="&audit=1")
    assert b"senha" not in seen
    # A outra máquina não tem esta auditoria nem este valor gravado: a operação
    # vai com o endereço completo, em arquivo 0600.
    pending = [
        data / crs.config_sync.PENDING / n for n in crs.config_sync.pending_names(data)
    ]
    assert all(file.stat().st_mode & 0o077 == 0 for file in pending)
    text = "".join(file.read_text() for file in pending)
    assert "***" not in text and "restore" not in text
    # Repetida na outra máquina, a sequência chega ao mesmo arquivo.
    other = tmp_path / "calculo"
    applied, rejected = crs.config_sync.apply_pending(other, data)
    assert (applied, rejected) == (8, 0)
    assert (other / ce.FILES[kind]).read_text() == quarantined


def test_undo_refuses_what_changed_since(tmp_path):
    config, data = tmp_path / "config", tmp_path / "data"

    def do(**payload):
        return ce.apply("sources", config, payload, data_dir=data)

    do(action="add", fields={"name": "a", "url": "https://um.test/"})
    with pytest.raises(ce.ConfigItemError, match="nada a desfazer"):
        do(action="restore", id="a")
    do(action="update", id="a", fields={"url": "https://dois.test/"})
    ce.apply("sources", config, {"action": "delete", "id": "a"})
    ce.apply(
        "sources",
        config,
        {"action": "add", "fields": {"name": "a", "url": "https://tres.test/"}},
    )
    with pytest.raises(ce.ConfigItemError, match="mudou depois"):
        do(action="restore", id="a")
    with pytest.raises(ce.ConfigItemError, match="nada a desfazer"):
        ce.apply("sources", config, {"action": "restore", "id": "a"})


def test_filters_and_hosts_undo_by_identity(tmp_path):
    config, data = tmp_path / "config", tmp_path / "data"
    for kind, fields, item in (
        ("filters", {"pattern": "https?://h/.*k=v"}, "https?://h/.*k=v"),
        ("blocked_hosts", {"host": "h.test", "note": "motivo"}, "h.test"),
        (
            "logo_aliases",
            {"country": "br", "slug": "tv", "url": "https://l.test/a?v=1"},
            None,
        ),
    ):
        added = ce.apply(
            kind, config, {"action": "add", "fields": fields}, data_dir=data
        )
        before = (config / ce.FILES[kind]).read_text()
        item = item or added["id"]
        ce.apply(kind, config, {"action": "delete", "id": item}, data_dir=data)
        ce.apply(kind, config, {"action": "restore", "id": item}, data_dir=data)
        assert (config / ce.FILES[kind]).read_text() == before
    assert ce.public_item("filters", {"pattern": "http://h/k=v"}) == {
        "pattern": "http://h/k=v"
    }


LEAKS = [
    ("url", "https://h.test?pass=x@SENTINELA"),
    ("url", "https://h.test#x@SENTINELA"),
    ("url", "https://h.test/l?SENTINELA;k=1"),
    ("notes", "veja https://h.test/l?k=x'SENTINELA"),
    ("notes", "proxy u:SENTINELA@h.test:8080/"),
    ("mirror", "https://h.test/l#SENTINELA"),
    ("notes", "Authorization: Bearer SENTINELA"),
    ("notes", "portal com senha: SENTINELA"),
    ("notes", "veja https://h.test/l;Authorization=Bearer SENTINELA"),
]


@pytest.mark.parametrize(("field", "value"), LEAKS)
def test_no_answer_repeats_the_credential(tmp_path, monkeypatch, field, value):
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    fields = {"name": "a", "url": "https://h.test/", "group": "br", field: value}
    body = {"kind": "discovery_seeds", "action": "add", "fields": fields}
    with server_for() as (port, _):
        status, _, added = request(port, "POST", "/api/config-items", body, token=True)
        assert status == 200, added
        listed = request(port, "GET", "/api/config-items?kind=discovery_seeds")[2]
        history = request(
            port, "GET", "/api/config-items?kind=discovery_seeds&audit=1"
        )[2]
        (row,) = payload(listed)["items"]
        back = {key: row[key] for key in fields} | {"group": "pt"}
        edit = {"kind": body["kind"], "action": "update", "id": "a", "fields": back}
        assert request(port, "POST", "/api/config-items", edit, token=True)[0] == 200
    assert b"SENTINELA" not in added + listed + history
    assert value in (tmp_path / "config" / "discovery_seeds.txt").read_text()


def test_the_jobs_get_the_edits_in_the_order_of_the_file(tmp_path, monkeypatch):
    """A primeira escrita para ao anotar a operação; a segunda não a ultrapassa."""
    host, data = tmp_path / "host", tmp_path / "data"
    monkeypatch.setattr(crs, "CONFIG_DIR", host)
    monkeypatch.setattr(crs, "DATA_DIR", data)
    monkeypatch.setattr(crs.config_sync, "is_publish_target", lambda _data: True)
    line = "a|https://u:zero@h.test/l|br|"
    for config in (host, tmp_path / "jobs"):
        config.mkdir()
        (config / "sources.txt").write_text(line + "\n")
    paused, release = threading.Event(), threading.Event()
    record = crs.config_sync.record_item

    def slow(*args):
        if not paused.is_set():
            paused.set()
            release.wait(0.4)
        return record(*args)

    monkeypatch.setattr(crs.config_sync, "record_item", slow)
    with server_for() as (port, _):

        def post(password):
            fields = {"url": f"https://u:{password}@h.test/l"}
            body = {"kind": "sources", "action": "update", "id": "a", "fields": fields}
            assert (
                request(port, "POST", "/api/config-items", body, token=True)[0] == 200
            )

        first = threading.Thread(target=post, args=("um",))
        first.start()
        assert paused.wait(3)
        second = threading.Thread(target=post, args=("dois",))
        second.start()
        second.join(0.2)
        release.set()
        first.join(5)
        second.join(5)
    assert crs.config_sync.apply_pending(tmp_path / "jobs", data) == (2, 0)
    final = (host / "sources.txt").read_text()
    assert "u:dois@" in final
    assert (tmp_path / "jobs" / "sources.txt").read_text() == final


def test_pending_names_keep_the_order_when_the_clock_goes_back(tmp_path, monkeypatch):
    sync = crs.config_sync
    monkeypatch.setattr(sync, "is_publish_target", lambda _data: True)
    clock = iter([2_000, 1_000, 3_000])
    monkeypatch.setattr(sync.time, "time_ns", lambda: next(clock))
    for number in range(3):
        sync.record(tmp_path, {"n": number})
    saved = [
        json.loads((tmp_path / sync.PENDING / name).read_text())["n"]
        for name in sync.pending_names(tmp_path)
    ]
    assert saved == [0, 1, 2]


def test_undo_stops_at_the_life_of_the_item(tmp_path):
    config, data = tmp_path / "config", tmp_path / "data"
    path = config / "sources.txt"

    def do(**payload):
        return ce.apply("sources", config, payload, data_dir=data)

    old = {"name": "a", "url": "https://u:antiga@h.test/", "group": "br"}
    new = {**old, "url": "https://u:nova@h.test/"}
    do(action="add", fields=old)
    edited = do(action="update", id="a", fields=new)
    deleted = do(action="delete", id="a")
    do(action="add", fields=new)
    saved = path.read_text()
    # A edição era do item apagado; o recriado não tem o que desfazer.
    for op in ("", edited["op"], deleted["op"]):
        with pytest.raises(ce.ConfigItemError, match="nada a desfazer"):
            do(action="restore", id="a", op=op)
    assert path.read_text() == saved
    # E só a última alteração, que é a que a tela mostrou.
    first = do(action="update", id="a", fields={"group": "pt"})
    second = do(action="update", id="a", fields={"group": "es"})
    with pytest.raises(ce.ConfigItemError, match="outra alteração"):
        do(action="restore", id="a", op=first["op"])
    do(action="state", id="a", state="disabled")
    assert do(action="restore", id="a", op=second["op"])["item"]["group"] == "pt"
    # Recriado fora da interface: a exclusão registrada já não vale.
    kept = path.read_text()
    do(action="delete", id="a")
    path.write_text(kept)
    with pytest.raises(ce.ConfigItemError, match="nada a desfazer"):
        do(action="restore", id="a")
    do(action="update", id="a", fields={"group": "br"})
    # Apagado fora da interface: a exclusão não está no histórico.
    path.write_text("")
    with pytest.raises(ce.ConfigItemError, match="nada a desfazer"):
        do(action="restore", id="a")
    # Renomeado: o nome antigo não é um item apagado.
    do(action="add", fields={**old, "name": "b"})
    do(action="update", id="b", fields={"name": "c"})
    with pytest.raises(ce.ConfigItemError, match="nada a desfazer"):
        do(action="restore", id="b")
    assert do(action="restore", id="c")["id"] == "b"


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_copies_of_a_private_file_stay_private(tmp_path):
    config, data = tmp_path / "config", tmp_path / "data"
    config.mkdir()
    data.mkdir()
    path = config / "sources.txt"
    path.write_text("a|https://u:senha@h.test/l|br|\n")
    path.chmod(0o600)
    # O que uma versão anterior deixou aberto.
    backup, audit = config / "sources.txt.bak", data / ce.AUDIT_FILE
    for old in (backup, audit):
        old.write_text("")
        old.chmod(0o644)
    previous = os.umask(0o022)
    try:
        ce.protect_copies(config, data)
        assert (_mode(backup), _mode(audit)) == (0o600, 0o600)
        for old in (backup, audit):
            old.chmod(0o644)
        ce.apply(
            "sources",
            config,
            {"action": "update", "id": "a", "fields": {"group": "pt"}},
            data_dir=data,
        )
        assert "senha" in backup.read_text() and "senha" in audit.read_text()
        assert [_mode(f) for f in (path, backup, audit)] == [0o600] * 3
        backup.unlink()
        audit.unlink()
        path.chmod(0o640)
        ce.apply("sources", config, {"action": "delete", "id": "a"}, data_dir=data)
        # O arquivo mantém a permissão que tinha; as cópias nascem fechadas.
        assert [_mode(f) for f in (path, backup, audit)] == [0o640, 0o600, 0o600]
    finally:
        os.umask(previous)


def test_the_history_is_born_private(tmp_path, monkeypatch):
    """Sem depender do conserto, que só vem depois de o arquivo existir."""
    monkeypatch.setattr(ce.runtime_config, "make_private", lambda _path: None)
    previous = os.umask(0o022)
    try:
        ce.runtime_config.append_private(tmp_path / "novo" / "log", "linha\n")
    finally:
        os.umask(previous)
    assert _mode(tmp_path / "novo" / "log") == 0o600


def test_replacing_keeps_owner_and_group(tmp_path):
    groups = [gid for gid in os.getgroups() if gid != os.getegid()]
    if os.geteuid() == 0:
        owner, group = 12345, 23456
    elif groups:
        owner, group = os.geteuid(), groups[0]
    else:
        pytest.skip("exige root ou um segundo grupo para trocar o do arquivo")
    path = tmp_path / "sources.txt"
    path.write_text("a|https://h.test/l|br|\n")
    path.chmod(0o640)
    os.chown(path, owner, group)
    ce.apply("sources", tmp_path, {"action": "delete", "id": "a"})
    for file, mode in ((path, 0o640), (tmp_path / "sources.txt.bak", 0o600)):
        found = file.stat()
        assert (found.st_uid, found.st_gid, _mode(file)) == (owner, group, mode)


def test_a_group_that_cannot_be_kept_loses_access(tmp_path, monkeypatch):
    path = tmp_path / "sources.txt"
    path.write_text("a|https://h.test/l|br|\n")
    path.chmod(0o664)
    allowed = []

    def fchown(_fd, uid, gid):
        if not allowed or uid != -1:
            raise PermissionError

    monkeypatch.setattr(ce.runtime_config.os, "fchown", fchown)
    ce.runtime_config.replace(path, "novo")
    assert (_mode(path), path.read_text()) == (0o604, "novo")
    path.chmod(0o664)
    allowed.append(True)
    ce.runtime_config.replace(path, "novo")
    assert _mode(path) == 0o664


LEGACY = "velha|https://u:senha@h.test/l|grupo antigo|nota  solta|modo livre|texto"


@pytest.mark.parametrize("queued", ["atual", "anterior"])
def test_a_legacy_seed_comes_back_on_both_machines(tmp_path, monkeypatch, queued):
    host, jobs, data = tmp_path / "host", tmp_path / "jobs", tmp_path / "data"
    sync = crs.config_sync
    monkeypatch.setattr(sync, "is_publish_target", lambda _data: True)
    for config in (host, jobs):
        config.mkdir()
        (config / "discovery_seeds.txt").write_text(f"# topo\n{LEGACY}\n")

    def do(**payload):
        return ce.apply_public(
            "discovery_seeds", host, payload, data_dir=data, record=sync.record_item
        )

    op = do(action="delete", id="velha")["op"]
    assert do(action="restore", id="velha", op=op)["item"]["mode"] == "modo livre"
    if queued == "anterior":
        # Como a fila ficava antes: um ``add`` comum, sem nada que o distinga.
        last = data / sync.PENDING / sync.pending_names(data)[-1]
        change = json.loads(last.read_text())
        keep = ("action", "fields", "state", "reason")
        change["payload"] = {k: v for k, v in change["payload"].items() if k in keep}
        last.write_text(json.dumps(change))
    assert sync.apply_pending(jobs, data) == (2, 0)
    text = (host / "discovery_seeds.txt").read_text()
    assert LEGACY in text
    assert (jobs / "discovery_seeds.txt").read_text() == text
    # Um item novo com esse texto continua recusado.
    fields = dict(zip(("name", "url", "group"), ("n", "https://n.test/", "a b")))
    with pytest.raises(ce.ConfigItemError, match="grupo inválido"):
        do(action="add", fields=fields)
