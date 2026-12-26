"""Contratos pequenos do merge para a execução isolada do mutmut."""

import re
from dataclasses import replace

import iptv_catalog as catalog
import iptv_pipeline as pipeline
import iptv_vod_catalog as vod


def entry():
    return pipeline.Entry(
        "Origem", "", "Grupo", "", "https://vod.invalid/movie/u/p/a.mp4", "Ação"
    )


def test_catalog_key():
    key = catalog.catalog_url_key("HTTPS://VOD.INVALID:443/a?id=1#player")
    assert key.startswith("url:")
    assert key == catalog.catalog_url_key("https://vod.invalid/a?id=1")
    assert key != catalog.catalog_url_key("https://vod.invalid/a?id=2")


def test_first_url(project_env):
    with pipeline._vod_scratch() as db:
        assert pipeline._first_url(db, "ação")
        assert not pipeline._first_url(db, "ação")
        assert pipeline._first_url(db, "outra")
        assert pipeline._first_url(db, "canal-\udcff")


def test_merge_filter():
    a = entry()
    b = replace(a, source="vetada")
    patterns = [re.compile("vetada")]
    for better in (False, True):
        assert pipeline._prefer_origin(a, b, better, patterns)
        assert not pipeline._prefer_origin(b, a, better, patterns)
        assert pipeline._prefer_origin(a, b, better, []) is better


def test_extinf():
    assert pipeline.escape_attr('Olá "TV" \\ teste') == r"Olá \"TV\" \\ teste"
    assert pipeline._unescape_extinf_attr(r"Olá \"TV\" \\ teste") == 'Olá "TV" \\ teste'


def test_vod_lookup():
    assert vod._fold("  AÇÃO  Verão ") == "acao verao"


def test_merge_uses_rendered_metadata_for_both_origins():
    a = entry()
    blocked = replace(a, catalog_extinf="#EXTINF:-1,vetada")
    raw = replace(a, raw_extinf="#EXTINF:-1,vetada")
    patterns = [re.compile(r"(?m)^#EXTINF:-1,vetada$")]
    assert pipeline._filtered_origin(raw, patterns, merged=False)
    assert not pipeline._filtered_origin(raw, patterns, merged=True)
    assert pipeline._prefer_origin(raw, blocked, False, patterns)
    assert not pipeline._prefer_origin(blocked, raw, True, patterns)


def test_vod_source_excludes_private_fields():
    public = dict(
        id="1",
        title="Ação",
        url="https://vod.invalid/a",
        headers={},
        quality="HD",
        audio="PT",
        language="pt",
        source="A",
    )
    assert vod._public_source({**public, "validation": "privada"}) == public


def test_identity_keeps_route_port_query_and_auth_scope():
    raw = "https://u:p@[2001:db8::1]:8080/a?lang=pt#tv"
    identity = catalog.canonicalize_stream_url(f" {raw} ", fingerprint_secret="fixture")
    canonical = "https://[2001:db8::1]:8080/a?lang=pt"
    auth = catalog._fingerprint("u:p", "fixture")
    assert identity == catalog.UrlIdentity(
        raw,
        canonical,
        f"{canonical}|auth={auth}",
        "https://***@[2001:db8::1]:8080/a?lang=pt",
        auth,
    )
    username = catalog.canonicalize_stream_url("http://u@EXAMPLE.invalid:80/")
    assert username.authorization_fingerprint == catalog._fingerprint("u")
    assert username.canonical_url == "http://example.invalid/"
    plain = catalog.canonicalize_stream_url("https://example.invalid/live")
    assert plain.cache_key == plain.raw_url == plain.canonical_url
    assert plain.authorization_fingerprint is None


def test_invalid_and_relative_identity():
    assert (
        catalog.canonicalize_stream_url("https://:8080/a").canonical_url
        == "https://:8080/a"
    )
    raw = "https://vod.invalid:bad/a#tv#extra"
    base = "https://vod.invalid:bad/a"
    assert catalog.canonicalize_stream_url(raw) == catalog.UrlIdentity(
        raw, base, base, "<url-invalida>", None
    )
    for path in ("//vod.invalid/a#tv", "file:a#tv", "local"):
        assert catalog.canonicalize_stream_url(path) == catalog.UrlIdentity(
            path, path, path, "<url-invalida>", None
        )
