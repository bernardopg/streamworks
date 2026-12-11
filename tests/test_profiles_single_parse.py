"""AUD-24: `build_profiles` parseia cada arquivo de entrada uma vez só.

Os perfis compartilham as entradas parseadas; estes testes garantem que um
perfil não altera o que o próximo enxerga (atributos e nota da entrada).
"""

from __future__ import annotations

import json

import iptv_pipeline as pip

M3U = """\
#EXTM3U
#EXTINF:-1 tvg-id="globo" tvg-country="BR" group-title="ABERTA",Globo HD
http://example.test/globo.m3u8
#EXTINF:-1 tvg-id="sbt" tvg-country="BR" group-title="ABERTA",SBT HD
http://example.test/sbt.m3u8
#EXTINF:-1 tvg-id="cnn" tvg-country="US" group-title="NEWS",CNN
http://example.test/cnn.m3u8
"""


def _write(env, profiles: list[dict]) -> None:
    (env["current"] / "normalized.m3u").write_text(M3U, encoding="utf-8")
    (env["config"] / "profiles.json").write_text(json.dumps(profiles), encoding="utf-8")


def _profile_text(env, slug: str) -> str:
    return (env["profile_current"] / f"{slug}.m3u").read_text(encoding="utf-8")


def test_build_profiles_parses_each_input_once(project_env, monkeypatch) -> None:
    env = project_env
    _write(
        env,
        [
            {"slug": "a", "include": ["globo"]},
            {"slug": "b", "include": ["sbt"]},
            {"slug": "c", "include": ["cnn"]},
        ],
    )
    calls: list[str] = []
    original = pip.parse_playlist_file

    def counting(path, *args, **kwargs):
        calls.append(str(path))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(pip, "parse_playlist_file", counting)

    report = pip.build_profiles()

    assert len(calls) == 1
    assert [p["entries"] for p in report["profiles"]] == [1, 1, 1]


def test_group_by_country_does_not_leak_into_next_profile(project_env) -> None:
    env = project_env
    _write(
        env,
        [
            {"slug": "por-pais", "include": ["globo"], "group_by": "country"},
            {"slug": "aberta", "include": ["globo"]},
        ],
    )

    pip.build_profiles()

    por_pais = _profile_text(env, "por-pais")
    aberta = _profile_text(env, "aberta")
    assert 'group-title="ABERTA"' not in por_pais
    assert 'group-title="ABERTA"' in aberta


def test_entry_note_follows_each_profile_slug(project_env) -> None:
    # Sem `iptv-notes`, a nota da entrada é o slug do perfil e o `exclude`
    # a enxerga. O slug de um perfil não pode valer para o seguinte.
    env = project_env
    _write(
        env,
        [
            {"slug": "alfa", "include": ["globo"]},
            {"slug": "beta", "include": ["globo"], "exclude": ["alfa"]},
            {"slug": "gama", "include": ["globo"], "exclude": ["gama"]},
        ],
    )

    report = pip.build_profiles()

    entries = {p["slug"]: p["entries"] for p in report["profiles"]}
    assert entries == {"alfa": 1, "beta": 1, "gama": 0}
