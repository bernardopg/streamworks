package com.streamworks.android.player

/** Recriar a superfície (PiP/rotação) não é um pedido de retry. */
internal fun shouldReplaceMedia(
    url: String, reloadToken: Long, currentUrl: String?, currentReloadToken: Long, hasMedia: Boolean,
): Boolean = !hasMedia || url != currentUrl || reloadToken != currentReloadToken
