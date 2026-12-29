package com.streamworks.android.player

import android.content.SharedPreferences
import androidx.core.content.edit
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.serialization.json.*
import kotlin.math.roundToLong

/** O addon usa "series" para buscar fontes, mas a chave compartilhada identifica o episódio. */
internal fun progressId(key: String): String? {
    val id = if (key.startsWith("addon:series:")) "addon:episode:" + key.removePrefix("addon:series:")
        else key.removePrefix("vod:")
    return id.takeIf {
        it.length <= 256 && "://" !in it && it.none(Char::isISOControl) &&
            (it.startsWith("vod_") || it.startsWith("addon:movie:") || it.startsWith("addon:episode:")) &&
            it.last() != ':'
    }
}

private fun JsonObject.number(name: String) = (get(name) as? JsonPrimitive)?.doubleOrNull
private fun JsonObject.flag(name: String) = (get(name) as? JsonPrimitive)?.booleanOrNull == true
private fun JsonObject.text(name: String) = (get(name) as? JsonPrimitive)?.contentOrNull.orEmpty()
internal val JsonObject.stamp get() = (get("updated_at") as? JsonPrimitive)?.longOrNull ?: 0L
private fun JsonObject.ids() = (get("ids") as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
internal val JsonObject.durationMs get() = ((number("duration") ?: 0.0) * 1000).roundToLong()
internal val JsonObject.point get() = if (flag("finished") || flag("deleted")) 0L
    else ((number("position") ?: 0.0) * 1000).roundToLong()

/** Mesma ordem total do Hub e de watch_progress._order, inclusive texto UTF-16. */
internal val progressOrder = compareBy<JsonObject>(
    { it.stamp }, { it.flag("deleted") }, { it.flag("finished") },
    { it.number("position") ?: 0.0 }, { it.number("duration") ?: 0.0 },
    { it.number("season") ?: -1.0 }, { it.number("episode") ?: -1.0 }, { it.number("tmdb") ?: -1.0 },
    { it.text("kind") }, { it.text("series_id") }, { it.text("addon_type") }, { it.text("imdb") },
    { it.ids().joinToString("\n") }, { it.text("title") }, { it.text("series_title") }, { it.text("logo") },
)

/**
 * Uma entrada por título, no mesmo arquivo do ponto local. A marca de envio
 * pendente muda na mesma edição que a posição. Só a sincronização varre o mapa.
 */
internal class SharedProgress(private val prefs: SharedPreferences) {
    private fun record(id: String) = prefs.getString(RECORD + id, null)?.let { Json.parseToJsonElement(it).jsonObject }

    fun latest(keys: List<String>): JsonObject? = keys.mapNotNull(::progressId).distinct()
        .flatMap { id -> listOfNotNull(record(id), prefs.getString(ALIAS + id, null)?.let(::record)) }
        .maxWithOrNull(progressOrder)

    fun save(id: String, position: Long, duration: Long, now: Long, aliases: List<String>): Boolean = synchronized(prefs) {
        if (duration !in 1000..604800000L || position !in 0..604800000L) return false
        val known = latest(listOf(id) + aliases)
        if (duration < 600000 && duration < (known?.durationMs ?: 0) / 2) return false
        val finished = position >= duration * 0.95
        val deleted = !finished && position < 5000
        if (deleted && (known == null || known.point == 0L)) return false
        if (finished && known?.flag("finished") == true) return false
        if (known?.point == position && known.durationMs == duration && !deleted && !finished) return false
        val next = buildJsonObject {
            put("updated_at", maxOf(now, (known?.stamp ?: 0) + 1))
            if (deleted) put("deleted", true) else {
                known?.forEach { (key, value) -> if (key !in MUTABLE_FIELDS) put(key, value) }
                put("position", position / 1000.0)
                put("duration", duration / 1000.0)
                put("finished", finished)
                if (id.startsWith("addon:")) put("kind", id.split(':', limit = 3)[1])
                val ids = (aliases.mapNotNull(::progressId) + known?.ids().orEmpty()).distinct().filter { it != id }.take(6)
                if (ids.isNotEmpty()) put("ids", JsonArray(ids.map(::JsonPrimitive)))
            }
        }
        prefs.edit {
            putString(RECORD + id, next.toString())
            putBoolean(DIRTY + id, true)
            next.ids().forEach { putString(ALIAS + it, id) }
        }
        changes.update { it + 1 }
        true
    }

    /** A resposta pode corrigir o relógio para trás. Só confirma a versão que saiu. */
    fun merge(records: JsonObject, sent: JsonObject? = null) {
        var changed = false
        val snapshot = prefs.all
        val writes = mutableMapOf<String, String>()
        val aliases = mutableMapOf<String, String>()
        for (id in sent?.keys ?: records.keys) {
            if (progressId(id) != id) continue
            val local = (snapshot[RECORD + id] as? String)?.let { Json.parseToJsonElement(it).jsonObject }
            val remote = records[id] as? JsonObject
            if (sent != null && local != sent[id]) continue
            if (sent == null && local != null && remote != null && progressOrder.compare(local, remote) > 0) continue
            // Podado: fica local até nova reprodução.
            val accepted = remote ?: local?.takeIf { sent != null } ?: continue
            if (accepted.stamp < 0 || !accepted.flag("deleted") &&
                ((accepted.number("duration") ?: 0.0) !in 1.0..604800.0 || (accepted.number("position") ?: -1.0) !in 0.0..604800.0)) continue
            if (accepted == local && snapshot[DIRTY + id] != true) continue
            writes[id] = accepted.toString()
            for (alias in accepted.ids().take(6)) {
                if (progressId(alias) == alias) aliases[alias] = id
            }
        }
        if (writes.isEmpty()) return
        synchronized(prefs) {
            prefs.edit {
                for ((id, value) in writes) {
                    if (prefs.getString(RECORD + id, null) != snapshot[RECORD + id]) continue
                    if (value != snapshot[RECORD + id]) {
                        putString(RECORD + id, value)
                        changed = true
                    }
                    remove(DIRTY + id)
                }
                for ((alias, id) in aliases) {
                    if (prefs.getString(ALIAS + alias, null) == snapshot[ALIAS + alias]) putString(ALIAS + alias, id)
                }
            }
        }
        if (changed) changes.update { it + 1 }
    }

    fun pending(): JsonObject {
        val snapshot = prefs.all
        val keys = snapshot.keys.filter { it.startsWith(RECORD) }
        // Normalmente só o filme em reprodução mudou. Não desserializar a
        // biblioteca inteira outra vez para montar o envio dele.
        if (keys.size <= MAX_TITLES) return buildJsonObject {
            for (key in keys) {
                val id = key.removePrefix(RECORD)
                if (snapshot[DIRTY + id] == true) put(id, Json.parseToJsonElement(snapshot[key] as String))
            }
        }
        val entries = keys.associateWith {
            Json.parseToJsonElement(snapshot[it] as String).jsonObject
        }
        val newest = entries.keys.sortedByDescending { entries.getValue(it).stamp }
        synchronized(prefs) {
            val expired = newest.drop(MAX_TITLES).map { it.removePrefix(RECORD) }.toSet()
            prefs.edit {
                for ((key, value) in snapshot) {
                    if (key.startsWith(ALIAS) && value is String && value in expired && prefs.getString(key, null) == value) remove(key)
                }
                for (key in newest.drop(MAX_TITLES)) if (prefs.getString(key, null) == snapshot[key]) {
                    remove(key)
                    remove(DIRTY + key.removePrefix(RECORD))
                }
            }
        }
        return buildJsonObject {
            for (key in newest.take(MAX_TITLES)) {
                val id = key.removePrefix(RECORD)
                if (snapshot[DIRTY + id] == true) put(id, entries.getValue(key))
            }
        }
    }

    companion object {
        val requests = MutableSharedFlow<Unit>(
            extraBufferCapacity = 1, onBufferOverflow = BufferOverflow.DROP_OLDEST,
        )
        private var nextSend = Long.MIN_VALUE
        fun request(flush: Boolean, time: Long = System.nanoTime() / 1_000_000): Boolean {
            if (flush || time >= nextSend) {
                nextSend = time + 20_000
                return requests.tryEmit(Unit)
            }
            return false
        }

        val changes = MutableStateFlow(0L)
        private const val MAX_TITLES = 1000
        private const val ALIAS = "alias:"
        private const val RECORD = "record:"
        private const val DIRTY = "dirty:"
        private val MUTABLE_FIELDS = setOf("updated_at", "position", "duration", "finished", "deleted", "url", "headers", "ids")
    }
}
