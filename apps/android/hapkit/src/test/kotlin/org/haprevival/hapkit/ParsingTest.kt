package org.haprevival.hapkit

import kotlinx.coroutines.test.runTest
import org.haprevival.hapkit.FakeTransport.Companion.fixture
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ParsingTest {
    private val endpoint = HapEndpoint("192.168.1.28")

    private fun client(t: FakeTransport) = HapClient(endpoint, t, HapGate())

    @Test
    fun `now playing from a real Z1ES reads a bare PAUSED and string numbers`() = runTest {
        val np = client(FakeTransport().onRpc("getPlayingContentInfo", fixture("now_playing_z1es_paused.json"))).nowPlaying()
        assertEquals(PlaybackState.PAUSED, np.state)
        assertEquals("PAUSED", np.rawState)
        assertEquals("La première aube", np.title)
        assertEquals("Ensemble Égal", np.artist)
        assertEquals(213745L, np.trackId)
        assertTrue(np.isLibraryTrack)
        assertEquals(671.0, np.durationSec)
        assertEquals("usb1", np.source)
        assertEquals(6, np.listCount)
        val f = assertNotNull(np.format)
        assertEquals(44100L, f.sampleRateHz)
        assertEquals(16, f.bitDepth)
        assertEquals("FLAC 16/44.1", f.label)
        assertEquals(0xFFBAAD8A.toInt(), np.backgroundArgb)
    }

    @Test
    fun `now playing from the mock reads PAUSED_PLAYBACK and DSD`() {
        assertEquals(PlaybackState.PAUSED, PlaybackState.parse("PAUSED_PLAYBACK"))
        assertEquals(PlaybackState.NO_MEDIA, PlaybackState.parse("NO_MEDIA_PRESENT"))
        val np = NowPlaying.from(parseJson(fixture("now_playing_mock.json")).asObject()!!["result"]!!.let { (it as kotlinx.serialization.json.JsonArray)[0].asObject()!! })
        assertTrue(np.title.isNotEmpty())
        assertNotNull(np.coverArtUrl)
    }

    @Test
    fun `a streaming source has no track id and no format`() {
        val np = NowPlaying.from(jsonOf("state" to "PLAYING", "title" to "Black Sands", "uri" to "spotify:track", "storageUri" to "storage:spotify"))
        assertNull(np.trackId)
        assertFalse(np.isLibraryTrack)
        assertNull(np.format)
        assertEquals("spotify", np.source)
    }

    @Test
    fun `Z1ES sound settings are the five toggles with their choices`() = runTest {
        val s = client(FakeTransport().onRpc("getSoundSettings", fixture("sound_settings_z1es.json"))).soundSettings()
        assertEquals(listOf("dsee", "dsdRemastering", "gaplessPlayback", "volumeNormalization", "oversampling"), s.map { it.target })
        val over = s.first { it.target == "oversampling" }
        assertEquals("precision", over.value)
        assertEquals(listOf("precision", "normal"), over.choices)
        assertFalse(over.isRange)
    }

    @Test
    fun `S1 sound settings carry dseeHX and tone ranges`() = runTest {
        val s = client(FakeTransport().onRpc("getSoundSettings", fixture("sound_settings_s1.json"))).soundSettings()
        assertTrue(s.any { it.target == "dseeHX" })
        val bass = s.first { it.target == "toneControlBass" }
        assertTrue(bass.isRange)
        assertEquals(-10..10, bass.range)
        assertEquals("0", bass.value)
    }

    @Test
    fun `volume tells an amplifier from none`() = runTest {
        val z = client(FakeTransport().onRpc("getVolumeInformation", fixture("volume_z1es.json"))).volume()
        assertFalse(z.hasAmp)
        val s1 = client(FakeTransport().onRpc("getVolumeInformation", fixture("volume_s1.json"))).volume()
        assertTrue(s1.hasAmp)
        assertEquals(74, s1.max)
    }

    @Test
    fun `sleep timer and system info`() = runTest {
        val t = FakeTransport()
            .onRpc("getSleepTimer", fixture("sleep_timer.json"))
            .onRpc("getSystemInformation", fixture("system_info_z1es.json"))
        val c = client(t)
        val timer = c.sleepTimer()
        assertFalse(timer.on)
        assertEquals(listOf(600, 1200, 1800, 2400, 3000, 3600, 5400, 7200), timer.candidatesSec)
        val info = c.systemInfo()
        assertEquals("HAP-Z1ES", info.model)
        assertTrue(Hap.looksLikeHap(info))
    }

    @Test
    fun `an rpc error tuple becomes a method exception`() = runTest {
        val c = client(FakeTransport().onRpc("getPlayingContentInfo", """{"id":1,"error":[14,"Unsupported Version"]}"""))
        val e = runCatching { c.nowPlaying() }.exceptionOrNull()
        assertTrue(e is HapMethodException)
        assertEquals(14, e.code)
        assertEquals("Unsupported Version", e.reason)
    }

    @Test
    fun `a non JSON answer is a transport error`() = runTest {
        val c = client(FakeTransport().on({ true }) { HttpResult(417, "Expectation Failed".toByteArray()) })
        assertTrue(runCatching { c.powerStatus() }.exceptionOrNull() is HapTransportException)
    }

    @Test
    fun `the json-rpc envelope matches the python client`() = runTest {
        val t = FakeTransport().onRpc("setPlayContent", """{"result":[],"id":1}""")
        client(t).seek(45.0)
        val r = t.requests.single()
        assertEquals("http://192.168.1.28:60200/sony/avContent", r.url)
        assertEquals("""{"method":"setPlayContent","id":1,"params":[{"positionSec":45.01}],"version":"1.1"}""", r.bodyText)
        assertEquals(HapClient.DEFAULT_CLIENT_ID, r.headers["x-hap-device-id"])
        assertNull(r.headers["Expect"])
    }

    @Test
    fun `codec labels`() {
        assertEquals("FLAC 24/96", AudioFormat("flac", 96000, 24).label)
        assertEquals("FLAC 16/44.1", AudioFormat("flac", 44100, 16).label)
        assertEquals("DSD64", AudioFormat("dsd", 2_822_400, 1).label)
        assertEquals("DSD128", AudioFormat("dsf", 5_644_800, 1).label)
        assertEquals("MP3 320", AudioFormat("mp3", 44100, 16, 320_000).label)
        assertEquals("FLAC · 24-bit / 96 kHz", AudioFormat("flac", 96000, 24).longLabel)
        assertEquals("DSD64 · 2.8 MHz", AudioFormat("dsd", 2_822_400, 1).longLabel)
        // The library gives DSD the rate / 32 at 32 bits (seen on a HAP-S1, 0019404R).
        assertEquals("DSD64", AudioFormat("dsf", 88_200, 32).label)
        assertEquals("DSD128", AudioFormat("dsdiff", 176_400, 32).label)
        assertEquals("DSD64 · 2.8 MHz", AudioFormat("dsdiff", 88_200, 32).longLabel)
        assertTrue(AudioFormat("dsf", 88_200, 32).isDsd)
        assertEquals("dsf", LibraryReader.CODECS[145])
        assertEquals("dsdiff", LibraryReader.CODECS[146])
        assertTrue(AudioFormat("flac", 96000, 24).isHiRes)
        assertFalse(AudioFormat("flac", 44100, 16).isHiRes)
        assertTrue(AudioFormat("dsd", 2_822_400, 1).isHiRes)
        assertFalse(AudioFormat("mp3", 44100, 16, 320_000).isLossless)
    }

    @Test
    fun `mixed encodings keep every name`() {
        // "Zé Roberto" with a bare Latin-1 0xE9, inside otherwise valid UTF-8 (gotcha 8).
        val bytes = "{\"name\": \"Z".toByteArray() + byteArrayOf(0xE9.toByte()) + " Roberto\", \"b\": \"Dvořák\"}".toByteArray(Charsets.UTF_8)
        val text = HapText.decode(bytes)
        assertEquals("{\"name\": \"Zé Roberto\", \"b\": \"Dvořák\"}", text)
        assertEquals("Zé Roberto", parseJson(text).asObject()!!.str("name"))
        assertEquals("plain", HapText.decode("plain".toByteArray()))
    }

    @Test
    fun `folding finds accents`() {
        assertEquals("dvorak", HapText.fold("Dvořák"))
        assertTrue(HapText.fold("Beyoncé Knowles").contains(HapText.fold("BEYONCE")))
    }

    @Test
    fun `endpoint urls and cover rewriting`() {
        val e = HapEndpoint("10.0.2.2")
        assertEquals("http://10.0.2.2:60200/sony/system", e.rpcUrl("system"))
        assertEquals("A0003BDE", HapEndpoint.coverIdOf("http://192.168.1.28:60200/sony/contentdb/v100/audio/albums/images/cover_art/A0003BDE"))
        assertEquals(
            "http://10.0.2.2:60200/sony/avContent/storage/cover_art/A0003BDE",
            e.normalizeArtUrl("http://192.168.1.28:60200/sony/contentdb/v100/audio/albums/images/cover_art/A0003BDE"),
        )
        assertNull(e.normalizeArtUrl(""))
        assertEquals("http://[fe80::1]:60200", HapEndpoint("fe80::1").base)
    }

    @Test
    fun `only local addresses count as local`() {
        listOf("192.168.1.28", "10.0.2.2", "172.16.4.1", "127.0.0.1", "169.254.1.2", "fe80::1", "fd00::5", "hap.local", "localhost", "hap")
            .forEach { assertTrue(HapEndpoint.isLocalHost(it), it) }
        listOf("8.8.8.8", "example.com", "172.32.0.1", "2001:db8::1", "")
            .forEach { assertFalse(HapEndpoint.isLocalHost(it), it) }
    }

    @Test
    fun `playlist uris`() {
        assertEquals("database:list?id=3&originalVersion=7", listUri(3, 7))
        assertEquals(1L to 0, parseListUri("database:list?id=1&originalVersion=0"))
        assertEquals(12L to 46, parseListUri("database:list?id=12&originalVersion=46"))
        assertTrue(runCatching { parseListUri("audio:playinglist?id=") }.isFailure)
    }

    @Test
    fun `ssdp answers from a HAP are recognised and others ignored`() {
        val hap = "HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\nLOCATION: http://192.168.1.28:60100/hap.xml\r\n" +
            "SERVER: Linux/3.0 UPnP/1.0 Sony-HAP/1.0\r\nST: upnp:rootdevice\r\nUSN: uuid:00000000-0000-1010-8000-00005e005301::upnp:rootdevice\r\n\r\n"
        val hit = assertNotNull(Ssdp.parse(hap, "192.168.1.28"))
        assertEquals("192.168.1.28", hit.host)
        assertTrue(hit.server.contains("Sony-HAP"))
        assertNull(Ssdp.parse("HTTP/1.1 200 OK\r\nSERVER: Linux UPnP/1.0 Sonos/70\r\nLOCATION: http://192.168.1.9:1400/x.xml\r\n\r\n", "192.168.1.9"))
        val msg = Ssdp.searchMessage().toString(Charsets.US_ASCII)
        assertTrue(msg.startsWith("M-SEARCH * HTTP/1.1\r\n"))
        assertTrue(msg.contains("MAN: \"ssdp:discover\""))
    }
}
