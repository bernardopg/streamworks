"""Regras de coerência dos workflows do GitLab CI."""

from __future__ import annotations

import json
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".gitlab" / "workflows"


def test_scheduled_pipeline_only_runs_scheduled_jobs() -> None:
    """Schedules não devem repetir todo o gate de push só para rodar Renovate."""
    root_ci = (WORKFLOWS.parents[1] / ".gitlab-ci.yml").read_text(encoding="utf-8")
    base = (WORKFLOWS / "base.yml").read_text(encoding="utf-8")
    security = (WORKFLOWS / "security.yml").read_text(encoding="utf-8")
    schedule_rule = '- if: $CI_PIPELINE_SOURCE == "schedule"'
    skip_schedule = '- if: $CI_PIPELINE_SOURCE == "schedule"\n      when: never'

    quality_rules = base.split(".rules:quality:", 1)[1].split("\n\n", 1)[0]
    android_rules = base.split(".rules:android:", 1)[1].split("\n\n", 1)[0]
    emulator_rules = (
        (WORKFLOWS / "tests.yml")
        .read_text(encoding="utf-8")
        .split("android-emulator-smoke:", 1)[1]
        .split("rules:", 1)[1]
        .split("script:", 1)[0]
    )

    workflow = root_ci.split("workflow:", 1)[1].split("stages:", 1)[0]
    assert schedule_rule in workflow
    assert skip_schedule in quality_rules
    assert skip_schedule in android_rules
    assert skip_schedule in emulator_rules
    assert security.count("rules: !reference [.rules:quality, rules]") >= 2


def test_runner_tags_keep_shared_minutes_for_renovate_only() -> None:
    root_ci = (WORKFLOWS.parents[1] / ".gitlab-ci.yml").read_text(encoding="utf-8")
    dependencies = (WORKFLOWS / "dependencies.yml").read_text(encoding="utf-8")
    tests = (WORKFLOWS / "tests.yml").read_text(encoding="utf-8")

    default = root_ci.split("default:", 1)[1]
    renovate = dependencies.split("renovate:", 1)[1]
    emulator = tests.split("android-emulator-smoke:", 1)[1]

    assert "tags:\n    - ci" in default
    assert 'tags: ["saas-linux-small-amd64"]' in renovate
    assert "$RENOVATE_TOKEN" not in renovate
    assert 'tags: ["kvm"]' in emulator


def test_renovate_branch_push_does_not_duplicate_merge_request_pipeline() -> None:
    root_ci = (WORKFLOWS.parents[1] / ".gitlab-ci.yml").read_text(encoding="utf-8")
    workflow = root_ci.split("workflow:", 1)[1].split("stages:", 1)[0]

    assert (
        '$CI_PIPELINE_SOURCE == "push" && $CI_COMMIT_BRANCH =~ /^renovate\\//'
        in workflow
    )


def test_npm_cache_has_only_one_concurrent_writer() -> None:
    base = (WORKFLOWS / "base.yml").read_text(encoding="utf-8")
    quality = (WORKFLOWS / "quality.yml").read_text(encoding="utf-8")
    node_base = base.split(".node-base:", 1)[1].split(".android-base:", 1)[0]
    eslint = quality.split("eslint:", 1)[1].split("typescript:", 1)[0]

    assert "policy: pull\n" in node_base
    assert "policy: pull-push" in eslint


def test_android_debug_starts_without_waiting_for_lint_stage() -> None:
    tests = (WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
    android_debug = tests.split("android-debug:", 1)[1].split(
        "android-emulator-smoke:", 1
    )[0]

    assert "needs: []" in android_debug


def test_python_version_job_only_tests_the_uncovered_endpoint() -> None:
    tests = (WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
    versions = tests.split("pytest-versions:", 1)[1].split("python-benchmarks:", 1)[0]

    assert "parallel:" not in versions
    assert "python:3.14-slim" in versions


def test_python_benchmark_retries_noise_without_weakening_limits() -> None:
    tests = (WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
    benchmark = tests.split("python-benchmarks:", 1)[1].split("vitest:", 1)[0]

    assert benchmark.count("pytest tests/test_benchmarks.py") == 2
    assert "||" in benchmark


def test_instrumentation_guard_matches_am_instrument_format() -> None:
    """`INSTRUMENTATION_CODE` só aparece com `am instrument -r`.

    Sem `-r` a saída é legível e o grep nunca casa, reprovando um job cujos
    testes passaram — foi exatamente o que derrubou `android-emulator-smoke`.
    """
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        # Comentários citam o guard errado para explicar por que ele saiu.
        text = "\n".join(
            line
            for line in workflow.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        )
        if "am instrument" not in text:
            continue
        if "am instrument -r" in text or "am instrument\n      -r" in text:
            continue
        assert "INSTRUMENTATION_CODE" not in text, (
            f"{workflow.name} verifica INSTRUMENTATION_CODE sem `am instrument -r`"
        )


def test_shellcheck_is_pinned_and_never_installed_from_apt() -> None:
    """C8: o apt do Debian 13 entrega 0.10 e o ambiente local usa 0.11.

    A divergência já reprovou a tag `v1.1.15` num SC2015 que passava local.
    """
    quality = (WORKFLOWS / "quality.yml").read_text(encoding="utf-8")

    assert "koalaman/shellcheck-alpine:v0.11" in quality
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        for line in workflow.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("#") or "apt-get install" not in line:
                continue
            assert "shellcheck" not in line, (
                f"{workflow.name} instala shellcheck via apt em vez da imagem pinada"
            )


def test_renovate_sees_the_workflow_images_and_has_no_removed_presets() -> None:
    """C9: o `gitlabci` default só casa `.gitlab-ci.yml`.

    As imagens pinadas por digest vivem em `.gitlab/workflows/*.yml` e nunca
    eram atualizadas. Os presets `:prHourlyLimit2`/`:prConcurrentLimit4` foram
    removidos do Renovate e travavam o bot inteiro.
    """
    config = json.loads(
        (WORKFLOWS.parents[1] / "renovate.json").read_text(encoding="utf-8")
    )

    patterns = config["gitlabci"]["managerFilePatterns"]
    assert any("workflows" in pattern for pattern in patterns)
    assert config["prHourlyLimit"] == 2
    assert config["prConcurrentLimit"] == 4
    assert config["dependencyDashboard"] is True
    removed = {":prHourlyLimit2", ":prConcurrentLimit4"}
    assert removed.isdisjoint(config["extends"])
    assert "prPriority" not in config
