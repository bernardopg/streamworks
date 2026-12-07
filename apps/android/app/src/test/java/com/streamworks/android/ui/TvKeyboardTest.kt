package com.streamworks.android.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Regras do teclado da TV (ATV-11), sem UI. */
class TvKeyboardTest {
    private fun texts(rows: List<List<TvKey>>) = rows.flatten().filterIsInstance<TvKey.Text>().map { it.value }

    @Test
    fun searchLayoutHasLettersDigitsAndNoShift() {
        val rows = tvKeyboardRows(TvKeyboardLayout.SEARCH)
        val keys = texts(rows)
        assertEquals(36, keys.size)
        assertEquals(36, keys.toSet().size)
        assertTrue(keys.containsAll(("abcdefghijklmnopqrstuvwxyz" + "0123456789").map { it.toString() }))
        assertEquals(listOf(TvKey.Space, TvKey.Backspace, TvKey.Clear), rows.last())
        // A busca não diferencia maiúsculas: Shift e símbolos só no teclado completo.
        assertFalse(rows.flatten().any { it == TvKey.Shift || it == TvKey.Symbols })
    }

    @Test
    fun fullLayoutCoversWhatAnAddressAndATokenNeed() {
        val lower = texts(tvKeyboardRows(TvKeyboardLayout.FULL))
        val upper = texts(tvKeyboardRows(TvKeyboardLayout.FULL, shifted = true))
        val symbols = texts(tvKeyboardRows(TvKeyboardLayout.FULL, symbols = true))
        assertTrue("Q" in upper && "q" in lower && "q" !in upper)
        // https://host.ts.net:8443/caminho e token base64url (A-Z a-z 0-9 - _).
        for (needed in ":/.-_".map { it.toString() }) assertTrue(needed, needed in symbols)
        assertTrue(symbols.containsAll("0123456789".map { it.toString() }))
        assertEquals(symbols.size, symbols.toSet().size)
        for (rows in listOf(tvKeyboardRows(TvKeyboardLayout.FULL), tvKeyboardRows(TvKeyboardLayout.FULL, symbols = true))) {
            assertEquals(listOf(TvKey.Shift, TvKey.Symbols, TvKey.Space, TvKey.Backspace, TvKey.Clear), rows.last())
        }
        // Nenhuma linha passa de 11 teclas: cabe em 960 dp com alvo de foco legível.
        assertTrue(tvKeyboardRows(TvKeyboardLayout.FULL, symbols = true).all { it.size <= 11 })
    }

    @Test
    fun typingAppendsAndRespectsTheLimit() {
        assertEquals("es", applyTvKey("e", TvKey.Text("s")))
        assertEquals("abc", applyTvKey("abc", TvKey.Text("d"), maxLength = 3))
        assertEquals("abc", applyTvKey("abc", TvKey.Space, maxLength = 3))
        assertEquals("abc", applyTvKey("abc", TvKey.Shift))
        assertEquals("abc", applyTvKey("abc", TvKey.Symbols))
    }

    @Test
    fun spaceNeverLeadsNorRepeats() {
        assertEquals("", applyTvKey("", TvKey.Space))
        assertEquals("record ", applyTvKey("record", TvKey.Space))
        assertEquals("record ", applyTvKey("record ", TvKey.Space))
    }

    @Test
    fun backspaceRemovesOneWholeCharacterAndClearEmpties() {
        assertEquals("", applyTvKey("", TvKey.Backspace))
        assertEquals("açã", applyTvKey("ação", TvKey.Backspace))
        // Par substituto (U+1F600) sai inteiro: meio emoji quebraria a busca.
        assertEquals("a", applyTvKey("a😀", TvKey.Backspace))
        assertEquals("", applyTvKey("qualquer coisa", TvKey.Clear))
    }

    @Test
    fun labelsAndDescriptionsFollowTheKeyboardState() {
        assertEquals("#+=", tvKeyLabel(TvKey.Symbols, symbols = false))
        assertEquals("abc", tvKeyLabel(TvKey.Symbols, symbols = true))
        assertEquals("Símbolos", tvKeyDescription(TvKey.Symbols, symbols = false))
        assertEquals("Letras", tvKeyDescription(TvKey.Symbols, symbols = true))
        assertEquals("Apagar", tvKeyDescription(TvKey.Backspace, symbols = false))
        assertEquals("Limpar tudo", tvKeyDescription(TvKey.Clear, symbols = false))
        assertEquals("Espaço", tvKeyDescription(TvKey.Space, symbols = false))
        assertEquals("Maiúsculas", tvKeyDescription(TvKey.Shift, symbols = false))
        assertEquals("k", tvKeyLabel(TvKey.Text("k"), symbols = false))
        assertEquals("k", tvKeyDescription(TvKey.Text("k"), symbols = false))
    }
}
