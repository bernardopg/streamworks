package com.streamworks.android.ui

import com.streamworks.android.ui.theme.Radius
import com.streamworks.android.ui.theme.Space
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.groupName
import com.streamworks.android.data.GuideInfo
import com.streamworks.android.data.GuideProgramme
import com.streamworks.android.data.programmeProgress
import com.streamworks.android.data.programmeWindow

/** Linha de identificação do painel: categoria, qualidade, fonte e posição. */
internal fun channelInfoLine(group: ChannelGroup, quality: String, sourceName: String?, position: Pair<Int, Int>?): String =
    listOfNotNull(
        group.groupName.ifBlank { null },
        quality.ifBlank { null },
        sourceName,
        position?.let { (index, total) -> "canal ${index + 1} de $total" },
    ).joinToString("  ·  ")

/** Texto do guia quando não há programa para mostrar; `null` omite a linha. */
internal fun guideStatusText(guide: GuideInfo?): String? = when (guide) {
    null -> "Carregando o guia…"
    GuideInfo.Unavailable -> null
    GuideInfo.Preparing -> "O servidor está montando o guia. Tente de novo em instantes."
    GuideInfo.Empty -> "Sem programação para este canal."
    is GuideInfo.Failed -> guide.message
    is GuideInfo.Found -> null
}

/**
 * Painel do canal (teclas INFO/GUIDE, ATV-06): identificação e o que passa
 * agora e a seguir. Só informa: não recebe foco, então as teclas continuam
 * com o player, e some sozinho.
 */
@Composable
internal fun ChannelInfoPanel(
    group: ChannelGroup,
    quality: String,
    sourceName: String?,
    position: Pair<Int, Int>?,
    guide: GuideInfo?,
    nowSeconds: Long,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier
            .safeAreaPadding()
            .padding(Space.dp16)
            .widthIn(max = 720.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(Radius.Panel.dp))
            .background(SW.Surface94)
            .padding(horizontal = 18.dp, vertical = 14.dp)
            .testTag("channel-info-panel"),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.dp12)) {
            ChannelLogo(
                logo = group.logo,
                name = group.display_name,
                fallbackKey = group.key,
                modifier = Modifier.size(48.dp).clip(RoundedCornerShape(Radius.Chip.dp)),
                fallbackLogos = group.variants.map { it.logo },
            )
            Column(Modifier.weight(1f)) {
                Text(group.display_name, color = Color.White, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(channelInfoLine(group, quality, sourceName, position), color = SW.TextMuted, style = MaterialTheme.typography.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        GuideBlock(guide, nowSeconds)
    }
}

/** O que passa agora, com a barra, e a seguir; sem programa, o motivo. */
@Composable
internal fun GuideBlock(guide: GuideInfo?, nowSeconds: Long, modifier: Modifier = Modifier) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (guide is GuideInfo.Found) {
            guide.entry.now?.let { ProgrammeRow("Agora", it, programmeProgress(it, nowSeconds)) }
            guide.entry.next?.let { ProgrammeRow("A seguir", it, null) }
        }
        guideStatusText(guide)?.let {
            Text(it, color = if (guide is GuideInfo.Failed) SW.Rose else SW.TextSecondary, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

@Composable
private fun ProgrammeRow(label: String, programme: GuideProgramme, progress: Float?) {
    Column(verticalArrangement = Arrangement.spacedBy(Space.dp4)) {
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(label.uppercase(), color = if (progress != null) SW.VioletSoft else SW.TextMuted, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            Text(programmeWindow(programme), color = SW.TextMuted, style = MaterialTheme.typography.labelMedium)
        }
        Text(programme.title, color = SW.TextPrimary, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
        if (progress != null) {
            Box(Modifier.fillMaxWidth().height(4.dp).background(SW.GlassFill, RoundedCornerShape(2.dp))) {
                Box(Modifier.fillMaxWidth(progress.coerceIn(0.01f, 1f)).height(4.dp).background(SW.Violet, RoundedCornerShape(2.dp)))
            }
            if (programme.description.isNotBlank()) {
                Text(programme.description, color = SW.TextSecondary, style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}
