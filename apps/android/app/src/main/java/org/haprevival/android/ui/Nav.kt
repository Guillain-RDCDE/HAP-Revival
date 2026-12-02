package org.haprevival.android.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateList
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.staticCompositionLocalOf
import org.haprevival.hapkit.Track

enum class Tab { HOME, SEARCH, LIBRARY, SETTINGS }

sealed interface Dest {
    data class Root(val tab: Tab) : Dest
    data class Album(val id: Long, val name: String, val artist: String = "", val coverId: String? = null) : Dest
    data class Artist(val id: Long, val name: String) : Dest
    data class Playlist(val id: Long, val name: String) : Dest
    data object Favorites : Dest
    data class Category(val kind: Kind) : Dest {
        enum class Kind { RECENTLY_ADDED, MOST_PLAYED, RECENTLY_PLAYED, LEAST_PLAYED, HI_RES }
    }
}

/** One back stack per tab, like the big streaming apps: switching tabs keeps your place. */
class Navigator {
    private val stacks = Tab.entries.associateWith { mutableStateListOf<Dest>(Dest.Root(it)) }
    var tab by mutableStateOf(Tab.HOME)
        private set
    var forward by mutableStateOf(true)
        private set

    val stack: SnapshotStateList<Dest> get() = stacks.getValue(tab)
    val current: Dest get() = stack.last()

    fun push(dest: Dest) {
        forward = true
        if (stack.last() != dest) stack.add(dest)
    }

    fun pop(): Boolean {
        if (stack.size <= 1) {
            if (tab != Tab.HOME) {
                forward = false
                tab = Tab.HOME
                return true
            }
            return false
        }
        forward = false
        stack.removeAt(stack.lastIndex)
        return true
    }

    fun select(t: Tab) {
        forward = true
        if (t == tab) {
            while (stack.size > 1) stack.removeAt(stack.lastIndex)
        } else {
            tab = t
        }
    }
}

/** What any screen may ask of the app shell. */
interface AppActions {
    fun open(dest: Dest)
    fun back()
    fun play(track: Track)

    /** Play [tracks] as the queue, from [start]: an album or a playlist. */
    fun playList(tracks: List<Track>, start: Track)
    fun trackMenu(track: Track)
    fun addToPlaylist(trackIds: List<Long>, title: String)
    fun expandPlayer()
}

val LocalActions = staticCompositionLocalOf<AppActions> { error("no AppActions") }
