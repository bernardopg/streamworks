"""Stubs de ``xbmc*`` com o que o addon do Kodi usa.

A ordem dos avisos do player foi observada num Kodi 21.2: fonte que não abre
gera ``onPlayBackStarted`` e ``onPlayBackStopped`` (nunca ``onPlayBackError``)
e depois a caixa modal de falha; cancelar a abertura não gera aviso nenhum.
"""

import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "integrations/kodi/plugin.video.streamworks"


class State:
    """Tudo o que o addon fez com o Kodi numa execução."""

    def __init__(self, profile="", settings=None):
        self.profile = profile
        self.settings = dict(settings or {})
        self.items = []
        self.finished = []
        self.resolved = []
        self.played = []
        self.log = []
        self.alerts = []
        self.notices = []
        self.questions = []
        self.builtins = []
        self.settings_opened = 0
        self.content = ""
        self.answer_yes = True
        self.typed = ""
        self.adaptive = True
        self.abort = False
        self.dialog_open = False
        #: Desfecho de cada abertura: ``ok``, ``broken``, ``error``, ``user``
        #: (parada sem caixa), ``ended``, ``other`` ou ``silent``.
        self.outcomes = []
        self.players = []
        self.waits = 0
        #: Chamado a cada ``waitForAbort``.
        self.on_wait = lambda: None

    def open(self, path):
        self.played.append(path)
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        for player in self.players:
            if outcome == "silent":
                continue
            player.onPlayBackStarted()
            if outcome == "ok":
                player.onAVStarted()
            elif outcome == "error":
                player.onPlayBackError()
            elif outcome == "ended":
                player.onPlayBackEnded()
            elif outcome == "other":
                player.onPlayBackStarted()
            else:
                player.onPlayBackStopped()
        self.dialog_open = outcome == "broken"


state = State()


class Player:
    def __init__(self):
        state.players.append(self)

    def play(self, path, item):
        assert item.path == path
        state.open(path)


class Monitor:
    def abortRequested(self):
        return state.abort

    def waitForAbort(self, _seconds):
        state.waits += 1
        state.on_wait()
        return state.abort


def _condition(text):
    if text == "Window.IsActive(okdialog)":
        return state.dialog_open
    assert text == "System.AddonIsEnabled(inputstream.adaptive)"
    return state.adaptive


def _builtin(command, _wait=False):
    state.builtins.append(command)
    if command == "Dialog.Close(okdialog)":
        state.dialog_open = False


class Addon:
    def __init__(self, addon_id):
        assert addon_id == ADDON.name

    def getSetting(self, name):
        return state.settings.get(name, "")

    def setSetting(self, name, value):
        state.settings[name] = value

    def getLocalizedString(self, number):
        return strings("pt_br")[number]

    def openSettings(self):
        state.settings_opened += 1


def strings(language):
    """``{id: texto}`` de um ``strings.po`` do addon."""
    path = ADDON / f"resources/language/resource.language.{language}/strings.po"
    found, number, source = {}, 0, ""
    for line in path.read_text(encoding="utf-8").splitlines():
        kind, _, value = line.partition(" ")
        if kind == "msgctxt":
            number = int(value.strip('"#'))
        elif kind == "msgid":
            source = value[1:-1].replace('\\"', '"')
        elif kind == "msgstr" and number:
            assert number not in found
            found[number] = value[1:-1].replace('\\"', '"') or source
    return found


class Tag:
    def __init__(self):
        self.values = {}

    def __getattr__(self, name):
        assert name in {
            "setMediaType",
            "setTitle",
            "setPlot",
            "setYear",
            "setGenres",
            "setRating",
            "setTvShowTitle",
            "setSeason",
            "setEpisode",
            "setDuration",
        }
        return lambda value: self.values.__setitem__(name[3:], value)


class ListItem:
    def __init__(self, label="", path="", offscreen=False):
        assert offscreen
        self.label, self.path = label, path
        self.art, self.properties, self.tag = {}, {}, Tag()
        self.mime, self.lookup = "", True

    def setArt(self, art):
        self.art = art

    def setProperty(self, name, value):
        self.properties[name] = value

    def setMimeType(self, mime):
        self.mime = mime

    def setContentLookup(self, enabled):
        self.lookup = enabled

    def getVideoInfoTag(self):
        return self.tag


class Dialog:
    def yesno(self, title, message):
        state.questions.append((title, message))
        return state.answer_yes

    def ok(self, _title, message):
        state.alerts.append(message)

    def notification(self, _title, message, _icon, _time):
        state.notices.append(message)

    def input(self, _title):
        return state.typed


def _add(handle, url, item, folder):
    state.items.append((url, item, folder))


def _finish(handle, succeeded, cacheToDisc):
    state.finished.append((succeeded, cacheToDisc))


def _resolve(handle, succeeded, item):
    state.resolved.append((succeeded, item))
    if succeeded:
        state.open(item.path)


def install():
    """Registra os módulos e devolve ``resources.lib`` pronto para importar."""
    contents = {
        "xbmc": {
            "Player": Player,
            "Monitor": Monitor,
            "LOGWARNING": 2,
            "log": lambda message, _level: state.log.append(message),
            "getCondVisibility": _condition,
            "executebuiltin": _builtin,
        },
        "xbmcaddon": {"Addon": Addon},
        "xbmcgui": {
            "Dialog": Dialog,
            "ListItem": ListItem,
            "NOTIFICATION_INFO": "info",
        },
        "xbmcplugin": {
            "SORT_METHOD_UNSORTED": 0,
            "addDirectoryItem": _add,
            "addSortMethod": lambda _handle, _method: None,
            "endOfDirectory": _finish,
            "setContent": lambda _handle, content: setattr(state, "content", content),
            "setResolvedUrl": _resolve,
        },
        "xbmcvfs": {
            "translatePath": lambda path: path.replace(
                "special://profile", str(state.profile)
            )
        },
    }
    for name, values in contents.items():
        module = ModuleType(name)
        module.__dict__.update(values)
        sys.modules[name] = module
    if str(ADDON) not in sys.path:
        sys.path.append(str(ADDON))


def reset(profile, settings):
    global state
    state = State(profile, settings)
    return state
