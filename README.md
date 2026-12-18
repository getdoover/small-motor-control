# Small Motor Control

<!-- ![Doover Logo](https://doover.com/wp-content/uploads/Doover-Logo-Landscape-Navy-padded-small.png) -->
<img src="https://doover.com/wp-content/uploads/Doover-Logo-Landscape-Navy-padded-small.png" alt="App Icon" style="max-width: 300px;">

**Control small diesel and petrol motors with ignition, starter, and emergency stop functionality.**

[![Version](https://img.shields.io/badge/version-1.0.0-blue.svg)](https://github.com/getdoover/small-motor-control)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](https://github.com/getdoover/small-motor-control/blob/main/LICENSE)

[Configuration](#configuration) | [Developer](https://github.com/getdoover/small-motor-control/blob/main/DEVELOPMENT.md) | [Need Help?](#need-help)

<br/>

## Overview

Control small diesel and petrol motors with ignition, starter, and emergency stop functionality.

<br/>

## Configuration

| Setting | Description | Default |
|---------|-------------|---------|
| **Ignition In Pin** | Pin to detect ignition state | `4` |
| **No Charge In Pin** | Pin to detect the alternator charging state | `5` |
| **Estop In Pin** | Pin to detect the emergency stop | `0` |
| **Ignition Out Pin** | Pin to control the ignition relay | `0` |
| **Starter Pin** | Pin to control starter relay | `6` |
| **Horn Pin** | Pin to control horn relay | `7` |
| **Stop Solenoid Mode** | `Energise to Run` holds the ignition output on to run. `Energise to Stop` pulses a separate stop output to stop the engine | `Energise to Run` |
| **Stop Solenoid Pin** | Pin pulsed to stop the engine (Energise to Stop only) | `1` |
| **Stop Pulse (secs)** | How long the stop solenoid is held on (Energise to Stop only) | `10` |
| **Crank Time (secs)** | How long the starter is held on per start attempt | `6` |
| **Crank Rest (secs)** | Pause between start attempts | `6` |
| **Crank Attempts** | Start attempts before the start is reported as failed | `2` |
| **Enable RPM Detection** | Read engine speed from a pulse sensor and show an RPM gauge. RPM then replaces the No Charge input as the running signal | `false` |
| **RPM Sensor Pin** | Digital input (0-3) the pulse sensor is wired to | `1` |
| **Pulses Per Revolution** | Pulses the sensor gives per crankshaft revolution | `1` |
| **Running RPM** | The engine counts as running at or above this speed | `400` |
| **RPM Input Debounce (ms)** | Debounce set on the RPM input; must be shorter than a pulse at top speed | `1` |
| **RPM Ranges** | Coloured bands on the RPM gauge. Empty uses 0-1000 Low, 1000-3000 Normal, 3000-4000 High | empty |
| **Local Start Mode** | Local start/stop controls wired to digital inputs: `None`, `1-Wire`, `2-Wire` or `3-Wire` (see below) | `None` |
| **Start/Stop Button Pin** | Digital input (0-3) for the push button (1-Wire only) | `2` |
| **Run Switch Pin** | Digital input (0-3) for the run switch (2-Wire only) | `2` |
| **Start Button Pin** | Digital input (0-3) for the Start button (3-Wire only) | `2` |
| **Stop Button Pin** | Digital input (0-3) for the Stop button (3-Wire only) | `3` |
| **Stop Button Contact** | `Normally Closed` (a broken wire reads as Stop) or `Normally Open` (3-Wire only) | `Normally Closed` |
| **After a Local Stop** | `Allow Automatic Override` lets another app's run request start the engine again. `Hold Off Automatic Starts` blocks automatic starts until Start is pressed, locally or in the app (3-Wire only) | `Allow Automatic Override` |

### Local Start Mode

| Mode | Wiring | Behaviour |
|------|--------|-----------|
| **1-Wire** | One momentary, normally open push button | Press to start, press again to stop (or to cancel a start) |
| **2-Wire** | One maintained switch | Runs while the switch is on, stops when it is switched off. Off and on again retries after a problem |
| **3-Wire** | Momentary Start (normally open) and Stop (normally closed) buttons | Start starts the engine, Stop stops it. Stop always wins, and no start of any kind is accepted while Stop is held |

- A local start gives the same horn warning and crank sequence as a start from the app.
- The start input is set to wake the device, so the controls work while it sleeps: the press (or switch) that wakes it also starts the engine once the app is up. With a local mode set, the device is kept awake while this app is starting or running the engine.
- A local Stop also stops a run that another app asked for. Unless automatic starts are held off, that request then starts the engine again, with a fresh horn warning.
- The e-stop input is separate and always takes priority.

<br/>
## Integrations

### Tags

This app exposes the following tags for integration with other apps:

| Tag | Description |
|-----|-------------|
| `state` | Current state (ignition_off, running_user, running_auto, etc.) |
| `run_request_reason` | Reason for current run request from another app |
| `rpm` | Engine speed in RPM (only while RPM detection is enabled) |

<br/>
This app works seamlessly with:

- **Platform Interface**: Core Doover platform component


<br/>

## Need Help?

- Email: support@doover.com
- [Community Forum](https://doover.com/community)
- [Full Documentation](https://docs.doover.com)
- [Developer Documentation](https://github.com/getdoover/small-motor-control/blob/main/DEVELOPMENT.md)

<br/>

## Version History

### v1.0.0 (Current)
- Initial release

<br/>

## License

This app is licensed under the [Apache License 2.0](https://github.com/getdoover/small-motor-control/blob/main/LICENSE).
