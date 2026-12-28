package com.streamworks.android

import com.streamworks.android.ui.theme.Motion
import android.app.ActivityManager
import android.content.Context
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.viewmodel.compose.viewModel
import com.streamworks.android.ui.CatalogViewModel
import com.streamworks.android.ui.FormFactor
import com.streamworks.android.ui.LocalFormFactor
import com.streamworks.android.ui.TvFocusIndication
import com.streamworks.android.ui.resolveFormFactor
import com.streamworks.android.ui.LocalDeviceProfile
import com.streamworks.android.ui.StreamworksRoot
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.ui.resolveDeviceProfile
import com.streamworks.android.ui.DeviceTier
import com.streamworks.android.ui.theme.LocalDensityClass
import com.streamworks.android.ui.theme.densityClassFor
import coil3.ImageLoader
import coil3.compose.setSingletonImageLoaderFactory
import coil3.memory.MemoryCache
import coil3.request.allowRgb565
import coil3.request.crossfade
import kotlinx.coroutines.Dispatchers

@Composable
fun StreamworksApp(
    startup: String? = null,
    startupToken: Long = 0,
    isInPip: Boolean = false,
) {
    StreamworksTheme {
        BoxWithConstraints {
            val context = LocalContext.current
            val widthDp = maxWidth.value.toInt()
            val profile = resolveDeviceProfile(context, widthDp)
            val lowTier = profile.tier == DeviceTier.LOW
            // Na TV todo clickable ganha um véu de foco visível para o D-pad;
            // no celular a indicação do tema (ripple) continua a mesma.
            val formFactor = remember(context) { resolveFormFactor(context) }
            setSingletonImageLoaderFactory { ctx -> logoImageLoader(ctx, lowTier, formFactor) }
            val indication = if (formFactor == FormFactor.TV) TvFocusIndication else LocalIndication.current
            CompositionLocalProvider(
                LocalDeviceProfile provides profile,
                LocalDensityClass provides densityClassFor(widthDp, formFactor),
                LocalFormFactor provides formFactor,
                LocalIndication provides indication,
            ) {
                val vm: CatalogViewModel = viewModel()
                androidx.compose.runtime.LaunchedEffect(startup, startupToken) {
                    vm.openShortcut(startup, formFactor)
                }
                if (formFactor == FormFactor.TV && !isInPip) {
                    val density = androidx.compose.ui.platform.LocalDensity.current
                    val scale = com.streamworks.android.ui.tvScale(maxWidth.value)
                    val tvDensity = remember(density, scale) {
                        androidx.compose.ui.unit.Density(density.density * scale, density.fontScale)
                    }
                    CompositionLocalProvider(androidx.compose.ui.platform.LocalDensity provides tvDensity) {
                        StreamworksRoot(vm, isInPip)
                    }
                } else StreamworksRoot(vm, isInPip)
            }
        }
    }
}


/**
 * No tier LOW (caixa MXQ, Mali-400, 1 GB) os logos usam RGB_565 quando não
 * têm transparência, o que corta pela metade o bitmap que vai para a GPU a
 * cada fileira nova, e o cache de memória tem teto próprio ([lowTierImageCacheBytes]).
 */
internal fun logoImageLoader(context: coil3.PlatformContext, lowTier: Boolean, formFactor: FormFactor): ImageLoader =
    ImageLoader.Builder(context)
        .apply {
            // Na TV e no LOW não sobrepor duas imagens na GPU.
            if (!lowTier && formFactor == FormFactor.PHONE) crossfade(Motion.ImageFadeMs)
            if (lowTier) {
                // A cadeia de interceptadores (chave, cache de memória,
                // mapeamento) rodava no Main.immediate a cada logo de cada
                // cartão novo; na caixa de 1 GB isso atrasava o quadro.
                interceptorCoroutineContext(Dispatchers.Default)
                decoderCoroutineContext(Dispatchers.Default.limitedParallelism(1))
                fetcherCoroutineContext(Dispatchers.IO.limitedParallelism(2))
                allowRgb565(true)
                memoryCache { MemoryCache.Builder().maxSizeBytes(lowTierImageCacheBytes(context)).build() }
            }
        }
        .build()

/**
 * 15% do heap **normal** do aparelho: 29 MB nos 192 MB da caixa MXQ.
 *
 * `maxSizePercent` do Coil conta sobre o heap grande quando o app pede
 * `largeHeap`, e os mesmos 15% viravam 77 MB de logos numa caixa de 1 GB. No
 * Android 7 esses bitmaps ainda ficam no heap Java, junto do catálogo.
 */
internal fun lowTierImageCacheBytes(context: Context): Long {
    val memoryClass = context.getSystemService(ActivityManager::class.java)?.memoryClass ?: 128
    return memoryClass * 1024L * 1024L * 15 / 100
}

