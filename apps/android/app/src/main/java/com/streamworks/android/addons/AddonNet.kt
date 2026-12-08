package com.streamworks.android.addons

import java.io.IOException
import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Dns
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request

/**
 * ADD-05: rede do modo standalone, com as mesmas regras do servidor
 * (`src/addon_fetch.py`): só `https` (ou `http` com a rede local liberada),
 * redirecionamento seguido no máximo três vezes e conferido a cada salto,
 * endereço conferido depois do DNS (a conexão usa o mesmo endereço) e
 * tamanho máximo por resposta.
 *
 * Sem "rede local" ligada, o addon não alcança a rede da casa nem o tailnet:
 * uma URL colada não vira porta para o roteador ou para o servidor.
 */
class AddonNetException(val category: String, message: String) : IOException(message)

class AddonNet(
    /** Liberação do usuário para addons e listas na rede local (http e IP privado). */
    private val allowLocal: () -> Boolean,
    private val resolver: (String) -> List<InetAddress> = { host -> InetAddress.getAllByName(host).toList() },
    base: OkHttpClient = OkHttpClient(),
) {
    private val client: OkHttpClient = base.newBuilder()
        .followRedirects(false)
        .followSslRedirects(false)
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .callTimeout(60, TimeUnit.SECONDS)
        .dns(object : Dns {
            override fun lookup(hostname: String): List<InetAddress> {
                val found = try { resolver(hostname) } catch (error: Exception) {
                    throw AddonNetException("dns", "não foi possível encontrar o endereço do addon")
                }
                if (found.isEmpty()) throw AddonNetException("dns", "não foi possível encontrar o endereço do addon")
                if (!allowLocal() && found.any(::isPrivate)) throw AddonNetException("blocked", "endereço bloqueado (rede privada)")
                return found
            }
        })
        .build()

    /** Corpo da URL, até [limit] bytes. Erro vira [AddonNetException] com a categoria. */
    suspend fun get(url: String, limit: Int, timeoutSeconds: Long = 20, allowHttp: Boolean = false): ByteArray {
        var result = ByteArray(0)
        download(url, limit.toLong(), timeoutSeconds, allowHttp) { input -> result = input.readBytes() }
        return result
    }

    /**
     * Entrega o corpo em streaming para [sink] (lista de 200 mil entradas não
     * passa pela memória). Passar de [limit] bytes interrompe a leitura.
     */
    suspend fun download(
        url: String, limit: Long, timeoutSeconds: Long = 20, allowHttp: Boolean = false, sink: (java.io.InputStream) -> Unit,
    ) = withContext(Dispatchers.IO) {
        var target = url
        repeat(MAX_REDIRECTS + 1) {
            check(target, allowHttp)
            val request = Request.Builder().url(target).header("Accept", "application/json, */*").build()
            val call = client.newBuilder().callTimeout(timeoutSeconds, TimeUnit.SECONDS).build().newCall(request)
            val response = try { call.execute() } catch (error: AddonNetException) { throw error }
            catch (error: java.io.InterruptedIOException) { throw AddonNetException("timeout", "o addon não respondeu a tempo") }
            catch (error: IOException) { throw AddonNetException("network", "não foi possível conectar ao addon") }
            response.use {
                if (it.isRedirect) {
                    val next = it.header("Location")?.let { location -> it.request.url.resolve(location) }
                        ?: throw AddonNetException("redirect", "o addon redirecionou para um endereço inválido")
                    target = next.toString()
                    return@repeat
                }
                if (!it.isSuccessful) throw AddonNetException("http_${it.code}", "o addon respondeu HTTP ${it.code}")
                val body = it.body
                if (body.contentLength() > limit) throw AddonNetException("too_large", "resposta maior que o limite")
                body.byteStream().use { input -> sink(LimitedInput(input, limit)) }
                return@withContext
            }
        }
        throw AddonNetException("redirect", "o addon redirecionou vezes demais")
    }

    /** Esquema e host antes de abrir a conexão; o DNS é conferido em [Dns]. */
    /** `allowHttp`: listas e streams de IPTV costumam ser `http`; addons, não. */
    fun check(url: String, allowHttp: Boolean = false) {
        val parsed = url.toHttpUrlOrNull() ?: throw AddonNetException("invalid", "URL inválida")
        if (parsed.scheme != "https" && !allowHttp && !allowLocal()) {
            throw AddonNetException("blocked", "a URL precisa começar com https:// (ou libere a rede local)")
        }
        if (parsed.username.isNotEmpty() || parsed.password.isNotEmpty()) throw AddonNetException("invalid", "URL com usuário e senha")
        // IP literal não passa pelo [Dns] do OkHttp: a conferência é aqui.
        if (!allowLocal() && isLocalHost(parsed.host)) throw AddonNetException("blocked", "endereço bloqueado (rede privada)")
    }

    companion object {
        const val MAX_REDIRECTS = 3
        private val IPV4_LITERAL = Regex("^\\d{1,3}(\\.\\d{1,3}){3}$")

        /** `localhost`, `.local` ou IP literal privado (sem consultar DNS). */
        fun isLocalHost(host: String): Boolean {
            val name = host.lowercase().trimEnd('.')
            if (name == "localhost" || name.endsWith(".localhost") || name.endsWith(".local")) return true
            val literal = IPV4_LITERAL.matches(name) || ':' in name
            return literal && runCatching { isPrivate(InetAddress.getByName(name)) }.getOrDefault(true)
        }

        /** Loopback, privada, link-local, CGNAT/tailnet (100.64/10), ULA, multicast e "qualquer". */
        fun isPrivate(address: InetAddress): Boolean {
            if (address.isLoopbackAddress || address.isSiteLocalAddress || address.isLinkLocalAddress ||
                address.isAnyLocalAddress || address.isMulticastAddress
            ) return true
            val bytes = address.address
            return when (address) {
                is Inet4Address -> {
                    val first = bytes[0].toInt() and 0xff
                    val second = bytes[1].toInt() and 0xff
                    (first == 100 && second in 64..127) || first == 0 || first >= 240
                }
                is Inet6Address -> {
                    val first = bytes[0].toInt() and 0xff
                    // ULA (fc00::/7) e IPv4 mapeado em IPv6 (::ffff:a.b.c.d).
                    (first and 0xfe) == 0xfc || (bytes.take(10).all { it.toInt() == 0 } &&
                        bytes[10].toInt() and 0xff == 0xff && bytes[11].toInt() and 0xff == 0xff &&
                        isPrivate(InetAddress.getByAddress(bytes.copyOfRange(12, 16))))
                }
                else -> true
            }
        }
    }
}

/** Lê no máximo `limit` bytes; passar disso é erro, não corte silencioso. */
private class LimitedInput(private val input: java.io.InputStream, private val limit: Long) : java.io.InputStream() {
    private var count = 0L

    private fun counted(read: Int): Int {
        if (read > 0) {
            count += read
            if (count > limit) throw AddonNetException("too_large", "resposta maior que o limite")
        }
        return read
    }

    override fun read(): Int = try { input.read().also { if (it >= 0) counted(1) } } catch (error: java.io.InterruptedIOException) {
        throw AddonNetException("timeout", "o servidor não respondeu a tempo")
    }

    override fun read(buffer: ByteArray, offset: Int, length: Int): Int = try { counted(input.read(buffer, offset, length)) } catch (error: java.io.InterruptedIOException) {
        throw AddonNetException("timeout", "o servidor não respondeu a tempo")
    }
}
