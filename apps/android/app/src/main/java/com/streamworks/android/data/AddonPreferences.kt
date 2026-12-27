package com.streamworks.android.data

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit

/**
 * ADD-06: preferências dos streams de addon, no aparelho.
 *
 * - Áudio: `dub` ou `leg` vem antes dentro da mesma qualidade (o servidor
 *   ordena com `?audio=`).
 * - `bingeGroup`: o grupo do stream que tocou o último episódio de cada série;
 *   no episódio seguinte o stream do mesmo grupo vem primeiro (`?binge=`).
 */
class AddonPreferences(private val prefs: SharedPreferences) {
    constructor(context: Context) : this(context.getSharedPreferences("streamworks_addon_prefs", Context.MODE_PRIVATE))

    /** Standalone: addons, listas e streams na rede da casa ou no tailnet (http e IP privado). */
    var allowLocal: Boolean
        get() = prefs.getBoolean(ALLOW_LOCAL, false)
        set(value) = prefs.edit { putBoolean(ALLOW_LOCAL, value) }

    var audio: String
        get() = prefs.getString(AUDIO, "").orEmpty().takeIf { it in AUDIO_CHOICES } ?: ""
        set(value) = prefs.edit { putString(AUDIO, value.takeIf { it in AUDIO_CHOICES } ?: "") }

    /** Língua da última legenda ligada; a próxima liga nela, se o título tiver. */
    var subtitleLanguage: String
        get() = prefs.getString(SUBTITLE, "").orEmpty()
        set(value) = prefs.edit { putString(SUBTITLE, value.take(16)) }

    /** Tamanho das legendas no player: `s`, `m` ou `l`. */
    var subtitleSize: String
        get() = prefs.getString(SUBTITLE_SIZE, "").orEmpty()
        set(value) = prefs.edit { putString(SUBTITLE_SIZE, value) }

    fun bingeGroup(series: String): String = prefs.getString(BINGE + series, "").orEmpty()

    fun rememberBingeGroup(series: String, group: String, now: Long = System.currentTimeMillis()) {
        if (series.isBlank() || group.isBlank()) return
        prefs.edit {
            putString(BINGE + series, group)
            putLong(BINGE_AT + series, now)
            // Só as séries mais recentes ficam lembradas.
            val stale = prefs.all.keys.filter { it.startsWith(BINGE_AT) && it != BINGE_AT + series }
                .sortedByDescending { prefs.getLong(it, 0) }
                .drop(MAX_SERIES - 1)
            stale.forEach { key -> remove(key); remove(BINGE + key.removePrefix(BINGE_AT)) }
        }
    }

    companion object {
        val AUDIO_CHOICES = listOf("", "dub", "leg")
        const val MAX_SERIES = 100
        private const val AUDIO = "audio"
        private const val ALLOW_LOCAL = "allow_local"
        private const val SUBTITLE = "subtitle_lang"
        private const val SUBTITLE_SIZE = "subtitle_size"
        private const val BINGE = "binge:"
        private const val BINGE_AT = "binge_at:"
    }
}

/** Rótulo da preferência de áudio. */
fun audioPreferenceLabel(value: String): String = when (value) {
    "dub" -> "Dublado"
    "leg" -> "Legendado"
    else -> "Indiferente"
}

/** Primeira legenda ao ligar: a da língua preferida, quando o título tem; senão a primeira. */
fun captionStart(languages: List<String>, preferred: String): Int =
    languages.indexOfFirst { preferred.isNotBlank() && it.equals(preferred, ignoreCase = true) }.coerceAtLeast(0)

/**
 * Próxima legenda do botão do player: desligada, a de [start], as seguintes
 * (dando a volta) e desligada de novo depois da última. `current` é o índice da
 * legenda ligada, ou `null`. O [start] é fixado ao ligar: a preferência gravada
 * no meio da volta não muda onde ela termina.
 */
fun nextCaption(size: Int, current: Int?, start: Int): Int? = when {
    size <= 0 -> null
    current == null -> start.coerceIn(0, size - 1)
    else -> ((current + 1) % size).takeIf { it != start.coerceIn(0, size - 1) }
}
