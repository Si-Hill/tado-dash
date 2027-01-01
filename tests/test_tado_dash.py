"""Config flow, panel registration and the WebSocket command."""

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tado_dash.config_flow import clean_room
from custom_components.tado_dash.const import (
    CONF_CUSTOM_ROOMS,
    CONF_SIDEBAR_TITLE,
    DOMAIN,
    PANEL_URL_PATH,
)
from custom_components.tado_dash.websocket_api import (
    async_register,
    find_schedule_entities,
    ws_map,
    ws_version,
)


@pytest.fixture(autouse=True)
async def _enable(enable_custom_integrations, hass: HomeAssistant):
    # The panel needs HA's http/frontend; the test sandbox can't set them up.
    hass.config.components.update({"http", "frontend"})
    yield


def _tado_ce_entry() -> MockConfigEntry:
    return MockConfigEntry(domain="tado_ce", title="Tado CE", data={})


async def test_flow_needs_tado_ce(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "tado_ce_missing"


async def test_flow_creates_entry(hass: HomeAssistant) -> None:
    _tado_ce_entry().add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    with patch("custom_components.tado_dash.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Tado Dash"


async def test_flow_single_instance(hass: HomeAssistant) -> None:
    _tado_ce_entry().add_to_hass(hass)
    MockConfigEntry(domain=DOMAIN, data={}).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT


async def _menu(hass: HomeAssistant, entry, step: str):
    """Open the options flow and choose a step from its menu."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def test_options_flow(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    result = await _menu(hass, entry, "sidebar")
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_SIDEBAR_TITLE: "Heating", "sidebar_icon": "mdi:fire", "require_admin": True},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SIDEBAR_TITLE] == "Heating"


async def test_menu_only_offers_edit_and_remove_when_there_are_rooms(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["sidebar", "add_room"]
    hass.config_entries.async_update_entry(
        entry, options={CONF_CUSTOM_ROOMS: [{"id": "a1", "name": "Study", "climate": "climate.study"}]}
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["sidebar", "add_room", "edit_room", "remove_room"]


async def test_add_room_keeps_the_other_options(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={CONF_SIDEBAR_TITLE: "Heating"})
    entry.add_to_hass(hass)
    result = await _menu(hass, entry, "add_room")
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Spare room",
            "climate": "climate.sonoff_spare",
            "temp_sensor": "sensor.spare_temp",
            "temp_override": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SIDEBAR_TITLE] == "Heating"
    (room,) = entry.options[CONF_CUSTOM_ROOMS]
    assert room["name"] == "Spare room"
    assert room["climate"] == "climate.sonoff_spare"
    assert room["temp_override"] is True
    assert room["id"]


async def test_empty_fields_are_not_stored() -> None:
    room = clean_room({"name": "Study", "climate": "climate.study", "humidity_sensor": "", "area": None}, "x")
    assert "humidity_sensor" not in room
    assert "area" not in room


async def test_sensor_override_needs_a_sensor() -> None:
    room = clean_room({"name": "Study", "climate": "climate.study", "temp_override": True}, "x")
    assert room["temp_override"] is False


async def test_edit_and_remove_room(hass: HomeAssistant) -> None:
    rooms = [
        {"id": "a1", "name": "Study", "climate": "climate.study"},
        {"id": "b2", "name": "Garage", "climate": "climate.garage"},
    ]
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={CONF_CUSTOM_ROOMS: rooms})
    entry.add_to_hass(hass)

    result = await _menu(hass, entry, "edit_room")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"room": "a1"})
    assert result["step_id"] == "edit_room_form"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Office", "climate": "climate.study"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert [r["name"] for r in entry.options[CONF_CUSTOM_ROOMS]] == ["Office", "Garage"]
    assert entry.options[CONF_CUSTOM_ROOMS][0]["id"] == "a1"

    result = await _menu(hass, entry, "remove_room")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"room": ["b2"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert [r["id"] for r in entry.options[CONF_CUSTOM_ROOMS]] == ["a1"]


async def test_editing_a_room_that_has_gone_aborts(hass: HomeAssistant) -> None:
    rooms = [{"id": "a1", "name": "Study", "climate": "climate.study"}]
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={CONF_CUSTOM_ROOMS: rooms})
    entry.add_to_hass(hass)
    result = await _menu(hass, entry, "edit_room")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"room": "a1"})
    # Removed from somewhere else while the form was open.
    hass.config_entries.async_update_entry(entry, options={CONF_CUSTOM_ROOMS: []})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Office", "climate": "climate.study"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "room_missing"
    assert entry.options[CONF_CUSTOM_ROOMS] == []


async def test_setup_registers_and_unload_removes_panel(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={CONF_SIDEBAR_TITLE: "Heating"})
    entry.add_to_hass(hass)
    _tado_ce_entry().add_to_hass(hass)
    hass.http = type("H", (), {"async_register_static_paths": lambda self, p: _noop()})()
    with (
        patch("custom_components.tado_dash.async_register_built_in_panel") as register,
        patch("custom_components.tado_dash.async_remove_panel") as remove,
        patch("custom_components.tado_dash.websocket_api.async_register"),
    ):
        from custom_components.tado_dash import async_setup_entry, async_unload_entry

        assert await async_setup_entry(hass, entry)
        kwargs = register.call_args.kwargs
        assert kwargs["frontend_url_path"] == PANEL_URL_PATH
        assert kwargs["sidebar_title"] == "Heating"
        assert kwargs["config"]["_panel_custom"]["name"] == "tado-dash-panel"
        assert await async_unload_entry(hass, entry)
        remove.assert_called_once_with(hass, PANEL_URL_PATH)


async def test_setup_waits_for_tado_ce(hass: HomeAssistant) -> None:
    from custom_components.tado_dash import async_setup_entry

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    with pytest.raises(ConfigEntryNotReady):
        await async_setup_entry(hass, entry)


async def _noop() -> None:
    return None


async def test_ws_map_returns_rooms(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    ce = _tado_ce_entry()
    ce.add_to_hass(hass)
    entity = registry.async_get_or_create(
        "climate", "tado_ce", "tado_ce_123_zone_9_climate",
        suggested_object_id="lounge_2", config_entry=ce,
    )
    floor = fr.async_get(hass).async_create("Downstairs", level=0)
    area = ar.async_get(hass).async_create("Lounge", floor_id=floor.floor_id)
    registry.async_update_entity(entity.entity_id, area_id=area.id)
    sent = {}

    class Conn:
        def send_result(self, msg_id, result):
            sent["id"], sent["result"] = msg_id, result

    ws_map(hass, Conn(), {"id": 7, "type": "tado_dash/map"})
    await hass.async_block_till_done()
    assert sent["id"] == 7
    assert "dash_version" in sent["result"]
    assert sent["result"]["custom_rooms"] == []
    assert "tado_ce_version" in sent["result"]  # empty here: Tado CE isn't installed in the test setup
    (home,) = sent["result"]["homes"]
    assert home["zones"]["9"]["entities"]["climate"] == "climate.lounge_2"
    assert home["zones"]["9"]["area"] == area.id
    assert sent["result"]["areas"][area.id] == {"name": "Lounge", "floor_id": floor.floor_id}
    assert {"id": floor.floor_id, "name": "Downstairs", "level": 0} in sent["result"]["floors"]


async def test_ws_version_reports_the_served_version(hass: HomeAssistant) -> None:
    hass.data.setdefault("tado_dash", {})["version"] = "9.9.9"
    sent = {}

    class Conn:
        def send_result(self, msg_id, result):
            sent["id"], sent["result"] = msg_id, result

    ws_version(hass, Conn(), {"id": 3, "type": "tado_dash/version"})
    assert sent == {"id": 3, "result": {"version": "9.9.9"}}


async def test_ws_map_returns_the_custom_rooms(hass: HomeAssistant) -> None:
    room = {"id": "a1", "name": "Study", "climate": "climate.study", "temp_sensor": "sensor.study_temp"}
    MockConfigEntry(domain=DOMAIN, data={}, options={CONF_CUSTOM_ROOMS: [room]}).add_to_hass(hass)
    sent = {}

    class Conn:
        def send_result(self, msg_id, result):
            sent["result"] = result

    ws_map(hass, Conn(), {"id": 1, "type": "tado_dash/map"})
    assert sent["result"]["custom_rooms"] == [{**room, "schedule_entities": {}}]  # none found: the valve is not in the registry


async def test_ws_map_reports_a_failure_instead_of_leaving_the_panel_waiting(hass: HomeAssistant, caplog) -> None:
    MockConfigEntry(domain=DOMAIN, data={}, options={CONF_CUSTOM_ROOMS: [{"id": "a1", "name": "Study", "climate": "climate.study"}]}).add_to_hass(hass)
    sent = {}

    class Conn:
        def send_result(self, msg_id, result):
            sent["result"] = result

        def send_error(self, msg_id, code, message):
            sent["error"] = (msg_id, code, message)

    with patch("custom_components.tado_dash.websocket_api.find_schedule_entities", side_effect=RuntimeError("boom")):
        ws_map(hass, Conn(), {"id": 3, "type": "tado_dash/map"})
    assert "result" not in sent
    assert sent["error"] == (3, "map_failed", "RuntimeError: boom")
    assert "Could not build the Tado CE room map" in caplog.text


async def test_ws_map_takes_the_device_area_and_skips_disabled_entities(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    ce = _tado_ce_entry()
    ce.add_to_hass(hass)
    area = ar.async_get(hass).async_create("Study")
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=ce.entry_id, identifiers={("tado_ce", "zone_4")})
    devices.async_update_device(device.id, area_id=area.id)
    registry.async_get_or_create(
        "climate", "tado_ce", "tado_ce_123_zone_4_climate",
        suggested_object_id="study", config_entry=ce, device_id=device.id,
    )
    registry.async_get_or_create(
        "sensor", "tado_ce", "tado_ce_123_zone_4_temp",
        suggested_object_id="study_temp", config_entry=ce, disabled_by=er.RegistryEntryDisabler.USER,
    )
    sent = {}

    class Conn:
        def send_result(self, msg_id, result):
            sent["result"] = result

    ws_map(hass, Conn(), {"id": 1, "type": "tado_dash/map"})
    (home,) = sent["result"]["homes"]
    assert home["zones"]["4"]["area"] == area.id  # the entity has no area of its own: the device's is used
    assert "temp" not in home["zones"]["4"]["entities"]


async def test_registers_both_websocket_commands(hass: HomeAssistant) -> None:
    with patch("custom_components.tado_dash.websocket_api.websocket_api.async_register_command") as register:
        async_register(hass)
    assert [call.args[1] for call in register.call_args_list] == [ws_map, ws_version]


async def test_changing_the_options_reloads_the_entry(hass: HomeAssistant) -> None:
    from custom_components.tado_dash import _async_options_updated

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    with patch.object(hass.config_entries, "async_reload") as reload:
        await _async_options_updated(hass, entry)
    reload.assert_awaited_once_with(entry.entry_id)


async def test_demand_estimate_is_stored_only_when_on() -> None:
    on = clean_room({"name": "Study", "climate": "climate.study", "demand_estimate": True}, "x")
    off = clean_room({"name": "Study", "climate": "climate.study", "demand_estimate": False}, "x")
    assert on["demand_estimate"] is True
    assert "demand_estimate" not in off


async def test_finds_a_valves_weekly_schedule_entities(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain="mqtt", data={})
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "0x1")})
    reg = er.async_get(hass)
    reg.async_get_or_create("climate", "mqtt", "c1", suggested_object_id="spare", config_entry=entry, device_id=device.id)
    reg.async_get_or_create(
        "text", "mqtt", "0x1_weekly_schedule_friday_zigbee2mqtt",
        suggested_object_id="spare_weekly_schedule_friday", config_entry=entry, device_id=device.id,
    )
    reg.async_get_or_create("text", "mqtt", "other", suggested_object_id="spare_note", config_entry=entry, device_id=device.id)
    assert find_schedule_entities(reg, "climate.spare") == {"friday": "text.spare_weekly_schedule_friday"}
    assert find_schedule_entities(reg, "climate.missing") == {}
