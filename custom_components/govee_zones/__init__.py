"""Govee Zones: moving light for Govee lamps with several zones, in step with any other color bulb.

Runs beside the built-in "Govee lights local" integration and never takes a
lamp away from it. Everything stays on the local network.
"""

import asyncio
import importlib

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from . import const, controller, engine, protocol, render
from .const import DOMAIN

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SENSOR]

type ZonesEntry = ConfigEntry[controller.Controller]

NUMBERS = vol.All(cv.ensure_list, [vol.Coerce(float)], vol.Length(min=1))
PLAY = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Required("mode"): cv.string,
        vol.Optional("along", default=0.0): NUMBERS,
        vol.Optional("alone", default=False): cv.boolean,
        vol.Optional("level", default=100): vol.All(vol.Coerce(float), vol.Range(min=1, max=100)),
        vol.Optional("zones"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
    }
)
RELEASE = vol.Schema({vol.Optional(ATTR_ENTITY_ID): cv.entity_ids, vol.Optional("mode"): cv.string})
COLOR = vol.All(vol.ExactSequence((cv.byte,) * 3), vol.Coerce(tuple))
PAINT = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Required("colors"): vol.All(cv.ensure_list, [COLOR], vol.Length(min=1, max=255)),
        vol.Optional("seconds", default=10): vol.All(vol.Coerce(float), vol.Range(min=1, max=300)),
        vol.Optional("zones"): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
    }
)


def _get(hass: HomeAssistant) -> controller.Controller:
    if not (entries := hass.config_entries.async_loaded_entries(DOMAIN)):
        raise ServiceValidationError("Govee Zones is not set up")
    return entries[0].runtime_data


async def _each(jobs: list) -> None:
    """Do something with several lamps at once; one that fails does not hold up the others."""
    done = await asyncio.gather(*jobs, return_exceptions=True)
    problems = [str(d) for d in done if isinstance(d, Exception)]
    if problems:
        raise HomeAssistantError("; ".join(problems))


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and the live view."""

    async def play(call: ServiceCall) -> None:
        zones, data = _get(hass), call.data
        if data["mode"] not in render.MODES:
            raise ServiceValidationError(f"There is no mode {data['mode']}. Choose from: {', '.join(render.MODES)}")
        await _each(
            [zones.play(e, data["mode"], data["along"], data["alone"], data["level"], data.get("zones")) for e in data[ATTR_ENTITY_ID]]
        )

    async def release(call: ServiceCall) -> None:
        zones = _get(hass)
        await _each([zones.release(e, call.data.get("mode")) for e in call.data.get(ATTR_ENTITY_ID) or list(zones.lamps)])

    async def paint(call: ServiceCall) -> None:
        zones, data = _get(hass), call.data
        await _each([zones.paint(e, data["colors"], data["seconds"], data.get("zones")) for e in data[ATTR_ENTITY_ID]])

    hass.services.async_register(DOMAIN, "play", play, PLAY)
    hass.services.async_register(DOMAIN, "release", release, RELEASE)
    hass.services.async_register(DOMAIN, "paint", paint, PAINT)
    websocket_api.async_register_command(hass, _live)
    return True


@websocket_api.websocket_command({vol.Required("type"): "govee_zones/live"})
@callback
def _live(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """Send a dashboard the colors of every lamp eight times a second, only while something plays."""

    async def send() -> None:
        last = None
        while True:
            entries = hass.config_entries.async_loaded_entries(DOMAIN)
            now = entries[0].runtime_data.colors() if entries else {}
            if now != last:
                connection.send_message(websocket_api.event_message(msg["id"], now))
                last = now
            await asyncio.sleep(0.125 if now else 0.5)

    connection.send_result(msg["id"])
    task = hass.async_create_background_task(send(), "govee_zones live")
    connection.subscriptions[msg["id"]] = task.cancel


async def async_setup_entry(hass: HomeAssistant, entry: ZonesEntry) -> bool:
    """Start the engine."""

    def fresh() -> None:
        # reloading the entry picks up changed files, so an update does not need a restart
        for module in (const, protocol, render, engine, controller):
            importlib.reload(module)

    @callback
    def stop(_event: Event) -> None:
        zones.stop()

    await hass.async_add_import_executor_job(fresh)
    entry.runtime_data = zones = controller.Controller(hass, entry)
    await zones.start()
    entry.async_on_unload(zones.stop)
    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZonesEntry) -> bool:
    """Stop, and give the lamps back."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
