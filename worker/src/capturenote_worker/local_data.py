from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_data_path


def local_data_root() -> Path:
    override = os.environ.get("CAPTURENOTE_TEST_DATA_DIR")
    if override:
        return Path(override).resolve()
    return user_data_path("CaptureNote", appauthor=False)
