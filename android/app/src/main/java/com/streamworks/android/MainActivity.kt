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
import com.streamworks.android.data.DiagnosticsLogger

class MainActivity : ComponentActivity() {

    private val pipState = androidx.compose.runtime.mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        CrashLogger.install(applicationContext)
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val startup = parseStartup(intent)
        DiagnosticsLogger.log(
            "app",
            "main_activity_created",
            mapOf("startup" to (startup ?: "")),
        )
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
        DiagnosticsLogger.log(
            "player",
            "pip_changed",
            mapOf("active" to isInPictureInPictureMode.toString()),
        )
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
                DiagnosticsLogger.log("player", "pip_requested")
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
