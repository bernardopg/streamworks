package com.streamworks.android.data

import android.content.Context
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object CrashLogger {
    fun install(context: Context) {
        DiagnosticsLogger.install(context)
        val dir = File(context.filesDir, "crash").apply { mkdirs() }
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            runCatching {
                val sw = StringWriter()
                throwable.printStackTrace(PrintWriter(sw))
                val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date())
                File(dir, "crash-$stamp.txt").writeText(
                    "thread=${thread.name}\ntime=$stamp\n\n$sw",
                )
                DiagnosticsLogger.logError(
                    category = "crash",
                    event = "uncaught_exception",
                    throwable = throwable,
                    fields = mapOf("thread" to thread.name),
                )
                trim(dir)
            }
            previous?.uncaughtException(thread, throwable)
        }
    }

    private fun trim(dir: File) {
        val files = dir.listFiles()?.sortedByDescending { it.lastModified() } ?: return
        files.drop(MAX_FILES).forEach { it.delete() }
    }

    private const val MAX_FILES = 10
}
