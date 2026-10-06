package com.streamworks.android.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.repeatOnLifecycle
import coil3.compose.AsyncImage
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.data.VodTitle

@Composable
internal fun RemoteHubScreen(base: String, operations: Boolean, onClose: () -> Unit, onPlay: (ChannelGroup) -> Unit) {
    val vm: RemoteHubViewModel = viewModel()
    val state by vm.state.collectAsStateWithLifecycle()
    LaunchedEffect(base, operations) { vm.connect(base, operations) }
    DisposableEffect(vm) { onDispose { vm.disconnect() } }
    // Poll somente enquanto a tela de operações estiver STARTED.
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(vm, base, operations, lifecycle) {
        if (operations && base.isNotBlank()) lifecycle.repeatOnLifecycle(androidx.lifecycle.Lifecycle.State.STARTED) {
            while (true) { kotlinx.coroutines.delay(5000); vm.refreshStatus() }
        }
    }
    BackHandler { if (!operations && state.series != null) vm.load() else onClose() }
    Column(Modifier.fillMaxSize().background(SW.Ink).systemBarsPadding().imePadding().padding(horizontal = 18.dp)) {
        Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(if (operations) "Operações" else "Cinema", color = SW.TextPrimary, style = MaterialTheme.typography.headlineMedium)
                Text(if (operations) "Controle da sua máquina" else "Filmes, séries e programas", color = SW.TextMuted)
            }
            TextButton(onClick = onClose) { Text("Fechar") }
        }
        state.error?.let { Text(it, color = SW.Rose, modifier = Modifier.padding(vertical = 8.dp)) }
        if (operations) OperationsContent(state, vm) else CinemaContent(state, vm, onPlay)
    }
}

@Composable
internal fun ColumnScope.CinemaContent(state: RemoteHubState, vm: RemoteHubViewModel, onPlay: (ChannelGroup) -> Unit) {
    var query by remember { mutableStateOf("") }
    var detail by remember { mutableStateOf<VodTitle?>(null) }
    if (state.series == null) {
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(listOf("movies" to "Filmes", "series" to "Séries", "recordings" to "Programas")) { (kind, title) ->
                FilterChip(selected = kind == state.kind, onClick = { vm.load(kind, query) }, label = { Text(title) })
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(query, { query = it }, label = { Text("Buscar no Cinema") }, singleLine = true, modifier = Modifier.weight(1f))
            TextButton(onClick = { vm.load(query = query) }) { Text("Buscar") }
        }
    } else {
        TextButton(onClick = { vm.load() }) { Text("Voltar às séries") }
        Text(state.series.title, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(state.seasons) { season ->
                FilterChip(selected = state.season == season.season, onClick = { vm.episodes(state.series, season.season) }, label = { Text("Temporada ${season.season}") })
            }
        }
    }
    state.message?.let { Text(it, color = SW.TextMuted, modifier = Modifier.padding(vertical = 8.dp)) }
    if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = 8.dp))
    if (!state.loading && state.items.isEmpty()) {
        Text("Nenhum título disponível para esta seleção.", color = SW.TextSecondary, modifier = Modifier.padding(vertical = 24.dp))
        OutlinedButton(onClick = { state.series?.let { vm.episodes(it, state.season) } ?: vm.load() }) { Text("Tentar novamente") }
    }
    LazyVerticalGrid(GridCells.Adaptive(148.dp), modifier = Modifier.weight(1f), contentPadding = PaddingValues(vertical = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        items(state.items, key = { it.id }) { item ->
            Card(onClick = { if (state.kind == "series" && state.series == null) vm.episodes(item) else detail = item }, colors = CardDefaults.cardColors(containerColor = SW.Elevated)) {
                Box(Modifier.fillMaxWidth().aspectRatio(2f / 3f).background(SW.Surface), contentAlignment = Alignment.Center) {
                    Text(item.title.take(1), color = SW.TextMuted, style = MaterialTheme.typography.displayLarge)
                    val poster = item.meta?.poster_path.orEmpty()
                    AsyncImage(model = if (poster.startsWith('/')) "https://image.tmdb.org/t/p/w342$poster" else item.logo, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
                }
                Text(item.meta?.title?.ifBlank { item.title } ?: item.title, modifier = Modifier.padding(10.dp), maxLines = 2, overflow = TextOverflow.Ellipsis, color = SW.TextPrimary, style = MaterialTheme.typography.titleSmall)
                Text(if (state.series != null) "Episódio ${item.episode ?: "—"}" else "${item.year ?: item.meta?.year ?: "—"}  ${item.genre}", modifier = Modifier.padding(start = 10.dp, end = 10.dp, bottom = 12.dp), maxLines = 1, overflow = TextOverflow.Ellipsis, color = SW.TextMuted)
            }
        }
    }
    if (state.series == null) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        TextButton(onClick = { vm.load(offset = (state.offset - 40).coerceAtLeast(0)) }, enabled = !state.loading && state.offset > 0) { Text("Anterior") }
        Text("${state.offset + if (state.items.isEmpty()) 0 else 1}–${state.offset + state.items.size} de ${state.total}", color = SW.TextMuted, modifier = Modifier.padding(top = 12.dp))
        TextButton(onClick = { vm.load(offset = state.offset + 40) }, enabled = !state.loading && state.offset + state.items.size < state.total) { Text("Próxima") }
    }
    detail?.let { item ->
        AlertDialog(onDismissRequest = { detail = null }, title = { Text(item.meta?.title?.ifBlank { item.title } ?: item.title) },
            text = { Text(item.meta?.overview?.ifBlank { "${item.genre} · ${item.source}" } ?: "${item.genre} · ${item.source}", modifier = Modifier.heightIn(max = 320.dp).verticalScroll(rememberScrollState())) },
            confirmButton = { TextButton(enabled = item.url.startsWith("http://") || item.url.startsWith("https://"), onClick = { detail = null; onPlay(item.toPlaybackGroup()) }) { Text("Assistir") } },
            dismissButton = { TextButton(onClick = { detail = null }) { Text("Voltar") } })
    }
}

@Composable
internal fun ColumnScope.OperationsContent(state: RemoteHubState, vm: RemoteHubViewModel) {
    var token by remember { mutableStateOf("") }
    var confirmation by remember { mutableStateOf<String?>(null) }
    LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(bottom = 24.dp)) {
        item {
            Text(if (state.status?.running == true) "Job em execução" else if (state.status != null) "Sem job em execução" else "Consultando servidor…", color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge)
            state.status?.let { Text("${it.kind} ${it.preset} · saída ${it.exitcode ?: "—"}", color = SW.TextMuted) }
            TextButton(onClick = vm::refreshStatus) { Text("Atualizar estado") }
            Text("Token de controle separado do catálogo, protegido e vinculado a esta máquina.", color = SW.TextMuted)
            OutlinedTextField(token, { token = it }, label = { Text(if (state.tokenConfigured) "Token configurado · substituir" else "Token de controle") }, visualTransformation = PasswordVisualTransformation(), singleLine = true, modifier = Modifier.fillMaxWidth())
            Row {
                TextButton(onClick = { vm.saveControlToken(token); token = "" }, enabled = token.isNotBlank()) { Text("Salvar token") }
                if (state.tokenConfigured) TextButton(onClick = vm::clearControlToken) { Text("Remover token") }
            }
            state.message?.let { Text(it, color = SW.Emerald) }
            if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        }
        items(listOf("validate" to "Validação rápida", "update" to "Executar pipeline completo", "fetch" to "Baixar fontes", "merge" to "Mesclar fontes", "normalize" to "Normalizar", "profiles" to "Gerar perfis", "archive" to "Arquivar", "dashboard" to "Gerar dashboard")) { (action, label) ->
            OutlinedButton(modifier = Modifier.fillMaxWidth(), onClick = { confirmation = action }, enabled = state.tokenConfigured && !state.loading && state.status?.running != true) { Text(label) }
        }
        if (state.status?.running == true) item {
            OutlinedButton(onClick = { confirmation = "cancel" }, enabled = state.tokenConfigured && state.status.job_id.isNotBlank() && !state.loading) { Text("Cancelar job") }
        }
        item { Text("Log do servidor", color = SW.TextPrimary, style = MaterialTheme.typography.titleMedium) }
        items(state.status?.log.orEmpty().takeLast(100)) { line -> Text(line, color = SW.TextMuted, style = MaterialTheme.typography.bodySmall) }
    }
    confirmation?.let { action ->
        AlertDialog(onDismissRequest = { confirmation = null }, title = { Text("Confirmar operação remota") },
            text = { Text("A operação '$action' alterará o estado do serviço na sua máquina. Deseja continuar?") },
            confirmButton = { TextButton(onClick = { confirmation = null; vm.operate(action) }) { Text("Executar") } },
            dismissButton = { TextButton(onClick = { confirmation = null }) { Text("Não executar") } })
    }
}
