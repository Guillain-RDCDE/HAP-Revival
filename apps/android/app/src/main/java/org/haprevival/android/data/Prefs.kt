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
}
