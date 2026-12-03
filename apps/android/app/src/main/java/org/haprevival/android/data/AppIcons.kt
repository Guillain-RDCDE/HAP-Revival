package org.haprevival.android.data

import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import org.haprevival.android.R

/** The launcher icons, the iOS app's set. Ember is the default. */
enum class AppIcon(val title: Int, val preview: Int) {
    EMBER(R.string.appicon_ember, R.drawable.appicon_ember),
    NIGHT(R.string.appicon_night, R.drawable.appicon_night),
    BURGUNDY(R.string.appicon_burgundy, R.drawable.appicon_burgundy),
    CHAMPAGNE(R.string.appicon_champagne, R.drawable.appicon_champagne),
    CREAM(R.string.appicon_cream, R.drawable.appicon_cream),
    FOREST(R.string.appicon_forest, R.drawable.appicon_forest),
    GRAPHITE(R.string.appicon_graphite, R.drawable.appicon_graphite),
    MIDNIGHT(R.string.appicon_midnight, R.drawable.appicon_midnight),
    PETROL(R.string.appicon_petrol, R.drawable.appicon_petrol),
    VINTAGE(R.string.appicon_vintage, R.drawable.appicon_vintage),
    WALNUT(R.string.appicon_walnut, R.drawable.appicon_walnut);

    /** The manifest's activity-alias for this icon. */
    fun component(context: Context) = ComponentName(context, "org.haprevival.android.Icon" + name.lowercase().replaceFirstChar { it.uppercase() })

    companion object {
        fun fromName(name: String?) = entries.firstOrNull { it.name == name } ?: EMBER

        /**
         * Show [icon] on the launcher: its alias on first, then every other off, without
         * killing the app. Some launchers take a moment to redraw.
         */
        fun apply(context: Context, icon: AppIcon, prefs: Prefs) {
            val pm = context.packageManager
            pm.setComponentEnabledSetting(icon.component(context), PackageManager.COMPONENT_ENABLED_STATE_ENABLED, PackageManager.DONT_KILL_APP)
            entries.filter { it != icon }.forEach {
                pm.setComponentEnabledSetting(it.component(context), PackageManager.COMPONENT_ENABLED_STATE_DISABLED, PackageManager.DONT_KILL_APP)
            }
            prefs.appIcon = icon.name
        }
    }
}
