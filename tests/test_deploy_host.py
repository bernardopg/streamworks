"""OPS-01: exportação do main e implantação contínua do host de publicação.

Os scripts rodam de verdade (bash), com repositórios git locais no lugar do
GitHub e do checkout do host, e com ``docker``, ``ssh`` e ``rsync`` falsos que
gravam o que receberam. Nada sai da máquina.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CI = REPO / "tools" / "ci"

# ``docker`` falso: "built" é o conteúdo da tag da imagem, "running" é o da
# imagem do contêiner e "rollback" é a tag de reserva.
FAKE_DOCKER = r"""#!/usr/bin/env bash
state="$DOCKER_STATE"
echo "$*" >> "$state/calls"
case "$1" in
  compose)
    case "$2" in
      ps) echo cid ;;
      exec) cat "$state/gateway-caddyfile" 2>/dev/null || exit 1 ;;
      config) printf 'caddy:2\nstreamworks-local:1.20.0\n' ;;
      build)
        [ "${FAIL_BUILD:-0}" = 1 ] && exit 1
        printf '%s' "$STREAMWORKS_REVISION" > "$state/built" ;;
      up) cp "$state/built" "$state/running" ;;
    esac ;;
  inspect)
    case "$3" in
      '{{.Image}}') echo img ;;
      '{{.State.Health.Status}}') echo "${HEALTH:-healthy}" ;;
    esac ;;
  image)
    case "$2" in
      inspect)
        case "$3" in
          img) cat "$state/running" ;;
          streamworks-local:rollback) [ -f "$state/rollback" ] ;;
          *) [ -f "$state/built" ] ;;
        esac ;;
      rm) rm -f "$state/rollback" ;;
    esac ;;
  tag)
    if [ "$3" = streamworks-local:rollback ]; then
      cp "$state/built" "$state/rollback"
    else
      cp "$state/rollback" "$state/built"
    fi ;;
esac
"""

# ``ssh`` falso: ignora opções e o host e roda o comando aqui, com o stdin.
FAKE_SSH = r"""#!/usr/bin/env bash
while [ "${1:-}" = -o ]; do shift 2; done
shift
exec "$@"
"""

# ``rsync`` falso: tira o prefixo "host:" e copia localmente.
FAKE_RSYNC = r"""#!/usr/bin/env bash
args=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    -e) shift 2; continue ;;
    *:/*) args+=("/${1#*:/}") ;;
    *) args+=("$1") ;;
  esac
  shift
done
mkdir -p "${args[-1]}"
exec /usr/bin/rsync "${args[@]}"
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit(work: Path, files: dict[str, str], message: str) -> str:
    for rel, text in files.items():
        path = work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", message)
    _git(work, "push", "-q", "origin", "HEAD:main")
    return _git(work, "rev-parse", "HEAD")


@pytest.fixture
def origin(tmp_path: Path) -> tuple[Path, Path, str]:
    """Remoto ``main`` (bare) e um clone de trabalho que publica nele."""
    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    work = tmp_path / "author"
    _git(tmp_path, "clone", "-q", str(bare), str(work))
    first = _commit(
        work, {"README": "v1\n", "apps/hub/package.json": "{}\n"}, "primeiro"
    )
    return bare, work, first


def _bin(tmp_path: Path) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for name, body in (
        ("docker", FAKE_DOCKER),
        ("ssh", FAKE_SSH),
        ("rsync", FAKE_RSYNC),
    ):
        path = bindir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
    return bindir


def _run(script: str, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(CI / script), *args],
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=False,
    )


# ── export_main.sh ─────────────────────────────────────────────────────────


def test_export_main_copies_only_the_published_tree(tmp_path, origin) -> None:
    bare, work, first = origin
    clone = tmp_path / "dev"
    _git(tmp_path, "clone", "-q", str(bare), str(clone))
    # Trabalho em andamento no checkout de desenvolvimento não vai junto.
    (clone / "rascunho.txt").write_text("wip\n", encoding="utf-8")
    dest = tmp_path / "export"
    env = {"STREAMWORKS_REPO": str(clone)}

    result = _run("export_main.sh", str(dest), env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == first
    assert (dest / "README").read_text(encoding="utf-8") == "v1\n"
    assert not (dest / "rascunho.txt").exists()
    assert (dest / ".revision").read_text(encoding="utf-8").strip() == first

    # node_modules sobrevive; arquivo removido do main some da exportação.
    (dest / "apps/hub/node_modules").mkdir(parents=True)
    (dest / "apps/hub/node_modules/cache").write_text("x", encoding="utf-8")
    (dest / "apps/hub/out/renderer").mkdir(parents=True, exist_ok=True)
    (dest / "apps/hub/out/renderer/index.html").write_text("velho", encoding="utf-8")
    _git(work, "rm", "-q", "README")
    second = _commit(work, {"NOVO": "v2\n"}, "segundo")
    result = _run("export_main.sh", str(dest), env=env)
    assert result.stdout.strip() == second
    assert not (dest / "README").exists()
    assert (dest / "NOVO").exists()
    assert (dest / "apps/hub/node_modules/cache").exists()
    # O build antigo some, mas o ponto de montagem do compose fica, e do
    # usuário: sem ele o Docker o criaria como root e travaria a exportação.
    assert (dest / "apps/hub/out/renderer").is_dir()
    assert not list((dest / "apps/hub/out/renderer").iterdir())
    assert not list(tmp_path.glob("export.tmp.*"))

    # Sem revisão nova, nada é copiado.
    (dest / "local").write_text("fica", encoding="utf-8")
    result = _run("export_main.sh", str(dest), env=env)
    assert result.stdout.strip() == second
    assert (dest / "local").exists()


# ── deploy_host_remote.sh ──────────────────────────────────────────────────


def _host(tmp_path: Path, bare: Path, running: str) -> tuple[Path, Path, dict]:
    """Checkout do host (clone do remoto) e estado do docker falso."""
    root = tmp_path / "host"
    _git(tmp_path, "clone", "-q", str(bare), str(root))
    (root / "deploy" / "docker").mkdir(parents=True, exist_ok=True)
    renderer = root / "apps/hub/out/renderer"
    renderer.mkdir(parents=True)
    (renderer / "index.html").write_text("antigo", encoding="utf-8")
    state = tmp_path / "docker-state"
    state.mkdir()
    (state / "built").write_text(running, encoding="utf-8")
    (state / "running").write_text(running, encoding="utf-8")
    env = {
        "PATH": f"{_bin(tmp_path)}:{os.environ['PATH']}",
        "DOCKER_STATE": str(state),
        "STREAMWORKS_DEPLOY_HEALTH_TIMEOUT": "2",
        "STREAMWORKS_DEPLOY_HEALTH_INTERVAL": "1",
    }
    return root, state, env


def _stage_renderer(root: Path, text: str = "novo") -> None:
    staged = root / "apps/hub/out/renderer.next"
    staged.mkdir(parents=True, exist_ok=True)
    (staged / "index.html").write_text(text, encoding="utf-8")


def test_remote_deploy_builds_swaps_and_waits_for_health(tmp_path, origin) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    target = _commit(work, {"src.py": "x = 2\n"}, "novo")
    _stage_renderer(root)

    revision = _run("deploy_host_remote.sh", "revision", str(root), env=env)
    assert revision.stdout.strip() == first

    result = _run("deploy_host_remote.sh", "deploy", str(root), target, env=env)
    assert result.returncode == 0, result.stderr
    assert (state / "running").read_text(encoding="utf-8") == target
    assert _git(root, "rev-parse", "HEAD") == target
    renderer = root / "apps/hub/out/renderer"
    assert (renderer / "index.html").read_text(encoding="utf-8") == "novo"
    assert not (root / "apps/hub/out/renderer.prev").exists()
    assert not (state / "rollback").exists()
    calls = (state / "calls").read_text(encoding="utf-8")
    assert "compose build control-room" in calls
    assert "compose up -d --no-deps control-room" in calls
    assert "saudável" in result.stderr


def test_remote_deploy_recreates_the_gateway_only_when_its_caddyfile_is_stale(
    tmp_path, origin
) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    target = _commit(
        work, {"deploy/docker/Caddyfile": ":8080 {\n\troute nova\n}\n"}, "rota nova"
    )
    _stage_renderer(root)
    # O gateway ainda lê o arquivo antigo.
    (state / "gateway-caddyfile").write_text(":8080 {\n}\n", encoding="utf-8")

    result = _run("deploy_host_remote.sh", "deploy", str(root), target, env=env)
    assert result.returncode == 0, result.stderr
    calls = (state / "calls").read_text(encoding="utf-8")
    assert "compose exec -T gateway cat /etc/caddy/Caddyfile" in calls
    assert "compose up -d --no-deps --force-recreate gateway" in calls
    assert "recriando o gateway" in result.stderr

    # Gateway já com o arquivo do checkout: nada a recriar.
    (state / "calls").write_text("", encoding="utf-8")
    (state / "gateway-caddyfile").write_text(
        (root / "deploy/docker/Caddyfile").read_text(encoding="utf-8"), encoding="utf-8"
    )
    newer = _commit(work, {"src.py": "x = 3\n"}, "outra")
    _stage_renderer(root)
    result = _run("deploy_host_remote.sh", "deploy", str(root), newer, env=env)
    assert result.returncode == 0, result.stderr
    assert "force-recreate gateway" not in (state / "calls").read_text(encoding="utf-8")


def test_remote_build_failure_keeps_the_old_version(tmp_path, origin) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    target = _commit(work, {"src.py": "x = 3\n"}, "quebrado")
    _stage_renderer(root)

    result = _run(
        "deploy_host_remote.sh",
        "deploy",
        str(root),
        target,
        env={**env, "FAIL_BUILD": "1"},
    )
    assert result.returncode == 1
    assert "build falhou" in result.stderr
    assert (state / "running").read_text(encoding="utf-8") == first
    assert _git(root, "rev-parse", "HEAD") == first
    renderer = root / "apps/hub/out/renderer"
    assert (renderer / "index.html").read_text(encoding="utf-8") == "antigo"
    assert not (root / "apps/hub/out/renderer.next").exists()
    assert "compose up" not in (state / "calls").read_text(encoding="utf-8")


def test_remote_unhealthy_container_rolls_back(tmp_path, origin) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    target = _commit(work, {"src.py": "x = 4\n"}, "sem saúde")
    _stage_renderer(root)
    # Relógio falso: a espera entre as consultas de saúde só é registrada.
    waits = tmp_path / "waits"
    sleep = tmp_path / "bin" / "sleep"
    sleep.write_text(f'#!/bin/sh\necho "$1" >>"{waits}"\n', encoding="utf-8")
    sleep.chmod(0o755)

    result = _run(
        "deploy_host_remote.sh",
        "deploy",
        str(root),
        target,
        env={**env, "HEALTH": "unhealthy"},
    )
    assert result.returncode == 1
    # Duas consultas, uma por segundo, até o prazo de 2 s.
    assert waits.read_text(encoding="utf-8").split() == ["1", "1"]
    assert "voltando à versão anterior" in result.stderr
    # Imagem, renderer e checkout voltam ao que serviam antes.
    assert (state / "built").read_text(encoding="utf-8") == first
    assert (state / "running").read_text(encoding="utf-8") == first
    assert _git(root, "rev-parse", "HEAD") == first
    renderer = root / "apps/hub/out/renderer"
    assert (renderer / "index.html").read_text(encoding="utf-8") == "antigo"
    assert not (state / "rollback").exists()


def test_remote_refuses_diverged_checkout_and_missing_renderer(
    tmp_path, origin
) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    target = _commit(work, {"src.py": "x = 5\n"}, "remoto")

    missing = _run("deploy_host_remote.sh", "deploy", str(root), target, env=env)
    assert missing.returncode == 1
    assert "renderer novo ausente" in missing.stderr

    # Commit local no host: o main não avança por fast-forward.
    (root / "local.txt").write_text("host\n", encoding="utf-8")
    _git(root, "add", "local.txt")
    _git(root, "commit", "-qm", "mudança no host")
    local_head = _git(root, "rev-parse", "HEAD")
    _stage_renderer(root)
    result = _run("deploy_host_remote.sh", "deploy", str(root), target, env=env)
    assert result.returncode == 1
    assert "fast-forward" in result.stderr
    assert _git(root, "rev-parse", "HEAD") == local_head
    assert not (root / "apps/hub/out/renderer.next").exists()
    assert not (state / "calls").exists() or "build" not in (state / "calls").read_text(
        encoding="utf-8"
    )


def test_remote_rejects_bad_arguments(tmp_path) -> None:
    env = {"PATH": f"{_bin(tmp_path)}:{os.environ['PATH']}"}
    assert _run("deploy_host_remote.sh", "deploy", env=env).returncode == 2
    bad = _run("deploy_host_remote.sh", "apagar", str(tmp_path), env=env)
    assert bad.returncode == 2 and "comando inválido" in bad.stderr


# ── deploy_host.sh ─────────────────────────────────────────────────────────


def _laptop(tmp_path: Path, bare: Path, root: Path, env: dict) -> dict:
    data = tmp_path / "laptop" / "data"
    (data / "run-state").mkdir(parents=True)
    dev = tmp_path / "dev"
    _git(tmp_path, "clone", "-q", str(bare), str(dev))
    env_file = tmp_path / "compose.env"
    env_file.write_text(
        "STREAMWORKS_PUBLISH_HOST=host-falso\n"
        f"STREAMWORKS_PUBLISH_ROOT={root}\n"
        f'STREAMWORKS_DATA_DIR="{data}"\n',
        encoding="utf-8",
    )
    return {
        **env,
        "STREAMWORKS_ENV_FILE": str(env_file),
        "STREAMWORKS_REPO": str(dev),
        "STREAMWORKS_DEPLOY_REMOTE": str(bare),
        "STREAMWORKS_DEPLOY_HUB_BUILD": (
            "mkdir -p out/renderer && echo montado > out/renderer/index.html"
        ),
    }


def _state(env: dict) -> dict:
    data = Path(env["STREAMWORKS_ENV_FILE"]).read_text(encoding="utf-8")
    data_dir = data.split("STREAMWORKS_DATA_DIR=")[1].strip().strip('"')
    return json.loads(
        (Path(data_dir) / "run-state" / "host-deploy.json").read_text("utf-8")
    )


def test_deploy_host_brings_the_host_to_main(tmp_path, origin) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    env = _laptop(tmp_path, bare, root, env)

    up_to_date = _run("deploy_host.sh", env=env)
    assert up_to_date.returncode == 0, up_to_date.stderr
    assert "host em dia" in up_to_date.stdout

    target = _commit(work, {"src.py": "x = 6\n"}, "merge")
    check = _run("deploy_host.sh", "--check", env=env)
    assert check.returncode == 3
    assert f"main em {target[:12]}" in check.stdout

    # Os jobs repetem as mudanças do Hub do host com o código desta exportação.
    # Ela chega à revisão nova antes do host: host novo com jobs antigos
    # recusaria a operação que só a versão nova conhece (CFG-00).
    env["STREAMWORKS_DEPLOY_HUB_BUILD"] += (
        f" && cat ../../.revision > {tmp_path}/exported"
        f" && cat {state}/running > {tmp_path}/host-at-build"
    )
    result = _run("deploy_host.sh", env=env)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "exported").read_text().strip() == target
    assert (tmp_path / "host-at-build").read_text().strip() == first
    assert f"host em {target[:12]}" in result.stdout
    assert (state / "running").read_text(encoding="utf-8") == target
    assert _git(root, "rev-parse", "HEAD") == target
    renderer = root / "apps/hub/out/renderer/index.html"
    assert renderer.read_text(encoding="utf-8").strip() == "montado"
    recorded = _state(env)
    assert recorded["status"] == "ok" and recorded["revision"] == target


def _held_lock(path: Path) -> subprocess.Popen:
    """Segura a trava como uma implantação em andamento faria."""
    path.parent.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen(
        ["flock", str(path), "-c", "echo pronto; sleep 30"],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None
    assert holder.stdout.readline().strip() == "pronto"
    return holder


def _release(holder: subprocess.Popen) -> None:
    holder.kill()
    holder.wait()
    if holder.stdout is not None:
        holder.stdout.close()


def test_second_deploy_on_the_laptop_does_not_race_the_first(tmp_path, origin) -> None:
    """Deploy manual junto com o do timer deixou o PWA sem arquivos em 2026-12-13."""
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    env = _laptop(tmp_path, bare, root, env)
    _commit(work, {"src.py": "x = 7\n"}, "merge")
    lock = tmp_path / "laptop" / "data" / "run-state" / "host-deploy.lock"

    holder = _held_lock(lock)
    try:
        result = _run("deploy_host.sh", env=env)
    finally:
        _release(holder)

    assert result.returncode == 0, result.stderr
    assert "outra implantação em andamento" in result.stdout
    assert (state / "running").read_text(encoding="utf-8") == first
    assert not (root / "apps/hub/out/renderer.next").exists()
    renderer = root / "apps/hub/out/renderer/index.html"
    assert renderer.read_text(encoding="utf-8") == "antigo"
    assert not (lock.parent / "host-deploy.json").exists()


def test_second_deploy_on_the_host_leaves_the_first_alone(tmp_path, origin) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    target = _commit(work, {"src.py": "x = 8\n"}, "novo")
    _stage_renderer(root)

    holder = _held_lock(root / "apps/hub/out/renderer.lock")
    try:
        result = _run("deploy_host_remote.sh", "deploy", str(root), target, env=env)
    finally:
        _release(holder)

    assert result.returncode == 1
    assert "outra implantação em andamento" in result.stderr
    # O renderer enviado é da outra implantação: fica onde está.
    assert (root / "apps/hub/out/renderer.next/index.html").exists()
    renderer = root / "apps/hub/out/renderer/index.html"
    assert renderer.read_text(encoding="utf-8") == "antigo"
    assert (state / "running").read_text(encoding="utf-8") == first
    assert _git(root, "rev-parse", "HEAD") == first


def test_deploy_skips_merges_that_do_not_touch_the_host(tmp_path, origin) -> None:
    """AUD-12: documentação, tarefas e testes não recriam o control-room."""
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    env = _laptop(tmp_path, bare, root, env)

    docs = _commit(
        work,
        {"docs/x.md": "a\n", ".tasks/t.md": "b\n", "tests/t.py": "c\n", "NOTA.md": "d"},
        "só docs",
    )
    skipped = _run("deploy_host.sh", env=env)
    assert skipped.returncode == 0, skipped.stderr
    assert "não muda o host" in skipped.stdout
    assert (state / "running").read_text(encoding="utf-8") == first
    assert "compose build" not in (state / "calls").read_text(encoding="utf-8")
    assert _git(root, "rev-parse", "HEAD") == first

    # Código depois dos docs: o diff desde a revisão do host inclui os dois.
    code = _commit(work, {"src/novo.py": "x = 1\n"}, "código")
    deployed = _run("deploy_host.sh", env=env)
    assert deployed.returncode == 0, deployed.stderr
    assert f"host em {code[:12]}" in deployed.stdout
    assert (state / "running").read_text(encoding="utf-8") == code
    assert docs != code


def test_no_script_asks_for_the_v2_catalog() -> None:
    # AUD-53: o pedido de aquecimento contava como demanda de aparelho, e o
    # catálogo era refeito a cada run mesmo sem ninguém para ler.
    for path in (REPO / "tools" / "ci").glob("*.sh"):
        assert "catalog-v2/manifest" not in path.read_text(encoding="utf-8"), path


def test_failed_revision_waits_before_retrying(tmp_path, origin) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    env = _laptop(tmp_path, bare, root, env)
    target = _commit(work, {"src.py": "x = 7\n"}, "quebra o build")

    failed = _run("deploy_host.sh", env={**env, "FAIL_BUILD": "1"})
    assert failed.returncode == 1
    assert "falhou" in failed.stderr
    recorded = _state(env)
    assert recorded["status"] == "failed" and recorded["revision"] == target
    assert (state / "running").read_text(encoding="utf-8") == first

    builds = (state / "calls").read_text(encoding="utf-8").count("compose build")
    waiting = _run("deploy_host.sh", env=env)
    assert waiting.returncode == 0
    assert "falhou há menos de" in waiting.stdout
    calls = (state / "calls").read_text(encoding="utf-8")
    assert calls.count("compose build") == builds

    # Passada a espera, tenta de novo e sobe.
    retry = _run(
        "deploy_host.sh", env={**env, "STREAMWORKS_HOST_DEPLOY_RETRY_SECONDS": "0"}
    )
    assert retry.returncode == 0, retry.stderr
    assert (state / "running").read_text(encoding="utf-8") == target


def test_hub_build_failure_never_touches_the_host(tmp_path, origin) -> None:
    bare, work, first = origin
    root, state, env = _host(tmp_path, bare, first)
    env = _laptop(tmp_path, bare, root, env)
    _commit(work, {"src.py": "x = 8\n"}, "hub quebrado")
    result = _run(
        "deploy_host.sh", env={**env, "STREAMWORKS_DEPLOY_HUB_BUILD": "exit 1"}
    )
    assert result.returncode == 1
    assert "build do Hub falhou" in result.stderr
    assert _state(env)["detail"] == "build do Hub falhou na máquina de cálculo"
    assert not (root / "apps/hub/out/renderer.next").exists()
    assert "compose build" not in (state / "calls").read_text(encoding="utf-8")


def test_deploy_host_can_be_disabled_and_needs_configuration(tmp_path) -> None:
    env_file = tmp_path / "compose.env"
    env_file.write_text("STREAMWORKS_HOST_DEPLOY=0\n", encoding="utf-8")
    base = {"STREAMWORKS_ENV_FILE": str(env_file)}
    missing = _run("deploy_host.sh", env=base)
    assert missing.returncode == 2
    env_file.write_text(
        "STREAMWORKS_HOST_DEPLOY=0\nSTREAMWORKS_PUBLISH_HOST=h\n"
        "STREAMWORKS_PUBLISH_ROOT=/r\nSTREAMWORKS_DATA_DIR=/d/data\n",
        encoding="utf-8",
    )
    off = _run("deploy_host.sh", env=base)
    assert off.returncode == 0 and "desligado" in off.stdout


def test_publish_and_laptop_job_use_the_main_export() -> None:
    """O timer de publicação implanta; a imagem de cálculo sai do main."""
    publish = (CI / "publish_to_host.sh").read_text(encoding="utf-8")
    assert '"${REPO}/tools/ci/deploy_host.sh" ||' in publish
    laptop = (CI / "laptop_job.sh").read_text(encoding="utf-8")
    assert "export_main.sh" in laptop
    assert (
        "rev-parse --abbrev-ref HEAD"
        not in laptop.split("refresh_image()")[1].split("\n}\n")[0]
    )
    # Mesmo lock de exportação nos dois lados.
    lock = "streamworks-main-export.lock"
    assert lock in laptop
    assert lock in (CI / "deploy_host.sh").read_text(encoding="utf-8")


def test_publish_ships_post_publish_derivatives_of_an_already_published_run(
    tmp_path: Path,
) -> None:
    """A playlist do país e a auditoria chegam depois do ponteiro.

    Em 2026-12-10 o publish viu o snapshot novo antes do ``post_publish.sh``
    terminar; como o bloco dos arquivos legados só roda quando o run muda, a
    ``brasil-completa.m3u`` e o ``classification-audit.json`` não chegavam ao
    host até o run seguinte.
    """
    local = tmp_path / "local"
    data, playlists = local / "data", local / "playlists"
    (data / "reports" / "2026-12-10").mkdir(parents=True)
    (playlists / "current").mkdir(parents=True)
    pointer = json.dumps({"run_id": "run-a"})
    (playlists / "current.json").write_text(pointer, encoding="utf-8")
    (playlists / "current" / "brasil-completa.m3u").write_text(
        "#EXTM3U\nnova\n", encoding="utf-8"
    )
    (playlists / "current" / "functional.m3u").write_text("#EXTM3U\n", "utf-8")
    (data / "reports" / "classification-audit.json").write_text(
        '{"findings": 3}', encoding="utf-8"
    )
    (data / "reports" / "2026-12-10" / "dia.json").write_text("{}", "utf-8")
    remote = tmp_path / "remote"
    (remote / "playlists").mkdir(parents=True)
    (remote / "playlists" / "current.json").write_text(pointer, encoding="utf-8")
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"STREAMWORKS_PUBLISH_HOST=host\nSTREAMWORKS_PUBLISH_ROOT={remote}\n"
        f"STREAMWORKS_DATA_DIR={data}\nSTREAMWORKS_PLAYLISTS_DIR={playlists}\n",
        encoding="utf-8",
    )
    (remote / "data" / "pipeline-queue" / "pending").mkdir(parents=True)
    bindir = _bin(tmp_path)
    # O publish manda ao ssh um comando só, em texto, como o ssh de verdade.
    (bindir / "ssh").write_text(
        '#!/usr/bin/env bash\nwhile [ "${1:-}" = -o ]; do shift 2; done\n'
        'shift\nexec bash -c "$*"\n',
        encoding="utf-8",
    )
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "STREAMWORKS_ENV_FILE": str(env_file),
        "STREAMWORKS_HOST_DEPLOY": "0",
        "XDG_RUNTIME_DIR": str(tmp_path),
    }
    result = _run("publish_to_host.sh", env=env)
    assert result.returncode == 0, result.stderr
    assert "publicando snapshot" not in result.stdout
    shipped = remote / "playlists" / "current" / "brasil-completa.m3u"
    assert shipped.read_text(encoding="utf-8") == "#EXTM3U\nnova\n"
    audit = remote / "data" / "reports" / "classification-audit.json"
    assert json.loads(audit.read_text(encoding="utf-8")) == {"findings": 3}
    # Só os derivados: o resto de current/ e os dias de relatório seguem
    # presos à troca de run.
    assert not (remote / "playlists" / "current" / "functional.m3u").exists()
    assert not (remote / "data" / "reports" / "2026-12-10").exists()

    # Ponteiro local sem run, nada de derivado vai.
    (playlists / "current.json").write_text('{"run_id": ""}', encoding="utf-8")
    shipped.unlink()
    again = _run("publish_to_host.sh", env=env)
    assert again.returncode == 0, again.stderr
    assert not shipped.exists()


# ── run_from_main.sh (AUD-13) ──────────────────────────────────────────────

FAKE_JOB = '#!/usr/bin/env bash\necho "{tag} ${{STREAMWORKS_FROM_MAIN}} ${{STREAMWORKS_REPO}} $*"\n'


def _launcher_checkout(tmp_path: Path, bare: Path) -> tuple[Path, Path, dict]:
    """Checkout de trabalho num branch, com o lançador e o .env de verdade."""
    checkout = tmp_path / "dev"
    _git(tmp_path, "clone", "-q", str(bare), str(checkout))
    _git(checkout, "switch", "-q", "-c", "trabalho")
    ci = checkout / "tools" / "ci"
    ci.mkdir(parents=True, exist_ok=True)
    for name in ("run_from_main.sh", "export_main.sh"):
        (ci / name).write_text((CI / name).read_text(encoding="utf-8"), "utf-8")
        (ci / name).chmod(0o755)
    # O laptop_job do branch nunca pode rodar.
    (ci / "laptop_job.sh").write_text(FAKE_JOB.format(tag="branch"), "utf-8")
    (ci / "laptop_job.sh").chmod(0o755)
    data = tmp_path / "prod" / "data"
    env_file = checkout / "deploy" / "docker" / ".env"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(f"STREAMWORKS_DATA_DIR={data}\n", encoding="utf-8")
    env = {"XDG_RUNTIME_DIR": str(tmp_path), "PATH": os.environ["PATH"]}
    return checkout, tmp_path / "prod" / "deploy" / "main", env


def _publish_main_job(work: Path, tag: str) -> str:
    path = work / "tools" / "ci" / "laptop_job.sh"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FAKE_JOB.format(tag=tag), encoding="utf-8")
    path.chmod(0o755)
    _git(work, "add", "-A")
    _git(work, "update-index", "--chmod=+x", "tools/ci/laptop_job.sh")
    _git(work, "commit", "-qm", tag)
    _git(work, "push", "-q", "origin", "HEAD:main")
    return _git(work, "rev-parse", "HEAD")


def _launch(checkout: Path, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(checkout / "tools" / "ci" / "run_from_main.sh"), *args],
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_jobs_run_the_main_export_not_the_working_branch(tmp_path, origin) -> None:
    """AUD-13: trocar de branch no checkout não muda o que a produção roda."""
    bare, work, _ = origin
    rev = _publish_main_job(work, "main")
    checkout, export, env = _launcher_checkout(tmp_path, bare)

    result = _launch(checkout, env, "daily")

    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["main", rev, str(checkout), "daily"]
    link = export / "deploy" / "docker" / ".env"
    assert link.is_symlink() and link.resolve() == (
        checkout / "deploy" / "docker" / ".env"
    )

    # Uma revisão nova do main chega no job seguinte e o .env sobrevive.
    newer = _publish_main_job(work, "novo")
    again = _launch(checkout, env, "publish")
    assert again.stdout.split() == ["novo", newer, str(checkout), "publish"]
    assert link.is_symlink()


def test_unreachable_origin_keeps_the_previous_export(tmp_path, origin) -> None:
    bare, work, _ = origin
    rev = _publish_main_job(work, "main")
    checkout, _export, env = _launcher_checkout(tmp_path, bare)
    assert _launch(checkout, env, "guide").returncode == 0
    _git(checkout, "remote", "set-url", "origin", str(tmp_path / "sumiu.git"))

    result = _launch(checkout, env, "guide")

    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[:2] == ["main", rev]
    assert "usa a exportação anterior" in result.stderr


def test_without_any_export_the_checkout_runs_and_warns(tmp_path, origin) -> None:
    bare, _work, _ = origin
    checkout, _export, env = _launcher_checkout(tmp_path, bare)
    _git(checkout, "remote", "set-url", "origin", str(tmp_path / "sumiu.git"))

    result = _launch(checkout, env, "daily")

    assert result.stdout.split() == ["branch", "checkout", str(checkout), "daily"]
    assert "o job roda do checkout" in result.stderr


def test_laptop_job_delegates_to_the_launcher_and_recreates_idle_services() -> None:
    laptop = (CI / "laptop_job.sh").read_text(encoding="utf-8")
    head = laptop.split("COMPOSE=(")[0]
    assert 'exec "${REPO}/tools/ci/run_from_main.sh" "$@"' in head
    assert "STREAMWORKS_JOB_FROM_CHECKOUT" in head
    recreate = laptop.split("recreate_services() {")[1].split("\n}\n")[0]
    assert "pipeline-queue/running" in recreate
    assert "pipeline-runner telegram-bot" in recreate
    # Da exportação, o rebuild não reexporta por cima do script que roda.
    refresh = laptop.split("refresh_image() {")[1].split("\n}\n")[0]
    assert '[ -f "${REPO}/.revision" ]' in refresh
    assert 'git -C "$REPO"' not in laptop


def _publish_env(tmp_path: Path) -> tuple[dict[str, str], Path, Path]:
    """Ambiente de publish com host local: o ssh roda o comando aqui mesmo."""
    local = tmp_path / "local"
    data, playlists = local / "data", local / "playlists"
    (data / "cache").mkdir(parents=True)
    (playlists / "current").mkdir(parents=True)
    pointer = json.dumps({"run_id": "run-a"})
    (playlists / "current.json").write_text(pointer, encoding="utf-8")
    remote = tmp_path / "remote"
    (remote / "playlists").mkdir(parents=True)
    (remote / "playlists" / "current.json").write_text(pointer, encoding="utf-8")
    (remote / "data" / "pipeline-queue" / "pending").mkdir(parents=True)
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"STREAMWORKS_PUBLISH_HOST=host\nSTREAMWORKS_PUBLISH_ROOT={remote}\n"
        f"STREAMWORKS_DATA_DIR={data}\nSTREAMWORKS_PLAYLISTS_DIR={playlists}\n",
        encoding="utf-8",
    )
    bindir = _bin(tmp_path)
    (bindir / "ssh").write_text(
        '#!/usr/bin/env bash\nwhile [ "${1:-}" = -o ]; do shift 2; done\n'
        'shift\nexec bash -c "$*"\n',
        encoding="utf-8",
    )
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "STREAMWORKS_ENV_FILE": str(env_file),
        "STREAMWORKS_HOST_DEPLOY": "0",
        "XDG_RUNTIME_DIR": str(tmp_path),
    }
    return env, data, remote


def _fichas(path: Path) -> int:
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        return int(conn.execute("SELECT COUNT(*) FROM fichas").fetchone()[0])


def test_publish_ships_the_dead_list_of_the_cinema(tmp_path: Path) -> None:
    """AUD-29: o resultado do reteste diário chega sozinho, sem catálogo novo."""
    env, data, remote = _publish_env(tmp_path)
    assert _run("publish_to_host.sh", env=env).returncode == 0
    shipped = remote / "playlists" / "vod-dead.json"
    assert not shipped.exists()

    dead = data.parent / "playlists" / "vod-dead.json"
    dead.write_text('{"items": {}}', encoding="utf-8")
    second = _run("publish_to_host.sh", "--if-changed", env=env)

    assert second.returncode == 0, second.stderr
    assert shipped.read_text(encoding="utf-8") == '{"items": {}}'


def test_publish_takes_the_other_path_when_the_lan_does_not_answer(
    tmp_path: Path,
) -> None:
    """OPS-08: fora de casa a publicação segue pela tailnet, sem republicar."""
    env, data, remote = _publish_env(tmp_path)
    seen = tmp_path / "hosts"
    ssh = tmp_path / "bin" / "ssh"
    ssh.write_text(
        '#!/usr/bin/env bash\nwhile [ "${1:-}" = -o ]; do shift 2; done\n'
        f'host="$1"; shift; echo "$host" >> {seen}\n'
        f'if [ "$host" = host ] && [ -e {tmp_path}/fora ]; then exit 255; fi\n'
        'exec bash -c "$*"\n',
        encoding="utf-8",
    )
    with Path(env["STREAMWORKS_ENV_FILE"]).open("a", encoding="utf-8") as handle:
        handle.write("STREAMWORKS_PUBLISH_HOST_FALLBACK=outro\n")

    assert _run("publish_to_host.sh", env=env).returncode == 0
    assert set(seen.read_text(encoding="utf-8").split()) == {"host"}

    # O recibo é do host, não do caminho: em outra rede, nada a republicar.
    (tmp_path / "fora").touch()
    seen.unlink()
    assert _run("publish_to_host.sh", "--if-changed", env=env).returncode == 0
    assert not seen.exists()

    dead = data.parent / "playlists" / "vod-dead.json"
    dead.write_text('{"items": {}}', encoding="utf-8")
    result = _run("publish_to_host.sh", env=env)
    assert result.returncode == 0, result.stderr
    assert "caminho alternativo" in result.stderr
    assert (remote / "playlists" / "vod-dead.json").exists()
    hosts = seen.read_text(encoding="utf-8").split()
    assert hosts[0] == "host" and set(hosts[1:]) == {"outro"}


@pytest.mark.parametrize("fallback", ["", "outro"])
def test_publish_stops_at_once_when_no_path_answers(tmp_path: Path, fallback) -> None:
    """OPS-08: sem rede, uma tentativa por caminho e uma mensagem só."""
    env, data, _remote = _publish_env(tmp_path)
    seen = tmp_path / "hosts"
    ssh = tmp_path / "bin" / "ssh"
    ssh.write_text(
        '#!/usr/bin/env bash\nwhile [ "${1:-}" = -o ]; do shift 2; done\n'
        f'echo "$1" >> {seen}\necho "ssh: sem rota" >&2\nexit 255\n',
        encoding="utf-8",
    )
    with Path(env["STREAMWORKS_ENV_FILE"]).open("a", encoding="utf-8") as handle:
        handle.write(f"STREAMWORKS_PUBLISH_HOST_FALLBACK={fallback}\n")

    result = _run("publish_to_host.sh", env=env)

    assert result.returncode == 1
    assert len(result.stderr.splitlines()) == 1
    assert "nada enviado" in result.stderr
    paths = ["host", fallback] if fallback else ["host"]
    assert seen.read_text(encoding="utf-8").split() == paths
    # Sem recibo, a próxima chamada não pula o envio.
    assert not (data / ".publish-receipt").exists()


def test_publish_ships_vod_metadata_cache_when_it_changes(tmp_path: Path) -> None:
    """AUD-07: as fichas do Cinema chegam ao host e trocam por rename.

    Até 2026-12-10 o ``vod_metadata.db`` nunca ia ao host, que servia fichas
    de 2026-11-29 (17.430 filmes contra 19.620 na máquina de cálculo).
    """
    env, data, remote = _publish_env(tmp_path)
    meta = data / "cache" / "vod_metadata.db"
    with contextlib.closing(sqlite3.connect(meta)) as conn, conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE fichas (k TEXT)")
        conn.executemany("INSERT INTO fichas VALUES (?)", [("a",), ("b",)])
    stale = remote / "data" / "cache"
    stale.mkdir(parents=True)
    (stale / "vod_metadata.db-wal").write_bytes(b"wal-do-banco-antigo")
    (stale / "vod_metadata.db-shm").write_bytes(b"shm")

    first = _run("publish_to_host.sh", env=env)
    assert first.returncode == 0, first.stderr
    assert "fichas do Cinema publicadas" in first.stdout
    shipped = stale / "vod_metadata.db"
    assert _fichas(shipped) == 2
    # Sem WAL no host e sem -wal/-shm do banco anterior.
    with contextlib.closing(sqlite3.connect(shipped)) as conn, conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert not (stale / "vod_metadata.db-wal").exists()
    assert not (stale / "vod_metadata.db-shm").exists()
    assert not (stale / ".incoming-meta").exists()

    # Sem mudança, não copia de novo.
    again = _run("publish_to_host.sh", env=env)
    assert again.returncode == 0, again.stderr
    assert "fichas do Cinema publicadas" not in again.stdout

    # Ficha nova: vai no ciclo seguinte.
    with contextlib.closing(sqlite3.connect(meta)) as conn, conn:
        conn.execute("INSERT INTO fichas VALUES ('c')")
    later = meta.stat().st_mtime + 2
    os.utime(meta, (later, later))
    third = _run("publish_to_host.sh", env=env)
    assert "fichas do Cinema publicadas" in third.stdout
    assert _fichas(shipped) == 3


def test_publish_keeps_host_cache_when_copy_fails(tmp_path: Path) -> None:
    env, data, remote = _publish_env(tmp_path)
    (data / "cache" / "vod_metadata.db").write_bytes(b"isto nao e sqlite")
    old = remote / "data" / "cache"
    old.mkdir(parents=True)
    (old / "vod_metadata.db").write_bytes(b"antigo")

    result = _run("publish_to_host.sh", env=env)

    assert result.returncode == 0, result.stderr
    assert "fichas não publicadas" in result.stderr
    assert (old / "vod_metadata.db").read_bytes() == b"antigo"
    assert not (data / "cache" / ".vod_metadata.published").exists()


def test_publish_ships_the_run_state_the_host_shows(tmp_path: Path) -> None:
    """AUD-33: a aba Operações do host lia run-state de 2026-12-05.

    AUD-42: os ``run-<id>.json`` também vão (a aba Execuções do host não via
    nenhum run da máquina de cálculo), e o host recebe o marcador
    ``publish-source.json`` que desliga a ativação manual lá.
    """
    env, data, remote = _publish_env(tmp_path)
    state = data / "run-state"
    state.mkdir(parents=True)
    for name in (
        "latest-daily.json",
        "aux-backup.json",
        "schedule.json",
        "compute-versions.json",
        "host-deploy.json",
        "run-abc.json",
        "vod-bootstrap.pid",
    ):
        (state / name).write_text("{}", encoding="utf-8")

    result = _run("publish_to_host.sh", env=env)

    assert result.returncode == 0, result.stderr
    shipped = sorted(p.name for p in (remote / "data" / "run-state").iterdir())
    assert shipped == [
        "aux-backup.json",
        "compute-versions.json",
        "host-deploy.json",
        "latest-daily.json",
        "publish-source.json",
        "run-abc.json",
        "schedule.json",
    ]
    marker = json.loads(
        (remote / "data" / "run-state" / "publish-source.json").read_text("utf-8")
    )
    assert marker["schema"] == "streamworks-publish-source/v1"
    assert marker["role"] == "publish-target"
    recorded = datetime.fromisoformat(marker["recorded_at"])
    assert recorded.tzinfo is not None
    assert abs((datetime.now(timezone.utc) - recorded).total_seconds()) < 300
    # O marcador nunca volta para a máquina de cálculo.
    assert not (state / "publish-source.json").exists()


def test_publish_run_state_leaves_host_owner_and_mode_alone(tmp_path: Path) -> None:
    """Run-state idêntico com outro modo ou grupo no host não é retocado.

    O host tinha ``run-*.json`` de root; o rsync -a tentava o chgrp deles e o
    publish caía com 23 (2026-12-11, logo depois do merge do AUD-42).
    """
    env, data, remote = _publish_env(tmp_path)
    state = data / "run-state"
    state.mkdir(parents=True)
    local = state / "run-old.json"
    local.write_text('{"run_id": "old"}', encoding="utf-8")
    local.chmod(0o600)
    host_state = remote / "data" / "run-state"
    host_state.mkdir(parents=True)
    hosted = host_state / "run-old.json"
    hosted.write_text('{"run_id": "old"}', encoding="utf-8")
    hosted.chmod(0o644)
    other_groups = [g for g in os.getgroups() if g != os.getgid()]
    if other_groups:
        os.chown(hosted, -1, other_groups[0])
    stamp = local.stat().st_mtime
    os.utime(hosted, (stamp, stamp))
    before = hosted.stat()

    result = _run("publish_to_host.sh", env=env)

    assert result.returncode == 0, result.stderr
    after = hosted.stat()
    assert after.st_mode == before.st_mode
    assert after.st_gid == before.st_gid


def test_publish_continues_when_run_state_copy_fails(tmp_path: Path) -> None:
    """Falha no rsync do run-state não impede o marcador nem o resto."""
    env, data, remote = _publish_env(tmp_path)
    state = data / "run-state"
    state.mkdir(parents=True)
    (state / "run-abc.json").write_text("{}", encoding="utf-8")
    # No host, um diretório não vazio no lugar do arquivo: o rsync sai com 23.
    blocker = remote / "data" / "run-state" / "run-abc.json"
    blocker.mkdir(parents=True)
    (blocker / "x").write_text("x", encoding="utf-8")

    result = _run("publish_to_host.sh", env=env)

    assert result.returncode == 0, result.stderr
    assert "run-state não publicado por inteiro" in result.stderr
    marker = remote / "data" / "run-state" / "publish-source.json"
    assert json.loads(marker.read_text("utf-8"))["role"] == "publish-target"


def test_publish_marks_host_even_without_local_run_state(tmp_path: Path) -> None:
    """AUD-42: o marcador vai em toda chamada, com ou sem run-state local."""
    env, _data, remote = _publish_env(tmp_path)

    result = _run("publish_to_host.sh", env=env)

    assert result.returncode == 0, result.stderr
    marker = remote / "data" / "run-state" / "publish-source.json"
    assert json.loads(marker.read_text("utf-8"))["role"] == "publish-target"
    assert not (
        remote / "data" / "run-state" / ".publish-source.json.incoming"
    ).exists()


def _linear_publish(tmp_path: Path):
    import channel_index

    env, data, remote = _publish_env(tmp_path)
    binaries = tmp_path / "bin"
    # O destino de um ponteiro é arquivo, não diretório. Não aqueça o serviço real.
    (binaries / "rsync").write_text(
        FAKE_RSYNC.replace(
            'mkdir -p "${args[-1]}"',
            '[[ "${args[-1]}" != *"$BREAK_AT"* || -z "$BREAK_AT" ]] || exit 23\n'
            'if [[ "${args[-1]}" == */ ]]; then mkdir -p "${args[-1]}"; fi',
        )
    )
    (binaries / "ssh").write_text(
        (binaries / "ssh")
        .read_text()
        .replace("exec bash", '[[ "$*" != *curl* ]] || exit 0\nexec bash')
    )
    local = data.parent / "playlists"
    (data / "reports").mkdir()
    (remote / "data/reports").mkdir()
    (remote / "playlists/current").mkdir()
    old = remote / "playlists/snapshots/run-a/derived"
    old.mkdir(parents=True)
    channel_index.write(old / "channel_index.db", [], {"run_id": "run-a"})
    os.link(old / "channel_index.db", remote / "data/channel_index.db")
    (remote / "playlists/current/brasil-completa.m3u").write_text("A")
    (local / "current/brasil-completa.m3u").write_text("obsoleto")
    snap = local / "snapshots/run-b"
    snap.mkdir(parents=True, mode=0o700)
    (snap / "functional.m3u").write_text("B")
    (local / "current.json").write_text('{"run_id":"run-b"}')
    return env, snap, remote


def _ready(snap: Path):
    import channel_index

    derived = snap / "derived"
    derived.mkdir()
    channel_index.write(derived / "channel_index.db", [], {"run_id": snap.name})
    (derived / "brasil-completa.m3u").write_text("B")
    (derived / "classification-audit.json").write_text("{}")


def test_linear_waits_then_publishes_complete_snapshot(tmp_path: Path):
    import channel_index

    env, snap, remote = _linear_publish(tmp_path)
    for current in (remote / "playlists/current", snap.parent.parent / "current"):
        (current / "vod.m3u").write_text("lista do VOD")
    pointer = remote / "playlists/current.json"
    result = _run("publish_to_host.sh", "--heartbeat", env=env)
    assert result.returncode == 0, result.stderr
    assert json.loads(pointer.read_text())["run_id"] == "run-a"
    _ready(snap)
    result = _run("publish_to_host.sh", "--heartbeat", env=env)
    assert result.returncode == 0, result.stderr
    run = json.loads(pointer.read_text())["run_id"]
    assert run == "run-b"
    # AUD-37: a lista do VOD não vai ao host, e a cópia antiga sai de lá.
    assert not (remote / "playlists/current/vod.m3u").exists()
    db = remote / "playlists/snapshots" / run / "derived/channel_index.db"
    assert channel_index.read_meta(db)["run_id"] == run
    assert db.samefile(remote / "data/channel_index.db")
    assert (remote / "playlists/current/brasil-completa.m3u").read_text() == "B"


def test_linear_interrupted_before_pointer_preserves_previous_package(tmp_path: Path):
    env, snap, remote = _linear_publish(tmp_path)
    _ready(snap)
    result = _run(
        "publish_to_host.sh", env={**env, "BREAK_AT": ".current.json.incoming"}
    )
    assert result.returncode == 23, result.stderr
    assert (
        json.loads((remote / "playlists/current.json").read_text())["run_id"] == "run-a"
    )
    assert (remote / "data/channel_index.db").samefile(
        remote / "playlists/snapshots/run-a/derived/channel_index.db"
    )
    assert (remote / "playlists/current/brasil-completa.m3u").read_text() == "A"


def test_linear_timeout_and_late_recovery(tmp_path: Path):
    env, snap, remote = _linear_publish(tmp_path)
    os.utime(snap.parent.parent / "current.json", (1, 1))
    result = _run("publish_to_host.sh", "--heartbeat", env=env)
    assert result.returncode == 0, result.stderr
    assert "sem índice" in result.stderr
    assert (
        json.loads((remote / "playlists/current.json").read_text())["run_id"] == "run-b"
    )
    assert not (remote / "data/channel_index.db").exists()
    _ready(snap)
    result = _run("publish_to_host.sh", "--heartbeat", env=env)
    assert result.returncode == 0, result.stderr
    assert (remote / "data/channel_index.db").samefile(
        remote / "playlists/snapshots/run-b/derived/channel_index.db"
    )


def test_linear_failure_immediately_uses_functional_then_rollback(tmp_path: Path):
    import channel_index

    env, snap, remote = _linear_publish(tmp_path)
    (snap / ".derived-failed").touch()
    result = _run("publish_to_host.sh", "--heartbeat", env=env)
    assert result.returncode == 0, result.stderr
    assert "sem índice" in result.stderr
    assert not (remote / "data/channel_index.db").exists()
    assert not (remote / "playlists/current/brasil-completa.m3u").exists()
    old = snap.parent / "run-a"
    old.mkdir(mode=0o700)
    _ready(old)
    (snap.parent.parent / "current.json").write_text('{"run_id":"run-a"}')
    result = _run("publish_to_host.sh", "--heartbeat", env=env)
    assert result.returncode == 0, result.stderr
    assert (
        json.loads((remote / "playlists/current.json").read_text())["run_id"] == "run-a"
    )
    assert (
        channel_index.read_meta(remote / "data/channel_index.db")["run_id"] == "run-a"
    )


def test_heartbeat_retries_and_collects_queue_without_republishing(tmp_path: Path):
    env, snap, remote = _linear_publish(tmp_path)
    _ready(snap)
    calls = tmp_path / "calls"
    for name in ("ssh", "rsync"):
        tool = tmp_path / "bin" / name
        tool.write_text(
            tool.read_text().replace(
                "#!/usr/bin/env bash",
                f'#!/usr/bin/env bash\necho "{name} $*" >> "{calls}"',
            )
        )
    env["BREAK_AT"] = ".current.json.incoming"
    assert _run("publish_to_host.sh", "--if-changed", env=env).returncode == 23
    del env["BREAK_AT"]
    assert _run("publish_to_host.sh", "--heartbeat", env=env).returncode == 0
    assert (
        json.loads((remote / "playlists/current.json").read_text())["run_id"] == "run-b"
    )
    calls.unlink()
    assert _run("publish_to_host.sh", "--if-changed", env=env).returncode == 0
    assert not calls.exists()
    pending = Path("data/pipeline-queue/pending/request.json")
    (remote / pending).write_text('{"job":"daily"}')
    assert _run("publish_to_host.sh", "--heartbeat", env=env).returncode == 0
    assert not (remote / pending).exists()
    assert (tmp_path / "local" / pending).read_text() == '{"job":"daily"}'
    trace = calls.read_text()
    assert "ControlMaster=auto" in trace and "ControlPersist=" in trace
    assert len({arg for arg in trace.split() if arg.startswith("ControlPath=")}) == 1
    assert "playlists/current.json" not in trace
    assert "publish-source.json" in trace


def test_laptop_publishes_only_success_and_preserves_exit(tmp_path: Path):
    import shutil

    ci = tmp_path / "tools/ci"
    ci.mkdir(parents=True)
    shutil.copy(CI / "laptop_job.sh", ci)
    docker = tmp_path / "deploy/docker"
    docker.mkdir(parents=True)
    (docker / ".env").write_text(f"STREAMWORKS_DATA_DIR={tmp_path}/data\n")
    (tmp_path / ".revision").write_text("test")
    for file, body in [
        (tmp_path / "docker", 'if [[ " $* " == *" run "* ]]; then exit "$RC"; fi'),
        (ci / "publish_to_host.sh", 'echo "$*" >> "$TRACE"; exit 17'),
        (tmp_path / "python3", "exit 0"),
    ]:
        file.write_text("#!/bin/bash\n" + body + "\n")
        file.chmod(0o755)
    trace = tmp_path / "calls"
    for rc in (7, 0):
        result = subprocess.run(
            ["bash", str(ci / "laptop_job.sh"), "daily"],
            env={
                "PATH": f"{tmp_path}:/usr/bin",
                "STREAMWORKS_FROM_MAIN": "test",
                "TRACE": str(trace),
                "RC": str(rc),
            },
            capture_output=True,
            text=True,
        )
        assert result.returncode == rc, result.stderr
        if rc:
            assert not trace.exists()
    assert trace.read_text().splitlines() == ["--if-changed"]
    assert "timer" in result.stderr


def test_publish_timer_and_lock(tmp_path: Path):
    import fcntl

    timer = (REPO / "deploy/systemd/laptop/streamworks-job@publish.timer").read_text()
    assert "OnUnitActiveSec=5min\n" in timer
    assert "Unit=streamworks-job@heartbeat.service\n" in timer
    env, snap, remote = _linear_publish(tmp_path)
    _ready(snap)
    with (tmp_path / "streamworks-publish.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = _run("publish_to_host.sh", "--if-changed", env=env)
        assert result.returncode == 0 and "outra publicação" in result.stdout
        assert (
            json.loads((remote / "playlists/current.json").read_text())["run_id"]
            == "run-a"
        )
    assert _run("publish_to_host.sh", "--heartbeat", env=env).returncode == 0
    assert (
        json.loads((remote / "playlists/current.json").read_text())["run_id"] == "run-b"
    )
