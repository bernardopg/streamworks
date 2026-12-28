"""Único módulo que fala com o Kodi (``xbmc*``)."""

import sys
from urllib.parse import urlencode

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from .app import App
from .client import Cache

ADDON_ID = "plugin.video.streamworks"
#: Espera pelo primeiro quadro antes de deixar o player por conta própria.
START_SECONDS = 45.0
_TICK = 0.25
#: Espera pela caixa "Falha na reprodução", que o Kodi abre depois do aviso.
FAILURE_SECONDS = 2.0


class _Watcher(xbmc.Player):
    """Diz se a reprodução pedida abriu, falhou ou foi parada."""

    def __init__(self):
        super().__init__()
        self.restart()

    def restart(self):
        self.outcome = ""
        self._began = False

    def onPlayBackStarted(self):
        # Cancelar a abertura não gera aviso. Um segundo início sem pedido nosso
        # é de outro vídeo, e daqui em diante os avisos são dele.
        if self._began and not self.outcome:
            self.outcome = "replaced"
        self._began = True

    def onAVStarted(self):
        self.outcome = "started"

    def onPlayBackError(self):
        self.outcome = "failed"

    def onPlayBackEnded(self):
        self.onPlayBackStopped()

    def onPlayBackStopped(self):
        # Parada antes do nosso início é do vídeo que estava tocando.
        if self._began and not self.outcome:
            self.outcome = "stopped"


class KodiUi:
    def __init__(self, base, handle):
        self._base = base
        self._handle = handle
        self._addon = xbmcaddon.Addon(ADDON_ID)
        self._monitor = xbmc.Monitor()
        self._watcher = None

    # --- Configuração, textos e diálogos ---------------------------------------

    def text(self, number):
        return self._addon.getLocalizedString(number)

    def setting(self, name):
        return self._addon.getSetting(name)

    def save_setting(self, name, value):
        self._addon.setSetting(name, value)

    def open_settings(self):
        self._addon.openSettings()

    def log(self, message):
        """``message`` traz só ação e categoria da falha; nunca URL nem token."""
        xbmc.log("[%s] %s" % (ADDON_ID, message), xbmc.LOGWARNING)

    def confirm(self, title, message):
        return xbmcgui.Dialog().yesno(title, message)

    def alert(self, message):
        xbmcgui.Dialog().ok("StreamWorks", message)

    def notify(self, message):
        xbmcgui.Dialog().notification(
            "StreamWorks", message, xbmcgui.NOTIFICATION_INFO, 6000
        )

    def keyboard(self, title):
        return xbmcgui.Dialog().input(title)

    def cancelled(self):
        return self._monitor.abortRequested()

    # --- Listas ----------------------------------------------------------------

    def add(self, label, params, folder=False, playable=False, art=None, info=None):
        item = xbmcgui.ListItem(label, offscreen=True)
        images = {name: url for name, url in (art or {}).items() if url}
        if "poster" in images:
            images["thumb"] = images["icon"] = images["poster"]
        item.setArt(images)
        if playable:
            item.setProperty("IsPlayable", "true")
        if info:
            self._describe(item, info)
        url = "%s?%s" % (self._base, urlencode(params))
        xbmcplugin.addDirectoryItem(self._handle, url, item, folder)

    @staticmethod
    def _describe(item, info):
        tag = item.getVideoInfoTag()
        tag.setMediaType(info.get("type", "video"))
        for name, setter in (
            ("title", tag.setTitle),
            ("plot", tag.setPlot),
            ("year", tag.setYear),
            ("genres", tag.setGenres),
            ("rating", tag.setRating),
            ("show", tag.setTvShowTitle),
            ("season", tag.setSeason),
            ("episode", tag.setEpisode),
        ):
            if info.get(name):
                setter(info[name])
        if info.get("minutes"):
            tag.setDuration(info["minutes"] * 60)

    def finish(self, ok=True, content="", cache=True):
        if self._handle < 0:
            return
        if content:
            xbmcplugin.setContent(self._handle, content)
        # Sem método declarado o Kodi reordena por data e perde a ordem do servidor.
        xbmcplugin.addSortMethod(self._handle, xbmcplugin.SORT_METHOD_UNSORTED)
        xbmcplugin.endOfDirectory(self._handle, succeeded=ok, cacheToDisc=cache)

    # --- Reprodução --------------------------------------------------------------

    def adaptive(self):
        return xbmc.getCondVisibility("System.AddonIsEnabled(inputstream.adaptive)")

    @staticmethod
    def _item(stream):
        item = xbmcgui.ListItem(stream.title, path=stream.path, offscreen=True)
        if stream.mime:
            # Sem isto o Kodi faz um HEAD na fonte antes de abrir.
            item.setMimeType(stream.mime)
            item.setContentLookup(False)
        if stream.title:
            item.getVideoInfoTag().setTitle(stream.title)
        for name, value in stream.properties.items():
            item.setProperty(name, value)
        return item

    def resolve(self, stream):
        item = self._item(stream) if stream else xbmcgui.ListItem(offscreen=True)
        xbmcplugin.setResolvedUrl(self._handle, stream is not None, item)

    def play(self, stream, resolved):
        """Entrega a fonte ao Kodi e espera ``started``, ``failed`` ou desistência.

        O ``setResolvedUrl`` só vale uma vez por pedido: da segunda fonte em
        diante quem abre é o ``Player``.
        """
        if self._watcher is None:
            self._watcher = _Watcher()
        self._watcher.restart()
        if resolved:
            self._watcher.play(stream.path, self._item(stream))
        else:
            self.resolve(stream)
        waited = 0.0
        while not self._watcher.outcome and waited < START_SECONDS:
            if self._monitor.waitForAbort(_TICK):
                return "stopped"
            waited += _TICK
        if self._watcher.outcome == "stopped" and self._failure_dialog():
            return "failed"
        return self._watcher.outcome or "timeout"

    def _failure_dialog(self):
        """A parada antes da imagem foi falha? Se foi, fecha a caixa do Kodi.

        O Kodi 21 avisa ``onPlayBackStopped`` tanto quando a fonte não abre
        quanto quando a pessoa desiste. Só na falha ele abre a caixa modal, e
        ela precisa sair da frente para a próxima fonte tocar.
        """
        waited = 0.0
        while waited < FAILURE_SECONDS:
            if xbmc.getCondVisibility("Window.IsActive(okdialog)"):
                xbmc.executebuiltin("Dialog.Close(okdialog)", True)
                return True
            if self._monitor.waitForAbort(_TICK):
                return False
            waited += _TICK
        return False


def run(argv=None):
    base, handle, query = (argv or sys.argv)[:3]
    folder = xbmcvfs.translatePath("special://profile/addon_data/%s/cache" % ADDON_ID)
    App(KodiUi(base, int(handle)), Cache(folder)).run(query)
