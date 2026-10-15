package com.streamworks.android.player

import android.net.Uri
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.TransferListener

/**
 * Reabre pela URL pedida o que o Media3 tentaria recarregar pela URL de destino
 * de um redirect.
 *
 * Painéis Xtream redirecionam o `.m3u8` para um endereço com token que morre
 * assim que outra sessão da mesma conta abre (medido em 2026-10-15: `404` em
 * ~6 s com a credencial compartilhada). O Media3 recarrega a playlist de mídia
 * pelo destino do redirect; aqui a recarga volta à URL original, que emite um
 * token novo. Os segmentos continuam resolvidos contra o destino, como o
 * `/hls-proxy` do Hub já faz.
 */
@UnstableApi
internal class OriginalUriDataSource(
    private val upstream: DataSource,
    private val origins: MutableMap<Uri, Uri>,
) : DataSource by upstream {

    override fun open(dataSpec: DataSpec): Long {
        val requested = origins[dataSpec.uri] ?: dataSpec.uri
        val length = upstream.open(if (requested == dataSpec.uri) dataSpec else dataSpec.withUri(requested))
        upstream.uri?.takeIf { it != requested }?.let { origins[it] = requested }
        return length
    }

    override fun addTransferListener(transferListener: TransferListener) = upstream.addTransferListener(transferListener)

    class Factory(private val upstream: DataSource.Factory) : DataSource.Factory {
        // Um mapa por mídia: redirects de um canal não vazam para o próximo.
        private val origins = java.util.concurrent.ConcurrentHashMap<Uri, Uri>()
        override fun createDataSource(): DataSource = OriginalUriDataSource(upstream.createDataSource(), origins)
    }
}
