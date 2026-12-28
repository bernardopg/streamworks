package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import com.streamworks.android.catalog.*

internal enum class Dimension(val key: String, val title: String) {
    COUNTRY("country", "País"), QUALITY("quality", "Qualidade"), FORMAT("format", "Formato"),
    HEALTH("health", "Saúde"), RATING("adult", "Classificação"),
    BRAND("brand", "Emissora"), SPORT("sport", "Modalidade");

    fun value(f: IndexFilters): String? = when (this) {
        SPORT -> f.sports.singleOrNull()
        BRAND -> f.brands.singleOrNull()
        COUNTRY -> f.countries.singleOrNull()
        QUALITY -> f.qualities.singleOrNull()
        FORMAT -> f.formats.singleOrNull()
        HEALTH -> when (val h = f.health) {
            IndexHealth.All -> null
            IndexHealth.Working -> "working"
            is IndexHealth.Only -> h.values.singleOrNull()
        }
        RATING -> f.rating.param.takeUnless { it == "all" }
    }

    // Nulo remove a restrição. País vazio é uma edição sem país informado.
    fun choose(f: IndexFilters, value: String?): IndexFilters {
        val values = setOfNotNull(value)
        return when (this) {
            SPORT -> f.copy(sports = values)
            BRAND -> f.copy(brands = values)
            COUNTRY -> f.copy(countries = values)
            QUALITY -> f.copy(qualities = values)
            FORMAT -> f.copy(formats = values)
            HEALTH -> f.copy(health = when (value) {
                null -> IndexHealth.All
                "working" -> IndexHealth.Working
                else -> IndexHealth.Only(values)
            })
            RATING -> f.copy(rating = when (value) {
                "0" -> IndexRating.FREE
                "1" -> IndexRating.ADULT_ONLY
                else -> IndexRating.ALL
            })
        }
    }

    fun label(value: String?): String = when {
        value == null -> "Tudo"
        this == COUNTRY -> if (value.isEmpty()) "Sem país" else SourceChoice.editionLabel(value)
        this == RATING -> if (value == "0") "Livre" else "+18"
        this == HEALTH -> if (value == "working") "Funcionando" else SourceChoice.healthLabel(value) ?: value
        else -> value
    }

    fun choices(pages: CategoryPages): List<String?> = buildList {
        add(null)
        if (this@Dimension == HEALTH) add("working")
        if (this@Dimension == RATING) addAll(listOf("0", "1"))
        value(pages.filters)?.let { add(it) }
        for (option in pages.facets[key].orEmpty()) if (',' !in option.value) add(option.value)
    }.distinct()
}

@Composable
internal fun CategoryFilterBar(pages: CategoryPages, apply: (IndexFilters?) -> Unit, retry: () -> Unit) {
    var editing by remember(pages.slug) { mutableStateOf<Dimension?>(null) }
    Column(verticalArrangement = Arrangement.spacedBy(Space.dp8)) {
        LazyRow(contentPadding = PaddingValues(horizontal = 18.dp, vertical = 5.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            items(Dimension.entries.filter {
                it != Dimension.SPORT && it != Dimension.BRAND ||
                    !pages.facets[it.key].isNullOrEmpty() || it.value(pages.filters) != null
            }, key = { it.key }) { dim ->
                val value = dim.value(pages.filters)
                SelectChip("${dim.title} · ${dim.label(value)}", value != null, { editing = dim })
            }
            if (pages.custom) item { SelectChip("Restaurar padrões", false, { apply(null) }) }
        }
        Row(Modifier.padding(horizontal = 18.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            if (pages.failed) SelectChip("Tentar novamente", false, retry)
            Text(
                when {
                    pages.loading && !pages.loaded -> "Buscando canais…"
                    pages.failed && !pages.loaded -> if (pages.custom) "Falha ao filtrar." else "Usando catálogo local."
                    pages.cards.isEmpty() -> "Nenhum canal com esses filtros."
                    else -> "${pages.cards.size} de ${pages.total} canais"
                },
                color = SW.TextSecondary, style = MaterialTheme.typography.bodyMedium,
            )
        }
    }
    editing?.let { dim ->
        Dialog(onDismissRequest = { editing = null }) {
            Surface(shape = MaterialTheme.shapes.large, color = SW.Dialog) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(dim.title, style = MaterialTheme.typography.titleLarge, color = SW.TextPrimary)
                    val focus = remember { FocusRequester() }
                    val choices = remember(dim, pages.filters, pages.facets) { dim.choices(pages) }
                    val selected = dim.value(pages.filters)
                    val counts = remember(dim, pages.facets) { pages.facets[dim.key].orEmpty().associate { it.value to it.count } }
                    LazyColumn(Modifier.heightIn(max = 360.dp), verticalArrangement = Arrangement.spacedBy(Space.dp8),
                        contentPadding = PaddingValues(5.dp)) {
                        items(choices.size) { i ->
                            val option = choices[i]
                            val active = option == selected
                            val count = counts[option]?.let { " · $it" }.orEmpty()
                            SelectChip(dim.label(option) + count, active, {
                                editing = null
                                apply(dim.choose(pages.filters, option))
                            }, Modifier.fillMaxWidth().then(if (active) Modifier.focusRequester(focus) else Modifier))
                            if (active) LaunchedEffect(Unit) { focus.requestFocus() }
                        }
                    }
                }
            }
        }
    }
}
