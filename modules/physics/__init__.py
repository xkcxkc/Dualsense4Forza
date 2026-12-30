"""车辆动力学与触觉映射接口。"""
from .shift_advisor import CarDynoSnapshot, ShiftAdvisor, ShiftCueEvent
from .trigger_mapper import TriggerMapper, TriggerOutput
from .haptics_mapper import HapticsMapper, HapticState, Impulse

__all__ = [
    "ShiftAdvisor", "ShiftCueEvent", "CarDynoSnapshot",
    "HapticsMapper", "HapticState", "Impulse", "TriggerMapper", "TriggerOutput",
]
