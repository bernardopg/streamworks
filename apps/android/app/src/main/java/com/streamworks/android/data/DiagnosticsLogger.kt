package com.streamworks.android.data

import android.content.Context
import android.os.Build
import android.os.SystemClock
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

object DiagnosticsLogger {
    private const val MAX_EVENTS = 700
    private const val MAX_EVENT_BYTES = 256_000L

    @Volatile
    private var appContext: Context? = null

    @Synchronized
    fun install(context: Context) {
        appContext = context.applicationContext
        diagnosticsDir().mkdirs()
        log("app", "diagnostics_ready", mapOf("version" to deviceSummary()))
    }

    fun log(
        category: String,
        event: String,
        fields: Map<String, String> = emptyMap(),
    ) {
        val context = appContext ?: return
        runCatching {
            val line = buildEventLine(category, event, fields)
            val file = eventFile(context)
            file.parentFile?.mkdirs()
            file.appendText(line)
            trimEvents(file)
        }
    }

    fun logError(
        category: String,
        event: String,
        throwable: Throwable,
        fields: Map<String, String> = emptyMap(),
    ) {
        log(
            category,
            event,
            fields + mapOf(
                "error_type" to throwable::class.java.name,
                "error" to throwable.message.orEmpty(),
            ),
        )
    }

    fun export(context: Context): Result<File> = runCatching {
        val base = context.applicationContext
        install(base)
        log("diagnostics", "export_requested")
        val stamp = stamp()
        val outDir = File(base.filesDir, "diagnostics/exports").apply { mkdirs() }
        val out = File(outDir, "streamworks-diagnostics-$stamp.zip")
        ZipOutputStream(out.outputStream().buffered()).use { zip ->
            zipText(zip, "summary.txt", summary(base))
            zipFile(zip, "events.jsonl", eventFile(base))
            zipDirectory(zip, "crash", File(base.filesDir, "crash"))
        }
        trimExports(outDir)
        log("diagnostics", "export_finished", mapOf("file" to out.name, "bytes" to out.length().toString()))
        out
    }

    fun diagnosticsDir(): File {
        val context = appContext
        return if (context != null) File(context.filesDir, "diagnostics") else File("diagnostics")
    }

    private fun eventFile(context: Context): File = File(context.filesDir, "diagnostics/events.jsonl")

    private fun buildEventLine(
        category: String,
        event: String,
        fields: Map<String, String>,
    ): String {
        val ordered = linkedMapOf(
            "ts" to isoNow(),
            "elapsed_ms" to SystemClock.elapsedRealtime().toString(),
            "category" to category,
            "event" to event,
        )
        fields.forEach { (key, value) ->
            ordered[key] = redact(value)
        }
        return ordered.entries.joinToString(
            prefix = "{",
            postfix = "}\n",
            separator = ",",
        ) { (key, value) -> "\"${escape(key)}\":\"${escape(value)}\"" }
    }

    internal fun trimEvents(file: File) {
        if (!file.exists() || file.length() < MAX_EVENT_BYTES) return
        val lines = file.readLines().takeLast(MAX_EVENTS)
        file.writeText(lines.joinToString(separator = "\n", postfix = "\n"))
    }

    private fun summary(context: Context): String {
        val pm = context.packageManager
        val info = pm.getPackageInfo(context.packageName, 0)
        return buildString {
            appendLine("StreamWorks diagnostics")
            appendLine("generated=${isoNow()}")
            appendLine("package=${context.packageName}")
            appendLine("versionName=${info.versionName}")
            appendLine("versionCode=${versionCode(info)}")
            appendLine("device=${deviceSummary()}")
            appendLine("sdk=${Build.VERSION.SDK_INT}")
            appendLine("events=${eventFile(context).length()} bytes")
            appendLine("crashFiles=${File(context.filesDir, "crash").listFiles()?.size ?: 0}")
        }
    }

    private fun deviceSummary(): String =
        listOf(Build.MANUFACTURER, Build.MODEL, Build.DEVICE).joinToString(" / ")

    @Suppress("DEPRECATION")
    private fun versionCode(info: android.content.pm.PackageInfo): Long =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) info.longVersionCode else info.versionCode.toLong()

    private fun zipText(zip: ZipOutputStream, name: String, content: String) {
        zip.putNextEntry(ZipEntry(name))
        zip.write(content.toByteArray())
        zip.closeEntry()
    }

    private fun zipFile(zip: ZipOutputStream, name: String, file: File) {
        if (!file.exists()) return
        zip.putNextEntry(ZipEntry(name))
        file.inputStream().use { it.copyTo(zip) }
        zip.closeEntry()
    }

    private fun zipDirectory(zip: ZipOutputStream, prefix: String, dir: File) {
        dir.listFiles()?.sortedBy { it.name }?.forEach { file ->
            if (file.isFile) zipFile(zip, "$prefix/${file.name}", file)
        }
    }

    private fun trimExports(dir: File) {
        dir.listFiles()
            ?.sortedByDescending { it.lastModified() }
            ?.drop(5)
            ?.forEach { it.delete() }
    }

    internal fun redact(value: String): String =
        value
            .replace(Regex("""(?i)https?://[^\s]+"""), "[URL]")
            .replace(Regex("(?i)(token|password|key|secret)=([^&\\s]+)"), "$1=[REDACTED]")
            .replace(Regex("(?i)(Bearer|Basic)\\s+[A-Za-z0-9._~+/=-]+"), "$1 [REDACTED]")

    private fun escape(value: String): String =
        value
            .replace("\\", "\\\\")
            .replace("\"", "\\\"")
            .replace("\n", "\\n")
            .replace("\r", "\\r")

    private fun isoNow(): String = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSZ", Locale.US).format(Date())

    private fun stamp(): String = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date())
}
