@file:Suppress("DEPRECATION", "DEPRECATION_OVERRIDE", "removal")

package com.streamworks.android.addons

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/**
 * ADD-05: addons instalados no aparelho (modo standalone).
 *
 * A URL de um addon configurado costuma levar token, e a de uma lista leva
 * usuário e senha: tudo fica num `EncryptedSharedPreferences` (chave no
 * Android Keystore), como o token do catálogo. Nada daqui vai para log,
 * diagnóstico ou tela: a tela vê nome, estado e contagens.
 */
@Serializable
data class LocalAddon(
    val key: String,
    val base: String,
    val manifest: String,
    val enabled: Boolean = true,
    val adultAllowed: Boolean = false,
    val installedAt: Long = 0,
    val failures: Int = 0,
    val lastError: String = "",
    /** `addon`, ou a lista do usuário: `m3u` ou `xtream` (a URL leva a credencial). */
    val kind: String = "addon",
    /** Nome dado pelo usuário à lista; o addon usa o do manifesto. */
    val name: String = "",
)

class LocalAddonRegistry(private val prefs: SharedPreferences) {
    constructor(context: Context) : this(encrypted(context))

    private val json = Json { ignoreUnknownKeys = true }

    fun all(): List<LocalAddon> = runCatching {
        json.decodeFromString<List<LocalAddon>>(prefs.getString(KEY, "[]").orEmpty())
    }.getOrDefault(emptyList())

    fun get(key: String): LocalAddon? = all().firstOrNull { it.key == key }

    private fun save(items: List<LocalAddon>) = prefs.edit(commit = true) { putString(KEY, json.encodeToString(items)) }

    // Cada escrita lê a lista inteira, altera e grava. Sem a trava, a releitura
    // em segundo plano (`update`) gravava por cima de uma remoção feita no meio
    // e a lista removida voltava; duas releituras perdiam o erro uma da outra.
    /** Instala ou troca a configuração (mesmo id): a posição se mantém. */
    @Synchronized
    fun put(addon: LocalAddon) {
        val items = all().toMutableList()
        val index = items.indexOfFirst { it.key == addon.key }
        if (index >= 0) items[index] = addon.copy(enabled = items[index].enabled, adultAllowed = items[index].adultAllowed)
        else {
            if (items.size >= MAX_ADDONS) throw AddonContractException("limite de $MAX_ADDONS addons instalados")
            items += addon
        }
        save(items)
    }

    @Synchronized
    fun update(key: String, change: (LocalAddon) -> LocalAddon) {
        val items = all()
        if (items.none { it.key == key }) throw AddonContractException("addon não instalado")
        save(items.map { if (it.key == key) change(it) else it })
    }

    @Synchronized
    fun remove(key: String): Boolean {
        val items = all()
        save(items.filterNot { it.key == key })
        return items.any { it.key == key }
    }

    companion object {
        const val MAX_ADDONS = 32
        private const val KEY = "addons_v1"

        private fun encrypted(context: Context): SharedPreferences = EncryptedSharedPreferences.create(
            context.applicationContext,
            "streamworks_local_addons_v1",
            MasterKey.Builder(context.applicationContext).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }
}
