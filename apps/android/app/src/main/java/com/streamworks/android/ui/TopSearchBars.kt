package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.InputTransformation
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.foundation.text.input.then
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
// ---- Top bar -------------------------------------------------------------

@Composable
fun TopBar(
    title: String,
    /** `null` na TV: o cabeçalho só tem a marca e as ações (ATV-16). */
    subtitle: String?,
    onSettings: () -> Unit,
) {
    Row(
        Modifier.fillMaxWidth().readingGroup(-1f).padding(horizontal = 14.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.dp8)) {
            BrandMark(32.dp)
            Column(Modifier.weight(1f)) {
                Text(title, color = SW.TextPrimary, style = MaterialTheme.typography.titleLarge, maxLines = titleLines(), overflow = TextOverflow.Ellipsis)
                if (subtitle != null) Text(subtitle, color = SW.VioletSoft, style = MaterialTheme.typography.labelMedium, maxLines = titleLines(), overflow = TextOverflow.Ellipsis)
            }
        }
        Box(
            Modifier.size(48.dp).clip(CircleShape).glassSurface(24).focusHalo(24).clickable(onClick = onSettings),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Filled.Settings, "Configurações", tint = SW.TextPrimary)
        }
    }
}

// ---- Search bar (overlay) ------------------------------------------------

// A colagem pode trazer quebras de linha mesmo com o IME em linha única.
internal val SingleLineInput = InputTransformation {
    for (i in length - 1 downTo 0) {
        if (charAt(i) == '\n' || charAt(i) == '\r') replace(i, i + 1, " ")
    }
}

@Composable
fun SearchBar(
    query: String,
    onQueryChange: (String) -> Unit,
    onSubmit: () -> Unit,
    onClose: () -> Unit,
    readOnly: Boolean = false,
) {
    val state = remember { TextFieldState(query) }
    // Só uma mudança externa deve substituir a seleção e a composição do IME.
    LaunchedEffect(query) {
        if (query != state.text.toString()) state.setTextAndPlaceCursorAtEnd(query)
    }
    val focusManager = androidx.compose.ui.platform.LocalFocusManager.current
    Row(
        Modifier
            .fillMaxWidth()
            .background(SW.Ink)
            .safeAreaPadding()
            .padding(horizontal = Space.dp16, vertical = Space.dp8),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(
            Modifier
                .weight(1f)
                .clip(RoundedCornerShape(Radius.Card.dp))
                .glassSurface(Radius.Card, strong = true)
                .padding(horizontal = Space.dp8, vertical = if (readOnly) Space.dp12 else 0.dp)
                .phoneTarget(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(Icons.Filled.Search, contentDescription = null, tint = SW.VioletSoft, modifier = Modifier.size(20.dp))
            // Na TV o texto vem do teclado do app (TvKeyboard): um campo editável
            // abriria o teclado de toque do sistema, que o D-pad não opera.
            if (readOnly) Text(
                query.ifEmpty { "Buscar títulos e canais" },
                color = if (query.isEmpty()) SW.TextMuted else SW.TextPrimary,
                style = MaterialTheme.typography.bodyLarge,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            ) else androidx.compose.foundation.text.BasicTextField(
                state = state,
                inputTransformation = SingleLineInput.then {
                    val edited = asCharSequence().toString()
                    if (!edited.contentEquals(originalText)) onQueryChange(edited)
                },
                lineLimits = TextFieldLineLimits.SingleLine,
                modifier = Modifier.weight(1f).phoneTarget(),
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = SW.TextPrimary),
                cursorBrush = androidx.compose.ui.graphics.SolidColor(SW.VioletSoft),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                onKeyboardAction = {
                    // "Buscar" recolhe o teclado: ele cobria metade dos resultados.
                    focusManager.clearFocus()
                    onSubmit()
                },
                decorator = { inner ->
                    Box(contentAlignment = Alignment.CenterStart) {
                        if (query.isEmpty()) {
                            Text("Buscar títulos e canais", color = SW.TextMuted, style = MaterialTheme.typography.bodyLarge)
                        }
                        inner()
                    }
                },
            )
            if (query.isNotEmpty() && !readOnly) {
                Icon(
                    Icons.Filled.Close,
                    contentDescription = "Limpar",
                    tint = SW.TextMuted,
                    modifier = Modifier.size(48.dp).clickable { onQueryChange("") }.padding(15.dp),
                )
            }
        }
        Text(
            "Cancelar",
            color = SW.VioletSoft,
            style = MaterialTheme.typography.labelLarge,
            modifier = Modifier.clip(RoundedCornerShape(Radius.Small.dp)).focusHalo(Radius.Small).clickable(onClick = onClose).phoneTextTarget().padding(6.dp),
        )
    }
}
