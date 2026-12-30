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

    /** Os títulos cuja lista de fontes cita [id]. A lápide não leva a lista: vale a que o título tinha antes dela. */
    private fun owners(id: String): Set<String> = prefs.getStringSet(OWNERS + id, null).orEmpty()

    /** O que distingue um título do outro. O primeiro valor conhecido fica. */
    private fun identity(records: Iterable<JsonObject?>, known: Map<String, JsonElement> = emptyMap()): Map<String, JsonElement> =
        records.fold(known) { all, record -> record?.filterKeys { it in IDENTITY }.orEmpty() + all }

    /** Episódios (ou tipos) diferentes não são o mesmo título, mesmo que uma lista antiga os ligue. */
    private fun JsonObject?.differs(identity: Map<String, JsonElement>) =
        this != null && identity.any { (field, value) -> get(field) != null && get(field) != value }

    /**
     * Registros dos títulos que têm [id] como fonte e combinam com [title]. Se
     * eles se contradizem, a fonte serve a mais de um título e não diz nada.
     */
    private fun owning(id: String, title: Map<String, JsonElement>): Map<String, JsonObject> {
        val own = record(id)
        val all = owners(id).mapNotNull { owner -> record(owner)?.let { owner to it } }.toMap()
            .filterValues { if (it.flag("deleted")) own == null else !it.differs(identity(listOf(own), title)) }
        return if (all.values.any { it.differs(identity(all.values)) }) emptyMap() else all
    }

    /** [linked] segue também as listas guardadas; sem ele valem só as [keys] que o catálogo deu. */
    fun latest(keys: List<String>, linked: Boolean = true): JsonObject? {
        val ids = keys.mapNotNull(::progressId).distinct()
        val own = ids.mapNotNull(::record)
        val title = identity(own)
        return (own + if (linked) ids.flatMap { owning(it, title).values } else emptyList()).maxWithOrNull(progressOrder)
    }

    /**
     * Todas as fontes já ligadas a este título, seguindo as listas nos dois
     * sentidos: A guarda B, B guarda C, e C sozinha não sabe de A. A identidade
     * vai junto: por uma fonte sem registro não se chega a outro episódio. Ela
     * começa pela do ponto que a tela mostrou, em [known].
     */
    private fun sameTitle(start: Collection<String>, known: Map<String, JsonElement>): Set<String> {
        val found = start.toMutableSet()
        val queue = ArrayDeque(found)
        var title = identity(found.map(::record), known)
        while (queue.isNotEmpty()) {
            val id = queue.removeFirst()
            for (other in record(id)?.ids().orEmpty().mapNotNull(::progressId) + owning(id, title).keys) {
                val next = record(other)
                if (next.differs(title) || !found.add(other)) continue
                title = identity(listOf(next), title)
                queue.add(other)
            }
        }
        return found
    }

    /** Mantém os dois sentidos do índice: a fonte que saiu da lista deixa de apontar para o título. */
    private fun SharedPreferences.Editor.relink(records: Map<String, JsonObject>) {
        val changed = mutableMapOf<String, MutableSet<String>>()
        fun edit(source: String) = changed.getOrPut(source) { owners(source).toMutableSet() }
        for ((id, record) in records) {
            if (record.flag("deleted")) continue
            val sources = record.ids().filter { progressId(it) == it }.toSet()
            val before = prefs.getStringSet(SOURCES + id, null).orEmpty()
            if (sources == before) continue
            for (source in before - sources) edit(source).remove(id)
            for (source in sources - before) edit(source).add(id)
            putSet(SOURCES + id, sources)
        }
        for ((source, ids) in changed) putSet(OWNERS + source, ids)
    }

    private fun SharedPreferences.Editor.putSet(key: String, value: Set<String>) {
        if (value.isEmpty()) remove(key) else putStringSet(key, value)
    }

    /**
     * [previous] é o ponto que este armazenamento ainda não tem: ajuda a decidir,
     * mas não conta como gravado. Vem de outro servidor ou de versão antiga, e
     * por isso só a posição dele vale, nunca as fontes que ele lista.
     */
    fun save(id: String, position: Long, duration: Long, now: Long, aliases: List<String>, previous: JsonObject? = null): Boolean = synchronized(prefs) {
        if (duration !in 1000..604800000L || position !in 0..604800000L) return false
        val sources = (listOf(id) + aliases).mapNotNull(::progressId).distinct()
        val own = latest(sources)
        val known = listOfNotNull(own, previous).maxWithOrNull(progressOrder)
        val title = identity(sources.map(::record) + own)
        val listed = own?.ids().orEmpty().mapNotNull(::progressId).filter { !record(it).differs(title) }
        val related = (sources + sources.flatMap { owning(it, title).keys } + listed).distinct().filter { it != id }
        if (duration < 600000 && duration < (known?.durationMs ?: 0) / 2) return false
        val finished = position >= duration * 0.95
        val deleted = !finished && position < 5000
        if (deleted && (known == null || known.point == 0L)) return false
        if (finished && own?.flag("finished") == true) return false
        if (own?.point == position && own.durationMs == duration && !deleted && !finished) return false
        val writes = if (deleted) {
            // A exclusão vale para o título: a lápide não leva ids, então cada
            // fonte tem a sua, acima da própria data. Uma data só para todas não
            // serve: o servidor corta a que está muito no futuro, e com ela
            // cairia a das outras.
            sameTitle(sources + listed + id, title).associateWith { key ->
                val last = maxOf(record(key)?.stamp ?: 0, if (key == id) previous?.stamp ?: 0 else 0)
                buildJsonObject {
                    put("updated_at", maxOf(now, last + 1))
                    put("deleted", true)
                }
            }
        } else mapOf(id to buildJsonObject {
            put("updated_at", maxOf(now, (known?.stamp ?: 0) + 1))
            own?.forEach { (key, value) -> if (key in limits || key in METADATA) put(key, value) }
            put("position", position / 1000.0)
            put("duration", duration / 1000.0)
            put("finished", finished)
            if (id.startsWith("addon:")) put("kind", id.split(':', limit = 3)[1])
            val ids = related.take(6)
            if (ids.isNotEmpty()) put("ids", JsonArray(ids.map(::JsonPrimitive)))
        })
        prefs.edit {
            for ((key, value) in writes) {
                putString(RECORD + key, value.toString())
                if (server != "") putBoolean(DIRTY + key, true)
            }
            relink(writes)
        }
        changes.update { it + 1 }
        true
    }

    /** A resposta pode corrigir o relógio para trás. Só confirma a versão que saiu. */
    fun merge(records: JsonObject, sent: JsonObject? = null) {
        var changed = false
        val snapshot = prefs.all
        val writes = mutableMapOf<String, JsonObject>()
        for (id in sent?.keys ?: records.keys) {
            if (progressId(id) != id) continue
            val local = (snapshot[RECORD + id] as? String)?.let { Json.parseToJsonElement(it).jsonObject.cleanProgress() }
            val remote = (records[id] as? JsonObject)?.cleanProgress()
            if (sent != null && local != sent[id]) continue
            if (sent == null && local != null && remote != null && progressOrder.compare(local, remote) > 0) continue
            // Podado: fica local até nova reprodução.
            val accepted = remote ?: local?.takeIf { sent != null } ?: continue
            if (accepted == local && snapshot[DIRTY + id] != true) continue
            writes[id] = accepted
        }
        if (writes.isEmpty()) return
        synchronized(prefs) {
            // Uma reprodução entrou no meio: nem o registro nem as ligações dele valem.
            val accepted = writes.filterKeys { prefs.getString(RECORD + it, null) == snapshot[RECORD + it] }
            prefs.edit {
                for ((id, record) in accepted) {
                    val value = record.toString()
                    if (value != snapshot[RECORD + id]) {
                        putString(RECORD + id, value)
                        changed = true
                    }
                    remove(DIRTY + id)
                }
                relink(accepted)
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
        // O que ainda não chegou ao servidor fica por último na fila de saída.
        val newest = entries.keys.sortedWith(
            compareByDescending<String> { snapshot[DIRTY + it.removePrefix(RECORD)] == true }
                .thenByDescending { entries.getValue(it).stamp },
        )
        synchronized(prefs) {
            // Só sai o que ninguém regravou desde a cópia, com as ligações dele.
            val expired = newest.drop(MAX_TITLES).filter { prefs.getString(it, null) == snapshot[it] }
                .map { it.removePrefix(RECORD) }.toSet()
            prefs.edit {
                val sources = expired.flatMap { prefs.getStringSet(SOURCES + it, null).orEmpty() }.toSet()
                for (source in sources) putSet(OWNERS + source, owners(source) - expired)
                for (id in expired) {
                    remove(RECORD + id)
                    remove(DIRTY + id)
                    remove(SOURCES + id)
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
        /** Quem cita a fonte, e quais fontes o título cita. */
        private const val OWNERS = "owners:"
        private const val SOURCES = "sources:"
        private const val RECORD = "record:"
        private const val DIRTY = "dirty:"
        private val METADATA = setOf("kind", "season", "episode", "tmdb")
        private val IDENTITY = setOf("kind", "season", "episode")
    }
}
