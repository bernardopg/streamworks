package com.streamworks.android.data

import kotlinx.serialization.Serializable

/**
 * Recorte de `/api/stats` que a tela Estatísticas usa. A resposta tem ~1 MB
 * (ranking completo por fonte); o decodificador ignora o resto.
 */
@Serializable
data class StatsEnvelope(
    val ok: Boolean = false,
    val stats: PipelineStats? = null,
)

@Serializable
data class PipelineStats(
    val today: String = "",
    val metrics: StatsMetrics = StatsMetrics(),
    val history: List<StatsRun> = emptyList(),
    val performance: StatsPerformance? = null,
    val source_health: SourceHealth? = null,
    val stage_durations_seconds: Map<String, Double> = emptyMap(),
)

@Serializable
data class StatsMetrics(
    val sources_total: Long = 0,
    val normalized_entries: Long = 0,
    val validated_entries: Long = 0,
    val published_entries: Long = 0,
    val live_channels: Long = 0,
    val fresh_success_rate: Double = 0.0,
    val logos_accessible: Long = 0,
    val validation_cache_hit_pct: Double = 0.0,
)

@Serializable
data class StatsRun(
    val date: String = "",
    val run_id: String = "",
    val valid: Long = 0,
    val total: Long = 0,
    val success_rate: Double = 0.0,
)

@Serializable
data class StatsPerformance(
    val status: String = "",
    val quality_score: Int? = null,
    val alerts: List<StatsAlert> = emptyList(),
)

@Serializable
data class StatsAlert(val level: String = "", val message: String = "")

@Serializable
data class SourceHealth(
    val fetch_total: Int = 0,
    val fetch_ok: Int = 0,
    val fetch_failed: Int = 0,
    val fetch_success_pct: Double = 0.0,
    val zero_valid: Int = 0,
    val top_contributors: List<SourceStat> = emptyList(),
    val regressions: List<SourceStat> = emptyList(),
    val gains: List<SourceStat> = emptyList(),
)

@Serializable
data class SourceStat(
    val source: String = "",
    val valid: Long = 0,
    val success_rate: Double = 0.0,
    val valid_delta: Long? = null,
)

/** Nomes das etapas do pipeline para a tela, na ordem em que rodam. */
internal val STAGE_LABELS = linkedMapOf(
    "fetch" to "Baixar fontes",
    "epgs" to "Guias (EPG)",
    "merge" to "Mesclar",
    "normalize" to "Normalizar",
    "validate" to "Validar streams",
    "profiles" to "Perfis",
    "logos" to "Logos",
    "stats" to "Estatísticas",
    "dashboard" to "Painel",
    "archive" to "Arquivar",
)

/** "11h12", "40 min", "50 s": duração legível de uma etapa. */
internal fun formatDuration(seconds: Double): String {
    if (seconds < 59.5) return "${kotlin.math.round(seconds.coerceAtLeast(0.0)).toLong()} s"
    val minutes = kotlin.math.round(seconds / 60).toLong()
    return if (minutes >= 60) "%dh%02d".format(minutes / 60, minutes % 60) else "$minutes min"
}

/** "134.518": separador de milhar em pt-BR, sem depender do locale do aparelho. */
internal fun formatCount(value: Long): String {
    val digits = kotlin.math.abs(value).toString()
    val grouped = digits.reversed().chunked(3).joinToString(".").reversed()
    return if (value < 0) "-$grouped" else grouped
}

/** "54,6%": uma casa, vírgula decimal. */
internal fun formatPercent(value: Double): String = "%.1f%%".format(value).replace('.', ',')
