package com.streamworks.android.ui

import com.streamworks.android.catalog.IndexCapability
import com.streamworks.android.catalog.IndexError
import com.streamworks.android.catalog.NotOfferedReason
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** CAT-02: a frase do painel de conexões para cada resposta sobre o índice de canais. */
class IndexStatusLabelTest {
    private fun fallback(error: IndexError, permanent: Boolean) = IndexCapability.MobileCatalog(error, permanent)

    private val nextUpdate = "O app usa o catálogo do aparelho e tenta de novo na próxima atualização."

    @Test
    fun nothingToSayBeforeTheFirstCheck() {
        assertNull(indexStatusLabel(null, categories = 0, probing = false))
    }

    @Test
    fun checkingWinsOverTheLastAnswer() {
        val checking = "Procurando canais no servidor…"
        assertEquals(checking, indexStatusLabel(null, 0, probing = true))
        assertEquals(checking, indexStatusLabel(IndexCapability.Available("run-1"), 12, probing = true))
        assertEquals(checking, indexStatusLabel(IndexCapability.CredentialRefused, 0, probing = true))
    }

    @Test
    fun indexAvailableSaysHowManyCategories() {
        val available = IndexCapability.Available("run-1")
        assertEquals("Lista de canais disponível · 12 categorias.", indexStatusLabel(available, 12, false))
        assertEquals("Lista de canais disponível · 1 categoria.", indexStatusLabel(available, 1, false))
        assertEquals("Lista de canais disponível.", indexStatusLabel(available, 0, false))
        // A tela passa o tamanho da lista; um número negativo não vira "-1 categorias".
        assertEquals("Lista de canais disponível.", indexStatusLabel(available, -1, false))
    }

    @Test
    fun serverWithoutIndexUsesTheDeviceCatalog() {
        val missing = "Este servidor não oferece uma lista de canais. O app usa o catálogo do aparelho."
        assertEquals(
            missing,
            indexStatusLabel(fallback(IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING), permanent = true), 0, false),
        )
        // "Definitivo" vence o tipo do erro.
        assertEquals(missing, indexStatusLabel(fallback(IndexError.Timeout, permanent = true), 0, false))
        assertEquals(
            "A lista ainda não está pronta. $nextUpdate",
            indexStatusLabel(
                fallback(IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-1"), permanent = false), 0, false,
            ),
        )
    }

    @Test
    fun refusedCredentialPointsToTheTokenAndToTheButton() {
        assertEquals(
            "O servidor recusou o acesso deste aparelho. " +
                "Confira o código de acesso e escolha Verificar canais.",
            indexStatusLabel(IndexCapability.CredentialRefused, 0, false),
        )
    }

    @Test
    fun noAnswerNowPromisesAnotherCheckAtTheNextCatalogUpdate() {
        val expected = "O servidor não respondeu. $nextUpdate"
        val errors = listOf(
            IndexError.Unreachable, IndexError.Timeout, IndexError.Tls, IndexError.Http(503),
            IndexError.InvalidBody, IndexError.TooLarge, IndexError.Unexpected,
        )
        for (error in errors) assertEquals(expected, indexStatusLabel(fallback(error, permanent = false), 0, false))
    }

    @Test
    fun everySentenceIsShortAndFreeOfServerDetails() {
        val errors = listOf(
            IndexError.NotConfigured, IndexError.Unreachable, IndexError.Timeout, IndexError.Unauthorized, IndexError.Tls,
            IndexError.Unexpected, IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING),
            IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-x"), IndexError.InvalidFilter("token=abc"),
            IndexError.InvalidBody, IndexError.TooLarge, IndexError.Http(503), IndexError.RunChanged("run-x"),
        )
        val labels = buildList {
            add(indexStatusLabel(null, 0, true)!!)
            for (count in listOf(0, 1, 2, 12, 9999)) add(indexStatusLabel(IndexCapability.Available("run-x"), count, false)!!)
            add(indexStatusLabel(IndexCapability.CredentialRefused, 0, false)!!)
            for (error in errors) for (permanent in listOf(true, false)) add(indexStatusLabel(fallback(error, permanent), 0, false)!!)
            add(INDEX_RETRY_LABEL)
        }
        val jargon = Regex("://|run-x|token=|\\b\\d{3}\\b|HTTP|JSON|ETag|null", RegexOption.IGNORE_CASE)
        for (label in labels) {
            assertFalse(label, jargon.containsMatchIn(label))
            // Sem emoji nem símbolo fora do Latin-1 e das reticências.
            assertTrue(label, label.all { it.code < 0x100 || it == '…' })
            assertTrue(label, label.endsWith(".") || label.endsWith("…") || label == INDEX_RETRY_LABEL)
            assertEquals(label, label.trim())
            // Duas linhas no painel da TV.
            assertTrue("${label.length} caracteres: $label", label.length <= 140)
        }
        assertEquals("Verificar canais", INDEX_RETRY_LABEL)
    }
}
