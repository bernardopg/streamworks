package com.streamworks.android

import android.net.Uri
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.TransferListener
import com.streamworks.android.player.OriginalUriDataSource
import org.junit.Assert.assertEquals
import org.junit.Test

class OriginalUriDataSourceTest {
    /** Origem que redireciona cada pedido do .m3u8 para um token novo. */
    private class Redirecting : DataSource {
        val opened = mutableListOf<Uri>()
        private var current: Uri? = null
        override fun open(dataSpec: DataSpec): Long {
            opened += dataSpec.uri
            current = if (dataSpec.uri.path!!.endsWith(".m3u8")) Uri.parse("http://edge/auth/1.m3u8?token=${opened.size}") else dataSpec.uri
            return 0
        }
        override fun getUri(): Uri? = current
        override fun close() {}
        override fun read(buffer: ByteArray, offset: Int, length: Int) = -1
        override fun addTransferListener(transferListener: TransferListener) {}
    }

    @Test
    fun playlistReloadUsesOriginalUrlButSegmentsKeepRedirectHost() {
        val upstream = Redirecting()
        val factory = OriginalUriDataSource.Factory { upstream }
        val original = Uri.parse("http://panel/u/p/1.m3u8")
        val first = factory.createDataSource()
        first.open(DataSpec(original))
        val tokenUrl = first.uri!!
        // Media3 recarrega pelo destino do redirect; deve voltar à URL original.
        val reload = factory.createDataSource()
        reload.open(DataSpec(tokenUrl))
        assertEquals(listOf(original, original), upstream.opened)
        assertEquals("token=2", reload.uri!!.query)
        val segment = Uri.parse("http://edge/hls/1_100.ts")
        factory.createDataSource().open(DataSpec(segment))
        assertEquals(segment, upstream.opened.last())
    }
}
