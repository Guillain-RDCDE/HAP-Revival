package org.haprevival.hapkit

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.longOrNull

/**
 * Tolerant readers for the player's JSON.
 *
 * The player is inconsistent about types: `frequency` is a string in `audioInfo`
 * and a number in the REST catalogue, `playable` is the string "true", and an
 * unknown id answers `{}`. Every reader here accepts both spellings and falls
 * back to a default instead of throwing, so one odd field never loses a page.
 */
internal val HapJson = Json {
    ignoreUnknownKeys = true
    isLenient = true
}

internal fun parseJson(text: String): JsonElement = HapJson.parseToJsonElement(text)

internal fun JsonObject.prim(key: String): JsonPrimitive? =
    (this[key] as? JsonPrimitive)?.takeUnless { it is JsonNull }

internal fun JsonObject.str(key: String, default: String = ""): String =
    prim(key)?.content ?: default

internal fun JsonObject.long(key: String): Long? {
    val p = prim(key) ?: return null
    return p.longOrNull
        ?: p.doubleOrNull?.toLong()
        ?: p.content.trim().toLongOrNull()
        ?: p.content.trim().toDoubleOrNull()?.toLong()
}

internal fun JsonObject.int(key: String, default: Int = 0): Int = long(key)?.toInt() ?: default

internal fun JsonObject.double(key: String): Double? {
    val p = prim(key) ?: return null
    return p.doubleOrNull ?: p.content.trim().toDoubleOrNull()
}

internal fun JsonObject.bool(key: String): Boolean? {
    val p = prim(key) ?: return null
    return p.booleanOrNull ?: when (p.content.trim().lowercase()) {
        "true", "1", "yes", "on" -> true
        "false", "0", "no", "off" -> false
        else -> null
    }
}

internal fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject

internal fun JsonObject.arr(key: String): JsonArray? = this[key] as? JsonArray

internal fun JsonElement?.asObject(): JsonObject? = this as? JsonObject

internal fun jsonOf(vararg pairs: Pair<String, Any?>): JsonObject =
    JsonObject(pairs.associate { (k, v) -> k to toJson(v) })

internal fun toJson(v: Any?): JsonElement = when (v) {
    null -> JsonNull
    is JsonElement -> v
    is String -> JsonPrimitive(v)
    is Number -> JsonPrimitive(v)
    is Boolean -> JsonPrimitive(v)
    is Map<*, *> -> JsonObject(v.entries.associate { (k, value) -> k.toString() to toJson(value) })
    is Iterable<*> -> JsonArray(v.map { toJson(it) })
    else -> JsonPrimitive(v.toString())
}
