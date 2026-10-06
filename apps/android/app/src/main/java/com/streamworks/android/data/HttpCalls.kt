package com.streamworks.android.data

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response

/** O monitor cancela também o socket enquanto o body está sendo consumido. */
suspend fun <T> OkHttpClient.withCancellableResponse(request: Request, consume: suspend (Response) -> T): T =
    withContext(Dispatchers.IO) {
        coroutineScope {
            val call = newCall(request)
            val monitor = launch(start = CoroutineStart.UNDISPATCHED) {
                try { awaitCancellation() } finally { call.cancel() }
            }
            try { call.execute().use { consume(it) } }
            catch (error: Exception) { currentCoroutineContext().ensureActive(); throw error }
            finally { monitor.cancel() }
        }
    }

inline fun <T> cancellationAware(block: () -> T): Result<T> = try {
    Result.success(block())
} catch (error: CancellationException) { throw error }
catch (error: Exception) { Result.failure(error) }
