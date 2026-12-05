"""Locations for per-user application state."""

import os
from pathlib import Path
import sys


def state_directory() -> Path:
    """Keep frozen application state out of its temporary extraction directory."""
    if getattr(sys, "frozen", False):
        local_app_data = os.environ.get("LOCALAPPDATA")
        data_directory = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return data_directory / "GarticAutoDrawPro"
    return Path(__file__).resolve().parents[1]
