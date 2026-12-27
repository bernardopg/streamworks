package com.streamworks.android.data

/**
 * PIPE-08: o que aconteceu entre a primeira imagem e o fim da reprodução, com
 * a mesma conta do Hub (`apps/hub/src/renderer/src/lib/watchMeter.ts`).
 *
 * O relógio só anda enquanto o usuário quer ver o vídeo. [WatchState.IDLE]
 * (pausa, salto, tela de erro) não soma nada: a espera ali não é da
 * transmissão. Antes da primeira imagem nada conta; a demora da abertura já é
 * o `startup_ms`.
 */
enum class WatchState { PLAYING, STALLED, IDLE }

data class WatchSummary(val watchedMs: Long, val stalledMs: Long, val stalls: Int, val switches: Int)

class WatchMeter(private val clock: () -> Long) {
    private var state: WatchState? = null
    private var since = 0L
    private var watched = 0L
    private var stalled = 0L
    private var stalls = 0
    private var switches = 0

    // Espera desde a última imagem. Uma queda passa por vários estados do
    // player (parado, trocando, carregando) e é uma travada só.
    private var waiting = 0L

    fun set(next: WatchState) {
        if (next == state || (state == null && next != WatchState.PLAYING)) return
        settle()
        if (next == WatchState.PLAYING) closeStall()
        state = next
    }

    /** O player trocou de fonte por conta própria, também durante a abertura. */
    fun switched() {
        switches++
    }

    /** Encerra e devolve o resumo, uma vez só; `null` se nunca houve imagem. */
    fun finish(): WatchSummary? {
        if (state == null) return null
        settle()
        closeStall()
        state = null
        return WatchSummary(watched, stalled, stalls, switches)
    }

    private fun settle() {
        val now = clock()
        val spent = (now - since).coerceAtLeast(0)
        since = now
        when (state) {
            WatchState.PLAYING -> watched += spent
            WatchState.STALLED -> waiting += spent
            else -> Unit
        }
    }

    private fun closeStall() {
        // Parada que ninguém percebe conta como vídeo andando.
        if (waiting >= MIN_STALL_MS) {
            stalls++
            stalled += waiting
        } else watched += waiting
        waiting = 0
    }

    companion object {
        /** O mesmo limite que faz o Hub avisar que está carregando. */
        const val MIN_STALL_MS = 400L
    }
}

/** O estado do player visto por quem assiste. */
fun watchState(playing: Boolean, playWhenReady: Boolean, recovering: Boolean, afterSeek: Boolean, buffering: Boolean): WatchState = when {
    playing -> WatchState.PLAYING
    !playWhenReady -> WatchState.IDLE
    recovering -> WatchState.STALLED
    buffering && !afterSeek -> WatchState.STALLED
    else -> WatchState.IDLE
}
