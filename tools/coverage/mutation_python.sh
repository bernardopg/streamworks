#!/usr/bin/env bash
# COV-04. Instale requirements-runtime.txt e .github/ci-tools/requirements-mutation.txt.
set -euo pipefail
cd "$(dirname "$0")/../.."
target=${1:-all}
out="$PWD/coverage/mutation/$target"
case "$target" in all|pipeline|catalog|vod|jobs|control) ;; *) echo "Alvo inválido: $target" >&2; exit 2 ;; esac
mkdir -p "$out"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work"/{src,tests}
cp src/*.py "$work/src/"
cp tests/{conftest,test_merge_mutation,test_backend_mutation}.py "$work/tests/"
cd "$work"
unset PYTHONPATH
# O filtro da CLI limita a execução, mas ainda geraria mutantes para 18 mil
# linhas. Marque só na cópia os intervalos fora das funções selecionadas.
python - "$target" <<'PY'
import ast
import json
import sys
from pathlib import Path

targets = {
    "pipeline": ("iptv_pipeline", {"_first_url", "_filtered_origin", "_prefer_origin", "_unescape_extinf_attr", "escape_attr", "is_host_blocked", "_split_extinf_body"}),
    "jobs": ("runtime_settings", {"job_calendars", "_values", "shell_exports"}),
    "control": ("control_room_server", {"_count_damage_markers", "_authorized_mutation", "_device_authorized", "_json_etag", "_validate_sources_text", "_if_none_match_matches", "not_modified_response"}),
    "catalog": ("iptv_catalog", {"catalog_url_key", "canonicalize_stream_url"}),
    "vod": ("iptv_vod_catalog", {"_fold", "_public_source"}),
}
paths = []
for name, (module, wanted) in targets.items():
    if sys.argv[1] not in ("all", name):
        continue
    path = Path(f"src/{module}.py")
    paths.append(str(path))
    source = path.read_text()
    lines = source.splitlines(keepends=True)
    selected = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    if {n.name for n in selected} != wanted:
        raise SystemExit(f"Função ausente em {module}")
    pos = 0
    with path.open("w") as f:
        for node in selected:
            start = min([node.lineno] + [d.lineno for d in node.decorator_list]) - 1
            if start > pos:
                f.write("# pragma: no mutate start\n")
                f.writelines(lines[pos:start])
                f.write("# pragma: no mutate end\n")
            f.writelines(lines[start:node.end_lineno])
            pos = node.end_lineno
        f.write("# pragma: no mutate start\n")
        f.writelines(lines[pos:])
        f.write("# pragma: no mutate end\n")
Path("pyproject.toml").write_text(f"""[tool.mutmut]
source_paths = ["src/"]
only_mutate = {json.dumps(paths)}
pytest_add_cli_args_test_selection = ["tests/test_merge_mutation.py", "tests/test_backend_mutation.py"]
""")
PY
nice -n 15 mutmut run --max-children 3 2>&1 | tee "$out/run.log"
mutmut results --all true > "$out/results.txt"
mutmut export-cicd-stats
cp mutants/mutmut-cicd-stats.json "$out/"
while read -r mutant state; do
    if [[ $state == survived ]]; then
        mutmut show "${mutant%:}"
    fi
done < "$out/results.txt" > "$out/survivors.diff"
awk -F '[. ]+' '
    { total[$2]++; if ($NF == "killed") killed[$2]++ }
    END {
        if (!NR) exit 1
        for (m in total) {
            printf "%s %d/%d (%.2f%%)\n", m, killed[m], total[m], 100*killed[m]/total[m]
            if (100*killed[m] < 85*total[m]) failed=1
        }
        exit failed+0
    }
' "$out/results.txt" | tee "$out/summary.txt"
