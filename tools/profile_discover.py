#!/usr/bin/env python3
"""Profiling standalone de discover_sources().

Uso:
    python3 tools/profile_discover.py [--max-links N] [--workers N] [--output FILE]

Gera relatório cProfile no terminal e salva .prof binário para análise com
snakeviz ou pstats.

Bottlenecks conhecidos (por análise estática):
1. http_text() — bloqueio de I/O HTTP por seed. Já paralelizado via
   ThreadPoolExecutor. Bottleneck real: latência de rede (RTT + transfer).
   Otimização: aumentar workers, reduzir timeout, usar cache TTL agressivo.

2. DISCOVERY_RE.finditer() — regex aplicada sobre HTML inteiro de cada seed.
   Para páginas >1MB o regex scan domina CPU. Otimização: limitar bytes lidos
   (ex: primeiros 512KB), compilar regex uma vez (já feito via módulo global).

3. _discover_extract_links() urlparse loop — chamado por cada URL candidata.
   Para seeds com centenas de hrefs, o loop é O(n). Baixo impacto absoluto.

4. cache_file.read_text / write_text — I/O local por seed. Negligível para
   discos SSD; pode ser gargalo em NFS ou SD card.

5. load_seed_specs() / load_allowlist() — leitura de arquivo e parse linha a
   linha. Chamados uma vez. O(k) onde k = número de seeds/regras. Negligível.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import pstats
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import iptv_pipeline  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Profile discover_sources()")
    parser.add_argument("--max-links", type=int, default=200)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument(
        "--output",
        default="discover_profile.prof",
        help="arquivo .prof para salvar (abrível com snakeviz)",
    )
    parser.add_argument(
        "--top", type=int, default=25, help="linhas no relatório de texto"
    )
    args = parser.parse_args()

    print(
        f"[profile] discover_sources(max_links={args.max_links}, workers={args.workers})",
        flush=True,
    )

    pr = cProfile.Profile()
    pr.enable()
    result = iptv_pipeline.discover_sources(args.max_links, args.workers)
    pr.disable()

    # Relatório de texto — top N funções por tempo cumulativo
    buf = io.StringIO()
    ps = pstats.Stats(pr, stream=buf).sort_stats("cumulative")
    ps.print_stats(args.top)
    print(buf.getvalue())

    # .prof binário para snakeviz / pstats interativo
    pr.dump_stats(args.output)
    print(f"[profile] .prof salvo em: {args.output}")
    print(f"[profile] abrir com: snakeviz {args.output}")
    print(f"[profile] resultado: {result.get('found', 0)} URLs descobertas")


if __name__ == "__main__":
    main()
