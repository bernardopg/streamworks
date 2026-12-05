package com.streamworks.android

import android.os.Build
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.tls.HandshakeCertificates
import okhttp3.tls.HeldCertificate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

/**
 * ATV-10, no aparelho: o `network_security_config` só vale no runtime do
 * Android, então a JVM não prova nada disto.
 *
 * - As raízes do sistema continuam todas aceitas; as ISRG X1 e X2 só somam.
 * - Uma CA qualquer (aqui, uma CA local de teste) continua recusada.
 * - Opcional: um servidor Let's Encrypt real responde pelo cliente padrão.
 *   A URL vem do argumento `tlsProbeUrl`, nunca do código (o repositório é
 *   público e o servidor é privado); sem ele o teste é pulado.
 */
@RunWith(AndroidJUnit4::class)
class TrustAnchorsTest {
    private val x1 = "96BCEC06264976F37460779ACF28C5A7CFE8A3C0AAE11A8FFCEE05C0BDDF08C6"
    private val x2 = "69729B8E15A86EFC177A57AFB7171DFC64ADD28C2FCA8CF1507E34453CCB1470"

    private fun sha256(cert: X509Certificate): String =
        MessageDigest.getInstance("SHA-256").digest(cert.encoded).joinToString("") { "%02X".format(it) }

    /** O mesmo `TrustManager` que o OkHttp usa por padrão no app. */
    private fun appTrustManager(): X509TrustManager {
        val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        factory.init(null as KeyStore?)
        return factory.trustManagers.filterIsInstance<X509TrustManager>().single()
    }

    private fun systemRoots(): List<X509Certificate> {
        val store = KeyStore.getInstance("AndroidCAStore").apply { load(null) }
        return store.aliases().toList()
            .filter { it.startsWith("system:") }
            .map { store.getCertificate(it) as X509Certificate }
    }

    @Test
    fun systemRootsStayAndIsrgRootsAreAdded() {
        val accepted = appTrustManager().acceptedIssuers.map(::sha256).toSet()
        assertTrue("ISRG Root X1 ausente", x1 in accepted)
        assertTrue("ISRG Root X2 ausente", x2 in accepted)
        val system = systemRoots()
        assertTrue("aparelho sem raízes de sistema?", system.size > 50)
        val missing = system.filter { sha256(it) !in accepted }
        assertEquals("raízes do sistema que o app deixou de aceitar: ${missing.map { it.subjectX500Principal.name }}", 0, missing.size)
    }

    @Test
    fun android7SystemStoreLacksX2SoTheEmbeddedRootIsWhatCounts() {
        // Prova de que a âncora embarcada é necessária: no 7.x o sistema não
        // tem a X2 (e o 7.0/7.1.0 também não têm a X1).
        assumeTrue(Build.VERSION.SDK_INT <= Build.VERSION_CODES.N_MR1)
        val system = systemRoots().map(::sha256).toSet()
        assertFalse(x2 in system)
        if (Build.VERSION.SDK_INT == Build.VERSION_CODES.N) assertFalse(x1 in system)
    }

    @Test
    fun unknownCaIsStillRejected() {
        val localCa = HeldCertificate.Builder().certificateAuthority(0).commonName("CA local de teste").build()
        val leaf = HeldCertificate.Builder().signedBy(localCa).addSubjectAlternativeName("localhost").build()
        val server = MockWebServer()
        server.useHttps(HandshakeCertificates.Builder().heldCertificate(leaf, localCa.certificate).build().sslSocketFactory())
        server.enqueue(MockResponse.Builder().body("ok").build())
        server.enqueue(MockResponse.Builder().body("ok").build())
        server.start()
        try {
            val url = server.url("/").newBuilder().host("localhost").build()
            // Cliente padrão do app: a CA local não está nas âncoras.
            try {
                OkHttpClient().newCall(Request.Builder().url(url).build()).execute().close()
                fail("CA desconhecida foi aceita")
            } catch (expected: SSLHandshakeException) {
                // esperado
            }
            // Controle: confiando explicitamente na CA local, o mesmo servidor responde.
            val trusting = HandshakeCertificates.Builder().addTrustedCertificate(localCa.certificate).build()
            val client = OkHttpClient.Builder()
                .sslSocketFactory(trusting.sslSocketFactory(), trusting.trustManager)
                .build()
            client.newCall(Request.Builder().url(url).build()).execute().use { assertEquals(200, it.code) }
        } finally {
            server.close()
        }
    }

    @Test
    fun letsEncryptServerHandshakesWithTheDefaultClient() {
        val url = InstrumentationRegistry.getArguments().getString("tlsProbeUrl")
        assumeTrue("sem tlsProbeUrl", !url.isNullOrBlank())
        val client = OkHttpClient.Builder().callTimeout(30, TimeUnit.SECONDS).build()
        // Qualquer código HTTP prova o handshake; falha de certificado lança exceção.
        client.newCall(Request.Builder().url(url!!).build()).execute().use { response ->
            assertTrue("sem TLS?", response.handshake != null)
        }
    }
}
