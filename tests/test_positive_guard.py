"""O volume total pode crescer enquanto some uma fonte inteira."""

import json

import publish_guard as guard


def playlist(folder, urls):
    folder.mkdir(exist_ok=True)
    (folder / "functional.m3u").write_text(
        "#EXTM3U\n" + "".join(f"#EXTINF:-1,TV\n{u}\n" for u in urls)
    )


def test_replacement_does_not_hide_missing_variants(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    playlist(a, ["https://a.invalid:443/1#old", "https://b.invalid/1?token=private"])
    playlist(
        b,
        ["https://A.invalid/1", "https://b.invalid/1?token=new", "https://c.invalid/1"],
    )
    result = guard.evaluate(a, b, limit_pct=10)
    assert result["held"] and result["reason"] == "perda_de_variantes"
    assert result["variants"] == {
        "before": 2,
        "retained": 1,
        "missing": 1,
        "added": 2,
        "missing_pct": 50.0,
    }
    assert "private" not in json.dumps(result)
    assert "+50,0%" in guard.message("r", result)
    assert "Variantes ausentes" in guard.message("r", result)


def test_protect_specific_baseline_only(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    urls = [f"https://a.invalid/{i}" for i in range(12)]
    playlist(a, urls)
    playlist(b, urls[:-1])
    monkeypatch.setenv("IPTV_PROTECT_SNAPSHOT", "previous")
    assert not guard.evaluate(a, b, limit_pct=10, previous_run_id="other")["held"]
    assert guard.evaluate(a, b, limit_pct=10, previous_run_id="previous")["held"]
    playlist(b, urls)
    assert not guard.evaluate(a, b, limit_pct=10, previous_run_id="previous")["held"]
