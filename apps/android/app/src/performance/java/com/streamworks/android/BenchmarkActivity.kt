package com.streamworks.android

import android.os.Bundle
import androidx.activity.compose.setContent
import androidx.compose.foundation.LocalIndication
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.viewmodel.compose.viewModel
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.UserPrefs
import com.streamworks.android.ui.*

/** A mesma raiz e o mesmo player do app, com a entrada offline dos testes de foco. */
class BenchmarkActivity : FragmentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val tv = intent.getBooleanExtra("tv", false)
        // A reprodução anterior não pode mudar a primeira fileira da próxima rodada.
        UserPrefs(this).adoptRemote(emptyList(), emptyList(), 0)
        setContent {
            val vm = viewModel<CatalogViewModel> { CatalogViewModel(application, catalog()) }
            StreamworksTheme {
                // Exercita o D-pad no mesmo AVD de celular, com espaço para a trilha da TV.
                val density = LocalDensity.current
                CompositionLocalProvider(
                    LocalFormFactor provides if (tv) FormFactor.TV else FormFactor.PHONE,
                    LocalIndication provides if (tv) TvFocusIndication else LocalIndication.current,
                    LocalDensity provides if (tv) Density(resources.displayMetrics.widthPixels / 960f) else density,
                ) { StreamworksRoot(vm) }
            }
        }
    }

    private fun catalog(): CatalogSnapshot {
        val categories = List(24) {
            Category(if (it == 0) "destaque" else "grupo$it", "Grupo $it", 12)
        }
        val groups = categories.associate { category ->
            category.slug to List(category.count) {
                val name = "Canal ${category.slug} $it"
                val source = ChannelVariant(name, name, "asset:///addon.mp4")
                ChannelGroup(name, name, name, primary = source, variants = listOf(source))
            }
        }
        return CatalogSnapshot(1, 1, groups.values.sumOf { it.size }, categories, groups, emptyMap())
    }
}
