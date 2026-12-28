package com.streamworks.android

import com.streamworks.android.data.serverFailureLabel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.w3c.dom.Element
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import javax.net.ssl.SSLHandshakeException
import javax.xml.parsers.DocumentBuilderFactory

/**
 * ATV-10: raízes Let's Encrypt embarcadas para o Android 7.x.
 *
 * Prende as fingerprints publicadas em https://letsencrypt.org/certificates/
 * (um PEM trocado ou corrompido reprova aqui) e garante que as raízes do
 * sistema continuam na lista: as embarcadas só somam.
 */
class NetworkSecurityConfigTest {
    private val res = File("src/main/res")

    private fun cert(name: String): X509Certificate =
        File(res, "raw/$name.pem").inputStream().use {
            CertificateFactory.getInstance("X.509").generateCertificate(it) as X509Certificate
        }

    private fun sha256(cert: X509Certificate): String =
        MessageDigest.getInstance("SHA-256").digest(cert.encoded).joinToString(":") { "%02X".format(it) }

    @Test
    fun embeddedRootsAreTheOfficialIsrgRoots() {
        val x1 = cert("isrg_root_x1")
        assertEquals("CN=ISRG Root X1,O=Internet Security Research Group,C=US", x1.subjectX500Principal.name)
        assertEquals(
            "96:BC:EC:06:26:49:76:F3:74:60:77:9A:CF:28:C5:A7:CF:E8:A3:C0:AA:E1:1A:8F:FC:EE:05:C0:BD:DF:08:C6",
            sha256(x1),
        )
        val x2 = cert("isrg_root_x2")
        assertEquals("CN=ISRG Root X2,O=Internet Security Research Group,C=US", x2.subjectX500Principal.name)
        assertEquals(
            "69:72:9B:8E:15:A8:6E:FC:17:7A:57:AF:B7:17:1D:FC:64:AD:D2:8C:2F:CA:8C:F1:50:7E:34:45:3C:CB:14:70",
            sha256(x2),
        )
        // Raízes autoassinadas, como deve ser uma âncora de confiança.
        x1.verify(x1.publicKey)
        x2.verify(x2.publicKey)
    }

    @Test
    fun baseConfigKeepsSystemRootsAndAddsTheIsrgRoots() {
        val doc = DocumentBuilderFactory.newInstance().newDocumentBuilder()
            .parse(File(res, "xml/network_security_config.xml"))
        val base = doc.getElementsByTagName("base-config").item(0) as Element
        // Fontes M3U HTTP continuam permitidas (decisão anterior, não muda aqui).
        assertEquals("true", base.getAttribute("cleartextTrafficPermitted"))
        val anchors = base.getElementsByTagName("trust-anchors").item(0) as Element
        val sources = (0 until anchors.getElementsByTagName("certificates").length).map {
            (anchors.getElementsByTagName("certificates").item(it) as Element).getAttribute("src")
        }
        assertEquals(listOf("system", "@raw/isrg_root_x1", "@raw/isrg_root_x2"), sources)
        // Certificado instalado pelo usuário não vira âncora do app.
        assertTrue(sources.none { it == "user" })
    }

    @Test
    fun certificateFailuresGetTheirOwnMessage() {
        assertTrue(serverFailureLabel(SSLHandshakeException("x")).startsWith("Não foi possível confirmar a identidade do servidor"))
        assertEquals(
            "O servidor não respondeu. Confira a rede e o endereço e tente de novo.",
            serverFailureLabel(IOException("connect")),
        )
    }
}
