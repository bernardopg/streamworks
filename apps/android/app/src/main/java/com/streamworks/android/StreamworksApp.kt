package com.streamworks.android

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

@Composable
fun StreamworksApp(
    startup: String? = null,
    startupToken: Long = 0,
    isInPip: Boolean = false,
) {
    StreamworksTheme {
        BoxWithConstraints {
            val context = LocalContext.current
            val profile = resolveDeviceProfile(context, maxWidth.value.toInt())
            // Na TV todo clickable ganha um véu de foco visível para o D-pad;
            // no celular a indicação do tema (ripple) continua a mesma.
            val formFactor = remember(context) { resolveFormFactor(context) }
            val indication = if (formFactor == FormFactor.TV) TvFocusIndication else LocalIndication.current
            CompositionLocalProvider(
                LocalDeviceProfile provides profile,
                LocalFormFactor provides formFactor,
                LocalIndication provides indication,
            ) {
                val vm: CatalogViewModel = viewModel()
                androidx.compose.runtime.LaunchedEffect(startup, startupToken) {
                    when {
                        startup?.startsWith("cat:") == true -> vm.selectCategory(startup.removePrefix("cat:"))
                        startup == "favorites" -> vm.showFavorites()
                        startup == "recents" -> vm.showRecents()
                    }
                }
                StreamworksRoot(vm, isInPip)
            }
        }
    }
}
