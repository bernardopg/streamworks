"""Testes de robustez (fuzzing) do parser M3U.

Gera entradas malformadas, truncadas, com caracteres especiais e estruturas
inválidas. O parser NÃO deve lançar exceção em nenhum caso — deve retornar
lista (possivelmente vazia) sem crashar.

Executar:
    pytest tests/test_fuzzing.py -v --tb=short
"""

from __future__ import annotations

import random
import string
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import iptv_pipeline  # noqa: E402
from iptv_pipeline import SourceSpec, parse_extinf  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BENCH_SRC = SourceSpec("fuzz", "https://fuzz.bench.test/fuzz.m3u", "Fuzz")


def _write_and_parse(tmp_path: Path, content: str) -> list:
    p = tmp_path / "fuzz.m3u"
    p.write_bytes(content.encode("utf-8", errors="replace"))
    return iptv_pipeline.parse_playlist_file(p, _BENCH_SRC)


# ---------------------------------------------------------------------------
# Casos básicos malformados
# ---------------------------------------------------------------------------


class TestMalformedM3U:
    def test_empty_file(self, tmp_path):
        result = _write_and_parse(tmp_path, "")
        assert isinstance(result, list)

    def test_header_only(self, tmp_path):
        result = _write_and_parse(tmp_path, "#EXTM3U\n")
        assert isinstance(result, list)

    def test_no_extm3u_header(self, tmp_path):
        content = "#EXTINF:-1,Canal\nhttps://stream.bench.test/live.m3u8\n"
        result = _write_and_parse(tmp_path, content)
        assert isinstance(result, list)

    def test_extinf_without_url(self, tmp_path):
        content = "#EXTM3U\n#EXTINF:-1,Canal sem URL\n"
        result = _write_and_parse(tmp_path, content)
        assert isinstance(result, list)

    def test_url_without_extinf(self, tmp_path):
        content = "#EXTM3U\nhttps://stream.bench.test/live.m3u8\n"
        result = _write_and_parse(tmp_path, content)
        assert isinstance(result, list)

    def test_duplicate_extinf(self, tmp_path):
        content = (
            "#EXTM3U\n"
            "#EXTINF:-1,Canal A\n"
            "#EXTINF:-1,Canal B\n"
            "https://stream.bench.test/live.m3u8\n"
        )
        result = _write_and_parse(tmp_path, content)
        assert isinstance(result, list)

    def test_binary_garbage(self, tmp_path):
        p = tmp_path / "fuzz.m3u"
        p.write_bytes(bytes(range(256)) * 4)
        result = iptv_pipeline.parse_playlist_file(p, _BENCH_SRC)
        assert isinstance(result, list)

    def test_only_whitespace(self, tmp_path):
        result = _write_and_parse(tmp_path, "   \n\t\n\r\n  \n")
        assert isinstance(result, list)

    def test_very_long_line(self, tmp_path):
        long_attr = "x" * 100_000
        content = f'#EXTM3U\n#EXTINF:-1 tvg-id="{long_attr}",Canal\nhttps://stream.bench.test/a.m3u8\n'
        result = _write_and_parse(tmp_path, content)
        assert isinstance(result, list)

    def test_invalid_url_schemes(self, tmp_path):
        """Parser não filtra esquemas — normalize faz isso. Verifica que não crasha."""
        content = (
            "#EXTM3U\n"
            "#EXTINF:-1,Javascript\njavascript:alert(1)\n"
            "#EXTINF:-1,File\nfile:///etc/passwd\n"
            "#EXTINF:-1,Data\ndata:text/html,<h1>xss</h1>\n"
        )
        result = _write_and_parse(tmp_path, content)
        assert isinstance(result, list)
        # Os esquemas inválidos são filtrados em normalize_playlist, não no parser.
        # Aqui verificamos apenas que o parser não crasha.

    def test_utf8_and_emoji_in_title(self, tmp_path):
        content = (
            "#EXTM3U\n"
            "#EXTINF:-1,Título com acentos 🎬 e emoji ✨,Canal Especial\n"
            "https://stream.bench.test/a.m3u8\n"
        )
        result = _write_and_parse(tmp_path, content)
        assert isinstance(result, list)

    def test_null_bytes(self, tmp_path):
        p = tmp_path / "fuzz.m3u"
        content = b"#EXTM3U\n#EXTINF:-1,Canal\x00com\x00nulo\nhttps://stream.bench.test/a.m3u8\n"
        p.write_bytes(content)
        result = iptv_pipeline.parse_playlist_file(p, _BENCH_SRC)
        assert isinstance(result, list)

    def test_crlf_line_endings(self, tmp_path):
        p = tmp_path / "fuzz.m3u"
        content = b"#EXTM3U\r\n#EXTINF:-1,Canal\r\nhttps://stream.bench.test/a.m3u8\r\n"
        p.write_bytes(content)
        result = iptv_pipeline.parse_playlist_file(p, _BENCH_SRC)
        assert isinstance(result, list)

    def test_mixed_line_endings(self, tmp_path):
        p = tmp_path / "fuzz.m3u"
        content = b"#EXTM3U\r\n#EXTINF:-1,Canal A\nhttps://stream.bench.test/a.m3u8\r\n#EXTINF:-1,Canal B\r\nhttps://stream.bench.test/b.m3u8\n"
        p.write_bytes(content)
        result = iptv_pipeline.parse_playlist_file(p, _BENCH_SRC)
        assert isinstance(result, list)

    def test_latin1_encoding(self, tmp_path):
        p = tmp_path / "fuzz.m3u"
        content = (
            "#EXTM3U\n#EXTINF:-1,Canal Portugu\xeas\nhttps://stream.bench.test/a.m3u8\n"
        )
        p.write_bytes(content.encode("latin-1"))
        result = iptv_pipeline.parse_playlist_file(p, _BENCH_SRC)
        assert isinstance(result, list)


# ---------------------------------------------------------------------------
# Fuzzing de parse_extinf
# ---------------------------------------------------------------------------


class TestParseExtinfFuzzing:
    @pytest.mark.parametrize(
        "line",
        [
            "",
            "#EXTINF",
            "#EXTINF:",
            "#EXTINF:-1",
            "#EXTINF:-1,",
            "#EXTINF:abc,título",
            "#EXTINF:-1 key=,título",
            '#EXTINF:-1 key="unclosed',
            '#EXTINF:-1 a="b" c="d" e="f" g="h" i="j" k="l",título longo',
            "#EXTINF:-1 " + "x" * 10_000 + ",título",
            "#EXTINF:-999999999,Canal",
            "#EXTINF:+inf,Canal",
            "#EXTINF:nan,Canal",
        ],
    )
    def test_parse_extinf_no_crash(self, line):
        attrs, title = parse_extinf(line)
        assert isinstance(attrs, dict)
        assert isinstance(title, str)

    def test_parse_extinf_random_strings(self):
        rng = random.Random(42)
        chars = string.printable + "áéíóúàâêôãõ中文"
        for _ in range(200):
            length = rng.randint(0, 500)
            line = "".join(rng.choice(chars) for _ in range(length))
            attrs, title = parse_extinf(line)
            assert isinstance(attrs, dict), (
                f"parse_extinf retornou tipo inesperado para: {line!r}"
            )
            assert isinstance(title, str)


# ---------------------------------------------------------------------------
# Fuzzing de arquivos M3U aleatórios
# ---------------------------------------------------------------------------


class TestRandomM3UFuzzing:
    def _random_m3u(self, rng: random.Random, n_entries: int) -> str:
        chars = string.printable
        lines = ["#EXTM3U"]
        for _ in range(n_entries):
            # mistura entradas válidas e inválidas
            roll = rng.random()
            if roll < 0.4:
                title = "".join(rng.choice(chars) for _ in range(rng.randint(0, 80)))
                lines.append(f"#EXTINF:-1,{title}")
                lines.append(
                    f"https://stream{rng.randint(0, 999)}.bench.test/live.m3u8"
                )
            elif roll < 0.6:
                lines.append(
                    "".join(rng.choice(chars) for _ in range(rng.randint(0, 200)))
                )
            elif roll < 0.8:
                lines.append(f"#EXTINF:{rng.randint(-9999, 9999)},Canal")
            else:
                lines.append("")
        return "\n".join(lines) + "\n"

    @pytest.mark.parametrize("seed", range(10))
    def test_random_m3u_no_crash(self, seed, tmp_path):
        rng = random.Random(seed)
        n = rng.randint(5, 200)
        content = self._random_m3u(rng, n)
        p = tmp_path / f"fuzz_{seed}.m3u"
        p.write_text(content, encoding="utf-8", errors="replace")
        result = iptv_pipeline.parse_playlist_file(p, _BENCH_SRC)
        assert isinstance(result, list), f"seed={seed}: resultado não é lista"
        for entry in result:
            assert isinstance(entry.url, str), f"seed={seed}: entry.url não é str"
            assert isinstance(entry.title, str), f"seed={seed}: entry.title não é str"
