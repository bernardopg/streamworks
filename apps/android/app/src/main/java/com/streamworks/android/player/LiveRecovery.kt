package com.streamworks.android.player

/** O que o player precisa fazer com um canal ao vivo agora. */
internal sealed interface LiveStep {
    data object None : LiveStep

    /** Abrir de novo a mesma fonte, na borda do ao vivo, depois de [delayMs]. */
    data class Reopen(val delayMs: Long) : LiveStep

    /** Saltar para a borda sem reabrir a conexão. */
    data object ToLiveEdge : LiveStep

    /** Mudar a velocidade para gastar (ou parar de gastar) o atraso acumulado. */
    data class Speed(val value: Float) : LiveStep

    /** Esta fonte não volta a tempo: outra fonte, ou a tela de erro. */
    data object GiveUp : LiveStep
}

/**
 * Leitura do player num instante. Tempos em ms; [UNKNOWN] quando o Media3 não
 * sabe (duração de um TS contínuo, janela de quem não é HLS nem DASH).
 */
internal data class LiveSample(
    val buffering: Boolean,
    val playWhenReady: Boolean,
    val positionMs: Long,
    val bufferedMs: Long,
    val liveWindow: Boolean = false,
    val durationMs: Long = UNKNOWN,
    val defaultPositionMs: Long = UNKNOWN,
) {
    companion object { const val UNKNOWN = -1L }
}

/** Canal que saiu do ar: quando a imagem parou e se antes ela durou o bastante. */
internal data class LiveDrop(val atMs: Long, val stable: Boolean)

/**
 * Decide como um canal ao vivo volta depois de uma queda, para qualquer formato
 * (HLS, DASH, MPEG-TS, progressivo). Sem Android nem Media3: o
 * [PlaybackController] traduz os eventos e executa o passo.
 *
 * A ordem é a mais curta que costuma resolver: reabrir a mesma fonte na hora,
 * insistir por poucos segundos e, havendo outra fonte, trocar. Sem outra, segue
 * tentando com espera crescente, porque painel que reinicia volta em segundos
 * (SporTV na caixa MXQ, 2026-12-25: a origem fechou o HLS e já transmitia de
 * novo, mas o app ficou parado no último quadro).
 */
internal class LiveRecovery {
    /** A fonte atual já mostrou vídeo; antes disso vale o prazo de abertura da tela. */
    var hasPlayed = false
        private set

    /** Há uma queda em curso: a tela mostra "carregando", não erro. */
    var recovering = false
        private set

    // Arquivo com fim no catálogo ao vivo (programa gravado): terminar é normal.
    var finite = false
        private set
    private var kindKnown = false
    private var sawLive = false
    /** A última chamada a [failed] tirou o canal do ar; nulo se ele já estava fora. */
    var drop: LiveDrop? = null
        private set

    /** Quedas seguidas sem [STABLE_MS] de vídeo entre elas. */
    var failures = 0
        private set
    private var downSince = NEVER
    private var bufferingSince = NEVER
    private var playingSince = NEVER
    private var lastPosition = NEVER
    private var lastAdvance = NEVER
    private val recent = ArrayDeque<Long>()
    private var fast = false
    // Quem assiste pausou ou voltou no tempo: o atraso é escolha, não defeito.
    private var held = false

    /** Outra fonte ou outro canal. */
    fun begin() {
        hasPlayed = false
        recovering = false
        finite = false
        kindKnown = false
        sawLive = false
        failures = 0
        downSince = NEVER
        recent.clear()
        reopened()
    }

    /** A mesma fonte foi aberta de novo; as contagens de queda continuam. */
    fun reopened() {
        bufferingSince = NEVER
        playingSince = NEVER
        lastPosition = NEVER
        lastAdvance = NEVER
        fast = false
        held = false
    }

    fun hold() { held = true }

    /**
     * A fonte reabriu com fim marcado, mas era ao vivo: a transmissão continua
     * encerrada na origem. Tocá-la repetiria os últimos segundos a cada tentativa.
     */
    fun endedAtOrigin(sample: LiveSample): Boolean =
        recovering && sawLive && !sample.liveWindow && sample.durationMs >= 0

    /** O player ficou pronto. Pode pedir o salto para a borda. */
    fun ready(now: Long, sample: LiveSample): LiveStep {
        if (!kindKnown) {
            kindKnown = true
            finite = !sample.liveWindow && sample.durationMs >= FINITE_MIN_MS
        }
        if (sample.liveWindow) sawLive = true
        val rebuffered = hasPlayed && !recovering && bufferingSince != NEVER
        hasPlayed = true
        recovering = false
        bufferingSince = NEVER
        lastAdvance = now
        lastPosition = sample.positionMs
        if (playingSince == NEVER) playingSince = now
        // Já houve interrupção: o salto não custa mais nada a quem assiste, e sem
        // ele cada travada somaria atraso até o fim da janela.
        return if (rebuffered && !held && behind(sample) > JUMP_BEHIND_MS) LiveStep.ToLiveEdge else LiveStep.None
    }

    /** Fim da transmissão, erro ou travamento, com a imagem parada desde [stoppedAt]. */
    fun failed(now: Long, hasAlternative: Boolean, stoppedAt: Long = now): LiveStep {
        drop = null
        if (finite) return LiveStep.None
        if (playingSince != NEVER) drop = LiveDrop(stoppedAt, stoppedAt - playingSince >= STABLE_MS)
        if (drop?.stable == true) {
            failures = 0
            downSince = NEVER
        }
        if (downSince == NEVER) downSince = now
        failures += 1
        recent.addLast(now)
        while (now - recent.first() > FLAP_WINDOW_MS) recent.removeFirst()
        playingSince = NEVER
        val down = now - downSince
        val giveUp = when {
            // Nunca tocou: quem decide é a tela de erro, sem espera longa.
            !hasPlayed -> failures > MAX_OPEN_FAILURES
            hasAlternative -> failures > MAX_FAILURES || down > SWITCH_AFTER_MS || recent.size > MAX_FLAPS
            else -> down > PERSIST_MS
        }
        if (giveUp) {
            recovering = false
            return LiveStep.GiveUp
        }
        recovering = true
        if (down > LATE_MS) return LiveStep.Reopen(LATE_DELAY_MS)
        return LiveStep.Reopen(DELAYS_MS[(failures - 1).coerceAtMost(DELAYS_MS.lastIndex)])
    }

    /** Chamado a cada segundo com o canal na tela. */
    fun tick(now: Long, sample: LiveSample, hasAlternative: Boolean): LiveStep {
        if (finite) return LiveStep.None
        if (!sample.playWhenReady) {
            bufferingSince = NEVER
            lastAdvance = NEVER
            return LiveStep.None
        }
        if (sample.buffering) {
            lastAdvance = NEVER
            if (bufferingSince == NEVER) bufferingSince = now
            // A primeira abertura tem o prazo próprio da tela do player.
            if (!hasPlayed && !recovering) return LiveStep.None
            val limit = if (recovering && !hasAlternative) SLOW_REOPEN_MS else STALL_MS
            return if (now - bufferingSince >= limit) failed(now, hasAlternative, bufferingSince) else LiveStep.None
        }
        bufferingSince = NEVER
        if (sample.positionMs != lastPosition || lastAdvance == NEVER) {
            lastPosition = sample.positionMs
            lastAdvance = now
        } else if (now - lastAdvance >= STALL_MS) {
            return failed(now, hasAlternative, lastAdvance)
        }
        return chase(sample)
    }

    private fun chase(sample: LiveSample): LiveStep {
        val excess: Long
        if (sample.liveWindow) {
            excess = behind(sample)
            if (held && excess <= 0) held = false
        } else {
            // Duração conhecida é arquivo: buffer cheio ali não é atraso.
            if (sample.durationMs >= 0) return LiveStep.None
            // MPEG-TS contínuo não tem janela: o buffer é o atraso. A origem
            // manda até ~20 s de cache ao abrir.
            excess = sample.bufferedMs - TS_KEEP_MS
        }
        val wanted = when {
            held -> false
            fast -> excess > 0 && sample.bufferedMs > MIN_BUFFER_MS
            else -> excess > CHASE_BEHIND_MS && sample.bufferedMs > MIN_BUFFER_MS + CHASE_BEHIND_MS / 2
        }
        if (wanted == fast) return LiveStep.None
        fast = wanted
        return LiveStep.Speed(if (wanted) CHASE_SPEED else 1f)
    }

    /**
     * Atraso além do ponto em que o Media3 começaria a tocar agora. A janela
     * anda um segmento por vez, então até um segmento de diferença é normal.
     */
    private fun behind(sample: LiveSample): Long {
        if (!sample.liveWindow || sample.defaultPositionMs < 0 || sample.durationMs < 0) return 0
        val segment = (sample.durationMs - sample.defaultPositionMs).coerceAtLeast(0) / DEFAULT_SEGMENTS
        return sample.defaultPositionMs - segment - sample.positionMs
    }

    companion object {
        private const val NEVER = Long.MIN_VALUE

        /** Três segmentos da borda, a posição inicial do HLS no Media3. */
        private const val DEFAULT_SEGMENTS = 3
        private const val FINITE_MIN_MS = 10 * 60_000L
        internal const val STALL_MS = 8_000L
        private const val SLOW_REOPEN_MS = 15_000L
        internal const val STABLE_MS = 15_000L
        internal const val SWITCH_AFTER_MS = 8_000L
        internal const val PERSIST_MS = 10 * 60_000L
        internal const val MAX_FAILURES = 3
        private const val MAX_OPEN_FAILURES = 3
        internal const val MAX_FLAPS = 6
        internal const val FLAP_WINDOW_MS = 120_000L
        private const val JUMP_BEHIND_MS = 4_000L
        private const val CHASE_BEHIND_MS = 4_000L
        private const val TS_KEEP_MS = 6_000L
        private const val MIN_BUFFER_MS = 4_000L
        internal const val CHASE_SPEED = 1.05f
        internal val DELAYS_MS = longArrayOf(0, 500, 1_500, 3_000)
        internal const val LATE_MS = 120_000L
        internal const val LATE_DELAY_MS = 5_000L
    }
}
