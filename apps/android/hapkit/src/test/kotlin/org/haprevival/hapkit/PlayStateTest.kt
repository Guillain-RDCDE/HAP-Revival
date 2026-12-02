package org.haprevival.hapkit

import kotlinx.coroutines.runBlocking
import org.haprevival.hapkit.FakeTransport.Companion.fixture
import kotlin.test.Test
import kotlin.test.assertEquals

class PlayStateTest {
    private fun np(pos: Double, state: PlaybackState = PlaybackState.PLAYING, dur: Double = 300.0) =
        NowPlaying(state, state.name, title = "T", uri = "audio:track?id=5", positionSec = pos, durationSec = dur)

    @Test
    fun `a position that moves is playing`() {
        val prev = PlayState.Reading(np(10.0), 0)
        assertEquals(PlaybackState.PLAYING, PlayState.real(np(15.0), prev, "active", 5_000).state)
    }

    @Test
    fun `a frozen position over four seconds is not playing`() {
        val prev = PlayState.Reading(np(10.0), 0)
        assertEquals(PlaybackState.PLAYING, PlayState.real(np(10.0), prev, "active", 3_000).state, "too soon to tell")
        assertEquals(PlaybackState.STOPPED, PlayState.real(np(10.0), prev, "active", 4_500).state)
        // The older reading is kept while the position stands still.
        assertEquals(prev, PlayState.keep(prev, np(10.0), 4_500))
        assertEquals(4_500, PlayState.keep(prev, np(11.0), 4_500).atMillis)
    }

    @Test
    fun `the end of the track or standby is not playing`() {
        assertEquals(PlaybackState.STOPPED, PlayState.real(np(299.8), null, "active", 0).state)
        assertEquals(PlaybackState.STOPPED, PlayState.real(np(20.0), null, "standby", 0).state)
        assertEquals(PlaybackState.PAUSED, PlayState.real(np(20.0, PlaybackState.PAUSED), null, "standby", 0).state)
    }

    @Test
    fun `volume calls are exactly Sony's`() = runBlocking {
        val t = FakeTransport().onRpc("setAudioVolume", """{"result":[],"id":1}""").onRpc("setAudioMute", """{"result":[],"id":1}""")
            .onRpc("getVolumeInformation", fixture("volume_s1.json"))
        val hap = Hap(HapEndpoint("192.168.1.28"), t)
        hap.client.stepVolume(up = true)
        hap.client.stepVolume(up = false)
        hap.client.muteToggle()
        hap.client.setVolume(21)
        val bodies = t.requests.map { it.bodyText }
        assertEquals("""{"method":"setAudioVolume","id":1,"params":[{"target":"","volume":"+1"}],"version":"1.0"}""", bodies[0])
        assertEquals("""{"method":"setAudioVolume","id":1,"params":[{"target":"","volume":"-1"}],"version":"1.0"}""", bodies[1])
        assertEquals("""{"method":"setAudioMute","id":1,"params":[{"mute":"toggle"}],"version":"1.1"}""", bodies[2])
        assertEquals("""{"method":"setAudioVolume","id":1,"params":[{"target":"","volume":"21"}],"version":"1.0"}""", bodies[3])
        val v = hap.client.volume()
        assertEquals(true, v.isAdjustable)
        assertEquals(21, v.stepped(up = true))
        assertEquals(74, v.copy(volume = 74).stepped(up = true))
        assertEquals(0, v.copy(volume = 0).stepped(up = false))
    }
}
