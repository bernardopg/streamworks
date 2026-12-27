package com.streamworks.android.catalog

import android.content.Context
import kotlinx.serialization.json.Json

/** Lê os assets embarcados (sources.txt, profiles.json, filters.txt). */
object SourcesLoader {

    private val json = Json { ignoreUnknownKeys = true; isLenient = true }

    fun loadSources(context: Context): List<SourceSpec> {
        val text = context.assets.open("sources.txt").bufferedReader().use { it.readText() }
        return parseSources(text)
    }

    internal fun parseSources(text: String): List<SourceSpec> =
        text.lineSequence()
            .map { it.trim() }
            .filter { it.isNotEmpty() && !it.startsWith("#") }
            .mapNotNull { line ->
                val parts = line.split("|")
                if (parts.size < 2) return@mapNotNull null
                val url = parts[1].trim()
                if (url.isEmpty()) return@mapNotNull null
                SourceSpec(
                    name = parts[0].trim().ifEmpty {
                        M3uParser.publicNameUrl(url).lowercase()
                            .replace(Regex("[^a-z0-9]+"), "-").trim('-').ifEmpty { "item" }
                    },
                    url = url,
                    group = parts.getOrNull(2)?.trim().orEmpty().ifEmpty { "ungrouped" },
                    notes = parts.getOrNull(3)?.trim().orEmpty(),
                )
            }
            .toList()

    fun loadProfiles(context: Context): List<Profile> {
        val text = context.assets.open("profiles.json").bufferedReader().use { it.readText() }
        return runCatching { json.decodeFromString<List<Profile>>(text) }.getOrElse { emptyList() }
    }

    fun loadFilters(context: Context): List<Regex> =
        runCatching {
            val text = context.assets.open("filters.txt").bufferedReader().use { it.readText() }
            M3uParser.parseFilters(text)
        }.getOrElse { emptyList() }
}
