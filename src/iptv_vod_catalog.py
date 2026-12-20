"""Leitura do snapshot SQLite VOD publicado pelo pipeline independente."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import unicodedata
from pathlib import Path
from typing import Any

import cinema_sections
from iptv_playback_headers import sanitize_playback_headers
from iptv_vod_metadata import audio_flag, lookup_cached, match_key

VOD_SNAPSHOT_CONTRACT = "streamworks_vod_snapshot_v1"
#: Grupos que as fontes usam para conteúdo adulto ("XXX_RUS", "FILMES | XXX
#: ADULTOS", "FILMES PORNO"). Casa pelo gênero declarado, não pelo título.
ADULT_GENRE = re.compile(
    r"xxx|adult|porn|erotic|er[oó]tic|hentai|\+ ?18|18 ?\+", re.IGNORECASE
)


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return " ".join(
        "".join(ch for ch in normalized if not unicodedata.combining(ch))
        .casefold()
        .split()
    )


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
            or hashlib.sha256(database.read_bytes()).hexdigest() != expected
        ):
            return None, {}
        return database, {**pointer, "snapshot": str(snapshot)}
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None, {}


class VodCatalog:
    """Consultas paginadas contra uma geração VOD consistente e somente leitura."""

    def __init__(
        self,
        pointer_path: Path,
        legacy_database: Path | None = None,
        metadata_db: Path | None = None,
    ) -> None:
        self.pointer_path = pointer_path
        self.legacy_database = legacy_database
        self.metadata_db = metadata_db
        self._lock = threading.Lock()
        self._pointer_mtime = -1.0
        self._database: Path | None = None
        self._manifest: dict[str, Any] = {}
        # Gêneros adultos por (banco, mtime, tabela). Recalcular a cada pedido
        # era um ``SELECT DISTINCT genre`` sobre o catálogo inteiro: 60% do
        # tempo de ``/api/vod/movies`` (AUD-31).
        self._hidden_genres_cache: dict[tuple[str, int, str], list[str]] = {}
        # Seções do Cinema desta geração (ADD-23), pelo mesmo motivo: sai de um
        # ``GROUP BY genre`` sobre o catálogo inteiro e só muda com o snapshot.
        self._sections_cache: dict[tuple[str, int], dict[str, Any]] = {}

    def _refresh(self) -> None:
        try:
            mtime = self.pointer_path.stat().st_mtime
        except OSError:
            mtime = 0.0
        with self._lock:
            if mtime == self._pointer_mtime:
                return
            self._pointer_mtime = mtime
            database, manifest = _verified_snapshot(self.pointer_path)
            if (
                database is None
                and self.legacy_database
                and self.legacy_database.is_file()
            ):
                database = self.legacy_database
                manifest = {"run_id": "legacy", "snapshot": str(database.parent)}
            self._database = database
            self._manifest = manifest

    def run_id(self) -> str:
        """Run da geração VOD servida (vazio quando não há catálogo)."""
        self._refresh()
        with self._lock:
            return str(self._manifest.get("run_id") or "")

    def _connect(self) -> sqlite3.Connection | None:
        self._refresh()
        with self._lock:
            database = self._database
        if database is None:
            return None
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _with_meta(self, rows: list[Any], kind: str) -> list[dict[str, Any]]:
        """Anexa ``audio`` e a ficha do cache TMDB (``meta``) a uma página."""
        items = [self._with_headers(row) for row in rows]
        # Chave com ano (AUD-26): homônimos de anos distantes não dividem ficha.
        keys = [match_key(str(item["title"])) for item in items]
        cached = (
            lookup_cached(self.metadata_db, kind, keys)
            if self.metadata_db and kind in {"movie", "series"}
            else {}
        )
        for item, key in zip(items, keys, strict=True):
            item["audio"] = audio_flag(str(item["title"]))
            item["meta"] = cached.get(key)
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

    @staticmethod
    def _facets(
        connection: sqlite3.Connection, table: str
    ) -> dict[str, list[dict[str, Any]]]:
        facets: dict[str, list[dict[str, Any]]] = {}
        for field in ("country", "genre"):
            rows = connection.execute(
                f"SELECT {field} value, COUNT(*) count FROM {table} "
                f"WHERE {field}<>'' GROUP BY {field} ORDER BY count DESC, value LIMIT 100"
            ).fetchall()
            facets["countries" if field == "country" else "genres"] = [
                dict(row) for row in rows
            ]
        return facets

    def available(self) -> bool:
        """Há um catálogo VOD local (snapshot verificado ou o banco legado)."""
        self._refresh()
        with self._lock:
            return self._database is not None

    def summary(self) -> dict[str, Any]:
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
            facets = self._facets(connection, "items")
            with self._lock:
                run_id = self._manifest.get("run_id")
            return {
                "available": True,
                "run_id": run_id or metadata.get("run_id"),
                "built_at": metadata.get("built_at", ""),
                "movies": int(metadata.get("movies", 0)),
                "series": int(metadata.get("series", 0)),
                "recordings": int(metadata.get("recordings", 0)),
                "episodes": int(metadata.get("episodes", 0)),
                **facets,
                "sections": self._sections(connection)["public"],
            }
        finally:
            connection.close()

    def has_url(self, url: str) -> bool:
        """Diz se ``url`` pertence à geração VOD publicada.

        Alimenta a allowlist anti-SSRF do proxy web: sem isso todo filme e
        episódio recebia 403 no Safari, que não tem o protocolo ``iptv://``.
        Gerações antigas não têm ``idx_items_url`` e caem numa varredura de
        ~50 ms; o chamador memoriza o acerto para os Range seguintes.
        """
        connection = self._connect()
        if connection is None:
            return False
        try:
            row = connection.execute(
                "SELECT 1 FROM items WHERE url = ? LIMIT 1", (url,)
            ).fetchone()
            return row is not None
        finally:
            connection.close()

    @staticmethod
    def _adult_genres(connection: sqlite3.Connection, table: str) -> list[str]:
        """Gêneros de conteúdo adulto presentes nesta geração do catálogo."""
        rows = connection.execute(
            f"SELECT DISTINCT genre FROM {table} WHERE genre<>''"
        ).fetchall()
        return sorted(row[0] for row in rows if ADULT_GENRE.search(str(row[0])))

    def _hidden_genres(self, connection: sqlite3.Connection, table: str) -> list[str]:
        """``_adult_genres`` memorizado enquanto o arquivo do banco não muda."""
        with self._lock:
            database = self._database
        try:
            stamp = database.stat().st_mtime_ns if database else 0
        except OSError:
            stamp = 0
        key = (str(database), stamp, table)
        with self._lock:
            cached = self._hidden_genres_cache.get(key)
        if cached is not None:
            return cached
        hidden = self._adult_genres(connection, table)
        with self._lock:
            # Só a geração atual interessa: a troca de snapshot descarta o resto.
            self._hidden_genres_cache = {
                k: v for k, v in self._hidden_genres_cache.items() if k[:2] == key[:2]
            }
            self._hidden_genres_cache[key] = hidden
        return hidden

    def _sections(self, connection: sqlite3.Connection) -> dict[str, Any]:
        """Seções do Cinema desta geração, memorizadas enquanto o banco não muda.

        ``genres`` diz quais gêneros de filme (``movie``) e de série
        (``series``) formam cada seção; ``public`` é a lista do resumo, só com
        as seções que têm título. O gênero é o grupo que a fonte declarou
        ("Series | Dorama", "Animes Dublados"), e gênero adulto não entra.
        """
        with self._lock:
            database = self._database
        try:
            stamp = database.stat().st_mtime_ns if database else 0
        except OSError:
            stamp = 0
        key = (str(database), stamp)
        with self._lock:
            cached = self._sections_cache.get(key)
        if cached is not None:
            return cached
        queries = {
            "movie": "SELECT genre, COUNT(*) FROM items "
            "WHERE kind='movie' AND genre<>'' GROUP BY genre",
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
        result = {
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
        with self._lock:
            # Só a geração atual interessa: a troca de snapshot descarta o resto.
            self._sections_cache = {key: result}
        return result

    def _section_genres(
        self, connection: sqlite3.Connection, kind: str, section: str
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
            clauses.append("kind=?")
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

    def movies(
        self,
        *,
        query: str = "",
        country: str = "",
        genre: str = "",
        section: str = "",
        limit: int = 60,
        offset: int = 0,
    ) -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {"available": False, "total": 0, "items": []}
        try:
            where, params = self._where(
                query=query,
                country=country,
                genre=genre,
                kind="movie",
                hidden=self._hidden_genres(connection, "items"),
                section_genres=self._section_genres(connection, "movie", section),
            )
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM items WHERE {where}", params
                ).fetchone()[0]
            )
            rows = connection.execute(
                "SELECT id,title,year,country,language,genre,quality,logo,url,source"
                + self._header_column(connection)
                + f"FROM items WHERE {where} ORDER BY title_search,id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return {
                "available": True,
                "total": total,
                "offset": offset,
                "limit": limit,
                "items": self._with_meta(rows, "movie"),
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
            rows = connection.execute(
                "SELECT id,title,year,country,language,genre,quality,logo,url,source"
                + self._header_column(connection)
                + f"FROM items WHERE {where} ORDER BY title_search,id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return {
                "available": True,
                "total": total,
                "offset": offset,
                "limit": limit,
                "items": self._with_meta(rows, "recording"),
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
    ) -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {"available": False, "total": 0, "items": []}
        try:
            where, params = self._where(
                query=query,
                country=country,
                genre=genre,
                hidden=self._hidden_genres(connection, "series"),
                section_genres=self._section_genres(connection, "series", section),
            )
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM series WHERE {where}", params
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"SELECT id,title,year,country,language,genre,logo,episode_count,season_count "
                f"FROM series WHERE {where} ORDER BY title_search,id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return {
                "available": True,
                "total": total,
                "offset": offset,
                "limit": limit,
                "items": self._with_meta(rows, "series"),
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
            return self._with_meta([row], str(row["kind"]))[0]
        finally:
            connection.close()

    def series_videos(self, series_id: str) -> dict[str, Any] | None:
        """A série com todos os episódios, de todas as temporadas."""
        connection = self._connect()
        if connection is None:
            return None
        try:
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
                "series": self._with_meta([series], "series")[0],
                "items": [self._with_headers(row) for row in rows],
            }
        finally:
            connection.close()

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
        likes = " AND ".join("title_search LIKE ?" for _ in words)
        params = [f"%{word}%" for word in words]
        try:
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

    def episodes(self, series_id: str, *, season: int | None = None) -> dict[str, Any]:
        connection = self._connect()
        if connection is None:
            return {"available": False, "series": None, "seasons": [], "items": []}
        try:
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
            return {
                "available": True,
                "series": self._with_meta([series], "series")[0],
                "season": selected,
                "seasons": seasons,
                "items": [self._with_headers(row) for row in rows],
            }
        finally:
            connection.close()
