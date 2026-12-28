package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.streamworks.android.data.PipelineStats
import com.streamworks.android.data.STAGE_LABELS
import com.streamworks.android.data.SourceStat
import com.streamworks.android.data.formatCount
import com.streamworks.android.data.formatDuration
import com.streamworks.android.data.formatPercent

/**
 * Estatísticas dos pipelines, só leitura: resultado do último run, histórico,
 * etapas e saúde das fontes. Cada bloco recebe foco para o controle da TV
 * rolar a tela de bloco em bloco.
 */
@Composable
internal fun StatsScreen(state: RemoteHubState, onRetry: () -> Unit, onClose: () -> Unit, backFocus: androidx.compose.ui.focus.FocusRequester? = null) {
    val stats = state.stats
    Column(Modifier.fillMaxSize().safeAreaPadding().padding(horizontal = 18.dp)) {
        ScreenHeader(
            "Estatísticas",
            stats?.let { "Último run em ${shortDate(it.today)} · resultados e saúde das fontes" } ?: "Resultados dos pipelines e saúde das fontes",
            onClose,
            backFocus,
        )
        when {
            stats != null -> StatsContent(stats)
            state.error != null -> StateMessage(state.error, "Tentar novamente", onRetry, SW.Rose)
            else -> LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = Space.dp12), color = SW.Violet)
        }
    }
}

/** "2026-12-05" → "05/12". */
internal fun shortDate(iso: String): String {
    val parts = iso.take(10).split('-')
    return if (parts.size == 3) "${parts[2]}/${parts[1]}" else iso
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun StatsContent(stats: PipelineStats) {
    val m = stats.metrics
    val health = stats.source_health
    val last = stats.history.lastOrNull()
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(top = Space.dp8, bottom = 28.dp),
        verticalArrangement = Arrangement.spacedBy(Space.dp16),
    ) {
        stats.performance?.alerts?.takeIf { it.isNotEmpty() }?.let { alerts ->
            item(key = "alerts") {
                StatsBlock(null) {
                    alerts.forEach { Text("• ${it.message}", color = if (it.level == "error") SW.Rose else SW.Amber, style = MaterialTheme.typography.bodyMedium) }
                }
            }
        }
        item(key = "kpis") {
            StatsBlock("Último run") {
                // Cartões dividem a linha por igual: 2 por linha no celular, todos
                // numa linha na TV. Com largura mínima fixa sobrava uma faixa vazia.
                val tv = LocalFormFactor.current == FormFactor.TV
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(Space.dp12),
                    verticalArrangement = Arrangement.spacedBy(Space.dp12),
                    maxItemsInEachRow = if (tv) 6 else 2,
                ) {
                    val kpi = Modifier.weight(1f)
                    Kpi(kpi, "Publicados", formatCount(m.published_entries), "streams na lista")
                    Kpi(kpi, "Válidos", formatCount(m.validated_entries), "de ${formatCount(m.normalized_entries)} testados")
                    Kpi(kpi, "Canais ao vivo", formatCount(m.live_channels), "agrupados")
                    Kpi(kpi, "Acerto", formatPercent(last?.success_rate ?: m.fresh_success_rate), "dos streams testados")
                    health?.let { Kpi(kpi, "Fontes baixadas", formatPercent(it.fetch_success_pct), "${it.fetch_ok} de ${it.fetch_total}") }
                    stats.performance?.quality_score?.let { Kpi(kpi, "Qualidade", "$it/100", statusLabel(stats.performance.status)) }
                }
            }
        }
        if (stats.history.isNotEmpty()) item(key = "history") {
            val runs = stats.history.takeLast(10).reversed()
            val maxValid = runs.maxOf { it.valid }.coerceAtLeast(1)
            StatsBlock("Últimos runs") {
                runs.forEach { run ->
                    BarRow(shortDate(run.date), run.valid.toFloat() / maxValid, "${formatCount(run.valid)} válidos", formatPercent(run.success_rate))
                }
            }
        }
        val stages = STAGE_LABELS.mapNotNull { (key, label) -> stats.stage_durations_seconds[key]?.let { label to it } }
        if (stages.isNotEmpty()) item(key = "stages") {
            val total = stages.sumOf { it.second }
            val longest = stages.maxOf { it.second }.coerceAtLeast(1.0)
            StatsBlock("Etapas do último run · ${formatDuration(total)}") {
                stages.forEach { (label, secs) -> BarRow(label, (secs / longest).toFloat(), formatDuration(secs), null) }
            }
        }
        health?.let { h ->
            item(key = "sources") {
                StatsBlock("Fontes") {
                    Text(
                        "${h.fetch_ok} de ${h.fetch_total} baixadas · ${h.fetch_failed} falharam · ${h.zero_valid} sem nenhum stream válido",
                        color = SW.TextSecondary, style = MaterialTheme.typography.bodyMedium,
                    )
                    SourceList("Mais contribuem", h.top_contributors.sortedByDescending { it.valid }.take(6)) { "${formatCount(it.valid)} · ${formatPercent(it.success_rate)}" }
                    SourceList("Maiores quedas", h.regressions.take(5)) { "${formatCount(it.valid_delta ?: 0)} válidos" }
                    SourceList("Maiores ganhos", h.gains.take(5)) { "+${formatCount(it.valid_delta ?: 0)} válidos" }
                }
            }
        }
    }
}

private fun statusLabel(status: String): String = when (status) {
    "ok", "healthy" -> "saudável"
    "degraded" -> "degradado"
    "critical" -> "crítico"
    else -> status
}

/** Bloco focável: o controle da TV rola a tela de bloco em bloco. */
@Composable
private fun StatsBlock(title: String?, content: @Composable () -> Unit) {
    Column(
        Modifier
            .fillMaxWidth()
            .background(SW.Elevated, RoundedCornerShape(Radius.Panel.dp))
            .focusHalo(Radius.Panel)
            .focusable()
            .padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        title?.let { Text(it, color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
        content()
    }
}

@Composable
private fun Kpi(modifier: Modifier, label: String, value: String, hint: String) {
    Column(
        modifier
            .background(SW.GlassFill, RoundedCornerShape(Radius.Poster.dp))
            .padding(horizontal = Space.dp16, vertical = Space.dp12),
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text(label, color = SW.TextMuted, style = MaterialTheme.typography.labelMedium)
        Text(value, color = SW.TextPrimary, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text(hint, color = SW.TextMuted, style = MaterialTheme.typography.labelSmall, maxLines = 1)
    }
}

/** Linha com barra proporcional: rótulo, barra, valor e um complemento opcional. */
@Composable
private fun BarRow(label: String, fraction: Float, value: String, extra: String?) {
    // No celular (~290 dp úteis) as colunas fixas da TV estouravam a linha.
    val tv = LocalFormFactor.current == FormFactor.TV
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(if (tv) Space.dp12 else Space.dp8)) {
        Text(label, color = SW.TextSecondary, style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.width(if (tv) 140.dp else 96.dp))
        Box(Modifier.weight(1f).height(10.dp).background(SW.GlassFill, RoundedCornerShape(5.dp))) {
            Box(Modifier.fillMaxWidth(fraction.coerceIn(0.02f, 1f)).height(10.dp).background(SW.Violet, RoundedCornerShape(5.dp)))
        }
        val text = if (tv || extra == null) value else "$value · $extra"
        Text(text, color = SW.TextPrimary, style = if (tv) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.bodySmall, maxLines = 1, modifier = if (tv) Modifier.widthIn(min = 120.dp) else Modifier)
        if (tv) extra?.let { Text(it, color = SW.TextMuted, style = MaterialTheme.typography.bodySmall, maxLines = 1, modifier = Modifier.widthIn(min = 56.dp)) }
    }
}

@Composable
private fun SourceList(title: String, sources: List<SourceStat>, value: (SourceStat) -> String) {
    if (sources.isEmpty()) return
    Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 6.dp))
    sources.forEach { s ->
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.dp12)) {
            Text(s.source, color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Text(value(s), color = Color.White.copy(alpha = 0.85f), style = MaterialTheme.typography.bodySmall, maxLines = 1)
        }
    }
}
