package com.streamworks.benchmark

import android.content.Intent
import android.view.KeyEvent
import androidx.benchmark.macro.BaselineProfileMode
import androidx.benchmark.macro.CompilationMode
import androidx.benchmark.macro.FrameTimingMetric
import androidx.benchmark.macro.MacrobenchmarkScope
import androidx.benchmark.macro.StartupMode
import androidx.benchmark.macro.StartupTimingMetric
import androidx.benchmark.macro.junit4.BaselineProfileRule
import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import androidx.test.filters.SdkSuppress
import androidx.test.uiautomator.By
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.Until
import org.junit.Rule
import org.junit.Test

private const val APP = "com.streamworks.android"

private fun releaseRule(line: String) = "Lcom/streamworks/android/BenchmarkActivity" !in line

private fun MacrobenchmarkScope.await(selector: BySelector) =
    checkNotNull(device.wait(Until.findObject(selector), 30_000)) { "Ausente na tela: $selector" }

private fun MacrobenchmarkScope.openHome(tv: Boolean = false) {
    startActivityAndWait(
        Intent().setClassName(APP, "$APP.BenchmarkActivity")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
            .putExtra("tv", tv),
    )
    await(By.text(if (tv) "Ao vivo" else "Assistir"))
}

private fun MacrobenchmarkScope.scrollHome() {
    val x = device.displayWidth / 2
    val y = device.displayHeight / 5
    repeat(3) { device.swipe(x, 4 * y, x, y, 30) }
    device.waitForIdle()
    check(!device.hasObject(By.text("Assistir"))) { "A tela inicial não rolou" }
}

@SdkSuppress(minSdkVersion = 33)
class ProfileGenerator {
    @get:Rule val rule = BaselineProfileRule()

    @Test fun phone() = rule.collect(
        APP, maxIterations = 5, filterPredicate = ::releaseRule,
    ) {
        pressHome()
        openHome()
        scrollHome()
        await(By.textContains("Canal grupo")).click()
        await(By.desc("Voltar"))
        await(By.text("Assistir")).click()
        await(By.desc("Fechar player"))
    }

    @Test fun television() = rule.collect(
        APP, maxIterations = 5, filterPredicate = ::releaseRule,
    ) {
        pressHome()
        openHome(tv = true)
        device.pressKeyCode(KeyEvent.KEYCODE_DPAD_CENTER)
        await(By.text("Todos"))
        // O texto é filho do componente que recebe o foco. O efeito de OK
        // (o controle do player visível) confirma o destino da tecla.
        await(By.text("Assistir"))
        device.waitForIdle()
        device.pressKeyCode(KeyEvent.KEYCODE_DPAD_DOWN)
        device.waitForIdle()
        device.pressKeyCode(KeyEvent.KEYCODE_DPAD_CENTER)
        await(By.desc("Fechar player"))
    }
}

@SdkSuppress(minSdkVersion = 33)
class HomeBenchmark {
    @get:Rule val rule = MacrobenchmarkRule()

    @Test fun coldStart() = rule.measureRepeated(
        packageName = APP,
        metrics = listOf(StartupTimingMetric()),
        compilationMode = CompilationMode.Partial(BaselineProfileMode.Require),
        startupMode = StartupMode.COLD,
        iterations = 5,
        setupBlock = { pressHome() },
    ) {
        openHome()
        // O trace precisa incluir o quadro do RenderThread após reportFullyDrawn.
        device.waitForIdle()
    }

    @Test fun scroll() = rule.measureRepeated(
        packageName = APP,
        metrics = listOf(FrameTimingMetric()),
        compilationMode = CompilationMode.Partial(BaselineProfileMode.Require),
        iterations = 5,
        setupBlock = {
            // Cada amostra começa no topo, mesmo se a tarefa anterior for retomada.
            killProcess()
            openHome()
            device.waitForIdle()
        },
    ) { scrollHome() }
}
