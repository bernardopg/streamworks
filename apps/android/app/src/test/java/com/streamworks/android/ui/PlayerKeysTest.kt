package com.streamworks.android.ui

import android.view.KeyEvent
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Mapa de teclas do player na TV (ATV-06), com códigos sintéticos. */
class PlayerKeysTest {
    private fun action(code: Int, navigating: Boolean = false, seekable: Boolean = false, canZap: Boolean = false) =
        playerKeyAction(code, navigating = navigating, seekable = seekable, canZap = canZap)

    @Test
    fun okWithoutFocusedButtonShowsControls() {
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_DPAD_CENTER))
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_ENTER))
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_NUMPAD_ENTER))
    }

    @Test
    fun arrowsAndOkBelongToFocusWhileNavigatingTheControls() {
        // Regressão: com um botão focado, as setas têm de mover o foco, não buscar.
        for (code in listOf(
            KeyEvent.KEYCODE_DPAD_CENTER,
            KeyEvent.KEYCODE_DPAD_LEFT,
            KeyEvent.KEYCODE_DPAD_RIGHT,
            KeyEvent.KEYCODE_DPAD_UP,
            KeyEvent.KEYCODE_DPAD_DOWN,
        )) {
            assertEquals(PlayerKeyAction.NONE, action(code, navigating = true, seekable = true, canZap = true))
        }
    }

    @Test
    fun leftAndRightSeekOnlyWhenTheStreamIsSeekable() {
        assertEquals(PlayerKeyAction.SEEK_BACK, action(KeyEvent.KEYCODE_DPAD_LEFT, seekable = true))
        assertEquals(PlayerKeyAction.SEEK_FORWARD, action(KeyEvent.KEYCODE_DPAD_RIGHT, seekable = true))
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_DPAD_LEFT))
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_DPAD_RIGHT))
    }

    @Test
    fun leftOpensTheChannelListOnlyWhenThereIsNothingToSeek() {
        assertEquals(PlayerKeyAction.OPEN_CHANNELS, action(KeyEvent.KEYCODE_DPAD_LEFT, canZap = true))
        assertEquals(PlayerKeyAction.SEEK_BACK, action(KeyEvent.KEYCODE_DPAD_LEFT, seekable = true, canZap = true))
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_DPAD_RIGHT, canZap = true))
    }

    @Test
    fun upAndDownZapOnlyWithAChannelList() {
        assertEquals(PlayerKeyAction.CHANNEL_NEXT, action(KeyEvent.KEYCODE_DPAD_UP, canZap = true))
        assertEquals(PlayerKeyAction.CHANNEL_PREVIOUS, action(KeyEvent.KEYCODE_DPAD_DOWN, canZap = true))
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_DPAD_UP))
        assertEquals(PlayerKeyAction.SHOW_CONTROLS, action(KeyEvent.KEYCODE_DPAD_DOWN))
    }

    @Test
    fun mediaAndChannelKeysWorkEvenWhileNavigating() {
        assertEquals(PlayerKeyAction.TOGGLE_PLAY, action(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, navigating = true))
        assertEquals(PlayerKeyAction.PLAY, action(KeyEvent.KEYCODE_MEDIA_PLAY, navigating = true))
        assertEquals(PlayerKeyAction.PAUSE, action(KeyEvent.KEYCODE_MEDIA_PAUSE, navigating = true))
        assertEquals(PlayerKeyAction.CHANNEL_NEXT, action(KeyEvent.KEYCODE_CHANNEL_UP, navigating = true, canZap = true))
        assertEquals(PlayerKeyAction.CHANNEL_PREVIOUS, action(KeyEvent.KEYCODE_CHANNEL_DOWN, navigating = true, canZap = true))
        assertEquals(PlayerKeyAction.CHANNEL_NEXT, action(KeyEvent.KEYCODE_MEDIA_NEXT, canZap = true))
        assertEquals(PlayerKeyAction.CHANNEL_PREVIOUS, action(KeyEvent.KEYCODE_MEDIA_PREVIOUS, canZap = true))
        assertEquals(PlayerKeyAction.SEEK_FORWARD, action(KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, navigating = true, seekable = true))
        assertEquals(PlayerKeyAction.SEEK_BACK, action(KeyEvent.KEYCODE_MEDIA_REWIND, navigating = true, seekable = true))
        assertEquals(PlayerKeyAction.OPEN_SETTINGS, action(KeyEvent.KEYCODE_MENU, navigating = true))
    }

    @Test
    fun keysWithoutTargetAreLeftToTheSystem() {
        assertEquals(PlayerKeyAction.NONE, action(KeyEvent.KEYCODE_CHANNEL_UP))
        assertEquals(PlayerKeyAction.NONE, action(KeyEvent.KEYCODE_MEDIA_FAST_FORWARD))
        // Voltar fica com o BackHandler; volume, com o sistema.
        assertEquals(PlayerKeyAction.NONE, action(KeyEvent.KEYCODE_BACK))
        assertEquals(PlayerKeyAction.NONE, action(KeyEvent.KEYCODE_VOLUME_UP))
    }

    @Test
    fun holdingTheKeyAcceleratesTheSeekUpToTheCap() {
        assertEquals(10_000L, seekStepMs(0))
        assertEquals(10_000L, seekStepMs(9))
        assertEquals(20_000L, seekStepMs(10))
        assertEquals(40_000L, seekStepMs(20))
        assertEquals(60_000L, seekStepMs(30))
        assertEquals(60_000L, seekStepMs(500))
        assertEquals(10_000L, seekStepMs(-1))
    }

    private fun group(key: String, vod: Boolean = false): ChannelGroup {
        val id = if (vod) "vod:$key" else key
        val v = ChannelVariant(id = id, title = key, url = "https://fixture.invalid/$key.m3u8", source = "s", quality = "HD")
        return ChannelGroup(key = key, display_name = key, brand = key, group = "Esportes", primary = v, variants = listOf(v))
    }

    @Test
    fun zapListIsTheCategoryOfTheCurrentChannel() {
        val sports = listOf(group("a"), group("b"), group("c"))
        val news = listOf(group("x"), group("y"))
        val list = zapCandidates(mapOf("sports" to sports, "news" to news), sports[1])
        assertEquals(listOf("a", "b", "c"), list.map { it.key })
    }

    @Test
    fun zapPrefersTheMostSpecificCategory() {
        val news = listOf(group("a"), group("b"))
        val everything = listOf(group("x"), group("a"), group("y"), group("b"), group("z"))
        val list = zapCandidates(linkedMapOf("all" to everything, "news" to news), group("a"))
        assertEquals(listOf("a", "b"), list.map { it.key })
    }

    @Test
    fun zapLeavesTheFeaturedShelfForTheChannelsOwnCategory() {
        val featured = listOf(group("a"), group("x"))
        val sports = listOf(group("a"), group("b"), group("c"))
        assertEquals(listOf("a", "b", "c"), zapCandidates(mapOf("destaque" to featured, "sports" to sports), group("a")).map { it.key })
        assertEquals(listOf("a", "x"), zapCandidates(mapOf("destaque" to featured), group("a")).map { it.key })
    }

    @Test
    fun noZapForVodLoneChannelsOrUnknownChannels() {
        val movies = listOf(group("m1", vod = true), group("m2", vod = true))
        assertTrue(zapCandidates(mapOf("movies" to movies), movies[0]).isEmpty())
        assertTrue(zapCandidates(mapOf("solo" to listOf(group("a"))), group("a")).isEmpty())
        assertTrue(zapCandidates(mapOf("x" to listOf(group("a"), group("b"))), group("z")).isEmpty())
        assertTrue(zapCandidates(null, group("a")).isEmpty())
    }

    @Test
    fun zapTargetWrapsAroundTheList() {
        val list = listOf(group("a"), group("b"), group("c"))
        assertEquals("b", zapTarget(list, group("a"), 1)?.key)
        assertEquals("a", zapTarget(list, group("c"), 1)?.key)
        assertEquals("c", zapTarget(list, group("a"), -1)?.key)
        assertNull(zapTarget(list, group("z"), 1))
        assertNull(zapTarget(list.take(1), group("a"), 1))
    }

    @Test
    fun channelOpenedFromHistoryIsFoundByVariantId() {
        // Regressão (caixa, 2026-12-04): o canal de "Continue assistindo" chega
        // com a chave = id da variante, e o zapping não achava a categoria.
        val news = listOf(group("a"), group("b"), group("c"))
        val fromHistory = news[1].copy(key = news[1].primary.id + "-historico")
        val list = zapCandidates(mapOf("news" to news), fromHistory)
        assertEquals(3, list.size)
        assertEquals(1, zapIndex(list, fromHistory))
        assertEquals("c", zapTarget(list, fromHistory, 1)?.key)
    }

    @Test
    fun digitsComeFromBothKeyRowsAndNothingElse() {
        assertEquals(0, channelDigit(KeyEvent.KEYCODE_0))
        assertEquals(9, channelDigit(KeyEvent.KEYCODE_9))
        assertEquals(7, channelDigit(KeyEvent.KEYCODE_NUMPAD_7))
        assertEquals(null, channelDigit(KeyEvent.KEYCODE_STAR))
        assertEquals(null, channelDigit(KeyEvent.KEYCODE_DPAD_CENTER))
    }
}
