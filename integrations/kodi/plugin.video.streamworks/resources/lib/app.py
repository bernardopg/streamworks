"""Rotas do addon: o que cada pasta mostra e o que cada item toca.

Não importa ``xbmc*``. Tudo o que é do Kodi entra por ``ui``
(:class:`resources.lib.kodi.KodiUi`), e os testes usam a mesma porta.

As URLs das listas levam só ação, chave e página. O Kodi as grava no log e no
banco dele, então nelas não entram token, endereço do servidor nem de stream.
"""

import time
from urllib.parse import parse_qsl, quote

from . import models, playback
from .client import ApiError, Client, normalize_server

PAGE = 60
#: O servidor aceita 500 chaves e 200 ids por pedido; o gargalo aqui é o
#: tamanho da linha do pedido (64 KB no servidor HTTP do Python).
LOOKUP_CHUNK = 100
GUIDE_CHUNK = 180

#: Texto visível -> id em ``strings.po``.
TEXT = {
    "live": 30001,
    "cinema": 30002,
    "favorites": 30003,
    "search": 30004,
    "settings": 30005,
    "movies": 30006,
    "series": 30007,
    "movies_by_genre": 30008,
    "series_by_genre": 30009,
    "channels": 30010,
    "season": 30011,
    "next_page": 30012,
    "now": 30013,
    "next": 30014,
    "empty": 30020,
    "cinema_unavailable": 30021,
    "no_source": 30022,
    "insecure_title": 30023,
    "insecure_body": 30024,
    "insecure_refused": 30025,
    "test_ok": 30026,
    "test_empty": 30027,
    "test_favorites_ok": 30028,
    "test_favorites_denied": 30029,
    "error_not_configured": 30040,
    "error_bad_address": 30041,
    "error_bad_token": 30042,
    "error_unauthorized": 30043,
    "error_forbidden": 30044,
    "error_not_found": 30045,
    "error_rate_limited": 30046,
    "error_server": 30047,
    "error_redirect": 30048,
    "error_tls": 30049,
    "error_timeout": 30050,
    "error_offline": 30051,
    "error_too_large": 30052,
    "error_invalid": 30053,
}
#: Falhas que só passam quando a pessoa muda algo: pedem diálogo, não aviso.
_NEEDS_ACTION = {
    "not_configured",
    "bad_address",
    "bad_token",
    "unauthorized",
    "forbidden",
    "not_found",
    "redirect",
    "tls",
}


class Refused(Exception):
    """O usuário não aceitou falar com um servidor sem HTTPS."""


def _hour(stamp):
    return time.strftime("%H:%M", time.localtime(stamp))


def _chunks(items, size):
    return [items[start : start + size] for start in range(0, len(items), size)]


class App:
    def __init__(self, ui, cache=None, client_factory=Client):
        self.ui = ui
        self._cache = cache
        self._client_factory = client_factory
        self._client = None

    # --- Entrada -------------------------------------------------------------

    def run(self, query):
        """Executa a ação de ``query`` e sempre devolve uma resposta ao Kodi."""
        params = dict(parse_qsl(query.lstrip("?")))
        action = params.pop("action", "root")
        handler = getattr(self, "do_" + action, None) or self.do_root
        plays = action.startswith("play_")
        try:
            handler(**self._arguments(handler, params))
        except Refused:
            self._abort(plays)
            self.ui.notify(self._t("insecure_refused"))
        except ApiError as error:
            self._abort(plays)
            self._report(action, error.kind)

    @staticmethod
    def _arguments(handler, params):
        """Só os parâmetros que a rota conhece: a URL pode vir de fora."""
        code = handler.__func__.__code__
        return {
            k: v
            for k, v in params.items()
            if k in code.co_varnames[1 : code.co_argcount]
        }

    def _abort(self, plays):
        if plays:
            self.ui.resolve(None)
        else:
            self.ui.finish(ok=False)

    def _report(self, action, kind):
        self.ui.log("%s: %s" % (action, kind))
        if kind == "cancelled":
            return
        message = self._t("error_" + kind)
        if kind in _NEEDS_ACTION:
            self.ui.alert(message)
        else:
            self.ui.notify(message)
        if kind == "not_configured":
            self.ui.open_settings()

    def _t(self, name):
        return self.ui.text(TEXT[name])

    def client(self):
        """Cliente configurado; sem HTTPS, só depois de confirmar o endereço."""
        if self._client is None:
            server = normalize_server(self.ui.setting("server"))
            if (
                server.startswith("http://")
                and self.ui.setting("insecure_confirmed") != server
            ):
                if not self.ui.confirm(
                    self._t("insecure_title"), self._t("insecure_body")
                ):
                    raise Refused
                self.ui.save_setting("insecure_confirmed", server)
            self._client = self._client_factory(
                server,
                self.ui.setting("token"),
                cache=self._cache,
                cancelled=self.ui.cancelled,
            )
        return self._client

    # --- Montagem das listas ---------------------------------------------------

    def _folder(self, label, action, art=None, **params):
        self.ui.add(label, {"action": action, **params}, folder=True, art=art)

    def _finish(self, items, content="", cache=True):
        if not items:
            self.ui.notify(self._t("empty"))
        self.ui.finish(content=content, cache=cache)

    def _next_page(self, total, offset, action, **params):
        if offset + PAGE < total:
            label = "%s (%d/%d)" % (
                self._t("next_page"),
                offset // PAGE + 2,
                (total + PAGE - 1) // PAGE,
            )
            self._folder(label, action, offset=str(offset + PAGE), **params)

    @staticmethod
    def _offset(raw):
        return min(int(raw), 10_000_000) if raw.isascii() and raw.isdigit() else 0

    def do_root(self):
        for name in ("live", "cinema", "favorites", "search"):
            self._folder(self._t(name), name)
        self.ui.add(self._t("settings"), {"action": "settings"})
        self.ui.finish()

    def do_settings(self):
        self.ui.open_settings()

    # --- Ao vivo ---------------------------------------------------------------

    def do_live(self):
        tabs = self.client().get("/api/categories", shape=models.category_list)
        for tab in tabs:
            label = "%s (%d)" % (tab["title"], tab["count"])
            self._folder(label, "channels", category=tab["slug"])
        self._finish(tabs)

    def do_channels(self, category="", q="", offset="0"):
        start = self._offset(offset)
        scope = {"category": category} if category else {"q": q}
        page = self.client().get(
            "/api/channel-groups",
            {**scope, "limit": PAGE, "offset": start, "compact": 1},
            shape=models.channel_page,
        )
        self._add_channels(page["items"])
        # A vitrine "destaque" ignora ``offset`` e devolve sempre a mesma página.
        if category != "destaque":
            self._next_page(page["total"], start, "channels", **scope)
        self._finish(page["items"], "videos", cache=False)

    def _add_channels(self, channels):
        guide = self._guide(channels)
        for channel in channels:
            shows = next((guide[i] for i in channel["guide_ids"] if i in guide), {})
            label, lines = channel["name"], []
            if "now" in shows:
                label = "%s · %s" % (label, shows["now"]["title"])
            for slot in ("now", "next"):
                if slot in shows:
                    show = shows[slot]
                    lines.append(
                        "%s: %s–%s %s"
                        % (
                            self._t(slot),
                            _hour(show["start"]),
                            _hour(show["stop"]),
                            show["title"],
                        )
                    )
            self.ui.add(
                label,
                {
                    "action": "play_channel",
                    "key": channel["key"],
                },
                playable=True,
                art={"poster": channel["logo"]},
                info={"title": channel["name"], "plot": "\n".join(lines)},
            )

    def _guide(self, channels):
        """Guia dos canais da página; sem ele a lista sai do mesmo jeito."""
        ids = list(dict.fromkeys(i for c in channels for i in c["guide_ids"]))
        guide = {}
        try:
            for chunk in _chunks(ids, GUIDE_CHUNK):
                guide.update(
                    self.client().get(
                        "/api/guide", {"ids": ",".join(chunk)}, shape=models.guide_now
                    )
                )
        except ApiError as error:
            self.ui.log("guide: %s" % error.kind)
        return guide

    # --- Cinema ----------------------------------------------------------------

    def do_cinema(self):
        summary = self.client().get("/api/vod/summary", {"view": "titles"})
        if summary.get("available") is False:
            self.ui.notify(self._t("cinema_unavailable"))
            self.ui.finish(ok=False)
            return
        self._folder(self._t("movies"), "movies")
        self._folder(self._t("series"), "series")
        for kind in ("movies", "series"):
            if models.genre_list(summary, kind):
                self._folder(self._t(kind + "_by_genre"), "genres", kind=kind)
        self.ui.finish()

    def do_genres(self, kind="movies"):
        kind = "series" if kind == "series" else "movies"
        summary = self.client().get("/api/vod/summary", {"view": "titles"})
        genres = models.genre_list(summary, kind)
        for genre in genres:
            label = "%s (%d)" % (genre["value"], genre["count"])
            self._folder(label, kind, genre=genre["value"])
        self._finish(genres)

    def _titles(self, kind, scope, start, limit=PAGE):
        return self.client().get(
            "/api/vod/" + kind,
            {**scope, "view": "titles", "limit": limit, "offset": start},
            shape=models.title_page,
        )

    def _title_page(self, kind, genre, q, offset):
        start = self._offset(offset)
        scope = {k: v for k, v in (("genre", genre), ("q", q)) if v}
        page = self._titles(kind, scope, start)
        if not page["available"]:
            self.ui.notify(self._t("cinema_unavailable"))
            self.ui.finish(ok=False)
            return
        for item in page["items"]:
            self._add_title(item, "movie" if kind == "movies" else "series")
        self._next_page(page["total"], start, kind, **scope)
        self._finish(page["items"], "movies" if kind == "movies" else "tvshows")

    def _add_title(self, item, kind):
        label = (
            "%s (%d)" % (item["name"], item["year"]) if item["year"] else item["name"]
        )
        movie = kind == "movie"
        self.ui.add(
            label,
            {"action": "play_item" if movie else "seasons", "id": item["id"]},
            folder=not movie,
            playable=movie,
            art={"poster": item["poster"], "fanart": item["fanart"]},
            info={
                **item,
                "title": item["name"],
                "type": "movie" if movie else "tvshow",
            },
        )

    def do_movies(self, genre="", q="", offset="0"):
        self._title_page("movies", genre, q, offset)

    def do_series(self, genre="", q="", offset="0"):
        self._title_page("series", genre, q, offset)

    def _episodes(self, series_id, season=None):
        params = {"view": "titles"}
        if season is not None:
            params["season"] = season
        path = "/api/vod/series/%s/episodes" % quote(series_id, safe="")
        try:
            return self.client().get(path, params, shape=models.episode_page)
        except ApiError as error:
            # 404 aqui é "título saiu do catálogo", não "servidor errado".
            if error.kind != "not_found":
                raise
            return models.episode_page({})

    def do_seasons(self, id=""):
        page = self._episodes(id)
        if len(page["seasons"]) < 2:
            self._add_episodes(page)
            return
        series = page["series"]
        art = {"poster": series["poster"], "fanart": series["fanart"]}
        for row in page["seasons"]:
            label = "%s %d (%d)" % (self._t("season"), row["season"], row["count"])
            self._folder(label, "episodes", art, id=id, season=str(row["season"]))
        self.ui.finish(content="seasons")

    def do_episodes(self, id="", season="1"):
        self._add_episodes(self._episodes(id, self._offset(season)))

    def _add_episodes(self, page):
        series = page["series"]
        for item in page["items"]:
            self.ui.add(
                "%dx%02d · %s" % (item["season"], item["episode"], item["name"]),
                {"action": "play_item", "id": item["id"]},
                playable=True,
                art={"poster": series["poster"], "fanart": series["fanart"]},
                info={
                    "title": item["name"],
                    "type": "episode",
                    "show": series["name"],
                    "season": item["season"],
                    "episode": item["episode"],
                },
            )
        self._finish(page["items"], "episodes")

    # --- Busca -----------------------------------------------------------------

    def do_search(self, q=""):
        query = (q or self.ui.keyboard(self._t("search"))).strip()[:100]
        if not query:
            self.ui.finish(ok=False)
            return
        channels = self.client().get(
            "/api/channel-groups",
            {"q": query, "limit": 1, "offset": 0, "compact": 1},
            shape=models.channel_page,
        )
        found = [("channels", channels["total"])]
        found += [
            (kind, self._titles(kind, {"q": query}, 0, limit=1)["total"])
            for kind in ("movies", "series")
        ]
        found = [(name, total) for name, total in found if total]
        for name, total in found:
            self._folder("%s (%d)" % (self._t(name), total), name, q=query)
        self._finish(found)

    # --- Favoritos ---------------------------------------------------------------

    def do_favorites(self):
        payload = self.client().get("/api/preferences")
        favorites = models.favorite_list(payload)
        channels = self._favorite_channels(favorites)
        self._add_channels(channels)
        for item in favorites:
            if item["kind"] == "channel":
                continue
            self._add_title({"year": 0, "fanart": "", **item}, item["kind"])
        self._finish(favorites, "videos", cache=False)

    def _favorite_channels(self, favorites):
        wanted = [item for item in favorites if item["kind"] == "channel"]
        found = self._lookup([key for item in wanted for key in item["keys"]])
        channels = []
        for item in wanted:
            channel = models.resolve_favorite(item, found) or {
                # Fora do catálogo de hoje: fica visível com a cópia guardada.
                "name": item["name"],
                "logo": item["poster"],
                "guide_ids": [],
            }
            channels.append({**channel, "key": item["id"]})
        return channels

    def _lookup(self, keys):
        found = {}
        for chunk in _chunks(list(dict.fromkeys(keys)), LOOKUP_CHUNK):
            found.update(
                self.client().get(
                    "/api/channel-groups/lookup",
                    {"keys": ",".join(chunk)},
                    shape=models.channel_lookup,
                )
            )
        return found

    # --- Reprodução --------------------------------------------------------------

    def _channel_sources(self, key):
        lookup = self.client().get("/api/channel-groups/lookup", {"keys": key})
        return models.group_sources(lookup, key)

    def do_play_channel(self, key=""):
        sources = self._channel_sources(key)
        if not sources:
            sources = self._favorite_sources(key)
        self._play(sources)

    def _favorite_sources(self, key):
        """Fontes pela regra dos favoritos, quando a chave não acha um card."""
        payload = self.client().get("/api/preferences")
        entry = [item for item in models.favorite_list(payload) if item["id"] == key]
        if not entry:
            return []
        current = models.resolve_favorite(
            entry[0], self._lookup(entry[0].get("keys", []))
        )
        sources = self._channel_sources(current["key"]) if current else []
        return sources or models.favorite_sources(payload, key)

    def do_play_item(self, id=""):
        try:
            payload = self.client().get("/api/vod/sources", {"id": id})
        except ApiError as error:
            if error.kind != "not_found":  # mesmo caso de ``_episodes``
                raise
            payload = {}
        self._play(models.item_sources(payload))

    def _play(self, sources):
        """Abre a primeira fonte que responde; se o player falhar, a próxima."""
        guard = playback.Guard(
            self.client().server, self.ui.setting("allow_local_streams") == "true"
        )
        resolved = False
        for stream in playback.playable(
            sources, guard, self.ui.adaptive(), self.ui.cancelled
        ):
            outcome = self.ui.play(stream, resolved)
            resolved = True
            if outcome != "failed":
                return
            self.ui.log("play: failed")
        if not resolved:
            self.ui.resolve(None)
        self.ui.notify(self._t("no_source"))

    # --- Teste de conexão ----------------------------------------------------------

    def do_test(self):
        tabs = self.client().get("/api/categories", shape=models.category_list)
        # "destaque" informa sempre 24, mesmo com o catálogo vazio.
        total = next((tab["count"] for tab in tabs if tab["slug"] == "todos"), 0)
        lines = [self._t("test_ok") % total if total else self._t("test_empty")]
        try:
            self.client().get("/api/preferences")
            lines.append(self._t("test_favorites_ok"))
        except ApiError as error:
            if error.kind not in ("unauthorized", "forbidden"):
                raise
            # Na rede local o catálogo abre sem token: é aqui que ele se prova.
            lines.append(self._t("test_favorites_denied"))
        self.ui.alert("\n".join(lines))
