package org.haprevival.android

import android.app.Application
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import org.haprevival.android.data.ArtistPhotoLoader
import org.haprevival.android.data.ArtworkLoader
import org.haprevival.android.data.CoverDownloadWorker
import org.haprevival.android.data.HapAppHooks
import org.haprevival.android.ui.theme.ThemeId
import org.haprevival.android.ui.theme.ThemeState
import org.haprevival.android.data.Discovery
import org.haprevival.android.data.LibraryRepository
import org.haprevival.android.data.PlayerSession
import org.haprevival.android.data.Prefs

/** The app's few singletons. There is one player at a time, so one session. */
class HapApp : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    lateinit var prefs: Prefs private set
    lateinit var session: PlayerSession private set
    lateinit var library: LibraryRepository private set
    lateinit var artwork: ArtworkLoader private set
    lateinit var artistPhotos: ArtistPhotoLoader private set
    lateinit var discovery: Discovery private set

    override fun onCreate() {
        super.onCreate()
        instance = this
        prefs = Prefs(this)
        session = PlayerSession(this, scope, prefs)
        artwork = ArtworkLoader(this, session, prefs)
        artistPhotos = ArtistPhotoLoader(this, session)
        library = LibraryRepository(this, scope, session)
        discovery = Discovery(this, session)
        session.library = library
        HapAppHooks.coversChanged = { ids -> artwork.invalidate(ids) }
        ThemeState.theme = ThemeId.fromName(prefs.theme)
        ThemeState.followSystem = prefs.followSystem
        CoverDownloadWorker.restore(prefs)

        ProcessLifecycleOwner.get().lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) = session.setForeground(true)
            override fun onStop(owner: LifecycleOwner) = session.setForeground(false)
        })
        session.restore()
    }

    companion object {
        lateinit var instance: HapApp private set
    }
}
