package com.streamworks.android.player

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import com.streamworks.android.data.ControlRoomEndpoint
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.security.MessageDigest

internal fun playbackHash(key: String) = MessageDigest.getInstance("SHA-256").digest(key.toByteArray()).joinToString("") { "%02x".format(it) }

/** Fontes antigas continuam identificadas só pelo hash, nunca pela URL. */
internal class PlaybackProgress(
    private val preferences: SharedPreferences,
    private val context: Context? = null,
    private val now: () -> Long = System::currentTimeMillis,
) {
    constructor(context: Context) : this(context.getSharedPreferences("streamworks_vod_progress", Context.MODE_PRIVATE), context.applicationContext)

    private val local = SharedProgress(preferences, if (context == null) null else "")
    private var cached = local
    val shared get() = context?.let { forServer(ControlRoomEndpoint(it).url.value) } ?: local

    fun forServer(base: String): SharedProgress {
        if (base.isEmpty() || context == null) return local
        if (cached.server != base) {
            val file = "streamworks_progress_" + playbackHash(base)
            cached = SharedProgress(context.getSharedPreferences(file, Context.MODE_PRIVATE), base)
        }
        return cached
    }

    fun prune(base: String) {
        local.prune()
        if (base.isNotBlank()) forServer(base).prune()
    }

    private fun position(hash: String) = preferences.getLong(hash, 0).coerceAtLeast(0)
    private fun duration(hash: String) = preferences.getLong(hash + DURATION, 0)
    /** Zero nos registros até a 1.26, que não tinham data. */
    private fun savedAt(hash: String) = preferences.getLong(hash + SAVED_AT, 0)

    fun read(key: String, aliases: List<String> = emptyList()): Long {
        val old = latestHash(key, aliases)
        return newest(key, aliases, old)?.point ?: old?.let(::position) ?: 0
    }

    /** Em outro servidor o mesmo id pode ser outra fonte: da cópia local valem só as [keys] do catálogo atual. */
    private fun localPoint(keys: List<String>) = local.latest(keys, linked = shared === local)

    private fun newest(key: String, aliases: List<String>, old: String?) =
        (shared.latest(listOf(key) + aliases) ?: localPoint(listOf(key) + aliases))
            ?.takeIf { old == null || it.stamp >= savedAt(old) }

    /**
     * Posição do título [key], que pode estar guardada por uma das fontes
     * dele em [aliases]: o título leva o id da melhor fonte, e ela muda de um
     * catálogo para outro. Vale o registro mais recente, inclusive o zero de
     * quem terminou o filme.
     */
    private fun latestHash(key: String, aliases: List<String>): String? {
        val own = playbackHash(key)
        val saved = (listOf(own) + aliases.map(::playbackHash)).distinct().filter(preferences::contains)
        val newest = saved.maxOfOrNull(::savedAt) ?: return null
        val latest = saved.filter { savedAt(it) == newest }
        // Sem data para comparar, o do título vence; entre fontes, a que tem ponto.
        return latest.firstOrNull { it == own } ?: latest.firstOrNull { position(it) > 0 }
    }

    /** Ler a vitrine não deve adotar nem regravar o progresso de outra fonte. */
    fun fraction(key: String, aliases: List<String>): Float? {
        val hash = latestHash(key, aliases)
        val record = newest(key, aliases, hash)
        val total = record?.durationMs ?: hash?.let(::duration) ?: return null
        val point = record?.point ?: hash?.let(::position) ?: return null
        return if (point > 0 && point < total) point.toFloat() / total else null
    }

    fun claim(key: String, aliases: List<String>): Long {
        val found = latestHash(key, aliases)
        newest(key, aliases, found)?.let { return it.point }
        if (found == null) return 0
        val own = playbackHash(key)
        if (found != own) preferences.edit {
            putLong(own, position(found))
            putLong(own + DURATION, duration(found))
            putLong(own + SAVED_AT, savedAt(found))
        }
        return position(own)
    }

    /**
     * Grava o ponto em todas as [keys]; a primeira é a do título. Um vídeo de
     * poucos minutos, com menos da metade da duração já salva, é outro (aviso
     * de "fora do ar", trailer) e não mexe no ponto do filme. Só a proporção
     * não basta: uma duração salva errada recusaria para sempre a certa.
     */
    fun save(keys: List<String>, position: Long, duration: Long, flush: Boolean = true) {
        val id = progressId(keys.first())
        if (id != null) {
            val aliases = keys.drop(1)
            val old = latestHash(keys.first(), aliases)
            val legacy = old?.let {
                buildJsonObject {
                    put("updated_at", savedAt(it))
                    put("position", position(it) / 1000.0)
                    put("duration", duration(it) / 1000.0)
                }
            }
            val target = shared
            val date = now()
            // A mesma escolha da leitura: sem registro neste servidor, vale o
            // ponto local. Recomeçar o filme precisa saber que ele existe.
            val copy = if (target !== local && target.latest(keys) == null) localPoint(keys) else null
            val previous = listOfNotNull(legacy, copy).maxWithOrNull(progressOrder)
            val changed = target.save(id, position, duration, date, aliases, previous)
            // Só o ponto assistido aqui acompanha a troca de servidor. A cópia
            // local não recebe metadados remotos nem entra em nenhum envio.
            if (target !== local && changed) local.save(id, position, duration, date, aliases, legacy)
            // O registro antigo já virou o novo. Se ficasse, a data dele, de um
            // relógio adiantado, venceria a que o servidor corrigiu.
            if (changed && old != null && localPoint(keys) != null) preferences.edit {
                for (hash in keys.map(::playbackHash)) {
                    remove(hash)
                    remove(hash + DURATION)
                    remove(hash + SAVED_AT)
                }
            }
            if (changed || flush) SharedProgress.request(flush)
            return
        }
        val hashes = keys.map(::playbackHash).distinct()
        if (duration < NOTICE_MAX_MS && duration < duration(hashes.first()) / 2) return
        val date = now()
        preferences.edit {
            hashes.forEach {
                putLong(it, resumePosition(position, duration))
                putLong(it + DURATION, duration)
                putLong(it + SAVED_AT, date)
            }
            // Mantém o histórico limitado, sem guardar URLs como chaves: saem os mais antigos.
            preferences.all.keys.filter { ':' !in it && it !in hashes }.sortedByDescending(::savedAt).drop(MAX_RECORDS - hashes.size).forEach {
                remove(it)
                remove(it + DURATION)
                remove(it + SAVED_AT)
            }
        }
    }

    private companion object {
        const val DURATION = ":duration"
        const val SAVED_AT = ":at"
        const val NOTICE_MAX_MS = 600_000L
        /** Cada filme ocupa dois: o do título e o da fonte que tocou. */
        const val MAX_RECORDS = 512
    }
}

internal fun resumePosition(position: Long, duration: Long): Long = when {
    position < 5000 -> 0
    duration > 0 && position >= duration - 30_000 -> 0
    else -> position.coerceAtMost(7 * 24 * 60 * 60 * 1000L)
}
