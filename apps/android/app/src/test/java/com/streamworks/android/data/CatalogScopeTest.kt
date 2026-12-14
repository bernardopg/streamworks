package com.streamworks.android.data

import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.ScopeFallback
import com.streamworks.android.ui.catalogScopeBadge
import com.streamworks.android.ui.catalogScopeSyncLabel
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** ATV-14: escopo do catálogo — padrão por aparelho, preferência e avisos. */
class CatalogScopeTest {
    @Test
    fun defaultIsBrazilOnlyOnALowTierTelevision() {
        assertEquals("BR", defaultCatalogScope(isTelevision = true, lowTier = true))
        assertEquals("", defaultCatalogScope(isTelevision = true, lowTier = false))
        // Celular fraco continua com tudo: o comportamento dele não muda.
        assertEquals("", defaultCatalogScope(isTelevision = false, lowTier = true))
        assertEquals("", defaultCatalogScope(isTelevision = false, lowTier = false))
    }

    @Test
    fun scopeIsAnUppercaseIsoCodeOrEverything() {
        assertEquals("BR", normalizeCatalogScope("BR"))
        assertEquals("BR", normalizeCatalogScope(" br "))
        assertEquals("PT", normalizeCatalogScope("Pt"))
        for (invalid in listOf(null, "", "B", "BRA", "B1", "çã", "b r")) {
            assertEquals("", normalizeCatalogScope(invalid))
        }
    }

    @Test
    fun preferenceUsesTheDeviceDefaultUntilTheUserChooses() {
        val memory = MemoryPreferences()
        val box = CatalogScopePreference(memory, defaultScope = "BR")
        assertEquals("BR", box.scope.value)
        assertTrue(memory.values.isEmpty())

        // Escolher o que já está em uso grava a escolha, mas não muda o escopo.
        assertFalse(box.set("BR"))
        assertTrue(box.set(""))
        assertEquals("", box.scope.value)
        // A escolha "todos" vale mais que o padrão do aparelho na próxima abertura.
        assertEquals("", CatalogScopePreference(memory, defaultScope = "BR").scope.value)

        assertTrue(box.set("br"))
        assertEquals("BR", box.scope.value)
        assertEquals("BR", CatalogScopePreference(memory, defaultScope = "").scope.value)
        // Valor que não é país vira "todos".
        assertTrue(box.set("Brasil"))
        assertEquals("", box.scope.value)
    }

    @Test
    fun preferenceOnAPhoneStartsWithEverything() {
        assertEquals("", CatalogScopePreference(MemoryPreferences(), defaultScope = "").scope.value)
    }

    @Test
    fun theScreenOffersBrazilAndAllCountriesWithPlainNames() {
        assertEquals(listOf("Brasil", "Todos os países"), CATALOG_SCOPE_CHOICES.map(::catalogScopeLabel))
        // País ainda sem nome na tela aparece pelo código ISO, nunca por bandeira.
        assertEquals("PT", catalogScopeLabel("PT"))
        assertEquals("Menos canais, abertura mais rápida e menos memória.", catalogScopeHint("BR"))
        assertTrue(catalogScopeHint("").startsWith("Todos os canais"))
    }

    private fun published(scope: String) = CatalogSnapshot(
        builtAt = 1, sourceCount = 1, channelCount = 1, categories = emptyList(),
        groupsByCategory = emptyMap(), brandsByCategory = emptyMap(), runId = "run-1",
        origin = "published", scope = scope,
    )

    @Test
    fun deliveredScopeComesFromTheSnapshotOnScreen() {
        assertEquals("BR", deliveredCatalogScope(published("BR")))
        assertEquals("", deliveredCatalogScope(published("")))
        // Cache gravado por versão anterior não tem o campo: catálogo completo.
        val old = Json { ignoreUnknownKeys = true }.decodeFromString<CatalogSnapshot>(
            """{"builtAt":1,"sourceCount":1,"channelCount":1,"categories":[],""" +
                """"groupsByCategory":{},"brandsByCategory":{},"runId":"r","origin":"published"}""",
        )
        assertEquals("", deliveredCatalogScope(old))
        // O escopo sobrevive à gravação e à leitura do cache.
        val json = Json { ignoreUnknownKeys = true }
        val reread = json.decodeFromString<CatalogSnapshot>(json.encodeToString(published("BR")))
        assertEquals("BR", deliveredCatalogScope(reread))
        // Fontes embarcadas e ausência de catálogo não têm recorte.
        assertEquals("", deliveredCatalogScope(published("BR").copy(origin = "embedded")))
        assertEquals("", deliveredCatalogScope(null))
    }

    @Test
    fun badgeMarksTheCatalogOnScreenNotTheChoice() {
        assertEquals("Em uso", catalogScopeBadge("BR", preference = "BR", delivered = "BR"))
        assertNull(catalogScopeBadge("", preference = "BR", delivered = "BR"))
        // Escolheu Brasil, mas o catálogo completo é o que está na tela.
        assertEquals("Em uso", catalogScopeBadge("", preference = "BR", delivered = ""))
        assertEquals("Escolhida", catalogScopeBadge("BR", preference = "BR", delivered = ""))
        assertEquals("Em uso", catalogScopeBadge("BR", preference = "", delivered = "BR"))
        assertEquals("Escolhida", catalogScopeBadge("", preference = "", delivered = "BR"))
    }

    @Test
    fun noteSaysWhichCatalogIsOnScreenAndWhyForEveryCombination() {
        // Escolha e tela conferem: nada a dizer, qualquer que seja o resto.
        for (scope in listOf("", "BR")) {
            for (fallback in ScopeFallback.values()) {
                for (sync in ScopeSync.values()) {
                    assertNull(catalogScopeNote(scope, scope, fallback, sync))
                }
            }
        }
        for ((preference, delivered) in listOf("BR" to "", "" to "BR")) {
            for (fallback in ScopeFallback.values()) {
                // Troca em andamento: a linha de andamento fala por ela.
                assertNull(catalogScopeNote(preference, delivered, fallback, ScopeSync.RUNNING))
                // Troca que falhou vale mais que o motivo da sincronização anterior.
                val failed = catalogScopeNote(preference, delivered, fallback, ScopeSync.FAILED)!!
                assertTrue(failed.startsWith("A última atualização falhou"))
                assertTrue(failed.contains(catalogOnScreenLabel(delivered)))
            }
        }
        assertEquals(
            "Este servidor ainda não separa o catálogo por país: o catálogo completo está em uso.",
            catalogScopeNote("BR", "", ScopeFallback.SERVER_WITHOUT_SCOPE, ScopeSync.NONE),
        )
        assertEquals(
            "O servidor não tem canais de Brasil: o catálogo completo está em uso.",
            catalogScopeNote("BR", "", ScopeFallback.COUNTRY_WITHOUT_CHANNELS, ScopeSync.NONE),
        )
        // Reabriu sem rede com servidor antigo: o motivo não é conhecido nesta
        // execução, mas a linha continua dizendo o que está na tela.
        assertEquals(
            "Na tela está o catálogo completo. A opção escolhida entra na próxima atualização.",
            catalogScopeNote("BR", "", ScopeFallback.NONE, ScopeSync.NONE),
        )
        // Troca para todos que não entrou (reabriu sem rede depois da falha).
        assertEquals(
            "Na tela está o catálogo do Brasil. A opção escolhida entra na próxima atualização.",
            catalogScopeNote("", "BR", ScopeFallback.NONE, ScopeSync.NONE),
        )
        assertEquals("o catálogo de PT", catalogOnScreenLabel("PT"))
    }

    @Test
    fun choosingAnOptionSyncsWhenItChangesOrWhenTheScreenHasAnotherCatalog() {
        assertTrue(shouldSyncForScope(preferenceChanged = true, target = "BR", delivered = ""))
        assertTrue(shouldSyncForScope(preferenceChanged = true, target = "", delivered = ""))
        // A troca anterior falhou: a opção já é a escolhida, a tela ainda não.
        assertTrue(shouldSyncForScope(preferenceChanged = false, target = "BR", delivered = ""))
        assertTrue(shouldSyncForScope(preferenceChanged = false, target = "", delivered = "BR"))
        assertTrue(shouldSyncForScope(preferenceChanged = false, target = "br", delivered = ""))
        // Mesma opção, mesmo catálogo: nada a fazer.
        assertFalse(shouldSyncForScope(preferenceChanged = false, target = "BR", delivered = "BR"))
        assertFalse(shouldSyncForScope(preferenceChanged = false, target = "br", delivered = "BR"))
        assertFalse(shouldSyncForScope(preferenceChanged = false, target = "", delivered = ""))
    }

    @Test
    fun searchOffersAllCountriesOnlyWithAScopedCatalogAndATerm() {
        assertEquals(SearchScopeAction.OFFER, searchScopeAction("BR", "espn", ScopeSync.NONE))
        // Também sem resultado nenhum: a decisão não olha a lista.
        assertEquals(SearchScopeAction.OFFER, searchScopeAction("BR", "canal que não existe", ScopeSync.NONE))
        // A troca falhou: a ação volta a ser oferecida.
        assertEquals(SearchScopeAction.OFFER, searchScopeAction("BR", "espn", ScopeSync.FAILED))
        assertEquals(SearchScopeAction.UPDATING, searchScopeAction("BR", "espn", ScopeSync.RUNNING))
        assertEquals(SearchScopeAction.HIDDEN, searchScopeAction("BR", "  ", ScopeSync.NONE))
        assertEquals(SearchScopeAction.HIDDEN, searchScopeAction("BR", "", ScopeSync.RUNNING))
        // Catálogo completo na tela (inclusive servidor antigo): a busca já cobre tudo.
        for (sync in ScopeSync.values()) {
            assertEquals(SearchScopeAction.HIDDEN, searchScopeAction("", "espn", sync))
        }
    }

    @Test
    fun progressLineOnlyForTheSyncTheScopeChangeStarted() {
        val fetching = SyncProgress(SyncPhase.FETCHING, total = 5, done = 2)
        assertEquals("Atualizando o catálogo: 2 de 5", catalogScopeSyncLabel(ScopeSync.RUNNING, fetching))
        assertEquals("Atualizando o catálogo…", catalogScopeSyncLabel(ScopeSync.RUNNING, SyncProgress(SyncPhase.FETCHING)))
        assertEquals("Organizando o catálogo…", catalogScopeSyncLabel(ScopeSync.RUNNING, SyncProgress(SyncPhase.BUILDING)))
        // A troca começou e o progresso ainda é o da sincronização anterior.
        assertEquals("Atualizando o catálogo…", catalogScopeSyncLabel(ScopeSync.RUNNING, SyncProgress(SyncPhase.DONE)))
        // Sincronização que a opção não disparou (abertura, puxar para atualizar).
        for (progress in listOf(fetching, SyncProgress(SyncPhase.ERROR), SyncProgress.idle())) {
            assertNull(catalogScopeSyncLabel(ScopeSync.NONE, progress))
            assertNull(catalogScopeSyncLabel(ScopeSync.FAILED, progress))
        }
    }
}
