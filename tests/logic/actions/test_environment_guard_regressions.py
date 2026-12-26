"""Regression tests for the EnvironmentGuard review fixes.

Covers:
- per-capability locks (a cold-air block for one device must not freeze another)
- expired locks are dropped
- humidity allow-reasons unlock temperature locks
- humidity locks become obsolete when the source is no longer harmful
- temperature locks only unlock when there is no temperature risk
- temperature and humidity risk are assessed independently
- humidity_critical / humidity_critical_dry only when the source helps
- humidity_worsening outranks temp_benefit
- the idempotency marker (GUARD_CHECKED_MARKER)
"""

import time

import pytest

from custom_components.opengrowbox.OGBController.actions.OGBEnvironmentGuard import (
    GUARD_CHECKED_MARKER,
    HUMIDITY_ALLOW_MARKER,
    _assess_risks,
    _decide_priority,
    evaluate_environment_guard,
    is_humidity_allow_reason,
)
from custom_components.opengrowbox.OGBController.managers.OGBActionManager import (
    OGBActionManager,
)
from custom_components.opengrowbox.OGBController.data.OGBDataClasses.OGBPublications import (
    OGBActionPublication,
)

from tests.logic.helpers import FakeDataStore, FakeEventManager


def make_data_store(tent_overrides=None, guard_state=None, ambient_control=False):
    tent = {
        "temperature": 22.0,
        "humidity": 55.0,
        "minTemp": 20.0,
        "maxTemp": 27.0,
        "minHumidity": 50.0,
        "maxHumidity": 70.0,
        "AmbientTemp": 22.0,
        "AmbientHum": 55.0,
    }
    if tent_overrides:
        tent.update(tent_overrides)
    data = {
        "tentData": tent,
        "controlOptions": {"ambientControl": ambient_control},
    }
    ds = FakeDataStore(data)
    if guard_state is not None:
        ds.setDeep("safety.environmentGuard", guard_state)
    return ds


def guard_config():
    return {
        "ambient_delta": 1.2,
        "min_margin": 0.8,
        "humidity_delta": 15.0,
        "humidity_margin": 5.0,
        "window_minutes": 30.0,
        "lock_minutes": 60.0,
        "unlock_margin": 1.2,
    }


class TestPerCapabilityLocks:
    def test_exhaust_lock_does_not_block_intake(self):
        now = time.time()
        ds = make_data_store(
            tent_overrides={
                "AmbientTemp": 15.0,
                "OutsiteTemp": 22.0,
                "OutsiteHum": 55.0,
            },
            guard_state={
                "locks": {"canExhaust": now + 3600},
                "lockReasons": {"canExhaust": "temp_risk_cold_source"},
                "blockedCounts": {},
                "windowStarts": {},
            },
        )

        blocked, metadata = evaluate_environment_guard(
            ds, "dev_room", "canIntake", "Increase"
        )

        assert blocked is False
        assert metadata["reason"] != "lock_active"
        # The exhaust lock is still present and still blocks the exhaust.
        blocked_exhaust, metadata_exhaust = evaluate_environment_guard(
            ds, "dev_room", "canExhaust", "Increase"
        )
        assert blocked_exhaust is True
        assert metadata_exhaust["reason"] == "lock_active"

    def test_expired_lock_is_dropped(self):
        now = time.time()
        ds = make_data_store(
            guard_state={
                "locks": {"canExhaust": now - 10},
                "lockReasons": {"canExhaust": "temp_risk_cold_source"},
                "blockedCounts": {},
                "windowStarts": {},
            }
        )

        blocked, _ = evaluate_environment_guard(
            ds, "dev_room", "canExhaust", "Increase"
        )

        assert blocked is False
        state = ds.getDeep("safety.environmentGuard")
        assert "canExhaust" not in state.get("locks", {})


class TestLockUnlockRules:
    def test_humidity_allow_unlocks_temperature_lock(self):
        now = time.time()
        ds = make_data_store(
            tent_overrides={"humidity": 75.0, "AmbientHum": 50.0},
            guard_state={
                "locks": {"canIntake": now + 3600},
                "lockReasons": {"canIntake": "temp_risk_cold_source"},
                "blockedCounts": {},
                "windowStarts": {},
            },
        )

        blocked, metadata = evaluate_environment_guard(
            ds, "dev_room", "canIntake", "Increase"
        )

        assert blocked is False
        assert metadata["reason"] == "humidity_emergency_over_max"
        state = ds.getDeep("safety.environmentGuard")
        assert "canIntake" not in state.get("locks", {})

    def test_humidity_lock_unlocks_when_source_is_no_longer_harmful(self):
        now = time.time()
        ds = make_data_store(
            tent_overrides={"humidity": 55.0, "AmbientHum": 70.0},
            guard_state={
                "locks": {"canIntake": now + 3600},
                "lockReasons": {"canIntake": "humidity_risk_drying_source"},
                "blockedCounts": {},
                "windowStarts": {},
            },
        )

        blocked, _ = evaluate_environment_guard(
            ds, "dev_room", "canIntake", "Increase"
        )

        assert blocked is False
        state = ds.getDeep("safety.environmentGuard")
        assert "canIntake" not in state.get("locks", {})

    def test_temperature_lock_stays_while_temperature_risk_persists(self):
        now = time.time()
        ds = make_data_store(
            tent_overrides={
                "temperature": 20.5,
                "minTemp": 20.0,
                "AmbientTemp": 18.0,
            },
            guard_state={
                "locks": {"canIntake": now + 3600},
                "lockReasons": {"canIntake": "temp_risk_cold_source"},
                "blockedCounts": {},
                "windowStarts": {},
            },
        )

        blocked, metadata = evaluate_environment_guard(
            ds, "dev_room", "canIntake", "Increase"
        )

        assert blocked is True
        assert metadata["reason"] == "lock_active"

    def test_temperature_lock_unlocks_without_temperature_risk(self):
        now = time.time()
        ds = make_data_store(
            tent_overrides={
                "temperature": 23.0,
                "minTemp": 20.0,
                "AmbientTemp": 23.0,
            },
            guard_state={
                "locks": {"canIntake": now + 3600},
                "lockReasons": {"canIntake": "temp_risk_cold_source"},
                "blockedCounts": {},
                "windowStarts": {},
            },
        )

        blocked, _ = evaluate_environment_guard(
            ds, "dev_room", "canIntake", "Increase"
        )

        assert blocked is False
        state = ds.getDeep("safety.environmentGuard")
        assert "canIntake" not in state.get("locks", {})


class TestRiskAssessment:
    def test_missing_humidity_does_not_disable_temperature_risk(self):
        risks = _assess_risks(
            20.0, None, 15.0, None, 27.0, 70.0, 20.0, 50.0, guard_config()
        )

        assert risks["temp_risk"] is True

    def test_humidity_critical_requires_source_not_wetter(self):
        wetter = _assess_risks(
            22.0, 75.0, 22.0, 80.0, 27.0, 70.0, 20.0, 50.0, guard_config()
        )
        drier = _assess_risks(
            22.0, 75.0, 22.0, 60.0, 27.0, 70.0, 20.0, 50.0, guard_config()
        )

        assert wetter["humidity_critical"] is False
        assert wetter["humidity_worsening"] is True
        assert drier["humidity_critical"] is True

    def test_humidity_critical_dry_requires_source_not_drier(self):
        drier = _assess_risks(
            22.0, 50.0, 22.0, 30.0, 27.0, 70.0, 20.0, 50.0, guard_config()
        )
        wetter = _assess_risks(
            22.0, 50.0, 22.0, 60.0, 27.0, 70.0, 20.0, 50.0, guard_config()
        )

        assert drier["humidity_critical_dry"] is False
        assert drier["humidity_risk"] is True
        assert wetter["humidity_critical_dry"] is True

    def test_humidity_worsening_blocks_before_temp_benefit(self):
        risks = {
            "humidity_critical": False,
            "humidity_critical_dry": False,
            "humidity_mold_risk": False,
            "humidity_benefit": False,
            "humidity_worsening": True,
            "temp_benefit": True,
            "temp_risk": False,
            "humidity_risk": False,
        }

        should_allow, reason, _ = _decide_priority(risks, 75.0, 70.0, 50.0)

        assert should_allow is False
        assert reason == "humidity_source_wetter"

    def test_mold_risk_allows_even_above_permissive_max(self):
        risks = _assess_risks(
            22.0, 85.0, 22.0, 80.0, 27.0, 90.0, 20.0, 50.0, guard_config()
        )

        should_allow, reason, _ = _decide_priority(risks, 85.0, 90.0, 50.0)

        assert should_allow is True
        assert reason == "mold_risk_hygiene_limit"


def test_is_humidity_allow_reason():
    assert is_humidity_allow_reason("humidity_emergency_over_max") is True
    assert is_humidity_allow_reason("mold_risk_hygiene_limit") is True
    assert is_humidity_allow_reason("temp_benefit_warming_needed") is False


class TestGuardCheckedMarker:
    def make_manager(self):
        ds = make_data_store(
            tent_overrides={
                "temperature": 20.0,
                "minTemp": 20.0,
                "AmbientTemp": 15.0,
            },
            ambient_control=True,
        )
        return OGBActionManager(
            hass=None,
            data_store=ds,
            event_manager=FakeEventManager(),
            room="dev_room",
        )

    @pytest.mark.asyncio
    async def test_checked_action_is_passed_through_unchanged(self):
        manager = self.make_manager()
        action = OGBActionPublication(
            capability="canIntake",
            action="Increase",
            Name="dev_room",
            message=f"test {GUARD_CHECKED_MARKER}",
            priority="medium",
        )

        result = await manager._apply_environment_guard([action])

        assert len(result) == 1
        assert result[0].action == "Increase"
        assert manager.data_store.getDeep("safety.environmentGuard") is None

    @pytest.mark.asyncio
    async def test_unchecked_action_is_guarded_and_marked(self):
        manager = self.make_manager()
        action = OGBActionPublication(
            capability="canIntake",
            action="Increase",
            Name="dev_room",
            message="test",
            priority="medium",
        )

        result = await manager._apply_environment_guard([action])

        assert result[0].action == "Reduce"
        assert "EnvironmentGuard" in result[0].message

    @pytest.mark.asyncio
    async def test_allowed_action_gets_checked_marker(self):
        manager = self.make_manager()
        manager.data_store.setDeep("tentData.AmbientTemp", 22.0)
        action = OGBActionPublication(
            capability="canIntake",
            action="Increase",
            Name="dev_room",
            message="test",
            priority="medium",
        )

        result = await manager._apply_environment_guard([action])

        assert result[0].action == "Increase"
        assert GUARD_CHECKED_MARKER in result[0].message

    @pytest.mark.asyncio
    async def test_humidity_allow_gets_marker_for_negative_pressure_guard(self):
        manager = self.make_manager()
        manager.data_store.setDeep("tentData.humidity", 75.0)
        manager.data_store.setDeep("tentData.AmbientHum", 50.0)
        action = OGBActionPublication(
            capability="canIntake",
            action="Increase",
            Name="dev_room",
            message="test",
            priority="medium",
        )

        result = await manager._apply_environment_guard([action])

        assert result[0].action == "Increase"
        assert HUMIDITY_ALLOW_MARKER in result[0].message
        assert GUARD_CHECKED_MARKER in result[0].message
