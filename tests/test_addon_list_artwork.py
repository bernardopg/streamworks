"""Capa e sinopse por TMDB para títulos de lista sem arte (ADD-17).

O TMDB é um cliente falso e as fichas são sintéticas.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, BinaryIO

import addon_list_artwork as artwork
import control_room_server as crs
import pytest
from addon_list_artwork import ListArtwork
from addon_lists import ListStore
from iptv_vod_metadata import MetadataCache, match_key, meta_key

M3U = """#EXTM3U
#EXTINF:-1 group-title="Filmes",Filme Conhecido (2015)
http://vod.exemplo.invalid/movie/u/p/1.mp4
#EXTINF:-1 tvg-logo="https://img.exemplo.invalid/lista.jpg" group-title="Filmes",Filme Com Capa
http://vod.exemplo.invalid/movie/u/p/2.mp4
#EXTINF:-1 group-title="Filmes",Filme Novo
http://vod.exemplo.invalid/movie/u/p/3.mp4
#EXTINF:-1 group-title="Séries",Série Conhecida S01E01
http://vod.exemplo.invalid/series/u/p/11.mp4
"""

SHEET = {
    "poster_path": "/poster.jpg",
    "backdrop_path": "/fundo.jpg",
    "overview": "Sinopse sintética.",
    "year": 2015,
    "vote": 7.26,
    "genres": ["Drama", "", "Crime"],
}


class FakeTmdb:
    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[tuple[str, str, int | None]] = []

    def lookup(self, kind: str, key: str, year: int | None) -> dict[str, Any] | None:
        self.calls.append((kind, key, year))
        answer = self.answers.get(key)
        if isinstance(answer, Exception):
            raise answer
        return answer


def download(url: str, target: BinaryIO, *, limit: int, timeout: float) -> None:
    target.write(M3U.encode())


def shared_cache(tmp_path: Path) -> Path:
    path = tmp_path / "pipeline" / "vod_metadata.db"
    cache = MetadataCache(path)
    cache.store("movie", meta_key("filme conhecido", 2015), SHEET)
    # ``match_key`` tira "Série" do título, como no cache do pipeline.
    cache.store("series", match_key("Série Conhecida")[0], {**SHEET, "year": 2020})
    return path


def get(lists: ListStore, key: str, path: str) -> dict[str, Any]:
    status, body = lists.respond(key, path.split("/"))
    assert status == 200, body
    return body


def test_fields_follow_the_protocol() -> None:
    assert artwork.fields(SHEET) == {
        "poster": "https://image.tmdb.org/t/p/w500/poster.jpg",
        "background": "https://image.tmdb.org/t/p/w1280/fundo.jpg",
        "description": "Sinopse sintética.",
        "releaseInfo": "2015",
        "imdbRating": "7.3",
        "genres": ["Drama", "Crime"],
    }
    assert artwork.fields({"vote": 0, "imdb_rating": None, "genres": None}) == {}
    assert artwork.fields({"imdb_rating": 8, "vote": 3})["imdbRating"] == "8.0"
    assert artwork.fields({}) == {}


def test_cached_sheets_fill_the_catalog_and_the_meta(tmp_path: Path) -> None:
    lists = ListStore(tmp_path, download=download)
    tmdb = FakeTmdb()
    lists.artwork = ListArtwork(
        tmp_path, shared_cache=shared_cache(tmp_path), client=tmdb
    )
    key = lists.add("m3u", "Lista", "http://lista.exemplo.invalid/a.m3u")

    movies = {
        m["name"]: m for m in get(lists, key, "catalog/movie/filmes.json")["metas"]
    }
    assert movies["Filme Conhecido (2015)"]["poster"] == (
        "https://image.tmdb.org/t/p/w500/poster.jpg"
    )
    # A capa da lista vale mais; título fora do cache segue sem capa.
    assert movies["Filme Com Capa"]["poster"] == "https://img.exemplo.invalid/lista.jpg"
    assert "poster" not in movies["Filme Novo"]
    # A página só lê o cache: nenhuma consulta ao TMDB.
    assert tmdb.calls == []

    meta = get(lists, key, f"meta/movie/{movies['Filme Conhecido (2015)']['id']}.json")[
        "meta"
    ]
    assert meta["description"] == "Sinopse sintética."
    assert meta["background"] == "https://image.tmdb.org/t/p/w1280/fundo.jpg"
    assert (meta["releaseInfo"], meta["imdbRating"]) == ("2015", "7.3")
    # O grupo da lista vale mais que o gênero da ficha.
    assert meta["genres"] == ["Filmes"]

    series = get(lists, key, "catalog/series/series.json")["metas"]
    assert series[0]["poster"] == "https://image.tmdb.org/t/p/w500/poster.jpg"
    meta = get(lists, key, f"meta/series/{series[0]['id']}.json")["meta"]
    assert meta["description"] == "Sinopse sintética."
    assert tmdb.calls == []


def test_homonyms_of_another_year_do_not_swap_posters(tmp_path: Path) -> None:
    art = ListArtwork(tmp_path, shared_cache=shared_cache(tmp_path))
    assert list(art.sheets("movie", ["Filme Conhecido (2015)"])) == [
        "Filme Conhecido (2015)"
    ]
    assert art.sheets("movie", ["Filme Conhecido (1959)"]) == {}
    # Tipo que não é filme nem série, nome vazio e cache ausente: nada.
    assert art.sheets("tv", ["Filme Conhecido (2015)"]) == {}
    assert art.sheets("movie", ["", "(2015)x"]) == {}
    assert ListArtwork(tmp_path / "vazio").sheets("movie", ["Qualquer"]) == {}


def test_a_missing_title_is_looked_up_once_in_the_background(tmp_path: Path) -> None:
    lists = ListStore(tmp_path, download=download)
    tmdb = FakeTmdb({"filme novo": {**SHEET, "year": None}})
    jobs: list[Any] = []
    lists.artwork = ListArtwork(tmp_path, client=tmdb, start_thread=jobs.append)
    key = lists.add("m3u", "Lista", "http://lista.exemplo.invalid/a.m3u")
    movies = {
        m["name"]: m for m in get(lists, key, "catalog/movie/filmes.json")["metas"]
    }
    path = f"meta/movie/{movies['Filme Novo']['id']}.json"

    # A primeira abertura responde sem esperar o TMDB e deixa o pedido na fila.
    assert "description" not in get(lists, key, path)["meta"]
    assert tmdb.calls == [] and len(jobs) == 1
    # Abrir de novo antes de a fila andar não cria outro pedido.
    get(lists, key, path)
    assert len(jobs) == 1
    jobs.pop()()
    assert tmdb.calls == [("movie", "filme novo", None)]
    # Na abertura seguinte a ficha está lá, e o TMDB não é chamado de novo.
    meta = get(lists, key, path)["meta"]
    assert meta["description"] == "Sinopse sintética."
    assert meta["poster"] == "https://image.tmdb.org/t/p/w500/poster.jpg"
    assert len(tmdb.calls) == 1 and jobs == []
    assert (tmp_path / artwork.DB_NAME).is_file()


def test_not_found_is_remembered_and_network_failure_is_retried(
    tmp_path: Path,
) -> None:
    tmdb = FakeTmdb({"sem rede": OSError("timeout")})
    art = ListArtwork(tmp_path, client=tmdb, start_thread=lambda job: job())
    assert art.request("movie", "Não Existe") is True
    # "Não achou" fica gravado: não se pergunta de novo.
    assert art.request("movie", "Não Existe") is False
    assert len(tmdb.calls) == 1
    # Falha de rede não grava nada: tenta de novo na abertura seguinte.
    assert art.request("series", "Sem Rede") is True
    assert art.request("series", "Sem Rede") is True
    assert len(tmdb.calls) == 3


def test_the_daily_budget_is_respected(tmp_path: Path) -> None:
    now = [1_800_000_000.0]
    tmdb = FakeTmdb()
    art = ListArtwork(
        tmp_path,
        client=tmdb,
        budget=2,
        clock=lambda: now[0],
        start_thread=lambda job: job(),
    )
    assert [art.request("movie", f"Título {n}") for n in "abc"] == [True, True, False]
    assert len(tmdb.calls) == 2
    # No dia seguinte o orçamento volta.
    now[0] += 86_400
    assert art.request("movie", "Título c") is True
    assert len(tmdb.calls) == 3


def test_without_a_token_nothing_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TMDB_API_TOKEN", raising=False)
    art = ListArtwork.from_env(tmp_path, None)
    assert art.client is None
    assert art.request("movie", "Qualquer") is False
    # Tipo desconhecido e nome sem título também não entram na fila.
    with_client = ListArtwork(tmp_path, client=FakeTmdb(), start_thread=lambda j: j())
    assert with_client.request("tv", "Canal") is False
    assert with_client.request("movie", "") is False
    monkeypatch.setenv("TMDB_API_TOKEN", "token-sintetico")
    assert art.client is not None


def test_the_key_saved_in_the_interface_is_read_at_each_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(crs, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    monkeypatch.setenv("TMDB_API_TOKEN", "do-ambiente")
    art = crs._new_list_store().artwork

    def authorization() -> str:
        assert art.client is art.client
        return str(art.client.headers["Authorization"])

    assert authorization() == "Bearer do-ambiente"
    secret = {"key": "TMDB_API_TOKEN", "value": "da-interface"}
    crs.secret_store.change(crs.CONFIG_DIR, {"action": "set", **secret})
    assert authorization() == "Bearer da-interface"
    monkeypatch.delenv("TMDB_API_TOKEN")
    crs.secret_store.change(crs.CONFIG_DIR, {"action": "revoke", **secret})
    assert art.client is None


def test_another_thread_never_gets_the_client_of_the_old_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = ["antiga"]
    art = ListArtwork.from_env(tmp_path, None, lambda _name: key[0])
    assert art.client is not None
    building, release = threading.Event(), threading.Event()
    build = artwork.TmdbClient

    def slow(token: str) -> Any:
        building.set()
        release.wait(5)
        return build(token)

    monkeypatch.setattr(artwork, "TmdbClient", slow)
    key[0] = "nova"
    first = threading.Thread(target=lambda: art.client)
    first.start()
    assert building.wait(5)
    # A primeira thread está entre a chave nova e o cliente novo.
    monkeypatch.setattr(artwork, "TmdbClient", build)
    seen = art.client
    release.set()
    first.join(5)
    assert seen.headers["Authorization"] == "Bearer nova"
    assert art.client.headers["Authorization"] == "Bearer nova"


def test_a_running_queue_takes_new_titles_without_a_second_worker(
    tmp_path: Path,
) -> None:
    jobs: list[Any] = []
    tmdb = FakeTmdb()
    art = ListArtwork(tmp_path, client=tmdb, start_thread=jobs.append)
    assert art.request("movie", "Um") and art.request("movie", "Dois")
    assert len(jobs) == 1
    jobs.pop()()
    assert [call[1] for call in tmdb.calls] == ["um", "dois"]
    # A fila esvaziou: o próximo pedido sobe um trabalhador novo.
    assert art.request("movie", "Três") and len(jobs) == 1


def test_the_control_room_wires_artwork_into_the_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    monkeypatch.setattr(crs, "_ADDON_LISTS", None)
    lists = crs._addon_lists()
    assert isinstance(lists.artwork, ListArtwork)
    assert lists.artwork.own_cache == tmp_path / artwork.DB_NAME


def test_default_worker_runs_jobs_off_the_request_thread():
    import threading

    done = threading.Event()
    workers = []

    def record():
        workers.append(threading.current_thread())
        done.set()

    ListArtwork._thread(record)
    assert done.wait(timeout=3)
    assert workers[0] is not threading.current_thread()
