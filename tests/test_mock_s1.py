"""The mock as a HAP-S1 (`--model HAP-S1`).

Every expected value below is what a real HAP-S1 on 0019404R answered
(issues #11 to #13, 2026-12-01), apart from the mock's own starting values.
"""

import json
import threading
import urllib.error
import urllib.request

import pytest

import hap_client
import mock_hap

HOST = "127.0.0.1:60200"


@pytest.fixture(autouse=True)
def an_s1():
    mock_hap.STATE = mock_hap.DeviceState("HAP-S1")
    yield
    mock_hap.STATE = mock_hap.DeviceState()


def _call(service, method, params=None, version="1.0"):
    return mock_hap.dispatch(service, method, version, params or [{}], HOST)


@pytest.fixture
def device():
    server = mock_hap.make_server("127.0.0.1", 0, quiet=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address
    finally:
        server.shutdown()
        server.server_close()


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# ---------- JSON-RPC ----------


def test_volume_information_has_the_real_range():
    assert _call("audio", "getVolumeInformation", version="1.1") == {
        "minVolume": 0,
        "target": "",
        "mute": "off",
        "volume": 20,
        "step": 0,
        "maxVolume": 74,
    }


def test_set_audio_volume_sets_the_level_and_answers_zero():
    assert _call("audio", "setAudioVolume", [{"volume": "12"}]) == 0
    assert _call("audio", "getVolumeInformation")["volume"] == 12


def test_set_audio_volume_stays_within_the_range():
    _call("audio", "setAudioVolume", [{"volume": "90"}])
    assert mock_hap.STATE.volume == 74


@pytest.mark.parametrize("level", ["+1", "-1", "", "loud", "7.5"])
def test_set_audio_volume_refuses_what_a_real_s1_was_never_seen_taking(level):
    with pytest.raises(mock_hap.RpcError) as exc:
        _call("audio", "setAudioVolume", [{"volume": level}])
    assert exc.value.code == 3
    assert mock_hap.STATE.volume == 20


def test_sound_settings_are_the_s1_set():
    settings = _call("audio", "getSoundSettings", [{"target": ""}], version="1.1")
    assert [s["target"] for s in settings] == [
        "dseeHX",
        "dsee",
        "gaplessPlayback",
        "toneControlBass",
        "toneControlTreble",
        "toneControlBypass",
        "volumeNormalization",
    ]
    by_target = {s["target"]: s for s in settings}
    for tone in ("toneControlBass", "toneControlTreble"):
        assert by_target[tone]["candidate"] == [
            {"max": 10, "isAvailable": True, "step": 1, "min": -10}
        ]
    assert [c["value"] for c in by_target["toneControlBypass"]["candidate"]] == ["on", "off"]
    assert [c["value"] for c in by_target["dseeHX"]["candidate"]] == ["auto", "off"]


def test_tone_control_round_trips():
    _call(
        "audio", "setSoundSettings", [{"settings": [{"target": "toneControlBass", "value": "3"}]}]
    )
    settings = _call("audio", "getSoundSettings", [{"target": ""}])
    assert next(s for s in settings if s["target"] == "toneControlBass")["currentValue"] == "3"


def test_system_information_says_s1():
    info = _call("system", "getSystemInformation")
    assert info["model"] == "HAP-S1" and info["version"] == "0019404R"


def test_an_unknown_model_is_refused():
    with pytest.raises(ValueError):
        mock_hap.DeviceState("HAP-Z2")


# ---------- REST ----------


def test_rest_volume_level_answers_without_min_or_max(device):
    host, port = device
    base = f"http://{host}:{port}/sony/contentplayer/v100"
    assert _get(base, "/volumelevel") == (200, {"mute": "off", "volume_level": 20})


def test_rest_tone_settings(device):
    host, port = device
    base = f"http://{host}:{port}/sony/contentplayer/v100"
    mock_hap.STATE.sound["toneControlTreble"] = "-4"
    assert _get(base, "/settings/sound/tonecontroltreble") == (
        200,
        {"setting": {"name": "tonecontroltreble", "value": "-4"}},
    )
    assert _get(base, "/settings/toneControlTreble")[1]["setting"]["value"] == "-4"
    assert _get(base, "/settings/sound/dseehx")[1]["setting"] == {"name": "dseehx", "value": "auto"}


@pytest.mark.parametrize("name", ["dsdremastering", "oversampling", "nope", "TONECONTROLBASS"])
def test_rest_settings_an_s1_lacks_answer_500(device, name):
    host, port = device
    base = f"http://{host}:{port}/sony/contentplayer/v100"
    status, body = _get(base, f"/settings/sound/{name}")
    assert status == 500 and body == mock_hap.INTERNAL_ERROR


# ---------- the real client over HTTP ----------


def test_client_reads_and_sets_the_volume(device):
    host, port = device
    hap = hap_client.HAP(host, port=port)
    assert hap.system_info().model == "HAP-S1"
    assert hap.volume_information()["maxVolume"] == 74
    hap.set_volume(33)
    assert hap.volume_information()["volume"] == 33
    assert "toneControlBass" in hap.sound_settings().raw


def test_main_takes_the_model(monkeypatch):
    started = []

    class FakeServer:
        def serve_forever(self):
            started.append(mock_hap.STATE.model)

        def server_close(self):
            pass

    monkeypatch.setattr(mock_hap, "make_server", lambda *a, **k: FakeServer())
    assert mock_hap.main(["--model", "HAP-S1"]) == 0
    assert started == ["HAP-S1"]
