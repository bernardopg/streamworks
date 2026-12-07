package com.streamworks.android.data

import com.streamworks.android.catalog.ChannelGroup
import kotlinx.serialization.Serializable
import java.util.Calendar
import java.util.TimeZone

/**
 * Guia de programação (EPG) do canal tocando: recorte de `/api/guide`, que
 * devolve só "agora" e "a seguir" por `tvg_id`. O guia é montado no servidor;
 * o app não baixa XMLTV.
 */
@Serializable
data class GuideProgramme(
    val title: String = "",
    val start: Long = 0,
    val stop: Long = 0,
    val description: String = "",
)

@Serializable
data class GuideEntry(val now: GuideProgramme? = null, val next: GuideProgramme? = null)

@Serializable
data class GuideEnvelope(
    val ok: Boolean = false,
    val ready: Boolean = false,
    val loading: Boolean = false,
    val guide: Map<String, GuideEntry> = emptyMap(),
)

/** O que o painel do canal mostra sobre o guia. */
sealed interface GuideInfo {
    /** Sem servidor configurado ou canal sem `tvg_id`: o painel omite o guia. */
    data object Unavailable : GuideInfo
    /** O servidor ainda está montando o índice (1º pedido depois do boot). */
    data object Preparing : GuideInfo
    /** Guia pronto, mas sem programa para este canal. */
    data object Empty : GuideInfo
    data class Found(val entry: GuideEntry) : GuideInfo
    data class Failed(val message: String) : GuideInfo
}

/** Teto de ids por canal: um grupo com dezenas de variantes repete os mesmos. */
internal const val GUIDE_IDS_PER_CHANNEL = 8
private val GUIDE_ID = Regex("[^,\\s\\p{Cntrl}]{1,128}")

/** `tvg_id` distintos das variantes, na ordem do grupo, sem vírgula nem espaço. */
internal fun guideIds(group: ChannelGroup): List<String> =
    (listOf(group.primary.tvg_id) + group.variants.map { it.tvg_id })
        .map { it.trim() }
        .filter { GUIDE_ID.matches(it) }
        .distinctBy { it.lowercase() }
        .take(GUIDE_IDS_PER_CHANNEL)

/** Primeira entrada com programa, na ordem dos ids pedidos. */
internal fun pickGuide(envelope: GuideEnvelope, ids: List<String>): GuideInfo {
    val byId = envelope.guide.mapKeys { it.key.lowercase() }
    val entry = ids.firstNotNullOfOrNull { id -> byId[id.lowercase()]?.takeIf { it.now != null || it.next != null } }
    return when {
        entry != null -> GuideInfo.Found(entry)
        !envelope.ready -> GuideInfo.Preparing
        else -> GuideInfo.Empty
    }
}

/** Fração já exibida do programa, de 0 a 1; 0 quando os horários não fecham. */
internal fun programmeProgress(programme: GuideProgramme, nowSeconds: Long): Float {
    val length = programme.stop - programme.start
    if (length <= 0) return 0f
    return ((nowSeconds - programme.start).toFloat() / length).coerceIn(0f, 1f)
}

/**
 * "21:30" no fuso do aparelho. Usa `java.util`: `java.time` só existe do
 * Android 8 (API 26) em diante, e o app instala no 7.0.
 */
internal fun formatClock(epochSeconds: Long, zone: TimeZone = TimeZone.getDefault()): String {
    val time = Calendar.getInstance(zone).apply { timeInMillis = epochSeconds * 1000 }
    return "%02d:%02d".format(time.get(Calendar.HOUR_OF_DAY), time.get(Calendar.MINUTE))
}

/** "21:30 – 22:15". */
internal fun programmeWindow(programme: GuideProgramme, zone: TimeZone = TimeZone.getDefault()): String =
    "${formatClock(programme.start, zone)} – ${formatClock(programme.stop, zone)}"
