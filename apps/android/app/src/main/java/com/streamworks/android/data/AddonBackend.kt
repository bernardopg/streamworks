package com.streamworks.android.data

/**
 * ADD-05: de onde vêm os addons. Com servidor configurado, do servidor
 * ([RemoteHubClient]); em modo standalone, do próprio aparelho
 * ([com.streamworks.android.addons.LocalAddonBackend]). A tela não sabe qual.
 */
interface AddonBackend {
    suspend fun addonCatalogs(): AddonCatalogs
    suspend fun addonCatalog(row: AddonCatalogRow): AddonPage
    suspend fun addonSearch(query: String): AddonSearch
    suspend fun addonMeta(type: String, id: String): AddonMeta?
    /** `audio` (`dub`/`leg`) e `binge` (grupo do episódio anterior) mudam só a ordem. */
    suspend fun addonStreams(type: String, id: String, audio: String = "", binge: String = ""): List<AddonStream>
    suspend fun addonSubtitles(type: String, id: String): List<AddonSubtitle>
    /**
     * Endereços que o player abre para as legendas pedidas: o proxy WebVTT do
     * servidor ou, no aparelho, o arquivo já baixado. Legenda ausente do mapa
     * não toca.
     */
    suspend fun subtitleTracks(originals: List<AddonSubtitle>): Map<String, String>
    suspend fun addonsInstalled(): AddonsInstalled
    suspend fun addonInstall(url: String)
    suspend fun addonConfigure(id: String): String
    suspend fun addonListCreate(name: String, url: String)
    suspend fun addonAccountCreate(name: String, server: String, username: String, password: String)
    suspend fun addonSetEnabled(id: String, enabled: Boolean)
    suspend fun addonRemove(id: String)
}
