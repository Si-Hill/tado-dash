"""Constants for Tado Dash."""

from __future__ import annotations

DOMAIN = "tado_dash"
TADO_CE_DOMAIN = "tado_ce"

PANEL_URL_PATH = "tado"
PANEL_ELEMENT = "tado-dash-panel"
PANEL_STATIC_URL = f"/{DOMAIN}/{PANEL_ELEMENT}.js"
BRAND_STATIC_URL = f"/{DOMAIN}/brand"  # the logos shown in the panel header

CONF_SIDEBAR_TITLE = "sidebar_title"
CONF_SIDEBAR_ICON = "sidebar_icon"
CONF_REQUIRE_ADMIN = "require_admin"

DEFAULT_SIDEBAR_TITLE = "Tado Dash"
DEFAULT_SIDEBAR_ICON = "mdi:radiator"
DEFAULT_REQUIRE_ADMIN = False

# Rooms that Tado CE does not run (another make of radiator valve, say), kept in the options of the one config entry.
CONF_CUSTOM_ROOMS = "custom_rooms"
ROOM_FIELDS = (
    "name",
    "climate",
    "temp_sensor",
    "temp_override",
    "humidity_sensor",
    "window_sensor",
    "battery_sensor",
    "valve_sensor",
    "offset_sensor",
    "demand_estimate",
    "area",
)
