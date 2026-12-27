package com.streamworks.android.data

import android.content.Context
import android.content.Intent
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File

object DiagnosticsShare {
    fun share(context: Context) {
        DiagnosticsLogger.export(context)
            .mapCatching { file -> if (!openChooser(context, file)) keepForPickup(context, file) }
            .onFailure { error ->
                DiagnosticsLogger.logError("diagnostics", "export_failed", error)
                toast(context, "Não foi possível gerar o diagnóstico.")
            }
    }

    /**
     * Sem app que receba o ZIP, o seletor do Android abre vazio ("Nenhum app
     * pode realizar esta ação") e o arquivo fica preso na área privada. É o
     * caso comum na caixa de TV, por isso a consulta vem antes.
     */
    private fun openChooser(context: Context, file: File): Boolean {
        val send = Intent(Intent.ACTION_SEND).setType("application/zip")
        if (context.packageManager.queryIntentActivities(send, 0).isEmpty()) return false
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
        send.putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        context.startActivity(
            Intent.createChooser(send, "Compartilhar diagnóstico").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        )
        return true
    }

    /** Copia para a pasta externa do app, que o computador lê por USB ou `adb pull` sem root. */
    private fun keepForPickup(context: Context, file: File) {
        val dir = checkNotNull(context.getExternalFilesDir("diagnostico")) { "armazenamento externo indisponível" }
        // Só o mais recente: a caixa de TV tem pouco espaço.
        dir.listFiles()?.forEach { it.delete() }
        val copy = file.copyTo(File(dir, file.name), overwrite = true)
        DiagnosticsLogger.log("diagnostics", "export_kept", mapOf("file" to copy.name))
        toast(
            context,
            // Curto de propósito: o Android 12 corta o aviso em duas linhas.
            "Nenhum app recebe o arquivo. Ele está em Android/data/${context.packageName}/files/diagnostico",
        )
    }

    private fun toast(context: Context, message: String) =
        Toast.makeText(context, message, Toast.LENGTH_LONG).show()
}
