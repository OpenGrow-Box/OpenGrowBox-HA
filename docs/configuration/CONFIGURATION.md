# OpenGrowBox Configuration Guide

## Quick Start (5 minutes)

OpenGrowBox uses a simple integration-based setup. One integration creates one complete grow room area. OpenGrowBox requires logger diagnostics and Home Assistant history support in `configuration.yaml`; this does not require `default_config:`. If `default_config:` is already present, it satisfies the history requirement. For custom icons on Home Assistant's default dashboard, OpenGrowBox can also add its frontend icon module when automatic configuration updates are enabled. The setup flow blocks on missing logger/history YAML, but not on the icon module.

## Step 1: Install Integration

### Method A: HACS Installation (Recommended)
1. Open Home Assistant
2. Navigate to **HACS** → **Integrations**
3. Click **Explore & Download Repositories**
4. Search for "**OpenGrowBox**"
5. Click **Download** → **Install**
6. Click **Restart** to restart Home Assistant

### Method B: Manual Download
1. Download latest release from [OpenGrowBox GitHub](https://github.com/your-repo/OpenGrowBox)
2. Extract to `/config/custom_components/opengrowbox/`
3. Restart Home Assistant

## Step 2: Add Integration

1. Open Home Assistant
2. Navigate to **Settings** → **Devices & Services** → **Integrations**
3. Click **+ Add Integration**
4. Search for "**OpenGrowBox**"
5. Click **OpenGrowBox**
6. Follow setup wizard

## Step 3: Configure Room

**One Integration = One Complete Room**

### Basic Room Setup
```
Room Name: My Grow Room          # Your room name
Controller IP: 192.168.1.100    # OGB controller address
Controller Port: 80              # Usually 80
Room Icon: mdi:leaf              # Optional room icon
```

### Automatic Device Management
**OpenGrowBox handles everything automatically:**

✅ **Creates room/area** in Home Assistant  
✅ **Discovers all connected devices**  
✅ **Proper naming and labeling**  
✅ **Organizes devices by room**  
✅ **Sets up sensors and controls**  
✅ **No manual device management needed**

## Step 4: Plant Setup

### Plant Configuration (Web Interface)
After integration is added, access the OpenGrowBox configuration through:

- **Home Assistant → Integrations → OpenGrowBox → Configure**
- **Or directly through any OGB device card**

### Basic Settings
```
Plant Type: Cannabis                # Dropdown: Cannabis, Tomato, Pepper, Lettuce
Growth Stage: EarlyVeg             # Auto-detected with visual indicators
Plant Count: 4                    # Number of plants in room
Container Size: 50L               # Growing container size
```

### Growth Stage Visual Indicators
- **Germination** 🌱 - Seed starting
- **EarlyVeg** 🌿 - Early vegetation  
- **MidVeg** 🌿 - Mid vegetation
- **LateVeg** 🌿 - Late vegetation
- **EarlyFlower** 🌻 - Early flowering
- **MidFlower** 🌺 - Mid flowering
- **LateFlower** 🌺 - Late flowering

## What OpenGrowBox Does Automatically

### Room Organization
```
Your Room Name/
├── Light Controls/
│   ├── Main Light (devmainlight)
│   ├── UV Light (devuvlight)
│   ├── Far Red Light (devfarredlight)
│   ├── Blue Spectrum (devbluelight)
│   └── Red Spectrum (devredlight)
├── Environmental Controls/
│   ├── Exhaust Fan (devexhaustfan)
│   ├── Intake Fan (devintakefan)
│   ├── Ventilation (devventilationfan)
│   ├── Humidifier (devhumidifier)
│   ├── Dehumidifier (devdehumidifier)
│   ├── Heater (devheater)
│   └── CO2 Controller (devco2controller)
├── Environmental Sensors/
│   ├── Temperature (devtempsensor)
│   ├── Humidity (devhumiditysensor)
│   ├── VPD (devvpdsensor)
│   └── CO2 (devco2sensor)
└── Hydroponics/
    ├── Water Pump (devpump)
    ├── EC Sensor (devecsensor)
    ├── pH Sensor (devphsensor)
    └── Water Level Sensor (devwaterlevelsensor)
```

### Device Naming Convention
- **Auto-discovery:** All devices found automatically
- **Consistent naming:** dev[device_name] format
- **Room assignment:** All devices automatically assigned to your room
- **Entity organization:** Sensors, switches, numbers properly categorized
- **Friendly names:** Auto-generated for dashboard display

### Labels vs Entity Names (Sensor Types)

A **label** describes a *device* (`Humidifier`, `Befeuchter`), while the sensor
type of an individual entity is taken from the **entity itself**.

Resolution order for a sensor's type:

1. The entity's own id (`sensor.x_humidity` → humidity)
2. Entity-scoped labels
3. Device-scoped labels — **last resort only**

This order matters because every entity of a humidifier would otherwise inherit
the `humidity` type from its device label, including pure metering entities. A
Tasmota plug labelled `Humidifier` reports `today/s_consumption`,
`this_month/s_consumption` and `signal_level`; these resolve to `energy` and
`water_level` and are **never** treated as air readings.

**Metric entities are excluded from the air context and therefore from VPD.**
Entities whose id contains a metering or diagnostic token — energy, power,
consumption, voltage, current, signal, rssi, level, brightness, uptime, duration,
counter, status, mode, cost, tariff — are moved to the `other` context. This
covers English and German terms (`verbrauch`, `leistung`, `energie`, `spannung`,
`strom`, `laufzeit`, `zähler`).

An explicit climate token always wins, so a device whose *name* contains such a
word (`power_tent_temperature`) is still recognised as a temperature sensor.

If you see a warning like:

```text
⚠️ sensor.x_today/s_consumption (energy) lag im air-Kontext, ist aber keine Klimagröße -> nach 'other' verschoben
```

that entity was being used for VPD before; the message confirms it is now
excluded. Only real air temperature and humidity sensors should appear in the
air context.

## Web Interface Access

### Configuration Options
Access through any of these methods:

1. **Home Assistant:** Settings → Integrations → OpenGrowBox → Configure
2. **Device Cards:** Click any OpenGrowBox device → Configure
3. **Service Calls:** Developer Tools → Services → OpenGrowBox

### Main Configuration Tabs

**Environmental Control**
- Temperature targets and limits
- Humidity targets and limits  
- VPD (Vapor Pressure Deficit) control
- CO2 enrichment settings
- Safety limits and emergency stops
- **Night Set Control**: Separate night-time temperature, humidity and VPD targets

**Lighting Control**
- Automatic sunrise/sunset transitions
- Spectrum control (blue, red, UV, far-red)
- Intensity and DLI (Daily Light Integral) management
- Photoperiod control

**Hydroponics**
- Automated watering schedules
- Nutrient mixing (EC/pH control)
- Drainage systems
- Monitoring and alerts

**Notifications**
- Alert levels and channels
- Quiet hours
- Mobile notifications
- Webhook integration

## Common Setup Issues

### Problem: Integration not showing up
**Solution:** 
- Ensure restart completed after installation
- Check HACS updates and restart again
- Verify `/config/custom_components/opengrowbox/` folder exists

### Problem: Devices not discovered
**Solution:**
- Verify OGB controller is powered and on network
- Check IP address and port accessibility
- Restart OGB controller and Home Assistant

### Problem: Devices in wrong room
**Solution:**
- This should never happen - OGB handles room assignment
- If it occurs, delete and re-add integration

### Problem: No control options showing
**Solution:**
- Navigate to device card in Home Assistant
- Click "Configure" 
- Check integration is fully loaded (no integration errors)

### Problem: Sensor values not updating
**Solution:**
- Check network connectivity to OGB controller
- Verify OGB firmware is up to date
- Check Home Assistant logs for connection errors

## Advanced Settings (Optional)

All advanced settings are available through the web interface:

### Custom Plant Profiles
- Save specific settings for different plant types
- Upload custom environmental targets
- Create custom growth stage profiles

### Automation Rules
- Environmental response automation
- Backup and restore settings
- Schedule-based adjustments

### Night Set Control

When enabled, OpenGrowBox switches to separate temperature, humidity and VPD
targets during the dark phase. This is useful because plants typically need
lower temperature, slightly higher humidity and a lower VPD at night.

#### Required Select Entity

- `OGB_NightSet_Control_<room>` (`select.ogb_nightset_control_<room>`)  
  Enable (`YES`) or disable (`NO`) night set control. Default is `NO`.

#### Number Entities (only stored when Night Set Control is enabled)

- `OGB_NightMinTemp_<room>` (`number.ogb_nightmintemp_<room>`)  
  Minimum temperature target during night.
- `OGB_NightMaxTemp_<room>` (`number.ogb_nightmaxtemp_<room>`)  
  Maximum temperature target during night.
- `OGB_NightMinHum_<room>` (`number.ogb_nightminhum_<room>`)  
  Minimum humidity target during night.
- `OGB_NightMaxHum_<room>` (`number.ogb_nightmaxhum_<room>`)  
  Maximum humidity target during night.
- `OGB_NightVPD_<room>` (`number.ogb_nightvpd_<room>`)  
  VPD target used at night when Tent Mode is set to `VPD Target`.

#### How it works

- Day values are kept in `controlOptionData.minmax` and `vpd.targeted`.
- Night values are stored in `controlOptionData.nightMinmax` and `vpd.NightVPD`.
- When the light turns off and Night Set Control is enabled, the active limits
  in `tentData` and the VPD Target are automatically switched to the night values.
- When the light turns on again, the previous day values are restored.
- Plant stages also provide default night values (`nightMinTemp`, `nightMaxTemp`,
  `nightMinHumidity`, `nightMaxHumidity`, `nightVpdRange`) which populate these
  setters automatically.

### Environment Guard (Advanced)

OpenGrowBox can automatically suppress air-exchange actions when ambient/outside
air is too cold or too humid for the room's current range. This avoids cold or
clammy air entering the tent and stress from a single exchange action.

Guarded capabilities: `canExhaust`, `canIntake`, `canWindow`. `canVentilate` is
intentionally **not** guarded, since it routes air through a climate device.

Optional tunables (stored in `controlOptions`):

- `environmentGuardAmbientDelta` (default `1.2` C)
- `environmentGuardMinMargin` (default `0.8` C)
- `environmentGuardHumidityDelta` (default `15` %RH)
- `environmentGuardHumidityMargin` (default `5` %RH)
- `environmentGuardWindowMinutes` (default `30`)
- `environmentGuardLockMinutes` (default `60`)
- `environmentGuardUnlockMargin` (default `1.2` C)

Runtime state is stored in `safety.environmentGuard` and includes block count,
lock timeout, and last decision metadata for troubleshooting.

#### Absolute Mold Hygiene Limit

Independently of the configured `maxHumidity`, humidity at or above **80 %RH**
(`MOLD_RISK_HUMIDITY`, not configurable) is treated as a mold hygiene risk.

- The humidity risk outranks the temperature risk, so cold but very humid air is
  still rejected.
- At or above the limit, guarded air-exchange actions are allowed so humidity can
  be brought down.
- An active guard lock is released while the humidity allow reason is active.
- At or above `maxHumidity`, the source is also rejected on humidity alone
  (beneficial drying).

See [VPD Action Cycle Modes → Environment Guard](../core_concepts/action_cycles/ACTION_CYCLE_VPD_MODES.md#environment-guard-cross-mode-safety)
for the full decision table.

### Hysteresis Buffers

Hysteresis buffers decide **how early** a device reacts before a limit is actually
reached and **how long** it keeps running afterwards. They exist to stop
short-cycling and to correct values early instead of waiting for a hard limit
violation.

OpenGrowBox keeps three independent buffer groups, all stored in
`controlOptionData.buffers`:

#### Dampening buffers

Applied by the action dampening stage. They prevent a device from *starting* too
close to the opposite limit, so a device is not asked to fight a limit it cannot
reach.

| Key | Device | Default |
|-----|--------|---------|
| `heaterBuffer` | Heater (°C) | `2.0` |
| `coolerBuffer` | Cooler (°C) | `2.0` |
| `humidifierBuffer` | Humidifier (%RH) | `5.0` |
| `dehumidifierBuffer` | Dehumidifier (%RH) | `5.0` |

Example: a `canHeat` Increase is blocked while
`temperature >= maxTemp - heaterBuffer`, because starting a heater near `maxTemp`
would only waste energy.

#### VPD Perfection bounds buffers

Applied by the bounds correction stage of VPD Perfection and VPD Target. They
decide at which offset **outside** the configured band a correction action is
injected.

| Key | Applies to | Default |
|-----|-----------|---------|
| `vpdPerfectionTempBuffer` | Temperature bounds (°C) | `1.5` |
| `vpdPerfectionHumBuffer` | Humidity bounds (%RH) | `3.0` |
| `vpdStopHysteresis` | Stop hysteresis for VPD Perfection/Target (kPa) | `0.02` |

The temperature/humidity buffers are clamped to **half the band width**
(`(max - min) / 2`) with a warning. A buffer wider than that would move the low
threshold above the high threshold, so heating and cooling could fire in the
same cycle.

| Bounds branch | Trigger |
|---------------|---------|
| `Temp high` → `canCool` Increase | `temperature > maxTemp - vpdPerfectionTempBuffer` |
| `Temp low` → `canHeat` Increase | `temperature < minTemp + vpdPerfectionTempBuffer` |
| `Humidity high` → `canDehumidify` Increase | `humidity > maxHumidity - vpdPerfectionHumBuffer` |
| `Humidity low` → `canHumidify` Increase | `humidity < minHumidity + vpdPerfectionHumBuffer` |

Each trigger logs the **effective threshold** and the buffer to the client log, so
the comparison shown is the comparison that actually ran:

```text
Perfection-Bounds: Temp high (26.2 > 25.5 [max_temp=27.0°C, buffer=1.5°C])
```

> **Tuning note**: these buffers widen or narrow the reaction band. If a bounds
> action appears to fire "too early" or "too late" in the log, compare the
> reported threshold against your configured limit — the buffer is the difference.
> A buffer larger than half of your band is clamped to half the band and logs a
> warning; it can never invert the thresholds.

#### VPD stop hysteresis

A VPD correction is not stopped at the band edge. Once started, it keeps running
until VPD has crossed back into the target band by `vpdStopHysteresis`:

| VPD Perfection / Target state | Action |
|-------------------------------|--------|
| VPD below `min` | start increase correction |
| VPD back above `min + vpdStopHysteresis` | stop correction |
| VPD above `max` | start reduce correction |
| VPD back below `max - vpdStopHysteresis` | stop correction |

Stopping re-applies the physical min/max bounds corrections in the same cycle, so
a device that is still required by the plant-stage limits is switched back on.

#### Closed Environment hysteresis

Applied by `ClosedActions` in **Closed Environment** mode. These are **stop**
hysteresis values: a correction still starts only when the value leaves the
`min`/`max` band, but an already running device is kept on until the value has
crossed back inside the band by the configured offset. Only then is the device
explicitly stopped (`Reduce`).

| Key | Applies to | Default |
|-----|-----------|---------|
| `closedTempHysteresis` | Temperature stop band (°C) | `0.5` |
| `closedHumHysteresis` | Humidity stop band (%RH) | `2.0` |

Example with `maxTemp = 28.0` and `closedTempHysteresis = 0.5`:

| Temperature | Cooling device | Action |
|-------------|----------------|--------|
| `> 28.0 °C` | off | `canCool Increase` (start) |
| `27.5 … 28.0 °C` | on | no new action (keep running) |
| `< 27.5 °C` | on | `canCool Reduce` (stop) |

The same logic applies to heating (`minTemp + hysteresis`), humidifying
(`minHumidity + hysteresis`) and dehumidifying (`maxHumidity - hysteresis`).
The value is clamped to half the band width so the start and stop bands can
never overlap.

#### `buffer` console command

Use the console to inspect and change buffers at runtime. Values are applied on the
next control cycle — **no restart and no reload required**, because all readers
fetch the values from the datastore on every cycle.

```bash
# Show all buffers, all groups, with their current values
buffer

# Show usage
buffer -h
```

| Command | Description |
|---------|-------------|
| `buffer` | List all buffers with current values |
| `buffer damper <type> <value>` | Set a dampening buffer. `<type>` = `heater`, `cooler`, `humidifier`, `dehumidifier` |
| `buffer perfection <channel> <value>` | Set a bounds buffer or the VPD stop hysteresis. `<channel>` = `temp` (alias `temperature`), `humidity` (alias `hum`) or `stop` |
| `buffer closed <channel> <value>` | Set a Closed Environment stop hysteresis. `<channel>` = `temp` (alias `temperature`) or `humidity` (alias `hum`) |

Values must be zero or positive. The response reports the transition:

```bash
$ buffer damper cooler 1.5
✅ Buffer 'coolerBuffer' (damper cooler) set: 2.0 → 1.5

$ buffer perfection temp 2.0
✅ Buffer 'vpdPerfectionTempBuffer' (perfection temp) set: 1.5 → 2.0

$ buffer perfection stop 0.03
✅ Buffer 'vpdStopHysteresis' (perfection stop) set: 0.02 → 0.03

$ buffer closed temp 1.0
✅ Buffer 'closedTempHysteresis' (closed temp) set: 0.5 → 1.0

$ buffer damper bogus 1
⚠️ Unknown type: 'bogus'
Available: heater, cooler, humidifier, dehumidifier
```

Defaults are defined once in `DEFAULT_BUFFERS` (`OGBParams.py`). The datastore
default (`OGBData.py`) and every reader (`OGBVPDActions`, `OGBDampeningActions`)
derive from that single definition, so there is no second place to keep in sync.

### Hydroponic Tank Feed System (Optional)

The OpenGrowBox Tank Feed Manager provides automated nutrient dosing with precision control and automatic pump calibration.

#### Required Configuration

**Pump Flow Rates (ml/min):**
- `OGB_Pump_FlowRate_A` - Nutrient A pump flow rate (default: 50.0 ml/min)
- `OGB_Pump_FlowRate_B` - Nutrient B pump flow rate (default: 50.0 ml/min)
- `OGB_Pump_FlowRate_C` - Nutrient C pump flow rate (default: 50.0 ml/min)
- `OGB_Pump_FlowRate_W` - Water pump flow rate (default: 100.0 ml/min)
- `OGB_Pump_FlowRate_X` - Custom X pump flow rate (default: 50.0 ml/min)
- `OGB_Pump_FlowRate_Y` - Custom Y pump flow rate (default: 50.0 ml/min)
- `OGB_Pump_FlowRate_PH_Down` - pH- down pump flow rate (default: 10.0 ml/min)
- `OGB_Pump_FlowRate_PH_Up` - pH+ up pump flow rate (default: 10.0 ml/min)

**Full-Tank Recipe Amounts (ml):**
- `OGB_Feed_Nutrient_A` - ml of Nutrient A for a full tank (default: 200.0 ml)
- `OGB_Feed_Nutrient_B` - ml of Nutrient B for a full tank (default: 100.0 ml)
- `OGB_Feed_Nutrient_C` - ml of Nutrient C for a full tank (default: 100.0 ml)
- `OGB_Feed_Nutrient_PH` - ml of pH adjuster for a full tank (default: 50.0 ml)
- `OGB_Feed_Nutrient_W` - ml of Nutrient W for a full tank (default: 0.0 ml)
- `OGB_Feed_Nutrient_X` - ml of Custom X for a full tank (default: 0.0 ml, set > 0 to enable)
- `OGB_Feed_Nutrient_Y` - ml of Custom Y for a full tank (default: 0.0 ml, set > 0 to enable)

**Calculated Concentration Sensors (read-only, ml/L):**
- `OGB_Nutrient_Concentration_A` - calculated ml/L derived from `OGB_Feed_Nutrient_A / OGB_Reservoir_Volume_L`
- `OGB_Nutrient_Concentration_B` - calculated ml/L derived from `OGB_Feed_Nutrient_B / OGB_Reservoir_Volume_L`
- `OGB_Nutrient_Concentration_C` - calculated ml/L derived from `OGB_Feed_Nutrient_C / OGB_Reservoir_Volume_L`
- `OGB_Nutrient_Concentration_X` - calculated ml/L derived from `OGB_Feed_Nutrient_X / OGB_Reservoir_Volume_L`
- `OGB_Nutrient_Concentration_Y` - calculated ml/L derived from `OGB_Feed_Nutrient_Y / OGB_Reservoir_Volume_L`
- `OGB_Nutrient_Concentration_PH_Down` - calculated ml/L derived from `OGB_Feed_Nutrient_PH / OGB_Reservoir_Volume_L`

**Reservoir Configuration:**
- `OGB_Reservoir_Volume_L` - Tank volume in liters (default: 50L)

#### How It Works

1. **Full-Tank Recipe Input:**
    - Enter how many ml of each component are needed for a **completely full tank**.
    - The system calculates the concentration: `Concentration (ml/L) = full_tank_ml / ReservoirVolume_L`
    - For dosing, the recipe is scaled to the current water volume: `ml_dose = Concentration × current_water_volume_L`
    - Example: 100L tank, 200ml A configured → `2.0 ml/L`. At 50% fill level, 50ml A is dosed.
    - **X and Y Pumps:** Automatically included in dosing sequence when their full-tank amount > 0
    - Dosing order: A → B → C → X → Y (if enabled)
    - Pumps with full-tank amount = 0 are automatically skipped

2. **Concentration Sensors:**
    - The `OGB_Nutrient_Concentration_*` sensors are **read-only** and show the calculated ml/L.
    - They update automatically when the full-tank recipe or the reservoir volume changes.

3. **Full Recipe Service:**
    - Service: `opengrowbox.dose_full_recipe`
    - Use this when filling or re-preparing a tank to dose the complete recipe for the current water volume.
    - Example service call data: `{"room": "FlowerTent"}`

4. **Automatic Calibration:**
    - System measures EC before and after each feed
    - Calculates pump accuracy: `(actual EC change) ÷ (expected EC change)`
    - Automatically adjusts calibration factors (0.5x to 2.0x range)
    - **X and Y Pumps:** Calibrated automatically when they were dosed
    - Notifies user if accuracy < 70% or > 130%

5. **Rate Limiting:**
    - Minimum 4 hours between feeds
    - Maximum 6 feeds per day
    - 90 seconds between nutrients (A → B → C → X → Y)
    - 15 minutes delay before pH adjustment

6. **Reservoir Monitoring:**
    - Low level alert: < 25%
    - High level alert: > 85%
    - Water level stored in `Hydro.ReservoirLevel` (percentage)
    - Auto-fill system (optional, requires Feedpump_W)

7. **Custom Nutrients (X and Y Pumps):**
    - Use X and Y pumps for additional additives (boosters, enzymes, etc.)
    - Set full-tank amount > 0 to include in automatic dosing
    - Automatically scaled based on tank volume
    - Same safety and calibration features as main nutrients

#### Calibration Process

**Automatic (Recommended):**
- Runs automatically after each feed
- Adjusts pump calibration factors based on EC accuracy
- **Includes all dosed pumps:** A, B, C, X, and Y (if they were dosed)
- No manual intervention required

**Manual Calibration:**
1. Send `CalibrateNutrientPump` event with pump type (A, B, C, X, or Y)
2. System pumps 10ml into reservoir
3. Wait 5 minutes for EC to stabilize
4. Calculate accuracy and update calibration factor

#### Safety Features

- **Rate Limiting:** Prevents over-feeding
- **Sensor Validation:** Checks for invalid/unavailable sensor readings
- **Pump Timeout:** Maximum pump duration limits
- **Critical Alerts:** Notifications for severe pump inaccuracy (< 50% or > 150%)
- **Data Persistence:** Calibration data saved to DataStore

### Analytics (Premium)
- Growth tracking and reporting
- Environmental history
- Optimization recommendations
- Compliance reporting

## Getting Help

### Support Resources
- **Documentation:** Available in Home Assistant integration
- **Community:** OpenGrowBox Discord/Forum
- **Issues:** GitHub repository issues
- **Troubleshooting:** Check Home Assistant logs for OpenGrowBox errors

### Information to Include in Support Requests
```
- OpenGrowBox version (from integration info)
- Home Assistant version
- OGB controller firmware version
- Network setup details
- Error messages from logs
```

---

## ✅ Configuration Complete!

Your OpenGrowBox integration is now:
- **Installed and connected** to your OGB controller
- **Automatically managing** all devices in one room
- **Ready for plant growth** with default settings optimized for your plant type

**Next Steps:**
1. Verify devices appear in Home Assistant dashboard
2. Test basic controls (lights, fans, etc.)
3. Adjust environmental targets if needed
4. Start growing!

**No manual configuration files required - everything handled through the web interface!**
