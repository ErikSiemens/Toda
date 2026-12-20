# ToDa Thermostat Manager (standalone / optional HEO)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ErikSiemens&repository=ToDa&category=integration)

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=toda_thermostat_manager)

A Home Assistant custom integration for managing thermostat (`climate.*`) schedules. It is designed to work **standalone** (no HEO) and can also work **with HEO** as an optional integration.

> The “Add Integration” badge works after the integration is installed (and after a restart when needed).

## Status / scope

- Standalone mode is the default.
- HEO coupling/gate is optional and disabled by default.
- This package contains the integration code only (no personal configuration, no secrets, no bridge setup).

## Requirements

- Home Assistant (tested on 2026.12.2).
- No external pip requirements (`manifest.json` has no `requirements`).
- One or more existing `climate` entities in Home Assistant.
  - ToDa is climate-platform agnostic: the climate entities can come from Tuya, MQTT, Zigbee, or any other integration, as long as they are available as `climate.*` entities in Home Assistant.
- For the optional one-shot dashboard install button: the five HACS frontend cards listed under [Dashboard setup](#dashboard-setup-install-button) must be installed first.

## Installation (HACS - custom repository)

> Public repository: you can add it directly as a HACS custom repository. Manual installation also works.

**Before the first HACS install, create a release on GitHub:**

1. On the GitHub repo page, go to **Releases** → **Create a new release**.
2. Tag: `v1.0.0`, title e.g. `v1.0.0`.
3. Publish the release. (Newer HACS versions expect a release rather than only the default branch; without it the install may fail.)
4. If you publish a newer version later, bump `version` in `manifest.json` and create a matching release tag.

**Then in Home Assistant:**

1. In HACS, open **Integrations** → menu (⋮) → **Custom repositories**.
2. Add repository: `https://github.com/ErikSiemens/ToDa`
3. Category: **Integration**.
4. Install **Thermostaten Manager** (select the `v1.0.0` release if asked).
5. Restart Home Assistant.
6. Add the integration via Home Assistant UI: **Settings → Devices & Services → Add Integration → Thermostaten Manager**.

## Installation (manual)

1. Copy `custom_components/toda_thermostat_manager` to your Home Assistant config directory:
   - `<config>/custom_components/toda_thermostat_manager`
2. Restart Home Assistant.
3. Add the integration via Home Assistant UI: **Settings → Devices & Services → Add Integration → Thermostaten Manager**.

## Dashboard setup (install button)

After adding the integration, one extra entity appears:

- `button.toda_install_dashboard` (“Installeer ToDa dashboard”, category: Configuration).

When you add the integration, the config flow asks for five settings:

- **beheer_view** — the existing view that receives the *Beheer climate Entiteiten* card, written as `<dashboard>/<view>` (e.g. `toda-overview/tijdelijk`; use `lovelace/...` for the default dashboard). Both the dashboard and the view must already exist.
- **hidden_dashboard** — the dashboard that receives the hidden `ToDa` subview. It may be a different dashboard from `beheer_view`; leave it empty to use the same one.
- **hidden_view** — path of the hidden subview; defaults to `ToDa`.
- **hidden_view_title** — title of the hidden subview; defaults to `ToDa`.
- **navigation_path** — where a click on a climate entity navigates to (e.g. `/kiosk-nw`). Leave empty to use the configured hidden `ToDa` subview.

You can change these later via **Settings → Devices & Services → Thermostaten Manager → Configure**.

Pressing `button.toda_install_dashboard`:

- reads the packaged card YAML in `custom_components/toda_thermostat_manager/cards/` (kept separate from the Python code),
- substitutes the configured paths into card references — the **Sluiten** button in the hidden view navigates back to the chosen beheer view,
- appends the *Beheer climate Entiteiten* card to the chosen view,
- creates a `subview: true` view with the remaining cards in the chosen hidden dashboard,
- writes the dashboard(s) via Home Assistant's lovelace API (it does not edit `.storage` files directly),
- hides the install button afterwards. If the install fails, the button stays visible and a persistent notification explains why, so you can press it again.

Notes:

- The packaged cards require these five HACS frontend cards/card-mods. Install them **before** pressing the install button:

  | Card | HACS repository |
  |---|---|
  | Mushroom | `piitaya/lovelace-mushroom` |
  | auto-entities | `thomasloven/lovelace-auto-entities` |
  | button-card | `custom-cards/button-card` |
  | layout-card | `thomasloven/lovelace-layout-card` |
  | card-mod | `thomasloven/lovelace-card-mod` |

- The install button first checks the JS resources registered under **Settings → Dashboards → Resources**. If any card is missing, it writes nothing to the dashboard and shows a persistent notification with a direct “open in HACS” link for each missing card (category `plugin`). Install those, refresh the browser, then press the button again.
- The integration runs on **storage-mode dashboards** only (not YAML-mode dashboards).
- Clicking a climate entity in the beheer card fires `toda_thermostat_manager_entity_selected` with `entity_id`, `dashboard`, `view`, `hidden_dashboard`, `hidden_view` and `navigation_path`. The beheer card contains a small invisible listener that subscribes to that event and navigates immediately to `navigation_path` (or, when empty, to the configured hidden subview). No browser_mod dependency is used.

## Standalone use (no HEO)

- Leave `ToDa HEO-koppeling` and `ToDa HEO gate` OFF (defaults).
- Use ToDa's own mode/selector/scheduling entities and the `input_boolean.toda_actief` master switch.
- No bridge, token, IP address, or HEO-specific setup is required.

## Optional HEO use

- The code includes optional HEO handshake/gate services and switches:
  - `toda_thermostat_manager.set_heo_koppeling` / `switch.toda_heo_koppeling`
  - `toda_thermostat_manager.set_heo_gate` / `switch.toda_heo_gate`
  - status sensors (`sensor.toda_heo`, `sensor.toda_heo_gate`)
- Default gate entity is `binary_sensor.heo_write_allowed` (configurable via service).
- Gate behavior is fail-safe: if the gate is enabled but the gate entity is missing/unknown/unavailable, ToDa allows writes (does not block).
- HEO-to-ToDa bridge configuration is intentionally not included in this package.

## Helpers / entities used by name

ToDa creates/manages its own entities, but the integration also expects/uses some helpers by name:

- `input_boolean.toda_actief` (master on/off gate used by the scheduler)
- `input_select.toda_schedule_modes` (runtime schedule mode)

If you use the add/rename schedule-mode scripts/flow, you may also need matching helpers/entities such as:

- `input_text.toda_schedule_mode_naam_2`
- `input_select.toda_schedule_modes_actie_2`
- `input_select.toda_schedule_modes_rename`

Adjust these to your own setup as needed.

## Behavior notes

- ToDa is intended to be the only writer for selected climates when active/scheduled behavior applies.
- `manual` mode: ToDa does not write.
- `off` mode: ToDa sets selected climates to `off` when supported; if a climate does not support `off`, it falls back to the climate's minimum temperature.
- Test on safe climate entities first.
- On the target system, make sure the climate entities you select actually exist and are available.

## What is not included

- No `secrets.yaml`, tokens, API keys, passwords.
- No personal `.storage` data, backups, logs, or dashboards.
- No host-specific IP addresses/hostnames.
- No HEO bridge configuration.

## License

MIT (see `LICENSE`).
