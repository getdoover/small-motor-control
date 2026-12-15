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
