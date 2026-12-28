package com.streamworks.android.ui

import android.view.KeyEvent
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelIndexClient

/**
 * O que uma tecla do controle faz no player (ATV-06). Separado da UI para ser
 * testado na JVM com códigos sintéticos; o overlay só traduz a ação.
 */
enum class PlayerKeyAction {
    /** Tecla segue para o sistema de foco (navegar entre os botões). */
    NONE,
    SHOW_CONTROLS,
    TOGGLE_PLAY,
    PLAY,
    PAUSE,
    SEEK_BACK,
    SEEK_FORWARD,
    CHANNEL_PREVIOUS,
    CHANNEL_NEXT,
    OPEN_SETTINGS,
    /** Lista de canais ao lado do vídeo. */
    OPEN_CHANNELS,
    /** Painel do canal com o guia (teclas INFO e GUIDE). */
    OPEN_INFO,
}

/** Passo de busca do D-pad: 10 s, e segurar a tecla acelera até 60 s. */
internal const val PLAYER_SEEK_STEP_MS = 10_000L
internal const val PLAYER_SEEK_MAX_STEP_MS = 60_000L

/** Controles somem depois de 4 s sem tecla na TV; 3 s no toque. */
internal const val TV_CONTROLS_AUTO_HIDE_MS = 4_000L
internal const val TOUCH_CONTROLS_AUTO_HIDE_MS = 3_000L

/** Painel do canal (INFO/GUIDE) some sozinho depois de 8 s. */
internal const val INFO_PANEL_MS = 8_000L

/** Banner do canal depois de um zapping. */
internal const val ZAP_BANNER_MS = 3_000L

/**
 * Mapa de teclas do player.
 *
 * - `navigating`: há um botão dos controles com foco. Setas e OK ficam com o
 *   sistema de foco; só teclas de mídia, canal e menu agem direto.
 * - Sem botão focado (controles ocultos, ou visíveis com o foco no vídeo),
 *   OK mostra os controles; esquerda/direita buscam quando dá para buscar;
 *   cima/baixo trocam de canal quando há lista para zapear. No canal sem
 *   busca, a esquerda abre a lista de canais: a tecla estava livre.
 */
fun playerKeyAction(
    keyCode: Int,
    navigating: Boolean,
    seekable: Boolean,
    canZap: Boolean,
): PlayerKeyAction {
    when (keyCode) {
        KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_HEADSETHOOK -> return PlayerKeyAction.TOGGLE_PLAY
        KeyEvent.KEYCODE_MEDIA_PLAY -> return PlayerKeyAction.PLAY
        KeyEvent.KEYCODE_MEDIA_PAUSE -> return PlayerKeyAction.PAUSE
        KeyEvent.KEYCODE_MEDIA_FAST_FORWARD ->
            return if (seekable) PlayerKeyAction.SEEK_FORWARD else PlayerKeyAction.NONE
        KeyEvent.KEYCODE_MEDIA_REWIND ->
            return if (seekable) PlayerKeyAction.SEEK_BACK else PlayerKeyAction.NONE
        KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_MEDIA_NEXT ->
            return if (canZap) PlayerKeyAction.CHANNEL_NEXT else PlayerKeyAction.NONE
        KeyEvent.KEYCODE_CHANNEL_DOWN, KeyEvent.KEYCODE_MEDIA_PREVIOUS ->
            return if (canZap) PlayerKeyAction.CHANNEL_PREVIOUS else PlayerKeyAction.NONE
        KeyEvent.KEYCODE_MENU, KeyEvent.KEYCODE_SETTINGS -> return PlayerKeyAction.OPEN_SETTINGS
        KeyEvent.KEYCODE_INFO, KeyEvent.KEYCODE_GUIDE -> return PlayerKeyAction.OPEN_INFO
    }
    if (navigating) return PlayerKeyAction.NONE
    return when (keyCode) {
        KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER ->
            PlayerKeyAction.SHOW_CONTROLS
        KeyEvent.KEYCODE_DPAD_LEFT ->
            if (seekable) PlayerKeyAction.SEEK_BACK
            else if (canZap) PlayerKeyAction.OPEN_CHANNELS
            else PlayerKeyAction.SHOW_CONTROLS
        KeyEvent.KEYCODE_DPAD_RIGHT ->
            if (seekable) PlayerKeyAction.SEEK_FORWARD else PlayerKeyAction.SHOW_CONTROLS
        KeyEvent.KEYCODE_DPAD_UP ->
            if (canZap) PlayerKeyAction.CHANNEL_NEXT else PlayerKeyAction.SHOW_CONTROLS
        KeyEvent.KEYCODE_DPAD_DOWN ->
            if (canZap) PlayerKeyAction.CHANNEL_PREVIOUS else PlayerKeyAction.SHOW_CONTROLS
        else -> PlayerKeyAction.NONE
    }
}

/** Algarismo da tecla, na fileira de números ou no teclado numérico; `null` para as outras. */
fun channelDigit(keyCode: Int): Int? = when (keyCode) {
    in KeyEvent.KEYCODE_0..KeyEvent.KEYCODE_9 -> keyCode - KeyEvent.KEYCODE_0
    in KeyEvent.KEYCODE_NUMPAD_0..KeyEvent.KEYCODE_NUMPAD_9 -> keyCode - KeyEvent.KEYCODE_NUMPAD_0
    else -> null
}

/**
 * Passo da busca conforme a tecla é segurada: `repeatCount` cresce a cada
 * repetição do sistema (~20 por segundo), e o passo dobra a cada 10
 * repetições até o teto.
 */
fun seekStepMs(repeatCount: Int): Long {
    val doublings = (repeatCount.coerceAtLeast(0) / 10).coerceAtMost(3)
    return (PLAYER_SEEK_STEP_MS shl doublings).coerceAtMost(PLAYER_SEEK_MAX_STEP_MS)
}

/**
 * O grupo da grade é o canal tocando? Aberto por "Continue assistindo" ou
 * favoritos, o canal chega como grupo de uma variante só, com a chave igual
 * ao id da variante, e não ao nome-base da grade (visto na caixa).
 */
internal fun isSameChannel(candidate: ChannelGroup, current: ChannelGroup): Boolean =
    candidate.key == current.key || candidate.variants.any { it.id == current.primary.id }

/**
 * Lista de zapping: a categoria mais específica (a menor) em que o canal
 * atual está, na ordem da grade e sem repetir. Um canal aparece também nas
 * categorias amplas; na caixa, zapear o Record News pela primeira que o
 * continha andava por 14 mil canais em vez dos de notícias. Vazia quando o
 * canal não está em nenhuma categoria ou é VOD (filme e episódio não se
 * "zapeiam").
 */
fun zapCandidates(groupsByCategory: Map<String, List<ChannelGroup>>?, current: ChannelGroup): List<ChannelGroup> {
    if (groupsByCategory == null || current.primary.id.startsWith("vod:")) return emptyList()
    val containing = groupsByCategory.filterValues { list -> list.size >= 2 && list.any { isSameChannel(it, current) } }
    // "Em Destaque" é uma vitrine de poucos canais de vários temas: por ser a
    // menor, prendia nela quem abria um canal pela tela inicial.
    val category = (containing - ChannelIndexClient.FEATURED_CATEGORY).ifEmpty { containing }.values
        .minByOrNull { it.size }
        ?: return emptyList()
    val list = category.asSequence()
        .filter { !it.primary.id.startsWith("vod:") }
        .distinctBy { it.key }
        .toList()
    return if (list.size < 2) emptyList() else list
}

/** Posição do canal tocando na lista de zapping, ou -1. */
fun zapIndex(list: List<ChannelGroup>, current: ChannelGroup): Int = list.indexOfFirst { isSameChannel(it, current) }

/** Próximo canal do zapping, dando a volta nas pontas; `null` sem lista. */
fun zapTarget(list: List<ChannelGroup>, current: ChannelGroup, delta: Int): ChannelGroup? {
    if (list.size < 2) return null
    val index = zapIndex(list, current)
    if (index < 0) return null
    return list[Math.floorMod(index + delta, list.size)]
}
