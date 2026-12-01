"""Config flow for Tado Dash."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    AreaSelector,
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    IconSelector,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .const import (
    CONF_CUSTOM_ROOMS,
    CONF_REQUIRE_ADMIN,
    CONF_SIDEBAR_ICON,
    CONF_SIDEBAR_TITLE,
    DEFAULT_REQUIRE_ADMIN,
    DEFAULT_SIDEBAR_ICON,
    DEFAULT_SIDEBAR_TITLE,
    DOMAIN,
    ROOM_FIELDS,
    TADO_CE_DOMAIN,
)


class TadoDashConfigFlow(ConfigFlow, domain=DOMAIN):
    """Confirm, once Tado CE is set up."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if not self.hass.config_entries.async_entries(TADO_CE_DOMAIN):
            return self.async_abort(reason="tado_ce_missing")
        if user_input is not None:
            return self.async_create_entry(title="Tado Dash", data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return TadoDashOptionsFlow()


def clean_room(user_input: dict[str, Any], room_id: str) -> dict[str, Any]:
    """A room as stored: only the fields we know, with the empty ones left out."""
    room: dict[str, Any] = {"id": room_id}
    for key in ROOM_FIELDS:
        value = user_input.get(key)
        if value in (None, "", []):
            continue
        room[key] = value
    # Using the external sensor in place of the valve's own reading only makes sense if there is one.
    room["temp_override"] = bool(room.get("temp_override") and room.get("temp_sensor"))
    if not room.get("demand_estimate"):
        room.pop("demand_estimate", None)
    return room


class TadoDashOptionsFlow(OptionsFlow):
    """Sidebar appearance, and the rooms that Tado CE does not run."""

    def __init__(self) -> None:
        self._editing: str | None = None

    @property
    def _rooms(self) -> list[dict[str, Any]]:
        return list(self.config_entry.options.get(CONF_CUSTOM_ROOMS, []))

    def _save(self, **changes: Any) -> ConfigFlowResult:
        # Keep every other option: saving one page must not wipe the rest.
        return self.async_create_entry(data={**self.config_entry.options, **changes})

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        menu = ["sidebar", "add_room"]
        if self._rooms:
            menu += ["edit_room", "remove_room"]
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_sidebar(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(**user_input)
        opts = self.config_entry.options
        return self.async_show_form(
            step_id="sidebar",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SIDEBAR_TITLE,
                        default=opts.get(CONF_SIDEBAR_TITLE, DEFAULT_SIDEBAR_TITLE),
                    ): TextSelector(),
                    vol.Required(
                        CONF_SIDEBAR_ICON,
                        default=opts.get(CONF_SIDEBAR_ICON, DEFAULT_SIDEBAR_ICON),
                    ): IconSelector(),
                    vol.Required(
                        CONF_REQUIRE_ADMIN,
                        default=opts.get(CONF_REQUIRE_ADMIN, DEFAULT_REQUIRE_ADMIN),
                    ): BooleanSelector(),
                }
            ),
        )

    def _room_schema(self, room: dict[str, Any]) -> vol.Schema:
        """The form for one room. The climate list leaves out Tado CE's own rooms."""
        tado = [
            e.entity_id
            for e in er.async_get(self.hass).entities.values()
            if e.platform == TADO_CE_DOMAIN
        ]

        def opt(key: str) -> vol.Optional:
            return vol.Optional(key, description={"suggested_value": room.get(key)})

        return vol.Schema(
            {
                vol.Required("name", default=room.get("name", "")): TextSelector(),
                vol.Required(
                    "climate", description={"suggested_value": room.get("climate")}
                ): EntitySelector(
                    EntitySelectorConfig(domain="climate", exclude_entities=tado)
                ),
                opt("temp_sensor"): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="temperature")
                ),
                vol.Optional(
                    "temp_override", default=room.get("temp_override", False)
                ): BooleanSelector(),
                opt("humidity_sensor"): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="humidity")
                ),
                opt("window_sensor"): EntitySelector(
                    EntitySelectorConfig(domain="binary_sensor")
                ),
                opt("battery_sensor"): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="battery")
                ),
                opt("valve_sensor"): EntitySelector(
                    EntitySelectorConfig(domain=["sensor", "number"])
                ),
                vol.Optional(
                    "demand_estimate", default=room.get("demand_estimate", False)
                ): BooleanSelector(),
                opt("offset_sensor"): EntitySelector(
                    EntitySelectorConfig(domain=["sensor", "number"])
                ),
                opt("area"): AreaSelector(),
            }
        )

    async def async_step_add_room(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            rooms = self._rooms + [clean_room(user_input, uuid4().hex[:8])]
            return self._save(**{CONF_CUSTOM_ROOMS: rooms})
        return self.async_show_form(
            step_id="add_room", data_schema=self._room_schema({})
        )

    def _room_picker(self, many: bool) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required("room"): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            {"value": r["id"], "label": r.get("name", r["id"])}
                            for r in self._rooms
                        ],
                        multiple=many,
                    )
                )
            }
        )

    async def async_step_edit_room(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._editing = user_input["room"]
            return await self.async_step_edit_room_form()
        return self.async_show_form(
            step_id="edit_room", data_schema=self._room_picker(False)
        )

    async def async_step_edit_room_form(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        room = next((r for r in self._rooms if r["id"] == self._editing), None)
        if room is None:
            return self.async_abort(reason="room_missing")
        if user_input is not None:
            rooms = [
                clean_room(user_input, room["id"]) if r["id"] == room["id"] else r
                for r in self._rooms
            ]
            return self._save(**{CONF_CUSTOM_ROOMS: rooms})
        return self.async_show_form(
            step_id="edit_room_form", data_schema=self._room_schema(room)
        )

    async def async_step_remove_room(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            gone = set(user_input["room"])
            rooms = [r for r in self._rooms if r["id"] not in gone]
            return self._save(**{CONF_CUSTOM_ROOMS: rooms})
        return self.async_show_form(
            step_id="remove_room", data_schema=self._room_picker(True)
        )
