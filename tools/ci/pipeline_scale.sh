#!/usr/bin/env bash
# Um cgroup por etapa, só loopback. O Compose só vê a cópia descartável.
set -euo pipefail
cd "$(dirname "$0")/../.."
memory="${MEMORY_MIB:-1024}"
[[ "$memory" =~ ^[1-9][0-9]*$ ]] || exit 2
mkdir -p coverage
report=$PWD/coverage/pipeline-scale.jsonl
work=$(mktemp -d /mnt/devcache/tmp/cov13-XXXXXXXX)
project=${work##*/}
project=${project,,}
image="$project:scale"
cleanup() {
  if [[ -s "$work/image" && $(docker image inspect -f '{{.Id}}' "$image" 2>/dev/null) == "$(cat "$work/image")" ]]; then
    docker image rm "$image" >/dev/null
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 130' INT TERM
mkdir -p "$work"/{fixture,config,data,playlists,logs,locks,deploy/docker,bin}
printf '{"memory_mib":%d}\n' "$memory" > "$work/fixture/report.jsonl"
cp "$work/fixture/report.jsonl" "$report"

# Não copie config, .env, overrides locais nem os arquivos do Hub instalado.
tar --exclude=__pycache__ -cf - src tools/ci tools/docker apps/hub/package.json streamworks \
  pyproject.toml README.md LICENSE requirements-runtime.txt \
  deploy/docker/{Dockerfile,requirements-*.txt,streamworks.cron,compose.yml} |
  tar -C "$work" -xf -
cd "$work"

# Execute os dois scripts de host sem dar ao setup acesso ao daemon ou ao
# Tailscale. Até o inventário da limpeza é sintético.
cat > bin/docker <<'EOF'
#!/bin/sh
case "$*" in
  "compose version"|"compose config --quiet"|"compose build control-room"|"system df") ;;
  "compose up -d --no-build unbound control-room scheduler tor gateway") touch "$HOME/setup-ok" ;;
  "images streamworks-local "*) echo streamworks-local:fixture ;;
  "images "*) echo "fixture <none> antiga" ;;
  *) exit 2 ;;
esac
EOF
chmod +x bin/docker
ln -s /bin/false bin/tailscale
touch config/{sources,blocked_hosts}.txt
sandbox=(env -i "HOME=$work" "PATH=$work/bin:/usr/bin:/bin" "STREAMWORKS_LOCAL_STATE=$work/state")
"${sandbox[@]}" bash tools/docker/setup_local.sh >/dev/null
test -f setup-ok && test -s state/config/gui_settings.json || exit 1
"${sandbox[@]}" KEEP_LOCAL_TAGS=0 KEEP_UNTAGGED=0 bash tools/docker/host_cleanup.sh --dry-run > cleanup.log
grep -Fq 'dry-run: docker rmi antiga' cleanup.log
grep -Fq 'dry-run: docker rmi streamworks-local:fixture' cleanup.log

# Descarte os tokens gerados pelo setup antes do build e do compose.
rm -rf bin state deploy/docker/.env
docker build --build-arg STREAMWORKS_UID="$(id -u)" --build-arg STREAMWORKS_GID="$(id -g)" \
  --iidfile "$work/image" -t "$image" -f deploy/docker/Dockerfile .
cat > deploy/docker/.env <<EOF
STREAMWORKS_UID=$(id -u)
STREAMWORKS_GID=$(id -g)
STREAMWORKS_CONFIG_DIR=$work/config
STREAMWORKS_DATA_DIR=$work/data
STREAMWORKS_PLAYLISTS_DIR=$work/playlists
STREAMWORKS_LOGS_DIR=$work/logs
SCALE_MEMORY=$memory
IPTV_DAILY_VOD=1
EOF
compose=(env -i "PATH=$PATH" "HOME=$HOME" docker compose -p "$project"
  --env-file deploy/docker/.env -f deploy/docker/compose.yml -f tools/ci/pipeline_scale.compose.yml)
"${compose[@]}" config --quiet
for stage in prepare fetch merge linear vod validate; do
  rc=0
  "${compose[@]}" run --rm --no-deps --pull never -T pipeline-runner bash -euc '
    .venv/bin/python tools/ci/container_env.py snapshot --env-file .env
    source tools/ci/load_env.sh
    streamworks_load_env "$PWD"
    test "$IPTV_DAILY_VOD" = 0
    exec .venv/bin/python tools/ci/pipeline_scale.py "$@"
  ' scale "$stage" "$@" --memory-mib "$memory" || rc=$?
  if ((rc)); then
    printf '{"failed_stage":"%s","docker_exit":%d}\n' "$stage" "$rc" >> "$work/fixture/report.jsonl"
  fi
  cp "$work/fixture/report.jsonl" "$report"
  if ((rc)); then exit "$rc"; fi
done
