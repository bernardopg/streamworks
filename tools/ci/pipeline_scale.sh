#!/usr/bin/env bash
# Um cgroup novo por etapa. O único servidor acessível é o do próprio loopback.
set -euo pipefail
cd "$(dirname "$0")/../.."
memory="${MEMORY_MIB:-1024}"
[[ "$memory" =~ ^[1-9][0-9]*$ ]] || exit 2
mkdir -p coverage
report=coverage/pipeline-scale.jsonl
work=$(mktemp -d /mnt/devcache/tmp/cov13-XXXXXXXX)
project=${work##*/}
project=${project,,}
cleanup() {
  if [[ -s "$work/cid" ]]; then
    docker rm -f "$(cat "$work/cid")" >/dev/null 2>&1 || true
  fi
  if [[ -s "$work/image" ]]; then
    docker image rm "$project" >/dev/null 2>&1 || true
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 130' INT TERM
mkdir "$work/fixture"
printf '{"memory_mib":%d}\n' "$memory" > "$work/fixture/report.jsonl"
cp "$work/fixture/report.jsonl" "$report"
# O launcher confere o manifesto do Hub. Nenhuma config do checkout entra na imagem.
tar --exclude=__pycache__ -cf - src tools/ci apps/hub/package.json streamworks \
  pyproject.toml README.md LICENSE requirements-runtime.txt \
  deploy/docker/{Dockerfile,requirements-*.txt,streamworks.cron} |
  docker build --build-arg STREAMWORKS_UID="$(id -u)" --build-arg STREAMWORKS_GID="$(id -g)" \
    --iidfile "$work/image" -t "$project" -f deploy/docker/Dockerfile -
mounts=(-v "$work/fixture:/fixture")
for dir in config data playlists logs; do
  mkdir "$work/$dir"
  mounts+=(-v "$work/$dir:/opt/streamworks/$dir")
done
for stage in prepare fetch merge linear vod validate; do
  rm -f "$work/cid"
  rc=0
  docker run --rm --cidfile "$work/cid" --name "$project" --network none \
    --memory "${memory}m" --memory-swap "${memory}m" "${mounts[@]}" \
    -e STREAMWORKS_RUN_ID=scale -e IPTV_DAILY_VOD=0 -e IPTV_CATALOG_MODE=shadow \
    "$project" .venv/bin/python tools/ci/pipeline_scale.py "$stage" "$@" || rc=$?
  if ((rc)); then
    printf '{"failed_stage":"%s","docker_exit":%d}\n' "$stage" "$rc" >> "$work/fixture/report.jsonl"
  fi
  cp "$work/fixture/report.jsonl" "$report"
  if ((rc)); then exit "$rc"; fi
done
