package com.streamworks.android.catalog

import java.nio.CharBuffer
import java.nio.charset.CodingErrorAction
import java.security.MessageDigest
import java.text.Normalizer
import java.util.Locale

/**
 * Porte fiel da limpeza de títulos e do agrupamento de canais de
 * `control_room_server.py`. Regexes e constantes replicados verbatim para que
 * o catálogo local agrupe igual ao backend desktop.
 */
object ChannelGrouping {

    // ---- Limpeza de título -------------------------------------------------

    private val TITLE_BULLET_RE = Regex("""\s+[•·]\s+.+$""")
    private val TITLE_PIPE_CC_RE = Regex("""\s+\|\s+[A-Z]{2,3}\s*$""")
    private val CODEC_SUFFIX_RE = Regex(
        """\s*\(H\.?26[45]\)\s*$|\s*\(HEVC\)\s*$|\s*HEVC\s*$""",
        RegexOption.IGNORE_CASE,
    )
    private val MULTISPACE_RE = Regex("""\s{2,}""")
    // Pontuação solta na marca ("ESPN 3 *", "ESPN."). Espelha o \w do Python:
    // letras, números e sublinhado, sem marcas combinantes.
    private val BRAND_PUNCT_RE = Regex("""[^\p{L}\p{N}_\s\p{Z}+&'/.:!?-]""")
    private val BRAND_EDGE_RE = Regex("""^[\s.:!?/'-]+|[\s.:!?/'-]+$""")
    // Numeração FAST apenas nos nomes confirmados; "360 TuneBox" permanece intacto.
    private val FAST_CHANNEL_NUMBER_RE = Regex(
        """^\d{3,5}\s+(?=(?:DESIMPEDIDOS|CANAL\s*GOAT|GLORY\s+KICK\s*BOXING|TENNIS\s+TV\s+CLASSICS|STINGRAY|FIFA)\b)""",
        RegexOption.IGNORE_CASE,
    )

    // Código interno do provedor colado no fim ("3 ESPN 2._a0u 2"): quem o usa
    // também numera a posição na lista no começo, que só sai junto com o código.
    private val PROVIDER_CODE_RE = Regex("""[.\s]*_[a-z0-9]{2,4}(?:\s\d)?$""")
    private val POSITION_PREFIX_RE = Regex("""^\d{1,2}\s+(?=\D)""")
    // "ESPN 3-IXP" e a plataforma FAST ou o link depois de uma barra
    // ("XFC TV | Distro TV | link 2"), como no servidor.
    private val PROVIDER_TAG_RE = Regex(
        """[\s\-]+IXP$|\s*\|\s*(?:distro\s*tv|pluto\s*tv|samsung\s*tv\s*plus|xumo(?:\s*play)?""" +
            """|plex|rakuten\s*tv|lg\s*channels|tcl\s*channel|link\s*\d+)\b.*$""",
        RegexOption.IGNORE_CASE,
    )
    private val GLUED_QUALITY_RE = Regex("""(?<=\d)(UHD|FHD|HD|SD)\b""", RegexOption.IGNORE_CASE)

    // ---- Condições antes das regexes ---------------------------------------
    //
    // No Android 7 da caixa de TV, cada busca de regex cria um objeto com memória
    // nativa, e essa memória chama o coletor de lixo: montar o catálogo no
    // aparelho passava minutos coletando (ATV-22). Cada condição abaixo é
    // necessária para a regex casar em texto comum ([isCommonText]); o resto
    // vai sempre à regex, então o resultado não muda.

    /** Espaço para qualquer um dos `\s` (Java e ICU). */
    private fun isSpace(c: Char): Boolean = c.isWhitespace() || c == '\u0085'

    private fun hasDoubleSpace(t: String): Boolean {
        if (!isCommonText(t)) return true
        for (i in 1 until t.length) if (isSpace(t[i]) && isSpace(t[i - 1])) return true
        return false
    }

    /** Dígito seguido da primeira letra de UHD, FHD, HD ou SD. */
    private fun hasGluedQuality(t: String): Boolean {
        if (!isCommonText(t)) return true
        for (i in 1 until t.length) {
            val c = t[i]
            if (c in "uUfFhHsS" && t[i - 1].isDigit()) return true
        }
        return false
    }

    private fun hasSpacedZero(t: String): Boolean {
        for (i in 1 until t.length) if (t[i] == '0' && isSpace(t[i - 1])) return true
        return false
    }

    private fun isEdgeNoise(c: Char): Boolean = isSpace(c) || c in "-|•·:"

    private fun squeeze(t: String): String = if (hasDoubleSpace(t)) MULTISPACE_RE.replace(t, " ") else t

    private fun stripEdgeNoise(t: String): String =
        if (!isCommonText(t) || isEdgeNoise(t.firstOrNull() ?: 'a') || isEdgeNoise(t.lastOrNull() ?: 'a')) EDGE_NOISE_RE.replace(t, "") else t

    private fun stripFastNumber(t: String): String =
        if (!isCommonText(t) || (t.length > 3 && t[0].isDigit() && t[1].isDigit() && t[2].isDigit())) {
            FAST_CHANNEL_NUMBER_RE.replace(t, "")
        } else {
            t
        }

    private fun stripCodec(t: String): String =
        if (!isCommonText(t) || "26" in t || t.contains("hevc", ignoreCase = true)) CODEC_SUFFIX_RE.replace(t, "") else t

    private fun stripSuperscript(t: String): String = if (isAscii(t)) t else SUPERSCRIPT_RE.replace(t, "")

    private fun stripVariantTag(t: String): String =
        if ('(' in t || '[' in t) VARIANT_TAG_RE.replace(t, "") else t

    private val QUALITY_HINTS = listOf("hd", "4k", "sd", "hq", "hevc", "2160", "1080", "720", "480", "26")

    /** Tira os selos de qualidade e a palavra "alt". */
    private fun stripQualityAndAlt(t: String): String {
        if (!isCommonText(t)) return ALT_FEED_RE.replace(QUALITY_TOKEN_RE.replace(t, " "), " ")
        val lower = t.lowercase(Locale.ROOT)
        var out = t
        if (QUALITY_HINTS.any { it in lower }) out = QUALITY_TOKEN_RE.replace(out, " ")
        if ("alt" in lower) out = ALT_FEED_RE.replace(out, " ")
        return out
    }

    /** "Sportv 01" vira "Sportv" e "Sportv 02" vira "Sportv 2". */
    private fun unpadNumbers(title: String): String {
        if (!hasSpacedZero(title)) return title
        val t = PADDED_FIRST_CHANNEL_RE.replace(title, "")
        return PADDED_NUM_RE.replace(t) { it.groupValues[1] }
    }

    private fun splitGluedNumber(t: String): String =
        if (!isCommonText(t) || t.lastOrNull()?.isDigit() == true) {
            GLUED_NUM_RE.replace(t) { "${it.groupValues[1]} ${it.groupValues[2]}" }
        } else {
            t
        }

    /** Emoji e símbolos viram espaço; título ASCII não tem nenhum. */
    private fun decorToSpace(t: String): String =
        if (isAscii(t)) t else DECOR_SYMBOL_RE.replace(NON_BMP_RE.replace(t, " "), " ")

    /** Tira código, posição e carimbo que o provedor pendura no nome. */
    fun stripProviderNoise(title: String): String {
        var t = title
        if ('_' in t) {
            val stripped = PROVIDER_CODE_RE.replace(t, "")
            if (stripped != t) t = POSITION_PREFIX_RE.replace(stripped, "")
        }
        if (!isCommonText(t) || '|' in t || t.contains("ixp", ignoreCase = true)) t = PROVIDER_TAG_RE.replace(t, "")
        return if (hasGluedQuality(t)) GLUED_QUALITY_RE.replace(t) { " ${it.groupValues[1]}" } else t
    }

    private val LEAKED_EXTINF = Regex("\",(?=\\S)")
    private val GARBAGE_MARKERS = listOf(
        "chrome/", "mozilla/", "gecko)", "tvg-id=", "iptv-group=", "tvg-logo=", "tvg-name=",
    )

    // ---- Agrupamento -------------------------------------------------------

    private val QUALITY_RANK = mapOf("4K" to 4, "FHD" to 3, "HD" to 2, "SD" to 1)

    private val QUALITY_TOKEN_RE = Regex(
        """\b(?:4K|UHD|2160P?|FHD|FULL\s*HD|1080P?|HD|720P?|SD|480P?|HQ|HEVC|H\.?26[45])\b""",
        RegexOption.IGNORE_CASE,
    )
    private val VARIANT_TAG_RE = Regex("""\s*[\[(][^\[\]()]*[\])]""")
    // Marcador de feed alternativo solto: "Canal Goat (BR) alt H265". Só a
    // palavra exata "alt" — "Alternative" é nome real (Stingray Rock Alternative).
    private val ALT_FEED_RE = Regex("""\bALT\b""", RegexOption.IGNORE_CASE)
    // Letras modificadoras também: "Desimpedidos ᴴᴰ" usa ᴴᴰ como selo de qualidade.
    private val SUPERSCRIPT_RE = Regex("""[¹²³⁰-⁹\u02b0-\u02ff\u1d2c-\u1d6a]+""")
    private val EDGE_NOISE_RE = Regex("""^[\s\-|•·:]+|[\s\-|•·:]+$""")
    private val GLUED_NUM_RE = Regex("""([A-Za-z])(\d{1,2})$""")
    private val TRAILING_NUM_RE = Regex("""\s+\d{1,3}$""")

    // Número do canal com zero à esquerda. Algumas fontes numeram a família
    // inteira ("Sportv 01", "Premiere 01 Clubes") enquanto outras escrevem o
    // primeiro canal sem número; sem normalizar, cada grafia virava um card.
    private val PADDED_FIRST_CHANNEL_RE = Regex("""\s+0+1$""")
    private val PADDED_NUM_RE = Regex("""(?<=\s)0+(\d+)\b""")
    // Grafia zero-preenchida usada como evidência em `firstChannelAliases`.
    private val PADDED_FAMILY_RE = Regex("""^(.+?)\s+0\d+(?:\s|$)""")
    private val TRAILING_ONE_RE = Regex("""^(.+?)\s+1$""")

    // Prefixo de país: "BR: ESPN". Faz parte da identidade editorial (o card é
    // outro) mas não da marca (o filtro da sidebar é o mesmo).
    private val COUNTRY_PREFIX_RE = Regex(
        """^\s*(BR|BRA|US|USA|AR|ARG|CL|CHI|CO|COL|MX|MEX|PT|ES|UK|GB)\s*:\s*""",
        RegexOption.IGNORE_CASE,
    )
    // Sufixo de país: "Dazn 01 Br HD". Só siglas de duas letras e nunca sozinhas
    // no nome ("BR" seria um canal chamado BR).
    private val COUNTRY_SUFFIX_RE = Regex(
        """(?<=\S)\s+(BR|PT|AR|CL|CO|MX|PE|VE|ES|US|UK|GB)$""",
        RegexOption.IGNORE_CASE,
    )
    // Carimbo técnico antes do nome real: "EN | Play TV", "MIXER | ESPN".
    // "Canais | PREMIERE 6 ALT": o nome do grupo da lista como carimbo.
    private val PIPE_PREFIX_RE =
        Regex("""^\s*(?:[A-Za-z0-9]{1,5}|(?i:canais|canal))\s*\|\s*(?=[^\s|]*[A-Za-z])""")

    // Emoji e símbolos decorativos que as fontes penduram no nome.
    private val NON_BMP_RE = Regex("""[\x{10000}-\x{10FFFF}]""")
    private val DECOR_SYMBOL_RE =
        Regex("""[\u2000-\u2bff\u3000-\u303f\ufe00-\ufe0f\u200d]""")
    // `+` e `&` ficam de fora: distinguem canais (METV+ ≠ METV, &TV ≠ TV).
    // Categorias Unicode explícitas funcionam no JVM e no ICU do Android;
    // o flag (?U) do Java lança PatternSyntaxException no aparelho.
    private val KEY_PUNCT_RE = Regex("""[^\p{L}\p{N}\p{M}\p{Pc}\s+&]""")
    private val WHITESPACE_RE = Regex("""\s+""")
    private val BAND_SPORTS_RE = Regex("""BAND(?:TV)?(?:SPORTS?|ESPORTES?)(\d{0,3})""")
    private val BAND_BRAND_RE = Regex("""BAND(?:TV)?(?:SPORTS?|ESPORTES?)""")
    // Número antes ou depois do sufixo ("Premiere Clubes 2"), nome antigo PFC
    // numerado e erros de digitação recorrentes (PREMEIRE, PRIMIERE).
    private val PREMIERE_RE =
        Regex("""(?:PREMIERE|PREMEIRE|PRIMIERE|PFC)(\d{0,3})(?:CLUBES?|FC)?(\d{0,3})""")
    private val PREMIERE_QUALIFIER_RE = Regex("""\d|CLUBE|FC$""")
    private val BR_SPORT_RE = Regex("""BRSPORTS?(\d{0,3})""")
    private val BR_SPORT_BRAND_RE = Regex("""BRSPORTS?""")
    private val BR_ONLY_STARTS = listOf("DAZN", "CAZETV", "NSPORTS")
    private val BR_ONLY_RE = Regex("""(?:DAZN|CAZETV|NSPORTS)\d{0,3}""")
    private val FIRST_CHANNEL_RE = Regex("""(ESPN|SPORTV|SPORTTV|DAZN|CAZETV)0*1""")
    private val XSPORTS_RE = Regex("""XSPORTS?(\d{0,3})""")
    private val SMALL_CAPS: Map<Char, Char> =
        "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡʏᴢ".zip("ABCDEFGHIJKLMNOPQRSTUVWYZ").toMap()
    private val DAZN_SPORTS_RE = Regex("""DAZNSPORTS?(\d{0,3})""")
    private val DAZN_BRAND_RE = Regex("""DAZNSPORTS?""")

    // Apelidos exatos de chave: PFC é o nome antigo do Premiere Clubes;
    // "Desempedido" é o erro de digitação mais comum do Desimpedidos.
    // Grafias do mesmo canal de esporte (mesma lista de _KEY_REWRITES do
    // control_room_server.py): sinais extras do SporTV, NBA Pass, jogos avulsos
    // da MLS, Furacão TV, Trace/Hard Knocks/FloGrappling e NFL/NHL Network.
    // `literal` está em toda chave que a regex aceita e evita testá-la à toa.
    private class KeyRewrite(val literal: String, pattern: String, val replacement: String) {
        val pattern = Regex(pattern)
    }

    private val KEY_REWRITES = listOf(
        KeyRewrite("SINALEXTRA", """SPORTV(\d{1,2})SINALEXTRA""", "SPORTV$1"),
        KeyRewrite("NBAPASS", """NBAPASS(\d{0,3})""", "NBALEAGUEPASS$1"),
        KeyRewrite("MLS", """MLS0*(\d{1,2})[A-Z].*VS.*""", "MLSSEASONPASS$1"),
        KeyRewrite("FURACAOTV", """FURACAOTV""", "REDEFURACAO"),
        KeyRewrite("TRACESPORT", """TRACESPORTS?STARS""", "TRACESPORTSTARS"),
        KeyRewrite("HARDKNOCK", """HARDKNOCKS?(?:FIGHT(?:ING|CHAMPIONSHIP))?""", "HARDKNOCKSFIGHTING"),
        KeyRewrite("TNAWRESTLING", """TNAWRESTLING\w*""", "TNAWRESTLING"),
        KeyRewrite("PFL", """PFL(?:MMA|PROFESSIONALFIGHTERSLEAGUE)""", "PFLMMA"),
        KeyRewrite("NSPORTS", """\d{3,4}NSPORTS""", "NSPORTS"),
        KeyRewrite("CAZETV", """\d{3,4}CAZETV(\d{0,2})""", "CAZETV$1"),
        KeyRewrite("OFF", """OFF""", "CANALOFF"),
        KeyRewrite("FLOGRAP", """FLOGRAPP?LI+NG(?:EVENTOS)?""", "FLOGRAPPLING"),
        KeyRewrite("NFLNETWORK", """NFLNETWORK\w*""", "NFLNETWORK"),
        KeyRewrite("NHLNETWORK", """NHLNETWORK\w*""", "NHLNETWORK"),
        KeyRewrite("FIFAPLUS", """(?:\d{3,5})?FIFAPLUS""", "FIFA+"),
    )

    private val KEY_ALIASES = mapOf(
        "PFC" to "PREMIERECLUBES",
        "DESEMPEDIDO" to "DESIMPEDIDOS",
        "DESEMPEDIDOS" to "DESIMPEDIDOS",
        "DESIMPEDIDO" to "DESIMPEDIDOS",
    )

    // Marcas internacionais com edição por país no nome: "ESPN Brasil 4" é a
    // edição brasileira do ESPN 4. Lista fechada: "TV Brasil" é nome próprio.
    private const val EDITION_BRANDS = "ESPN|DAZN|FOXSPORTS|TNTSPORTS|ELEVENSPORTS|DISNEY\\+?|STAR\\+"
    private val EDITION_BRAND_STARTS =
        listOf("ESPN", "DAZN", "FOXSPORTS", "TNTSPORTS", "ELEVENSPORTS", "DISNEY", "STAR+")
    private const val EDITION_NAMES = "BRASIL|BRAZIL|ARGENTINA|MEXICO|CHILE|COLOMBIA|PORTUGAL|ESPANA" +
        "|BRA|ARG|MEX|CHI|COL|LATINAMERICA|LATAM|LATIN|LAM|SUR|CENTRO|NORTE"
    private val EDITION_RE = Regex("($EDITION_BRANDS)($EDITION_NAMES)(\\d{0,3})")
    // "ESPN 2 Latin America": a edição vem depois do número.
    private val EDITION_AFTER_RE = Regex("($EDITION_BRANDS)(\\d{0,3})($EDITION_NAMES)")

    /** Edição regional sem país único: o feed latino-americano das marcas. */
    const val LATAM = "LATAM"
    // Sur, Centro e Norte são os feeds regionais da mesma grade latino-americana.
    private val LATAM_EDITIONS = setOf("LATINAMERICA", "LATAM", "LATIN", "LAM", "SUR", "CENTRO", "NORTE")

    private fun editionCountry(name: String) = if (name in LATAM_EDITIONS) LATAM else countryCode(name)

    /** Ordem das edições num card: Brasil, sem país, América Latina, o resto. */
    fun editionRank(country: String): Int = when (country) {
        "BR" -> 0
        "" -> 1
        LATAM -> 2
        else -> 3
    }

    private val COUNTRY_CODES = mapOf(
        "BR" to "BR", "BRA" to "BR", "BRAZIL" to "BR", "BRASIL" to "BR",
        "US" to "US", "USA" to "US", "UNITED STATES" to "US",
        "AR" to "AR", "ARG" to "AR", "ARGENTINA" to "AR",
        "CL" to "CL", "CHI" to "CL", "CHILE" to "CL",
        "CO" to "CO", "COL" to "CO", "COLOMBIA" to "CO", "COLÔMBIA" to "CO",
        "MX" to "MX", "MEX" to "MX", "MEXICO" to "MX", "MÉXICO" to "MX",
        "PT" to "PT", "PORTUGAL" to "PT",
        "ES" to "ES", "SPAIN" to "ES", "ESPANHA" to "ES", "ESPAÑA" to "ES", "ESPANA" to "ES",
        "UK" to "GB", "GB" to "GB", "UNITED KINGDOM" to "GB", "REINO UNIDO" to "GB",
    )

    /** Normaliza um país de metadados/título para ISO-3166 alpha-2. */
    fun countryCode(value: String?): String {
        val raw = value?.trim()?.uppercase(Locale.ROOT).orEmpty()
        if (raw.isEmpty()) return ""
        for (token in raw.split(';', ',', '|', '/')) {
            COUNTRY_CODES[token.trim()]?.let { return it }
        }
        return COUNTRY_CODES[raw].orEmpty()
    }

    /** Separa "BR: ESPN" em ("BR", "ESPN"). */
    fun splitCountryPrefix(title: String): Pair<String, String> {
        // Quase nenhum título tem dois-pontos, e criar o casador é o que custa.
        if (':' !in title) return "" to title
        val m = COUNTRY_PREFIX_RE.find(title) ?: return "" to title
        return countryCode(m.groupValues[1]) to title.substring(m.range.last + 1).trim()
    }

    /** Separa "Dazn 01 Br" em ("BR", "Dazn 01"). */
    fun splitCountrySuffix(title: String): Pair<String, String> {
        if (isCommonText(title) && (title.length < 4 || !isSpace(title[title.length - 3]))) return "" to title
        val m = COUNTRY_SUFFIX_RE.find(title) ?: return "" to title
        return countryCode(m.groupValues[1]) to title.substring(0, m.range.first).trim()
    }

    /**
     * Separa o carimbo antes da barra, devolvendo (país, nome).
     *
     * Recusa quando sobra apenas uma sigla de país ("ADN | CL" é nome + país, no
     * sentido oposto). Quando o carimbo é país ("AR | SEE TV"), ele sai como
     * país em vez de ser descartado.
     */
    fun splitPipePrefix(title: String): Pair<String, String> {
        if ('|' !in title) return "" to title
        val m = PIPE_PREFIX_RE.find(title) ?: return "" to title
        val stripped = title.removeRange(m.range).trim()
        if (stripped.isEmpty() || stripped == title.trim()) return "" to title
        if (countryCode(stripped).isNotEmpty()) return "" to title
        val stamp = m.value.substringBefore('|').trim()
        return countryCode(stamp) to stripped
    }

    private const val HEX = "0123456789abcdef"

    private fun isAscii(text: String): Boolean = text.none { it.code >= 0x80 }

    private val md5 = object : ThreadLocal<MessageDigest>() {
        override fun initialValue(): MessageDigest = MessageDigest.getInstance("MD5")
    }

    fun channelId(url: String): String {
        val digest = checkNotNull(md5.get()).digest(url.toByteArray())
        // Sem String.format: chamado 16 vezes por canal, ele era um terço do
        // tempo de montar o catálogo na caixa de TV.
        val out = StringBuilder(12)
        for (i in 0 until 6) {
            val byte = digest[i].toInt() and 0xff
            out.append(HEX[byte shr 4]).append(HEX[byte and 0x0f])
        }
        return out.toString()
    }

    fun isGarbageTitle(title: String): Boolean {
        if (title.length > 250) return true
        val tl = title.lowercase(Locale.ROOT)
        return GARBAGE_MARKERS.any { it in tl } || ("\"," in title && LEAKED_EXTINF.containsMatchIn(title))
    }

    /**
     * Reinterpreta mojibake (UTF-8 lido como cp1252/latin-1).
     *
     * O encode/decode precisa ser SEM PERDA, como o `str.encode` do Python, que
     * levanta `UnicodeEncodeError` e deixa o título intacto. Com a substituição
     * padrão do Java, todo caractere fora do cp1252 virava `?`: "Cazetv 🇧🇷⚽"
     * chegava como "Cazetv ????" e os programas coreanos da mesma emissora
     * ("KBS 신사와 아가씨", "KBS 무슨일이") colapsavam todos no card "KBS".
     */
    private fun fixMojibake(s: String): String {
        // UTF-8 lido errado começa por um byte líder (Â a ô) seguido de um byte
        // de continuação. "São" não passa daqui; só o suspeito paga os codecs.
        val first = s.indexOfFirst { it.code >= 0x80 }
        if (first < 0 || s[first].code !in 0xC2..0xF4) return s
        val next = s.getOrNull(first + 1)?.code ?: return s
        if (next < 0x80 || next in 0xC0..0xFF) return s
        for (name in listOf("windows-1252", "ISO-8859-1")) {
            runCatching {
                val encoder = charset(name).newEncoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                val bytes = encoder.encode(CharBuffer.wrap(s))
                val decoder = Charsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                val fixed = decoder.decode(bytes).toString()
                if (fixed != s) return fixed
            }
        }
        return s
    }

    fun cleanTitle(title: String): String {
        var t = (if (isAscii(title)) title else TITLE_BULLET_RE.replace(title, "")).trim()
        if ('|' in t) t = TITLE_PIPE_CC_RE.replace(t, "").trim()
        t = stripCodec(t).trim()
        t = squeeze(t).trim()
        // Título só com ASCII não tem mojibake nem versalete para trocar.
        val ascii = isAscii(t)
        val fixed = if (ascii) t else fixMojibake(t)
        if (fixed != t && !fixed.contains('�')) {
            // Fontes com UTF-8 lido como Latin-1 só revelam o separador "•"
            // depois da correção; reaplica a limpeza ao título normalizado.
            t = TITLE_BULLET_RE.replace(fixed, "").trim()
            t = TITLE_PIPE_CC_RE.replace(t, "").trim()
            t = CODEC_SUFFIX_RE.replace(t, "").trim()
        }
        // Versaletes ("Globo sᴘ") são enfeite: sem a troca viravam outro card.
        if (!ascii) t = t.map { SMALL_CAPS[it] ?: it }.joinToString("")
        t = stripFastNumber(t)
        return t.ifBlank { title.trim() }
    }

    fun detectQuality(title: String): String {
        val t = title.lowercase(Locale.ROOT)
        if (listOf("4k", "uhd", "2160").any { it in t }) return "4K"
        if (listOf("fhd", "1080").any { it in t }) return "FHD"
        if (listOf("hd", "720").any { it in t }) return "HD"
        return "SD"
    }

    /**
     * Equivalente a `unicodedata.combining(c) == 0` do Python.
     *
     * O critério é a CLASSE COMBINANTE canônica, não a categoria geral: o
     * seletor de variação U+FE0F é categoria Mn mas tem classe combinante 0,
     * então o Python o preserva. Filtrando por categoria, "Cazetv 🇧🇷⚽️" perdia
     * o seletor e o nome-base divergia do backend.
     */
    private fun stripAccents(text: String): String {
        if (isAscii(text)) return text
        val normalized = Normalizer.normalize(text, Normalizer.Form.NFKD)
        val out = StringBuilder(normalized.length)
        var i = 0
        while (i < normalized.length) {
            val cp = normalized.codePointAt(i)
            val width = Character.charCount(cp)
            if (canonicalCombiningClass(cp) == 0) out.appendCodePoint(cp)
            i += width
        }
        return out.toString()
    }

    // `Character.getType` não expõe a classe combinante; a JDK guarda o dado no
    // ICU interno. `Normalizer` decompõe mas não informa a classe, então a
    // aproximação é a categoria Mn/Mc/Me MENOS os pontos de classe 0 conhecidos
    // que aparecem em nome de canal (seletores de variação e ZWJ de emoji).
    private fun canonicalCombiningClass(cp: Int): Int {
        if (cp in 0xFE00..0xFE0F) return 0 // VARIATION SELECTOR-1..16
        if (cp == 0x200D) return 0 // ZERO WIDTH JOINER
        return when (Character.getType(cp)) {
            Character.NON_SPACING_MARK.toInt(),
            Character.COMBINING_SPACING_MARK.toInt(),
            Character.ENCLOSING_MARK.toInt(),
            -> 1
            else -> 0
        }
    }

    // baseNameParts roda ~10 regexes pesados; memoizar por cleanTitle corta o
    // custo dominante do sync (28k canais, chamado 3×/canal entre key/brand/display).
    private val basePartsCache =
        java.util.concurrent.ConcurrentHashMap<String, Pair<String, String>>()
    private val brandCache = java.util.concurrent.ConcurrentHashMap<String, String>()
    private val displayCache = java.util.concurrent.ConcurrentHashMap<String, String>()
    /**
     * Solta os títulos guardados na montagem. Quem consulta depois calcula de
     * novo só o que mostra; na caixa de 1 GB os caches inteiros não cabem à toa.
     */
    fun forgetTitles() {
        basePartsCache.clear()
        groupKeyCache.clear()
        brandCache.clear()
        displayCache.clear()
        ChannelFamilies.forgetTitles()
    }

    private val sourceNameCache = java.util.concurrent.ConcurrentHashMap<String, String>()
    private val groupKeyCache = java.util.concurrent.ConcurrentHashMap<String, Pair<String, String>>()

    /**
     * Devolve (país, nome-base) a partir do título limpo.
     *
     * Preserva o NÚMERO do canal (ESPN 2 ≠ ESPN), mas remove qualidade, tags de
     * feed alternativo, carimbo antes da barra e a sigla de país (prefixo
     * "BR: " ou sufixo " Br"). O país sai junto porque separa CARDS sem separar
     * MARCAS: a edição brasileira do DAZN não é a portuguesa.
     */
    fun baseNameParts(cleanTitle: String): Pair<String, String> =
        basePartsCache.getOrPut(cleanTitle) { computeBaseNameParts(cleanTitle) }

    /** Nome-base do canal (ver [baseNameParts]). */
    fun channelBaseName(cleanTitle: String): String = baseNameParts(cleanTitle).second

    private fun computeBaseNameParts(cleanTitle: String): Pair<String, String> {
        val (prefixCountry, afterPrefix) = splitCountryPrefix(cleanTitle)
        val (pipeCountry, afterPipe) = splitPipePrefix(afterPrefix)
        var t = stripSuperscript(stripFastNumber(stripProviderNoise(afterPipe)))
        t = stripQualityAndAlt(stripVariantTag(t))
        t = squeeze(stripEdgeNoise(t)).trim()
        // O país sai antes da normalização do número: "Dazn 01 Br" é o "Dazn 01"
        // brasileiro, e ambos precisam terminar no mesmo nome-base "DAZN".
        val (suffixCountry, withoutCountry) = splitCountrySuffix(t)
        t = unpadNumbers(stripEdgeNoise(withoutCountry).trim())
        t = stripAccents(t).uppercase(Locale.ROOT)
        t = squeeze(splitGluedNumber(t)).trim()
        val base = t.ifBlank { stripAccents(cleanTitle).uppercase(Locale.ROOT).trim() }
        val country = prefixCountry.ifEmpty { pipeCountry }.ifEmpty { suffixCountry }
        return country to base
    }

    /**
     * Chave de agrupamento tolerante a grafia.
     *
     * Deriva do nome-base e ainda remove emoji, símbolos decorativos, pontuação
     * e TODO espaço interno: "CazeTV" / "Cazé TV" / "Cazetv 🇧🇷⚽️" → "CAZETV".
     */
    fun channelGroupKey(cleanTitle: String): String = groupParts(cleanTitle).second

    /**
     * Edição que o título declara: país (ISO), [LATAM] ou vazio. A chave do
     * canal não a inclui; a do card, sim ([countryCardKey]).
     */
    fun channelEdition(cleanTitle: String): String = groupParts(cleanTitle).first

    private fun groupParts(cleanTitle: String): Pair<String, String> =
        groupKeyCache.getOrPut(cleanTitle) { computeGroupParts(cleanTitle) }

    /** Tira pontuação e espaço; `+`, `&` e `_` ficam ([KEY_PUNCT_RE]). */
    private fun compactKey(name: String): String {
        if (!isAscii(name)) return WHITESPACE_RE.replace(KEY_PUNCT_RE.replace(name, ""), "").trim()
        if (name.all(::isAsciiKeyChar)) return name
        return name.filter(::isAsciiKeyChar)
    }

    private fun withoutSpaces(text: String): String =
        if (isCommonText(text) && text.none(::isSpace)) text else WHITESPACE_RE.replace(text, "")

    private fun isAsciiKeyChar(c: Char): Boolean =
        c in 'A'..'Z' || c in '0'..'9' || c in 'a'..'z' || c == '+' || c == '&' || c == '_'

    private fun hasEditionBrand(key: String): Boolean = EDITION_BRAND_STARTS.any { key.startsWith(it) }

    private fun computeGroupParts(cleanTitle: String): Pair<String, String> {
        // Os símbolos saem ANTES do nome-base: o NFKD de stripAccents decompõe
        // letras cercadas em letras normais (Ⓢ → S), e aí "XSport Ⓢ" viraria
        // "XSPORTS" e colidiria com o XSPORTS brasileiro.
        var (country, withoutCountry) = splitCountryPrefix(cleanTitle)
        val stripped = decorToSpace(withoutCountry)
        var key = ""
        if (stripped.isNotBlank()) {
            val (suffixCountry, base) = baseNameParts(stripped)
            if (country.isEmpty()) country = suffixCountry
            key = base
        }
        key = compactKey(key)
        // Grafias Band Sports/BandSports/Band Esporte apontam para a mesma grade.
        if (key.startsWith("BAND")) BAND_SPORTS_RE.matchEntire(key)?.let { key = "BANDSPORTS${it.groupValues[1]}" }
        // "Premiere Clubes" é o Premiere 1, escrito de três formas pelas fontes
        // ("Premiere Clubes", "Premiere 1", "Premiere 01 Clubes") mais o nome
        // antigo "Premiere FC". "Premiere" sozinho fica de fora: não dá para
        // afirmar que é o canal 1.
        // O nome sozinho ("Premiere", "Premeire") não diz qual canal é.
        if (key.startsWith("P") && (key == "PFC" || PREMIERE_QUALIFIER_RE.containsMatchIn(key))) {
            PREMIERE_RE.matchEntire(key)?.let {
                val raw = it.groupValues[1].ifEmpty { it.groupValues[2] }
                val number = raw.trimStart('0').ifEmpty { if (raw.isEmpty()) "" else "1" }
                key = if (number.isEmpty() || number == "1") {
                    "PREMIERECLUBES"
                } else {
                    "PREMIERE$number"
                }
            }
        }
        if (hasEditionBrand(key)) {
            EDITION_RE.matchEntire(key)?.let {
                if (country.isEmpty()) country = editionCountry(it.groupValues[2])
                key = it.groupValues[1] + it.groupValues[3]
            } ?: EDITION_AFTER_RE.matchEntire(key)?.let {
                if (country.isEmpty()) country = editionCountry(it.groupValues[3])
                key = it.groupValues[1] + it.groupValues[2]
            }
        }
        key = KEY_ALIASES[key] ?: key
        KEY_REWRITES.firstOrNull { it.literal in key && it.pattern.matches(key) }?.let {
            key = it.pattern.replace(key, it.replacement)
        }
        // "XSport" e "X Sports" são o mesmo canal; o 2 segue separado.
        if (key.startsWith("XSPORT")) XSPORTS_RE.matchEntire(key)?.let { key = "XSPORTS${it.groupValues[1]}" }
        if (key.startsWith("DAZNSPORT")) DAZN_SPORTS_RE.matchEntire(key)?.let { key = "DAZN${it.groupValues[1]}" }
        // "BR SPORT N" é como algumas listas brasileiras rebatizam o ESPN N.
        if (key.startsWith("BRSPORT")) BR_SPORT_RE.matchEntire(key)?.let {
            key = "ESPN${it.groupValues[1]}"
            country = "BR"
        }
        // Canais que só existem no Brasil: a edição vem do canal, não da fonte.
        if (BR_ONLY_STARTS.any { key.startsWith(it) } && BR_ONLY_RE.matches(key)) country = "BR"
        // Nessas famílias o canal 1 é o nome sem número: "ESPN 1" é o ESPN.
        if (key.endsWith('1')) FIRST_CHANNEL_RE.matchEntire(key)?.let { key = it.groupValues[1] }
        if (key.isEmpty()) key = channelBaseName(withoutCountry)
        return country to key
    }

    /**
     * Marca/emissora: nome-base SEM país/número final.
     *
     * Agrupa famílias: ESPN / "BR: ESPN" / "ESPN 2" → 'ESPN'. Usado na sidebar.
     */
    fun channelBrand(cleanTitle: String): String =
        brandCache.getOrPut(cleanTitle) { computeBrand(cleanTitle) }

    private fun computeBrand(cleanTitle: String): String {
        // A família do registro vence: ESPN Premium, Extra e U caem em "ESPN".
        ChannelFamilies.familyForKey(channelGroupKey(cleanTitle))?.let { return it.brand }
        // Fora do registro, emoji e símbolos saem antes do nome-base, como na
        // chave: "SporTV 3 🇧🇷" rendia a marca "SPORTV 3 🇧🇷".
        val withoutCountry = splitCountryPrefix(cleanTitle).second
        val stripped = decorToSpace(withoutCountry)
        var base = if (stripped.isNotBlank()) channelBaseName(stripped) else ""
        if (base.any { !isBrandChar(it) }) base = BRAND_PUNCT_RE.replace(base, " ")
        base = squeeze(base)
        if (!isCommonText(base) || isBrandEdge(base.firstOrNull() ?: 'a') || isBrandEdge(base.lastOrNull() ?: 'a')) {
            base = BRAND_EDGE_RE.replace(base, "")
        }
        base = base.ifEmpty { channelBaseName(cleanTitle) }
        val brand = (if (!isCommonText(base) || base.lastOrNull()?.isDigit() == true) TRAILING_NUM_RE.replace(base, "") else base).trim()
        // "Premiere Clubes" é programação da mesma emissora: um filtro só.
        if (brand == "PREMIERE" || brand.startsWith("PREMIERE ")) return "PREMIERE"
        val compactBrand = withoutSpaces(brand)
        if (compactBrand.startsWith("BAND") && BAND_BRAND_RE.matches(compactBrand)) return "BAND SPORTS"
        if (hasEditionBrand(compactBrand)) {
            val edition = EDITION_RE.matchEntire(compactBrand) ?: EDITION_AFTER_RE.matchEntire(withoutSpaces(base))
            if (edition != null) {
                val name = edition.groupValues[1]
                return if (name.endsWith("SPORTS")) name.removeSuffix("SPORTS") + " SPORTS" else name
            }
        }
        if (compactBrand.startsWith("DAZNSPORT") && DAZN_BRAND_RE.matches(compactBrand)) return "DAZN"
        if (compactBrand.startsWith("P") && PREMIERE_RE.matches(compactBrand)) return "PREMIERE"
        if (compactBrand.startsWith("BRSPORT") && BR_SPORT_BRAND_RE.matches(compactBrand)) return "ESPN"
        if (compactBrand in KEY_ALIASES) return "DESIMPEDIDOS"
        return brand.ifBlank { base }
    }

    /** Caractere ASCII que [BRAND_PUNCT_RE] mantém; o resto passa pela regex. */
    private fun isBrandChar(c: Char): Boolean =
        c in 'A'..'Z' || c in '0'..'9' || c in 'a'..'z' || c == ' ' || c in "_+&'/.:!?-"

    private fun isBrandEdge(c: Char): Boolean = isSpace(c) || c in ".:!?/'-"

    // Enfeite nas pontas do nome do card ("☆ Drive Channel 🇧🇷"), como o
    // `_DISPLAY_EDGE_DECOR_RE` do servidor. Só as pontas: "Canal+" e "Yes!"
    // ficam como estão, e "#" não conta como enfeite.
    private const val EDGE_DECOR_CLASS =
        """[\s\p{Z}\x{10000}-\x{10FFFF}\u2190-\u2bff\u2600-\u27bf\ufe0f]"""
    private val DISPLAY_EDGE_DECOR_RE = Regex("^$EDGE_DECOR_CLASS+|$EDGE_DECOR_CLASS+$")

    /** Quantidade de emoji e símbolo decorativo num nome (`_decor_noise_score`). */
    fun decorNoiseScore(name: String): Int =
        if (isAscii(name)) 0 else NON_BMP_RE.findAll(name).count() + DECOR_SYMBOL_RE.findAll(name).count()

    /** Nome do card sem enfeite nas pontas; vazio volta o original. */
    fun tidyDisplayName(name: String): String =
        if (isAscii(name)) name.trim().ifEmpty { name } else DISPLAY_EDGE_DECOR_RE.replace(name, "").trim().ifEmpty { name }

    /**
     * Nome do card de um grupo: a grafia mais limpa entre as variantes, como
     * `_pick_display_name` do servidor (CAT-08). Menos enfeite vence, depois o
     * nome mais curto; empate fica com a primeira vista. Apelido ("Pfc") perde
     * para o nome oficial quando ele aparece.
     */
    fun pickDisplayName(candidates: List<String>): String {
        if (candidates.isEmpty()) return ""
        if (candidates.size == 1) return tidyDisplayName(candidates[0])
        val official = candidates.filter {
            stripAccents(it).uppercase().filter { c -> c in 'A'..'Z' } !in KEY_ALIASES
        }
        val best = official.ifEmpty { candidates }.minWith(
            compareBy<String>({ decorNoiseScore(it) }, { it.codePointCount(0, it.length) }),
        )
        return tidyDisplayName(best)
    }

    /** Nome humano: remove qualidade/tags mas preserva acentos e capitalização. */
    fun channelDisplayName(cleanTitle: String): String =
        displayCache.getOrPut(cleanTitle) { computeDisplayName(cleanTitle) }

    private fun computeDisplayName(cleanTitle: String): String {
        val (_, withoutCountry) = splitCountryPrefix(cleanTitle)
        var t = stripFastNumber(stripProviderNoise(splitPipePrefix(withoutCountry).second))
        t = stripQualityAndAlt(stripVariantTag(stripSuperscript(t)))
        t = squeeze(stripEdgeNoise(t)).trim()
        // O país também sai do fim: a edição é sinalizada pelo distintivo do card.
        t = splitCountrySuffix(t).second
        t = stripEdgeNoise(t).trim()
        // Mesma normalização do nome-base: o card não anuncia "Sportv 01".
        t = squeeze(splitGluedNumber(unpadNumbers(t))).trim()
        return t.ifBlank { cleanTitle.trim() }
    }

    /**
     * Funde o card "MARCA 1" no card "MARCA" quando as duas grafias existem.
     *
     * Fontes diferentes numeram a mesma família de dois jeitos ("Dazn 01 HD" e
     * "Dazn 1"). O "01" é apagado por ser o canal-base, mas o "1" é preservado
     * — um número sem zero costuma ser nome de verdade ("Arte 1" ≠ "arte", RTP
     * 1, RAI 1). A fusão só acontece com EVIDÊNCIA: o mesmo stem precisa
     * aparecer com zero à esquerda e o card-alvo precisa existir.
     */
    fun firstChannelAliases(channels: List<Channel>): Map<String, String> {
        val paddedStems = HashSet<String>()
        val keys = HashSet<String>()
        val candidates = LinkedHashMap<String, String>()
        for (ch in channels) {
            val clean = ch.title
            val key = channelGroupKey(clean)
            keys.add(key)
            val bare = splitCountrySuffix(splitPipePrefix(clean).second).second
            if (hasSpacedZero(bare)) PADDED_FAMILY_RE.find(bare)?.let {
                paddedStems.add(
                    stripAccents(it.groupValues[1]).uppercase(Locale.ROOT).trim(),
                )
            }
            val one = if (key.endsWith("1")) TRAILING_ONE_RE.find(baseNameParts(clean).second) else null
            if (one != null) candidates[key] = one.groupValues[1]
        }
        val aliases = LinkedHashMap<String, String>()
        for ((key, stem) in candidates) {
            val target = key.dropLast(1)
            if (stem in paddedStems && target.isNotEmpty() && target in keys) {
                aliases[key] = target
            }
        }
        return aliases
    }

    /** Rótulo curto da variante: "FHD · br-main [ALTER]". */
    // HUB-09: nome legível da fonte, como `_friendly_source_name` (servidor) e
    // `friendlySourceName` (Hub); a fixture tests/fixtures/source_names.json
    // confere os três.
    private val SOURCE_PREFIX_RE = Regex("""^(?:rsrch|disc|tg|seed|crawl|gh|ext)\d*$""")
    private val SOURCE_TRAILING =
        setOf("m3u", "m3u8", "list", "lista", "playlist", "index", "raw", "main", "master")
    private val SOURCE_TRAILING_RE = Regex("""^(?:m3u8?|lista|list)\d+$|^\d+$""")
    private val SOURCE_ACRONYMS =
        setOf("tv", "fm", "am", "hd", "tcl", "uk", "us", "iptv", "fast", "hls", "epg", "vod")
    private val SOURCE_ACRONYM_RE = Regex("""^(?:tv|fm)\d+$""")
    private val SOURCE_SPLIT_RE = Regex("""[-_.\s]+""")
    private val COUNTRY_TOKEN_RE = Regex("^[a-z]{2}$")

    /** Nome legível da fonte; "Fonte" quando nada sobra do nome técnico. */
    fun friendlySourceName(slug: String): String =
        sourceNameCache.getOrPut(slug) { computeSourceName(slug) }

    private fun computeSourceName(slug: String): String {
        val tokens = slug.trim().lowercase().split(SOURCE_SPLIT_RE).filter { it.isNotEmpty() }
        var start = 0
        var country = false
        while (start < tokens.size) {
            val token = tokens[start]
            if (SOURCE_PREFIX_RE.matches(token) || token == "global") {
                start++
            } else if (!country && COUNTRY_TOKEN_RE.matches(token)) {
                // Só um código de país: "br-rc" é a fonte "Rc".
                country = true
                start++
            } else {
                break
            }
        }
        var end = tokens.size
        while (end > start && (tokens[end - 1] in SOURCE_TRAILING || SOURCE_TRAILING_RE.matches(tokens[end - 1]))) {
            end--
        }
        val words = tokens.subList(start, end).map { token ->
            if (token in SOURCE_ACRONYMS || SOURCE_ACRONYM_RE.matches(token)) {
                token.uppercase()
            } else {
                token.replaceFirstChar { it.uppercase() }
            }
        }
        return words.joinToString(" ").ifEmpty { "Fonte" }
    }

    fun variantLabel(ch: Channel): String {
        val quality = ch.quality
        val source = friendlySourceName(ch.source)
        val tag = if ('(' in ch.title || '[' in ch.title) VARIANT_TAG_RE.find(ch.title)?.value?.trim().orEmpty() else ""
        val sup = if (isAscii(ch.title)) "" else SUPERSCRIPT_RE.find(ch.title)?.value.orEmpty()
        val extra = when {
            tag.isNotEmpty() -> " $tag"
            sup.isNotEmpty() -> " alt$sup"
            else -> ""
        }
        return "$quality · $source$extra"
    }

    private const val RADIO_KEY_PREFIX = "RADIO"
    private const val RADIO_BRAND = "RADIO"
    private val RADIO_NAME_RE = Regex("(?iu)^r[aá]dio\\b")

    /** Sufixo do card sem país que tem homônimo brasileiro: "ESPN@ZZ". */
    private const val UNKNOWN_EDITION = "ZZ"

    /** Chave do canal, sem o país, com o prefixo que separa a rádio da TV. */
    private fun channelKey(title: String, group: String, aliases: Map<String, String> = emptyMap()): String {
        val raw = channelGroupKey(title)
        val key = aliases[raw] ?: raw
        return if (ChannelFamilies.isRadio(title, group) && !key.startsWith(RADIO_KEY_PREFIX)) RADIO_KEY_PREFIX + key else key
    }

    /**
     * Edição da fonte: a gravada no canal, a do título ou a da família que só
     * existe no Brasil (Premiere, SporTV...), como no backend.
     */
    private fun editionOf(title: String, country: String, key: String): String =
        country.trim().uppercase(Locale.ROOT).ifEmpty { channelEdition(title) }.ifEmpty {
            if (key.startsWith(RADIO_KEY_PREFIX)) "" else ChannelFamilies.familyForKey(key)?.country.orEmpty()
        }

    fun channelEdition(channel: Channel): String =
        editionOf(channel.title, channel.country.orEmpty(), channelKey(channel.title, channel.group))

    /**
     * Chave do card de um canal num país, a mesma de `_country_card_key` do
     * servidor: "ESPN" (Brasil), "ESPN@US" (EUA). A transmissão de cada país é
     * outra, e a queda automática do player percorre as fontes do card. O
     * canal sem país só leva "@ZZ" quando existe o card brasileiro.
     */
    private fun countryCardKey(key: String, edition: String, brazilianKeys: Set<String>): String = when {
        edition == "BR" -> key
        edition.isNotEmpty() -> "$key@$edition"
        key in brazilianKeys -> "$key@$UNKNOWN_EDITION"
        else -> key
    }

    /** Canais com edição brasileira; calcule sobre o catálogo inteiro, não sobre uma prateleira. */
    fun brazilianKeys(channels: List<Channel>, aliases: Map<String, String> = emptyMap()): Set<String> =
        channels.mapNotNullTo(HashSet()) { ch ->
            channelKey(ch.title, ch.group, aliases).takeIf { editionOf(ch.title, ch.country.orEmpty(), it) == "BR" }
        }

    /**
     * Chave do card de um canal avulso (item do histórico), pela mesma regra
     * de [buildChannelGroups], sem os apelidos do canal 1 (ATV-16). Sem país,
     * é a chave sem sufixo; ver [savedCardKeys].
     */
    fun cardKey(title: String, group: String, country: String = ""): String {
        val key = channelKey(title, group)
        return countryCardKey(key, editionOf(title, country, key), emptySet())
    }

    /** Edição de um item guardado: vazia é sem país; nula, desconhecida (item antigo). */
    fun savedEdition(entry: Channel): String? =
        channelEdition(entry).ifEmpty { if (entry.country == null) null else "" }

    /**
     * Chaves de card que podem ser as do item guardado, da exata para a de
     * compatibilidade: a sem sufixo é a do card sem país quando não há o
     * brasileiro, e a única do servidor que junta os países num card. Quem
     * acha um card por ela confere a edição antes de usá-lo.
     */
    fun savedCardKeys(entry: Channel): List<String> {
        val key = channelKey(entry.title, entry.group)
        return when (val edition = savedEdition(entry)) {
            null, "BR" -> listOf(key)
            else -> listOf("$key@${edition.ifEmpty { UNKNOWN_EDITION }}", key)
        }
    }

    private val NETWORK_ID_RE = Regex("""\.([a-z]{2})(?:@([^@]+))?$""", RegexOption.IGNORE_CASE)
    private val FEED_NAMES = setOf("sd", "hd", "fhd", "uhd", "4k", "east", "west", "national")
    /** Finais de `tvg-id` que são códigos ISO, mas nas listas querem dizer TV, SD e FM. */
    private val NOT_COUNTRY_IDS = setOf("TV", "SD", "FM")
    private val ISO_COUNTRIES: Set<String> by lazy { Locale.getISOCountries().toHashSet() }
    /** Só lista oficial ou FAST é de um país só; as da comunidade misturam. */
    private val SINGLE_COUNTRY_SOURCE_RE = Regex("^country/([a-z]{2})/(?:official|fast)$")

    private fun isoCountry(value: String): String =
        countryCode(value).ifEmpty { value.trim().uppercase(Locale.ROOT).takeIf { it in ISO_COUNTRIES }.orEmpty() }

    /**
     * País de uma entrada do catálogo montado no aparelho, do sinal mais forte
     * ao mais fraco; vazio quando nenhum serve. Lista brasileira da comunidade
     * não prova o país, e nela a id "ESPN.us" costuma ser a ESPN do Brasil.
     */
    fun entryCountry(title: String, attrs: Map<String, String>, sourceGroup: String): String {
        splitCountryPrefix(title).first.ifEmpty { null }?.let { return it }
        val declared = isoCountry(attrs["tvg-country"].orEmpty())
        // BR ou US declarado vence a regra por nome, que põe todo DAZN no Brasil.
        if (declared == "BR" || declared == "US") return declared
        channelEdition(title).ifEmpty { declared }.ifEmpty { null }?.let { return it }
        attrs["tvg-id"].orEmpty().trim().takeIf { '.' in it }?.let { NETWORK_ID_RE.find(it) }?.let { id ->
            val feed = id.groupValues[2].lowercase(Locale.ROOT)
            // "ESPN.us@Brazil": a rede é americana, a edição é a brasileira.
            val network = id.groupValues[1].uppercase(Locale.ROOT)
            // Feed regional de rede brasileira ("BandNews.br@SaoPaulo") segue BR;
            // o de rede estrangeira pode ser de outro país e fica sem edição.
            if (feed.isNotEmpty() && feed !in FEED_NAMES) return countryCode(feed).ifEmpty { if (network == "BR") "BR" else "" }
            if (network == "US" && sourceGroup.startsWith("country/br/")) return ""
            if (network !in NOT_COUNTRY_IDS) isoCountry(network).ifEmpty { null }?.let { return it }
        }
        if (!sourceGroup.startsWith("country/")) return ""
        return SINGLE_COUNTRY_SOURCE_RE.find(sourceGroup)?.let { isoCountry(it.groupValues[1]) }.orEmpty()
    }

    /**
     * Agrupa canais por canal e país, preservando variantes (fonte/qualidade).
     *
     * `aliases` vem de [firstChannelAliases] e reúne as duas grafias do canal 1.
     * Quem agrupa uma prateleira passa [brazilianKeys] do catálogo inteiro:
     * senão o mesmo card teria uma chave em Esportes e outra em Todos.
     */
    fun buildChannelGroups(
        channels: List<Channel>,
        aliases: Map<String, String> = emptyMap(),
        brazilianKeys: Set<String> = brazilianKeys(channels, aliases),
    ): List<ChannelGroup> {
        data class Acc(
            val key: String,
            val displayName: String,
            val brand: String,
            var logo: String,
            val group: String,
            val names: MutableList<String> = ArrayList(),
            val seenUrls: MutableSet<String> = HashSet(),
            val variants: MutableList<ChannelVariant> = ArrayList(),
        )

        val groups = LinkedHashMap<String, Acc>()
        for (ch in channels) {
            val channelKey = channelKey(ch.title, ch.group, aliases)
            val edition = editionOf(ch.title, ch.country.orEmpty(), channelKey)
            val key = countryCardKey(channelKey, edition, brazilianKeys)
            var displayName = channelDisplayName(ch.title)
            var brand = channelBrand(ch.title)
            // Rádio tem card próprio: a rádio ESPN americana caía no card de TV
            // homônimo e a variante tocava só áudio.
            if (ChannelFamilies.isRadio(ch.title, ch.group)) {
                if (!RADIO_NAME_RE.containsMatchIn(displayName)) displayName = "Rádio $displayName"
                brand = RADIO_BRAND
            }
            val acc = groups.getOrPut(key) {
                Acc(
                    key = key,
                    displayName = displayName,
                    brand = brand,
                    logo = ch.logo,
                    group = ch.group,
                )
            }
            // Toda grafia conta para o nome do card, como no servidor.
            acc.names.add(displayName)
            if (ch.url in acc.seenUrls) continue
            acc.seenUrls.add(ch.url)
            if (acc.logo.isBlank() && ch.logo.isNotBlank()) acc.logo = ch.logo
            acc.variants.add(
                ChannelVariant(
                    id = ch.id,
                    title = ch.title,
                    url = ch.url,
                    logo = ch.logo,
                    group = ch.group,
                    source = ch.source,
                    quality = ch.quality,
                    country = edition,
                    tvg_id = ch.tvg_id,
                    label = variantLabel(ch),
                    headers = ch.headers,
                ),
            )
        }

        return groups.values.map { acc ->
            val variants = acc.variants.sortedWith(
                compareByDescending<ChannelVariant> { QUALITY_RANK[it.quality] ?: 0 }
                    .thenBy { it.source }
                    .thenBy { it.title },
            )
            val qualities = variants.map { it.quality }.distinct()
                .sortedByDescending { QUALITY_RANK[it] ?: 0 }
            ChannelGroup(
                key = acc.key,
                display_name = pickDisplayName(acc.names).ifEmpty { acc.displayName },
                brand = acc.brand,
                logo = acc.logo,
                group = acc.group,
                quality = qualities.firstOrNull() ?: "SD",
                qualities = qualities,
                country = variants.first().country,
                countries = listOf(variants.first().country),
                variant_count = variants.size,
                primary = variants.first(),
                variants = variants,
            )
        }
    }
}
