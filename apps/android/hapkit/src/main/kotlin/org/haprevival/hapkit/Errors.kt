package org.haprevival.hapkit

/** Base for everything the player (or the way to it) can refuse. */
open class HapException(message: String, cause: Throwable? = null) : Exception(message, cause)

/**
 * The player answered with a JSON-RPC `error: [code, message]`.
 *
 * Note that `[1, "Any"]` is this device's generic refusal and is not a diagnosis
 * (docs/16-gotchas.md §6).
 */
class HapMethodException(
    val code: Int,
    val reason: String,
    val method: String,
    val version: String,
) : HapException("$method/v$version: [$code, \"$reason\"]")

/** HTTP or socket failure: the request did not complete, or the answer was not usable. */
class HapTransportException(message: String, cause: Throwable? = null) : HapException(message, cause)

/** A library (REST) call failed. */
class HapLibraryException(message: String, cause: Throwable? = null) : HapException(message, cause)

/** A playlist write was refused or the player did not come back. */
open class HapPlaylistException(message: String, cause: Throwable? = null) : HapException(message, cause)

/**
 * The playlist is not what the edit expected: the player refused the version
 * (`[1, "Any"]` on `updatePlaylist`), or the track is no longer at that position.
 * Read the playlist again; never resend the same edit.
 */
class HapPlaylistChangedException(message: String, cause: Throwable? = null) : HapPlaylistException(message, cause)
