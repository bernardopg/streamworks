package com.streamworks.android.ui

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SourceChoiceTest {
    private fun v(url: String, country: String, quality: String) =
        ChannelVariant(id = url, title = "ESPN 2", url = url, country = country, quality = quality)

    // Ordem do servidor: Brasil, sem país, América Latina, outras; qualidade desc.
    private val variants = listOf(
        v("br-fhd-1", "BR", "FHD"),
        v("br-fhd-2", "BR", "FHD"),
        v("br-hd", "BR", "HD"),
        v("geral-4k", "", "4K"),
        v("lat-fhd", "LATAM", "FHD"),
        v("ar-sd", "AR", "SD"),
    )
    private val group = ChannelGroup(key = "ESPN2", display_name = "ESPN 2", brand = "ESPN", primary = variants[0], variants = variants)

    @Test
    fun editionsAndQualitiesFollowTheCard() {
        assertEquals(listOf("BR", "", "LATAM", "AR"), SourceChoice.editions(group))
        assertEquals(listOf("Brasil", "Geral", "América Latina", "Argentina"), SourceChoice.editions(group).map(SourceChoice::editionLabel))
        assertEquals("XX", SourceChoice.editionLabel("xx"))
        assertEquals(listOf("Índia", "Alemanha"), listOf("IN", "de").map(SourceChoice::editionLabel))
        assertEquals(listOf("FHD", "HD"), SourceChoice.qualities(group, "BR"))
        assertEquals("Brasil · FHD", SourceChoice.label(group, variants[0]))
        val single = group.copy(variants = variants.take(3))
        assertEquals("Brasil · HD", SourceChoice.label(single, variants[2]))
    }

    @Test
    fun pickFallsBackToTheBestOfTheEdition() {
        assertEquals("br-hd", SourceChoice.pick(group, "BR", "HD")?.url)
        // A América Latina não tem HD: vai a melhor que ela tem.
        assertEquals("lat-fhd", SourceChoice.pick(group, "LATAM", "HD")?.url)
        assertNull(SourceChoice.pick(group, "MX", "HD"))
    }

    @Test
    fun automaticFallbackStaysInTheSameEditionAndQualityAndNeverLoops() {
        assertEquals("br-fhd-2", nextVariantUrl(group, "br-fhd-1"))
        assertEquals("br-hd", nextVariantUrl(group, "br-fhd-2"))
        assertEquals("geral-4k", nextVariantUrl(group, "br-hd"))
        assertEquals("lat-fhd", nextVariantUrl(group, "geral-4k"))
        assertNull(nextVariantUrl(group, "ar-sd"))
        assertNull(nextVariantUrl(group, "desconhecida"))
    }

    @Test
    fun cardOfOneCountryNamesItAndCardWithoutCountryDoesNot() {
        val us = v("us", "US", "HD")
        assertEquals("EUA · HD", SourceChoice.label(group.copy(primary = us, variants = listOf(us)), us))
        val unknown = v("sem", "", "HD")
        assertEquals("HD", SourceChoice.label(group.copy(primary = unknown, variants = listOf(unknown)), unknown))
    }
}
