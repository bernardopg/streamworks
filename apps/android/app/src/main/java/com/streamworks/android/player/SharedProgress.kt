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

private fun JsonObject.number(name: String) = (get(name) as? JsonPrimitive)?.takeUnless { it.isString }?.doubleOrNull
private fun JsonObject.flag(name: String) = (get(name) as? JsonPrimitive)?.takeUnless { it.isString }?.booleanOrNull == true
private fun JsonObject.text(name: String) = (get(name) as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull.orEmpty()
internal val JsonObject.stamp get() = number("updated_at")?.toLong() ?: 0L
private fun JsonObject.ids() = (get("ids") as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull }
internal val JsonObject.durationMs get() = ((number("duration") ?: 0.0) * 1000).roundToLong()
internal val JsonObject.point get() = if (flag("finished") || flag("deleted")) 0L
    else ((number("position") ?: 0.0) * 1000).roundToLong()

private val limits = mapOf("title" to 200, "series_title" to 200, "series_id" to 200, "addon_type" to 40, "imdb" to 16, "logo" to 400)
private val control = Regex("[\\x00-\\x1f\\x7f]")
private val imdb = Regex("tt[0-9]{5,12}")

/** Mesma lista de campos de watch_progress.clean_record. Nunca copiar o objeto recebido. */
internal fun JsonObject.cleanProgress(): JsonObject? {
    if ((number("updated_at") ?: -1.0) !in 0.0..1e15) return null
    if (flag("deleted")) return buildJsonObject {
        put("updated_at", stamp)
        put("deleted", true)
    }
    if ((number("duration") ?: 0.0) !in 1.0..604800.0 || (number("position") ?: -1.0) !in 0.0..604800.0) return null
    val raw = this
    return buildJsonObject {
        put("updated_at", raw.stamp)
        put("position", raw.getValue("position"))
        put("duration", raw.getValue("duration"))
        put("finished", raw.flag("finished"))
        val kind = raw.text("kind")
        if (kind in listOf("movie", "episode", "recording")) put("kind", kind)
        for ((field, limit) in limits) {
            val value = raw.text(field)
            if (value.isEmpty()) continue
            when (field) {
                "logo" -> {
                    if (value.length > limit) continue
                    val uri = runCatching { java.net.URI(value) }.getOrNull() ?: continue
                    if (uri.scheme !in listOf("https", "http") || uri.host == null ||
                        uri.userInfo != null || uri.query != null || uri.fragment != null) continue
                }
                "series_id", "addon_type" -> if (!safeId(value)) continue
                "imdb" -> if (!imdb.matches(value)) continue
            }
            put(field, control.replace(value, " ").take(limit).dropLastWhile { it.isHighSurrogate() })
        }
        for (field in listOf("season", "episode", "tmdb")) {
            val value = raw.number(field) ?: continue
            if (value in 0.0..1e9) put(field, value.toLong())
        }
        val ids = raw.ids().filter(::safeId).take(6)
        if (ids.isNotEmpty()) put("ids", JsonArray(ids.map(::JsonPrimitive)))
    }
}

private fun safeId(id: String) = id.length in 1..256 && "://" !in id && !control.containsMatchIn(id)

internal fun cleanProgressMap(records: JsonObject) = buildJsonObject {
    for ((key, value) in records) {
        if (safeId(key)) (value as? JsonObject)?.cleanProgress()?.let { put(key, it) }
    }
}

/** Mesma ordem total do Hub e de watch_progress._order, inclusive texto UTF-16. */
internal val progressOrder = compareBy<JsonObject>(
    { it.stamp }, { it.flag("deleted") }, { it.flag("finished") },
    { it.number("position") ?: 0.0 }, { it.number("duration") ?: 0.0 },
    { it.number("season") ?: -1.0 }, { it.number("episode") ?: -1.0 }, { it.number("tmdb") ?: -1.0 },
    { it.text("kind") }, { it.text("series_id") }, { it.text("addon_type") }, { it.text("imdb") },
    { it.ids().joinToString("\n") }, { it.text("title") }, { it.text("series_title") }, { it.text("logo") },
)

/**
 * Uma entrada por título em cada servidor. A marca de envio
 * pendente muda na mesma edição que a posição. Só a sincronização varre o mapa.
 */
internal class SharedProgress(private val prefs: SharedPreferences, val server: String? = null) {
    private fun record(id: String) = prefs.getString(RECORD + id, null)?.let { Json.parseToJsonElement(it).jsonObject.cleanProgress() }

    fun latest(keys: List<String>): JsonObject? = keys.mapNotNull(::progressId).distinct()
        .flatMap { id -> listOfNotNull(record(id), prefs.getString(ALIAS + id, null)?.let(::record)) }
        .maxWithOrNull(progressOrder)

    /**
     * Todas as fontes já ligadas a este título, seguindo as listas nos dois
     * sentidos: A guarda B, B guarda C, e C sozinha não sabe de A. Varre o
     * mapa inteiro, então só a exclusão usa.
     */
    private fun sameTitle(start: Collection<String>): Set<String> {
        val links = mutableMapOf<String, MutableSet<String>>()
        fun link(left: String, right: String) {
            links.getOrPut(left, ::mutableSetOf).add(right)
            links.getOrPut(right, ::mutableSetOf).add(left)
        }
        for ((key, value) in prefs.all) {
            if (key.startsWith(ALIAS) && value is String) link(key.removePrefix(ALIAS), value)
            if (key.startsWith(RECORD)) key.removePrefix(RECORD).let { id ->
                record(id)?.ids().orEmpty().mapNotNull(::progressId).forEach { link(id, it) }
            }
        }
        val found = start.toMutableSet()
        val queue = ArrayDeque(start)
        while (queue.isNotEmpty()) links[queue.removeFirst()].orEmpty().forEach { if (found.add(it)) queue.add(it) }
        return found
    }

    /** [previous] é o ponto que este armazenamento ainda não tem: ajuda a decidir, mas não conta como gravado. */
    fun save(id: String, position: Long, duration: Long, now: Long, aliases: List<String>, previous: JsonObject? = null): Boolean = synchronized(prefs) {
        if (duration !in 1000..604800000L || position !in 0..604800000L) return false
        val sources = (listOf(id) + aliases).mapNotNull(::progressId).distinct()
        val own = latest(sources)
        val known = listOfNotNull(own, previous).maxWithOrNull(progressOrder)
        val related = (sources + sources.mapNotNull { prefs.getString(ALIAS + it, null) } +
            known?.ids().orEmpty().mapNotNull(::progressId)).distinct().filter { it != id }
        if (duration < 600000 && duration < (known?.durationMs ?: 0) / 2) return false
        val finished = position >= duration * 0.95
        val deleted = !finished && position < 5000
        if (deleted && (known == null || known.point == 0L)) return false
        if (finished && own?.flag("finished") == true) return false
        if (own?.point == position && own.durationMs == duration && !deleted && !finished) return false
        // A exclusão vale para o título: alcança todas as fontes e passa da
        // data de cada uma, senão a mais nova sobreviveria em outro aparelho.
        val targets = if (deleted) sameTitle(related + id) else setOf(id)
        val newest = (targets.mapNotNull(::record) + listOfNotNull(known)).maxOfOrNull { it.stamp } ?: 0
        val next = buildJsonObject {
            put("updated_at", maxOf(now, newest + 1))
            if (deleted) put("deleted", true) else {
                known?.forEach { (key, value) -> if (key in limits || key in METADATA) put(key, value) }
                put("position", position / 1000.0)
                put("duration", duration / 1000.0)
                put("finished", finished)
                if (id.startsWith("addon:")) put("kind", id.split(':', limit = 3)[1])
                val ids = related.take(6)
                if (ids.isNotEmpty()) put("ids", JsonArray(ids.map(::JsonPrimitive)))
            }
        }
        prefs.edit {
            // A lápide não leva ids. Cada fonte precisa de sua própria marca.
            for (key in targets) {
                putString(RECORD + key, next.toString())
                if (server != "") putBoolean(DIRTY + key, true)
            }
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
            val local = (snapshot[RECORD + id] as? String)?.let { Json.parseToJsonElement(it).jsonObject.cleanProgress() }
            val remote = (records[id] as? JsonObject)?.cleanProgress()
            if (sent != null && local != sent[id]) continue
            if (sent == null && local != null && remote != null && progressOrder.compare(local, remote) > 0) continue
            // Podado: fica local até nova reprodução.
            val accepted = remote ?: local?.takeIf { sent != null } ?: continue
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
        if (changed) {
            changes.update { it + 1 }
            prune()
        }
    }

    fun pending(): JsonObject {
        val snapshot = prefs.all
        return buildJsonObject {
            for ((key, dirty) in snapshot) {
                if (dirty != true || !key.startsWith(DIRTY)) continue
                val id = key.removePrefix(DIRTY)
                val raw = snapshot[RECORD + id] as? String ?: continue
                Json.parseToJsonElement(raw).jsonObject.cleanProgress()?.let { put(id, it) }
            }
        }
    }

    /** Executada em IO pela sincronização, inclusive no modo sem servidor. */
    fun prune() {
        val snapshot = prefs.all
        val keys = snapshot.keys.filter { it.startsWith(RECORD) }
        if (keys.size <= MAX_TITLES) return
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
        private val METADATA = setOf("kind", "season", "episode", "tmdb")
    }
}
