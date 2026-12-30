@file:Suppress("DEPRECATION", "DEPRECATION_OVERRIDE", "removal")
// android.security.crypto marca `EncryptedSharedPreferences`/`MasterKey` como
// deprecated no 1.1.0; a migração para `AuthorizedSharedPreferences` fica para
// uma mudança própria. Até lá, o aviso é suprimido de propósito (comportamento
// do Keystore é coberto por teste instrumentado em CatalogDeviceSmokeTest.kt).

package com.streamworks.android.data

import android.content.Context
import androidx.core.content.edit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Token somente leitura do catálogo, protegido pelo Android Keystore.
 *
 * O valor nunca é exposto como StateFlow, diagnóstico ou configuração de
 * build. Somente [bearerToken] entrega o segredo ao cliente HTTP.
 */
class CatalogCredentialStore(context: Context, private val control: Boolean = false, private val scope: String = "") {
    private val appContext = context.applicationContext
    private val _configured = MutableStateFlow(false)
    private val encryptedPreferences by lazy { preferences() }
    suspend fun refresh() = withContext(Dispatchers.IO) {
        _configured.value = readToken().isNotBlank()
    }
    val configured: StateFlow<Boolean> = _configured.asStateFlow()

    private fun preferences() = EncryptedSharedPreferences.create(
        appContext,
        if (control) "streamworks_control_credentials_v1_" + java.security.MessageDigest.getInstance("SHA-256")
            .digest(scope.toByteArray()).joinToString("") { "%02x".format(it) } else FILE_NAME,
        MasterKey.Builder(appContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    private fun readToken(): String = runCatching {
        encryptedPreferences.getString(KEY_TOKEN, "").orEmpty()
    }.getOrElse { "" }

    internal fun bearerToken(): String = readToken()

    /**
     * O token só se ele for de [server]. Na troca de servidor o token novo é
     * gravado antes do endereço, e um pedido em curso ao servidor anterior não
     * pode levá-lo. Token de versão antiga não diz de quem é: vale como antes.
     */
    internal fun bearerToken(server: String): String = runCatching {
        val all = encryptedPreferences.all
        val owner = all[KEY_SERVER] as? String
        if (owner.isNullOrBlank() || owner == server) all[KEY_TOKEN] as? String else null
    }.getOrNull().orEmpty()

    suspend fun save(raw: String, server: String = ""): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            val token = raw.trim()
            require(token.length in 24..512) { "token deve ter entre 24 e 512 caracteres" }
            require(token.none { it.code < 32 || it.code == 127 }) { "token contém caractere inválido" }
            // apply coordena a gravação no ciclo de vida Android sem bloquear a UI.
            encryptedPreferences.edit { putString(KEY_TOKEN, token); putString(KEY_SERVER, server) }
            _configured.value = true
        }
    }

    suspend fun clear(): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            encryptedPreferences.edit { remove(KEY_TOKEN); remove(KEY_SERVER) }
            _configured.value = false
        }
    }

    private companion object {
        const val FILE_NAME = "streamworks_catalog_credentials_v1"
        const val KEY_TOKEN = "catalog_read_token"
        const val KEY_SERVER = "catalog_read_server"
    }
}
