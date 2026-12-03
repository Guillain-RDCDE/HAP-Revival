# hapkit test fixtures

Two kinds, both kept honest to the real contract (docs/16-gotchas.md, "the green-tests problem"):

- `*_mock.json`, `*_s1.json`: recorded from `tools/mock_hap.py` (and `--model HAP-S1`), whose shapes
  are themselves copied from real players.
- The others: recorded from a real HAP-Z1ES on firmware 0019404R (2026-12-02), read-only calls only.
  Titles, names and identifiers from the owner's library were replaced by invented ones; the
  shapes, types and quirks (a bare `PAUSED`, numbers sent as strings, tracks listed out of order,
  the four automatic playlists) are untouched.
