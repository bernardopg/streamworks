package com.streamworks.android

import android.os.Looper
import android.os.SystemClock
import android.view.KeyEvent
import android.view.WindowManager
import android.view.inspector.WindowInspector
import androidx.compose.ui.test.junit4.ComposeTestRule
import androidx.test.platform.app.InstrumentationRegistry

/**
 * Aperta e solta uma tecla na janela com foco.
 *
 * No aparelho a tecla passa pela instrumentação, como a de um controle real. No
 * Robolectric o teste já roda na thread principal, onde `sendKeyDownUpSync` é
 * proibido: ali a tecla vai direto para a janela de cima que tem o foco.
 */
internal fun pressKey(code: Int) {
    if (Looper.myLooper() != Looper.getMainLooper()) {
        InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(code)
        return
    }
    // O Robolectric não passa o foco de janela para um diálogo que abre por cima:
    // vale a última janela aberta que aceita teclas.
    val window = WindowInspector.getGlobalWindowViews().last {
        val flags = (it.layoutParams as? WindowManager.LayoutParams)?.flags ?: 0
        flags and WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE == 0
    }
    // A tecla entregue direto à view não atravessa a raiz da janela. É ela que,
    // no aparelho, sai do modo de toque na primeira tecla e, se nada tinha foco,
    // gasta a tecla para entrar na tela. O que ela faz é repetido aqui.
    if (window.isInTouchMode) {
        val focused = window.findFocus()
        (focused ?: window).requestFocusFromTouch()
        if (focused == null && window.findFocus() != null) return
    }
    val handled = window.dispatchKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
    if (!handled && window.findFocus() == null) window.restoreDefaultFocus()
    window.dispatchKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
}

/**
 * Espera uma condição que depende de `delay` ou de outra thread do app. No
 * Robolectric o relógio e a fila da thread principal só andam quando o teste
 * pede: dormir pelo `SystemClock` adianta um e `waitForIdle` esvazia a outra.
 * No aparelho são 20 ms entre uma leitura e outra.
 */
internal fun ComposeTestRule.waitForApp(timeoutMillis: Long, condition: () -> Boolean) = waitUntil(timeoutMillis) {
    SystemClock.sleep(20)
    waitForIdle()
    condition()
}
