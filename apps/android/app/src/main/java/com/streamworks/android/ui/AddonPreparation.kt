package com.streamworks.android.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.data.*
import com.streamworks.android.player.PlaybackController
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.awaitCancellation

/** Reabre o título salvo. Nenhum bilhete ou identificador do resolvedor vai ao histórico. */
internal suspend fun RemoteHubClient.restoreAddon(group: ChannelGroup): ChannelGroup {
    val title = VodTitle(addonTitleId(group.key), group.display_name, logo = group.logo)
    val (type, id) = title.addonRef() ?: throw ResolutionFailure()
    val streams = addonStreams(type, id)
    val fresh = streams.toPlaybackGroup(title, title.title) ?: throw ResolutionFailure()
    val shared = cancellationAware { addonSubtitles(type, id) }.getOrDefault(emptyList())
    streams.registerSubtitles(fresh, shared, ::subtitleProxyUrl)
    return fresh
}

@Composable
internal fun prepareAddon(
    controller: PlaybackController, group: ChannelGroup, source: AddonSource?,
    onRestore: (ChannelGroup) -> Unit, onClose: () -> Unit, onFailure: (String) -> Unit,
): AddonSession? {
    val context = LocalContext.current.applicationContext
    var confirmed by remember { mutableStateOf(false) }
    var session by remember { mutableStateOf<AddonSession?>(null) }
    var failed by remember { mutableStateOf(false) }
    val warning = source?.takeIf { it.ace && !confirmed }?.notice
    if (session == null && !failed) {
        PreparationDialog(warning, onClose) { confirmed = true }
    }
    LaunchedEffect(confirmed) {
        controller.stopAndClear()
        if (warning != null) return@LaunchedEffect
        try {
            if (source == null) {
                val base = ControlRoomEndpoint(context).url.value
                val api = RemoteHubClient(base) { CatalogCredentialStore(context).bearerToken(base) }
                onRestore(api.restoreAddon(group))
                return@LaunchedEffect
            }
            val opened = source.open(confirmed)
            session = opened
            try {
                awaitCancellation()
            } finally {
                controller.finishAddon(opened)
            }
        } catch (error: CancellationException) {
            throw error
        } catch (error: Exception) {
            failed = true
            onFailure((error as? ResolutionFailure)?.message ?: "Não foi possível preparar a fonte. Tente novamente.")
        }
    }
    return session
}

@Composable
internal fun PreparationDialog(notice: String?, onCancel: () -> Unit, onConfirm: () -> Unit) {
    Dialog(onDismissRequest = onCancel) {
        val cancel = remember { FocusRequester() }
        Column(Modifier.background(SW.Ink).padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(if (notice == null) "Preparando fonte…" else "Abrir AceStream?", color = SW.TextSecondary)
            if (notice != null) Text(notice, color = SW.TextSecondary)
            PlayerTextButton(Icons.Filled.Close, "Cancelar", true, Modifier.focusRequester(cancel), onCancel)
            if (notice != null) PlayerTextButton(Icons.Filled.PlayArrow, "Abrir AceStream", false, onClick = onConfirm)
        }
        val input = androidx.compose.ui.platform.LocalInputModeManager.current
        val keyboard = wantsInitialFocus()
        LaunchedEffect(notice) {
            if (!keyboard) return@LaunchedEffect
            input.requestInputMode(androidx.compose.ui.input.InputMode.Keyboard)
            repeat(FOCUS_TRAP_FRAMES) {
                withFrameNanos { }
                if (cancel.requestFocus()) return@LaunchedEffect
            }
        }
    }
}
