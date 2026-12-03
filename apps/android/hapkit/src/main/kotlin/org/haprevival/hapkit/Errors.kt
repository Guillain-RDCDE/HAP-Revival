package org.haprevival.hapkit

/**
 * Base for everything the player (or the way to it) can refuse.
 *
 * [kind] says what went wrong in words a person can act on; null lets [HapErrors.kindOf]
 * work it out from the cause. The message itself is technical: it goes in logs and in
 * the "Details" of an error, never in the sentence shown to the user.
 */
open class HapException(
    message: String,
    cause: Throwable? = null,
    val kind: HapErrorKind? = null,
) : Exception(message, cause)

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

/**
 * HTTP or socket failure: the request did not complete, or the answer was not usable.
 * [status] is the HTTP status when one came back.
 */
class HapTransportException(message: String, cause: Throwable? = null, val status: Int? = null) : HapException(message, cause)

/** A library (REST) call failed. [status] is the HTTP status when one came back. */
class HapLibraryException(message: String, cause: Throwable? = null, val status: Int? = null) : HapException(message, cause)

/** A playlist write was refused or the player did not come back. */
open class HapPlaylistException(
    message: String,
    cause: Throwable? = null,
    kind: HapErrorKind? = null,
) : HapException(message, cause, kind)

/**
 * The playlist is not what the edit expected: the player refused the version
 * (`[1, "Any"]` on `updatePlaylist`), or the track is no longer at that position.
 * Read the playlist again; never resend the same edit.
 */
class HapPlaylistChangedException(message: String, cause: Throwable? = null) :
    HapPlaylistException(message, cause, HapErrorKind.STALE_PLAYLIST)

/** There is no player to ask: the app is not connected to one. */
class HapNotConnectedException(message: String = "no player connected") :
    HapException(message, null, HapErrorKind.TIMEOUT)
