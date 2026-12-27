package com.streamworks.android

import android.os.Looper
import org.junit.Assert.assertTrue
import org.robolectric.Shadows.shadowOf
import java.time.Duration

/**
 * Espera [condition] valer, com a fila da thread principal andando. No
 * Robolectric ela só anda quando o teste pede, e é nela que o `viewModelScope`
 * retoma depois de cada pedido de rede. O relógio dela adianta 10 ms por volta.
 */
internal fun awaitMain(what: String, timeoutMs: Long = 10_000, condition: () -> Boolean) {
    val deadline = System.nanoTime() + timeoutMs * 1_000_000
    val main = shadowOf(Looper.getMainLooper())
    main.idle()
    while (!condition() && System.nanoTime() < deadline) {
        Thread.sleep(5)
        main.idleFor(Duration.ofMillis(10))
    }
    assertTrue("não aconteceu a tempo: $what", condition())
}
