package com.streamworks.android.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class TvRailTest {
    @Test fun leftReturnsToTheCurrentCatalogSection() {
        assertEquals(TvAction.HOME, tvSelection(null, null))
        assertEquals(TvAction.HOME, tvSelection(null, HomeFocus.RECENTS))
        assertEquals(TvAction.FAVORITES, tvSelection(null, HomeFocus.FAVORITES))
        assertEquals(TvAction.LIVE, tvSelection("esportes", null))
        assertEquals(TvAction.LIVE, tvSelection(null, HomeFocus.LIVE))
        assertEquals(
            listOf("Início", "Ao vivo", "Filmes", "Séries", "Favoritos", "Buscar", "Configurações"),
            TvAction.entries.map { it.label },
        )
    }

    @Test fun sameFrameAndFontAtBothTvWidths() {
        for (width in listOf(960f, 1280f)) {
            assertEquals(960f, width / tvScale(width), 0.01f)
            assertEquals(0.05f, TV_RAIL_ICON.value * tvScale(width) / width, 0.0001f)
        }
    }
}
