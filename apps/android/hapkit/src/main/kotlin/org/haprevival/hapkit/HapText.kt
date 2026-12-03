package org.haprevival.hapkit

import java.nio.ByteBuffer
import java.nio.CharBuffer
import java.nio.charset.CodingErrorAction
import java.text.Normalizer
import java.util.Locale

/** Text helpers shaped by what the player actually sends. */
object HapText {

    /**
     * Decode a response body, tolerating the player's mixed encodings (docs/16-gotchas.md §8).
     *
     * The player hands back whatever bytes its catalogue holds. Most of a page is valid
     * UTF-8, but a tag imported as Latin-1 leaves a bare high byte in the middle of it,
     * and a strict decoder would lose the whole page over one character. So: strict
     * UTF-8 first, and only the bytes that fail are read as Latin-1 — never the whole
     * body, and never a replacement character.
     */
    fun decode(bytes: ByteArray): String {
        val decoder = Charsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT)
        val input = ByteBuffer.wrap(bytes)
        // UTF-8 never yields more chars than bytes, and the Latin-1 fallback is 1:1.
        val out = CharBuffer.allocate(bytes.size + 1)
        while (true) {
            val result = decoder.decode(input, out, true)
            when {
                result.isUnderflow -> {
                    decoder.flush(out)
                    break
                }
                result.isError -> repeat(result.length()) {
                    out.put((input.get().toInt() and 0xFF).toChar())
                }
                else -> result.throwException()
            }
        }
        out.flip()
        return out.toString()
    }

    private val combining = Regex("\\p{Mn}+")

    /** Lowercase and strip accents, so `dvorak` finds `Dvořák` (same as hap_library._fold). */
    fun fold(text: String): String =
        Normalizer.normalize(text, Normalizer.Form.NFKD).replace(combining, "").lowercase(Locale.ROOT)
}
