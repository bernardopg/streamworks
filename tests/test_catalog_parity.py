"""O contrato dos clientes deve acompanhar a implementação Python."""

import json

from tools.gen_catalog_parity_fixture import FIXTURE, generate


def test_catalog_parity() -> None:
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == generate(), (
        "Rode python tools/gen_catalog_parity_fixture.py e confira o diff"
    )
