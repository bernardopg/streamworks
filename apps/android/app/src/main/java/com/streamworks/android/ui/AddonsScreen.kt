package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.runtime.collectAsState
import androidx.compose.foundation.layout.FlowRow
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.streamworks.android.addons.AddonNet
import com.streamworks.android.addons.LocalNetworkPermission
import com.streamworks.android.data.AddonLink
import com.streamworks.android.data.AddonPreferences
import com.streamworks.android.data.audioPreferenceLabel
import com.streamworks.android.data.InstalledAddon
import com.streamworks.android.data.looksLikeAddonUrl
import com.streamworks.android.data.looksLikeListUrl
import com.streamworks.android.data.summary

/*
 * ADD-05: gestão dos addons do servidor pelo aparelho. Ver a lista é de
 * qualquer aparelho pareado; instalar, habilitar e remover exige o escopo
 * "addons" na credencial, que o dono marca ao emitir o token no Hub. Na TV
 * não há campo de URL: o teclado do app não tem os sinais de uma URL, e o
 * addon instalado pelo celular ou pelo Hub aparece aqui na hora, porque o
 * registro é do servidor.
 *
 * ADD-09: a lista M3U e a conta Xtream do usuário entram pelo mesmo caminho
 * (o servidor baixa a lista e a instala como addon), no celular. A senha não
 * fica no aparelho: vai uma vez ao servidor e o campo é limpo.
 */

internal fun addonHealthLabel(addon: InstalledAddon): String = when {
    !addon.enabled -> "Desabilitado"
    addon.health == "paused" -> "Em pausa"
    addon.health == "degraded" -> "Com falhas"
    else -> "Respondendo"
}

internal fun addonSummary(addon: InstalledAddon): String {
    val names = mapOf("catalog" to "catálogo", "meta" to "fichas", "stream" to "streams", "subtitles" to "legendas")
    val parts = addon.resources.map { names[it] ?: it }.toMutableList()
    if (addon.catalogs > 0) parts += if (addon.catalogs == 1) "1 fileira" else "${addon.catalogs} fileiras"
    if (addon.p2p) parts += "P2P"
    if (addon.adult) parts += "adulto"
    return parts.joinToString(" · ")
}

@Composable
internal fun AddonsScreen(state: RemoteHubState, vm: RemoteHubViewModel, onClose: () -> Unit, backFocus: FocusRequester? = null) {
    val tv = LocalFormFactor.current == FormFactor.TV
    var pairing by remember { mutableStateOf(false) }
    if (tv && pairing) vm.pairingService?.let { service ->
        AddonPairDialog(service, vm::installPairedAddon, vm::loadAddons) { pairing = false }
    }
    var url by remember { mutableStateOf("") }
    val addonField = remember { FocusRequester() }
    val canInstall = state.error == null && state.canManageAddons && (!tv || state.standalone)
    // Link `streamworks://addon` ou `stremio://` que abriu o app: preenche o
    // campo, e instalar continua sendo um toque (ADD-05).
    val link by AddonLink.flow.collectAsState()
    LaunchedEffect(link) {
        if (!tv) AddonLink.take()?.let { url = it; vm.addonLinkReceived() }
    }
    val uriHandler = LocalUriHandler.current
    // Remover pede uma segunda confirmação no mesmo botão.
    var confirming by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxSize().safeAreaPadding().imePadding().padding(horizontal = 18.dp)) {
        ScreenHeader(
            "Addons",
            if (state.addons.isEmpty()) "Catálogos, streams e legendas de serviços que você instala"
            else (if (state.addons.size == 1) "1 addon" else "${state.addons.size} addons") + if (state.standalone) " neste aparelho" else " no servidor",
            onClose,
            backFocus,
        )
        if (state.loading && state.addons.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = Space.dp8), color = SW.Violet)
        state.error?.let { StateMessage(it, "Tentar novamente", vm::loadAddons, SW.Rose) }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(bottom = Space.dp24)) {
            item {
                Column(verticalArrangement = Arrangement.spacedBy(Space.dp8), modifier = Modifier.widthIn(max = 760.dp)) {
                    Text(
                        "O StreamWorks não distribui nem recomenda addons. O que um addon entrega é responsabilidade de quem o instalou. " +
                            if (state.standalone) "Sem servidor, o addon vê o endereço IP deste aparelho e o título consultado."
                            else "O addon vê o endereço IP do servidor e o título consultado.",
                        color = SW.TextMuted, style = MaterialTheme.typography.bodySmall,
                    )
                    // ADD-06: vale para a ordem dos streams em todo título de addon.
                    Text("Áudio preferido", color = SW.TextSecondary, style = MaterialTheme.typography.labelLarge)
                    FlowRow(
                        if (tv && canInstall) Modifier.focusProperties { down = addonField } else Modifier,
                        horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(Space.dp8),
                    ) {
                        AddonPreferences.AUDIO_CHOICES.forEach { choice ->
                            AddonAction(audioPreferenceLabel(choice), enabled = true, primary = state.addonAudio == choice) { vm.setAddonAudio(choice) }
                        }
                    }
                    when {
                        state.error != null -> Unit
                        !state.canManageAddons -> Text(
                            "Este aparelho só lê os addons. Para instalar ou remover por aqui, emita o token dele no Hub (Configurações → Aparelhos) com a opção de addons.",
                            color = SW.TextSecondary, style = MaterialTheme.typography.bodyMedium,
                        )
                        tv && !state.standalone -> {
                            AddonAction("Instalar sem digitar", enabled = !state.addonBusy, primary = true) { pairing = true }
                        }
                        else -> {
                            if (tv) Text(
                                "Para instalar sem digitar, conecte a TV ao servidor em Conexões.",
                                color = SW.TextSecondary, style = MaterialTheme.typography.bodyMedium,
                            )
                            AddonField(
                                "URL do addon (https://…/manifest.json)", url, KeyboardType.Uri, Modifier.focusRequester(addonField),
                                onDone = { if (looksLikeAddonUrl(url)) { vm.installAddon(url); url = "" } },
                            ) { url = it }
                            AddonAction(
                                if (state.addonBusy) "Aguarde…" else "Instalar",
                                enabled = !state.addonBusy && looksLikeAddonUrl(url),
                                primary = true,
                                modifier = Modifier.focusProperties { up = addonField },
                            ) { vm.installAddon(url); url = "" }
                            // O aviso fica junto do botão que o causou: no fim da tela ele
                            // saía da área visível e o toque parecia não ter feito nada.
                            if (state.addonNoticeAt == "install") AddonNotice(state.addonNotice)
                            ListForm(state, vm)
                            if (state.standalone) {
                                // Sem servidor no meio, o aparelho fala direto com o addon e a lista.
                                Text(
                                    "Sem servidor: addons, listas e senhas ficam neste aparelho, cifrados. Rede da casa e tailnet ficam bloqueadas até você liberar.",
                                    color = SW.TextMuted, style = MaterialTheme.typography.bodySmall,
                                )
                                // Android 17: além da liberação do app, o sistema tem a
                                // permissão dele. Negada, a conexão só expira.
                                val context = LocalContext.current
                                var localGranted by remember { mutableStateOf(LocalNetworkPermission.granted(context)) }
                                val askLocal = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
                                    localGranted = granted
                                    if (!granted) vm.showAddonNotice(AddonNet.LOCAL_PERMISSION_MESSAGE)
                                }
                                LifecycleResumeEffect(Unit) {
                                    // Volta das Configurações do aparelho com a permissão já concedida.
                                    localGranted = LocalNetworkPermission.granted(context)
                                    onPauseOrDispose { }
                                }
                                AddonAction(
                                    localNetworkLabel(state.allowLocal, localGranted),
                                    enabled = true, primary = state.allowLocal && localGranted,
                                ) {
                                    if (state.allowLocal && !localGranted) askLocal.launch(LocalNetworkPermission.NAME)
                                    else {
                                        if (!state.allowLocal && !localGranted) askLocal.launch(LocalNetworkPermission.NAME)
                                        vm.setAllowLocal(!state.allowLocal)
                                    }
                                }
                            }
                        }
                    }
                    if (state.addonNoticeAt !in setOf("install", "list")) AddonNotice(state.addonNotice)
                    state.addonConfigureUrl?.takeIf { !tv }?.let { page ->
                        // A página é HTML do addon: abre no navegador, nunca dentro do app.
                        Text(
                            "A página do addon abre no navegador. Depois de salvar, use o botão de instalar no StreamWorks que ela oferecer, ou copie a URL do manifesto e cole acima" +
                                if (state.addonConfigureNeeded) "." else ": a URL nova substitui a configuração atual.",
                            color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall,
                        )
                        AddonAction("Abrir página de configuração", enabled = true, primary = true) {
                            runCatching { uriHandler.openUri(page) }
                        }
                    }
                    if (state.error == null && !state.loading && state.addons.isEmpty()) {
                        Text(if (state.standalone) "Nenhum addon instalado neste aparelho." else "Nenhum addon instalado no servidor.", color = SW.TextSecondary, style = MaterialTheme.typography.titleSmall)
                    }
                }
            }
            items(state.addons, key = { it.id }) { addon ->
                Column(
                    Modifier.fillMaxWidth().widthIn(max = 760.dp).background(SW.GlassFill, RoundedCornerShape(Radius.Card.dp))
                        // Só leitura, o cartão não tem botão: sem foco próprio, o
                        // controle não descia e 13 de 18 addons ficavam fora da tela.
                        .then(if (state.canManageAddons) Modifier else Modifier.focusHalo(Radius.Card).focusable())
                        .padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    // Lista do usuário: tipo e contagens no lugar da versão e da descrição do addon interno.
                    val list = state.addonLists[addon.id]
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
                        Text(addon.name.ifBlank { addon.id }, color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                        if (list == null && addon.version.isNotBlank()) Text("v${addon.version}", color = SW.TextMuted, style = MaterialTheme.typography.labelSmall)
                        Text(addonHealthLabel(addon), color = if (addon.enabled && addon.health == "ok") SW.Emerald else SW.Rose, style = MaterialTheme.typography.labelMedium)
                    }
                    if (list != null) {
                        Text(list.summary(), color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall)
                        if (list.error.isNotBlank()) Text("Não foi possível reler a lista: ${list.error}. O conteúdo anterior continua valendo.", color = SW.Rose, style = MaterialTheme.typography.labelMedium)
                    } else {
                        if (addon.description.isNotBlank()) Text(addon.description, color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        addonSummary(addon).takeIf { it.isNotBlank() }?.let { Text(it, color = SW.TextMuted, style = MaterialTheme.typography.labelMedium) }
                    }
                    if (addon.health != "ok" && addon.last_error_message.isNotBlank()) Text("Última falha: ${addon.last_error_message}.", color = SW.Rose, style = MaterialTheme.typography.labelMedium)
                    if (state.canManageAddons) FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(Space.dp8), modifier = Modifier.padding(top = Space.dp4)) {
                        AddonAction(if (addon.enabled) "Desabilitar" else "Habilitar", enabled = !state.addonBusy) {
                            confirming = null
                            vm.setAddonEnabled(addon.id, !addon.enabled)
                        }
                        AddonAction(if (confirming == addon.id) "Confirmar remoção" else "Remover", enabled = !state.addonBusy, danger = true) {
                            if (confirming == addon.id) { confirming = null; vm.removeAddon(addon.id) } else confirming = addon.id
                        }
                        if (addon.configurable && list == null && !tv) AddonAction("Configurar", enabled = !state.addonBusy) {
                            confirming = null
                            vm.configureAddon(addon.id)
                        }
                    }
                }
            }
        }
    }
}

/** Sua lista ou conta: o servidor baixa a lista e ela vira um addon. */
@Composable
private fun ListForm(state: RemoteHubState, vm: RemoteHubViewModel) {
    var account by remember { mutableStateOf(false) }
    var name by remember { mutableStateOf("") }
    var url by remember { mutableStateOf("") }
    var server by remember { mutableStateOf("") }
    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    // Os campos ficam se o servidor recusar; só o que deu certo limpa (inclusive a senha).
    LaunchedEffect(state.addonNotice) {
        if (state.addonNotice == "Lista adicionada." || state.addonNotice == "Conta adicionada.") {
            name = ""; url = ""; server = ""; username = ""; password = ""
        }
    }
    val ready = name.isNotBlank() && if (account) looksLikeListUrl(server) && username.isNotBlank() && password.isNotEmpty() else looksLikeListUrl(url)
    Column(
        Modifier.fillMaxWidth().padding(top = Space.dp8).background(SW.GlassFill, RoundedCornerShape(Radius.Card.dp)).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(Space.dp8),
    ) {
        Text("Sua lista ou conta", color = SW.TextPrimary, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
        Text(
            "Canais, filmes e séries da sua lista aparecem no Cinema, em Addons. " +
                (if (state.standalone) "O aparelho" else "O servidor") + " baixa a lista agora e a relê a cada 12 horas.",
            color = SW.TextMuted, style = MaterialTheme.typography.bodySmall,
        )
        // O D-pad escolhe o vizinho pela distância entre os centros: de um botão
        // estreito, ele pulava os campos, que ocupam a largura toda.
        val firstField = remember { FocusRequester() }
        val lastField = remember { FocusRequester() }
        Row(Modifier.focusProperties { down = firstField }, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            AddonAction("Lista M3U", enabled = !state.addonBusy, primary = !account) { account = false }
            AddonAction("Conta Xtream", enabled = !state.addonBusy, primary = account) { account = true }
        }
        AddonField("Nome", name, modifier = Modifier.focusRequester(firstField)) { name = it.take(60) }
        if (account) {
            AddonField("Servidor (http://servidor:porta)", server, KeyboardType.Uri) { server = it }
            AddonField("Usuário", username) { username = it }
            AddonField("Senha", password, KeyboardType.Password, Modifier.focusRequester(lastField)) { password = it }
        } else {
            AddonField("URL da lista (M3U, XSPF, PLS, JSON ou endereço do Saimo)", url, KeyboardType.Uri, Modifier.focusRequester(lastField)) { url = it }
        }
        AddonAction(if (state.addonBusy) "Baixando…" else "Adicionar", enabled = !state.addonBusy && ready, primary = true, modifier = Modifier.focusProperties { up = lastField }) {
            if (account) vm.addAccount(name, server, username, password) else vm.addList(name, url)
        }
        if (state.addonNoticeAt == "list") AddonNotice(state.addonNotice)
    }
}

/**
 * Na TV, o campo é um botão que abre o teclado do app, como em Conexões. O do
 * sistema abria só de passar o foco pelo campo e ficava com as setas do controle.
 */
@Composable
internal fun AddonField(
    label: String,
    value: String,
    type: KeyboardType = KeyboardType.Text,
    modifier: Modifier = Modifier,
    onDone: (() -> Unit)? = null,
    onChange: (String) -> Unit,
) {
    val secret = type == KeyboardType.Password
    if (LocalFormFactor.current == FormFactor.TV) {
        TvServerField(label, value, secret, modifier, onChange)
        return
    }
    OutlinedTextField(
        value, onChange,
        label = { Text(label) },
        singleLine = true,
        visualTransformation = if (secret) PasswordVisualTransformation() else VisualTransformation.None,
        keyboardOptions = KeyboardOptions(keyboardType = type, imeAction = if (onDone == null) ImeAction.Default else ImeAction.Done),
        keyboardActions = if (onDone == null) KeyboardActions.Default else KeyboardActions(onDone = { onDone() }),
        modifier = modifier.fillMaxWidth(),
    )
}

@Composable
private fun AddonNotice(text: String?) {
    if (text != null) Text(text, color = SW.VioletSoft, style = MaterialTheme.typography.bodyMedium)
}

/** Rótulo do botão de rede local: a liberação do app e a permissão do Android são coisas diferentes. */
internal fun localNetworkLabel(allowed: Boolean, permitted: Boolean): String = when {
    !allowed -> "Liberar rede local"
    !permitted -> "Rede local bloqueada pelo Android"
    else -> "Rede local liberada"
}

@Composable
internal fun AddonAction(label: String, enabled: Boolean, primary: Boolean = false, danger: Boolean = false, modifier: Modifier = Modifier, onClick: () -> Unit) {
    // Na TV, o botão que se desabilita no clique guarda o foco: sem isto a tela
    // voltava ao topo e o aviso do resultado saía de vista.
    val tv = LocalFormFactor.current == FormFactor.TV
    val fill = when {
        !enabled -> SW.GlassFill
        primary -> SW.Violet
        else -> SW.Elevated
    }
    Text(
        label,
        color = if (danger && enabled) SW.Rose else Color.White.copy(alpha = if (enabled) 1f else 0.5f),
        style = MaterialTheme.typography.labelLarge,
        fontWeight = FontWeight.Bold,
        modifier = modifier
            .background(fill, RoundedCornerShape(Radius.Poster.dp))
            .focusHalo(Radius.Poster)
            .clickable(interactionSource = null, indication = null, enabled = enabled || tv) { if (enabled) onClick() }
            .then(if (enabled) Modifier else Modifier.semantics { disabled() })
            .padding(horizontal = 18.dp, vertical = 11.dp),
    )
}
