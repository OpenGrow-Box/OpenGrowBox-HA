"""
OpenGrowBox VPD Actions Module

Handles VPD (Vapor Pressure Deficit) response actions for device control.
Manages increase, reduce, and fine-tune operations for VPD control with
and without dampening logic.
"""

import logging
from typing import TYPE_CHECKING, Any, Dict

from ..data.OGBParams.OGBParams import DEFAULT_BUFFERS
from ..managers.OGBActionManager import OGBActionManager

if TYPE_CHECKING:
    from ..OGB import OpenGrowBox

_LOGGER = logging.getLogger(__name__)


class OGBVPDActions:
    """
    VPD action management for OpenGrowBox.

    Handles all VPD-related device control actions including:
    - VPD increase/reduce operations
    - Fine-tuning VPD values
    - Dampening-aware VPD control
    - Buffer-aware temperature control
    """

    def __init__(self, ogb: "OpenGrowBox"):
        """
        Initialize VPD actions.

        Args:
            ogb: Reference to the parent OpenGrowBox instance
        """
        self.ogb = ogb
        self.action_manager: OGBActionManager = ogb.actionManager

    def _is_light_on(self) -> bool:
        """Return True only when plant day/light is active."""
        return bool(self.ogb.dataStore.getDeep("isPlantDay.islightON", False))

    def _calculate_dynamic_priority(self, deviation: float, is_weighted: bool = False) -> str:
        """
        Berechnet Priorität basierend auf (gewichteter) Abweichung.
        
        Args:
            deviation: Absolute Abweichung (oder gewichtete Abweichung wenn ownWeights aktiv)
            is_weighted: True wenn ownWeights aktiv sind
            
        Returns:
            Priorität: "emergency", "high", "medium", "low"
        """
        if is_weighted:
            # Mit Own Weights: Gewichtete Abweichung bestimmt Priorität
            if deviation >= 8.0:
                return "emergency"
            elif deviation >= 5.0:
                return "high"
            elif deviation >= 2.0:
                return "medium"
            else:
                return "low"
        else:
            # Ohne Own Weights: Reale Abweichung bestimmt Priorität
            if deviation >= 3.0:
                return "high"
            elif deviation >= 1.0:
                return "medium"
            else:
                return "low"

    def _action_exists(self, action_map, capability, action):
        """
        Prüft ob eine Action mit gegebener capability und action bereits existiert.
        Verhindert Duplikate wenn mehrere Logiken dieselbe Action erstellen.
        """
        for a in action_map:
            if getattr(a, 'capability', '') == capability and getattr(a, 'action', '') == action:
                return True
        return False

    def _has_opposite_action(self, action_map, capability, action):
        """
        Prüft ob eine entgegengesetzte Action für dieselbe Capability existiert.
        z.B. canHeat Reduce wenn canHeat Increase geprüft wird.
        """
        opposites = {"Increase": "Reduce", "Reduce": "Increase", "Eval": None}
        opposite = opposites.get(action)
        if not opposite:
            return False
        for a in action_map:
            if getattr(a, 'capability', '') == capability and getattr(a, 'action', '') == opposite:
                return True
        return False

    def _remove_opposite_actions(self, action_map, capability, action):
        """
        Entfernt entgegengesetzte Actions für eine Capability aus dem action_map.
        Gibt die bereinigte Liste zurück.
        """
        opposites = {"Increase": "Reduce", "Reduce": "Increase", "Eval": None}
        opposite = opposites.get(action)
        if not opposite:
            return action_map
        filtered = []
        removed = []
        for a in action_map:
            if getattr(a, 'capability', '') == capability and getattr(a, 'action', '') == opposite:
                removed.append(a)
            else:
                filtered.append(a)
        if removed:
            _LOGGER.debug(
                f"{self.ogb.room}: Removed conflicting {capability} {opposite} action(s) "
                f"in favor of {action} (Bounds safety override)"
            )
        return filtered

    def _add_bounds_correction_actions(self, action_map, capabilities, context=""):
        """
        Prüft Temp/Humidity Bounds und fügt Korrektur-Actions hinzu.
        BEACHTET ownWeights für dynamische Priorisierung!
        Verhindert Duplikate: Prüft ob Action bereits in action_map existiert.
        Safety-Override: Wenn entgegengesetzte VPD-Action existiert, wird diese
        entfernt und die Bounds-Action gewinnt (physikalische Limits > VPD-Optimierung).
        """
        current_temp = self.ogb.dataStore.getDeep("tentData.temperature")
        current_hum = self.ogb.dataStore.getDeep("tentData.humidity")
        min_temp = self.ogb.dataStore.getDeep("tentData.minTemp")
        max_temp = self.ogb.dataStore.getDeep("tentData.maxTemp")
        min_hum = self.ogb.dataStore.getDeep("tentData.minHumidity")
        max_hum = self.ogb.dataStore.getDeep("tentData.maxHumidity")
        
        # Prüfe ob ownWeights aktiv
        own_weights = self.ogb.dataStore.getDeep("controlOptions.ownWeights", False)
        
        # Hysterese-Puffer (Konfiguration, keine Hartcodierung)
        buffers = self.ogb.dataStore.getDeep("controlOptionData.buffers") or {}
        TEMP_BUFFER = float(
            buffers.get("vpdPerfectionTempBuffer", DEFAULT_BUFFERS["vpdPerfectionTempBuffer"])
        )
        HUM_BUFFER = float(
            buffers.get("vpdPerfectionHumBuffer", DEFAULT_BUFFERS["vpdPerfectionHumBuffer"])
        )

        # A buffer wider than half the band would move the low threshold above
        # the high threshold, so heating and cooling could fire in the same
        # cycle. Clamp it to half the band (same safety rule as the closed
        # environment hysteresis).
        if min_temp is not None and max_temp is not None:
            max_temp_buffer = max(0.0, (float(max_temp) - float(min_temp)) / 2.0)
            if TEMP_BUFFER > max_temp_buffer:
                _LOGGER.warning(
                    f"{self.ogb.room}: vpdPerfectionTempBuffer {TEMP_BUFFER} exceeds "
                    f"half the temperature band ({max_temp_buffer}); clamping"
                )
                TEMP_BUFFER = max_temp_buffer
        if min_hum is not None and max_hum is not None:
            max_hum_buffer = max(0.0, (float(max_hum) - float(min_hum)) / 2.0)
            if HUM_BUFFER > max_hum_buffer:
                _LOGGER.warning(
                    f"{self.ogb.room}: vpdPerfectionHumBuffer {HUM_BUFFER} exceeds "
                    f"half the humidity band ({max_hum_buffer}); clamping"
                )
                HUM_BUFFER = max_hum_buffer

        # Effektive Schwellen (das ist der Wert, der wirklich verglichen wird)
        temp_low_threshold = min_temp + TEMP_BUFFER if min_temp is not None else None
        temp_high_threshold = max_temp - TEMP_BUFFER if max_temp is not None else None
        hum_low_threshold = min_hum + HUM_BUFFER if min_hum is not None else None
        hum_high_threshold = max_hum - HUM_BUFFER if max_hum is not None else None

        correction_actions = []
        
        # Berechne gewichtete Abweichungen wenn ownWeights aktiv
        if own_weights:
            temp_weight = self.ogb.dataStore.getDeep("controlOptionData.weights.temp", 1.0)
            hum_weight = self.ogb.dataStore.getDeep("controlOptionData.weights.hum", 1.0)
            
            # Target ist der Mittelwert zwischen Min und Max
            target_temp = (min_temp + max_temp) / 2 if min_temp is not None and max_temp is not None else None
            target_hum = (min_hum + max_hum) / 2 if min_hum is not None and max_hum is not None else None
            
            # Abweichung ist der Abstand vom Target (nicht vom Limit!)
            temp_dev = abs(current_temp - target_temp) if current_temp is not None and target_temp is not None else 0
            hum_dev = abs(current_hum - target_hum) if current_hum is not None and target_hum is not None else 0
            
            weighted_temp_dev = temp_dev * temp_weight
            weighted_hum_dev = hum_dev * hum_weight
        else:
            weighted_temp_dev = 0
            weighted_hum_dev = 0
        
        # Temp zu niedrig
        if current_temp is not None and min_temp is not None:
            if current_temp < temp_low_threshold:
                if own_weights:
                    # Mit Own Weights: Berechne Priorität basierend auf gewichteter Abweichung
                    deviation = weighted_temp_dev
                    priority = self._calculate_dynamic_priority(deviation, True)
                else:
                    # Ohne Own Weights: Berechne Priorität basierend auf realer Abweichung vom Limit
                    deviation = abs(current_temp - min_temp)
                    priority = self._calculate_dynamic_priority(deviation, False)
                
                if capabilities.get("canHeat", {}).get("state", False):
                    if not self._action_exists(action_map, "canHeat", "Increase"):
                        # Safety override: remove opposite VPD action if present
                        action_map = self._remove_opposite_actions(action_map, "canHeat", "Increase")
                        correction_actions.append(self._create_action("canHeat", "Increase", f"{context}Bounds: Temp low ({current_temp:.1f} < {temp_low_threshold:.1f} [min_temp={min_temp}°C, buffer={TEMP_BUFFER}°C])", priority))
        
        # Temp zu hoch
        if current_temp is not None and max_temp is not None:
            if current_temp > temp_high_threshold:
                if own_weights:
                    deviation = weighted_temp_dev
                    priority = self._calculate_dynamic_priority(deviation, True)
                else:
                    deviation = abs(current_temp - max_temp)
                    priority = self._calculate_dynamic_priority(deviation, False)
                
                if capabilities.get("canCool", {}).get("state", False):
                    if not self._action_exists(action_map, "canCool", "Increase"):
                        # Safety override: remove opposite VPD action if present
                        action_map = self._remove_opposite_actions(action_map, "canCool", "Increase")
                        correction_actions.append(self._create_action("canCool", "Increase", f"{context}Bounds: Temp high ({current_temp:.1f} > {temp_high_threshold:.1f} [max_temp={max_temp}°C, buffer={TEMP_BUFFER}°C])", priority))
        
        # Humidity zu niedrig
        if current_hum is not None and min_hum is not None:
            if current_hum < hum_low_threshold:
                if own_weights:
                    deviation = weighted_hum_dev
                    priority = self._calculate_dynamic_priority(deviation, True)
                else:
                    deviation = abs(current_hum - min_hum)
                    priority = self._calculate_dynamic_priority(deviation, False)
                
                if capabilities.get("canHumidify", {}).get("state", False):
                    if not self._action_exists(action_map, "canHumidify", "Increase"):
                        # Safety override: remove opposite VPD action if present
                        action_map = self._remove_opposite_actions(action_map, "canHumidify", "Increase")
                        correction_actions.append(self._create_action("canHumidify", "Increase", f"{context}Bounds: Humidity low ({current_hum:.1f} < {hum_low_threshold:.1f} [min_hum={min_hum}%, buffer={HUM_BUFFER}%])", priority))
        
        # Humidity zu hoch
        if current_hum is not None and max_hum is not None:
            if current_hum > hum_high_threshold:
                if own_weights:
                    deviation = weighted_hum_dev
                    priority = self._calculate_dynamic_priority(deviation, True)
                else:
                    deviation = abs(current_hum - max_hum)
                    priority = self._calculate_dynamic_priority(deviation, False)
                
                if capabilities.get("canDehumidify", {}).get("state", False):
                    if not self._action_exists(action_map, "canDehumidify", "Increase"):
                        # Safety override: remove opposite VPD action if present
                        action_map = self._remove_opposite_actions(action_map, "canDehumidify", "Increase")
                        correction_actions.append(self._create_action("canDehumidify", "Increase", f"{context}Bounds: Humidity high ({current_hum:.1f} > {hum_high_threshold:.1f} [max_hum={max_hum}%, buffer={HUM_BUFFER}%])", priority))
        
        return action_map + correction_actions

    # =================================================================
    # Basic VPD Control Actions
    # =================================================================

    async def increase_vpd(self, capabilities: Dict[str, Any]):
        """
        Increase VPD by adjusting appropriate devices.
        
        STAGED ACTIVATION: Based on VPD deviation magnitude
        - Small deviation (< 0.10): Only 1 device (exhaust)
        - Medium deviation (< 0.20): 2 devices (exhaust + heat)
        - Large deviation (>= 0.20): All devices (original behavior)
        """
        vpd_light_control = self.ogb.dataStore.getDeep("controlOptions.vpdLightControl")
        is_light_on = self._is_light_on()
        action_message = "VPD-Increase Action"
        
        # Calculate deviation for staged activation
        currentVPD = self.ogb.dataStore.getDeep("vpd.current")
        perfectionVPD = self.ogb.dataStore.getDeep("vpd.perfection")
        try:
            deviation = abs(float(currentVPD) - float(perfectionVPD))
        except (TypeError, ValueError):
            deviation = 0.0

        action_map = []

        # STAGED ACTIVATION based on deviation
        if deviation < 0.10:
            # Stage 1: Small deviation - Only most effective device
            _LOGGER.debug(f"{self.ogb.room}: VPD increase - small deviation ({deviation:.3f}), using minimal correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(
                    self._create_action("canExhaust", "Increase", action_message)
                )
        
        elif deviation < 0.20:
            # Stage 2: Medium deviation - Two key devices
            _LOGGER.debug(f"{self.ogb.room}: VPD increase - medium deviation ({deviation:.3f}), using moderate correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(
                    self._create_action("canExhaust", "Increase", action_message)
                )
            if capabilities.get("canHeat", {}).get("state", False):
                action_map.append(
                    self._create_action("canHeat", "Increase", action_message)
                )
        
        else:
            # Stage 3: Large deviation - All devices (original behavior)
            _LOGGER.debug(f"{self.ogb.room}: VPD increase - large deviation ({deviation:.3f}), using full correction")
            # Build action map for VPD increase
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(
                    self._create_action("canExhaust", "Increase", action_message)
                )
            if capabilities.get("canIntake", {}).get("state", False):
                action_map.append(
                    self._create_action("canIntake", "Reduce", action_message)
                )
            if capabilities.get("canVentilate", {}).get("state", False):
                action_map.append(
                    self._create_action("canVentilate", "Increase", action_message)
                )
            if capabilities.get("canHumidify", {}).get("state", False):
                action_map.append(
                    self._create_action("canHumidify", "Reduce", action_message)
                )
            if capabilities.get("canDehumidify", {}).get("state", False):
                action_map.append(
                    self._create_action("canDehumidify", "Increase", action_message)
                )
            if capabilities.get("canHeat", {}).get("state", False):
                action_map.append(
                    self._create_action("canHeat", "Increase", action_message)
                )
            if capabilities.get("canCool", {}).get("state", False):
                action_map.append(self._create_action("canCool", "Reduce", action_message))
            if capabilities.get("canClimate", {}).get("state", False):
                action_map.append(self._create_action("canClimate", "Eval", action_message))
            # CO2-Steuerung ueber zentralen OGBCO2Manager
            co2_actions = await self.ogb.co2_manager.decide_co2_action(
                mode="VPD", 
                capabilities=capabilities
            )
            if co2_actions:
                _LOGGER.debug(f"{self.ogb.room}: Adding {len(co2_actions)} CO2 actions to action_map: {[a.capability + ':' + a.action for a in co2_actions]}")
                action_map.extend(co2_actions)
            else:
                _LOGGER.debug(f"{self.ogb.room}: No CO2 actions to add")

        if vpd_light_control == True and capabilities.get("canLight", {}).get("state", False):
            action_map.append(
                self._create_action("canLight", "Increase", action_message)
            )

        # Bounds-Korrektur hinzufuegen (wie bei VPD Target)
        action_map = self._add_bounds_correction_actions(action_map, capabilities, "Perfection-")

        _LOGGER.debug(f"{self.ogb.room}: Final action_map before checkLimitsAndPublicate: {[a.capability + ':' + a.action for a in action_map]}")
        await self.action_manager.checkLimitsAndPublicate(action_map)

    async def reduce_vpd(self, capabilities: Dict[str, Any]):
        """
        Reduce VPD by adjusting appropriate devices.
        
        STAGED ACTIVATION: Based on VPD deviation magnitude
        - Small deviation (< 0.10): Only 1 device (exhaust)
        - Medium deviation (< 0.20): 2 devices (exhaust + humidifier)
        - Large deviation (>= 0.20): All devices (original behavior)
        """
        vpd_light_control = self.ogb.dataStore.getDeep("controlOptions.vpdLightControl")
        is_light_on = self._is_light_on()
        action_message = "VPD-Reduce Action"
        
        # Calculate deviation for staged activation
        currentVPD = self.ogb.dataStore.getDeep("vpd.current")
        perfectionVPD = self.ogb.dataStore.getDeep("vpd.perfection")
        try:
            deviation = abs(float(currentVPD) - float(perfectionVPD))
        except (TypeError, ValueError):
            deviation = 0.0

        action_map = []

        # STAGED ACTIVATION based on deviation
        if deviation < 0.10:
            # Stage 1: Small deviation - Only most effective device
            _LOGGER.debug(f"{self.ogb.room}: VPD reduce - small deviation ({deviation:.3f}), using minimal correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(
                    self._create_action("canExhaust", "Reduce", action_message)
                )
        
        elif deviation < 0.20:
            # Stage 2: Medium deviation - Two key devices
            _LOGGER.debug(f"{self.ogb.room}: VPD reduce - medium deviation ({deviation:.3f}), using moderate correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(
                    self._create_action("canExhaust", "Reduce", action_message)
                )
            if capabilities.get("canHumidify", {}).get("state", False):
                action_map.append(
                    self._create_action("canHumidify", "Increase", action_message)
                )
        
        else:
            # Stage 3: Large deviation - All devices (original behavior)
            _LOGGER.debug(f"{self.ogb.room}: VPD reduce - large deviation ({deviation:.3f}), using full correction")
            # Build action map for VPD reduction
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(
                    self._create_action("canExhaust", "Reduce", action_message)
                )
            if capabilities.get("canIntake", {}).get("state", False):
                action_map.append(
                    self._create_action("canIntake", "Increase", action_message)
                )
            if capabilities.get("canVentilate", {}).get("state", False):
                action_map.append(
                    self._create_action("canVentilate", "Reduce", action_message)
                )
            if capabilities.get("canHumidify", {}).get("state", False):
                action_map.append(
                    self._create_action("canHumidify", "Increase", action_message)
                )
            if capabilities.get("canDehumidify", {}).get("state", False):
                action_map.append(
                    self._create_action("canDehumidify", "Reduce", action_message)
                )
            if capabilities.get("canHeat", {}).get("state", False):
                action_map.append(self._create_action("canHeat", "Reduce", action_message))
            if capabilities.get("canCool", {}).get("state", False):
                action_map.append(
                    self._create_action("canCool", "Increase", action_message)
                )
            if capabilities.get("canClimate", {}).get("state", False):
                action_map.append(self._create_action("canClimate", "Eval", action_message))
            # CO2-Steuerung ueber zentralen OGBCO2Manager
            co2_actions = await self.ogb.co2_manager.decide_co2_action(
                mode="VPD", 
                capabilities=capabilities
            )
            if co2_actions:
                action_map.extend(co2_actions)

        if vpd_light_control == True and capabilities.get("canLight", {}).get("state", False):
            action_map.append(
                self._create_action("canLight", "Reduce", action_message)
            )

        # Bounds-Korrektur hinzufügen (wie bei VPD Target)
        action_map = self._add_bounds_correction_actions(action_map, capabilities, "Perfection-")

        await self.action_manager.checkLimitsAndPublicate(action_map)

    async def stop_vpd_correction(
        self, capabilities: Dict[str, Any], context: str = "Perfection-"
    ):
        """Stop a running VPD correction after VPD returned into the band.

        Every VPD-controlled device is reduced, then the physical min/max bounds
        corrections are re-added so a device that is still required by the
        plant-stage limits is switched back on in the same cycle.
        """
        action_message = "VPD-Hold Stop Action"
        action_map = []

        for capability in (
            "canExhaust",
            "canIntake",
            "canVentilate",
            "canHumidify",
            "canDehumidify",
            "canHeat",
            "canCool",
        ):
            if capabilities.get(capability, {}).get("state", False):
                action_map.append(
                    self._create_action(capability, "Reduce", action_message)
                )
        if capabilities.get("canClimate", {}).get("state", False):
            action_map.append(
                self._create_action("canClimate", "Reduce", action_message)
            )

        action_map = self._add_bounds_correction_actions(
            action_map, capabilities, context
        )

        if context.startswith("Target"):
            await self.action_manager.checkLimitsAndPublicateTarget(
                action_map, from_deadband_correction=True
            )
        else:
            await self.action_manager.checkLimitsAndPublicate(
                action_map, from_deadband_correction=True
            )

    async def increase_vpd_target(self, capabilities: Dict[str, Any]):
        """Increase VPD for VPD Target mode with staged activation."""
        vpd_light_control = self.ogb.dataStore.getDeep("controlOptions.vpdLightControl")
        is_light_on = self._is_light_on()
        action_message = "VPD-Target Increase Action"

        # Calculate deviation for staged activation
        currentVPD = self.ogb.dataStore.getDeep("vpd.current")
        targetedVPD = self.ogb.dataStore.getDeep("vpd.targeted")
        try:
            deviation = abs(float(currentVPD) - float(targetedVPD))
        except (TypeError, ValueError):
            deviation = 0.0

        action_map = []

        # STAGED ACTIVATION based on deviation
        if deviation < 0.10:
            # Stage 1: Small deviation - Only most effective device
            _LOGGER.debug(f"{self.ogb.room}: VPD target increase - small deviation ({deviation:.3f}), using minimal correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(self._create_action("canExhaust", "Increase", action_message))
        elif deviation < 0.20:
            # Stage 2: Medium deviation - Two key devices
            _LOGGER.debug(f"{self.ogb.room}: VPD target increase - medium deviation ({deviation:.3f}), using moderate correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(self._create_action("canExhaust", "Increase", action_message))
            if capabilities.get("canHeat", {}).get("state", False):
                action_map.append(self._create_action("canHeat", "Increase", action_message))
        else:
            # Stage 3: Large deviation - All devices (original behavior)
            _LOGGER.debug(f"{self.ogb.room}: VPD target increase - large deviation ({deviation:.3f}), using full correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(self._create_action("canExhaust", "Increase", action_message))
            if capabilities.get("canIntake", {}).get("state", False):
                action_map.append(self._create_action("canIntake", "Reduce", action_message))
            if capabilities.get("canVentilate", {}).get("state", False):
                action_map.append(self._create_action("canVentilate", "Increase", action_message))
            if capabilities.get("canHumidify", {}).get("state", False):
                action_map.append(self._create_action("canHumidify", "Reduce", action_message))
            if capabilities.get("canDehumidify", {}).get("state", False):
                action_map.append(self._create_action("canDehumidify", "Increase", action_message))
            if capabilities.get("canHeat", {}).get("state", False):
                action_map.append(self._create_action("canHeat", "Increase", action_message))
            if capabilities.get("canCool", {}).get("state", False):
                action_map.append(self._create_action("canCool", "Reduce", action_message))
            if capabilities.get("canClimate", {}).get("state", False):
                action_map.append(self._create_action("canClimate", "Eval", action_message))

            # CO2-Steuerung ueber zentralen OGBCO2Manager
            co2_actions = await self.ogb.co2_manager.decide_co2_action(
                mode="VPD", 
                capabilities=capabilities
            )
            if co2_actions:
                action_map.extend(co2_actions)

        if vpd_light_control is True and capabilities.get("canLight", {}).get("state", False):
            action_map.append(self._create_action("canLight", "Increase", action_message))

        # Bounds-Korrektur hinzufügen
        action_map = self._add_bounds_correction_actions(action_map, capabilities, "Target-")

        await self.action_manager.checkLimitsAndPublicateTarget(action_map)

    async def reduce_vpd_target(self, capabilities: Dict[str, Any]):
        """Reduce VPD for VPD Target mode with staged activation."""
        vpd_light_control = self.ogb.dataStore.getDeep("controlOptions.vpdLightControl")
        is_light_on = self._is_light_on()
        action_message = "VPD-Target Reduce Action"

        # Calculate deviation for staged activation
        currentVPD = self.ogb.dataStore.getDeep("vpd.current")
        targetedVPD = self.ogb.dataStore.getDeep("vpd.targeted")
        try:
            deviation = abs(float(currentVPD) - float(targetedVPD))
        except (TypeError, ValueError):
            deviation = 0.0

        action_map = []

        # STAGED ACTIVATION based on deviation
        if deviation < 0.10:
            # Stage 1: Small deviation - Only most effective device
            _LOGGER.debug(f"{self.ogb.room}: VPD target reduce - small deviation ({deviation:.3f}), using minimal correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(self._create_action("canExhaust", "Reduce", action_message))
        elif deviation < 0.20:
            # Stage 2: Medium deviation - Two key devices
            _LOGGER.debug(f"{self.ogb.room}: VPD target reduce - medium deviation ({deviation:.3f}), using moderate correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(self._create_action("canExhaust", "Reduce", action_message))
            if capabilities.get("canHumidify", {}).get("state", False):
                action_map.append(self._create_action("canHumidify", "Increase", action_message))
        else:
            # Stage 3: Large deviation - All devices (original behavior)
            _LOGGER.debug(f"{self.ogb.room}: VPD target reduce - large deviation ({deviation:.3f}), using full correction")
            if capabilities.get("canExhaust", {}).get("state", False):
                action_map.append(self._create_action("canExhaust", "Reduce", action_message))
            if capabilities.get("canIntake", {}).get("state", False):
                action_map.append(self._create_action("canIntake", "Increase", action_message))
            if capabilities.get("canVentilate", {}).get("state", False):
                action_map.append(self._create_action("canVentilate", "Reduce", action_message))
            if capabilities.get("canHumidify", {}).get("state", False):
                action_map.append(self._create_action("canHumidify", "Increase", action_message))
            if capabilities.get("canDehumidify", {}).get("state", False):
                action_map.append(self._create_action("canDehumidify", "Reduce", action_message))
            if capabilities.get("canHeat", {}).get("state", False):
                action_map.append(self._create_action("canHeat", "Reduce", action_message))
            if capabilities.get("canCool", {}).get("state", False):
                action_map.append(
                    self._create_action("canCool", "Increase", action_message)
                )
            if capabilities.get("canClimate", {}).get("state", False):
                action_map.append(self._create_action("canClimate", "Eval", action_message))

            # CO2-Steuerung ueber zentralen OGBCO2Manager
            co2_actions = await self.ogb.co2_manager.decide_co2_action(
                mode="VPD", 
                capabilities=capabilities
            )
            if co2_actions:
                action_map.extend(co2_actions)

        if vpd_light_control is True and capabilities.get("canLight", {}).get("state", False):
            action_map.append(self._create_action("canLight", "Reduce", action_message))

        # Bounds-Korrektur hinzufügen
        action_map = self._add_bounds_correction_actions(action_map, capabilities, "Target-")

        await self.action_manager.checkLimitsAndPublicateTarget(action_map)

    async def fine_tune_vpd(self, capabilities: Dict[str, Any]):
        """
        Fine-tune VPD to reach target value.

        Args:
            capabilities: Device capabilities and states
        """
        # Get current VPD values
        current_vpd = self.ogb.dataStore.getDeep("vpd.current")
        perfection_vpd = self.ogb.dataStore.getDeep("vpd.perfection")

        # Validate VPD values before calculation
        if current_vpd is None or perfection_vpd is None:
            _LOGGER.warning(f"{self.ogb.room}: VPD values not available for fine-tuning (current={current_vpd}, perfect={perfection_vpd})")
            return

        try:
            current_vpd = float(current_vpd)
            perfection_vpd = float(perfection_vpd)
        except (TypeError, ValueError):
            _LOGGER.warning(
                f"{self.ogb.room}: Invalid VPD values for fine-tuning "
                f"(current={current_vpd}, perfect={perfection_vpd})"
            )
            return

        # Calculate delta and round to two decimal places
        delta = round(perfection_vpd - current_vpd, 2)

        if delta > 0:
            _LOGGER.debug(f"Fine-tuning: {self.ogb.room} Increasing VPD by {delta}.")
            await self.increase_vpd(capabilities)
        elif delta < 0:
            _LOGGER.debug(f"Fine-tuning: {self.ogb.room} Reducing VPD by {-delta}.")
            await self.reduce_vpd(capabilities)

    async def fine_tune_vpd_target(self, capabilities: Dict[str, Any]):
        """Fine-tune VPD for VPD Target mode."""
        current_vpd = self.ogb.dataStore.getDeep("vpd.current")
        targeted_vpd = self.ogb.dataStore.getDeep("vpd.targeted")

        if current_vpd is None or targeted_vpd is None:
            _LOGGER.warning(f"{self.ogb.room}: VPD Target values missing for fine-tuning")
            return

        try:
            current_vpd = float(current_vpd)
            targeted_vpd = float(targeted_vpd)
        except (TypeError, ValueError):
            _LOGGER.warning(
                f"{self.ogb.room}: Invalid VPD Target values for fine-tuning "
                f"(current={current_vpd}, targeted={targeted_vpd})"
            )
            return

        delta = round(targeted_vpd - current_vpd, 2)

        if delta > 0:
            await self.increase_vpd_target(capabilities)
        elif delta < 0:
            await self.reduce_vpd_target(capabilities)

    # =================================================================
    # VPD Control with Dampening
    # =================================================================

    async def increase_vpd_damping(self, capabilities: Dict[str, Any]):
        """
        Increase VPD with dampening and buffer checks.

        Args:
            capabilities: Device capabilities and states
        """
        vpd_light_control = self.ogb.dataStore.getDeep("controlOptions.vpdLightControl")
        action_message = "VPD-Increase Action"

        action_map = []

        # Build action map with buffer checks
        if capabilities.get("canExhaust", {}).get("state", False):
            action_map.append(
                self._create_action("canExhaust", "Increase", action_message)
            )
        if capabilities.get("canIntake", {}).get("state", False):
            action_map.append(
                self._create_action("canIntake", "Reduce", action_message)
            )
        if capabilities.get("canVentilate", {}).get("state", False):
            action_map.append(
                self._create_action("canVentilate", "Increase", action_message)
            )
        if capabilities.get("canHumidify", {}).get("state", False):
            action_map.append(
                self._create_action("canHumidify", "Reduce", action_message)
            )
        if capabilities.get("canDehumidify", {}).get("state", False):
            action_map.append(
                self._create_action("canDehumidify", "Increase", action_message)
            )
        if capabilities.get("canHeat", {}).get("state", False):
            action_map.append(
                self._create_action("canHeat", "Increase", action_message)
            )
        if capabilities.get("canCool", {}).get("state", False):
            action_map.append(self._create_action("canCool", "Reduce", action_message))
        if capabilities.get("canClimate", {}).get("state", False):
            action_map.append(self._create_action("canClimate", "Eval", action_message))
        # CO2-Steuerung ueber zentralen OGBCO2Manager
        co2_actions = await self.ogb.co2_manager.decide_co2_action(
            mode="VPD", 
            capabilities=capabilities
        )
        if co2_actions:
            action_map.extend(co2_actions)

        if vpd_light_control == True:
            if capabilities.get("canLight", {}).get("state", False):
                action_map.append(
                    self._create_action("canLight", "Increase", action_message)
                )

        await self.action_manager.checkLimitsAndPublicateWithDampening(action_map)

    async def reduce_vpd_damping(self, capabilities: Dict[str, Any]):
        """
        Reduce VPD with dampening.

        Args:
            capabilities: Device capabilities and states
        """
        vpd_light_control = self.ogb.dataStore.getDeep("controlOptions.vpdLightControl")
        action_message = "VPD-Reduce Action"

        action_map = []

        # Build action map for VPD reduction with dampening
        if capabilities.get("canExhaust", {}).get("state", False):
            action_map.append(
                self._create_action("canExhaust", "Reduce", action_message)
            )
        if capabilities.get("canIntake", {}).get("state", False):
            action_map.append(
                self._create_action("canIntake", "Increase", action_message)
            )
        if capabilities.get("canVentilate", {}).get("state", False):
            action_map.append(
                self._create_action("canVentilate", "Reduce", action_message)
            )
        if capabilities.get("canHumidify", {}).get("state", False):
            action_map.append(
                self._create_action("canHumidify", "Increase", action_message)
            )
        if capabilities.get("canDehumidify", {}).get("state", False):
            action_map.append(
                self._create_action("canDehumidify", "Reduce", action_message)
            )
        if capabilities.get("canHeat", {}).get("state", False):
            action_map.append(self._create_action("canHeat", "Reduce", action_message))
        if capabilities.get("canCool", {}).get("state", False):
            action_map.append(
                self._create_action("canCool", "Increase", action_message)
            )
        if capabilities.get("canClimate", {}).get("state", False):
            action_map.append(self._create_action("canClimate", "Eval", action_message))
        # CO2-Steuerung ueber zentralen OGBCO2Manager
        co2_actions = await self.ogb.co2_manager.decide_co2_action(
            mode="VPD", 
            capabilities=capabilities
        )
        if co2_actions:
            action_map.extend(co2_actions)

        if vpd_light_control == True:
            if capabilities.get("canLight", {}).get("state", False):
                action_map.append(
                    self._create_action("canLight", "Reduce", action_message)
                )

        await self.action_manager.checkLimitsAndPublicateWithDampening(action_map)

    async def fine_tune_vpd_damping(self, capabilities: Dict[str, Any]):
        """
        Fine-tune VPD with dampening to reach target value.

        Args:
            capabilities: Device capabilities and states
        """
        # Get current VPD values
        current_vpd = self.ogb.dataStore.getDeep("vpd.current")
        perfection_vpd = self.ogb.dataStore.getDeep("vpd.perfection")

        # Validate VPD values before calculation (Bug #2 fix)
        if current_vpd is None or perfection_vpd is None:
            _LOGGER.warning(f"{self.ogb.room}: VPD values not available for fine-tuning (current={current_vpd}, perfect={perfection_vpd})")
            return

        # Calculate delta and round to two decimal places
        delta = round(perfection_vpd - current_vpd, 2)

        if delta > 0:
            _LOGGER.debug(f"Fine-tuning: {self.ogb.room} Increasing VPD by {delta}.")
            await self.increase_vpd_damping(capabilities)
        elif delta < 0:
            _LOGGER.debug(f"Fine-tuning: {self.ogb.room} Reducing VPD by {-delta}.")
            await self.reduce_vpd_damping(capabilities)

    # =================================================================
    # Helper Methods
    # =================================================================

    def _create_action(self, capability: str, action: str, message: str, priority: str = ""):
        """
        Create an action publication with optional priority.

        Args:
            capability: Device capability
            action: Action to perform
            message: Action message
            priority: Action priority (optional)

        Returns:
            Action publication object
        """
        from ..data.OGBDataClasses.OGBPublications import OGBActionPublication

        return OGBActionPublication(
            capability=capability,
            action=action,
            Name=self.ogb.room,
            message=message,
            priority=priority,
        )

    def _is_humidity_critical(self, tent_data: dict) -> bool:
        """Check if humidity is at critical level requiring emergency override.
        
        Critical means:
        - humidity >= maxHumidity (too wet - mold risk)
        - humidity <= minHumidity (too dry)
        """
        current_hum = tent_data.get("humidity")
        max_hum = tent_data.get("maxHumidity")
        min_hum = tent_data.get("minHumidity")

        if current_hum is None:
            return False

        current_hum_float = float(current_hum)

        is_critical_over_max = (
            max_hum is not None
            and current_hum_float >= float(max_hum)
        )

        is_critical_under_min = (
            min_hum is not None
            and current_hum_float <= float(min_hum)
        )

        return is_critical_over_max or is_critical_under_min

    def get_vpd_action_status(self) -> Dict[str, Any]:
        """
        Get VPD action status information.

        Returns:
            Dictionary with VPD action status
        """
        mode = self.ogb.dataStore.get("tentMode")
        if mode == "VPD Target":
            target_vpd = self.ogb.dataStore.getDeep("vpd.targeted")
        elif mode == "VPD Perfection":
            target_vpd = self.ogb.dataStore.getDeep("vpd.perfection")
        else:
            target_vpd = None

        return {
            "room": self.ogb.room,
            "current_vpd": self.ogb.dataStore.getDeep("vpd.current"),
            "target_vpd": target_vpd,
            "targeted_vpd": self.ogb.dataStore.getDeep("vpd.targeted"),
            "targeted_vpd_min": self.ogb.dataStore.getDeep("vpd.targetedMin"),
            "targeted_vpd_max": self.ogb.dataStore.getDeep("vpd.targetedMax"),
            "perfection_vpd": self.ogb.dataStore.getDeep("vpd.perfection"),
            "vpd_light_control": self.ogb.dataStore.getDeep(
                "controlOptions.vpdLightControl"
            ),
            "dampening_active": self.ogb.dataStore.getDeep(
                "controlOptions.vpdDeviceDampening"
            ),
        }
