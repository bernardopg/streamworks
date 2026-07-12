package com.streamworks.android.player

import android.graphics.Rect

object PipState {
    @Volatile
    var eligible: Boolean = false

    @Volatile
    var sourceRect: Rect? = null
}
