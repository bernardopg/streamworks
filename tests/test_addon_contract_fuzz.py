"""Propriedades dos documentos de addon, com entradas geradas."""

import json

from hypothesis import given, settings
from hypothesis import strategies as st

import addon_contract as contract
from support.addon_server import MANIFEST

# Mesmas entradas em toda execução e sem limite por exemplo: um PR não pode
# reprovar por sorteio nem por runner lento.
repeatable = settings(derandomize=True, deadline=None)
values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=50),
    lambda s: (
        st.lists(s, max_size=4) | st.dictionaries(st.text(max_size=8), s, max_size=4)
    ),
    max_leaves=15,
)


@repeatable
@given(st.sampled_from(list(MANIFEST)), values)
def test_manifest_fuzz(key, value):
    try:
        result = contract.parse_manifest(json.dumps({**MANIFEST, key: value}))
    except contract.AddonContractError:
        return
    assert result["id"] and result["resources"]
    assert len(result["catalogs"]) <= contract.MAX_CATALOGS


@repeatable
@given(values, st.text(max_size=50))
def test_stream_and_subtitle_fuzz(value, text):
    track = {"lang": "pt", "url": "https://video.invalid/a", "id": value}
    stream = {
        "url": "https://video.invalid/v",
        "title": text,
        "behaviorHints": value,
        "subtitles": [value, track],
    }
    tracks = contract.parse_subtitles(json.dumps({"subtitles": [value, track]}))
    streams = contract.parse_streams(json.dumps({"streams": [value, stream]}))
    assert streams[-1]["url"] == stream["url"]
    assert streams[-1]["subtitles"] == tracks
    assert tracks[-1]["lang"] == "pt"
