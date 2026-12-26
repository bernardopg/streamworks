package com.streamworks.android

import android.content.res.Configuration
import android.os.Build
import android.os.Bundle
import androidx.activity.compose.setContent
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import com.streamworks.android.data.CrashLogger
import com.streamworks.android.data.DiagnosticsLogger
import com.streamworks.android.player.PipState
import com.streamworks.android.ui.createPipParams

// FragmentActivity (subclasse de ComponentActivity): o seletor de Cast do
// MediaRouteButton é um DialogFragment e lança IllegalStateException sem ela.
class MainActivity : androidx.fragment.app.FragmentActivity() {

    private val localNetworkPermission = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission(),
    ) { granted -> DiagnosticsLogger.log("network", "local_network_permission", mapOf("granted" to granted.toString())) }
    private val pipState = androidx.compose.runtime.mutableStateOf(false)
    private val startup = androidx.compose.runtime.mutableStateOf<String?>(null)
    private val startupToken = androidx.compose.runtime.mutableLongStateOf(0L)

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        CrashLogger.install(applicationContext)
        super.onCreate(savedInstanceState)
        // O app é sempre escuro. No modo automático, o tema claro do aparelho
        // deixava o relógio e os ícones do sistema pretos sobre o fundo preto.
        val bars = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
        enableEdgeToEdge(bars, bars)
        // Android 17 passa a exigir autorização também para LAN e Cast.
        if (Build.VERSION.SDK_INT >= 37 &&
            checkSelfPermission(android.Manifest.permission.ACCESS_LOCAL_NETWORK) != android.content.pm.PackageManager.PERMISSION_GRANTED
        ) localNetworkPermission.launch(android.Manifest.permission.ACCESS_LOCAL_NETWORK)
        startup.value = parseStartup(intent)
        DiagnosticsLogger.log(
            "app",
            "main_activity_created",
            mapOf("startup" to (startup.value ?: "")),
        )
        setContent {
            StreamworksApp(startup.value, startupToken.longValue, pipState.value)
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
        if (PipState.eligible &&
            !isInPictureInPictureMode
        ) {
            // Android 12+ entra automaticamente porque os parâmetros são
            // atualizados pelo root enquanto há mídia ativa.
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) return
            // Android 7.x (minSdk 24) não tem PictureInPictureParams.
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
            runCatching {
                enterPictureInPictureMode(createPipParams())
                DiagnosticsLogger.log("player", "pip_requested")
            }
        }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        startup.value = parseStartup(intent)
        startupToken.longValue += 1
        DiagnosticsLogger.log("app", "main_activity_new_intent", mapOf("startup" to (startup.value ?: "")))
    }

    private fun parseStartup(intent: android.content.Intent?): String? = when (intent?.action) {
        // ADD-05: `streamworks://addon?url=…` e `stremio://…`. A URL fica no
        // `AddonLink` e só preenche o campo da tela Addons.
        android.content.Intent.ACTION_VIEW ->
            com.streamworks.android.data.AddonLink.urlFrom(intent.dataString)?.let {
                com.streamworks.android.data.AddonLink.offer(it)
                "addons"
            }
        "com.streamworks.android.OPEN_CATEGORY" -> intent.getStringExtra("category")?.let { "cat:$it" }
        "com.streamworks.android.OPEN_FAVORITES" -> "favorites"
        "com.streamworks.android.OPEN_RECENTS" -> "recents"
        else -> null
    }
}
