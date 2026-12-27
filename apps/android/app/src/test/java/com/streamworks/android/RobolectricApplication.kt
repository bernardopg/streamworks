package com.streamworks.android

import android.app.Application
import com.streamworks.android.data.ControlRoomEndpoint
import java.io.InputStream
import java.io.OutputStream
import java.security.Key
import java.security.KeyStoreSpi
import java.security.Provider
import java.security.SecureRandom
import java.security.Security
import java.security.cert.Certificate
import java.security.spec.AlgorithmParameterSpec
import java.util.Collections
import java.util.Date
import java.util.Enumeration
import javax.crypto.KeyGenerator
import javax.crypto.KeyGeneratorSpi
import javax.crypto.SecretKey

/**
 * Aplicação dos testes com Robolectric, que não traz o `AndroidKeyStore`. O app
 * guarda o token do servidor e os addons com uma chave dele, então os testes
 * registram um cofre em memória: a cifra é a de verdade, só a chave não vem do
 * hardware.
 */
class RobolectricApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        MemoryKeyStore.keys.clear()
        if (Security.getProvider(NAME) == null) Security.addProvider(MemoryKeyStoreProvider())
        // O build pode trazer o endereço de um servidor real como semente
        // (`-PstreamworksCatalogUrl`). Teste começa sem servidor nenhum.
        ControlRoomEndpoint(this).clear()
    }
}

private const val NAME = "AndroidKeyStore"

@Suppress("DEPRECATION") // O construtor com versão em texto não existe na API 24.
private class MemoryKeyStoreProvider : Provider(NAME, 1.0, "Cofre em memória para testes") {
    init {
        put("KeyStore.$NAME", MemoryKeyStore::class.java.name)
        put("KeyGenerator.AES", MemoryKeyGenerator::class.java.name)
    }
}

/** Gera a chave AES e a guarda com o apelido pedido, como faz o Keystore. */
class MemoryKeyGenerator : KeyGeneratorSpi() {
    private var alias = ""

    override fun engineInit(random: SecureRandom?) = Unit
    override fun engineInit(size: Int, random: SecureRandom?) = Unit
    override fun engineInit(spec: AlgorithmParameterSpec, random: SecureRandom?) {
        alias = (spec as android.security.keystore.KeyGenParameterSpec).keystoreAlias
    }

    override fun engineGenerateKey(): SecretKey =
        KeyGenerator.getInstance("AES", "SunJCE").apply { init(256) }.generateKey()
            .also { MemoryKeyStore.keys[alias] = it }
}

class MemoryKeyStore : KeyStoreSpi() {
    override fun engineGetKey(alias: String, password: CharArray?): Key? = keys[alias]
    override fun engineContainsAlias(alias: String) = alias in keys
    override fun engineIsKeyEntry(alias: String) = alias in keys
    override fun engineDeleteEntry(alias: String) { keys.remove(alias) }
    override fun engineSetKeyEntry(alias: String, key: Key, password: CharArray?, chain: Array<out Certificate>?) { keys[alias] = key }
    override fun engineSetKeyEntry(alias: String, key: ByteArray?, chain: Array<out Certificate>?) = Unit
    override fun engineSize() = keys.size
    override fun engineAliases(): Enumeration<String> = Collections.enumeration(keys.keys)
    override fun engineLoad(stream: InputStream?, password: CharArray?) = Unit
    override fun engineStore(stream: OutputStream?, password: CharArray?) = Unit
    override fun engineGetCreationDate(alias: String): Date? = if (alias in keys) Date(0) else null
    override fun engineGetCertificate(alias: String?): Certificate? = null
    override fun engineGetCertificateChain(alias: String?): Array<Certificate>? = null
    override fun engineSetCertificateEntry(alias: String?, cert: Certificate?) = Unit
    override fun engineIsCertificateEntry(alias: String?) = false
    override fun engineGetCertificateAlias(cert: Certificate?): String? = null

    companion object {
        val keys: MutableMap<String, Key> = Collections.synchronizedMap(linkedMapOf())
    }
}
