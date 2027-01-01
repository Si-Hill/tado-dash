"""WebSocket API used by the Tado Dash panel."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration

from .const import CONF_CUSTOM_ROOMS, DOMAIN, TADO_CE_DOMAIN
from .mapping import build_map

_LOGGER = logging.getLogger(__name__)


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def find_schedule_entities(entity_reg: er.EntityRegistry, climate_id: str) -> dict[str, str]:
    """The text entities that hold a valve's weekly schedule (Zigbee2MQTT's ``weekly_schedule_<day>``), by day."""
    entry = entity_reg.async_get(climate_id)
    if entry is None or not entry.device_id:
        return {}
    found: dict[str, str] = {}
    for other in er.async_entries_for_device(entity_reg, entry.device_id):
        if other.domain != "text":
            continue
        for day in _WEEKDAYS:
            key = f"weekly_schedule_{day}"
            if key in other.entity_id or key in (other.unique_id or ""):
                found[day] = other.entity_id
    return found


@dataclass(frozen=True)
class _Entry:
    entity_id: str
    unique_id: str | None
    device_id: str | None
    area_id: str | None


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the panel's WebSocket commands."""
    websocket_api.async_register_command(hass, ws_map)
    websocket_api.async_register_command(hass, ws_version)


@websocket_api.websocket_command({vol.Required("type"): "tado_dash/version"})
@callback
def ws_version(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the Tado Dash version Home Assistant is serving, so an open page can tell it is out of date."""
    connection.send_result(msg["id"], {"version": hass.data.get(DOMAIN, {}).get("version", "")})


@websocket_api.websocket_command({vol.Required("type"): "tado_dash/map"})
@callback
def ws_map(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return which Tado CE entities belong to which room, and which floor that is on."""
    try:
        entity_reg = er.async_get(hass)
        device_reg = dr.async_get(hass)
        area_reg = ar.async_get(hass)
        floor_reg = fr.async_get(hass)

        entries = []
        for entry in entity_reg.entities.values():
            if entry.platform != TADO_CE_DOMAIN or entry.disabled_by:
                continue
            area_id = entry.area_id
            if area_id is None and entry.device_id:
                device = device_reg.async_get(entry.device_id)
                area_id = device.area_id if device else None
            entries.append(_Entry(entry.entity_id, entry.unique_id, entry.device_id, area_id))

        result = build_map(entries)
        result["dash_version"] = hass.data.get(DOMAIN, {}).get("version", "")
        # Which Tado CE is installed, so the panel can show it and adapt to it.
        try:
            result["tado_ce_version"] = str(async_get_loaded_integration(hass, TADO_CE_DOMAIN).version or "")
        except IntegrationNotLoaded:
            result["tado_ce_version"] = ""
        # Rooms the user added that Tado CE does not run (see the integration's options).
        entries_ = hass.config_entries.async_entries(DOMAIN)
        rooms = list(entries_[0].options.get(CONF_CUSTOM_ROOMS, [])) if entries_ else []
        result["custom_rooms"] = [
            {**room, "schedule_entities": find_schedule_entities(entity_reg, room["climate"])} if room.get("climate") else room
            for room in rooms
        ]
        result["floors"] = [
            {"id": floor.floor_id, "name": floor.name, "level": floor.level}
            for floor in floor_reg.async_list_floors()
        ]
        result["areas"] = {
            area.id: {"name": area.name, "floor_id": area.floor_id}
            for area in area_reg.async_list_areas()
        }
        connection.send_result(msg["id"], result)
    except Exception as err:  # noqa: BLE001 - report whatever went wrong to the panel and the log
        _LOGGER.exception("Could not build the Tado CE room map")
        connection.send_error(msg["id"], "map_failed", f"{type(err).__name__}: {err}")
