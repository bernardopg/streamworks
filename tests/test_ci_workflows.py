"""Regras de coerência dos workflows do GitHub Actions."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / ".github"
WORKFLOWS = GITHUB / "workflows"
ACTIONS = GITHUB / "actions"
CI_IMAGES = GITHUB / "ci-images" / "Dockerfile"
RELEASE_SECRETS = {
    "ANDROID_RELEASE_KEYSTORE_BASE64",
    "STREAMWORKS_STORE_PASSWORD",
    "STREAMWORKS_KEY_ALIAS",
    "STREAMWORKS_KEY_PASSWORD",
    "AUR_SSH_PRIVATE_KEY_B64",
    "AUR_SSH_KNOWN_HOSTS",
    "RELEASE_GPG_PRIVATE_KEY_B64",
    "RELEASE_GPG_PASSPHRASE",
}


# Jobs do `ci.yml` que o `CI ok` não espera. Entrar aqui é decisão, não descuido.
CI_OK_EXCEPTIONS = {"android-emulator-experimental"}


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), path
    # PyYAML (YAML 1.1) lê a chave `on` como booleano.
    if True in data:
        data["on"] = data.pop(True)
    return data


def _workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml"))


def _action_files() -> list[Path]:
    return sorted(ACTIONS.glob("*/action.yml"))


def _code_lines(path: Path) -> list[str]:
    """Linhas sem comentários: eles citam o padrão errado para explicar o certo."""
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]


def _ci_jobs() -> dict[str, Any]:
    jobs = _load(WORKFLOWS / "ci.yml")["jobs"]
    assert isinstance(jobs, dict)
    return jobs


def _ci_image_stages() -> dict[str, str]:
    stages: dict[str, str] = {}
    for line in CI_IMAGES.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^FROM\s+(\S+)\s+AS\s+(\S+)\s*$", line, flags=re.IGNORECASE)
        if match:
            stages[match.group(2)] = match.group(1)
    return stages


def test_every_remote_action_is_pinned_by_commit_sha() -> None:
    """Tag de action é mutável; só o SHA garante o código que roda com os secrets.

    O comentário `# vX.Y.Z` na mesma linha é o que o Dependabot atualiza junto.
    """
    pinned = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*$")
    for path in [*_workflow_files(), *_action_files()]:
        for line in _code_lines(path):
            match = re.search(r"\buses:\s*(\S.*)$", line)
            if not match:
                continue
            ref = match.group(1).strip()
            if ref.startswith("./"):
                continue
            assert pinned.match(ref), f"{path.name}: action sem pin por SHA: {ref}"


def test_workflows_default_to_read_only_token() -> None:
    for path in _workflow_files():
        permissions = _load(path).get("permissions")
        assert permissions in ({"contents": "read"}, "read-all"), (
            f"{path.name}: permissions de topo precisa ser só leitura"
        )


def test_flatpak_runs_when_the_electron_side_changes() -> None:
    """O processo principal decide porta, sandbox e pastas do pacote.

    O workflow fica fora do `CI ok`, então o filtro é a única garantia de que a
    mudança passa por um Flatpak de verdade.
    """
    import fnmatch

    paths = _load(WORKFLOWS / "flatpak.yml")["on"]["pull_request"]["paths"]
    main = "apps/hub/src/main"
    for changed in (
        f"{main}/pythonBackend.ts",
        f"{main}/index.ts",
        f"{main}/desktop.ts",
        f"{main}/launcher.ts",
        f"{main}/flatpak.ts",
        "apps/hub/src/preload/index.ts",
        "apps/hub/package.json",
        "apps/hub/bun.lock",
        "apps/hub/e2e/flatpak.spec.ts",
        "packaging/flatpak/streamworks-hub.sh",
        "tools/build_flatpak.sh",
        "tools/prepare_python_runtime.sh",
        "requirements-runtime.txt",
        ".github/workflows/flatpak.yml",
    ):
        assert (ROOT / changed).is_file(), changed
        assert any(fnmatch.fnmatch(changed, path) for path in paths), changed
    assert "flatpak" not in _ci_jobs()


def test_ci_gate_aggregates_every_job() -> None:
    """`CI ok` é o único check exigido no `main`; um job fora dele não bloqueia.

    Só os emuladores experimentais ficam de fora: na espera, um deles atrasou o
    `CI ok` em 70 s (run 52620654333).
    """
    jobs = _ci_jobs()
    gate = jobs["ci-ok"]
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == set(jobs) - {"ci-ok"} - CI_OK_EXCEPTIONS
    # Nenhum gate pode esperar um experimental por tabela.
    for name in set(jobs) - CI_OK_EXCEPTIONS:
        assert not CI_OK_EXCEPTIONS & set(jobs[name].get("needs", [])), name


def test_ci_runs_with_pipefail() -> None:
    """Sem `shell: bash` explícito, `pytest | tee` mascararia a reprovação."""
    for name in ("ci.yml", "audit.yml", "release.yml"):
        workflow = _load(WORKFLOWS / name)
        assert workflow["defaults"]["run"]["shell"] == "bash", name


def test_schedule_runs_only_the_audit_not_the_whole_gate() -> None:
    """A agenda semanal procura CVE nova; repetir a suíte inteira não acha nada."""
    assert "schedule" not in _load(WORKFLOWS / "ci.yml")["on"]
    audit = _load(WORKFLOWS / "audit.yml")
    assert audit["on"]["schedule"]
    assert "workflow_call" in audit["on"]
    assert _ci_jobs()["audit"]["uses"] == "./.github/workflows/audit.yml"


def test_release_reuses_the_full_ci_gate() -> None:
    release = _load(WORKFLOWS / "release.yml")
    assert release["on"]["push"]["tags"] == ["v[0-9]+.[0-9]+.[0-9]+"]
    assert release["jobs"]["ci"]["uses"] == "./.github/workflows/ci.yml"
    assert "workflow_call" in _load(WORKFLOWS / "ci.yml")["on"]
    for name in ("package-linux", "package-android"):
        assert "ci" in release["jobs"][name]["needs"], name
    # Uma release pela metade é pior que esperar.
    assert release["concurrency"]["cancel-in-progress"] is False


def test_release_secrets_only_reach_jobs_in_the_release_environment() -> None:
    """O ambiente `release` só libera tags `v*.*.*` e o `main`, nunca um PR."""
    for path in _workflow_files():
        for name, job in _load(path)["jobs"].items():
            text = yaml.safe_dump(job)
            used = {secret for secret in RELEASE_SECRETS if secret in text}
            if used:
                assert job.get("environment") == "release", (
                    f"{path.name}:{name} usa {sorted(used)} fora do ambiente release"
                )


def test_release_ships_the_kodi_addon_under_the_signed_checksums() -> None:
    steps = _load(WORKFLOWS / "release.yml")["jobs"]["release-manifest"]["steps"]
    script = next(run for step in steps if "SHA256SUMS" in (run := step.get("run", "")))
    built = script.index("tools/build_kodi_addon.py")
    listed = script.index("plugin.video.*.zip addons.xml; do")
    assert built < listed < script.index("> SHA256SUMS")


def test_dry_run_never_publishes() -> None:
    jobs = _load(WORKFLOWS / "release.yml")["jobs"]
    assert jobs["publish-release"]["if"] == "needs.prepare.outputs.publish == 'true'"
    aur = yaml.safe_dump(jobs["publish-aur"])
    assert "git push origin master" in aur
    push_step = next(
        step
        for step in jobs["publish-aur"]["steps"]
        if "git push" in step.get("run", "")
    )
    assert push_step["if"] == "env.PUBLISH == 'true'"


def test_android_debug_starts_without_waiting_for_lint() -> None:
    jobs = _ci_jobs()
    assert jobs["android-debug"]["needs"] == ["changes"]
    assert set(jobs["android-emulator-smoke"]["needs"]) == {"changes", "android-debug"}


def test_api34_blocks_the_merge_and_the_experimental_emulators_do_not() -> None:
    """ATV-02: mesma receita nos três AVDs, e só a API 34 decide o merge."""
    jobs = _ci_jobs()
    required = jobs["android-emulator-smoke"]
    experimental = jobs["android-emulator-experimental"]
    assert "android-emulator-smoke" in jobs["ci-ok"]["needs"]
    assert "continue-on-error" not in required
    assert experimental["continue-on-error"] is True
    assert experimental["strategy"]["fail-fast"] is False

    action = "./.github/actions/android-emulator-smoke"
    for job in (required, experimental):
        assert [step["uses"].split("@")[0] for step in job["steps"]] == [
            "actions/checkout",
            action,
        ]
    assert required["steps"][1]["with"] == {
        "profile": "api34",
        "image": "system-images;android-34;default;x86_64",
    }
    assert experimental["strategy"]["matrix"]["include"] == [
        {
            "profile": "tv24",
            "image": "system-images;android-24;android-tv;x86",
            "test-class": "com.streamworks.android.TvFocusTest",
        },
        {
            "profile": "api37",
            "image": "system-images;android-37.2;default;x86_64",
            "test-class": "",
        },
    ]


def test_emulator_smoke_runs_the_whole_suite_unless_a_class_is_given(
    tmp_path: Path,
) -> None:
    import subprocess

    steps = _load(ACTIONS / "android-emulator-smoke" / "action.yml")["runs"]["steps"]
    script = next(s["run"] for s in steps if "am instrument" in s.get("run", ""))
    mock = 'adb() { echo "adb $*"; echo "$RESULT"; }\n'
    for test_class, result, ok, expected in [
        ("", "OK (96 tests)", True, "instrument -w com."),
        ("a.TvTest", "OK (1 test)", True, "instrument -w -e class a.TvTest com."),
        ("", "OK (0 tests)", False, "instrument -w com."),
        ("", "INSTRUMENTATION_ABORTED: System has crashed.", False, "instrument"),
    ]:
        run = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", mock + script],
            cwd=tmp_path,
            env={"TEST_CLASS": test_class, "RESULT": result},
            text=True,
            capture_output=True,
        )
        assert (run.returncode == 0) is ok, (result, run.stderr)
        assert expected in run.stdout


def test_benchmark_history_workflow_contract() -> None:
    """UX-10: leitura mínima, uma por vez, motivo do recomeço fora do shell."""
    workflow = _load(WORKFLOWS / "android-benchmark.yml")
    job = workflow["jobs"]["benchmark"]
    assert job["permissions"] == {"actions": "read", "contents": "read"}
    assert workflow["concurrency"].get("cancel-in-progress", False) is False
    assert workflow["on"]["workflow_dispatch"]["inputs"]["reset_reference"] == {
        "description": "Recomeça a referência do histórico. Escreva o motivo "
        "(ex.: imagem nova do emulador); vazio mantém a referência.",
        "type": "string",
        "default": "",
    }
    compare = next(s for s in job["steps"] if "_history.py" in s.get("run", ""))
    assert compare["env"]["RESET"] == "${{ inputs.reset_reference }}"
    assert '--reset "$RESET"' in compare["run"]
    upload = next(
        s
        for s in job["steps"]
        if (s.get("with") or {}).get("name") == "android-benchmark-history"
    )
    # A medição reprovada também precisa chegar à próxima execução.
    assert upload["if"] == "always() && hashFiles('history/history.json') != ''"


def test_python_floor_and_top_of_matrix() -> None:
    """3.11 é o piso de `requires-python`; 3.15 é o topo coberto à parte."""
    action = _load(ACTIONS / "setup-python-env" / "action.yml")
    assert action["inputs"]["python-version"]["default"] == "3.11"
    jobs = _ci_jobs()
    for name in ("pytest", "ruff", "mypy", "python-benchmarks"):
        steps = jobs[name]["steps"]
        setup = next(
            s for s in steps if s.get("uses") == "./.github/actions/setup-python-env"
        )
        assert "python-version" not in setup.get("with", {}), name
    versions = jobs["pytest-versions"]
    assert "strategy" not in versions
    setup = next(
        s
        for s in versions["steps"]
        if s.get("uses") == "./.github/actions/setup-python-env"
    )
    assert setup["with"]["python-version"] == "3.15"


def test_python_benchmark_retries_noise_without_weakening_limits() -> None:
    step = _ci_jobs()["python-benchmarks"]["steps"][-1]["run"]
    assert step.count("pytest tests/test_benchmarks.py") == 2
    assert "||" in step
    assert "--cov" not in step


def test_coverage_gate_is_enforced_in_ci() -> None:
    run = "\n".join(step.get("run", "") for step in _ci_jobs()["pytest"]["steps"])
    assert "--cov-fail-under=93" in run
    assert "--cov-branch" in run
    assert "-W error" in run


def test_python_suite_runs_in_parallel_with_a_hashed_xdist() -> None:
    """COV-21: os dois extremos da matriz usam todos os núcleos do runner."""
    for name in ("pytest", "pytest-versions"):
        run = "\n".join(step.get("run", "") for step in _ci_jobs()[name]["steps"])
        assert "-n auto --dist worksteal" in run, name
        assert "-W error" in run, name
    action = (ACTIONS / "setup-python-env" / "action.yml").read_text(encoding="utf-8")
    assert (
        "pip install --require-hashes --no-deps "
        "-r .github/ci-tools/requirements-xdist.txt" in action
    )


def test_hub_e2e_runs_every_playwright_project() -> None:
    """Grupo do Playwright fora da matriz seria E2E que o CI deixa de rodar."""
    config = (ROOT / "apps/hub/playwright.config.ts").read_text(encoding="utf-8")
    projects = re.findall(r"\{ name: '(\w+)'", config)
    job = _ci_jobs()["hub-e2e"]
    assert job["strategy"]["matrix"]["project"] == projects
    assert len(projects) == 3
    # O último é o complemento dos outros: nenhum arquivo fica sem grupo.
    assert "testIgnore: [recovery, fallbacks]" in config
    run = "\n".join(step.get("run", "") for step in job["steps"])
    assert '--project="$PROJECT"' in run


def test_bun_cache_has_a_single_writer() -> None:
    writers = []
    for path in _workflow_files():
        for name, job in _load(path)["jobs"].items():
            for step in job.get("steps", []):
                if step.get("uses") != "./.github/actions/setup-hub":
                    continue
                if step.get("with", {}).get("save-cache") == "true":
                    writers.append(f"{path.name}:{name}")
    assert writers == ["ci.yml:eslint"]


def test_instrumentation_guard_matches_am_instrument_format() -> None:
    """`INSTRUMENTATION_CODE` só aparece com `am instrument -r`.

    Sem `-r` a saída é legível e o grep nunca casa, reprovando um job cujos
    testes passaram — foi exatamente o que derrubou `android-emulator-smoke`.
    """
    for path in [*_workflow_files(), *_action_files()]:
        text = "\n".join(_code_lines(path))
        if "am instrument" not in text or re.search(r"am instrument\s+-r", text):
            continue
        assert "INSTRUMENTATION_CODE" not in text, (
            f"{path.name} verifica INSTRUMENTATION_CODE sem `am instrument -r`"
        )


def test_shellcheck_is_pinned_and_never_installed_from_apt() -> None:
    """C8: o apt do Debian 13 entrega 0.10; CI e ambiente local usam 0.12.

    A divergência já reprovou a tag `v1.1.15` num SC2015 que passava local.
    """
    assert _ci_image_stages()["shellcheck"].startswith(
        "koalaman/shellcheck-alpine:v0.12"
    )
    for path in [*_workflow_files(), *_action_files()]:
        for line in _code_lines(path):
            if "apt-get install" in line or "pacman -S" in line:
                assert "shellcheck" not in line, f"{path.name} instala shellcheck"


def test_ci_images_are_pinned_by_digest_and_referenced_stages_exist() -> None:
    """O Dependabot atualiza tag e digest; uma tag solta mudaria a toolchain."""
    stages = _ci_image_stages()
    assert stages
    for name, image in stages.items():
        assert re.search(r":[^@]+@sha256:[0-9a-f]{64}$", image), f"{name}: {image}"
    used = set()
    for path in _workflow_files():
        used |= set(
            re.findall(r"ci_image\.sh ([\w-]+)", path.read_text(encoding="utf-8"))
        )
    assert used
    assert used <= set(stages), f"estágios ausentes: {sorted(used - set(stages))}"


def test_dependabot_covers_every_manifest_and_keeps_renovate_rules() -> None:
    config = _load(GITHUB / "dependabot.yml")
    updates = config["updates"]
    covered = set()
    for update in updates:
        for directory in update.get("directories", [update.get("directory")]):
            covered.add((update["package-ecosystem"], directory))
    for expected in (
        ("pip", "/"),
        ("pip", "/deploy/docker"),
        ("pip", "/.github/ci-tools"),
        ("bun", "/apps/hub"),
        ("bun", "/site"),
        ("gradle", "/apps/android"),
        ("github-actions", "/"),
        ("github-actions", "/.github/actions/*"),
        ("docker", "/.github/ci-images"),
        ("docker", "/deploy/docker"),
        ("docker-compose", "/deploy/docker"),
    ):
        assert expected in covered, expected

    bun = next(
        u
        for u in updates
        if u["package-ecosystem"] == "bun" and u["directory"] == "/apps/hub"
    )
    assert {
        "dependency-name": "typescript",
        "update-types": ["version-update:semver-major"],
    } in (bun["ignore"])
    assert "electron" in bun["groups"]["electron"]["patterns"]
    pip = next(
        u for u in updates if u["package-ecosystem"] == "pip" and u["directory"] == "/"
    )
    assert pip["groups"]["python-dev-deps"]["update-types"] == ["minor", "patch"]


def test_automerge_is_limited_to_maintainer_and_dependabot() -> None:
    """Auto-merge por padrão só para o dono do repositório e o Dependabot.

    PR de fork, rascunho ou com o label de exclusão fica de fora, e o merge
    sempre espera o gate (`--auto`). O token próprio existe porque merge feito
    com o GITHUB_TOKEN não dispara os workflows do `main`.
    """
    assert not (WORKFLOWS / "dependabot-automerge.yml").exists()
    workflow = (WORKFLOWS / "automerge.yml").read_text(encoding="utf-8")
    data = _load(WORKFLOWS / "automerge.yml")
    job = data["jobs"]["automerge"]
    condition = " ".join(job["if"].split())
    assert "github.event.pull_request.user.login == 'dependabot[bot]'" in condition
    assert (
        "github.event.pull_request.user.login == github.repository_owner" in condition
    )
    assert (
        "github.event.pull_request.head.repo.full_name == github.repository"
        in condition
    )
    assert "github.event.pull_request.draft == false" in condition
    assert "'sem-automerge'" in condition
    assert "pull_request_target" not in workflow
    assert workflow.count("gh pr merge --auto") == 2
    assert "gh pr merge --squash" not in workflow
    assert "secrets.AUTOMERGE_TOKEN" in workflow
    assert job["permissions"] == {"contents": "write", "pull-requests": "write"}
    assert data["permissions"] == {"contents": "read"}


def test_gitlab_ci_is_gone() -> None:
    """A migração para o GitHub é completa: nada de pipeline paralelo esquecido."""
    for legacy in (".gitlab-ci.yml", ".gitlab", "renovate.json"):
        assert not (ROOT / legacy).exists(), legacy


def test_checkout_never_persists_the_token() -> None:
    """Nenhum job faz push com o GITHUB_TOKEN; credencial em .git/config só
    vazaria para artifact, cache ou passo seguinte (zizmor: artipacked)."""
    for path in [*_workflow_files(), *_action_files()]:
        data = _load(path)
        jobs = data.get("jobs") or {"action": data.get("runs", {})}
        for name, job in jobs.items():
            for step in job.get("steps") or []:
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    with_ = step.get("with") or {}
                    assert with_.get("persist-credentials") is False, (path, name)


def test_dependabot_cooldown_is_at_least_a_week_everywhere() -> None:
    for update in _load(GITHUB / "dependabot.yml")["updates"]:
        cooldown = update.get("cooldown") or {}
        assert cooldown.get("default-days", 0) >= 7, update["package-ecosystem"]


def test_secret_scanners_gate_every_change() -> None:
    steps = _ci_jobs()["secrets"]["steps"]
    checkout = steps[0]
    # TruffleHog precisa do histórico para varrer cada commit novo.
    assert checkout["with"]["fetch-depth"] == 0
    script = "\n".join(str(step.get("run", "")) for step in steps)
    assert "ci_image.sh trufflehog" in script and "--results=verified" in script
    assert "--fail" in script
    assert "ci_image.sh gitleaks" in script and "--config .gitleaks.toml" in script
    assert (ROOT / ".gitleaks.toml").is_file()
    stages = _ci_image_stages()
    for tool in ("trufflehog", "gitleaks", "zizmor", "osv-scanner"):
        assert tool in stages, tool
    config_steps = "\n".join(
        str(step.get("run", "")) for step in _ci_jobs()["ci-config"]["steps"]
    )
    assert "ci_image.sh zizmor" in config_steps


def test_production_python_dependencies_are_hash_pinned() -> None:
    """Runtime portátil e imagem Docker só instalam o que tem pin e sha256."""
    for name in (
        "requirements-runtime.txt",
        "deploy/docker/requirements-docker.txt",
        "deploy/docker/requirements-build.txt",
        ".github/ci-tools/requirements-audit.txt",
        ".github/ci-tools/requirements-xdist.txt",
    ):
        text = (ROOT / name).read_text(encoding="utf-8")
        blocks = re.split(r"\n(?=[A-Za-z0-9])", text.split("\n\n")[-1].strip())
        pins = [block for block in blocks if "==" in block.split("\n")[0]]
        assert pins, name
        for block in pins:
            assert "--hash=sha256:" in block, (name, block.split()[0])

    dockerfile = (ROOT / "deploy/docker/Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM \S+@sha256:[0-9a-f]{64}$", dockerfile, re.M)
    installs = re.findall(r"pip install[^&]*", dockerfile)
    assert installs and all(
        "--require-hashes" in cmd or "--no-deps" in cmd for cmd in installs
    )
    assert "--upgrade pip" not in dockerfile
    runtime = (ROOT / "tools/prepare_python_runtime.sh").read_text(encoding="utf-8")
    assert "--require-hashes" in runtime


def test_openssf_answers_cover_every_passing_criterion() -> None:
    """`.bestpractices.json` é lido pelo site do OpenSSF Best Practices.

    Cada critério tem status e justificativa, nenhum fica em "?" (o site
    ignora), e a tabela da documentação lista os mesmos critérios e status.
    """
    answers = json.loads((ROOT / ".bestpractices.json").read_text(encoding="utf-8"))
    statuses = {
        key.removesuffix("_status"): value
        for key, value in answers.items()
        if key.endswith("_status")
    }
    assert len(statuses) == 67
    assert set(statuses.values()) <= {"Met", "N/A"}
    doc = (ROOT / "docs" / "reference" / "openssf-best-practices.md").read_text(
        encoding="utf-8"
    )
    for name, status in statuses.items():
        assert len(answers[f"{name}_justification"]) >= 10, name
        assert f"| `{name}` | {status} |" in doc, name


def test_coverage_pages_only_publishes_a_complete_report() -> None:
    """COV-02: coletor que falha deixa o componente sem medição e o Pages parado.

    O relatório monta com o que veio (o resumo diz o que faltou), mas
    ``complete`` só vira ``true`` com os coletores verdes, e tanto o
    artifact do Pages quanto o deploy dependem dele e do `main`.
    """
    jobs = _load(WORKFLOWS / "coverage.yml")["jobs"]
    report = jobs["report"]
    build = next(step for step in report["steps"] if step.get("id") == "build")
    script = build["run"]
    for result in ("PYTHON_RESULT", "HUB_RESULT", "ANDROID_RESULT", "EMULATOR_RESULT"):
        assert f'"${result}" = success' in script
        assert f'[ "${result}" = success ] || echo' in script
    assert "complete=true" in script and "complete=false" in script
    upload = next(
        step
        for step in report["steps"]
        if "upload-pages-artifact" in str(step.get("uses", ""))
    )
    assert "steps.build.outputs.complete == 'true'" in upload["if"]
    assert "refs/heads/main" in upload["if"]
    pages = jobs["pages"]
    assert "needs.report.outputs.complete == 'true'" in pages["if"]
    assert "refs/heads/main" in pages["if"]
    # Sem coletor nenhum o relatório nem roda.
    assert "needs.python.result == 'success'" in report["if"]


def test_changed_lines_include_android_only_when_it_was_measured() -> None:
    """PR sem Android pula o job dele e continua conferindo o resto."""
    job = _ci_jobs()["coverage-diff"]
    assert set(job["needs"]) == {"pytest", "vitest", "android-debug"}
    assert "needs.android-debug.result == 'skipped'" in job["if"]
    download = next(
        step
        for step in job["steps"]
        if (step.get("with") or {}).get("name") == "android-debug"
    )
    assert download["if"] == "needs.android-debug.result == 'success'"
    script = next(s for s in job["steps"] if "ANDROID" in (s.get("env") or {}))["run"]
    # O artefato sobe com raiz em `apps/android/app/build/`.
    assert "coverage/android/reports/coverage/test/debug/report.xml" in script


def test_ci_only_accepts_expected_skips() -> None:
    """Exercita o mesmo filtro jq que decide o único check obrigatório."""
    import subprocess

    script = _ci_jobs()["ci-ok"]["steps"][0]["run"]
    for event, android, job, result, ok in [
        ("pull_request", "false", "android-debug", "skipped", True),
        ("pull_request", "true", "android-debug", "skipped", False),
        ("pull_request", "false", "pytest", "skipped", False),
        ("pull_request", "false", "coverage-diff", "skipped", False),
        ("push", "true", "coverage-diff", "skipped", True),
        ("push", "false", "android-debug", "skipped", False),
        ("push", "", "pytest", "success", False),
        ("push", "true", "pytest", "cancelled", False),
        ("push", "true", "pytest", "failure", False),
    ]:
        results = {
            "changes": {"result": "success", "outputs": {"android": android}},
            job: {"result": result},
        }
        run = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", script],
            env={"EVENT": event, "RESULTS": json.dumps(results)},
            capture_output=True,
        )
        assert run.returncode == (0 if ok else 1), (job, event, run.stderr)


def test_release_retry_never_replaces_assets(tmp_path: Path) -> None:
    """Repete a publicação contra um gh falso, inclusive com um digest divergente."""
    import hashlib
    import subprocess

    job = _load(WORKFLOWS / "release.yml")["jobs"]["publish-release"]
    step = job["steps"][-1]
    assert "GH_TOKEN" not in job["env"]
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
    files = []
    for name in ("native", "archives", "android", "aur", "metadata"):
        directory = tmp_path / f"release-{name}"
        directory.mkdir()
        (directory / name).write_text(name)
        files.append(
            {
                "name": name,
                "digest": "sha256:" + hashlib.sha256(name.encode()).hexdigest(),
            }
        )
    mock = """
    gh() {
        case "$1 $2" in
            'release view') return 0 ;;
            'api repos/example/test/releases/tags/v1') echo "$RESPONSE" ;;
            'release upload') printf '%s\\n' "$@" ;;
            *) exit 42 ;;
        esac
    }
    """
    for assets, expected, output in [
        (files, 0, ""),
        (files[1:], 0, "release\nupload\nv1\nrelease-native/native\n"),
        (
            [*files[1:-1], {"name": "metadata", "digest": "sha256:wrong"}],
            1,
            "::error::",
        ),
        ([*files[1:], {"name": "native"}], 1, "::error::"),
    ]:
        run = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", mock + step["run"]],
            cwd=tmp_path,
            env={
                "GITHUB_REPOSITORY": "example/test",
                "TAG": "v1",
                "RESPONSE": json.dumps({"assets": assets}),
            },
            text=True,
            capture_output=True,
        )
        assert run.returncode == expected, run.stderr
        if expected:
            assert run.stdout.startswith(output)
            assert "upload" not in run.stdout
        else:
            assert run.stdout == output


def test_site_deploy_changes_runner_when_the_host_is_unreachable() -> None:
    """A máquina sem rota até a Hostinger nunca conecta; só outra resolve."""
    job = _load(WORKFLOWS / "site.yml")["jobs"]["hostinger"]
    strategy = job["strategy"]
    machines = strategy["matrix"]["machine"]
    assert len(machines) > 1
    assert strategy["max-parallel"] == 1, "dois rsync juntos misturam o site"
    assert strategy["fail-fast"] is True, "erro que não é de rota não se repete"

    steps = {step.get("id") or step.get("name"): step for step in job["steps"]}
    ssh = steps["ssh"]
    assert ssh["env"]["LAST_MACHINE"] == f"${{{{ matrix.machine == {machines[-1]} }}}}"
    # Sem SSH, nenhum passo que toca o servidor pode rodar.
    for name in ("Conferir a raiz remota", "backup", "rsync", "smoke"):
        assert steps[name]["if"] == "steps.ssh.outputs.ready == 'true'", name


def test_required_artifacts_are_not_optional() -> None:
    for name in ("coverage.yml", "release.yml"):
        for job in _load(WORKFLOWS / name)["jobs"].values():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("actions/upload-artifact@"):
                    assert step["with"]["if-no-files-found"] == "error"


def test_android_scope_survives_large_diff(tmp_path: Path) -> None:
    """grep -q pode fechar cedo e derrubar printf por SIGPIPE com pipefail."""
    import subprocess

    output = tmp_path / "output"
    mock = """gh() {
        echo 'apps/android/app/build.gradle.kts'
        printf 'docs/%080d.md\\n' {1..5000}
    }
    """
    subprocess.run(
        [
            "bash",
            "-eo",
            "pipefail",
            "-c",
            mock + _ci_jobs()["changes"]["steps"][0]["run"],
        ],
        env={"EVENT": "pull_request", "GITHUB_OUTPUT": str(output)},
        check=True,
    )
    assert output.read_text() == "android=true\n"


def test_coverage_requires_every_nonempty_input(tmp_path: Path) -> None:
    """Status verde sem um dos arquivos não autoriza publicação no Pages."""
    import subprocess

    report = _load(WORKFLOWS / "coverage.yml")["jobs"]["report"]
    step = next(s for s in report["steps"] if s.get("id") == "build")
    mock = "python3() { return 0; }\n"
    files = re.findall(r"\[ -s (coverage/\S+) \]", step["run"])
    assert len(files) == 6
    for name in files:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("data")
    (tmp_path / "coverage/site").mkdir()
    (tmp_path / "coverage/site/summary.md").touch()
    output = tmp_path / "output"
    for valid in [True, False]:
        if not valid:
            output.unlink()
            (tmp_path / files[0]).write_bytes(b"")
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", mock + step["run"]],
            cwd=tmp_path,
            env={
                **dict.fromkeys(step["env"], "success"),
                "GITHUB_OUTPUT": str(output),
                "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            },
        )
        assert result.returncode == (0 if valid else 1)
        if valid:
            assert output.read_text() == "complete=true\n"
        else:
            assert not output.exists()


def test_android_coverage_needs_unit_and_emulator_reports(tmp_path: Path) -> None:
    """COV-10: só um dos dois relatórios derrubaria o Android abaixo do piso."""
    import subprocess

    report = _load(WORKFLOWS / "coverage.yml")["jobs"]["report"]
    assert "android-emulator" in report["needs"]
    step = next(s for s in report["steps"] if s.get("id") == "build")
    unit = tmp_path / "coverage/coverage-android/android-unit.xml"
    unit.parent.mkdir(parents=True)
    unit.write_text("data")
    (tmp_path / "coverage/site").mkdir()
    (tmp_path / "coverage/site/summary.md").touch()
    mock = 'python3() { printf "%s\n" "$@" > args; }\n'
    env = {
        **dict.fromkeys(step["env"], "success"),
        "EMULATOR_RESULT": "failure",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    command = ["bash", "-eo", "pipefail", "-c", mock + step["run"]]
    subprocess.run(command, cwd=tmp_path, env=env, check=True)
    assert "android" not in (tmp_path / "args").read_text()
    assert (tmp_path / "output").read_text() == "complete=false\n"
    assert "Android no emulador: failure" in (tmp_path / "summary").read_text()

    emulator = tmp_path / "coverage/coverage-android-instrumented"
    emulator.mkdir()
    (emulator / "android-instrumented.xml").write_text("data")
    subprocess.run(command, cwd=tmp_path, env=env, check=True)
    args = (tmp_path / "args").read_text()
    assert "android-unit.xml" in args and "android-instrumented.xml" in args


def test_hub_matrix_reuses_one_build_and_only_packages_in_its_project() -> None:
    jobs = _ci_jobs()
    assert "build-hub" in jobs["hub-e2e"]["needs"]
    assert {"eslint", "typescript", "vitest", "build-hub", "hub-e2e"} <= set(
        jobs["ci-ok"]["needs"]
    )
    steps = jobs["hub-e2e"]["steps"]
    download = next(s for s in steps if s.get("with", {}).get("name") == "hub-out")
    assert download["with"]["path"] == "apps/hub/out"
    (package,) = [s for s in steps if "package:linux:" in s.get("run", "")]
    assert steps.index(download) < steps.index(package)
    assert package["if"] == "matrix.project == 'alternativas'"
    assert "STREAMWORKS_HUB_PACKAGE=dist/linux-unpacked" in package["run"]
    scripts = json.loads((ROOT / "apps/hub/package.json").read_text())["scripts"]
    assert "npm run package:linux:from-build" in package["run"]
    assert "npm run build" not in scripts["package:linux:from-build"]


def test_tizen_distribution_flows_from_e2e_to_signed_release(tmp_path: Path) -> None:
    import hashlib
    import subprocess

    steps = _ci_jobs()["hub-e2e"]["steps"]
    test = next(s for s in steps if s.get("run") == "tools/tizen_device.sh test")
    upload = next(
        s for s in steps if s.get("with", {}).get("name") == "streamworks-tizen"
    )
    assert steps.index(test) < steps.index(upload)
    assert upload["if"] == test["if"] == "matrix.project == 'demais'"
    assert upload["with"]["path"] == "build/tizen/release/"
    jobs = _load(WORKFLOWS / "release.yml")["jobs"]
    manifest = jobs["release-manifest"]["steps"]
    download = next(
        s for s in manifest if s.get("with", {}).get("name") == "streamworks-tizen"
    )
    source = tmp_path / download["with"]["path"]
    source.mkdir()
    meta = tmp_path / "release-metadata"
    meta.mkdir()
    files = ["StreamWorks-Tizen-widget.zip", "StreamWorks-TizenBrew.tgz"]
    for name in files:
        (source / name).write_text(name)
    # Exercita a cópia e o manifesto de verdade. Syft e Kodi têm jobs/testes próprios.
    script = next(s["run"] for s in manifest if "> SHA256SUMS" in s.get("run", ""))
    copy = next(line for line in script.splitlines() if "cp release-tizen/" in line)
    checksums = script[script.index("cd release-metadata") :]
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", copy + "\n" + checksums],
        cwd=tmp_path,
        check=True,
    )
    assert set((meta / "SHA256SUMS").read_text().splitlines()) == {
        hashlib.sha256(name.encode()).hexdigest() + "  " + name for name in files
    }
    sign = next(s["run"] for s in manifest if "gpg --batch" in s.get("run", ""))
    subjects = next(
        s["with"]["subject-path"]
        for s in manifest
        if "subject-path" in s.get("with", {})
    )
    for name in files:
        assert name in sign and "release-metadata/" + name in subjects
    assert "release-metadata/*" in jobs["publish-release"]["steps"][-1]["run"]
    (source / files[0]).unlink()
    assert subprocess.run(["bash", "-ec", copy], cwd=tmp_path).returncode != 0
