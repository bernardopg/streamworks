package com.streamworks.android.player

import android.content.Context
import android.content.Intent
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService

/** O serviço, não a superfície Compose, mantém a sessão ao apagar a tela. */
class MediaPlaybackService : MediaSessionService() {
    private var playback: PlaybackController? = null
    override fun onCreate() {
        super.onCreate()
        playback = PlaybackOwner.attachService(this)
        playback?.let { addSession(it.mediaSession) }
    }
    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = playback?.mediaSession
    override fun onTaskRemoved(rootIntent: Intent?) {
        if (playback?.activePlayer?.playWhenReady != true) stopSelf()
    }
    override fun onDestroy() {
        playback?.let { removeSession(it.mediaSession) }
        playback = null
        PlaybackOwner.detachService()
        super.onDestroy()
    }
}

/** Acesso na thread principal: uma sessão compartilhada entre Activity e serviço. */
internal object PlaybackOwner {
    private var instance: PlaybackController? = null
    private var uiOwners = 0
    private var serviceAttached = false
    private fun controller(context: Context): PlaybackController = instance ?: PlaybackController(context.applicationContext).also { instance = it }
    fun acquireUi(context: Context): PlaybackController { uiOwners++; return controller(context) }
    fun releaseUi() { uiOwners = (uiOwners - 1).coerceAtLeast(0); releaseIfUnused() }
    fun attachService(context: Context): PlaybackController { serviceAttached = true; return controller(context) }
    fun detachService() { serviceAttached = false; releaseIfUnused() }
    private fun releaseIfUnused() {
        if (uiOwners == 0 && !serviceAttached) { instance?.release(); instance = null }
    }
}
