package com.streamworks.android.ui

import android.view.ContextThemeWrapper
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.unit.dp
import androidx.mediarouter.app.MediaRouteButton
import com.google.android.gms.cast.framework.CastButtonFactory

/** Botão de cast com o mesmo invólucro glass circular dos demais controles do player. */
@Composable
fun CastRouteButton(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val castAvailable = remember {
        runCatching {
            com.google.android.gms.common.GoogleApiAvailability.getInstance()
                .isGooglePlayServicesAvailable(context) ==
                com.google.android.gms.common.ConnectionResult.SUCCESS
        }.getOrDefault(false)
    }
    if (!castAvailable) return

    Box(
        modifier
            .size(42.dp)
            .clip(CircleShape)
            .glassSurface(21),
        contentAlignment = Alignment.Center,
    ) {
        AndroidView(
            modifier = Modifier.size(24.dp),
            factory = { ctx ->
                val themed = ContextThemeWrapper(ctx, androidx.mediarouter.R.style.Theme_MediaRouter)
                MediaRouteButton(themed).apply {
                    runCatching { CastButtonFactory.setUpMediaRouteButton(themed, this) }
                }
            },
        )
    }
}
