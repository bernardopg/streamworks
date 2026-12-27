"""Defeitos achados pelo fuzzing da COV-15, reproduzidos sem o Atheris.

Cada caso falha no código de antes da correção. Os harnesses ficam em
``tools/fuzz/`` e rodam no workflow ``Fuzzing``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import config_entities
import control_room_server as crs
import runtime_settings

ROOT = Path(__file__).resolve().parents[1]


def test_config_harness_knows_every_list() -> None:
    # Uma lista nova em FILES derrubava o alvo com KeyError, e só o workflow
    # de fuzzing via. O módulo não é importado: ele exige o Atheris.
    tree = ast.parse((ROOT / "tools/fuzz/fuzz_config.py").read_text())
    fields = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "FIELDS"
    )
    assert {ast.literal_eval(key) for key in fields.keys} == set(config_entities.FILES)


@pytest.mark.parametrize(
    "pattern",
    ["a\r.*", "a\x0b.*", "a\x0c.*", "a\x1c.*", "a\x85.*", "a .*", "a .*"],
)
def test_filter_with_any_line_break_is_rejected(pattern: str) -> None:
    # Gravado pela UI, "a\r.*" voltava como dois filtros, e o ".*" descartava
    # o catálogo inteiro.
    with pytest.raises(config_entities.ConfigItemError, match="uma linha"):
        config_entities._validate_filter({"pattern": pattern})


@pytest.mark.parametrize("field", ["url", "group"])
def test_source_field_with_carriage_return_is_rejected(field: str) -> None:
    fields = {
        "name": "br-teste",
        "url": "https://lista.test/a.m3u",
        "group": "country/br/community",
        "notes": "",
    }
    fields[field] = fields[field] + "\r# br-extra|https://lista.test/b.m3u"
    with pytest.raises(config_entities.ConfigItemError, match="quebra de linha"):
        config_entities._validate_source(fields)


def test_malformed_ipv6_url_is_a_validation_error() -> None:
    # urlparse levanta ValueError cru; a API só traduz ConfigItemError.
    with pytest.raises(config_entities.ConfigItemError, match="host inválido"):
        config_entities._validate_host({"host": "http://[x", "note": ""})
    with pytest.raises(config_entities.ConfigItemError, match="URL inválida"):
        config_entities._validate_source(
            {"name": "br-a", "url": "http://[x/lista.m3u", "group": "", "notes": ""}
        )


@pytest.mark.parametrize("host", ["cdn.test\n:8080", "cdn.test\n/x"])
def test_host_with_newline_before_port_or_path_is_rejected(host: str) -> None:
    # A porta e o caminho saem depois do strip; o "$" do regex aceitava o
    # "\n" que sobrava no fim, e o host gravado quebrava a linha.
    with pytest.raises(config_entities.ConfigItemError, match="host inválido"):
        config_entities._validate_host({"host": host, "note": "x"})


def test_valid_filter_round_trips_as_one_line() -> None:
    clean = config_entities._validate_filter({"pattern": r"(?i)adulto\s+xxx"})
    line = config_entities._format("filters", clean, "active", "")
    [item] = config_entities.parse_items("filters", line.splitlines())
    assert item.fields == clean


@pytest.mark.parametrize("value", ["1e999", "-1e999", "Infinity", "NaN", float("inf")])
def test_non_finite_numbers_are_rejected_not_raised(value: object) -> None:
    clean, errors = runtime_settings.validate({"IPTV_PRESET_WORKERS": value})
    assert clean == {}
    assert errors == {"IPTV_PRESET_WORKERS": "esperado número finito"}


def test_bad_manifest_line_does_not_break_the_rewrite() -> None:
    relay = crs.HlsRelay()
    relay.refresh = lambda: None  # type: ignore[method-assign]
    manifest = (
        b"#EXTM3U\n"
        b'#EXT-X-KEY:METHOD=AES-128,URI="http://[chave"\n'
        b"#EXTINF:6,\n"
        b"http://[x/seg1.ts\n"
        b"#EXTINF:6,\n"
        b"seg2.ts\n"
    )
    out = relay.rewrite_manifest(manifest, "https://cdn.test/live/index.m3u8")
    lines = out.decode("utf-8").splitlines()
    assert lines[1] == '#EXT-X-KEY:METHOD=AES-128,URI=""'
    assert lines[3] == ""
    assert lines[5] == "/hls-proxy?url=https%3A%2F%2Fcdn.test%2Flive%2Fseg2.ts"
    assert relay.dynamic_urls == {"https://cdn.test/live/seg2.ts"}


def test_quote_in_base_url_stays_encoded_inside_uri_attribute() -> None:
    """Atheris (hls), PR #137: aspa na URL base não fecha o ``URI="…"``."""
    relay = crs.HlsRelay()
    relay.refresh = lambda: None  # type: ignore[method-assign]
    manifest = b'#EXT-X-KEY:METHOD=AES-128,URI="chave.bin"\nseg.ts\n'
    out = relay.rewrite_manifest(manifest, 'https://cdn.test/a"b/index.m3u8')
    key, segment = out.decode("utf-8").splitlines()
    assert key == (
        "#EXT-X-KEY:METHOD=AES-128,"
        'URI="/hls-proxy?url=https%3A%2F%2Fcdn.test%2Fa%22b%2Fchave.bin"'
    )
    assert key.count('"') == 2
    assert segment == "/hls-proxy?url=https%3A%2F%2Fcdn.test%2Fa%22b%2Fseg.ts"


def test_every_external_parser_has_a_harness_in_the_fuzz_workflow() -> None:
    workflow = (ROOT / ".github" / "workflows" / "fuzz.yml").read_text(encoding="utf-8")
    targets = re.search(r"target: \[([^\]]+)\]", workflow).group(1)
    names = [name.strip() for name in targets.split(",")]
    assert names == ["m3u", "epg", "hls", "config"]
    for name in names:
        assert (ROOT / "tools" / "fuzz" / f"fuzz_{name}.py").is_file(), name
        corpus = ROOT / "tools" / "fuzz" / "corpus" / name
        assert any(corpus.iterdir()), name
