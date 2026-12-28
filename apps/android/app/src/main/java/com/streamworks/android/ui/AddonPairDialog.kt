package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import com.streamworks.android.data.AddonPairService
import com.streamworks.android.data.AddonPairStatus
import com.streamworks.android.data.looksLikeAddonUrl
import io.nayuki.qrcodegen.QrCode
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

private enum class PairStep(val text: String) {
    START("Gerando código…"), WAITING("Aguardando o envio pelo celular ou pelo Hub."),
    INSTALLING("Instalando addon…"), EXPIRED("Código expirado."), REFUSED("Instalação recusada."),
    FAILED("Não foi possível consultar o servidor."), INSTALLED("Addon instalado."),
}

@Composable
internal fun AddonPairDialog(
    service: AddonPairService, install: suspend (String) -> Unit, onInstalled: () -> Unit, close: () -> Unit,
) {
    Dialog(onDismissRequest = close) {
        FocusTrap { AddonPairContent(service, install, onInstalled, close) }
    }
}

@Composable
internal fun AddonPairContent(
    service: AddonPairService, install: suspend (String) -> Unit, onInstalled: () -> Unit, close: () -> Unit,
) {
    var attempt by remember { mutableIntStateOf(0) }
    var step by remember { mutableStateOf(PairStep.START) }
    var code by remember { mutableStateOf("") }
    var page by remember { mutableStateOf("") }
    LaunchedEffect(service, attempt) {
        step = PairStep.START
        try {
            val session = service.startPair()
            if (session.ticket.isBlank() || !Regex("[A-Z0-9]{6}").matches(session.code)) {
                step = PairStep.FAILED
                return@LaunchedEffect
            }
            code = session.code
            page = session.page_url.takeIf {
                val address = it.toHttpUrlOrNull()
                it.toByteArray().size <= 1024 && address != null && address.username.isEmpty() &&
                    address.password.isEmpty() && address.fragment == "/addon-code/$code" && !it.contains(session.ticket)
            }.orEmpty()
            step = PairStep.WAITING
            var installed = false
            var finish = true
            try {
                val result = withTimeoutOrNull(session.expires_in.coerceIn(0, 300) * 1000L) {
                    var answer: AddonPairStatus
                    do {
                        delay(session.poll_seconds.coerceIn(1, 60) * 1000L)
                        answer = service.pairStatus(session.ticket)
                    } while (answer.status == "waiting")
                    answer
                }
                when (result?.status) {
                    "received" -> {
                        step = PairStep.INSTALLING
                        if (looksLikeAddonUrl(result.url)) {
                            install(result.url)
                            installed = true
                        }
                        step = if (installed) PairStep.INSTALLED else PairStep.REFUSED
                    }
                    "installed" -> { finish = false; step = PairStep.INSTALLED }
                    null, "expired" -> { finish = result == null; step = PairStep.EXPIRED }
                    else -> { finish = false; step = PairStep.REFUSED }
                }
                if (step == PairStep.INSTALLED) onInstalled()
            } finally {
                // Fechar a tela revoga o código. Falha na confirmação não desfaz a instalação.
                if (finish) withContext(NonCancellable) {
                    try { service.finishPair(session.ticket, installed) } catch (_: Exception) { /* Expira no servidor. */ }
                }
            }
        } catch (error: CancellationException) {
            throw error
        } catch (_: Exception) {
            step = if (step == PairStep.INSTALLING) PairStep.REFUSED else PairStep.FAILED
        }
    }
    Column(
        Modifier.background(SW.Elevated).verticalScroll(rememberScrollState()).padding(Space.dp16),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(Space.dp8),
    ) {
        Text("Instalar sem digitar", color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
        Text(step.text, color = SW.TextPrimary)
        if (step == PairStep.WAITING) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.dp12)) {
                if (page.isNotEmpty()) PairQr(page)
                Column(Modifier.weight(1f)) {
                    // Lido do sofá e copiado letra a letra no celular.
                    Text(
                        code, color = SW.TextPrimary, fontSize = 44.sp, lineHeight = 52.sp,
                        fontWeight = FontWeight.Bold, letterSpacing = 4.sp, maxLines = 1, softWrap = false,
                    )
                    Text("Hub → Configurações → Addons → Enviar para a TV", color = SW.TextSecondary)
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
            if (step == PairStep.EXPIRED || step == PairStep.REFUSED || step == PairStep.FAILED) {
                AddonAction("Gerar novo código", true, primary = true) { attempt++ }
            }
            AddonAction("Fechar", true, onClick = close)
        }
    }
}

@Composable
private fun PairQr(page: String) {
    val qr = remember(page) { QrCode.encodeText(page, QrCode.Ecc.MEDIUM) }
    Canvas(Modifier.size(156.dp).background(Color.White).semantics { contentDescription = "QR para enviar o addon" }) {
        // Módulos inteiros e margem branca de pelo menos quatro módulos.
        val unit = (size.minDimension / (qr.size + 8)).toInt().toFloat()
        val start = ((size.minDimension - qr.size * unit) / 2).toInt().toFloat()
        for (y in 0 until qr.size) for (x in 0 until qr.size) {
            if (qr.getModule(x, y)) drawRect(Color.Black, Offset(start + x * unit, start + y * unit), Size(unit, unit))
        }
    }
}
