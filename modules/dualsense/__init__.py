"""DualSense 扳机、HID 传输和 VCM 音频接口。"""

from . import adaptive_trigger
from .hid_transport import DualSenseHID, enumerate_dualsenses, identify_pulse, is_bluetooth
from .vcm_audio import (
    VCMAudioOutput,
    VCMAudioSynth,
    find_dualsense_audio_device,
    list_audio_devices,
)

__all__ = [
    "adaptive_trigger",
    "DualSenseHID",
    "enumerate_dualsenses",
    "is_bluetooth",
    "identify_pulse",
    "VCMAudioSynth",
    "VCMAudioOutput",
    "list_audio_devices",
    "find_dualsense_audio_device",
]
