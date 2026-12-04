"""Shared pytest setup: put `tools/` on the import path so the test modules can
`import hap_sync`, `import i18n`, etc. exactly as the tools import each other.
The research scripts in `research/tools/` (`call.py`, `api-fuzzer.py`,
`smoke_live.py`) are importable the same way.

All tests here are pure / offline — no HAP device, no network beyond a local
loopback mock. They run on any OS (the CI runner is Linux)."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
for folder in (ROOT / "research" / "tools", TOOLS):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import hap_sync  # noqa: E402  (needs tools/ on the path, just above)

#: The cover step that reads the player's catalogue, before the fixture below
#: replaces it for every test.
REAL_PLAYER_COVER_INDEX = hap_sync.player_cover_index


@pytest.fixture(autouse=True)
def _isolated_user_cache(tmp_path, monkeypatch):
    """Keep every test away from the real ~/.hap-revival.

    A harvest or a share index written there by a test would be picked up by
    the next test — and by the owner's own tools.
    """
    import hap_update

    import hap_db
    import hap_fixit
    import hap_library
    import hap_sync

    cache = tmp_path / "user-cache"
    monkeypatch.setattr(hap_library, "CACHE_DIR", cache)
    monkeypatch.setattr(hap_db, "CACHE_DIR", cache)
    # A cover check asks the player for its catalogue first; no test may reach out
    # to a real address for it. Tests of that step call REAL_PLAYER_COVER_INDEX.
    monkeypatch.setattr(hap_sync, "player_cover_index", lambda *a, **k: {})
    monkeypatch.setattr(hap_fixit, "USER_CACHE_DIR", cache)
    # No test may ask GitHub whether a newer release exists: the opt-out
    # short-circuits every check, and the cache lands in the temp folder for
    # the tests that lift the opt-out to drive the checker with a fake fetch.
    monkeypatch.setenv(hap_update.OPT_OUT_ENV, "1")
    monkeypatch.setattr(hap_update, "CACHE_PATH", cache / "update-check.json")
