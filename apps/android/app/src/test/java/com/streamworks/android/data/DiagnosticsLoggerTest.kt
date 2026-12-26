package com.streamworks.android.data

import org.junit.Assert.assertEquals
import org.junit.Test

class DiagnosticsLoggerTest {
    @Test
    fun hidesCredentialsInStreamPathsAndQuery() {
        assertEquals(
            "falha [URL] HTTP 403",
            DiagnosticsLogger.redact("falha https://user:pass@example.invalid/live/private/id?auth=abc HTTP 403"),
        )
    }

    @get:org.junit.Rule val tmp = org.junit.rules.TemporaryFolder()

    @Test fun trimsOnlyLargeLogsAndKeepsNewestEvents() {
        val file = tmp.newFile()
        file.writeText("único\n")
        DiagnosticsLogger.trimEvents(file)
        assertEquals("único\n", file.readText())
        file.bufferedWriter().use { out ->
            repeat(800) { out.appendLine("$it " + "a".repeat(340)) }
        }
        DiagnosticsLogger.trimEvents(file)
        val lines = file.readLines()
        assertEquals(700, lines.size)
        assertEquals("100", lines.first().substringBefore(" "))
        assertEquals("799", lines.last().substringBefore(" "))
        assertEquals("Bearer [REDACTED] token=[REDACTED]", DiagnosticsLogger.redact("Bearer teste token=abc"))
    }
}
