#!/usr/bin/env python3
"""Repassa aos jobs agendados o ``environment:`` do docker compose.

O daemon ``cron`` do Debian inicia cada job com um ambiente limpo: só valem as
variáveis do próprio crontab. Os scripts de ``tools/ci`` compensam relendo o
``.env``, mas com isso o ``environment:`` do serviço (inclusive o
``compose.override.yml`` de cada host) nunca chegava aos jobs. No homelab, o
override fixava 24 workers e fator de in-flight 2 para caber em 2 núcleos e no
NAT do roteador; os dailies seguiam com os 56 workers e 224 conexões do
``.env``, e o pico de timeouts derrubou a playlist publicada de ~38 mil para
~11 mil streams.

Na subida do contêiner, ``snapshot`` grava só as chaves cujo valor difere do
``.env``, ou seja, as que o compose sobrescreveu. ``tools/ci/load_env.sh`` lê o
``.env`` e reaplica esse arquivo por cima, a mesma precedência do compose
(``environment:`` vence ``env_file:``). As demais chaves continuam vindo do
``.env`` lido a cada run, então editá-lo segue valendo sem recriar o contêiner,
desde que a chave não esteja sobrescrita no compose.
"""

from __future__ import annotations

import argparse
import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

DEFAULT_OUT = Path("/run/streamworks/container-env.sh")

# Variáveis da sessão de shell ou do usuário que roda o processo. Não são
# configuração: o cron e o ``su`` definem as suas, e copiá-las de root para
# os jobs do usuário ``streamworks`` estaria errado.
SESSION_KEYS = frozenset(
    {
        "_",
        "HOME",
        "HOSTNAME",
        "LOGNAME",
        "MAIL",
        "OLDPWD",
        "PATH",
        "PWD",
        "SHELL",
        "SHLVL",
        "TERM",
        "USER",
    }
)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Lê o .env exatamente como os scripts o leem (``set -a; . arquivo``) e
# devolve as variáveis exportadas em pares separados por NUL. Só builtins:
# o bash roda sem PATH.
_DUMP_SCRIPT = (
    'set -a; . "$1" || exit 1; set +a; '
    'for _sw_key in $(compgen -e); do printf "%s\\0%s\\0" "$_sw_key" "${!_sw_key}"; done'
)


def read_dotenv(path: Path) -> dict[str, str]:
    """Variáveis que ``set -a; . path`` exporta, num shell sem ambiente."""
    if not path.is_file():
        return {}
    bash = shutil.which("bash") or "/bin/bash"
    result = subprocess.run(  # noqa: S603 - argv fixo, sem shell do chamador
        [bash, "-c", _DUMP_SCRIPT, "container_env", str(path)],
        env={},
        capture_output=True,
        check=True,
    )
    fields = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    values: dict[str, str] = {}
    for key, value in zip(fields[0::2], fields[1::2], strict=False):
        if key and key not in SESSION_KEYS:
            values[key] = value
    return values


def compose_overrides(
    environ: Mapping[str, str], dotenv: Mapping[str, str]
) -> dict[str, str]:
    """Chaves do processo que o ``.env`` não explica: vieram do compose."""
    return {
        key: value
        for key, value in environ.items()
        if key not in SESSION_KEYS and _NAME.fullmatch(key) and dotenv.get(key) != value
    }


def render(overrides: Mapping[str, str]) -> str:
    lines = [
        "# Gerado por tools/ci/container_env.py na subida do contêiner.",
        "# Variáveis do environment: do compose que diferem do .env; lido por",
        "# tools/ci/load_env.sh depois do .env. Não edite: é regravado a cada subida.",
    ]
    lines.extend(
        f"export {key}={shlex.quote(overrides[key])}" for key in sorted(overrides)
    )
    return "\n".join(lines) + "\n"


def write_snapshot(content: str, out: Path, owner: str | None = None) -> None:
    """Grava atomicamente com modo 0600; ``owner`` passa a ser o dono."""
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out.name}.", dir=out.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp, 0o600)
        if owner:
            entry = pwd.getpwnam(owner)
            os.chown(tmp, entry.pw_uid, entry.pw_gid)
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot", help="grava as sobrescritas do compose")
    snap.add_argument("--env-file", type=Path, required=True)
    snap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    snap.add_argument("--owner", help="usuário dono do arquivo (quando roda como root)")
    args = parser.parse_args(argv)

    try:
        dotenv = read_dotenv(args.env_file)
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode("utf-8", errors="replace").strip()
        print(f"container_env: falha ao ler {args.env_file}: {stderr}", file=sys.stderr)
        return 1
    overrides = compose_overrides(os.environ, dotenv)
    write_snapshot(render(overrides), args.out, args.owner)
    print(f"container_env: {len(overrides)} variáveis do compose em {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
