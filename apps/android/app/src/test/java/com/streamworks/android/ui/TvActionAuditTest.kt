package com.streamworks.android.ui

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/** Complementa o percurso instrumentado: inclui inclusive ações de erro e de listas vazias. */
class TvActionAuditTest {
    @Test fun actionsIncludeFocusFeedback() {
        val ui = File("src/main/java/com/streamworks/android/ui")
        val files = ui.listFiles()!!.filter { it.extension == "kt" }
        val missing = mutableListOf<String>()
        for (file in files) {
            val lines = file.readLines()
            lines.forEachIndexed { index, line ->
                val code = line.substringBefore("//")
                if (code.trimStart().startsWith("*") || code.startsWith("import ")) return@forEachIndexed
                if (!Regex("""\.(clickable|selectable)\s*[(\{]|\bOutlinedButton\(""").containsMatchIn(code)) return@forEachIndexed
                // O véu desabilitado não é ação. Limpar na barra é exclusivo de toque.
                if ("clickable(enabled = false)" in code || file.name == "TopSearchBars.kt" && "onQueryChange" in code) return@forEachIndexed
                val prefix = lines.subList(maxOf(index - 5, 0), index + 1).joinToString(" ")
                if ("focusHalo(" !in prefix && "tvFocusHalo(" !in prefix) missing += "${file.name}:${index + 1}"
            }
        }
        assertEquals(emptyList<String>(), missing.sorted())
    }
}
