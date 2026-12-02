package org.haprevival.android.data

import android.content.Context
import androidx.core.content.edit

/** The chosen player and a few switches. Nothing secret: the player has no login. */
class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("hap", Context.MODE_PRIVATE)

    var host: String?
        get() = sp.getString("host", null)
        set(v) = sp.edit { putString("host", v) }

    var port: Int
        get() = sp.getInt("port", org.haprevival.hapkit.HapEndpoint.API_PORT)
        set(v) = sp.edit { putInt("port", v) }

    var model: String
        get() = sp.getString("model", "").orEmpty()
        set(v) = sp.edit { putString("model", v) }

    var notificationEnabled: Boolean
        get() = sp.getBoolean("notification", true)
        set(v) = sp.edit { putBoolean("notification", v) }

    var albumSort: String
        get() = sp.getString("albumSort", "name").orEmpty()
        set(v) = sp.edit { putString("albumSort", v) }

    var albumGrid: Boolean
        get() = sp.getBoolean("albumGrid", true)
        set(v) = sp.edit { putBoolean("albumGrid", v) }

    var askedNotificationPermission: Boolean
        get() = sp.getBoolean("askedNotif", false)
        set(v) = sp.edit { putBoolean("askedNotif", v) }

    /** Settings › Display › Appearance: a ThemeId name. */
    var theme: String
        get() = sp.getString("theme", "EMBER").orEmpty()
        set(v) = sp.edit { putString("theme", v) }

    var followSystem: Boolean
        get() = sp.getBoolean("followSystem", false)
        set(v) = sp.edit { putBoolean("followSystem", v) }

    /** How lists of tracks show: a ListDisplay name. */
    var listDisplay: String
        get() = sp.getString("listDisplay", ListDisplay.BY_ALBUM.name).orEmpty()
        set(v) = sp.edit { putString("listDisplay", v) }

    /** Cover storage limit in MB; 0 means unlimited (the default). */
    var coverCapMb: Int
        get() = sp.getInt("coverCapMb", 0)
        set(v) = sp.edit { putInt("coverCapMb", v) }

    /** The launcher icon: an AppIcon name. */
    var appIcon: String
        get() = sp.getString("appIcon", "EMBER").orEmpty()
        set(v) = sp.edit { putString("appIcon", v) }

    /** "Download all now" was asked for and is not finished: it resumes on its own. */
    var coverDownloadWanted: Boolean
        get() = sp.getBoolean("coverDownloadWanted", false)
        set(v) = sp.edit { putBoolean("coverDownloadWanted", v) }

    /** Why that download waits: "", "standby" or "unreachable". */
    var coverDownloadPause: String
        get() = sp.getString("coverDownloadPause", "").orEmpty()
        set(v) = sp.edit { putString("coverDownloadPause", v) }

    /** True while the app runs on its built-in demo player. */
    var demo: Boolean
        get() = sp.getBoolean("demo", false)
        set(v) = sp.edit { putBoolean("demo", v) }
}

/** Settings › Display › Lists: how a list of tracks shows. */
enum class ListDisplay { BY_ALBUM, BY_ALBUM_WITH_TRACKS, BY_TRACK;

    companion object {
        fun fromName(name: String?) = entries.firstOrNull { it.name == name } ?: BY_ALBUM
    }
}
