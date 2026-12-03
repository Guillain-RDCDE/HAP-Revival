#!/usr/bin/env python3
"""Record the HAPKit test fixtures from tools/mock_hap.py.

The mock's shapes are copied from real-device captures (see its docstring), and
the owner's own library never ends up in the repository this way. Re-run after
changing the mock:

    python3 apps/ios/Tools/record_fixtures.py
"""
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
sys.path.insert(0, str(REPO / "tools"))

import mock_hap  # noqa: E402

OUT = HERE.parent / "HAPKit" / "Tests" / "HAPKitTests" / "Fixtures"


def rpc(port, service, method, version, params):
    body = json.dumps({"method": method, "id": 1, "params": params, "version": version}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/sony/{service}", data=body, method="POST")
    return urllib.request.urlopen(req, timeout=10).read()


def get(port, path):
    return urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10).read()


def save(name, raw):
    (OUT / name).write_bytes(raw)
    print(f"  {name} ({len(raw)} bytes)")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for model, port in (("HAP-Z1ES", 60291), ("HAP-S1", 60292)):
        mock_hap.STATE = mock_hap.DeviceState(model)
        server = mock_hap.serve_in_thread("127.0.0.1", port)
        tag = "z1es" if model == "HAP-Z1ES" else "s1"
        print(model)
        save(f"rpc-{tag}-getSystemInformation.json", rpc(port, "system", "getSystemInformation", "1.2", []))
        save(f"rpc-{tag}-getSoundSettings.json", rpc(port, "audio", "getSoundSettings", "1.1", [{"target": ""}]))
        save(f"rpc-{tag}-getVolumeInformation.json", rpc(port, "audio", "getVolumeInformation", "1.1", []))
        if tag == "z1es":
            save("rpc-getPlayingContentInfo.json", rpc(port, "avContent", "getPlayingContentInfo", "1.2", []))
            save("rpc-getSleepTimer.json", rpc(port, "system", "getSleepTimer", "1.0", [{}]))
            save("rpc-getPowerStatus.json", rpc(port, "system", "getPowerStatus", "1.1", []))
            save("rpc-unknown-method.json", rpc(port, "avContent", "noSuchThing", "1.0", []))
            save("rest-albums.json", get(port, "/sony/contentdb/v100/audio/albums?limit=5000&offset=0"))
            save("rest-artists.json", get(port, "/sony/contentdb/v100/audio/artists?limit=5000&offset=0"))
            save("rest-album-1-tracks.json", get(port, "/sony/contentdb/v100/audio/albums/1/tracks?limit=500&offset=0"))
            save("rest-playlists.json", get(port, "/sony/contentdb/v100/audio/playlists?limit=1000&offset=0"))
            save("rest-tracks-page1.json", get(port, "/sony/contentdb/v100/audio/tracks?limit=2&offset=0"))
            save("rest-tracks-page2.json", get(port, "/sony/contentdb/v100/audio/tracks?limit=2&offset=2"))
            save("rest-genre-1.json", get(port, "/sony/contentdb/v100/audio/genres/1"))
            save("rest-unknown-track.json", get(port, "/sony/contentdb/v100/audio/tracks/999999"))
            save("notify-datagram.http", mock_hap.notify_datagram("playingtrackChanged", "playinginfo", "127.0.0.1:60200", 7))
        server.shutdown()
    # A page as the real player sends it when one tag was written in Latin-1:
    # valid UTF-8 everywhere except one bare 0xE9 (docs/16-gotchas.md §8).
    latin = (
        '{"artists": [{"artistid": 16712, "name": "Z\xe9 Roberto", "number_of_tracks": 3},'
        ' {"artistid": 2, "name": "Dvořák", "number_of_tracks": 9}],'
        ' "paging": {"offset": 0, "limit": 2, "total": 2, "next": "", "previous": ""}}'
    )
    raw = latin.replace("Z\xe9", "Z__E9__").encode("utf-8").replace(b"__E9__", b"\xe9")
    save("rest-artists-latin1.json", raw)


if __name__ == "__main__":
    main()
