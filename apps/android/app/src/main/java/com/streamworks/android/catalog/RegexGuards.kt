package com.streamworks.android.catalog

/**
 * Letras latinas comuns: aqui, minúscula, dígito e espaço valem o mesmo para o
 * Kotlin e para a regex (Java e ICU). Fora daqui há `ſ`, que casa com `s`,
 * dígitos estilizados, `U+0085` e outros; esse texto vai sempre à regex.
 */
internal fun hasOnlyCommonLetters(text: String): Boolean = text.all {
    val code = it.code
    code < 0x80 || (code in 0xA1..0x17E && code != 0x130 && code != 0x131)
}

/** O mesmo, sem quebra de linha: `$` também casa antes da última. */
internal fun isCommonText(text: String): Boolean =
    hasOnlyCommonLetters(text) && '\n' !in text && '\r' !in text
