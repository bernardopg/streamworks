package com.streamworks.android.data

/** Evita que erros do OkHttp incluam o valor de um header de controle inválido. */
internal fun validatedHttpToken(value: String): String {
    val token = value.trim()
    require(token.length <= 4096 && token.all { it.code in 32..126 }) {
        "Token HTTP inválido; use somente caracteres ASCII imprimíveis."
    }
    return token
}
