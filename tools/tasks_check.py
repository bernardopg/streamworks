#!/usr/bin/env python3
"""Valida e sincroniza o planejamento versionado em ``.tasks/``.

Uso:
    python tools/tasks_check.py check   # reprova (exit 1) se algo divergir
    python tools/tasks_check.py sync    # regenera quadros e checklists de épicos
    python tools/tasks_check.py list [--status "To Do"] [--sprint S01] [--milestone M1]

Tarefa é todo ``.md`` dentro de ``.tasks/`` cujo nome começa com o id
(``COV-03-tools.md``); arquivos de planejamento (``PLANNING.md``,
``ROADMAP.md``, ``sprints/S01.md``, ``testing/README.md``) não têm hífen depois
de um id e ficam de fora. O front matter (``chave: valor`` e listas
``[a, b]``) é validado contra ``.tasks/task.schema.json``.

O ``check`` confere:

- campos obrigatórios, valores permitidos e formatos do schema;
- ``id`` único e igual ao prefixo do nome do arquivo;
- ``parent`` e ``related_tasks`` apontando para tarefas existentes;
- ``sprint`` com arquivo em ``.tasks/sprints/``;
- no máximo ``WIP_LIMIT`` tarefas ``In Progress`` no mesmo sprint (épicos,
  com a tag ``epic``, acompanham as filhas e não contam);
- todo filho de um épico listado no checklist do épico, marcado ``[x]``
  exatamente quando o filho está ``Done``;
- tabelas entre ``<!-- board:begin <tipo> ... -->`` e
  ``<!-- board:end <tipo> -->`` iguais ao que o ``sync`` geraria. Tipos:
  ``board`` (tarefas do sprint do arquivo, ou ``sprint=SNN`` / ``epic=ID``) e
  ``progress`` (milestones e sprints).

Só usa a stdlib: roda no job de metadados do CI sem instalar dependências.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS_DIR = ROOT / ".tasks"
WIP_LIMIT = 2
STATUSES = ("To Do", "In Progress", "Done")
# Ordem dos quadros: o que está andando primeiro.
BOARD_ORDER = ("In Progress", "To Do", "Done")
PRIORITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}

_TASK_FILE = re.compile(r"^[A-Z]+-\d+-.+\.md$")
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_BOARD = re.compile(
    r"(?P<begin><!-- board:begin (?P<kind>\w+)(?P<args>[^>]*)-->\n)"
    r"(?P<body>.*?)"
    r"(?P<end><!-- board:end (?P=kind) -->)",
    re.S,
)
_CHECK = re.compile(
    r"^(?P<lead>\s*- \[)(?P<mark>[ xX])(?P<rest>\]\s+\[(?P<id>[A-Z]+-\d+)\].*)$"
)
_ITEM = re.compile(r"^\s*- \[(?P<mark>[ xX])\]", re.M)
_SPRINT_HEAD = re.compile(r"^# Sprint (?P<id>S\d+)\s*[—-]\s*(?P<dates>.+)$", re.M)
_MILESTONE_HEAD = re.compile(r"^## (?P<id>M\d+)\s*[—-]\s*(?P<name>.+)$", re.M)
_GENERATED = (
    "_Gerado do front matter por `python tools/tasks_check.py sync`. Não edite à mão._"
)


@dataclass
class Task:
    path: Path
    meta: dict[str, object]
    body: str
    head: str

    @property
    def id(self) -> str:
        return str(self.meta.get("id", ""))

    @property
    def status(self) -> str:
        return str(self.meta.get("status", ""))

    @property
    def is_epic(self) -> bool:
        tags = self.meta.get("tags")
        return isinstance(tags, list) and "epic" in tags

    @property
    def rel(self) -> str:
        return self.path.relative_to(ROOT).as_posix()

    def checklist(self) -> tuple[int, int]:
        marks = [m.group("mark") for m in _ITEM.finditer(self.body)]
        return sum(m in "xX" for m in marks), len(marks)


def _scalar(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return raw


def parse_front_matter(text: str) -> tuple[dict[str, object], str, str] | None:
    match = _FRONT.match(text)
    if not match:
        return None
    meta: dict[str, object] = {}
    for line in match.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"linha sem ':' no front matter: {line!r}")
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            meta[key.strip()] = [_scalar(v) for v in inner.split(",")] if inner else []
        else:
            meta[key.strip()] = _scalar(value)
    return meta, text[: match.end()], text[match.end() :]


def validate_schema(meta: dict[str, object], schema: dict) -> list[str]:
    errors = [
        f"campo obrigatório ausente: {k}" for k in schema["required"] if k not in meta
    ]
    props: dict = schema["properties"]
    for key, value in meta.items():
        spec = props.get(key)
        if spec is None:
            if schema.get("additionalProperties") is False:
                errors.append(f"campo desconhecido: {key}")
            continue
        if spec.get("type") == "array":
            if not isinstance(value, list):
                errors.append(f"{key} deve ser lista [a, b]")
                continue
            items, item_spec = value, spec.get("items", {})
        else:
            if isinstance(value, list):
                errors.append(f"{key} não pode ser lista")
                continue
            items, item_spec = [value], spec
        for item in items:
            if "enum" in item_spec and item not in item_spec["enum"]:
                errors.append(f"{key}={item!r} fora de {item_spec['enum']}")
            pattern = item_spec.get("pattern")
            if pattern and not re.fullmatch(pattern, str(item)):
                errors.append(f"{key}={item!r} não casa com {pattern}")
            min_length = item_spec.get("minLength")
            if min_length and len(str(item)) < min_length:
                errors.append(f"{key} com menos de {min_length} caracteres")
    return errors


def load_tasks() -> tuple[list[Task], list[str]]:
    schema = json.loads((TASKS_DIR / "task.schema.json").read_text(encoding="utf-8"))
    tasks: list[Task] = []
    problems: list[str] = []
    for path in sorted(TASKS_DIR.rglob("*.md")):
        if not _TASK_FILE.match(path.name):
            continue
        rel = path.relative_to(ROOT).as_posix()
        try:
            parsed = parse_front_matter(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(f"{rel}: {exc}")
            continue
        if parsed is None:
            problems.append(f"{rel}: sem front matter '---'")
            continue
        meta, head, body = parsed
        task = Task(path, meta, body, head)
        problems.extend(f"{rel}: {err}" for err in validate_schema(meta, schema))
        if task.id and not path.name.startswith(f"{task.id}-"):
            problems.append(f"{rel}: nome do arquivo deve começar com '{task.id}-'")
        tasks.append(task)
    return tasks, problems


def sprint_files() -> dict[str, tuple[Path, str]]:
    found: dict[str, tuple[Path, str]] = {}
    for path in sorted((TASKS_DIR / "sprints").glob("S*.md")):
        match = _SPRINT_HEAD.search(path.read_text(encoding="utf-8"))
        found[path.stem] = (path, match.group("dates").strip() if match else "")
    return found


def _sort_key(task: Task) -> tuple[int, int, str]:
    return (
        BOARD_ORDER.index(task.status) if task.status in BOARD_ORDER else 9,
        PRIORITY_ORDER.get(str(task.meta.get("priority")), 9),
        task.id,
    )


def _rel_link(target: Path, from_dir: Path) -> str:
    return Path(os.path.relpath(target, from_dir)).as_posix()


def _pct(done: int, total: int) -> str:
    return f"{round(100 * done / total)}%" if total else "0%"


def render_board(tasks: list[Task], from_dir: Path, args: dict[str, str]) -> str:
    chosen = tasks
    if "sprint" in args:
        chosen = [t for t in chosen if t.meta.get("sprint") == args["sprint"]]
    if "epic" in args:
        chosen = [t for t in chosen if t.meta.get("parent") == args["epic"]]
    done = sum(t.status == "Done" for t in chosen)
    wip = sum(t.status == "In Progress" for t in chosen)
    todo = sum(t.status == "To Do" for t in chosen)
    lines = [
        "## Quadro",
        "",
        _GENERATED,
        "",
        f"Progresso: **{done}/{len(chosen)} Done ({_pct(done, len(chosen))})** "
        f"· {wip} In Progress · {todo} To Do",
        "",
        "| Tarefa | Título | Status | Prioridade | Checklist |",
        "|---|---|---|---|---|",
    ]
    for task in sorted(chosen, key=_sort_key):
        title = str(task.meta.get("title", "")).replace("|", "\\|")
        checked, total = task.checklist()
        link = f"[{task.id}]({_rel_link(task.path, from_dir)})"
        lines.append(
            f"| {link} | {title} | {task.status} "
            f"| {task.meta.get('priority', '')} | {checked}/{total} |"
        )
    return "\n".join(lines) + "\n"


def render_progress(tasks: list[Task], from_dir: Path) -> str:
    roadmap = (TASKS_DIR / "ROADMAP.md").read_text(encoding="utf-8")
    names = {
        m.group("id"): m.group("name").strip()
        for m in _MILESTONE_HEAD.finditer(roadmap)
    }
    # Ordem numérica: M10 depois de M9, não entre M1 e M2.
    milestones = sorted(
        {str(t.meta["milestone"]) for t in tasks if t.meta.get("milestone")}
        | set(names),
        key=lambda mid: (len(mid), mid),
    )
    lines = [
        "## Progresso",
        "",
        _GENERATED,
        "",
        "| Milestone | Done | In Progress | To Do | Progresso |",
        "|---|---|---|---|---|",
    ]
    for mid in milestones:
        group = [t for t in tasks if t.meta.get("milestone") == mid]
        done = sum(t.status == "Done" for t in group)
        label = f"{mid} — {names[mid]}" if mid in names else mid
        lines.append(
            f"| {label} | {done} | {sum(t.status == 'In Progress' for t in group)} "
            f"| {sum(t.status == 'To Do' for t in group)} | {_pct(done, len(group))} |"
        )
    lines += [
        "",
        "| Sprint | Datas | Done | In Progress | Progresso |",
        "|---|---|---|---|---|",
    ]
    for sid, (path, dates) in sprint_files().items():
        group = [t for t in tasks if t.meta.get("sprint") == sid]
        done = sum(t.status == "Done" for t in group)
        lines.append(
            f"| [{sid}]({_rel_link(path, from_dir)}) | {dates} | {done}/{len(group)} "
            f"| {sum(t.status == 'In Progress' for t in group)} | {_pct(done, len(group))} |"
        )
    return "\n".join(lines) + "\n"


def sync_boards(tasks: list[Task], write: bool) -> list[str]:
    stale: list[str] = []
    for path in sorted(TASKS_DIR.rglob("*.md")):
        if _TASK_FILE.match(path.name):
            continue
        text = path.read_text(encoding="utf-8")

        def replace(match: re.Match[str], path: Path = path) -> str:
            args = dict(re.findall(r"(\w+)=(\S+)", match.group("args")))
            if match.group("kind") == "progress":
                body = render_progress(tasks, path.parent)
            else:
                if not args and path.parent.name == "sprints":
                    args["sprint"] = path.stem
                body = render_board(tasks, path.parent, args)
            return match.group("begin") + body + match.group("end")

        new = _BOARD.sub(replace, text)
        if new != text:
            stale.append(
                f"{path.relative_to(ROOT)}: quadro desatualizado (rode 'sync')"
            )
            if write:
                path.write_text(new, encoding="utf-8")
    return stale


def sync_epics(tasks: list[Task], write: bool) -> list[str]:
    by_id = {t.id: t for t in tasks}
    problems: list[str] = []
    for epic in tasks:
        children = [t for t in tasks if t.meta.get("parent") == epic.id]
        if not children:
            continue
        listed: set[str] = set()
        out: list[str] = []
        changed = False
        for line in epic.body.splitlines(keepends=True):
            match = _CHECK.match(line.rstrip("\n"))
            if match and match.group("id") in by_id:
                cid = match.group("id")
                listed.add(cid)
                want = "x" if by_id[cid].status == "Done" else " "
                if match.group("mark").lower() != want:
                    changed = True
                    problems.append(f"{epic.rel}: checklist de {cid} deve ser [{want}]")
                    line = f"{match.group('lead')}{want}{match.group('rest')}\n"
            out.append(line)
        problems.extend(
            f"{epic.rel}: filho {c.id} fora do checklist do épico"
            for c in children
            if c.id not in listed
        )
        if changed and write:
            epic.body = "".join(out)
            epic.path.write_text(epic.head + epic.body, encoding="utf-8")
    return problems


def check_graph(tasks: list[Task]) -> list[str]:
    problems: list[str] = []
    seen: dict[str, Task] = {}
    for task in tasks:
        if task.id in seen:
            problems.append(f"{task.rel}: id {task.id} repetido em {seen[task.id].rel}")
        seen[task.id] = task
    sprints = sprint_files()
    for task in tasks:
        parent = task.meta.get("parent")
        if parent and parent not in seen:
            problems.append(f"{task.rel}: parent {parent} não existe")
        related = task.meta.get("related_tasks")
        for rel in related if isinstance(related, list) else []:
            if rel not in seen:
                problems.append(f"{task.rel}: related_tasks {rel} não existe")
        sprint = task.meta.get("sprint")
        if sprint and sprint not in sprints:
            problems.append(
                f"{task.rel}: sprint {sprint} sem .tasks/sprints/{sprint}.md"
            )
    for sid in sorted(
        {str(t.meta.get("sprint")) for t in tasks if t.meta.get("sprint")}
    ):
        wip = [
            t.id
            for t in tasks
            if t.meta.get("sprint") == sid
            and t.status == "In Progress"
            and not t.is_epic
        ]
        if len(wip) > WIP_LIMIT:
            problems.append(f"{sid}: WIP {len(wip)} > {WIP_LIMIT}: {', '.join(wip)}")
    return problems


def run(command: str, filters: dict[str, str | None]) -> int:
    tasks, problems = load_tasks()
    if command == "list":
        for task in sorted(tasks, key=_sort_key):
            if any(
                value and str(task.meta.get(key)) != value
                for key, value in filters.items()
            ):
                continue
            checked, total = task.checklist()
            print(
                f"{task.status:<12} {task.id:<8} {task.meta.get('priority', ''):<7} "
                f"{task.meta.get('sprint', '-'):<4} {checked}/{total:<3} {task.meta.get('title', '')}"
            )
        return 0
    write = command == "sync"
    problems += check_graph(tasks)
    derived = sync_epics(tasks, write) + sync_boards(tasks, write)
    if write:
        print(f"sync: {len(derived)} ajuste(s) gravado(s).")
    else:
        problems += derived
    for problem in problems:
        print(f"::error::{problem}")
    if not problems:
        print(f"tarefas ok: {len(tasks)} tarefa(s) em .tasks/")
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("sync")
    lister = sub.add_parser("list")
    lister.add_argument("--status", choices=STATUSES)
    lister.add_argument("--sprint")
    lister.add_argument("--milestone")
    args = parser.parse_args(argv)
    filters = {
        key: getattr(args, key, None) for key in ("status", "sprint", "milestone")
    }
    return run(args.command, filters)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
