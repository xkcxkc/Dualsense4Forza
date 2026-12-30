"""Forza Motorsport DualSense building blocks — DualSense HID, UDP listener, settings."""
import logging
import os

from . import dualsense, forzamotorsport, loop

# MARK: Console logging setup
def setup_logging(debug: bool = False) -> None:
    if os.name == "nt":
        os.system("")  # enable ANSI escapes on Windows CMD

    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="\033[92m%(asctime)s %(message)s\033[0m",
        force=True,
    )
