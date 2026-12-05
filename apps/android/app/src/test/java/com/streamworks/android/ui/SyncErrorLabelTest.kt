package com.streamworks.android.ui

import org.junit.Assert.assertEquals
import org.junit.Test
import java.util.Calendar
import java.util.TimeZone

/** Rótulo do catálogo local no aviso de servidor fora do ar (ATV-07). */
class SyncErrorLabelTest {
    private val zone = TimeZone.getTimeZone("America/Sao_Paulo")

    private fun at(year: Int, month: Int, day: Int, hour: Int, minute: Int): Long =
        Calendar.getInstance(zone).apply {
            clear()
            set(year, month - 1, day, hour, minute)
        }.timeInMillis

    @Test
    fun todayYesterdayAndOlderDates() {
        val now = at(2026, 12, 4, 20, 30)
        assertEquals("de hoje, 14:05", localCatalogLabel(at(2026, 12, 4, 14, 5), now, zone))
        assertEquals("de ontem, 09:30", localCatalogLabel(at(2026, 12, 3, 9, 30), now, zone))
        assertEquals("de 02/12, 21:10", localCatalogLabel(at(2026, 12, 2, 21, 10), now, zone))
        assertEquals("de 31/12, 23:59", localCatalogLabel(at(2025, 12, 31, 23, 59), at(2026, 1, 1, 8, 0), zone))
    }
}
