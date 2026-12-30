"""Forza Motorsport backend: UDP telemetry listener + game-aware trigger logic."""
from .udp_listener import UDPListener, parse_sled_packet, parse_dash_packet, SLED_PACKET_SIZE, DASH_PACKET_SIZE
from .effects import Controller, TriggerAnimations
from .process_watch import ProcessWatcher


def create_controller(settings):
    """Return a Controller based on settings."""
    return Controller(settings)


__all__ = ["UDPListener", "parse_sled_packet", "parse_dash_packet",
           "SLED_PACKET_SIZE", "DASH_PACKET_SIZE", "Controller",
           "TriggerAnimations", "ProcessWatcher", "create_controller"]
