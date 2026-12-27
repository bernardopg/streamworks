package com.streamworks.android

import android.app.ActivityManager
import android.content.Context
import android.content.pm.ApplicationInfo
import androidx.test.core.app.ApplicationProvider
import com.streamworks.android.ui.FormFactor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.shadows.ShadowSystemProperties

/** O teto do cache de logos na caixa de 1 GB, com o `largeHeap` do manifesto. */
@RunWith(RobolectricTestRunner::class)
class ImageCacheTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()

    @Before
    fun boxHeaps() {
        val manager = context.getSystemService(ActivityManager::class.java)
        shadowOf(manager).setMemoryClass(192)
        ShadowSystemProperties.override("dalvik.vm.heapsize", "512m")
        assertEquals(512, manager.largeMemoryClass)
        assertTrue(context.applicationInfo.flags and ApplicationInfo.FLAG_LARGE_HEAP != 0)
    }

    @Test
    fun lowTierCacheIgnoresTheLargeHeap() {
        val cache = logoImageLoader(context, lowTier = true, FormFactor.TV).memoryCache!!
        assertEquals(192L * 1024 * 1024 * 15 / 100, cache.maxSize)
    }

    @Test
    fun otherDevicesKeepTheDefaultOfTheLibrary() {
        val cache = logoImageLoader(context, lowTier = false, FormFactor.PHONE).memoryCache!!
        assertTrue(cache.maxSize > 512L * 1024 * 1024 * 15 / 100)
    }
}
