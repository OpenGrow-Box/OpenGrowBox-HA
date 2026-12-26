"""
Tests for Closed Environment temperature/humidity hysteresis.

Covers:
- Start actions only outside the min/max band
- Devices keep running inside the hysteresis band (no new action)
- Devices are explicitly stopped (Reduce) after crossing back by the hysteresis
- Hysteresis values come from controlOptionData.buffers
- Oversized hysteresis is clamped to half the band width
- The stop path also runs when the value is inside the closed deadband
"""

import pytest

from custom_components.opengrowbox.OGBController.actions.ClosedActions import ClosedActions
from custom_components.opengrowbox.OGBController.data.OGBParams.OGBParams import DEFAULT_BUFFERS

from tests.logic.helpers import FakeDataStore, FakeEventManager, action_names


class FakeCO2Manager:
    async def decide_co2_action(self, mode, capabilities):
        return []


class FakeOGB:
    def __init__(self, data_store, action_manager=None):
        self.room = "test_room"
        self.dataStore = data_store
        self.eventManager = FakeEventManager()
        self.actionManager = action_manager
        self.co2_manager = FakeCO2Manager()


def make_caps(cool=False, heat=False, humidify=False, dehumidify=False, climate=False, ventilate=False):
    def cap(state, active):
        return {"state": state, "deviceData": {"dev": {"on_off": active}}}

    return {
        "canCool": cap(True, cool),
        "canHeat": cap(True, heat),
        "canHumidify": cap(True, humidify),
        "canDehumidify": cap(True, dehumidify),
        "canClimate": cap(True, climate),
        "canVentilate": cap(True, ventilate),
    }


def make_actions(
    temperature=24.0,
    humidity=60.0,
    min_temp=20.0,
    max_temp=28.0,
    min_hum=50.0,
    max_hum=70.0,
    ambient_temp=22.0,
    ambient_hum=55.0,
    buffers=None,
    capabilities=None,
    action_manager=None,
):
    data = {
        "tentData": {
            "temperature": temperature,
            "humidity": humidity,
            "minTemp": min_temp,
            "maxTemp": max_temp,
            "minHumidity": min_hum,
            "maxHumidity": max_hum,
            "co2Level": 800,
            "AmbientTemp": ambient_temp,
            "AmbientHum": ambient_hum,
        },
        "controlOptionData": {
            "buffers": dict(DEFAULT_BUFFERS if buffers is None else buffers),
            "co2ppm": {"minPPM": 800, "maxPPM": 1500},
            "deadband": {"closedTempDeadband": 0.5, "closedHumidDeadband": 1.5},
            "closedEnvironment": {"ambientInfluenceStrength": 0.0},
        },
        "controlOptions": {"co2Control": False, "nightVPDHold": True},
        "isPlantDay": {"islightON": True},
        "capabilities": capabilities or make_caps(),
    }
    store = FakeDataStore(data)
    actions = ClosedActions(FakeOGB(store, action_manager=action_manager))
    # Ambient influence shifts the control limits. Disable it here so the tests
    # isolate the hysteresis band; the ambient values stay realistic.
    actions.control_logic.set_ambient_influence(0.0, 0.0)
    return actions, store


class TestTemperatureHysteresis:
    @pytest.mark.asyncio
    async def test_cooling_starts_above_max(self):
        actions, store = make_actions(temperature=28.5, capabilities=make_caps())
        action_map, status = await actions.control_temperature_closed(store.get("capabilities"))
        assert status == "kuehlen"
        assert ("canCool", "Increase") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_cooling_keeps_running_inside_band(self):
        actions, store = make_actions(temperature=27.8, capabilities=make_caps(cool=True))
        action_map, status = await actions.control_temperature_closed(store.get("capabilities"))
        assert status == "stabil"
        assert action_map == []

    @pytest.mark.asyncio
    async def test_cooling_stops_below_hysteresis(self):
        actions, store = make_actions(temperature=27.4, capabilities=make_caps(cool=True))
        action_map, status = await actions.control_temperature_closed(store.get("capabilities"))
        assert status == "stabil_hysteresis"
        assert ("canCool", "Reduce") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_heating_starts_below_min(self):
        actions, store = make_actions(temperature=19.5, capabilities=make_caps())
        action_map, status = await actions.control_temperature_closed(store.get("capabilities"))
        assert status == "heizen"
        assert ("canHeat", "Increase") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_heating_keeps_running_inside_band(self):
        actions, store = make_actions(temperature=20.3, capabilities=make_caps(heat=True))
        action_map, status = await actions.control_temperature_closed(store.get("capabilities"))
        assert status == "stabil"
        assert action_map == []

    @pytest.mark.asyncio
    async def test_heating_stops_above_hysteresis(self):
        actions, store = make_actions(temperature=20.6, capabilities=make_caps(heat=True))
        action_map, status = await actions.control_temperature_closed(store.get("capabilities"))
        assert status == "stabil_hysteresis"
        assert ("canHeat", "Reduce") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_hysteresis_read_from_datastore(self):
        buffers = dict(DEFAULT_BUFFERS, closedTempHysteresis=1.5)
        actions, store = make_actions(
            temperature=26.6, buffers=buffers, capabilities=make_caps(cool=True)
        )
        action_map, _ = await actions.control_temperature_closed(store.get("capabilities"))
        assert action_map == []  # 26.6 >= 28 - 1.5 -> keep running

        actions, store = make_actions(
            temperature=26.4, buffers=buffers, capabilities=make_caps(cool=True)
        )
        action_map, _ = await actions.control_temperature_closed(store.get("capabilities"))
        assert ("canCool", "Reduce") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_oversized_hysteresis_is_clamped(self):
        # Band 20..28 -> max allowed hysteresis 4.0
        buffers = dict(DEFAULT_BUFFERS, closedTempHysteresis=10.0)
        actions, store = make_actions(
            temperature=24.5, buffers=buffers, capabilities=make_caps(cool=True)
        )
        action_map, _ = await actions.control_temperature_closed(store.get("capabilities"))
        assert action_map == []  # 24.5 >= 24.0 -> still cooling

        actions, store = make_actions(
            temperature=23.9, buffers=buffers, capabilities=make_caps(cool=True)
        )
        action_map, _ = await actions.control_temperature_closed(store.get("capabilities"))
        assert ("canCool", "Reduce") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_climate_device_stop_uses_midpoint_direction(self):
        actions, store = make_actions(temperature=27.4, capabilities=make_caps(climate=True))
        action_map, status = await actions.control_temperature_closed(store.get("capabilities"))
        assert status == "stabil_hysteresis"
        assert ("canClimate", "Reduce") in action_names(action_map)


class TestHumidityHysteresis:
    @pytest.mark.asyncio
    async def test_humidify_starts_below_min(self):
        actions, store = make_actions(humidity=49.0, capabilities=make_caps())
        action_map, status = await actions.control_humidity_closed(store.get("capabilities"))
        assert status == "befeuchten"
        assert ("canHumidify", "Increase") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_humidify_keeps_running_inside_band(self):
        actions, store = make_actions(humidity=51.0, capabilities=make_caps(humidify=True))
        action_map, status = await actions.control_humidity_closed(store.get("capabilities"))
        assert status == "stabil"
        assert action_map == []

    @pytest.mark.asyncio
    async def test_humidify_stops_above_hysteresis(self):
        actions, store = make_actions(humidity=52.1, capabilities=make_caps(humidify=True))
        action_map, status = await actions.control_humidity_closed(store.get("capabilities"))
        assert status == "stabil_hysteresis"
        assert ("canHumidify", "Reduce") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_dehumidify_starts_above_max(self):
        actions, store = make_actions(humidity=71.0, capabilities=make_caps())
        action_map, status = await actions.control_humidity_closed(store.get("capabilities"))
        assert status == "entfeuchten"
        assert ("canDehumidify", "Increase") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_dehumidify_keeps_running_inside_band(self):
        actions, store = make_actions(humidity=68.5, capabilities=make_caps(dehumidify=True))
        action_map, status = await actions.control_humidity_closed(store.get("capabilities"))
        assert status == "stabil"
        assert action_map == []

    @pytest.mark.asyncio
    async def test_dehumidify_stops_below_hysteresis(self):
        actions, store = make_actions(humidity=67.9, capabilities=make_caps(dehumidify=True))
        action_map, status = await actions.control_humidity_closed(store.get("capabilities"))
        assert status == "stabil_hysteresis"
        assert ("canDehumidify", "Reduce") in action_names(action_map)

    @pytest.mark.asyncio
    async def test_humidity_hysteresis_read_from_datastore(self):
        buffers = dict(DEFAULT_BUFFERS, closedHumHysteresis=4.0)
        actions, store = make_actions(
            humidity=66.5, buffers=buffers, capabilities=make_caps(dehumidify=True)
        )
        action_map, _ = await actions.control_humidity_closed(store.get("capabilities"))
        assert action_map == []  # 66.5 >= 70 - 4 -> keep running

        actions, store = make_actions(
            humidity=65.9, buffers=buffers, capabilities=make_caps(dehumidify=True)
        )
        action_map, _ = await actions.control_humidity_closed(store.get("capabilities"))
        assert ("canDehumidify", "Reduce") in action_names(action_map)


class TestClosedDeadbandStop:
    @pytest.mark.asyncio
    async def test_stop_runs_inside_closed_deadband(self):
        executed = []

        class MockActionManager:
            async def checkLimitsAndPublicateNoVPD(self, action_map):
                executed.extend(action_map)

        actions, store = make_actions(
            temperature=24.1,  # midpoint 24.0, deadband 0.5 -> inside deadband
            capabilities=make_caps(cool=True),
            action_manager=MockActionManager(),
        )
        await actions.execute_closed_environment_cycle(store.get("capabilities"))

        assert ("canCool", "Reduce") in action_names(executed)
