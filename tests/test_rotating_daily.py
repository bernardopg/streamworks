from datetime import date
import iptv_pipeline as p


def entry(name="Rádio A", country="BR", path="a"):
    return p.Entry(
        "radio",
        "",
        "",
        "",
        "https://example.invalid/" + path,
        name,
        {"tvg-country": country, "tvg-state": "PE"},
    )


def test_retention_exact_and_bounded():
    old = entry()
    result = list(p._retain_linear([], [old], date(2026, 12, 20), date(2026, 12, 23)))
    assert result == [old]
    assert old.attrs["iptv-retained-since"] == "2026-12-20"
    assert not list(p._retain_linear([], [old], date(2026, 12, 26), date(2026, 12, 28)))
    old.attrs["iptv-retained-since"] = "invalid"
    assert not list(p._retain_linear([], [old], date.today(), date.today()))


def test_metadata_requires_matching_edition():
    today = date.today()
    live = entry(country="")
    live.attrs.clear()
    assert list(p._retain_linear([live], [entry()], today, today)) == [live]
    assert live.attrs["tvg-country"] == "BR" and live.attrs["tvg-state"] == "PE"
    for changed in [entry("Outro", ""), entry(country="RU"), entry(country="BR")]:
        before = changed.attrs.copy()
        assert list(p._retain_linear([changed], [entry()], today, today)) == [changed]
        assert changed.attrs == before
    for reject in [entry(country="US"), entry(country="FR"), entry(country="")]:
        assert not list(p._retain_linear([], [reject], today, today))
    assert list(p._retain_linear([], [entry("NBA TV", "US")], today, today))


def test_daily_previous_snapshot(tmp_path, monkeypatch):
    import json

    pointer = tmp_path / "current.json"
    monkeypatch.setattr(p, "CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr(p, "SNAPSHOTS_DIR", tmp_path)

    def read():
        return list(p._daily_retention([], "2026-12-23"))

    assert not read()
    pointer.write_text(json.dumps({"run_id": "prior"}))
    assert not read()
    prior = tmp_path / "prior"
    prior.mkdir()
    (prior / "functional.m3u").write_text(
        "#EXTM3U\n" + p.render_extinf(entry()) + "\n" + entry().url + "\n"
    )
    assert not read()
    pointer.write_text(
        json.dumps({"run_id": "prior", "started_at": "2026-12-22T03:00:00Z"})
    )
    assert read()[0].attrs["iptv-retained-since"] == "2026-12-22"


def test_daily_proof_is_fresh_and_only_for_scope(tmp_path, monkeypatch):
    current = tmp_path / ".staging" / "stage" / "current"
    current.mkdir(parents=True)
    for key in ("CONFIG_DIR", "REPORTS_DIR", "NORMALIZED_DIR", "SNAPSHOTS_DIR"):
        monkeypatch.setattr(p, key, tmp_path, raising=False)
    monkeypatch.setattr(p, "CURRENT_DIR", current)
    monkeypatch.setattr(p, "CURRENT_SNAPSHOT_POINTER", tmp_path / "no.json")
    monkeypatch.setattr(p, "country_scope", lambda: frozenset({"br", "us-sports"}))
    monkeypatch.setattr(p, "load_filters", lambda: [])
    monkeypatch.setattr(p, "load_blocked_hosts", lambda **kw: set())
    monkeypatch.setattr(p, "expire_blocked_hosts", lambda: [])
    other = entry("Radio de Madrid", "ES", "b")
    other.attrs.pop("tvg-state")
    (current / "master.m3u").write_text(
        "#EXTM3U\n"
        + "".join(p.render_extinf(e) + "\n" + e.url + "\n" for e in (entry(), other))
    )
    key = p._variant_country_key(other.url, other.title)
    review = tmp_path / "variant_exclusions.txt"
    review.write_text(key + "\n")
    proof = current / p.publish_guard.SCOPE_EXCLUDED_FILE
    p.normalize_playlist(scope="linear")
    assert proof.read_text().startswith(key + "|")
    assert entry().url in (current / "normalized.m3u").read_text()
    review.unlink()
    p.normalize_playlist(scope="linear")
    assert not proof.read_text()
