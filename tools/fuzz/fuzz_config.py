#!/usr/bin/env python3
"""Fuzzing da carga de configuração (Atheris).

``config/sources.txt``, ``blocked_hosts.txt``, ``filters.txt`` e as outras
listas de ``config_entities.FILES`` são editadas à mão, pela automação e pela UI; ``runtime_settings.json`` vem da aba de
ajustes. Os invariantes:

- ler qualquer texto nunca levanta exceção;
- um item aceito pela validação da UI, gravado como linha e lido de volta
  (com ``splitlines``, como o arquivo é lido), volta como um item só, com os
  mesmos campos;
- ``runtime_settings.validate`` nunca levanta exceção, e o que ele aceita
  continua aceito ao ser validado de novo.

Uso local (Python 3.12 ou mais novo):

    python tools/fuzz/fuzz_config.py -max_total_time=60 tools/fuzz/corpus/config
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import atheris

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

with atheris.instrument_imports():
    import config_entities
    import runtime_settings

KINDS = sorted(config_entities.FILES)
SPEC = ("name", "url", "group", "notes", "mode", "mirror")
FIELDS = {
    "sources": ("name", "url", "group", "notes"),
    "blocked_hosts": ("host", "note"),
    "filters": ("pattern",),
    "epgs": SPEC,
    "discovery_seeds": SPEC,
    "vod_sources": SPEC,
    "logo_aliases": ("country", "slug", "url"),
}


def fuzz_one(data: bytes) -> None:
    provider = atheris.FuzzedDataProvider(data)
    choice = provider.ConsumeIntInRange(0, 2)
    kind = provider.PickValueInList(KINDS)
    if choice == 0:
        text = provider.ConsumeUnicodeNoSurrogates(4096)
        for item in config_entities.parse_items(kind, text.splitlines()):
            assert item.state in config_entities.STATES[kind], item
            assert item.id, item
    elif choice == 1:
        fields = {
            name: provider.ConsumeUnicodeNoSurrogates(96) for name in FIELDS[kind]
        }
        if "url" in fields and provider.ConsumeBool():
            fields["url"] = "https://lista.test/" + fields["url"]
        if "name" in fields and provider.ConsumeBool():
            fields["name"], fields["group"] = "fonte", "country/br"
        if "mode" in fields:
            # Texto ao acaso quase nunca acerta um modo válido.
            fields["mode"] = provider.PickValueInList(["", "crawl", "fetch"])
            if provider.ConsumeBool():
                fields["mirror"] = "https://espelho.test/" + fields["mirror"]
            else:
                fields["mirror"] = ""
        try:
            clean = config_entities._VALIDATORS[kind](fields)
        except config_entities.ConfigItemError:
            return
        state = config_entities._DEFAULT_STATE[kind]
        line = config_entities._format(kind, clean, state, "")
        items = config_entities.parse_items(kind, line.splitlines())
        assert len(items) == 1, (clean, line, items)
        if clean.get("mirror") and not clean["mode"]:
            # A coluna do espelho vem depois da do modo, que ganha o padrão.
            clean["mode"] = "fetch"
        for name, value in clean.items():
            # Coluna opcional vazia não é gravada e volta ausente.
            assert items[0].fields.get(name, "") == value, (name, clean, items[0])
        assert items[0].state == state, items[0]
    else:
        text = provider.ConsumeUnicodeNoSurrogates(2048)
        try:
            values = json.loads(text)
        except ValueError:
            values = {"STREAMWORKS_CADENCE_DAILY": text, "IPTV_PRESET_WORKERS": text}
        clean, errors = runtime_settings.validate(values)
        assert isinstance(errors, dict)
        again, again_errors = runtime_settings.validate(clean)
        assert again == clean and not again_errors, (clean, again, again_errors)


def main() -> None:
    atheris.Setup(sys.argv, fuzz_one)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
