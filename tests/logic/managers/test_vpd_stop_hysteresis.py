"""Regression tests for the VPD stop hysteresis.

A running VPD correction must not be stopped directly at the band edge. It is
only released after VPD has moved back into the band by ``vpdStopHysteresis``,
otherwise the controller oscillates between start and stop every cycle.
"""

import pytest

from custom_components.opengrowbox.OGBController.actions.OGBVPDActions import (
    OGBVPDActions,
)
from custom_components.opengrowbox.OGBController.data.OGBParams.OGBParams import (
    DEFAULT_BUFFERS,
)
from custom_components.opengrowbox.OGBController.managers.OGBModeManager import (
    OGBModeManager,
)

from tests.logic.helpers import FakeDataStore, FakeEventManager


class RecordingActionManager:
    def __init__(self):
        self.basic = None
        self.basic_kwargs = None
        self.target = None
        self.target_kwargs = None

    async def checkLimitsAndPublicate(self, action_map, **kwargs):
        self.basic = action_map
        self.basic_kwargs = kwargs

    async def checkLimitsAndPublicateTarget(self, action_map, **kwargs):
        self.target = action_map
        self.target_kwargs = kwargs


class FakeOGB:
    def __init__(self, data_store, action_manager):
        self.room = "dev_room"
        self.dataStore = data_store
        self.actionManager = action_manager


def make_vpd_actions(temperature=25.0, humidity=60.0):
    data_store = FakeDataStore(
        {
            "tentData": {
                "temperature": temperature,
                "humidity": humidity,
                "minTemp": 23.0,
                "maxTemp": 27.0,
                "minHumidity": 55.0,
                "maxHumidity": 70.0,
            },
            "controlOptions": {"ownWeights": False},
            "controlOptionData": {"buffers": dict(DEFAULT_BUFFERS)},
        }
    )
    action_manager = RecordingActionManager()
    actions = OGBVPDActions(FakeOGB(data_store, action_manager))
    return actions, action_manager


def make_mode_manager(current_vpd, stop_hysteresis=0.02):
    manager = OGBModeManager.__new__(OGBModeManager)
    manager.room = "dev_room"
    manager.data_store = FakeDataStore(
        {
            "vpd": {
                "current": current_vpd,
                "perfection": 1.10,
                "perfectMin": 1.00,
                "perfectMax": 1.20,
                "targeted": 1.10,
                "targetedMin": 1.00,
                "targetedMax": 1.20,
                "tolerance": 0.10,
            },
            "controlOptionData": {
                "deadband": {"vpdDeadband": 0},
                "buffers": {"vpdStopHysteresis": stop_hysteresis},
            },
            "controlOptions": {"co2Control": False},
            "capabilities": {"canExhaust": {"state": True}},
        }
    )
    manager.event_manager = FakeEventManager()
    manager.action_manager = RecordingActionManager()
    manager._vpd_correction_active = True
    manager._vpd_correction_direction = "increase"
    manager._is_in_deadband = False
    return manager


@pytest.mark.asyncio
async def test_stop_vpd_correction_reduces_active_devices():
    actions, action_manager = make_vpd_actions()
    capabilities = {
        "canExhaust": {"state": True},
        "canIntake": {"state": True},
        "canHeat": {"state": True},
        "canCool": {"state": False},
    }

    await actions.stop_vpd_correction(capabilities, "Perfection-")

    generated = {(a.capability, a.action) for a in action_manager.basic}
    assert ("canExhaust", "Reduce") in generated
    assert ("canIntake", "Reduce") in generated
    assert ("canHeat", "Reduce") in generated
    assert action_manager.basic_kwargs == {"from_deadband_correction": True}


@pytest.mark.asyncio
async def test_stop_vpd_correction_reapplies_bounds():
    # Temperature is below minTemp, so the physical limit must win even though
    # the VPD correction is stopped.
    actions, action_manager = make_vpd_actions(temperature=20.0)
    capabilities = {"canHeat": {"state": True}}

    await actions.stop_vpd_correction(capabilities, "Perfection-")

    generated = {(a.capability, a.action) for a in action_manager.basic}
    assert ("canHeat", "Increase") in generated
    assert ("canHeat", "Reduce") not in generated


@pytest.mark.asyncio
async def test_stop_vpd_target_uses_target_publication():
    actions, action_manager = make_vpd_actions()
    capabilities = {"canExhaust": {"state": True}}

    await actions.stop_vpd_correction(capabilities, "Target-")

    assert action_manager.target is not None
    assert action_manager.target_kwargs == {"from_deadband_correction": True}
    assert action_manager.basic is None


def test_should_stop_requires_active_correction():
    manager = make_mode_manager(1.03)
    manager._vpd_correction_active = False

    assert manager._should_stop_vpd_correction(1.03, 1.00, 1.20) is False


def test_increase_correction_stops_after_hysteresis():
    manager = make_mode_manager(1.01, stop_hysteresis=0.02)

    assert manager._should_stop_vpd_correction(1.01, 1.00, 1.20) is False
    assert manager._should_stop_vpd_correction(1.02, 1.00, 1.20) is True


def test_reduce_correction_stops_after_hysteresis():
    manager = make_mode_manager(1.19, stop_hysteresis=0.02)
    manager._vpd_correction_direction = "reduce"

    assert manager._should_stop_vpd_correction(1.19, 1.00, 1.20) is False
    assert manager._should_stop_vpd_correction(1.18, 1.00, 1.20) is True


def test_stop_hysteresis_is_read_from_buffers():
    manager = make_mode_manager(1.04, stop_hysteresis=0.05)

    assert manager._should_stop_vpd_correction(1.04, 1.00, 1.20) is False
    assert manager._should_stop_vpd_correction(1.05, 1.00, 1.20) is True


@pytest.mark.asyncio
async def test_handle_vpd_perfection_holds_until_hysteresis():
    manager = make_mode_manager(1.01, stop_hysteresis=0.02)

    await manager.handle_vpd_perfection()
    assert manager.event_manager.emitted == []

    manager.data_store.setDeep("vpd.current", 1.02)
    await manager.handle_vpd_perfection()

    events = [event["event_name"] for event in manager.event_manager.emitted]
    assert events == ["vpd_stop_correction"]
    assert manager._vpd_correction_active is False
    assert manager._vpd_correction_direction is None


@pytest.mark.asyncio
async def test_handle_targeted_vpd_stops_after_hysteresis():
    manager = make_mode_manager(1.19, stop_hysteresis=0.02)
    manager._vpd_correction_direction = "reduce"

    await manager.handle_targeted_vpd()
    assert manager.event_manager.emitted == []

    manager.data_store.setDeep("vpd.current", 1.18)
    await manager.handle_targeted_vpd()

    events = [event["event_name"] for event in manager.event_manager.emitted]
    assert events == ["vpdt_stop_correction"]
    assert manager._vpd_correction_active is False
