"""Forza Motorsport (2023) Sled/Dash binary packet parser and 90-column CSV schema.

Note:
- `WheelOnRumbleStrip*` (offsets 116..128) are signed 32-bit integers (`<i`, 0 or 1) in FM2023,
  NOT float32 (`<f`).
- `speed_ms` stores raw meters/second (as emitted by UDP and expected by
  `telemetry_analyzer.py`, which multiplies CSV `Speed` by 3.6).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

SLED_PACKET_SIZE = 232
DASH_PACKET_SIZE = 331

# Precompiled little-endian structs for 60Hz+ zero-allocation parsing.
_SLED_STRUCT = struct.Struct("<iI27f4i20f5i")
_DASH_EXT_STRUCT = struct.Struct("<17fH6B3b4fi")
assert _SLED_STRUCT.size == SLED_PACKET_SIZE
assert _SLED_STRUCT.size + _DASH_EXT_STRUCT.size == DASH_PACKET_SIZE

CSV_COLUMNS: tuple[str, ...] = (
    "IsRaceOn",
    "TimestampMS",
    "CurrentRaceTime",
    "CurrentLap",
    "LapNumber",
    "BestLap",
    "LastLap",
    "RacePosition",
    "TrackOrdinal",
    "PositionX",
    "PositionY",
    "PositionZ",
    "DistanceTraveled",
    "CarOrdinal",
    "CarClass",
    "CarPerformanceIndex",
    "DrivetrainType",
    "NumCylinders",
    "Speed",
    "Power",
    "Torque",
    "Boost",
    "Fuel",
    "EngineMaxRpm",
    "EngineIdleRpm",
    "CurrentEngineRpm",
    "Gear",
    "Steer",
    "Accel",
    "Brake",
    "Clutch",
    "HandBrake",
    "AccelerationX",
    "AccelerationY",
    "AccelerationZ",
    "VelocityX",
    "VelocityY",
    "VelocityZ",
    "AngularVelocityX",
    "AngularVelocityY",
    "AngularVelocityZ",
    "Yaw",
    "Pitch",
    "Roll",
    "NormalizedSuspensionTravelFrontLeft",
    "NormalizedSuspensionTravelFrontRight",
    "NormalizedSuspensionTravelRearLeft",
    "NormalizedSuspensionTravelRearRight",
    "SuspensionTravelMetersFrontLeft",
    "SuspensionTravelMetersFrontRight",
    "SuspensionTravelMetersRearLeft",
    "SuspensionTravelMetersRearRight",
    "TireWearFrontLeft",
    "TireWearFrontRight",
    "TireWearRearLeft",
    "TireWearRearRight",
    "TireTempFrontLeft",
    "TireTempFrontRight",
    "TireTempRearLeft",
    "TireTempRearRight",
    "TireCombinedSlipFrontLeft",
    "TireCombinedSlipFrontRight",
    "TireCombinedSlipRearLeft",
    "TireCombinedSlipRearRight",
    "TireSlipRatioFrontLeft",
    "TireSlipRatioFrontRight",
    "TireSlipRatioRearLeft",
    "TireSlipRatioRearRight",
    "TireSlipAngleFrontLeft",
    "TireSlipAngleFrontRight",
    "TireSlipAngleRearLeft",
    "TireSlipAngleRearRight",
    "WheelRotationSpeedFrontLeft",
    "WheelRotationSpeedFrontRight",
    "WheelRotationSpeedRearLeft",
    "WheelRotationSpeedRearRight",
    "WheelOnRumbleStripFrontLeft",
    "WheelOnRumbleStripFrontRight",
    "WheelOnRumbleStripRearLeft",
    "WheelOnRumbleStripRearRight",
    "WheelInPuddleDepthFrontLeft",
    "WheelInPuddleDepthFrontRight",
    "WheelInPuddleDepthRearLeft",
    "WheelInPuddleDepthRearRight",
    "SurfaceRumbleFrontLeft",
    "SurfaceRumbleFrontRight",
    "SurfaceRumbleRearLeft",
    "SurfaceRumbleRearRight",
    "NormalizedDrivingLine",
    "NormalizedAIBrakeDifference",
)
assert len(CSV_COLUMNS) == 90


@dataclass(slots=True)
class TelemetryFrame:
    # Sled fields
    is_race_on: bool = False
    timestamp_ms: int = 0
    max_rpm: float = 0.0
    idle_rpm: float = 0.0
    rpm: float = 0.0
    accel_x: float = 0.0
    accel_y: float = 0.0
    accel_z: float = 0.0
    velocity_x: float = 0.0
    velocity_y: float = 0.0
    velocity_z: float = 0.0
    angular_velocity_x: float = 0.0
    angular_velocity_y: float = 0.0
    angular_velocity_z: float = 0.0
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    norm_suspension_travel_fl: float = 0.0
    norm_suspension_travel_fr: float = 0.0
    norm_suspension_travel_rl: float = 0.0
    norm_suspension_travel_rr: float = 0.0
    tire_slip_ratio_fl: float = 0.0
    tire_slip_ratio_fr: float = 0.0
    tire_slip_ratio_rl: float = 0.0
    tire_slip_ratio_rr: float = 0.0
    wheel_rotation_speed_fl: float = 0.0
    wheel_rotation_speed_fr: float = 0.0
    wheel_rotation_speed_rl: float = 0.0
    wheel_rotation_speed_rr: float = 0.0
    wheel_on_rumble_strip_fl: float = 0.0
    wheel_on_rumble_strip_fr: float = 0.0
    wheel_on_rumble_strip_rl: float = 0.0
    wheel_on_rumble_strip_rr: float = 0.0
    wheel_in_puddle_fl: float = 0.0
    wheel_in_puddle_fr: float = 0.0
    wheel_in_puddle_rl: float = 0.0
    wheel_in_puddle_rr: float = 0.0
    surface_rumble_fl: float = 0.0
    surface_rumble_fr: float = 0.0
    surface_rumble_rl: float = 0.0
    surface_rumble_rr: float = 0.0
    tire_slip_angle_fl: float = 0.0
    tire_slip_angle_fr: float = 0.0
    tire_slip_angle_rl: float = 0.0
    tire_slip_angle_rr: float = 0.0
    tire_combined_slip_fl: float = 0.0
    tire_combined_slip_fr: float = 0.0
    tire_combined_slip_rl: float = 0.0
    tire_combined_slip_rr: float = 0.0
    suspension_travel_meters_fl: float = 0.0
    suspension_travel_meters_fr: float = 0.0
    suspension_travel_meters_rl: float = 0.0
    suspension_travel_meters_rr: float = 0.0
    car_ordinal: int = 0
    car_class: int = 0
    car_performance_index: int = 0
    drive_train: int = 0
    num_cylinders: int = 0

    # Dash fields (raw speed in m/s)
    position_x: float = 0.0
    position_y: float = 0.0
    position_z: float = 0.0
    speed_ms: float = 0.0
    power: float = 0.0
    torque: float = 0.0
    tire_temp_fl: float = 0.0
    tire_temp_fr: float = 0.0
    tire_temp_rl: float = 0.0
    tire_temp_rr: float = 0.0
    boost: float = 0.0
    fuel: float = 0.0
    distance_traveled: float = 0.0
    best_lap_time: float = 0.0
    last_lap_time: float = 0.0
    current_lap_time: float = 0.0
    current_race_time: float = 0.0
    lap_number: int = 0
    race_position: int = 0
    accel: int = 0
    brake: int = 0
    clutch: int = 0
    handbrake: int = 0
    gear: int = 0
    steer: int = 0
    normalized_driving_line: int = 0
    normalized_ai_brake_difference: int = 0
    tire_wear_fl: float = 0.0
    tire_wear_fr: float = 0.0
    tire_wear_rl: float = 0.0
    tire_wear_rr: float = 0.0
    track_ordinal: int = 0

    @property
    def speed_kmh(self) -> float:
        return self.speed_ms * 3.6


def parse_sled_packet(p: bytes) -> TelemetryFrame:
    """Parse a Forza Motorsport Sled packet (232 bytes)."""
    if len(p) < SLED_PACKET_SIZE:
        raise ValueError(f"Sled packet too short: {len(p)} (expected {SLED_PACKET_SIZE})")
    v = _SLED_STRUCT.unpack_from(p, 0)
    return TelemetryFrame(
        is_race_on=v[0] != 0,
        timestamp_ms=v[1],
        max_rpm=v[2],
        idle_rpm=v[3],
        rpm=v[4],
        accel_x=v[5],
        accel_y=v[6],
        accel_z=v[7],
        velocity_x=v[8],
        velocity_y=v[9],
        velocity_z=v[10],
        angular_velocity_x=v[11],
        angular_velocity_y=v[12],
        angular_velocity_z=v[13],
        yaw=v[14],
        pitch=v[15],
        roll=v[16],
        norm_suspension_travel_fl=v[17],
        norm_suspension_travel_fr=v[18],
        norm_suspension_travel_rl=v[19],
        norm_suspension_travel_rr=v[20],
        tire_slip_ratio_fl=v[21],
        tire_slip_ratio_fr=v[22],
        tire_slip_ratio_rl=v[23],
        tire_slip_ratio_rr=v[24],
        wheel_rotation_speed_fl=v[25],
        wheel_rotation_speed_fr=v[26],
        wheel_rotation_speed_rl=v[27],
        wheel_rotation_speed_rr=v[28],
        wheel_on_rumble_strip_fl=float(v[29]),
        wheel_on_rumble_strip_fr=float(v[30]),
        wheel_on_rumble_strip_rl=float(v[31]),
        wheel_on_rumble_strip_rr=float(v[32]),
        wheel_in_puddle_fl=v[33],
        wheel_in_puddle_fr=v[34],
        wheel_in_puddle_rl=v[35],
        wheel_in_puddle_rr=v[36],
        surface_rumble_fl=v[37],
        surface_rumble_fr=v[38],
        surface_rumble_rl=v[39],
        surface_rumble_rr=v[40],
        tire_slip_angle_fl=v[41],
        tire_slip_angle_fr=v[42],
        tire_slip_angle_rl=v[43],
        tire_slip_angle_rr=v[44],
        tire_combined_slip_fl=v[45],
        tire_combined_slip_fr=v[46],
        tire_combined_slip_rl=v[47],
        tire_combined_slip_rr=v[48],
        suspension_travel_meters_fl=v[49],
        suspension_travel_meters_fr=v[50],
        suspension_travel_meters_rl=v[51],
        suspension_travel_meters_rr=v[52],
        car_ordinal=v[53],
        car_class=v[54],
        car_performance_index=v[55],
        drive_train=v[56],
        num_cylinders=v[57],
    )


def parse_dash_packet(p: bytes) -> TelemetryFrame:
    """Parse a Forza Motorsport Dash packet (331 bytes)."""
    if len(p) < DASH_PACKET_SIZE:
        raise ValueError(f"Dash packet too short: {len(p)} (expected {DASH_PACKET_SIZE})")
    frame = parse_sled_packet(p)
    d = _DASH_EXT_STRUCT.unpack_from(p, SLED_PACKET_SIZE)
    frame.position_x = d[0]
    frame.position_y = d[1]
    frame.position_z = d[2]
    frame.speed_ms = d[3]
    frame.power = d[4]
    frame.torque = d[5]
    frame.tire_temp_fl = d[6]
    frame.tire_temp_fr = d[7]
    frame.tire_temp_rl = d[8]
    frame.tire_temp_rr = d[9]
    frame.boost = d[10]
    frame.fuel = d[11]
    frame.distance_traveled = d[12]
    frame.best_lap_time = d[13]
    frame.last_lap_time = d[14]
    frame.current_lap_time = d[15]
    frame.current_race_time = d[16]
    frame.lap_number = d[17]
    frame.race_position = d[18]
    frame.accel = d[19]
    frame.brake = d[20]
    frame.clutch = d[21]
    frame.handbrake = d[22]
    frame.gear = d[23]
    frame.steer = d[24]
    frame.normalized_driving_line = d[25]
    frame.normalized_ai_brake_difference = d[26]
    frame.tire_wear_fl = d[27]
    frame.tire_wear_fr = d[28]
    frame.tire_wear_rl = d[29]
    frame.tire_wear_rr = d[30]
    frame.track_ordinal = d[31]
    return frame


def pack_dash_packet(frame: TelemetryFrame) -> bytes:
    """Serialize a TelemetryFrame back into a 331-byte Dash UDP packet (used by tests)."""
    sled = _SLED_STRUCT.pack(
        1 if frame.is_race_on else 0,
        int(frame.timestamp_ms),
        float(frame.max_rpm),
        float(frame.idle_rpm),
        float(frame.rpm),
        float(frame.accel_x),
        float(frame.accel_y),
        float(frame.accel_z),
        float(frame.velocity_x),
        float(frame.velocity_y),
        float(frame.velocity_z),
        float(frame.angular_velocity_x),
        float(frame.angular_velocity_y),
        float(frame.angular_velocity_z),
        float(frame.yaw),
        float(frame.pitch),
        float(frame.roll),
        float(frame.norm_suspension_travel_fl),
        float(frame.norm_suspension_travel_fr),
        float(frame.norm_suspension_travel_rl),
        float(frame.norm_suspension_travel_rr),
        float(frame.tire_slip_ratio_fl),
        float(frame.tire_slip_ratio_fr),
        float(frame.tire_slip_ratio_rl),
        float(frame.tire_slip_ratio_rr),
        float(frame.wheel_rotation_speed_fl),
        float(frame.wheel_rotation_speed_fr),
        float(frame.wheel_rotation_speed_rl),
        float(frame.wheel_rotation_speed_rr),
        int(round(frame.wheel_on_rumble_strip_fl)),
        int(round(frame.wheel_on_rumble_strip_fr)),
        int(round(frame.wheel_on_rumble_strip_rl)),
        int(round(frame.wheel_on_rumble_strip_rr)),
        float(frame.wheel_in_puddle_fl),
        float(frame.wheel_in_puddle_fr),
        float(frame.wheel_in_puddle_rl),
        float(frame.wheel_in_puddle_rr),
        float(frame.surface_rumble_fl),
        float(frame.surface_rumble_fr),
        float(frame.surface_rumble_rl),
        float(frame.surface_rumble_rr),
        float(frame.tire_slip_angle_fl),
        float(frame.tire_slip_angle_fr),
        float(frame.tire_slip_angle_rl),
        float(frame.tire_slip_angle_rr),
        float(frame.tire_combined_slip_fl),
        float(frame.tire_combined_slip_fr),
        float(frame.tire_combined_slip_rl),
        float(frame.tire_combined_slip_rr),
        float(frame.suspension_travel_meters_fl),
        float(frame.suspension_travel_meters_fr),
        float(frame.suspension_travel_meters_rl),
        float(frame.suspension_travel_meters_rr),
        int(frame.car_ordinal),
        int(frame.car_class),
        int(frame.car_performance_index),
        int(frame.drive_train),
        int(frame.num_cylinders),
    )
    ext = _DASH_EXT_STRUCT.pack(
        float(frame.position_x),
        float(frame.position_y),
        float(frame.position_z),
        float(frame.speed_ms),
        float(frame.power),
        float(frame.torque),
        float(frame.tire_temp_fl),
        float(frame.tire_temp_fr),
        float(frame.tire_temp_rl),
        float(frame.tire_temp_rr),
        float(frame.boost),
        float(frame.fuel),
        float(frame.distance_traveled),
        float(frame.best_lap_time),
        float(frame.last_lap_time),
        float(frame.current_lap_time),
        float(frame.current_race_time),
        max(0, min(65535, int(frame.lap_number))),
        max(0, min(255, int(frame.race_position))),
        max(0, min(255, int(frame.accel))),
        max(0, min(255, int(frame.brake))),
        max(0, min(255, int(frame.clutch))),
        max(0, min(255, int(frame.handbrake))),
        max(0, min(255, int(frame.gear))),
        max(-128, min(127, int(frame.steer))),
        max(-128, min(127, int(frame.normalized_driving_line))),
        max(-128, min(127, int(frame.normalized_ai_brake_difference))),
        float(frame.tire_wear_fl),
        float(frame.tire_wear_fr),
        float(frame.tire_wear_rl),
        float(frame.tire_wear_rr),
        int(frame.track_ordinal),
    )
    return sled + ext


def frame_to_csv_row(f: TelemetryFrame) -> list:
    """Return values ordered strictly matching CSV_COLUMNS (Speed in m/s)."""
    return [
        1 if f.is_race_on else 0,
        f.timestamp_ms,
        f.current_race_time,
        f.current_lap_time,
        f.lap_number,
        f.best_lap_time,
        f.last_lap_time,
        f.race_position,
        f.track_ordinal,
        f.position_x,
        f.position_y,
        f.position_z,
        f.distance_traveled,
        f.car_ordinal,
        f.car_class,
        f.car_performance_index,
        f.drive_train,
        f.num_cylinders,
        f.speed_ms,
        f.power,
        f.torque,
        f.boost,
        f.fuel,
        f.max_rpm,
        f.idle_rpm,
        f.rpm,
        f.gear,
        f.steer,
        f.accel,
        f.brake,
        f.clutch,
        f.handbrake,
        f.accel_x,
        f.accel_y,
        f.accel_z,
        f.velocity_x,
        f.velocity_y,
        f.velocity_z,
        f.angular_velocity_x,
        f.angular_velocity_y,
        f.angular_velocity_z,
        f.yaw,
        f.pitch,
        f.roll,
        f.norm_suspension_travel_fl,
        f.norm_suspension_travel_fr,
        f.norm_suspension_travel_rl,
        f.norm_suspension_travel_rr,
        f.suspension_travel_meters_fl,
        f.suspension_travel_meters_fr,
        f.suspension_travel_meters_rl,
        f.suspension_travel_meters_rr,
        f.tire_wear_fl,
        f.tire_wear_fr,
        f.tire_wear_rl,
        f.tire_wear_rr,
        f.tire_temp_fl,
        f.tire_temp_fr,
        f.tire_temp_rl,
        f.tire_temp_rr,
        f.tire_combined_slip_fl,
        f.tire_combined_slip_fr,
        f.tire_combined_slip_rl,
        f.tire_combined_slip_rr,
        f.tire_slip_ratio_fl,
        f.tire_slip_ratio_fr,
        f.tire_slip_ratio_rl,
        f.tire_slip_ratio_rr,
        f.tire_slip_angle_fl,
        f.tire_slip_angle_fr,
        f.tire_slip_angle_rl,
        f.tire_slip_angle_rr,
        f.wheel_rotation_speed_fl,
        f.wheel_rotation_speed_fr,
        f.wheel_rotation_speed_rl,
        f.wheel_rotation_speed_rr,
        f.wheel_on_rumble_strip_fl,
        f.wheel_on_rumble_strip_fr,
        f.wheel_on_rumble_strip_rl,
        f.wheel_on_rumble_strip_rr,
        f.wheel_in_puddle_fl,
        f.wheel_in_puddle_fr,
        f.wheel_in_puddle_rl,
        f.wheel_in_puddle_rr,
        f.surface_rumble_fl,
        f.surface_rumble_fr,
        f.surface_rumble_rl,
        f.surface_rumble_rr,
        f.normalized_driving_line,
        f.normalized_ai_brake_difference,
    ]


def _flt(row: dict[str, str], key: str) -> float:
    raw = row.get(key)
    if raw is None or raw == "":
        return 0.0
    try:
        return float(raw)
    except ValueError:
        return 0.0


def _int(row: dict[str, str], key: str) -> int:
    raw = row.get(key)
    if raw is None or raw == "":
        return 0
    try:
        return int(float(raw))
    except ValueError:
        return 0


def _rumble_strip(row: dict[str, str], key: str) -> float:
    val = _flt(row, key)
    # 兼容早期误按 float32 解包录制的 CSV（int32=1 -> 1.401298e-45）
    if 0.0 < abs(val) < 1e-40:
        return 1.0
    return val


def csv_row_to_frame(row: dict[str, str]) -> TelemetryFrame:
    """Parse a 90-column Forza telemetry CSV DictReader row into a TelemetryFrame."""
    return TelemetryFrame(
        is_race_on=_int(row, "IsRaceOn") != 0,
        timestamp_ms=_int(row, "TimestampMS"),
        current_race_time=_flt(row, "CurrentRaceTime"),
        current_lap_time=_flt(row, "CurrentLap"),
        lap_number=_int(row, "LapNumber"),
        best_lap_time=_flt(row, "BestLap"),
        last_lap_time=_flt(row, "LastLap"),
        race_position=_int(row, "RacePosition"),
        track_ordinal=_int(row, "TrackOrdinal"),
        position_x=_flt(row, "PositionX"),
        position_y=_flt(row, "PositionY"),
        position_z=_flt(row, "PositionZ"),
        distance_traveled=_flt(row, "DistanceTraveled"),
        car_ordinal=_int(row, "CarOrdinal"),
        car_class=_int(row, "CarClass"),
        car_performance_index=_int(row, "CarPerformanceIndex"),
        drive_train=_int(row, "DrivetrainType"),
        num_cylinders=_int(row, "NumCylinders"),
        speed_ms=_flt(row, "Speed"),
        power=_flt(row, "Power"),
        torque=_flt(row, "Torque"),
        boost=_flt(row, "Boost"),
        fuel=_flt(row, "Fuel"),
        max_rpm=_flt(row, "EngineMaxRpm"),
        idle_rpm=_flt(row, "EngineIdleRpm"),
        rpm=_flt(row, "CurrentEngineRpm"),
        gear=_int(row, "Gear"),
        steer=_int(row, "Steer"),
        accel=_int(row, "Accel"),
        brake=_int(row, "Brake"),
        clutch=_int(row, "Clutch"),
        handbrake=_int(row, "HandBrake"),
        accel_x=_flt(row, "AccelerationX"),
        accel_y=_flt(row, "AccelerationY"),
        accel_z=_flt(row, "AccelerationZ"),
        velocity_x=_flt(row, "VelocityX"),
        velocity_y=_flt(row, "VelocityY"),
        velocity_z=_flt(row, "VelocityZ"),
        angular_velocity_x=_flt(row, "AngularVelocityX"),
        angular_velocity_y=_flt(row, "AngularVelocityY"),
        angular_velocity_z=_flt(row, "AngularVelocityZ"),
        yaw=_flt(row, "Yaw"),
        pitch=_flt(row, "Pitch"),
        roll=_flt(row, "Roll"),
        norm_suspension_travel_fl=_flt(row, "NormalizedSuspensionTravelFrontLeft"),
        norm_suspension_travel_fr=_flt(row, "NormalizedSuspensionTravelFrontRight"),
        norm_suspension_travel_rl=_flt(row, "NormalizedSuspensionTravelRearLeft"),
        norm_suspension_travel_rr=_flt(row, "NormalizedSuspensionTravelRearRight"),
        suspension_travel_meters_fl=_flt(row, "SuspensionTravelMetersFrontLeft"),
        suspension_travel_meters_fr=_flt(row, "SuspensionTravelMetersFrontRight"),
        suspension_travel_meters_rl=_flt(row, "SuspensionTravelMetersRearLeft"),
        suspension_travel_meters_rr=_flt(row, "SuspensionTravelMetersRearRight"),
        tire_wear_fl=_flt(row, "TireWearFrontLeft"),
        tire_wear_fr=_flt(row, "TireWearFrontRight"),
        tire_wear_rl=_flt(row, "TireWearRearLeft"),
        tire_wear_rr=_flt(row, "TireWearRearRight"),
        tire_temp_fl=_flt(row, "TireTempFrontLeft"),
        tire_temp_fr=_flt(row, "TireTempFrontRight"),
        tire_temp_rl=_flt(row, "TireTempRearLeft"),
        tire_temp_rr=_flt(row, "TireTempRearRight"),
        tire_combined_slip_fl=_flt(row, "TireCombinedSlipFrontLeft"),
        tire_combined_slip_fr=_flt(row, "TireCombinedSlipFrontRight"),
        tire_combined_slip_rl=_flt(row, "TireCombinedSlipRearLeft"),
        tire_combined_slip_rr=_flt(row, "TireCombinedSlipRearRight"),
        tire_slip_ratio_fl=_flt(row, "TireSlipRatioFrontLeft"),
        tire_slip_ratio_fr=_flt(row, "TireSlipRatioFrontRight"),
        tire_slip_ratio_rl=_flt(row, "TireSlipRatioRearLeft"),
        tire_slip_ratio_rr=_flt(row, "TireSlipRatioRearRight"),
        tire_slip_angle_fl=_flt(row, "TireSlipAngleFrontLeft"),
        tire_slip_angle_fr=_flt(row, "TireSlipAngleFrontRight"),
        tire_slip_angle_rl=_flt(row, "TireSlipAngleRearLeft"),
        tire_slip_angle_rr=_flt(row, "TireSlipAngleRearRight"),
        wheel_rotation_speed_fl=_flt(row, "WheelRotationSpeedFrontLeft"),
        wheel_rotation_speed_fr=_flt(row, "WheelRotationSpeedFrontRight"),
        wheel_rotation_speed_rl=_flt(row, "WheelRotationSpeedRearLeft"),
        wheel_rotation_speed_rr=_flt(row, "WheelRotationSpeedRearRight"),
        wheel_on_rumble_strip_fl=_rumble_strip(row, "WheelOnRumbleStripFrontLeft"),
        wheel_on_rumble_strip_fr=_rumble_strip(row, "WheelOnRumbleStripFrontRight"),
        wheel_on_rumble_strip_rl=_rumble_strip(row, "WheelOnRumbleStripRearLeft"),
        wheel_on_rumble_strip_rr=_rumble_strip(row, "WheelOnRumbleStripRearRight"),
        wheel_in_puddle_fl=_flt(row, "WheelInPuddleDepthFrontLeft"),
        wheel_in_puddle_fr=_flt(row, "WheelInPuddleDepthFrontRight"),
        wheel_in_puddle_rl=_flt(row, "WheelInPuddleDepthRearLeft"),
        wheel_in_puddle_rr=_flt(row, "WheelInPuddleDepthRearRight"),
        surface_rumble_fl=_flt(row, "SurfaceRumbleFrontLeft"),
        surface_rumble_fr=_flt(row, "SurfaceRumbleFrontRight"),
        surface_rumble_rl=_flt(row, "SurfaceRumbleRearLeft"),
        surface_rumble_rr=_flt(row, "SurfaceRumbleRearRight"),
        normalized_driving_line=_int(row, "NormalizedDrivingLine"),
        normalized_ai_brake_difference=_int(row, "NormalizedAIBrakeDifference"),
    )
