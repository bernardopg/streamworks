package com.streamworks.android.ui

import androidx.compose.runtime.Composable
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
            syncing = false,
            onSearch = {},
            onSync = {},
            onSettings = {},
            onExportDiagnostics = {},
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
