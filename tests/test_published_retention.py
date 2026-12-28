"""O canal que está no ar só sai com prova: dois testes ou a carência inteira.

Em 2026-12-24 o daily perdeu 2.338 itens que estavam publicados: metade saiu por
falta de sinal de país e 724 por um único teste ruim. Dados sintéticos.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import iptv_fetch_health as health
import iptv_pipeline as p
import publish_guard as guard
import pytest

BASE = "https://canal.invalid/"


def entry(path: str, title: str = "Canal", **attrs: str) -> p.Entry:
    return p.Entry("lista", "", "", "", BASE + path, title, attrs)


def write(path: Path, entries) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#EXTM3U\n" + "".join(f"{p.render_extinf(e)}\n{e.url}\n" for e in entries),
        encoding="utf-8",
    )


def publish(entries, run_id: str = "no-ar") -> None:
    write(p.SNAPSHOTS_DIR / run_id / guard.PUBLISHED_FILE, entries)
    p.CURRENT_SNAPSHOT_POINTER.write_text(
        json.dumps({"run_id": run_id, "started_at": f"{date.today()}T04:00:00Z"})
    )


@pytest.fixture
def staging(project_env, monkeypatch):
    current = project_env["tmp"] / ".staging" / "run" / "current"
    current.mkdir(parents=True)
    monkeypatch.setattr(p, "CURRENT_DIR", current)
    monkeypatch.setattr(p, "country_scope", lambda: frozenset({"br", "us-sports"}))
    return current


# ── país e prazo ───────────────────────────────────────────────────────────


def test_unknown_country_on_air_stays_without_being_promoted(staging):
    known = entry("sem-pais", "Canal Sintético")
    stranger = entry("novo", "Outro Sintético")
    foreign = entry("fora", "Radio de Madrid", **{"tvg-country": "ES"})
    publish([known, foreign])
    write(staging / "master.m3u", [known, stranger, foreign])

    p.normalize_playlist(scope="linear")

    text = (staging / "normalized.m3u").read_text()
    assert known.url in text
    assert stranger.url not in text and foreign.url not in text
    assert "tvg-country" not in text


@pytest.mark.parametrize(
    ("raw", "days"), [(None, 7), ("", 7), ("lixo", 7), ("30", 30), ("-2", 0)]
)
def test_carry_window_comes_from_the_environment(monkeypatch, raw, days):
    monkeypatch.delenv("IPTV_LINEAR_CARRY_DAYS", raising=False)
    if raw is not None:
        monkeypatch.setenv("IPTV_LINEAR_CARRY_DAYS", raw)
    assert p._linear_carry_days() == days
    since = date(2026, 12, 1)
    for age, kept in ((days, True), (days + 1, False)):
        today = date.fromordinal(since.toordinal() + age)
        assert bool(list(p._retain_linear([], [entry("a")], since, today))) is kept


def test_country_of_another_scope_is_not_carried():
    today = date.today()
    foreign = entry("a", **{"tvg-country": "FR"})
    assert not list(p._retain_linear([], [foreign], today, today))
    # Sem país no ar não há o que herdar para a entrada nova.
    fresh = entry("b")
    assert list(p._retain_linear([fresh], [entry("b")], today, today)) == [fresh]
    assert "iptv-retained-since" not in fresh.attrs


def test_country_from_the_source_group_survives_the_published_label(staging):
    """O grupo da publicação ("Geral") não diz o país; o da fonte dizia."""
    local = entry("jornal", "Jornal Sintético • Geral")
    local.attrs |= {"group-title": "Geral", "iptv-group-raw": "BR | Current Affairs"}
    publish([local])
    write(staging / "master.m3u", [])

    p.normalize_playlist(scope="linear")

    text = (staging / "normalized.m3u").read_text()
    assert local.url in text and 'tvg-country="BR"' in text
    assert 'iptv-group-raw="BR | Current Affairs"' in text


def test_another_source_calling_it_foreign_is_a_conflict_not_a_proof(staging):
    local = entry("globo", "Globo ES", **{"group-title": "Brasil"})
    relabeled = entry("globo", "Globo ES", **{"tvg-id": "globo-es"})
    unlabeled = entry("natal?token=2", "TV Sintética")
    publish([local, entry("natal?token=2#x", "TV Sintética")])
    write(
        staging / "master.m3u",
        [relabeled, unlabeled, entry("x", "Radio Y", **{"tvg-country": "ES"})],
    )

    p.normalize_playlist(scope="linear")

    text = (staging / "normalized.m3u").read_text()
    # Fica a cópia que já estava no ar, com o país dela.
    assert local.url in text and 'tvg-id="globo-es"' not in text
    assert unlabeled.url in text
    assert BASE + "x" not in text


def test_auto_block_does_not_drop_a_channel_on_air_without_a_test(staging):
    """O bloqueio automático tirava o canal antes do teste que provaria a morte."""
    auto = p.Entry("lista", "", "", "", "http://auto.invalid/ar", "Canal BR", {})
    manual = p.Entry("lista", "", "", "", "http://manual.invalid/ar", "Canal BR", {})
    fresh = p.Entry("lista", "", "", "", "http://auto.invalid/novo", "Canal BR", {})
    publish([auto, manual])
    write(staging / "master.m3u", [auto, manual, fresh])
    (p.CONFIG_DIR / "blocked_hosts.txt").write_text(
        f"auto.invalid  # auto: colapso 238->9 ({p.BLOCKED_SCOPE_LIVE})\n"
        "manual.invalid\n"
    )

    p.normalize_playlist(scope="linear")

    text = (staging / "normalized.m3u").read_text()
    assert auto.url in text
    assert manual.url not in text and fresh.url not in text


def test_reviewed_foreign_copy_leaves_with_proof(staging, project_env, tmp_path):
    """A revisão usa o título que está no ar, mesmo que a fonte nova traga outro."""
    radio = entry("radio", "Radio Record Deep • Brasil", **{"group-title": "Brasil"})
    declared = entry("rocha", "Radio Rocha", **{"tvg-country": "GI"})
    kept = entry("bom", "Canal Bom", **{"tvg-country": "BR"})
    publish([radio, declared, kept])
    write(
        staging / "master.m3u",
        [entry("radio", "Радио Рекорд Deep", **{"tvg-country": "RU"}), kept],
    )
    reviewed = p.CONFIG_DIR / "variant_exclusions.txt"
    reviewed.write_text(
        p._variant_country_key(radio.url, "Radio Record Deep")
        + "\n"
        + p._variant_country_key(declared.url, declared.title)
        + "\n"
    )

    p.normalize_playlist(scope="linear")

    text = (staging / "normalized.m3u").read_text()
    assert radio.url not in text and declared.url not in text
    write(staging / guard.PUBLISHED_FILE, [kept])
    result = guard.evaluate(
        p.SNAPSHOTS_DIR / "no-ar",
        staging,
        limit_pct=1,
        exclusions_path=reviewed,
    )
    assert result["scope"]["excluded"] == 2
    assert result["held"] is False


# ── filme que ainda está na lista de canais ────────────────────────────────


def _vod(path: str, title: str, **attrs: str) -> p.Entry:
    return entry(path, title, **{"tvg-type": "movie", "group-title": "Geral", **attrs})


def _serve(*films: p.Entry) -> None:
    """Publica um VOD com estes filmes, como o job semanal faria."""
    folder = p.CURRENT_SNAPSHOT_POINTER.parent
    database = folder / "vod-snapshots" / "vod-1" / "vod.db"
    database.parent.mkdir(parents=True)
    p.build_vod_database(films, database, run_id="vod-1")
    digest = hashlib.sha256(database.read_bytes()).hexdigest()
    (folder / "vod-current.json").write_text(
        json.dumps({"run_id": "vod-1", "sha256": {"vod.db": digest}})
    )


def test_film_stays_with_the_channels_until_the_vod_serves_it(staging, monkeypatch):
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    served = _vod("1.mp4", "O Macaco Aventuras no Mar")
    waiting = _vod("2.mp4", "Filme Sem Fonte")
    fresh = _vod("3.mp4", "Filme Novo")
    publish([served, waiting])
    # O catálogo traz o título completo e com pontuação.
    _serve(_vod("1.mp4", "George, O Macaco: Aventuras no Mar"))
    write(staging / "master.m3u", [fresh])

    p.normalize_playlist(scope="linear")

    text = (staging / "normalized.m3u").read_text()
    assert waiting.url in text
    assert served.url not in text and fresh.url not in text


# ── segundo teste ──────────────────────────────────────────────────────────


def validate(staging, monkeypatch, verdicts, entries, *, cache=False):
    """Roda a validação com vereditos por URL; devolve quantas sondas cada uma teve."""
    calls: dict[str, int] = {}

    def probe(url, timeout, user_agent, **_kwargs):
        name = url.removeprefix(BASE)
        calls[name] = calls.get(name, 0) + 1
        answers = verdicts.get(name, [(True, "http=200")])
        answer = answers[min(calls[name], len(answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(p, "validate_stream", probe)
    write(staging / "normalized.m3u", entries)
    p.validate_playlist(
        staging / "normalized.m3u", timeout=5, workers=2, use_cache=cache
    )
    published = (staging / guard.PUBLISHED_FILE).read_text()
    return calls, {e.url.removeprefix(BASE) for e in entries if e.url in published}


def test_published_failure_gets_a_second_test_and_leaves_proof(staging, monkeypatch):
    dead = (False, "http_4xx: http=404")
    names = ["bom", "voltou", "morto", "duvida", "quebrou", "novo"]
    entries = [entry(name, f"Canal {name}") for name in names]
    entries[1].extra.append("#EXTVLCOPT:http-referrer=https://pagina.invalid/")
    publish(entries[:-1])

    calls, published = validate(
        staging,
        monkeypatch,
        {
            "voltou": [dead, (True, "http=200")],
            "morto": [dead],
            "duvida": [dead, (False, "timeout")],
            "quebrou": [dead, RuntimeError("falhou")],
            "novo": [dead],
        },
        entries,
    )

    # Só quem está no ar ganha a segunda sonda; o resto cai na primeira.
    assert calls == {
        "bom": 1,
        "voltou": 2,
        "morto": 2,
        "duvida": 2,
        "quebrou": 2,
        "novo": 1,
    }
    # O segundo teste inconclusivo não é prova: a histerese segura.
    assert published == {"bom", "voltou", "duvida", "quebrou"}
    proof = (staging / guard.CONFIRMED_DEAD_FILE).read_text().split()
    assert proof == [guard._identity(BASE + "morto").hex()]


def test_notice_slate_on_air_is_read_again_instead_of_probed(staging, monkeypatch):
    """A sonda ativa aprovaria a placa: ela abre e decodifica."""
    slate = (False, "[http] failure=content_invalid; notice_slate=teste")
    names = ["fica", "volta", "nova"]
    entries = [entry(name, f"Canal {name}") for name in names]
    publish(entries[:2])
    reread: list[list[str]] = []

    def recheck(found, _timeout):
        reread.append(sorted(e.url.removeprefix(BASE) for e in found))
        return {BASE + "fica"}

    monkeypatch.setattr(p, "_recheck_notice_slates", recheck)
    calls, published = validate(
        staging,
        monkeypatch,
        {name: [slate, (True, "http=200")] for name in names},
        entries,
    )

    # Quem não estava no ar sai na primeira leitura.
    assert reread == [["fica", "volta"]]
    assert calls == {"fica": 1, "volta": 2, "nova": 1}
    assert published == {"volta"}
    proof = (staging / guard.NOTICE_SLATE_FILE).read_text().split()
    assert proof == [guard._identity(BASE + "fica").hex()]
    assert (staging / guard.CONFIRMED_DEAD_FILE).read_text() == ""


def test_grace_starts_from_what_is_on_air_and_its_end_is_proof(staging, monkeypatch):
    """O run retido grava outro estado; quem está no ar não pode cair por isso."""
    slow = entry("lento", "Canal lento")
    publish([slow])
    assert not p.FUNCTIONAL_GRACE_PATH.exists()
    for run in range(p.DEFAULT_FUNCTIONAL_GRACE_RUNS + 1):
        _, published = validate(
            staging, monkeypatch, {"lento": [(False, "timeout")]}, [slow]
        )
        expired = run == p.DEFAULT_FUNCTIONAL_GRACE_RUNS
        assert bool(published) is not expired
        assert bool((staging / guard.CONFIRMED_DEAD_FILE).read_text()) is expired


def test_untested_expiry_is_not_a_proven_death():
    skipped = [(entry("x"), False, "[circuit-breaker] host=x down")]
    dead: set[str] = set()
    for _ in range(p.DEFAULT_UNTESTED_GRACE_RUNS + 1):
        published, _ = p._apply_functional_hysteresis(skipped, {BASE + "x"}, dead)
    assert not published and not dead


# ── trava ──────────────────────────────────────────────────────────────────


@pytest.fixture
def snapshots(tmp_path):
    def build(total: int, dead: int, lost: int = 0):
        old, new = tmp_path / "old", tmp_path / "new"
        entries = [entry(str(i), f"Canal {i}") for i in range(total)]
        write(old / guard.PUBLISHED_FILE, entries)
        write(new / guard.PUBLISHED_FILE, entries[dead + lost :])
        write(new / guard.POOL_FILE, entries[lost:])
        guard.write_confirmed_dead(new, [e.url for e in entries[lost : lost + dead]])
        return guard.evaluate(old, new, limit_pct=1)

    return build


def test_proven_deaths_do_not_hold_the_daily(snapshots):
    result = snapshots(100, 8)
    assert result["held"] is False
    assert result["dead"] == {
        "confirmed": 8,
        "limit_pct": 10.0,
        "accepted": True,
        "eligible": 92,
        "missing": 0,
        "drop_pct": 0.0,
    }
    assert "Mortes confirmadas por reteste: 8 • perdas elegíveis: 0 de 92" in (
        guard.message("run", result)
    )


def test_unproven_losses_still_hold_beside_proven_ones(snapshots):
    result = snapshots(100, 5, lost=3)
    assert result["held"] is True
    assert result["dead"]["missing"] == 3


def test_mass_death_is_not_discounted(snapshots, monkeypatch):
    result = snapshots(100, 11)
    assert result["held"] is True and result["dead"]["accepted"] is False
    assert "acima do teto de 10,0%, não descontadas" in guard.message("run", result)
    monkeypatch.setenv("IPTV_PUBLISH_MAX_DEAD_PCT", "0")
    assert snapshots(100, 1)["dead"]["accepted"] is False


def test_malformed_proof_is_ignored(tmp_path):
    assert guard._confirmed_dead(tmp_path) == set()
    (tmp_path / guard.CONFIRMED_DEAD_FILE).write_text("lixo\n" + "a" * 64 + "\n")
    assert guard._confirmed_dead(tmp_path) == {bytes.fromhex("a" * 64)}


# ── fonte esvaziada ────────────────────────────────────────────────────────


def row(name: str, status: str, lines: int, origin: str = "") -> dict:
    return {"name": name, "status": status, "lines": lines, "recovered_from": origin}


def test_large_source_that_emptied_is_reported_even_from_cache():
    before = [
        row(name, "ok", 10_000)
        for name in ("cache", "sumiu", "encolheu", "instavel", "igual", "vence")
    ] + [row("pequena", "ok", 50), {"name": "sem", "lines": "x"}]
    state = {name: {"class": health.PERMANENT} for name in ("cache", "vence")}
    found = health.emptied(
        [
            row("cache", "recovered", 10_000, "2026-12-20"),
            row("vence", "recovered", 10_000, "2026-12-17"),
            row("sumiu", "fail", 0),
            row("encolheu", "ok", 4_000),
            row("instavel", "recovered", 10_000, "2026-12-23"),
            row("igual", "ok", 9_000),
            row("pequena", "fail", 0),
        ],
        before,
        state,
        "2026-12-24",
        7,
    )
    assert [item["name"] for item in found] == ["cache", "encolheu", "sumiu", "vence"]
    text = health.emptied_message(found)
    assert "cache (10000 → 0 linhas, no ar pelo cache por mais 3 dias)" in text
    assert text.endswith("sumiu (10000 → 0 linhas) e mais 1")
    assert "que vence hoje" in health.emptied_message(found[3:])


@pytest.mark.parametrize(
    ("origin", "text"),
    [("2026-12-18", "por mais 1 dia)"), ("mirror", "no ar pelo cache)")],
)
def test_cache_deadline_text(origin, text):
    found = health.emptied(
        [row("a", "recovered", 5_000, origin)],
        [row("a", "ok", 5_000)],
        {"a": {"class": health.PERMANENT}},
        "2026-12-24",
        7,
    )
    assert text in health.emptied_message(found)


def test_emptied_source_reaches_the_daily_alert(project_env):
    today = "2026-12-24"
    rows = [row("grande", "fail", 0), row("outra", "ok", 9_000)]
    assert p._emptied_sources(rows, today) == []
    for day in ("2026-12-22", "2026-12-23"):
        path = project_env["reports"] / day / "fetch.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps([row("grande", "ok", 3_000), rows[1]]))
    emptied = p._emptied_sources(rows, today)
    assert [item["name"] for item in emptied] == ["grande"]
    performance = p._performance_summary(
        today=today,
        metrics={},
        history=[],
        source_health={"fetch_total": 2, "emptied_sources": emptied},
    )
    alert = next(a for a in performance["alerts"] if a["code"] == "source_emptied")
    assert alert["level"] == "critical" and "grande" in alert["message"]
    emptied[0]["share_pct"] = 5.0
    performance = p._performance_summary(
        today=today,
        metrics={},
        history=[],
        source_health={"fetch_total": 2, "emptied_sources": emptied},
    )
    assert performance["alerts"][-1]["level"] == "warning"


def test_fresh_channel_inherits_country_without_inventing_state():
    today = date.today()
    fresh = entry("canal")
    old = entry("canal", **{"tvg-country": "BR"})
    (result,) = p._retain_linear([fresh], [old], today, today)
    assert result.attrs == {
        "tvg-country": "BR",
        "iptv-retained-since": today.isoformat(),
    }


def test_second_probe_replaces_negative_cache(staging, monkeypatch):
    channel = entry("voltou")
    publish([channel])
    calls, listed = validate(
        staging,
        monkeypatch,
        {"voltou": [(False, "http=404"), (True, "http=200")]},
        [channel],
        cache=True,
    )
    assert calls == {"voltou": 2} and listed == {"voltou"}
    cached = p.ValidationCache().get(channel.url)
    assert cached and cached[0] and p.PUBLISHED_RETRY_MARKER in cached[1]
