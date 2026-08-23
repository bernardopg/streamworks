@file:Suppress("DEPRECATION", "DEPRECATION_OVERRIDE", "removal")
// android.security.crypto marca `EncryptedSharedPreferences`/`MasterKey` como
// deprecated no 1.1.0; a migração para `AuthorizedSharedPreferences` fica para
// uma mudança própria. Até lá, o aviso é suprimido de propósito (comportamento
// do Keystore é coberto por teste instrumentado em CatalogDeviceSmokeTest.kt).

package com.streamworks.android.data

import android.content.Context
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
class CatalogCredentialStore(context: Context) {
    private val appContext = context.applicationContext
    private val _configured = MutableStateFlow(readToken().isNotBlank())
    val configured: StateFlow<Boolean> = _configured.asStateFlow()

    private fun preferences() = EncryptedSharedPreferences.create(
        appContext,
        FILE_NAME,
        MasterKey.Builder(appContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    private fun readToken(): String = runCatching {
        preferences().getString(KEY_TOKEN, "").orEmpty()
    }.getOrElse { "" }

    internal fun bearerToken(): String = readToken()

    fun save(raw: String): Result<Unit> = runCatching {
        val token = raw.trim()
        require(token.length in 24..512) { "token deve ter entre 24 e 512 caracteres" }
        preferences().edit().putString(KEY_TOKEN, token).commit().also {
            check(it) { "não foi possível persistir o token no Keystore" }
        }
        _configured.value = true
    }

    fun clear(): Result<Unit> = runCatching {
        preferences().edit().remove(KEY_TOKEN).commit().also {
            check(it) { "não foi possível remover o token" }
        }
        _configured.value = false
    }

    private companion object {
        const val FILE_NAME = "streamworks_catalog_credentials_v1"
        const val KEY_TOKEN = "catalog_read_token"
    }
}
