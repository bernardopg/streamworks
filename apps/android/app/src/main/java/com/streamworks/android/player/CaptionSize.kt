package com.streamworks.android.player

import android.content.Context
import androidx.compose.runtime.mutableStateOf
import com.streamworks.android.data.AddonPreferences

/**
 * Tamanho das legendas. Fica no processo, e não só na preferência, para a
 * mudança na folha de ajustes aparecer na hora no vídeo que está atrás dela.
 */
internal enum class CaptionSize(val key: String, val label: String, val scale: Float) {
    SMALL("s", "Pequena", 0.75f),
    MEDIUM("m", "Média", 1f),
    LARGE("l", "Grande", 1.4f);

    companion object {
        private val chosen = mutableStateOf<CaptionSize?>(null)

        fun of(key: String): CaptionSize = entries.firstOrNull { it.key == key } ?: MEDIUM

        fun current(context: Context): CaptionSize = chosen.value ?: of(AddonPreferences(context).subtitleSize)

        fun choose(context: Context, size: CaptionSize) {
            AddonPreferences(context).subtitleSize = size.key
            chosen.value = size
        }
    }
}
