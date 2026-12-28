package com.streamworks.android.data

import kotlinx.serialization.Serializable

// Classes sem toString gerado: o bilhete e a URL de instalação são privados.
@Serializable
class AddonPairCode(
    val code: String = "", val ticket: String = "", val page_url: String = "",
    val expires_in: Int = 0, val poll_seconds: Int = 3,
)

@Serializable
class AddonPairStatus(val status: String = "", val url: String = "")

interface AddonPairService {
    suspend fun startPair(): AddonPairCode
    suspend fun pairStatus(ticket: String): AddonPairStatus
    suspend fun finishPair(ticket: String, installed: Boolean)
}
