package com.streamworks.android

import androidx.compose.runtime.Composable
import androidx.lifecycle.viewmodel.compose.viewModel
import com.streamworks.android.ui.CatalogViewModel
import com.streamworks.android.ui.StreamworksRoot
import com.streamworks.android.ui.StreamworksTheme

@Composable
fun StreamworksApp() {
    StreamworksTheme {
        val vm: CatalogViewModel = viewModel()
        StreamworksRoot(vm)
    }
}
