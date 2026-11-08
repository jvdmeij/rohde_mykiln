# ROHDE myKiln for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![Validate](https://github.com/jvdmeij/rohde_mykiln/actions/workflows/validate.yml/badge.svg)](https://github.com/jvdmeij/rohde_mykiln/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/jvdmeij/rohde_mykiln)](https://github.com/jvdmeij/rohde_mykiln/releases)

Unofficial Home Assistant integration for ROHDE kilns with a Wi-Fi controller
(ST 310, ST 411, ST 630, ST 632) that are registered in the **ROHDE myKiln** app.

The integration logs in to [mykiln.eu](https://www.mykiln.eu) with your myKiln
account and reads the same data the web version of the app shows. It is
**read-only**: starting and stopping a firing always happens on the controller
itself, just like in the app.

## What you get (per kiln)

| Entity | Description |
|---|---|
| Temperature (zone 1, plus 2/3 on multi-zone controllers) | Current kiln temperature |
| Setpoint | Controller setpoint during a firing |
| Status | `idle`, `delayed_start`, `firing`, `cooling`, `offline` |
| Program, Firing progress (%), Firing duration | During a firing |
| Segment, Phase | Current program segment and phase (e.g. `ramp_heating`) |
| Time until start | During a delayed start |
| Last firing | Start time of the last firing, with a link to its curve |
| Firing / Cooling / Delayed start | Binary sensors |
| Connected, Wi-Fi signal | Diagnostics: is the controller talking to the server |

Entity names are translated (English and Dutch).

## Installation

**HACS (recommended)**

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jvdmeij&repository=rohde_mykiln&category=integration)

1. Click the button above, or in HACS go to ⋮ → *Custom repositories*, add
   `https://github.com/jvdmeij/rohde_mykiln` with type *Integration*.
2. Download **ROHDE myKiln** and restart Home Assistant.

**Manual**
Copy `custom_components/rohde_mykiln` to `config/custom_components/` and restart.

Then add the integration and log in with the e-mail address and password of
your myKiln account:

[![Open your Home Assistant instance and start setting up ROHDE myKiln.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=rohde_mykiln)

Or go to *Settings → Devices & services → Add integration → ROHDE myKiln*.

The poll interval (default 30 s, minimum 15 s) can be changed under *Configure*.

## When the controller is switched off

A controller that is switched off, sometimes for days or weeks, is normal. The
integration handles it like this:

- **Status** becomes `offline` and **Connected** turns off.
- Live values (temperature, setpoint, firing, cooling, progress, Wi-Fi) become
  **unavailable**. myKiln keeps showing the last value it received, which can be
  days old, and automations should not act on it.
- **Last firing** stays visible.
- While no controller is online, the integration polls only every 2 minutes.
  When a controller comes back, everything is back on the normal interval
  within 2 minutes.

## Example automation: kiln can be opened

The `temperature.crossed_threshold` trigger ignores changes coming from
`unavailable`, so a controller that comes back online cold does not trigger a
false notification.

```yaml
alias: Kiln can be opened
mode: single
triggers:
  - trigger: temperature.crossed_threshold
    target:
      entity_id: sensor.rohde_ecotop60_temperature
    options:
      threshold:
        type: below
        value:
          number: 100
          unit_of_measurement: "°C"
actions:
  - action: notify.notify
    data:
      title: "Kiln can be opened"
      message: >
        The kiln has cooled down to
        {{ states('sensor.rohde_ecotop60_temperature') | round(0) | int }} °C.
```

## How it works

myKiln has no official API. The integration uses the JSON endpoints that the web
app polls itself:

- `POST /login/` – Django login (CSRF token + e-mail + password), session cookie
- `GET /kilns_get_status/` – status of all kilns on the account
- `GET /firing_get_entries/<id>/` – curve of the running firing (setpoint, segment, phase)
- `GET /overview/` – only for the kiln name

When the session expires, the integration logs in again automatically. If the
password no longer works, Home Assistant asks you to re-authenticate.

Because this is an unofficial integration, it may stop working if ROHDE changes
the web app.

## Development

```bash
pip install homeassistant pytest-homeassistant-custom-component
pytest
```

*Not affiliated with Helmut ROHDE GmbH.*
