package com.streamworks.android

import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.viewmodel.compose.viewModel
import com.streamworks.android.ui.CatalogViewModel
import com.streamworks.android.ui.LocalDeviceProfile
import com.streamworks.android.ui.StreamworksRoot
import com.streamworks.android.ui.StreamworksTheme
import com.streamworks.android.ui.resolveDeviceProfile

@Composable
fun StreamworksApp(startup: String? = null, isInPip: Boolean = false) {
    StreamworksTheme {
        BoxWithConstraints {
            val context = LocalContext.current
            val profile = resolveDeviceProfile(context, maxWidth.value.toInt())
            CompositionLocalProvider(LocalDeviceProfile provides profile) {
                val vm: CatalogViewModel = viewModel()
                androidx.compose.runtime.LaunchedEffect(startup) {
                    if (startup?.startsWith("cat:") == true) vm.selectCategory(startup.removePrefix("cat:"))
                }
                StreamworksRoot(vm, isInPip)
            }
        }
    }
}
