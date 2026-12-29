package com.streamworks.android.ui

import android.content.res.Configuration
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.tooling.preview.PreviewParameter
import androidx.compose.ui.tooling.preview.PreviewParameterProvider
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.VodTitle
import com.streamworks.android.ui.theme.DensityClass
import com.streamworks.android.ui.theme.LocalDensityClass
import com.streamworks.android.ui.theme.Space
import com.streamworks.android.ui.theme.densityClassFor
import androidx.compose.ui.tooling.preview.Preview
import com.streamworks.android.catalog.SyncPhase
import com.streamworks.android.catalog.SyncProgress

@Preview(name = "Sync loading", widthDp = 390, heightDp = 820, backgroundColor = 0xFF06060B, showBackground = true)
@Composable
private fun SyncScreenPreview() {
    StreamworksTheme {
        SyncScreen(
            progress = SyncProgress(
                phase = SyncPhase.FETCHING,
                total = 88,
                done = 31,
                ok = 29,
                failed = 2,
            ),
            onRetry = {},
        )
    }
}

@Preview(name = "Top bar", widthDp = 390, heightDp = 120, backgroundColor = 0xFF06060B, showBackground = true)
@Composable
private fun TopBarPreview() {
    StreamworksTheme {
        TopBar(
            title = "StreamWorks",
            subtitle = "29272 canais · 88 fontes · atualizado agora",
            onSettings = {},
        )
    }
}

@Preview(name = "Search bar", widthDp = 390, heightDp = 120, backgroundColor = 0xFF06060B, showBackground = true)
@Composable
private fun SearchBarPreview() {
    StreamworksTheme {
        SearchBar(
            query = "SporTV",
            onQueryChange = {},
            onSubmit = {},
            onClose = {},
        )
    }
}

@Preview(name = "compact", widthDp = 390, heightDp = 820)
@Preview(name = "medium", widthDp = 840, heightDp = 720)
@Preview(name = "tv", widthDp = 960, heightDp = 540, uiMode = Configuration.UI_MODE_TYPE_TELEVISION)
private annotation class ComponentPreviews

internal class PreviewTiers : PreviewParameterProvider<DeviceTier> {
    override val values = sequenceOf(DeviceTier.MID, DeviceTier.LOW)
}

@Composable
private fun PreviewSurface(tier: DeviceTier, content: @Composable () -> Unit) {
    StreamworksTheme {
        BoxWithConstraints {
            val tv = LocalConfiguration.current.uiMode and Configuration.UI_MODE_TYPE_MASK ==
                Configuration.UI_MODE_TYPE_TELEVISION
            val form = if (tv) FormFactor.TV else FormFactor.PHONE
            val width = maxWidth.value.toInt()
            val profile = deviceProfileFor(tier, width)
            CompositionLocalProvider(
                LocalFormFactor provides form,
                LocalDensityClass provides densityClassFor(width, form),
                LocalDeviceProfile provides profile,
            ) {
                Column(Modifier.fillMaxSize().appBackground(), verticalArrangement = Arrangement.spacedBy(Space.dp12)) {
                    content()
                }
            }
        }
    }
}

private fun previewChannels() = listOf("Canal da Serra", "Mar Aberto", "Viagens pelo Brasil").map { name ->
    val variant = ChannelVariant(name, name, url = "", quality = "FHD")
    ChannelGroup(name, name, name, group = "Viagens", quality = "FHD", country = "BR",
        primary = variant, variants = listOf(variant))
}

@ComponentPreviews
@Composable
private fun HeroPreview(@PreviewParameter(PreviewTiers::class) tier: DeviceTier) {
    PreviewSurface(tier) {
        val tv = LocalDensityClass.current == DensityClass.TV
        TopBar("StreamWorks", if (tv) null else "Em destaque", {})
        val channels = remember { previewChannels() }
        if (tv) HeroTv(channels, { false }, {}, {}, remember { mutableStateOf(false) })
        else HeroCarousel(channels, { false }, {}, {})
    }
}

@ComponentPreviews
@Composable
private fun CardsPreview(@PreviewParameter(PreviewTiers::class) tier: DeviceTier) {
    PreviewSurface(tier) {
        val channels = remember { previewChannels() }
        CategoryRail("Viagens", channels, { false }, {}, {}, onSeeAll = {})
        Row(horizontalArrangement = Arrangement.spacedBy(Space.dp12)) {
            VodPoster(VodTitle("filme", "A travessia", year = 2026), {}, Modifier.width(112.dp))
            PosterCard(channels.first(), true, {}, {}, aspect = ChannelAspect.WIDE)
        }
    }
}

@ComponentPreviews
@Composable
private fun ActionsPreview(@PreviewParameter(PreviewTiers::class) tier: DeviceTier) {
    PreviewSurface(tier) {
        Row(horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
            PlayerTextButton(Icons.Filled.PlayArrow, "Assistir", primary = true) {}
            PlayerTextButton(Icons.Filled.Close, "Agora não", primary = false) {}
        }
        Row(horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
            CategoryChip("Tudo", 3, true) {}
            CategoryChip("Viagens", 2, false) {}
            QualityBadge("FHD")
            CountryBadge("BR")
        }
        ShimmerRail("Viagens")
    }
}

@ComponentPreviews
@Composable
private fun StatesPreview(@PreviewParameter(PreviewTiers::class) tier: DeviceTier) {
    PreviewSurface(tier) {
        EmptyState(Icons.Filled.PlayArrow, "Nenhum resultado", "Tente outro nome.")
        SyncErrorBanner(SyncProgress(SyncPhase.ERROR, error = "Sem conexão"), builtAt = 0L, onRetry = {})
    }
}
