"""webui's /api/state: what is re-read from the player on each refresh, and what is not.

A fake player counts its calls; the clock is moved by hand. No network.
"""

import threading
import time

import pytest

import webui
from hap_client import HAPError


class FakeHap:
    ip, port = "10.0.0.9", 60200

    def __init__(self, max_volume=-1, slow=0.0):
        self.calls: dict[str, int] = {}
        self.max_volume = max_volume
        self.slow = slow
        self.fail: set[str] = set()
        self.lock = threading.Lock()

    def _count(self, name):
        with self.lock:
            self.calls[name] = self.calls.get(name, 0) + 1
        if self.slow:
            time.sleep(self.slow)
        if name in self.fail:
            raise HAPError(f"{name} failed")

    def now_playing(self):
        self._count("now_playing")

        class NP:
            state, title, artist, album, uri, storage_uri = "PLAYING", "T", "A", "B", "", ""
            position_sec = duration_sec = progress = 0.0
            codec, sample_rate_hz, bit_depth, cover_art_url = "flac", 44100, 16, ""
            background_color_rgba = None
            favorite_type = album_uri = ""
            list_index = list_count = 0

        return NP()

    def system_info(self):
        self._count("system")

        class Info:
            model, version = "HAP-Z1ES", "0019404R"

        return Info()

    def power_status(self):
        self._count("power")
        return "active"

    def sound_settings(self):
        self._count("sound")

        class Snd:
            dsee = dsd_remastering = gapless_playback = volume_normalization = "off"
            oversampling = "precision"

        return Snd()

    def sleep_timer(self):
        self._count("sleep")

        class Tm:
            status, remain_sec, sleep_sec, candidate_sec = "off", 0, 0, [1800]

        return Tm()

    def volume_information(self):
        self._count("volume")
        return {"volume": 10 if self.max_volume > 0 else -1, "maxVolume": self.max_volume}


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(webui.time, "monotonic", lambda: now[0])
    return now


def test_the_answer_keeps_its_shape():
    state = webui.build_state(FakeHap())
    assert state["system"] == {"model": "HAP-Z1ES", "version": "0019404R", "power": "active"}
    assert set(state) == {"now_playing", "system", "sound", "sleep_timer", "volume"}


def test_only_what_changes_on_its_own_is_read_again(clock):
    hap, cache = FakeHap(), webui.StateCache()
    cache.build(hap)
    cache.build(hap)
    assert hap.calls == {
        "now_playing": 2,
        "power": 2,
        "system": 1,
        "sound": 1,
        "sleep": 1,
        "volume": 1,
    }
    clock[0] += 31
    cache.build(hap)
    assert hap.calls["sound"] == 2 and hap.calls["sleep"] == 2, "past their TTL"
    assert hap.calls["system"] == 1 and hap.calls["volume"] == 1, "a Z1ES has no volume stage"


def test_a_player_with_a_volume_stage_is_asked_each_time(clock):
    hap, cache = FakeHap(max_volume=74), webui.StateCache()
    cache.build(hap)
    cache.build(hap)
    assert hap.calls["volume"] == 2


def test_failures_are_not_cached_and_do_not_hide_the_rest(clock):
    hap, cache = FakeHap(), webui.StateCache()
    hap.fail = {"sound", "now_playing", "power"}
    state = cache.build(hap)
    assert "error" in state["sound"] and state["now_playing"]["state"] == "STOPPED"
    assert "error" in state["system"] and "power" not in state["system"]
    hap.fail = set()
    assert cache.build(hap)["sound"]["oversampling"] == "precision"
    assert hap.calls["sound"] == 2


def test_invalidate_and_another_player(clock):
    hap, cache = FakeHap(), webui.StateCache()
    cache.build(hap)
    cache.invalidate("sound")
    cache.build(hap)
    assert hap.calls["sound"] == 2 and hap.calls["sleep"] == 1
    cache.invalidate()
    cache.build(hap)
    assert hap.calls["sleep"] == 2 and hap.calls["system"] == 2
    other = FakeHap()
    other.ip = "10.0.0.10"
    cache.build(other)
    assert other.calls["system"] == 1, "nothing carried over from another player"


def test_sections_are_read_side_by_side():
    hap = FakeHap(slow=0.15)
    started = time.monotonic()
    webui.build_state(hap)
    assert time.monotonic() - started < 0.15 * 3, "six calls of 150 ms, not one after another"


def test_actions_name_what_they_change():
    assert webui.ACTION_INVALIDATES["/api/set-sound"] == ("sound",)
    assert set(webui.ACTION_INVALIDATES) <= set(webui.SIMPLE_ACTIONS)
    cache = webui.StateCache()
    webui.HAPHandler.state_cache, saved = cache, webui.HAPHandler.state_cache
    try:
        cache._items["sound"] = (0.0, {})
        webui._forget_settings(None)
        assert "sound" not in cache._items
    finally:
        webui.HAPHandler.state_cache = saved
