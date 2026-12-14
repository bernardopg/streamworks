package com.streamworks.android.data

import android.content.Context
import android.content.SharedPreferences
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.ScopeFallback
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** ATV-14: escopo do catálogo no modo conectado. Vazio = todos os países. */
const val CATALOG_SCOPE_ALL = ""
const val CATALOG_SCOPE_BRAZIL = "BR"

/** Opções que a tela oferece hoje; o valor é um código ISO para caber outros países depois. */
val CATALOG_SCOPE_CHOICES = listOf(CATALOG_SCOPE_BRAZIL, CATALOG_SCOPE_ALL)

private val SCOPE_PATTERN = Regex("^[A-Za-z]{2}$")

/** Código ISO de duas letras em maiúsculas; qualquer outra coisa vira "todos". */
fun normalizeCatalogScope(raw: String?): String {
    val value = raw.orEmpty().trim()
    return if (SCOPE_PATTERN.matches(value)) value.uppercase(java.util.Locale.ROOT) else CATALOG_SCOPE_ALL
}

/**
 * Escopo de quem nunca escolheu: Brasil na TV fraca (na caixa de 1 GB o
 * catálogo inteiro custa 143 MB e 10,5 s; o recorte, 50 MB e 1,3 s), todos os
 * países no resto. O celular não muda de comportamento.
 */
fun defaultCatalogScope(isTelevision: Boolean, lowTier: Boolean): String =
    if (isTelevision && lowTier) CATALOG_SCOPE_BRAZIL else CATALOG_SCOPE_ALL

/** Nome da opção na tela, sem bandeira: código ISO para país que ainda não tem nome aqui. */
fun catalogScopeLabel(scope: String): String = when (scope) {
    CATALOG_SCOPE_ALL -> "Todos os países"
    CATALOG_SCOPE_BRAZIL -> "Brasil"
    else -> scope
}

/** Uma linha, sem jargão, sobre o que a opção muda. */
fun catalogScopeHint(scope: String): String =
    if (scope == CATALOG_SCOPE_ALL) {
        "Todos os canais do servidor. Abre mais devagar e usa mais memória."
    } else {
        "Menos canais, abertura mais rápida e menos memória."
    }

/** Sincronização que a opção "Catálogo" (ou a ação da busca) disparou. */
enum class ScopeSync { NONE, RUNNING, FAILED }

/**
 * Escopo do catálogo que está de fato na tela: o que o servidor entregou e
 * ficou gravado no snapshot. Catálogo das fontes embarcadas não tem recorte.
 */
fun deliveredCatalogScope(snapshot: CatalogSnapshot?): String =
    if (snapshot?.origin == "published") normalizeCatalogScope(snapshot.scope) else CATALOG_SCOPE_ALL

/** "o catálogo completo", "o catálogo do Brasil": como a tela nomeia o que está em uso. */
fun catalogOnScreenLabel(delivered: String): String = when (delivered) {
    CATALOG_SCOPE_ALL -> "o catálogo completo"
    CATALOG_SCOPE_BRAZIL -> "o catálogo do Brasil"
    else -> "o catálogo de $delivered"
}

/**
 * Linha fixa da opção "Catálogo" quando a escolha não é o catálogo na tela:
 * diz qual está em uso e, se o app sabe, por quê. Nula quando os dois
 * conferem ou enquanto a troca está em andamento.
 *
 * Vale depois de reabrir o app sem rede: [delivered] vem do snapshot gravado
 * e, sem motivo conhecido nesta execução, a linha só diz o que está na tela.
 */
fun catalogScopeNote(
    preference: String,
    delivered: String,
    fallback: ScopeFallback,
    sync: ScopeSync,
): String? {
    if (preference == delivered || sync == ScopeSync.RUNNING) return null
    val onScreen = catalogOnScreenLabel(delivered)
    return when {
        sync == ScopeSync.FAILED -> "A última atualização falhou: $onScreen continua em uso."
        fallback == ScopeFallback.COUNTRY_WITHOUT_CHANNELS ->
            "O servidor não tem canais de ${catalogScopeLabel(preference)}: $onScreen está em uso."
        fallback == ScopeFallback.SERVER_WITHOUT_SCOPE ->
            "Este servidor ainda não separa o catálogo por país: $onScreen está em uso."
        else -> "Na tela está $onScreen. A opção escolhida entra na próxima atualização."
    }
}

/**
 * Escolher uma opção sincroniza quando ela muda a preferência ou quando o
 * catálogo na tela é de outro escopo (a troca anterior falhou).
 */
fun shouldSyncForScope(preferenceChanged: Boolean, target: String, delivered: String): Boolean =
    preferenceChanged || normalizeCatalogScope(target) != delivered

/** O que a busca mostra sobre o escopo, logo abaixo da contagem de resultados. */
enum class SearchScopeAction { HIDDEN, OFFER, UPDATING }

/**
 * Com um recorte por país na tela e um termo digitado, a busca oferece
 * "Buscar em todos os países" (também sem resultado nenhum). Enquanto a troca
 * que ela disparou sincroniza, o lugar mostra o andamento e não é clicável.
 * [delivered] é o escopo que o servidor entregou: com o catálogo completo na
 * tela a busca já cobre tudo.
 */
fun searchScopeAction(delivered: String, query: String, sync: ScopeSync): SearchScopeAction = when {
    delivered == CATALOG_SCOPE_ALL || query.isBlank() -> SearchScopeAction.HIDDEN
    sync == ScopeSync.RUNNING -> SearchScopeAction.UPDATING
    else -> SearchScopeAction.OFFER
}

/** Preferência do escopo; sem valor gravado vale [defaultScope]. */
class CatalogScopePreference(
    private val prefs: SharedPreferences,
    private val defaultScope: String,
) {
    constructor(context: Context, defaultScope: String) : this(
        context.getSharedPreferences("streamworks_catalog_scope", Context.MODE_PRIVATE),
        defaultScope,
    )

    private val _scope = MutableStateFlow(read())
    val scope: StateFlow<String> = _scope.asStateFlow()

    private fun read(): String =
        if (prefs.contains(KEY_SCOPE)) normalizeCatalogScope(prefs.getString(KEY_SCOPE, null)) else defaultScope

    /** Grava a escolha; devolve se ela mudou o escopo em uso. */
    fun set(raw: String): Boolean {
        val next = normalizeCatalogScope(raw)
        prefs.edit().putString(KEY_SCOPE, next).apply()
        val changed = next != _scope.value
        _scope.value = next
        return changed
    }

    private companion object {
        const val KEY_SCOPE = "scope_v1"
    }
}
