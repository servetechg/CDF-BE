"""Hard bans, asserted by a test. See §9 and §17.

`ENABLE_INSTAGRAPI` must be `False`, and no session-hijacking library may
even be importable — an app that can't accidentally import Instagrapi can't
accidentally use it.
"""

from __future__ import annotations

import importlib.util

from app.config import settings


def test_instagrapi_is_hard_disabled() -> None:
    assert settings.enable_instagrapi is False


def test_instagrapi_is_not_importable() -> None:
    assert importlib.util.find_spec("instagrapi") is None
