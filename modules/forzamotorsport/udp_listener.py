"""UDP listener for Forza Motorsport telemetry.

Supports both Sled (232 bytes) and Dash (331 bytes) packet formats.
Always returns the *latest* packet (drains queued ones) so we never react
to stale telemetry.
"""
import logging
import socket
import struct
from typing import Optional, Tuple

log = logging.getLogger("fmds.udp")

SLED_PACKET_SIZE = 232
DASH_PACKET_SIZE = 331


def parse_sled_packet(p: bytes) -> dict:
    """Parse Forza Motorsport Sled format (232 bytes)."""
    if len(p) < SLED_PACKET_SIZE:
        raise ValueError(f"Sled packet too short: {len(p)} (expected {SLED_PACKET_SIZE})")
    f = lambda o: struct.unpack_from("<f", p, o)[0]  # noqa: E731
    i = lambda o: struct.unpack_from("<i", p, o)[0]  # noqa: E731
    I = lambda o: struct.unpack_from("<I", p, o)[0]  # noqa: E731

    return {
        "on": i(0) != 0,
        "timestamp_ms": I(4),
        "max_rpm": f(8),
        "idle_rpm": f(12),
        "rpm": f(16),
        "accel_x": f(20),
        "accel_y": f(24),
        "accel_z": f(28),
        "velocity_x": f(32),
        "velocity_y": f(36),
        "velocity_z": f(40),
        "angular_velocity_x": f(44),
        "angular_velocity_y": f(48),
        "angular_velocity_z": f(52),
        "yaw": f(56),
        "pitch": f(60),
        "roll": f(64),
        "norm_suspension_travel_fl": f(68),
        "norm_suspension_travel_fr": f(72),
        "norm_suspension_travel_rl": f(76),
        "norm_suspension_travel_rr": f(80),
        "tire_slip_ratio_fl": f(84),
        "tire_slip_ratio_fr": f(88),
        "tire_slip_ratio_rl": f(92),
        "tire_slip_ratio_rr": f(96),
        "wheel_rotation_speed_fl": f(100),
        "wheel_rotation_speed_fr": f(104),
        "wheel_rotation_speed_rl": f(108),
        "wheel_rotation_speed_rr": f(112),
        "wheel_on_rumble_strip_fl": i(116),
        "wheel_on_rumble_strip_fr": i(120),
        "wheel_on_rumble_strip_rl": i(124),
        "wheel_on_rumble_strip_rr": i(128),
        "wheel_in_puddle_fl": f(132),
        "wheel_in_puddle_fr": f(136),
        "wheel_in_puddle_rl": f(140),
        "wheel_in_puddle_rr": f(144),
        "surface_rumble_fl": f(148),
        "surface_rumble_fr": f(152),
        "surface_rumble_rl": f(156),
        "surface_rumble_rr": f(160),
        "tire_slip_angle_fl": f(164),
        "tire_slip_angle_fr": f(168),
        "tire_slip_angle_rl": f(172),
        "tire_slip_angle_rr": f(176),
        "tire_combined_slip_fl": f(180),
        "tire_combined_slip_fr": f(184),
        "tire_combined_slip_rl": f(188),
        "tire_combined_slip_rr": f(192),
        "suspension_travel_meters_fl": f(196),
        "suspension_travel_meters_fr": f(200),
        "suspension_travel_meters_rl": f(204),
        "suspension_travel_meters_rr": f(208),
        "car_ordinal": i(212),
        "car_class": i(216),
        "car_performance_index": i(220),
        "drive_train": i(224),
        "num_cylinders": i(228),
        # Dash-only fields set to defaults for Sled format
        "speed": 0.0,
        "power": 0.0,
        "torque": 0.0,
        "tire_temp_fl": 0.0,
        "tire_temp_fr": 0.0,
        "tire_temp_rl": 0.0,
        "tire_temp_rr": 0.0,
        "boost": 0.0,
        "fuel": 0.0,
        "distance_traveled": 0.0,
        "best_lap_time": 0.0,
        "last_lap_time": 0.0,
        "current_lap_time": 0.0,
        "current_race_time": 0.0,
        "lap_number": 0,
        "race_position": 0,
        "accel": 0,
        "brake": 0,
        "clutch": 0,
        "handbrake": 0,
        "gear": 0,
        "steer": 0,
        "normalized_driving_line": 0,
        "normalized_ai_brake_difference": 0,
        "tire_wear_fl": 0.0,
        "tire_wear_fr": 0.0,
        "tire_wear_rl": 0.0,
        "tire_wear_rr": 0.0,
        "track_ordinal": 0,
    }


def parse_dash_packet(p: bytes) -> dict:
    """Parse Forza Motorsport Dash format (311 bytes)."""
    if len(p) < DASH_PACKET_SIZE:
        raise ValueError(f"Dash packet too short: {len(p)} (expected {DASH_PACKET_SIZE})")
    f = lambda o: struct.unpack_from("<f", p, o)[0]  # noqa: E731
    i = lambda o: struct.unpack_from("<i", p, o)[0]  # noqa: E731
    I = lambda o: struct.unpack_from("<I", p, o)[0]  # noqa: E731
    H = lambda o: struct.unpack_from("<H", p, o)[0]  # noqa: E731
    b = lambda o: struct.unpack_from("<b", p, o)[0]  # noqa: E731

    # Parse Sled portion first (offsets 0-228)
    data = parse_sled_packet(p[:SLED_PACKET_SIZE])

    # Dash-only fields (offsets 232+)
    data.update({
        "position_x": f(232),
        "position_y": f(236),
        "position_z": f(240),
        "speed": f(244) * 3.6,  # m/s to km/h
        "power": f(248),
        "torque": f(252),
        "tire_temp_fl": f(256),
        "tire_temp_fr": f(260),
        "tire_temp_rl": f(264),
        "tire_temp_rr": f(268),
        "boost": f(272),
        "fuel": f(276),
        "distance_traveled": f(280),
        "best_lap_time": f(284),
        "last_lap_time": f(288),
        "current_lap_time": f(292),
        "current_race_time": f(296),
        "lap_number": H(300),
        "race_position": p[302],
        "accel": p[303],
        "brake": p[304],
        "clutch": p[305],
        "handbrake": p[306],
        "gear": p[307],
        "steer": b(308),
        "normalized_driving_line": b(309),
        "normalized_ai_brake_difference": b(310),
        "tire_wear_fl": f(311),
        "tire_wear_fr": f(315),
        "tire_wear_rl": f(319),
        "tire_wear_rr": f(323),
        "track_ordinal": i(327),
    })
    return data


class UDPListener:
    """UDP listener that always returns the most recent packet.

    Uses a single dual-stack IPv6 socket (V6ONLY=0) so packets sent to
    either IPv4 or IPv6 localhost are received with no user config.
    Falls back to IPv4 if IPv6 is unavailable.
    """

    def __init__(self, host: str, port: int, timeout: float = 0.5, packet_format: str = "dash"):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.packet_format = packet_format.lower()
        self.sock: Optional[socket.socket] = None
        self._warned_sizes: set[int] = set()

    def _open_dual_stack(self) -> Optional[socket.socket]:
        try:
            s = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            s.bind(("::", self.port))
            log.info("UDP listening on [::]:%d (IPv4+IPv6)", self.port)
            return s
        except OSError as e:
            log.warning("Dual-stack bind failed, falling back to IPv4: %s", e)
            return None

    def _open_ipv4(self) -> Optional[socket.socket]:
        # MARK: return None on bind failure so __enter__ can raise with context
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            except OSError as e:
                log.warning("SO_RCVBUF rejected: %s", e)
            s.bind((self.host, self.port))
            log.info("UDP listening on %s:%d (IPv4)", self.host, self.port)
            return s
        except OSError as e:
            log.warning("IPv4 bind on %s:%d failed: %s", self.host, self.port, e)
            return None

    def __enter__(self):
        self.sock = self._open_dual_stack() or self._open_ipv4()
        if self.sock is None:
            raise OSError(
                f"UDP port {self.port} could not be bound (in use, blocked, or invalid host {self.host!r})"
            )
        self.sock.settimeout(self.timeout)
        return self

    def __exit__(self, *args):
        if self.sock:
            self.sock.close()
            self.sock = None

    def recv_latest(self):
        """Block up to ``timeout`` for at least one packet, then drain the
        socket and return only the most recent one. Returns ``(pkt, addr)``
        or ``(None, None)`` on timeout. Non-Forza packets (wrong size) are
        dropped with a one-time warning per distinct size."""
        try:
            pkt, addr = self.sock.recvfrom(1500)
        except socket.timeout:
            return None, None
        except OSError as e:
            # MARK: NIC change, sleep/wake, route flap - log once and skip frame
            log.warning("UDP recvfrom error: %s", e)
            return None, None
        self.sock.setblocking(False)
        try:
            while True:
                pkt, addr = self.sock.recvfrom(1500)
        except (BlockingIOError, OSError):
            pass
        finally:
            self.sock.setblocking(True)
            self.sock.settimeout(self.timeout)

        expected_size = DASH_PACKET_SIZE if self.packet_format == "dash" else SLED_PACKET_SIZE
        if len(pkt) != expected_size:
            if len(pkt) not in self._warned_sizes:
                self._warned_sizes.add(len(pkt))
                log.warning(
                    "Unexpected %d-byte packet from %s:%d (expected %d - check Data Out Packet Format setting)",
                    len(pkt), addr[0], addr[1], expected_size,
                )
        return pkt, addr

    def parse_packet(self, pkt: bytes) -> dict:
        """Parse packet based on configured format."""
        if self.packet_format == "dash":
            return parse_dash_packet(pkt)
        return parse_sled_packet(pkt)
