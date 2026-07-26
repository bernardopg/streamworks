package com.streamworks.android

import com.streamworks.android.data.ControlRoomEndpoint
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * M2-ENDPOINT: a URL do Control Room passou a ser configurável em runtime.
 * Uma URL inválida jamais pode ser gravada, e `http://` nunca entra por
 * acidente — o teste prende essas duas garantias.
 */
class ControlRoomEndpointTest {

    private fun ok(raw: String, cleartext: Boolean = false): String =
        ControlRoomEndpoint.normalize(raw, allowCleartext = cleartext).getOrThrow()

    private fun reason(raw: String, cleartext: Boolean = false): String =
        ControlRoomEndpoint.normalize(raw, allowCleartext = cleartext)
            .exceptionOrNull()
            ?.message
            .orEmpty()

    @Test
    fun `normaliza removendo barra final e espaco`() {
        assertEquals("https://hub.example", ok("  https://hub.example/  "))
        assertEquals("https://hub.example:8443", ok("https://hub.example:8443/"))
        assertEquals("https://hub.example/sw", ok("https://hub.example/sw/"))
    }

    @Test
    fun `http exige politica explicita de rede local`() {
        assertTrue(reason("http://192.168.0.10:8000").contains("rede local"))
        assertEquals(
            "http://192.168.0.10:8000",
            ok("http://192.168.0.10:8000", cleartext = true),
        )
    }

    @Test
    fun `recusa credencial embutida na url`() {
        // Credencial em URL vaza em log, backup e diagnóstico.
        assertTrue(reason("https://user:senha@hub.example").contains("credencial"))
    }

    @Test
    fun `recusa esquema nao http e url malformada`() {
        assertTrue(reason("ftp://hub.example").contains("http"))
        assertTrue(reason("hub.example").contains("http"))
        assertTrue(reason("").contains("vazia"))
        assertTrue(reason("https://").isNotEmpty())
    }

    @Test
    fun `recusa query e fragmento`() {
        assertTrue(reason("https://hub.example/?token=x").contains("endereço base"))
        assertTrue(reason("https://hub.example/#frag").contains("endereço base"))
    }
}
