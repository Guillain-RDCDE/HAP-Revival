package org.haprevival.hapkit

import kotlinx.coroutines.runBlocking
import org.junit.Assume.assumeTrue
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * Against a real player, READ-ONLY: status and browsing, never playback, settings or
 * playlists. Runs only with `HAP_LIVE_IP=<player ip>[:port] ./gradlew :hapkit:test`.
 *
 * It asserts values come back populated, not merely that nothing threw — the failure
 * the unit tests cannot see (docs/16-gotchas.md, "the green-tests problem").
 */
class LiveReadOnlyTest {
    private fun hap(): Hap {
        val ip = System.getenv("HAP_LIVE_IP").orEmpty()
        assumeTrue("set HAP_LIVE_IP to run against a real player", ip.isNotBlank())
        val port = ip.substringAfterLast(':', "").toIntOrNull()
        return if (port != null && ip.count { it == ':' } == 1) {
            Hap(HapEndpoint(ip.substringBefore(':'), port))
        } else {
            Hap(HapEndpoint(ip))
        }
    }

    @Test
    fun `status reads come back populated`() = runBlocking {
        val hap = hap()
        val info = hap.identify()
        assertTrue(Hap.looksLikeHap(info), "model ${info.model}")
        assertTrue(info.version.isNotBlank())
        assertTrue(hap.client.powerStatus().isNotBlank())
        val np = hap.client.nowPlaying()
        assertTrue(np.rawState.isNotBlank())
        if (np.hasMedia) assertTrue(np.title.isNotBlank() && np.durationSec > 0)
        val sound = hap.client.soundSettings()
        assertTrue(sound.isNotEmpty() && sound.all { it.value.isNotBlank() })
        hap.client.volume()
        assertTrue(hap.client.sleepTimer().candidatesSec.isNotEmpty())
    }

    @Test
    fun `scoped library reads come back populated`() = runBlocking {
        val hap = hap()
        val newly = hap.library.playlist(Playlist.NEWLY_ADDED, Priority.BROWSE)
        assertTrue(newly != null && newly.automatic)
        val recent = hap.library.playlistTracks(Playlist.NEWLY_ADDED, 0, 5).items
        assertTrue(recent.isNotEmpty() && recent.all { it.id > 0 && it.name.isNotBlank() })
        val first = recent.first()
        val album = hap.library.albumTracks(first.albumId).items
        assertTrue(album.any { it.id == first.id })
        val favs = hap.library.favorites(0, 3).items
        assertTrue(favs.all { it.isFavorite })
    }
}
