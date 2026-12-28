package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.ui.Modifier
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import com.streamworks.android.data.AddonBackend
import com.streamworks.android.data.AddonCatalogRow
import com.streamworks.android.data.MAX_ADDON_ROWS
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.safeAddonText
import com.streamworks.android.data.toVodTitle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull

internal data class AddonBatch(val titles: List<VodTitle>, val missing: List<AddonCatalogRow>)

internal suspend fun fetchAddonBatch(
    api: AddonBackend, rows: List<AddonCatalogRow>, onSlow: ((AddonBatch) -> Unit)? = null,
): AddonBatch {
    val pages = rows.chunked(MAX_ADDON_ROWS).flatMap { batch ->
        coroutineScope {
            val requests = batch.map { row ->
                async {
                    val page = try {
                        api.addonCatalog(row)
                    } catch (error: CancellationException) {
                        throw error
                    } catch (_: Exception) {
                        null
                    }
                    val failure = page?.unanswered?.firstOrNull { it.addon == row.addon }
                    val missing = if (page?.ok == true && failure == null) null else row.copy(
                        addon_name = failure?.addon_name?.ifBlank { row.addon_name } ?: row.addon_name,
                        pending = failure?.pending == true,
                        status = failure?.status.orEmpty(), reason = failure?.reason.orEmpty(),
                    )
                    page?.items.orEmpty().map { it.toVodTitle() } to missing
                }
            }
            // O prazo da grade é menor que o da rede. A consulta continua no
            // escopo da tela e entrega a fileira atrasada sem outro pedido.
            if (onSlow != null && withTimeoutOrNull(8_000) { requests.awaitAll() } == null) {
                val partial = requests.mapIndexed { index, request ->
                    if (request.isCompleted) request.await() else emptyList<VodTitle>() to batch[index]
                }
                onSlow(AddonBatch(partial.flatMap { it.first }, partial.mapNotNull { it.second }))
            }
            requests.awaitAll()
        }
    }
    return AddonBatch(pages.flatMap { it.first }, pages.mapNotNull { it.second })
}

private fun AddonCatalogRow.key() = Triple(addon, type, id)

/** Um circuito aberto tira a fileira da descoberta. Só peça o que reapareceu. */
internal suspend fun retryMissing(api: AddonBackend, rows: List<AddonCatalogRow>): AddonBatch {
    val (paused, direct) = rows.partition { it.status == "circuit" }
    if (paused.isEmpty()) return fetchAddonBatch(api, direct)
    val fresh = try {
        api.addonCatalogs()
    } catch (error: CancellationException) {
        throw error
    } catch (_: Exception) {
        null
    }
    val available = fresh?.catalogs.orEmpty().associateBy { it.key() }
    val (ready, waiting) = paused.partition { it.key() in available }
    val batch = fetchAddonBatch(api, direct + ready.map { available.getValue(it.key()).copy(query = it.query) })
    return batch.copy(missing = waiting + batch.missing)
}

internal fun missingMessage(rows: List<AddonCatalogRow>): String =
    rows.distinctBy { it.addon }.joinToString(" · ") { row ->
        val name = row.addon_name.safeAddonText().ifBlank { "Addon" }
        val reason = row.reason.safeAddonText().ifBlank { "não respondeu" }
        "$name: $reason"
    }

@Composable
internal fun AddonRetry(rows: List<AddonCatalogRow>, loading: Boolean, retry: (Boolean) -> Unit) {
    // Uma consulta automática por lote pendente. Se continuar lento, só a pedido.
    val pending = rows.filter { it.pending }
    LaunchedEffect(pending, loading) {
        if (!loading && pending.isNotEmpty()) {
            delay(3_000)
            retry(true)
        }
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.dp8), verticalAlignment = Alignment.CenterVertically) {
        Text(missingMessage(rows), modifier = Modifier.weight(1f), color = SW.TextSecondary, maxLines = 3,
            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
        AddonAction("Tentar de novo", enabled = !loading) { retry(false) }
    }
}
