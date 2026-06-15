package com.streamworks.android

import android.app.PictureInPictureParams
import android.content.res.Configuration
import android.os.Build
import android.os.Bundle
import android.util.Rational
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import com.streamworks.android.data.CrashLogger

class MainActivity : ComponentActivity() {

    private val pipState = androidx.compose.runtime.mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        CrashLogger.install(applicationContext)
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val startup = parseStartup(intent)
        setContent {
            StreamworksApp(startup, pipState.value)
        }
    }

    override fun onPictureInPictureModeChanged(
        isInPictureInPictureMode: Boolean,
        newConfig: Configuration,
    ) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig)
        pipState.value = isInPictureInPictureMode
    }

    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
            com.streamworks.android.player.PipState.eligible &&
            !isInPictureInPictureMode
        ) {
            runCatching {
                enterPictureInPictureMode(
                    PictureInPictureParams.Builder()
                        .setAspectRatio(Rational(16, 9))
                        .build(),
                )
            }
        }
    }

    private fun parseStartup(intent: android.content.Intent?): String? = when (intent?.action) {
        "com.streamworks.android.OPEN_CATEGORY" -> intent.getStringExtra("category")?.let { "cat:$it" }
        "com.streamworks.android.OPEN_FAVORITES" -> "favorites"
        "com.streamworks.android.OPEN_RECENTS" -> "recents"
        else -> null
    }
}
