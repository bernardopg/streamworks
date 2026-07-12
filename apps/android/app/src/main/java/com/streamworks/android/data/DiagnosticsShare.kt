package com.streamworks.android.data

import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider

object DiagnosticsShare {
    fun share(context: Context) {
        DiagnosticsLogger.export(context)
            .onSuccess { file ->
                val uri = FileProvider.getUriForFile(
                    context,
                    "${context.packageName}.files",
                    file,
                )
                val send = Intent(Intent.ACTION_SEND)
                    .setType("application/zip")
                    .putExtra(Intent.EXTRA_STREAM, uri)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                val chooser = Intent.createChooser(send, "Exportar diagnostico")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(chooser)
            }
            .onFailure { error ->
                DiagnosticsLogger.logError("diagnostics", "export_failed", error)
            }
    }
}
