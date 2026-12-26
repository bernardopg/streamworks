package com.streamworks.android.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class FocusScrollTest {
    @Test
    fun `item com folga dos dois lados nao rola`() {
        assertEquals(0f, focusScroll(offset = 100f, size = 200f, container = 1000f, before = 18f, after = 18f), 0f)
    }

    @Test
    fun `primeiro cartao encostado no trilho volta a folga inteira`() {
        assertEquals(-18f, focusScroll(offset = 0f, size = 200f, container = 1000f, before = 18f, after = 18f), 0f)
    }

    @Test
    fun `item cortado no fim para antes da borda`() {
        assertEquals(68f, focusScroll(offset = 850f, size = 200f, container = 1000f, before = 18f, after = 18f), 0f)
    }

    @Test
    fun `item maior que a tela mostra o comeco`() {
        assertEquals(148f, focusScroll(offset = 200f, size = 990f, container = 1000f, before = 52f, after = 18f), 0f)
    }
}
