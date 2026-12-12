#!/usr/bin/env python3
"""M3-SIZE-BUDGET: recusa snapshot que se aproxima do teto do cliente.

O Android recusa qualquer snapshot acima de 64 MiB
(``PUBLISHED_SNAPSHOT_MAX_BYTES``). Sem medir do lado produtor, o catálogo
cresce até o dia em que todos os dispositivos param de sincronizar de uma vez —
e o run que estourou o limite já foi publicado.

Mede os bytes reais do payload que o endpoint entregaria, avisa em 48 MiB e
falha em 56 MiB, deixando margem para reagir antes do teto real.

Uso:
    python tools/check_snapshot_budget.py                # snapshot publicado
    python tools/check_snapshot_budget.py --json out.json  # payload de fixture
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

MIB = 1024 * 1024


def measure(payload: object) -> int:
    """Bytes do payload exatamente como ``json_response`` o serializa."""
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def classify(size: int, warn: int, block: int) -> str:
    if size >= block:
        return "over_budget"
    if size >= warn:
        return "warning"
    return "ok"


def main(argv: list[str] | None = None) -> int:
    from control_room_server import (
        SNAPSHOT_BUDGET_BLOCK_BYTES,
        SNAPSHOT_BUDGET_WARN_BYTES,
        SNAPSHOT_CLIENT_MAX_BYTES,
    )

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        help="mede um payload já serializado em vez do snapshot publicado",
    )
    parser.add_argument("--warn-bytes", type=int, default=SNAPSHOT_BUDGET_WARN_BYTES)
    parser.add_argument("--block-bytes", type=int, default=SNAPSHOT_BUDGET_BLOCK_BYTES)
    args = parser.parse_args(argv)

    if args.json is not None:
        payload = json.loads(args.json.read_text(encoding="utf-8"))
        size = measure(payload)
        run_id = ""
        channels = 0
    else:
        from control_room_server import ChannelStore

        # O store não é singleton: o servidor cria o dele em main(). Aqui uma
        # instância própria basta, porque a leitura é do snapshot em disco.
        budget = ChannelStore().catalog_snapshot_budget()
        if not budget.get("available"):
            print(
                "snapshot publicado indisponível: nada a medir "
                "(o gate só vale depois de um run publicado)"
            )
            return 0
        size = int(budget["bytes"])
        run_id = str(budget.get("run_id", ""))
        channels = int(budget.get("channels", 0))

    from iptv_number_format import fmt_decimal, fmt_int

    state = classify(size, args.warn_bytes, args.block_bytes)
    # AUD-47: o veredito vai para o Telegram pelo watchdog; sai no formato
    # pt-BR ("62,3 MiB · 135.783 canais"), não "62.3 MiB · 135783 canais".
    detail = f"{fmt_decimal(size / MIB)} MiB"
    if run_id:
        detail += f" · run {run_id} · {fmt_int(channels)} canais"
    limit = (
        f"aviso {fmt_decimal(args.warn_bytes / MIB, 0)} MiB, "
        f"bloqueio {fmt_decimal(args.block_bytes / MIB, 0)} MiB, "
        f"cliente {fmt_decimal(SNAPSHOT_CLIENT_MAX_BYTES / MIB, 0)} MiB"
    )

    if state == "over_budget":
        print(
            f"snapshot acima do orçamento: {detail} ({limit})",
            file=sys.stderr,
        )
        return 1
    if state == "warning":
        # Aviso não reprova: o objetivo é dar tempo de reagir, não travar a
        # publicação quando o catálogo ainda funciona nos clientes.
        print(f"snapshot em zona de aviso: {detail} ({limit})")
        return 0
    print(f"snapshot dentro do orçamento: {detail} ({limit})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
