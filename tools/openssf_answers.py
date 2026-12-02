#!/usr/bin/env python3
"""Monta o link de proposta do OpenSSF Best Practices com as respostas do projeto.

As respostas ficam em ``.bestpractices.json``, na raiz: o site lê esse arquivo
quando o projeto é cadastrado ou quando o mantenedor clica em "Save (and
continue)" com o robô. O link gerado aqui usa o mecanismo de *automation
proposals* do site para o mesmo fim, sem depender do arquivo já estar no
``main``. Nada é gravado sem o mantenedor conferir e salvar no site.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlencode

ANSWERS = Path(__file__).resolve().parents[1] / ".bestpractices.json"
SITE = "https://www.bestpractices.dev/projects"
_PROJECT_FIELDS = frozenset(
    {"name", "homepage_url", "repo_url", "license", "implementation_languages"}
)


def load_answers() -> dict[str, str]:
    return json.loads(ANSWERS.read_text(encoding="utf-8"))


def proposal_url() -> str:
    answers = load_answers()
    params = {"as": "edit", "url": answers["repo_url"], "section": "passing"}
    params.update(
        {key: value for key, value in answers.items() if key not in _PROJECT_FIELDS}
    )
    return f"{SITE}?{urlencode(params)}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--url", action="store_true", help="imprime o link de proposta de edição"
    )
    args = parser.parse_args()
    if args.url:
        print(proposal_url())
        return
    for key, value in load_answers().items():
        if key.endswith("_status"):
            print(f"{key.removesuffix('_status')}: {value}")


if __name__ == "__main__":
    main()
