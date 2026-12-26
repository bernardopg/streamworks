package com.streamworks.android.ui

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.player.playbackHash

// Seis horas cobrem várias tentativas na mesma sessão sem punir uma pane até o dia seguinte.
private const val REST_MS = 6 * 60 * 60 * 1000L
private const val GOOD_MS = 30 * 24 * 60 * 60 * 1000L
private const val LIMIT = 256

/** Um horário por par título/fonte. O histórico pode dar à fonte o id do título, por isso usamos o hash da URL. */
internal class VodSourceHistory(
    private val prefs: SharedPreferences,
    private val now: () -> Long = System::currentTimeMillis,
) {
    constructor(context: Context) : this(context.getSharedPreferences("streamworks_vod_sources", Context.MODE_PRIVATE))

    private fun fresh(key: String, at: Long, time: Long): Boolean =
        time - at in 0 until (if (key.startsWith("ok.")) GOOD_MS else REST_MS)

    private fun record(title: String, url: String, success: Boolean) {
        val time = now()
        val prefix = playbackHash(title) + "."
        val pair = prefix + playbackHash(url)
        val key = if (success) "ok.$pair" else "bad.$pair"
        val entries = prefs.all
        val keep = entries.entries.filter { (name, date) ->
            date is Long && fresh(name, date, time) && name != "bad.$pair" && name != "ok.$pair" &&
                !(success && name.startsWith("ok.$prefix"))
        }.sortedByDescending { it.value as Long }.take(LIMIT - 1).mapTo(HashSet()) { it.key }
        prefs.edit {
            for (name in entries.keys) if (name !in keep) remove(name)
            putLong(key, time)
        }
    }

    fun failed(title: String, url: String, online: Boolean) {
        if (online) record(title, url, success = false)
    }

    fun advanced(title: String, url: String, start: Long, position: Long) {
        if (position > start) record(title, url, success = true)
    }

    /** Se a URL salva falhou ou outra tocou depois, vale aguardar a lista atual antes de abrir. */
    fun needsRefresh(group: ChannelGroup): Boolean {
        val prefix = playbackHash(group.key) + "."
        val pair = prefix + playbackHash(group.primary.url)
        val time = now()
        return prefs.all.any { (key, date) ->
            date is Long && fresh(key, date, time) &&
                (key == "bad.$pair" || (key.startsWith("ok.$prefix") && key != "ok.$pair"))
        }
    }

    fun ordered(group: ChannelGroup): ChannelGroup {
        if (!SourceChoice.isTitle(group)) return group
        val time = now()
        val prefix = playbackHash(group.key) + "."
        fun recent(key: String) = prefs.contains(key) && fresh(key, prefs.getLong(key, 0), time)
        val sources = SourceChoice.playable(group)
        val ranks = sources.map {
            val pair = prefix + playbackHash(it.url)
            when {
                recent("ok.$pair") -> 0
                recent("bad.$pair") -> 2
                else -> 1
            }
        }
        val sorted = sources.indices.sortedBy { ranks[it] }.map { sources[it] }
        val first = sorted.first()
        return group.copy(
            primary = first, quality = first.quality, variants = sorted, variant_count = sorted.size,
            allVodSourcesFailed = ranks.all { it == 2 },
        )
    }
}
