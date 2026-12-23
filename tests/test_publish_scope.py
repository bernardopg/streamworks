"""A revisão territorial não pode esconder perdas por rede ou por troca de edição."""

import hashlib
from pathlib import Path

import iptv_pipeline as pipeline
import publish_guard as guard
import pytest

URL = "https://test.invalid/video"
KEEP = "https://test.invalid/local"
TITLE = "Estação, Centro"
KEY = pipeline._variant_country_key(URL, TITLE)
URL_KEY = hashlib.sha256(URL.encode()).hexdigest()


def write(path: Path, entries):
    path.write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 group-title="Música" tvg-name="Canal, especial",{title}\n{url}\n'
            for url, title in entries
        )
    )


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    write(old / guard.PUBLISHED_FILE, [(URL, TITLE + " • Música"), (KEEP, "Local")])
    write(new / guard.PUBLISHED_FILE, [(KEEP, "Local")])
    write(new / guard.POOL_FILE, [(KEEP, "Local")])
    review = tmp_path / "variant_exclusions.txt"
    review.write_text(f"# revisão\n{KEY}\n")
    (new / "scope_excluded.txt").write_text(f"{KEY}|{URL_KEY}\n")
    monkeypatch.setenv("IPTV_PROTECT_SNAPSHOT", "previous")
    return old, new, review


def check(catalog, limit=1):
    old, new, review = catalog
    return guard.evaluate(
        old, new, previous_run_id="previous", limit_pct=limit, exclusions_path=review
    )


def test_only_verified_scope_exit_is_discounted(catalog):
    result = check(catalog)
    assert result["held"] is False
    assert result["published"]["before"] == 2
    assert result["variants"]["missing"] == 1
    assert result["scope"] == {
        "excluded": 1,
        "eligible": 1,
        "missing": 0,
        "drop_pct": 0.0,
    }
    assert "Exclusões territoriais revisadas: 1" in guard.message("daily", result)
    assert URL not in str(result) and KEY not in str(result)


@pytest.mark.parametrize(
    "case",
    [
        "acquisition",
        "validation",
        "changed-title",
        "changed-url",
        "changed-review",
        "no-review",
        "empty",
        "missing-pool",
        "bad-line",
        "duplicate",
    ],
)
def test_fail_closed(catalog, case):
    old, new, review = catalog
    proof = new / guard.SCOPE_EXCLUDED_FILE
    if case == "acquisition":
        proof.unlink()
    elif case == "validation":
        write(new / guard.POOL_FILE, [(URL, TITLE), (KEEP, "Local")])
    elif case == "changed-title":
        write(old / guard.PUBLISHED_FILE, [(URL, TITLE + " • Outra"), (KEEP, "Local")])
    elif case == "changed-url":
        proof.write_text(f"{KEY}|{'0' * 64}\n")
    elif case == "changed-review":
        review.write_text(f"{'0' * 64}\n")
    elif case == "no-review":
        review.unlink()
    elif case == "empty":
        write(new / guard.PUBLISHED_FILE, [])
    elif case == "missing-pool":
        (new / guard.POOL_FILE).unlink()
    elif case == "bad-line":
        proof.write_text(f"{KEY}|{URL_KEY}|extra\n")
    else:
        write(
            old / guard.PUBLISHED_FILE, [(URL, TITLE), (URL, "Local"), (KEEP, "Local")]
        )
    assert check(catalog)["held"]


def test_new_variant_does_not_replace_lost_local_in_strict_mode(catalog, monkeypatch):
    old, new, _ = catalog
    write(
        old / guard.PUBLISHED_FILE,
        [(URL, TITLE), (KEEP, "Local"), (KEEP + "-2", "Local 2")],
    )
    write(new / guard.PUBLISHED_FILE, [(KEEP, "Local"), (KEEP + "-3", "Local 3")])
    result = check(catalog, 50)
    assert result["held"] and result["reason"] == "perda_de_variantes"
    assert result["scope"]["missing"] == 1
    monkeypatch.delenv("IPTV_PROTECT_SNAPSHOT")
    assert check(catalog, 50)["held"] is False
    assert check(catalog, 49)["held"] is True
