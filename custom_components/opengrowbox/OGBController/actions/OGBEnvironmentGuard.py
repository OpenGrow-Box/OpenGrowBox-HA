"""
Intelligent Environment Guard.

This module consolidates and replaces the previous air-exchange cold guard logic.
It makes intelligent decisions about air exchange based on:
- Temperature: prevents bringing in cold air when too cold
- Humidity: prevents bringing in dry air when too dry
- Humidity emergencies: overrides temperature concerns when humidity is critical
- Intelligent source selection: chooses between ambient room and outside weather data

The guard considers plant stage settings (min/max temp & humidity from tentData)
to determine critical thresholds.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple

AIR_EXCHANGE_CAPABILITIES = {"canExhaust", "canIntake", "canWindow"}

# Absolute humidity hygiene limit for mold prevention.
# Deliberately independent of the user configured maxHumidity: mold risk is a
# biological limit, not a user preference. Above this value air exchange must
# not be blocked for temperature reasons.
MOLD_RISK_HUMIDITY = 80.0

# Allow-reasons that make an active lock obsolete.
_HUMIDITY_ALLOW_REASONS = {
    "humidity_emergency_over_max",
    "humidity_emergency_under_min",
    "humidity_benefit_drying_needed",
    "mold_risk_hygiene_limit",
}

# Marker appended to the message of an action that this guard explicitly ALLOWED
# for a humidity/hygiene reason.
#
# The negative-pressure guard (OGBActionManager._apply_negative_pressure_guard)
# rewrites every "Exhaust Reduce + Intake Increase" combination to
# "Intake Reduce" to keep the tent under negative pressure. That is correct for
# the ordinary VPD reduce path, but it must not silently undo the intake while
# the room is fighting a humidity emergency - fresh air is the only remedy then.
# The guard verdict cannot be passed through OGBActionPublication (frozen
# dataclass, fixed field set), so the allow-decision travels in the message, which
# is the same channel both guards already use for their annotations.
#
# The wording is deliberately free of every substring checked by
# _contains_emergency_hint() ("emergency", "critical", "o2", "safety"): this guard
# can run twice per cycle (checkLimitsAndPublicateWithDampening applies it before
# publicationActionHandler applies it again), and a hint word in the message would
# turn the second pass into a safety override and corrupt the guard state.
HUMIDITY_ALLOW_MARKER = "[EnvGuardHumidityAllow]"

# Marker appended to every action this guard already evaluated. The guard is
# invoked more than once per cycle (action manager + publication handler +
# direct device events). The marker makes the later passes idempotent instead
# of re-reading and re-writing the safety state for the same decision.
GUARD_CHECKED_MARKER = "[EnvGuardChecked]"


def is_humidity_allow_reason(reason: Any) -> bool:
    """Return True if this allow-reason is driven by humidity / mold hygiene."""
    return str(reason or "") in _HUMIDITY_ALLOW_REASONS


def _to_float(value: Any) -> Optional[float]:
    """Convert value to float safely."""
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _contains_emergency_hint(message: str) -> bool:
    """Check if message indicates an emergency situation."""
    text = (message or "").lower()
    hints = ("emergency", "critical", "o2", "co2 safety", "safety")
    return any(hint in text for hint in hints)


def _is_safety_override_active(
    data_store, message: str, priority: str
) -> Tuple[bool, str]:
    """Check if emergency override should bypass all guards."""
    if str(priority or "").lower() == "emergency":
        return True, "priority_emergency"

    if _contains_emergency_hint(message):
        return True, "message_emergency_hint"

    tent_data = data_store.get("tentData") or {}
    o2_level = _to_float(tent_data.get("o2Level"))
    if o2_level is not None and o2_level < 19.0:
        return True, f"critical_o2_{o2_level:.2f}"

    co2_level = _to_float(tent_data.get("co2Level"))
    max_ppm = _to_float(data_store.getDeep("controlOptionData.co2ppm.maxPPM"))
    co2_emergency_threshold = 2000.0
    if max_ppm is not None:
        co2_emergency_threshold = max(co2_emergency_threshold, max_ppm + 300.0)

    if co2_level is not None and co2_level >= co2_emergency_threshold:
        return True, f"critical_co2_{co2_level:.2f}"

    return False, ""


def _get_config_values(data_store) -> Dict[str, float]:
    """Get environment guard configuration values."""
    return {
        "ambient_delta": float(
            data_store.getDeep("controlOptions.environmentGuardAmbientDelta") or 1.2
        ),
        "min_margin": float(
            data_store.getDeep("controlOptions.environmentGuardMinMargin") or 0.8
        ),
        "humidity_delta": float(
            data_store.getDeep("controlOptions.environmentGuardHumidityDelta") or 15.0
        ),
        "humidity_margin": float(
            data_store.getDeep("controlOptions.environmentGuardHumidityMargin") or 5.0
        ),
        "window_minutes": float(
            data_store.getDeep("controlOptions.environmentGuardWindowMinutes") or 30.0
        ),
        "lock_minutes": float(
            data_store.getDeep("controlOptions.environmentGuardLockMinutes") or 60.0
        ),
        "unlock_margin": float(
            data_store.getDeep("controlOptions.environmentGuardUnlockMargin") or 1.2
        ),
    }


def _select_best_air_source(
    indoor_temp: Optional[float],
    indoor_hum: Optional[float],
    ambient_temp: Optional[float],
    ambient_hum: Optional[float],
    outsite_temp: Optional[float],
    outsite_hum: Optional[float],
    is_intake_action: bool,
) -> Tuple[Optional[float], Optional[float], str]:
    """
    Intelligently select the best air source for the current situation.

    For intake actions: prioritizes outside weather data if available
    For exhaust/ventilate actions: uses ambient room data

    Returns: (selected_temp, selected_humidity, source_name)
    """
    has_outsite = outsite_temp is not None and outsite_hum is not None
    has_ambient = ambient_temp is not None and ambient_hum is not None

    if is_intake_action and has_outsite:
        return outsite_temp, outsite_hum, "outsite"

    if has_ambient:
        return ambient_temp, ambient_hum, "ambient"

    if has_outsite:
        return outsite_temp, outsite_hum, "outsite_fallback"

    return None, None, "none"


def _assess_risks(
    indoor_temp: Optional[float],
    indoor_hum: Optional[float],
    source_temp: Optional[float],
    source_hum: Optional[float],
    max_temp: Optional[float],
    max_hum: Optional[float],
    min_temp: Optional[float],
    min_hum: Optional[float],
    config: Dict[str, float],
) -> Dict[str, Any]:
    """
    Assess risks and benefits of bringing in air from the selected source.

    Returns dict with:
    - temp_risk: bringing in colder air when already too cold
    - humidity_risk: bringing in drier air when already too dry
    - temp_benefit: bringing in warmer air when too cold
    - humidity_benefit: bringing in drier air when too wet (good!)
    - humidity_critical: humidity is dangerously high (emergency!)
    - temp_critical: temperature is dangerously low
    """
    ambient_delta = config.get("ambient_delta", 1.2)
    humidity_delta = config.get("humidity_delta", 15.0)
    humidity_margin = config.get("humidity_margin", 5.0)
    min_margin = config.get("min_margin", 0.8)

    risk_assessment = {
        "temp_risk": False,
        "humidity_risk": False,
        "temp_benefit": False,
        "humidity_benefit": False,
        "humidity_critical": False,
        "humidity_critical_dry": False,
        "humidity_worsening": False,
        "humidity_mold_risk": False,
        "temp_critical": False,
    }

    # Temperature and humidity are assessed independently. A missing humidity
    # sensor must not disable the cold-air protection (and vice versa).
    if indoor_temp is not None and source_temp is not None:
        near_temp_floor = (
            min_temp is not None and indoor_temp <= (min_temp + min_margin)
        )
        risk_assessment["temp_risk"] = near_temp_floor and source_temp <= (
            indoor_temp - ambient_delta
        )
        risk_assessment["temp_benefit"] = (
            max_temp is not None
            and indoor_temp < max_temp
            and source_temp > indoor_temp
        )
        risk_assessment["temp_critical"] = (
            min_temp is not None and indoor_temp <= min_temp
        )

    if indoor_hum is not None:
        near_humidity_floor = (
            min_hum is not None and indoor_hum <= (min_hum + humidity_margin)
        )
        has_source_hum = source_hum is not None

        risk_assessment["humidity_risk"] = (
            near_humidity_floor
            and has_source_hum
            and source_hum <= (indoor_hum - humidity_delta)
        )

        risk_assessment["humidity_benefit"] = (
            has_source_hum
            and max_hum is not None
            and indoor_hum >= max_hum
            and source_hum < indoor_hum
        )

        # Air exchange only helps a humidity emergency when the source is on the
        # right side of the room: a drier source for a too-wet room, a more
        # humid source for a too-dry room. Without source data we keep the old
        # permissive behaviour.
        risk_assessment["humidity_critical"] = (
            max_hum is not None
            and indoor_hum >= max_hum
            and (source_hum is None or source_hum <= indoor_hum)
        )

        risk_assessment["humidity_critical_dry"] = (
            min_hum is not None
            and indoor_hum <= min_hum
            and (source_hum is None or source_hum >= indoor_hum)
        )

        # Too wet and the source is even wetter: air exchange would make the
        # room worse. This is the mirror image of humidity_risk for a too-wet
        # room and must block before any generic "no risk" allow.
        risk_assessment["humidity_worsening"] = (
            max_hum is not None
            and indoor_hum >= max_hum
            and has_source_hum
            and source_hum > indoor_hum
        )

        # Absolute hygiene limit - independent of max_hum, so it also fires when
        # the user configured a permissive maxHumidity above MOLD_RISK_HUMIDITY.
        risk_assessment["humidity_mold_risk"] = indoor_hum >= MOLD_RISK_HUMIDITY

    return risk_assessment


def _decide_priority(
    risks: Dict[str, Any], indoor_hum: Optional[float], max_hum: Optional[float], min_hum: Optional[float] = None
) -> Tuple[bool, str, str]:
    """
    Decide whether to allow or block air exchange based on risk assessment.

    Priority hierarchy:
    1. humidity_critical (>= maxHumidity, source not wetter) → ALLOW (mold prevention)
    2. humidity_critical_dry (<= minHumidity, source not drier) → ALLOW (add humidity)
    3. humidity_mold_risk (>= MOLD_RISK_HUMIDITY) → ALLOW (absolute hygiene limit)
    4. humidity_benefit (>= maxHumidity with drier source) → ALLOW (need to dry out)
    5. humidity_worsening (>= maxHumidity with wetter source) → BLOCK
    6. temp_benefit (warm air needed) → ALLOW
    7. temp_risk (too cold, source colder) → BLOCK
    8. humidity_risk (too dry, source drier) → BLOCK
    9. No risk → ALLOW

    Returns: (should_allow, reason, priority_level)
    """
    if risks.get("humidity_critical"):
        return True, "humidity_emergency_over_max", "emergency"

    if risks.get("humidity_critical_dry"):
        return True, "humidity_emergency_under_min", "emergency"

    if risks.get("humidity_mold_risk"):
        return True, "mold_risk_hygiene_limit", "high"

    if risks.get("humidity_benefit"):
        return True, "humidity_benefit_drying_needed", "high"

    if risks.get("humidity_worsening"):
        return False, "humidity_source_wetter", "high"

    if risks.get("temp_benefit"):
        return True, "temp_benefit_warming_needed", "high"

    if risks.get("temp_risk"):
        return False, "temp_risk_cold_source", "medium"

    if risks.get("humidity_risk"):
        return False, "humidity_risk_drying_source", "medium"

    return True, "no_risk_detected", "low"



def evaluate_environment_guard(
    data_store,
    room: str,
    capability: str,
    action: str,
    *,
    message: str = "",
    priority: str = "",
    source: str = "unknown",
) -> Tuple[bool, Dict[str, Any]]:
    """
    Main function to evaluate whether an air-exchange action should be allowed.

    This is the intelligent replacement for the previous air-exchange cold guard.

    Args:
        data_store: The OGB data store
        room: Room name
        capability: Device capability (canExhaust, canIntake, canVentilate)
        action: Action type (Increase, Reduce)
        message: Optional message for emergency detection
        priority: Priority level (emergency, high, medium, low)
        source: Source of the evaluation

    Returns:
        (should_block, metadata)
    """
    if capability not in AIR_EXCHANGE_CAPABILITIES or action != "Increase":
        return False, {"reason": "not_applicable", "source": source}

    now = time.time()
    tent_data = data_store.get("tentData") or {}
    config = _get_config_values(data_store)

    state_path = "safety.environmentGuard"
    state = data_store.getDeep(state_path) or {}

    locks = dict(state.get("locks") or {})
    lock_reasons = dict(state.get("lockReasons") or {})
    blocked_counts = dict(state.get("blockedCounts") or {})
    window_starts = dict(state.get("windowStarts") or {})

    # Migration from the old single room-wide lock. The legacy values are
    # adopted for the first capability that is evaluated; afterwards every
    # capability keeps its own lock/counter so a cold-air block for the exhaust
    # can never freeze an unrelated warm-air intake.
    legacy_lock = _to_float(state.get("lockUntil"))
    legacy_lock_capability = state.get("lockCapability")
    if legacy_lock is not None and not locks:
        if legacy_lock_capability in (None, capability):
            locks[capability] = legacy_lock
            lock_reasons.setdefault(
                capability,
                state.get("lockReason") or state.get("lastReason") or "",
            )
    if not blocked_counts:
        blocked_counts[capability] = int(state.get("blockedCount", 0) or 0)
    if not window_starts:
        window_starts[capability] = _to_float(state.get("windowStart"))

    blocked_count = int(blocked_counts.get(capability, 0) or 0)
    window_start = _to_float(window_starts.get(capability))
    lock_until = _to_float(locks.get(capability))
    lock_reason = str(lock_reasons.get(capability, "") or "")

    window_seconds = max(60.0, config.get("window_minutes", 30.0) * 60.0)
    lock_seconds = max(60.0, config.get("lock_minutes", 60.0) * 60.0)

    safety_override, override_reason = _is_safety_override_active(
        data_store, message, priority
    )
    if safety_override:
        state.update(
            {
                "lastDecision": "allow_override",
                "lastReason": override_reason,
                "lastSource": source,
                "lastUpdate": now,
            }
        )
        data_store.setDeep(state_path, state)
        return False, {"reason": override_reason, "override": True, "source": source}

    indoor_temp = _to_float(tent_data.get("temperature"))
    indoor_hum = _to_float(tent_data.get("humidity"))
    max_temp = _to_float(tent_data.get("maxTemp"))
    max_hum = _to_float(tent_data.get("maxHumidity"))
    min_temp = _to_float(tent_data.get("minTemp"))
    min_hum = _to_float(tent_data.get("minHumidity"))

    ambient_temp = _to_float(tent_data.get("AmbientTemp"))
    ambient_hum = _to_float(tent_data.get("AmbientHum"))

    outsite_temp = _to_float(tent_data.get("OutsiteTemp"))
    outsite_hum = _to_float(tent_data.get("OutsiteHum"))

    is_intake_action = capability == "canIntake"

    selected_temp, selected_hum, source_name = _select_best_air_source(
        indoor_temp, indoor_hum,
        ambient_temp, ambient_hum,
        outsite_temp, outsite_hum,
        is_intake_action,
    )

    risks = _assess_risks(
        indoor_temp, indoor_hum,
        selected_temp, selected_hum,
        max_temp, max_hum,
        min_temp, min_hum,
        config,
    )

    should_allow, reason, priority_level = _decide_priority(
        risks, indoor_hum, max_hum, min_hum
    )

    def _store_state(last_decision, last_reason, extra=None):
        if lock_until is None:
            locks.pop(capability, None)
            lock_reasons.pop(capability, None)
        else:
            locks[capability] = lock_until
            lock_reasons[capability] = lock_reason
        blocked_counts[capability] = blocked_count
        window_starts[capability] = window_start
        payload = {
            "locks": locks,
            "lockReasons": lock_reasons,
            "blockedCounts": blocked_counts,
            "windowStarts": window_starts,
            "blockedCount": blocked_count,
            "windowStart": window_start,
            "lockUntil": lock_until,
            "lockCapability": capability if lock_until is not None else None,
            "lockReason": lock_reason if lock_until is not None else None,
            "lastDecision": last_decision,
            "lastReason": last_reason,
            "lastSource": source,
            "lastUpdate": now,
            "selectedSource": source_name,
            "selectedTemp": selected_temp,
            "selectedHum": selected_hum,
        }
        if extra:
            payload.update(extra)
        state.update(payload)
        data_store.setDeep(state_path, state)

    lock_active = lock_until is not None and now < lock_until
    if lock_until is not None and not lock_active:
        # Expired lock - drop it so it cannot leak into the next block window.
        lock_until = None
        lock_reason = ""
        locks.pop(capability, None)
        lock_reasons.pop(capability, None)

    # A humidity driven allow-reason makes an active temperature lock obsolete:
    # the lock exists to preserve heat, but humidity pressure must win.
    humidity_forces_unlock = reason in _HUMIDITY_ALLOW_REASONS
    if lock_active and should_allow:
        unlock = False
        if humidity_forces_unlock:
            unlock = True
        elif "humidity" in lock_reason.lower() and not (
            risks.get("humidity_risk") or risks.get("humidity_worsening")
        ):
            # A lock created by a humidity block is obsolete as soon as the
            # source no longer works against the room humidity.
            unlock = True
        elif (
            selected_temp is not None
            and indoor_temp is not None
            and min_temp is not None
            and not risks.get("temp_risk")
        ):
            unlock_margin = config.get("unlock_margin", 1.2)
            can_unlock = (
                selected_temp
                >= indoor_temp - max(0.4, config.get("ambient_delta", 1.2) / 2.0)
                and indoor_temp > (min_temp + unlock_margin)
            )
            if can_unlock:
                unlock = True
        if unlock:
            lock_active = False
            lock_until = None
            lock_reason = ""
            blocked_count = 0
            window_start = None
            locks.pop(capability, None)
            lock_reasons.pop(capability, None)

    if lock_active:
        _store_state(
            "blocked_lock",
            "lock_active",
            {
                "activeLockReason": lock_reason,
                "lockUntil": lock_until,
            },
        )
        return True, {
            "reason": "lock_active",
            "lockReason": lock_reason,
            "lockUntil": lock_until,
            "source": source,
            "selectedSource": source_name,
        }

    if not should_allow:
        if window_start is None or now - window_start > window_seconds:
            blocked_count = 0
            window_start = now

        blocked_count += 1
        if blocked_count >= 2:
            lock_until = now + lock_seconds
            lock_reason = reason

        _store_state(
            "blocked",
            reason,
            {
                "priority": priority_level,
                "risks": {k: v for k, v in risks.items() if v},
            },
        )

        return True, {
            "reason": reason,
            "blockedCount": blocked_count,
            "lockUntil": lock_until,
            "lockReason": lock_reason if lock_until is not None else None,
            "selectedSource": source_name,
            "selectedTemp": selected_temp,
            "selectedHum": selected_hum,
            "priority": priority_level,
            "source": source,
            "indoorTemp": indoor_temp,
            "indoorHum": indoor_hum,
            "maxTemp": max_temp,
            "maxHum": max_hum,
            "minTemp": min_temp,
            "minHum": min_hum,
        }

    if window_start is not None and now - window_start > window_seconds:
        blocked_count = 0
        window_start = None

    _store_state(
        "allowed",
        reason,
        {
            "priority": priority_level,
            "risks": {k: v for k, v in risks.items() if v},
        },
    )

    return False, {
        "reason": reason,
        "selectedSource": source_name,
        "selectedTemp": selected_temp,
        "selectedHum": selected_hum,
        "priority": priority_level,
        "source": source,
        "risks": {k: v for k, v in risks.items() if v},
        "indoorTemp": indoor_temp,
        "indoorHum": indoor_hum,
        "maxTemp": max_temp,
        "maxHum": max_hum,
        "minTemp": min_temp,
        "minHum": min_hum,
    }