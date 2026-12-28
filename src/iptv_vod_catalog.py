"""Leitura do snapshot SQLite VOD publicado pelo pipeline independente."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import cinema_sections
import vod_episode_names
from iptv_vod import item_id as vod_item_id
from iptv_playback_headers import sanitize_playback_headers
from iptv_vod_metadata import audio_flag, lookup_cached, match_key
from vod_recheck import DEAD_FILE, load_dead
from vod_titles import item_facets, source_audio

VOD_SNAPSHOT_CONTRACT = "streamworks_vod_snapshot_v1"
ADULT_GENRE = cinema_sections.ADULT_GENRE
#: Visão por título: uma obra com as fontes em ``sources``. Sem ela, a API
#: devolve uma linha por URL, como os clientes antigos esperam.
VIEW_TITLES = "titles"
#: Ordem da lista: a padrão (``vod_order``) ou a alfabética, que é opção.
SORT_FEATURED = "featured"
SORT_TITLE = "title"
#: Fontes entregues por título. O player tenta poucas; o resto só pesaria.
MAX_SOURCES = 12

_SOURCE_FIELDS = (
    "id",
    "title",
    "url",
    "headers",
    "quality",
    "audio",
    "language",
    "source",
)
_SERIES_TITLE_COLUMNS = (
    "id,title,year,country,language,genres,logo,"
    "distinct_episodes AS episode_count,season_count"
)


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return " ".join(
        "".join(ch for ch in normalized if not unicodedata.combining(ch))
        .casefold()
        .split()
    )


def _public_source(source: Mapping[str, Any]) -> dict[str, Any]:
    """O que o player precisa de uma fonte; o resto já está no título."""
    return {name: source[name] for name in _SOURCE_FIELDS}


def _sha256(path: Path) -> str:
    """Hash em blocos: o banco tem centenas de MB e não cabe duas vezes na RAM."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _verified_snapshot(pointer_path: Path) -> tuple[Path | None, dict[str, Any]]:
    try:
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
        run_id = str(pointer.get("run_id", ""))
        snapshot = Path(str(pointer.get("snapshot", "")))
        if not snapshot.is_dir():
            snapshot = pointer_path.parent / "vod-snapshots" / run_id
        manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
        hashes = manifest.get("sha256", {})
        database = snapshot / "vod.db"
        expected = str(hashes.get("vod.db", ""))
        if (
            not run_id
            or manifest.get("run_id") != run_id
            or manifest.get("contract") != VOD_SNAPSHOT_CONTRACT
            or not database.is_file()
            or not expected
            or _sha256(database) != expected
        ):
            return None, {}
        return database, {**pointer, "snapshot": str(snapshot)}
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None, {}


class _Connection(sqlite3.Connection):
    """Conexão que sabe de que geração do catálogo ela lê."""

    generation: tuple[str, int] = ("", 0)


class VodCatalog:
    """Consultas paginadas contra uma geração VOD consistente e somente leitura."""

    def __init__(
        self,
        pointer_path: Path,
        legacy_database: Path | None = None,
        metadata_db: Path | None = None,
        *,
        background: bool = False,
    ) -> None:
        """``background``: confere a geração nova fora do pedido (AUD-18).

        O hash do banco leva segundos no servidor. Enquanto ele roda, os
        pedidos continuam na geração anterior; só o primeiro de todos espera.
        """
        self._background = background
        self._verifying: threading.Thread | None = None
        self.pointer_path = pointer_path
        self.legacy_database = legacy_database
        self.metadata_db = metadata_db
        self._lock = threading.Lock()
        self._pointer_mtime = -1.0
        self._database: Path | None = None
        self._manifest: dict[str, Any] = {}
        # O que se calcula uma vez por geração (ver ``_memo``).
        self._memo_generation: tuple[str, int] = ("", -1)
        self._memo_values: dict[str, Any] = {}
        # Itens fora do ar desde a publicação (AUD-29): id do item → título.
        self._dead_stamp: tuple[str, float] = ("", -1.0)
        self._dead_items: dict[str, str] = {}
        self._dead_titles = "[]"

    def _dead(self) -> tuple[dict[str, str], str]:
        """Itens, e filmes e séries (em JSON, para o SQL), que saíram do ar."""
        path = self.pointer_path.with_name(DEAD_FILE)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        with self._lock:
            stamp = (str(self._manifest.get("run_id") or ""), mtime)
            if stamp != self._dead_stamp:
                document = load_dead(path, stamp[0])
                self._dead_items = dict(document.get("items", {}))
                self._dead_titles = json.dumps(document.get("titles", []))
                self._dead_stamp = stamp
            return self._dead_items, self._dead_titles

    def _refresh(self) -> None:
        try:
            mtime = self.pointer_path.stat().st_mtime
        except OSError:
            mtime = 0.0
        with self._lock:
            if mtime == self._pointer_mtime:
                return
            if self._background and self._database is not None:
                if self._verifying is None or not self._verifying.is_alive():
                    self._verifying = threading.Thread(
                        target=self._verify,
                        args=(mtime,),
                        daemon=True,
                        name="vod-snapshot-verify",
                    )
                    self._verifying.start()
                return
            self._adopt(mtime, *_verified_snapshot(self.pointer_path))

    def _verify(self, mtime: float) -> None:
        database, manifest = _verified_snapshot(self.pointer_path)
        with self._lock:
            self._adopt(mtime, database, manifest)
        self.summary()

    def _adopt(
        self, mtime: float, database: Path | None, manifest: dict[str, Any]
    ) -> None:
        """Passa a servir a geração conferida (com ``_lock`` tomado)."""
        self._pointer_mtime = mtime
        if database is None and self.legacy_database and self.legacy_database.is_file():
            database = self.legacy_database
            manifest = {"run_id": "legacy", "snapshot": str(database.parent)}
        self._database = database
        self._manifest = manifest

    def warm(self) -> None:
        """Confere o snapshot e calcula os resumos antes do primeiro pedido."""
        self.summary()
        self.summary(view=VIEW_TITLES)

    def run_id(self) -> str:
        """Run da geração VOD servida (vazio quando não há catálogo)."""
        self._refresh()
        with self._lock:
            return str(self._manifest.get("run_id") or "")

    def _connect(self) -> _Connection | None:
        self._refresh()
        with self._lock:
            database = self._database
        if database is None:
            return None
        try:
            stamp = database.stat().st_mtime_ns
        except OSError:
            stamp = 0
        connection = sqlite3.connect(
            f"file:{database}?mode=ro", uri=True, timeout=5, factory=_Connection
        )
        connection.generation = (str(database), stamp)
        connection.row_factory = sqlite3.Row
        return connection

    def _with_meta(
        self, connection: _Connection, rows: list[Any], kind: str
    ) -> list[dict[str, Any]]:
        """Anexa ``audio`` e a ficha do cache TMDB (``meta``) a uma página."""
        items = [self._with_headers(row) for row in rows]
        return self._attach_meta(connection, items, kind)

    def _parts(
        self, connection: _Connection, items: list[dict[str, Any]], kind: str
    ) -> set[str]:
        """Ids das partes separadas da obra cuja ficha a chave encontraria.

        "Rocky.2" tem a chave de "Rocky". Quem decide é o agrupamento, que viu
        a ficha: "Duna (Parte 2)" casa com a de "Duna: Parte Dois" e a mantém.
        """
        if kind != "movie" or not items or not self._grouped(connection):
            return set()
        marks = ",".join("?" * len(items))
        return {
            str(row[0])
            for row in connection.execute(
                "SELECT i.id FROM items i JOIN titles t ON t.id=i.title_id "
                f"WHERE i.id IN ({marks}) AND t.part IS NOT NULL",
                [item["id"] for item in items],
            )
        }

    def _attach_meta(
        self, connection: _Connection, items: list[dict[str, Any]], kind: str
    ) -> list[dict[str, Any]]:
        # Chave com ano (AUD-26): homônimos de anos distantes não dividem ficha.
        keys = [match_key(str(item["title"])) for item in items]
        cached = (
            lookup_cached(self.metadata_db, kind, keys)
            if self.metadata_db and kind in {"movie", "series"}
            else {}
        )
        parts = self._parts(connection, items, kind)
        for item, key in zip(items, keys, strict=True):
            item["audio"] = audio_flag(str(item["title"]))
            # O filme comum homônimo não empresta a ficha ao conteúdo adulto.
            adult = ADULT_GENRE.search(str(item.get("genre") or ""))
            # Nem a primeira parte empresta a dela à segunda.
            item["meta"] = None if adult or item["id"] in parts else cached.get(key)
        return items

    @staticmethod
    def _header_column(connection: sqlite3.Connection) -> str:
        # Snapshots antigos permanecem somente leitura, sem migração em produção.
        columns = {row[1] for row in connection.execute("PRAGMA table_info(items)")}
        return ",headers " if "headers" in columns else ", '{}' AS headers "

    @staticmethod
    def _with_headers(row: Any) -> dict[str, Any]:
        item = dict(row)
        if "headers" in item:
            try:
                values = json.loads(item["headers"])
            except (ValueError, TypeError):
                values = None
            item["headers"] = (
                sanitize_playback_headers(values) if isinstance(values, dict) else {}
            )
        return item

    def available(self) -> bool:
        """Há um catálogo VOD local (snapshot verificado ou o banco legado)."""
        self._refresh()
        with self._lock:
            return self._database is not None

    def summary(self, *, view: str = "") -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {
                "available": False,
                "run_id": None,
                "movies": 0,
                "series": 0,
                "recordings": 0,
                "episodes": 0,
                "countries": [],
                "genres": [],
                "sections": [],
            }
        try:
            metadata = dict(
                connection.execute("SELECT key,value FROM metadata").fetchall()
            )
            with self._lock:
                run_id = self._manifest.get("run_id")
            result = {
                "available": True,
                "run_id": run_id or metadata.get("run_id"),
                "built_at": metadata.get("built_at", ""),
                "movies": int(metadata.get("movies", 0)),
                "series": int(metadata.get("series", 0)),
                "recordings": int(metadata.get("recordings", 0)),
                "episodes": int(metadata.get("episodes", 0)),
            }
            if view == VIEW_TITLES and "summary_titles" in metadata:
                return {
                    **result,
                    **json.loads(metadata["summary_titles"]),
                    "view": VIEW_TITLES,
                }
            return {
                **result,
                # Gerações até a 1.26 não trazem as facetas prontas.
                **self._memo(
                    connection,
                    "facets",
                    lambda: (
                        json.loads(metadata["summary_items"])
                        if "summary_items" in metadata
                        else item_facets(connection)
                    ),
                ),
                "sections": self._sections(connection)["public"],
            }
        finally:
            connection.close()

    def _memo(
        self, connection: _Connection, name: str, compute: Callable[[], Any]
    ) -> Any:
        """``compute`` uma vez por geração: o banco publicado não muda.

        Recalcular a cada pedido era a maior parte do tempo das rotas do
        Cinema (AUD-31). A troca de snapshot descarta os valores antigos.

        A geração é a da conexão, não a atual: o pedido que abriu o banco
        antes da troca não pode gravar a resposta dele na geração nova.
        """
        generation = connection.generation
        with self._lock:
            if self._memo_generation == generation and name in self._memo_values:
                return self._memo_values[name]
        value = compute()
        with self._lock:
            if self._memo_generation != generation:
                self._memo_generation, self._memo_values = generation, {}
            self._memo_values[name] = value
        return value

    def _grouped(self, connection: _Connection) -> bool:
        """A geração servida tem a tabela ``titles`` (contrato 3 em diante)."""
        return bool(
            self._memo(
                connection,
                "grouped",
                lambda: (
                    connection.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='titles'"
                    ).fetchone()
                    is not None
                ),
            )
        )

    def _order(
        self, connection: _Connection, table: str, sort: str
    ) -> tuple[str, dict[str, str]]:
        """``ORDER BY`` da lista e o campo ``sort`` da resposta.

        Snapshot gerado antes da ordem padrão não tem ``list_order``: segue em
        A–Z, e a resposta diz isso para o cliente não oferecer a escolha.
        """
        if sort != SORT_TITLE and self._memo(
            connection,
            f"ordered:{table}",
            lambda: any(
                row[1] == "list_order"
                for row in connection.execute(f"PRAGMA table_info({table})")
            ),
        ):
            return "list_order", {"sort": SORT_FEATURED}
        return "title_search,id", {"sort": SORT_TITLE}

    def has_url(self, url: str) -> bool:
        """Diz se ``url`` pertence à geração VOD publicada.

        Alimenta a allowlist anti-SSRF do proxy web: sem isso todo filme e
        episódio recebia 403 no Safari, que não tem o protocolo ``iptv://``.
        O id do item é o hash da URL: a chave primária acha a linha sem um
        índice só de endereços, que pesava 80 MB no banco publicado.
        """
        connection = self._connect()
        if connection is None:
            return False
        try:
            row = connection.execute(
                "SELECT 1 FROM items WHERE id=? AND url=?", (vod_item_id(url), url)
            ).fetchone()
            return row is not None
        finally:
            connection.close()

    @staticmethod
    def _adult_genres(connection: sqlite3.Connection, table: str) -> list[str]:
        """Gêneros de conteúdo adulto presentes nesta geração do catálogo."""
        # Episódio só aparece dentro da série, que tem a tabela dela.
        only = " AND kind<>'episode'" if table == "items" else ""
        rows = connection.execute(
            f"SELECT DISTINCT genre FROM {table} WHERE genre<>''{only}"
        ).fetchall()
        return sorted(row[0] for row in rows if ADULT_GENRE.search(str(row[0])))

    def _hidden_genres(self, connection: _Connection, table: str) -> list[str]:
        """``_adult_genres`` memorizado enquanto o arquivo do banco não muda."""
        hidden: list[str] = self._memo(
            connection,
            f"hidden:{table}",
            lambda: self._adult_genres(connection, table),
        )
        return hidden

    def _sections(self, connection: _Connection) -> dict[str, Any]:
        """Seções do Cinema desta geração, memorizadas enquanto o banco não muda.

        ``genres`` diz quais gêneros de filme (``movie``) e de série
        (``series``) formam cada seção; ``public`` é a lista do resumo, só com
        as seções que têm título. O gênero é o grupo que a fonte declarou
        ("Series | Dorama", "Animes Dublados"), e gênero adulto não entra.
        """
        result: dict[str, Any] = self._memo(
            connection, "sections", lambda: self._compute_sections(connection)
        )
        return result

    @staticmethod
    def _compute_sections(connection: sqlite3.Connection) -> dict[str, Any]:
        queries = {
            "movie": "SELECT genre, COUNT(*) FROM items "
            "WHERE kind<>'episode' AND kind='movie' AND genre<>'' GROUP BY genre",
            "series": "SELECT genre, COUNT(*) FROM series "
            "WHERE genre<>'' GROUP BY genre",
        }
        genres: dict[str, dict[str, list[str]]] = {"movie": {}, "series": {}}
        totals: dict[str, dict[str, int]] = {"movie": {}, "series": {}}
        for kind, sql in queries.items():
            for genre, count in connection.execute(sql).fetchall():
                name = str(genre)
                section = cinema_sections.classify(name)
                if not section or ADULT_GENRE.search(name):
                    continue
                genres[kind].setdefault(section, []).append(name)
                totals[kind][section] = totals[kind].get(section, 0) + int(count)
        return {
            "genres": genres,
            "public": [
                cinema_sections.public(
                    section,
                    movies=totals["movie"].get(section, 0),
                    series=totals["series"].get(section, 0),
                )
                for section in cinema_sections.IDS
                if section in totals["movie"] or section in totals["series"]
            ],
        }

    def _section_genres(
        self, connection: _Connection, kind: str, section: str
    ) -> list[str] | None:
        """Gêneros da seção pedida; ``None`` quando não há filtro de seção."""
        if not section:
            return None
        return list(self._sections(connection)["genres"][kind].get(section, ()))

    @staticmethod
    def _where(
        *,
        query: str = "",
        country: str = "",
        genre: str = "",
        kind: str | None = None,
        hidden: list[str] | None = None,
        section_genres: list[str] | None = None,
    ) -> tuple[str, list[object]]:
        clauses: list[str] = []
        params: list[object] = []
        if kind:
            # O primeiro termo parece sobrar, mas é ele que deixa o SQLite usar
            # os índices de título, que não guardam episódios.
            clauses.append("kind<>'episode' AND kind=?")
            params.append(kind)
        if section_genres is not None:
            # Seção sem gênero nesta geração (ou desconhecida) não tem título:
            # devolver o catálogo inteiro seria o contrário do que se pediu.
            if not section_genres:
                return "0", []
            clauses.append(f"genre IN ({','.join('?' * len(section_genres))})")
            params.extend(section_genres)
        # Conteúdo adulto só aparece quando o gênero é escolhido de propósito:
        # a lista é alfabética e os títulos adultos abriam a primeira tela do
        # Cinema, no Hub e na TV.
        if hidden and not genre:
            clauses.append(f"genre NOT IN ({','.join('?' * len(hidden))})")
            params.extend(hidden)
        if query:
            clauses.append("title_search LIKE ?")
            params.append(f"%{_fold(query)}%")
        if country:
            clauses.append("country=?")
            params.append(country.upper())
        if genre:
            clauses.append("genre=?")
            params.append(genre)
        return (" AND ".join(clauses) if clauses else "1=1"), params

    @staticmethod
    def _title_where(
        kind: str, *, query: str, country: str, genre: str, section: str
    ) -> tuple[str, list[object]]:
        """Filtro da visão por título: gênero, seção e país vêm das etiquetas."""
        clauses = [] if genre else ["adult=0"]
        params: list[object] = []
        for field, value in (
            ("genre", genre),
            ("section", section),
            ("country", country.upper()),
        ):
            if value:
                clauses.append(
                    "id IN (SELECT title_id FROM title_tags "
                    "WHERE kind=? AND field=? AND value=?)"
                )
                params.extend((kind, field, value))
        if query:
            clauses.append("search LIKE ?")
            params.append(f"%{_fold(query)}%")
        return " AND ".join(clauses) or "1=1", params

    def _sources(
        self, connection: _Connection, title_ids: Iterable[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """Fontes de cada título, na ordem em que o player deve tentá-las."""
        ids = list(title_ids)
        found: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in connection.execute(
            "SELECT title_id,id,title,year,country,language,genre,quality,logo,url,"
            "source"
            + self._header_column(connection)
            + f"FROM items WHERE title_id IN ({','.join('?' * len(ids))}) "
            "AND source_rank<? ORDER BY title_id,source_rank",
            (*ids, MAX_SOURCES),
        ):
            source = self._with_headers(row)
            source["audio"] = source_audio(str(source["title"]), str(source["genre"]))
            found[source.pop("title_id")].append(source)
        dead, _ = self._dead()
        for title_id, own in found.items():
            # Sem nenhuma viva ficam todas: quem abre um favorito pode tentar.
            found[title_id] = [s for s in own if s["id"] not in dead] or own
        return found

    def _movie_titles(
        self,
        connection: _Connection,
        *,
        limit: int,
        offset: int,
        sort: str,
        **filters: str,
    ) -> dict[str, Any]:
        where, params = self._title_where("movie", **filters)
        order, sorted_by = self._order(connection, "titles", sort)
        dead, dead_titles = self._dead()
        if dead:
            where += " AND id NOT IN (SELECT value FROM json_each(?))"
            params.append(dead_titles)
        total = connection.execute(
            f"SELECT COUNT(*) FROM titles WHERE {where}", params
        ).fetchone()[0]
        rows = connection.execute(
            "SELECT id,title,year,genres,source_count FROM titles "
            f"WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        sources = self._sources(connection, [row["id"] for row in rows])
        items = []
        lost = Counter(dead.values())
        for row in rows:
            own = sources[row["id"]]
            # Os campos da melhor fonte ficam no título: quem ignora
            # ``sources`` toca a primeira, como sempre.
            items.append(
                {
                    **own[0],
                    **dict(row),
                    "source_count": row["source_count"] - lost[row["id"]],
                    "logo": next((s["logo"] for s in own if s["logo"]), ""),
                    "country": next((s["country"] for s in own if s["country"]), ""),
                    "sources": [_public_source(source) for source in own],
                }
            )
        page = self._title_page(
            connection, "movie", items, total=total, limit=limit, offset=offset
        )
        return {**page, **sorted_by}

    def _title_page(
        self,
        connection: _Connection,
        kind: str,
        items: list[dict[str, Any]],
        *,
        total: int,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        for item in items:
            item["genres"] = json.loads(item["genres"])
            # O principal: o campo que os clientes já mostram.
            item["genre"] = item["genres"][0] if item["genres"] else ""
        audio = {item["id"]: item["audio"] for item in items if "audio" in item}
        for item in self._attach_meta(connection, items, kind):
            item["audio"] = audio.get(item["id"], item["audio"])
        return {
            "available": True,
            "view": VIEW_TITLES,
            "total": int(total),
            "offset": offset,
            "limit": limit,
            "items": items,
        }

    def movies(
        self,
        *,
        query: str = "",
        country: str = "",
        genre: str = "",
        section: str = "",
        limit: int = 60,
        offset: int = 0,
        view: str = "",
        sort: str = "",
    ) -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {"available": False, "total": 0, "items": []}
        try:
            if view == VIEW_TITLES and self._grouped(connection):
                return self._movie_titles(
                    connection,
                    query=query,
                    country=country,
                    genre=genre,
                    section=section,
                    limit=limit,
                    offset=offset,
                    sort=sort,
                )
            where, params = self._where(
                query=query,
                country=country,
                genre=genre,
                kind="movie",
                hidden=self._hidden_genres(connection, "items"),
                section_genres=self._section_genres(connection, "movie", section),
            )
            dead, _ = self._dead()
            if dead:
                where += " AND id NOT IN (SELECT value FROM json_each(?))"
                params.append(json.dumps(list(dead)))
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM items WHERE {where}", params
                ).fetchone()[0]
            )
            order, sorted_by = self._order(connection, "items", sort)
            rows = connection.execute(
                "SELECT id,title,year,country,language,genre,quality,logo,url,source"
                + self._header_column(connection)
                + f"FROM items WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return {
                "available": True,
                "total": total,
                "offset": offset,
                "limit": limit,
                **sorted_by,
                "items": self._with_meta(connection, rows, "movie"),
            }
        finally:
            connection.close()

    def recordings(
        self,
        *,
        query: str = "",
        country: str = "",
        genre: str = "",
        limit: int = 60,
        offset: int = 0,
        sort: str = "",
    ) -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {"available": False, "total": 0, "items": []}
        try:
            where, params = self._where(
                query=query,
                country=country,
                genre=genre,
                kind="recording",
                hidden=self._hidden_genres(connection, "items"),
            )
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM items WHERE {where}", params
                ).fetchone()[0]
            )
            order, sorted_by = self._order(connection, "items", sort)
            rows = connection.execute(
                "SELECT id,title,year,country,language,genre,quality,logo,url,source"
                + self._header_column(connection)
                + f"FROM items WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return {
                "available": True,
                "total": total,
                "offset": offset,
                "limit": limit,
                **sorted_by,
                "items": self._with_meta(connection, rows, "recording"),
            }
        finally:
            connection.close()

    def series(
        self,
        *,
        query: str = "",
        country: str = "",
        genre: str = "",
        section: str = "",
        limit: int = 60,
        offset: int = 0,
        view: str = "",
        sort: str = "",
    ) -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {"available": False, "total": 0, "items": []}
        try:
            order, sorted_by = self._order(connection, "series", sort)
            if view == VIEW_TITLES and self._grouped(connection):
                where, params = self._title_where(
                    "series",
                    query=query,
                    country=country,
                    genre=genre,
                    section=section,
                )
                dead, dead_titles = self._dead()
                if dead:
                    where += " AND id NOT IN (SELECT value FROM json_each(?))"
                    params.append(dead_titles)
                total = connection.execute(
                    f"SELECT COUNT(*) FROM series WHERE {where}", params
                ).fetchone()[0]
                rows = connection.execute(
                    f"SELECT {_SERIES_TITLE_COLUMNS} FROM series WHERE {where} "
                    f"ORDER BY {order} LIMIT ? OFFSET ?",
                    (*params, limit, offset),
                ).fetchall()
                page = self._title_page(
                    connection,
                    "series",
                    [dict(row) for row in rows],
                    total=total,
                    limit=limit,
                    offset=offset,
                )
                return {**page, **sorted_by}
            where, params = self._where(
                query=query,
                country=country,
                genre=genre,
                hidden=self._hidden_genres(connection, "series"),
                section_genres=self._section_genres(connection, "series", section),
            )
            dead, dead_titles = self._dead()
            if dead:
                where += " AND id NOT IN (SELECT value FROM json_each(?))"
                params.append(dead_titles)
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM series WHERE {where}", params
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"SELECT id,title,year,country,language,genre,logo,episode_count,season_count "
                f"FROM series WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return {
                "available": True,
                "total": total,
                "offset": offset,
                "limit": limit,
                **sorted_by,
                "items": self._with_meta(connection, rows, "series"),
            }
        finally:
            connection.close()

    _ITEM_COLUMNS = (
        "SELECT id,kind,title,series_id,season,episode,year,country,language,"
        "genre,quality,logo,url,source"
    )

    def item(self, item_id: str) -> dict[str, Any] | None:
        """Um filme, episódio ou gravação pelo id, com a ficha quando houver."""
        connection = self._connect()
        if connection is None:
            return None
        try:
            row = connection.execute(
                self._ITEM_COLUMNS
                + self._header_column(connection)
                + "FROM items WHERE id=?",
                (item_id,),
            ).fetchone()
            if row is None:
                return None
            return self._with_meta(connection, [row], str(row["kind"]))[0]
        finally:
            connection.close()

    def series_videos(self, series_id: str) -> dict[str, Any] | None:
        """A série com todos os episódios, de todas as temporadas."""
        connection = self._connect()
        if connection is None:
            return None
        try:
            series_id = self._canonical_series(connection, series_id)
            series = connection.execute(
                "SELECT id,title,year,country,language,genre,logo,episode_count,"
                "season_count FROM series WHERE id=?",
                (series_id,),
            ).fetchone()
            if series is None:
                return None
            rows = connection.execute(
                self._ITEM_COLUMNS
                + self._header_column(connection)
                + "FROM items WHERE series_id=? ORDER BY COALESCE(season,1),"
                "COALESCE(episode,999999),title_search,id",
                (series_id,),
            ).fetchall()
            return {
                "series": self._with_meta(connection, [series], "series")[0],
                "items": [self._with_headers(row) for row in rows],
            }
        finally:
            connection.close()

    def title_years(self, kind: str) -> dict[str, frozenset[int | None]]:
        """Chave de título (``match_key``) e os anos que o catálogo tem dela.

        Responde "a casa tem este título?" para uma fileira inteira de addon
        sem uma varredura por item, que é o preço de ``titles_matching``.
        """
        connection = self._connect()
        if connection is None:
            return {}
        try:
            years: dict[str, frozenset[int | None]] = self._memo(
                connection,
                f"title-years:{kind}",
                lambda: self._compute_title_years(connection, kind),
            )
            return years
        finally:
            connection.close()

    def _compute_title_years(
        self, connection: _Connection, kind: str
    ) -> dict[str, frozenset[int | None]]:
        grouped = self._grouped(connection)
        name = "search" if grouped else "title"
        if kind == "series":
            source = "series"
        else:
            source = "titles" if grouped else "items WHERE kind='movie'"
        years: dict[str, set[int | None]] = {}
        for names, year in connection.execute(f"SELECT {name},year FROM {source}"):
            for text in str(names).split("\n"):
                years.setdefault(match_key(text)[0], set()).add(year)
        years.pop("", None)
        return {key: frozenset(found) for key, found in years.items()}

    def titles_matching(self, kind: str, key: str) -> list[dict[str, Any]]:
        """Filmes (ou séries) cujo título casa com a chave ``key`` da ficha.

        A chave é a de ``match_key`` (título dobrado, sem ano, qualidade e
        pontuação), a mesma do cache de fichas. O banco não a guarda, mas cada
        palavra da chave é substring do ``title_search`` (mesmo ``_fold``):
        todas filtram por ``LIKE`` e a comparação exata é feita aqui. Antes só a
        maior palavra filtrava, com ``LIMIT 400``, e títulos de palavra comum
        ("amor") perdiam o item certo depois do teto (AUD-31). Serve à ponte de
        id externo (IMDb) para título do catálogo.
        """
        words = sorted(set(key.split()), key=len, reverse=True)
        if not words:
            return []
        connection = self._connect()
        if connection is None:
            return []
        params = [f"%{word}%" for word in words]
        try:
            if self._grouped(connection):
                return self._grouped_matching(connection, kind, key, params)
            likes = " AND ".join("title_search LIKE ?" for _ in words)
            if kind == "series":
                rows = connection.execute(
                    "SELECT id,title,year,country,language,genre,logo,"
                    f"episode_count,season_count FROM series WHERE {likes} "
                    "ORDER BY title_search,id",
                    params,
                ).fetchall()
            else:
                rows = connection.execute(
                    self._ITEM_COLUMNS
                    + self._header_column(connection)
                    + f"FROM items WHERE kind='movie' AND {likes} "
                    "ORDER BY title_search,id",
                    params,
                ).fetchall()
            return [
                self._with_headers(row)
                for row in rows
                if match_key(str(row["title"]))[0] == key
            ]
        finally:
            connection.close()

    def _grouped_matching(
        self,
        connection: _Connection,
        kind: str,
        key: str,
        params: list[str],
    ) -> list[dict[str, Any]]:
        """``titles_matching`` por título: qualquer grafia da obra serve.

        Filme devolve as fontes na ordem em que o player deve tentá-las.
        """
        series = kind == "series"
        columns = (
            "id,title,year,country,language,genre,logo,episode_count,season_count"
            if series
            else "id"
        )
        likes = " AND ".join("search LIKE ?" for _ in params)
        rows = [
            {name: row[name] for name in row.keys() if name != "search"}
            for row in connection.execute(
                f"SELECT {columns},search FROM {'series' if series else 'titles'} "
                f"WHERE {likes} ORDER BY title_search,id",
                params,
            )
            if any(match_key(name)[0] == key for name in row["search"].split("\n"))
        ]
        if series:
            return rows
        sources = self._sources(connection, [row["id"] for row in rows])
        return [source for row in rows for source in sources[row["id"]]]

    def copies(self, item_id: str) -> list[dict[str, Any]]:
        """Todas as fontes do filme ou episódio, a melhor primeiro."""
        connection = self._connect()
        if connection is None:
            return []
        try:
            if not self._grouped(connection):
                item = self.item(item_id)
                return [item] if item else []
            row = connection.execute(
                "SELECT title_id FROM items WHERE id=?", (item_id,)
            ).fetchone()
            if row is None:
                return []
            return self._sources(connection, [row[0]])[row[0]]
        finally:
            connection.close()

    def _canonical_series(self, connection: _Connection, series_id: str) -> str:
        """O id atual de uma série salva antes de ser unida a outra grafia."""
        if not self._grouped(connection):
            return series_id
        row = connection.execute(
            "SELECT series_id FROM series_aliases WHERE id=?", (series_id,)
        ).fetchone()
        return str(row[0]) if row else series_id

    def _episode_titles(
        self, connection: _Connection, series_id: str, season: int | None
    ) -> dict[str, Any]:
        """Episódios de uma temporada, um por número, cada um com as fontes."""
        series = connection.execute(
            f"SELECT {_SERIES_TITLE_COLUMNS} FROM series WHERE id=?", (series_id,)
        ).fetchone()
        if series is None:
            return {"available": True, "series": None, "seasons": [], "items": []}
        seasons = [
            dict(row)
            for row in connection.execute(
                "SELECT COALESCE(season,1) season,COUNT(DISTINCT title_id) "
                "episode_count FROM items WHERE series_id=? "
                "GROUP BY COALESCE(season,1) ORDER BY 1",
                (series_id,),
            )
        ]
        selected = season if season is not None else int(seasons[0]["season"])
        items: dict[str, dict[str, Any]] = {}
        for row in connection.execute(
            "SELECT title_id,id,title,season,episode,year,country,language,genre,"
            "quality,logo,url,source"
            + self._header_column(connection)
            + "FROM items WHERE series_id=? AND COALESCE(season,1)=? "
            "AND source_rank<? ORDER BY COALESCE(episode,999999),title_id,source_rank",
            (series_id, selected, MAX_SOURCES),
        ):
            source = self._with_headers(row)
            source["audio"] = source_audio(str(source["title"]), str(source["genre"]))
            title_id = source.pop("title_id")
            item = items.setdefault(title_id, {**source, "sources": []})
            item["sources"].append(_public_source(source))
        dead, _ = self._dead()
        for title_id, item in list(items.items()):
            alive = [s for s in item["sources"] if s["id"] not in dead]
            if not alive:
                del items[title_id]
                continue
            if len(alive) < len(item["sources"]):
                # Os campos do topo são os da primeira fonte.
                item.update(alive[0])
                item["sources"] = alive
            item["source_count"] = len(item["sources"])
        page = self._title_page(
            connection, "series", [dict(series)], total=1, limit=1, offset=0
        )
        found = list(items.values())
        vod_episode_names.attach(found, page["items"][0], selected, self.metadata_db)
        return {
            "available": True,
            "view": VIEW_TITLES,
            "series": page["items"][0],
            "season": selected,
            "seasons": seasons,
            "items": found,
        }

    def episodes(
        self, series_id: str, *, season: int | None = None, view: str = ""
    ) -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {"available": False, "series": None, "seasons": [], "items": []}
        try:
            series_id = self._canonical_series(connection, series_id)
            if view == VIEW_TITLES and self._grouped(connection):
                return self._episode_titles(connection, series_id, season)
            series = connection.execute(
                "SELECT id,title,year,country,language,genre,logo,episode_count,season_count FROM series WHERE id=?",
                (series_id,),
            ).fetchone()
            if series is None:
                return {"available": True, "series": None, "seasons": [], "items": []}
            seasons = [
                dict(row)
                for row in connection.execute(
                    "SELECT COALESCE(season,1) season,COUNT(*) episode_count FROM items "
                    "WHERE series_id=? GROUP BY COALESCE(season,1) ORDER BY season",
                    (series_id,),
                ).fetchall()
            ]
            selected = (
                season
                if season is not None
                else (int(seasons[0]["season"]) if seasons else 1)
            )
            rows = connection.execute(
                "SELECT id,title,season,episode,year,country,language,genre,quality,logo,url,source"
                + self._header_column(connection)
                + "FROM items WHERE series_id=? AND COALESCE(season,1)=? "
                "ORDER BY COALESCE(episode,999999),title_search,id",
                (series_id, selected),
            ).fetchall()
            page = self._with_meta(connection, [series], "series")[0]
            found = [self._with_headers(row) for row in rows]
            vod_episode_names.attach(found, page, selected, self.metadata_db)
            return {
                "available": True,
                "series": page,
                "season": selected,
                "seasons": seasons,
                "items": found,
            }
        finally:
            connection.close()
