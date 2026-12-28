"""Tests for applying and undoing a swap."""

import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import persistent_notification
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.nine_lives import deleted
from custom_components.nine_lives.swap import (
    SwapError,
    SwapManager,
    async_plan,
    async_suggest_ids,
)

OLD_TEMP = "sensor.bathroom_temperature"
OLD_BATTERY = "sensor.bathroom_battery"


@pytest.fixture
def expected_lingering_timers() -> bool:
    """A swap hides the recorder's expected messages for a while, using a timer."""
    return True


@pytest.fixture
def setup(hass: HomeAssistant, tmp_path: Path):
    """An Aqara sensor on ZHA, its IKEA successor on Matter and one automation."""
    hass.config.config_dir = str(tmp_path)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    zha = MockConfigEntry(domain="zha")
    matter = MockConfigEntry(domain="matter")
    zha.add_to_hass(hass)
    matter.add_to_hass(hass)

    old_dev = dev_reg.async_get_or_create(
        config_entry_id=zha.entry_id, identifiers={("zha", "aqara")}, name="Aqara"
    )
    new_dev = dev_reg.async_get_or_create(
        config_entry_id=matter.entry_id, identifiers={("matter", "ikea")}, name="IKEA"
    )
    ar.async_get(hass).async_create("bathroom")
    lr.async_get(hass).async_create("climate")
    dev_reg.async_update_device(old_dev.id, area_id="bathroom", labels={"climate"})

    def entity(cfg, dev, unique_id, object_id):
        entry = ent_reg.async_get_or_create(
            "sensor",
            cfg.domain,
            unique_id,
            config_entry=cfg,
            device_id=dev.id,
            suggested_object_id=object_id,
        )
        hass.states.async_set(entry.entity_id, "1")
        return entry

    old_temp = entity(zha, old_dev, "aqara-temp", "bathroom_temperature")
    entity(zha, old_dev, "aqara-battery", "bathroom_battery")
    new_temp = entity(matter, new_dev, "ikea-temp", "ikea_temperature")
    new_battery = entity(matter, new_dev, "ikea-battery", "ikea_battery")
    ent_reg.async_update_entity(OLD_TEMP, name="Bad", icon="mdi:shower")

    automations = tmp_path / "automations.yaml"
    automations.write_text(
        f"""- id: '1'
  alias: Bathroom too warm
  triggers:
  - trigger: device
    device_id: {old_dev.id}
    entity_id: {old_temp.id}
    domain: sensor
    type: temperature
    above: 25
  - trigger: device
    device_id: {old_dev.id}
    domain: zha
    type: device_offline
  actions:
  - action: notify.phone
    data:
      message: '{{{{ states("{OLD_TEMP}") }}}}'
""",
        encoding="utf-8",
    )
    return {
        "old_dev": old_dev,
        "new_dev": new_dev,
        "old_temp": old_temp,
        "new_temp": new_temp,
        "new_battery": new_battery,
        "pairs": [
            (OLD_TEMP, new_temp.entity_id),
            (OLD_BATTERY, new_battery.entity_id),
        ],
        "automations": automations,
    }


async def test_plan_lists_changes_and_reviews(hass: HomeAssistant, setup) -> None:
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )

    automation = plan.files[0]
    assert automation.kind == "automation"
    assert [c.path for c in automation.changes] == [
        "automation 'Bathroom too warm': triggers[0].device_id",
        "automation 'Bathroom too warm': triggers[0].entity_id",
        "automation 'Bathroom too warm': triggers[1].device_id",
    ]
    assert [r.reason for r in automation.reviews] == [
        "device trigger 'device_offline' of zha"
    ]
    # Planning changes nothing.
    assert setup["old_dev"].id in setup["automations"].read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("pairs", "message"),
    [
        ([], "No entities"),
        ([(OLD_TEMP, OLD_BATTERY)], "does not belong to the new device"),
        ([(OLD_TEMP, "sensor.ikea_temperature")] * 2, "only be used once"),
    ],
)
async def test_plan_rejects_invalid_requests(
    hass: HomeAssistant, setup, pairs, message
) -> None:
    with pytest.raises(SwapError, match=message):
        await async_plan(hass, setup["old_dev"].id, setup["new_dev"].id, pairs)


async def test_apply_hands_over_ids_settings_and_references(
    hass: HomeAssistant, setup
) -> None:
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )

    await manager.async_apply(plan)

    taken_over = ent_reg.async_get(OLD_TEMP)
    assert taken_over.unique_id == "ikea-temp"
    assert taken_over.id == setup["new_temp"].id
    assert (taken_over.name, taken_over.icon) == ("Bad", "mdi:shower")
    assert ent_reg.async_get("sensor.ikea_temperature") is None
    assert ent_reg.async_get(OLD_BATTERY).unique_id == "ikea-battery"

    new_dev = dev_reg.async_get(setup["new_dev"].id)
    assert (new_dev.area_id, new_dev.labels) == ("bathroom", {"climate"})
    old_dev = dev_reg.async_get(setup["old_dev"].id)
    assert old_dev.disabled_by is dr.DeviceEntryDisabler.USER

    text = setup["automations"].read_text(encoding="utf-8")
    assert setup["old_dev"].id not in text
    assert setup["old_temp"].id not in text
    assert setup["new_temp"].id in text
    assert f'states("{OLD_TEMP}")' in text


async def test_old_entity_comes_back_with_its_registry_id(
    hass: HomeAssistant, setup
) -> None:
    """Undo relies on Home Assistant restoring removed entries by unique ID."""
    ent_reg = er.async_get(hass)
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    backup_id = await manager.async_apply(plan)

    with patch.object(
        hass.config_entries, "async_reload", AsyncMock(return_value=True)
    ) as reload:
        notes = await manager.async_undo(backup_id)

    assert notes == []
    assert reload.await_count == 2
    assert ent_reg.async_get("sensor.ikea_temperature").unique_id == "ikea-temp"
    assert ent_reg.async_get("sensor.ikea_temperature").id == setup["new_temp"].id
    assert ent_reg.async_get("sensor.ikea_temperature").name is None
    assert ent_reg.async_get(OLD_TEMP).id == setup["old_temp"].id

    # What the integration does on reload: create the entity again.
    restored = ent_reg.async_get_or_create(
        "sensor", "zha", "aqara-temp", config_entry=None
    )
    assert restored.entity_id == OLD_TEMP
    assert restored.id == setup["old_temp"].id
    assert restored.name == "Bad"

    assert dr.async_get(hass).async_get(setup["old_dev"].id).disabled_by is None
    assert setup["old_temp"].id in setup["automations"].read_text(encoding="utf-8")
    assert manager.backups == {}


async def test_undo_keeps_edits_made_after_the_swap(hass: HomeAssistant, setup) -> None:
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    backup_id = await manager.async_apply(plan)
    automations = setup["automations"]
    automations.write_text(
        automations.read_text(encoding="utf-8").replace("above: 25", "above: 27"),
        encoding="utf-8",
    )

    with patch.object(hass.config_entries, "async_reload", AsyncMock()):
        await manager.async_undo(backup_id)

    text = automations.read_text(encoding="utf-8")
    assert "above: 27" in text
    assert setup["old_dev"].id in text
    assert setup["new_dev"].id not in text


async def test_files_with_yaml_tags_are_not_touched(hass: HomeAssistant, setup) -> None:
    automations = setup["automations"]
    original = automations.read_text(encoding="utf-8") + "  mode: !secret mode\n"
    automations.write_text(original, encoding="utf-8")

    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    await SwapManager(hass).async_apply(plan)

    assert plan.files[0].blocked == "yaml_tags"
    assert automations.read_text(encoding="utf-8") == original


async def test_backups_survive_a_restart(hass: HomeAssistant, setup) -> None:
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    backup_id = await manager.async_apply(plan)

    reloaded = SwapManager(hass)
    await reloaded.async_load()

    assert list(reloaded.backups) == [backup_id]


async def test_expected_recorder_messages_are_hidden(
    hass: HomeAssistant, setup, caplog
) -> None:
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    await SwapManager(hass).async_apply(plan)
    logger = logging.getLogger("homeassistant.components.recorder.entity_registry")

    logger.warning("Cannot migrate %s to %s", "sensor.ikea_temperature", OLD_TEMP)
    logger.warning("Cannot migrate %s to %s", "sensor.other", OLD_TEMP)

    assert "Cannot migrate sensor.ikea_temperature" not in caplog.text
    assert "sensor.other" in caplog.text


async def test_dashboards_are_rewritten_and_restored(
    hass: HomeAssistant, setup
) -> None:
    await async_setup_component(hass, "lovelace", {})
    dashboard = hass.data[LOVELACE_DATA].dashboards[None]
    original = {
        "views": [
            {"cards": [{"type": "tile", "entity": OLD_TEMP}]},
            {
                "cards": [
                    {"type": "custom:device-card", "device_id": setup["old_dev"].id}
                ]
            },
        ]
    }
    await dashboard.async_save(original)
    manager = SwapManager(hass)

    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    assert [c.path for c in plan.dashboards[0].changes] == [
        "dashboard 'Overview': views[1].cards[0].device_id"
    ]
    backup_id = await manager.async_apply(plan)

    saved = await dashboard.async_load(False)
    assert saved["views"][1]["cards"][0]["device_id"] == setup["new_dev"].id
    assert saved["views"][0]["cards"][0]["entity"] == OLD_TEMP

    with patch.object(hass.config_entries, "async_reload", AsyncMock()):
        await manager.async_undo(backup_id)
    assert await dashboard.async_load(False) == original


async def test_yaml_files_are_reported_not_changed(
    hass: HomeAssistant, setup, tmp_path: Path
) -> None:
    package = tmp_path / "packages" / "bathroom.yaml"
    package.parent.mkdir()
    text = f"homeassistant:\n  customize: {{}}\n# device {setup['old_dev'].id}\n"
    package.write_text(text, encoding="utf-8")

    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    await SwapManager(hass).async_apply(plan)

    assert [(r.where, r.reason) for r in plan.reports] == [
        ("packages/bathroom.yaml", "yaml_file")
    ]
    assert package.read_text(encoding="utf-8") == text


async def test_tidier_ids_take_their_references_along(
    hass: HomeAssistant, setup
) -> None:
    ent_reg = er.async_get(hass)
    hass.states.async_set(OLD_BATTERY, "90", {"friendly_name": "Bad Batterie"})
    hass.states.async_set(OLD_TEMP, "21", {"friendly_name": "Bad Temperatur"})

    suggestions = await async_suggest_ids(hass, [OLD_TEMP, OLD_BATTERY])
    assert suggestions == {
        OLD_BATTERY: {"id": "sensor.bad_batterie", "used_in": []},
        # The automation's template uses it; Nine Lives adjusts that along.
        OLD_TEMP: {"id": "sensor.bad_temperatur", "used_in": ["automations.yaml"]},
    }
    new_ids = {old: s["id"] for old, s in suggestions.items()}

    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"], new_ids
    )
    backup_id = await manager.async_apply(plan)

    assert ent_reg.async_get("sensor.bad_batterie").unique_id == "ikea-battery"
    assert ent_reg.async_get("sensor.bad_temperatur").unique_id == "ikea-temp"
    assert ent_reg.async_get(OLD_TEMP) is None
    text = setup["automations"].read_text(encoding="utf-8")
    assert 'states("sensor.bad_temperatur")' in text
    assert OLD_TEMP not in text

    with patch.object(hass.config_entries, "async_reload", AsyncMock()):
        await manager.async_undo(backup_id)
    assert ent_reg.async_get("sensor.ikea_battery").unique_id == "ikea-battery"
    assert ent_reg.async_get("sensor.bad_batterie") is None
    assert f'states("{OLD_TEMP}")' in setup["automations"].read_text(encoding="utf-8")
    restored = ent_reg.async_get_or_create("sensor", "zha", "aqara-battery")
    assert restored.entity_id == OLD_BATTERY


async def test_ids_used_where_nine_lives_cannot_adjust_stay(
    hass: HomeAssistant, setup, tmp_path: Path
) -> None:
    package = tmp_path / "packages" / "bathroom.yaml"
    package.parent.mkdir()
    package.write_text(f"sensor:\n  - platform: x\n    source: {OLD_TEMP}\n")
    hass.states.async_set(OLD_TEMP, "21", {"friendly_name": "Bad Temperatur"})

    assert await async_suggest_ids(hass, [OLD_TEMP]) == {}
    with pytest.raises(SwapError, match="packages/bathroom.yaml"):
        await async_plan(
            hass,
            setup["old_dev"].id,
            setup["new_dev"].id,
            setup["pairs"],
            {OLD_TEMP: "sensor.bad_temperatur"},
        )


async def test_group_helpers_and_energy_follow_a_tidier_id(
    hass: HomeAssistant, setup
) -> None:
    group = MockConfigEntry(
        domain="group",
        title="Bathroom",
        options={"group_type": "sensor", "entities": [OLD_BATTERY, "sensor.other"]},
    )
    group.add_to_hass(hass)
    prefs = {
        "energy_sources": [],
        "device_consumption": [{"stat_consumption": OLD_BATTERY}],
        "device_consumption_water": [],
    }
    saved = AsyncMock()
    manager = SwapManager(hass)
    with (
        patch(
            "custom_components.nine_lives.scan.async_energy_prefs",
            AsyncMock(return_value=prefs),
        ),
        patch("custom_components.nine_lives.scan.async_save_energy_prefs", saved),
        patch.object(hass.config_entries, "async_reload", AsyncMock()),
    ):
        plan = await async_plan(
            hass,
            setup["old_dev"].id,
            setup["new_dev"].id,
            setup["pairs"],
            {OLD_BATTERY: "sensor.bad_batterie"},
        )
        assert [p.kind for p in plan.settings] == ["helper", "energy"]
        await manager.async_apply(plan)

    assert group.options["entities"] == ["sensor.bad_batterie", "sensor.other"]
    assert saved.await_args.args[1]["device_consumption"] == [
        {"stat_consumption": "sensor.bad_batterie"}
    ]


async def test_swap_notifies_and_undo_dismisses(hass: HomeAssistant, setup) -> None:
    await async_setup_component(hass, "persistent_notification", {})
    hass.config.language = "de"
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )

    backup_id = await manager.async_apply(plan)

    notification = _notifications(hass)[f"nine_lives_{backup_id}"]
    assert notification["title"] == "Nine Lives: Aqara ersetzt"
    assert "**IKEA** führt **Aqara** fort: 2 Entitäten" in notification["message"]

    with patch.object(hass.config_entries, "async_reload", AsyncMock()):
        await manager.async_undo(backup_id)
    assert f"nine_lives_{backup_id}" not in _notifications(hass)


def _notifications(hass: HomeAssistant) -> dict:
    return persistent_notification._async_get_or_create_notifications(hass)


async def test_history_keeps_what_a_swap_did(hass: HomeAssistant, setup) -> None:
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    swap_id = await manager.async_apply(plan)

    entry = manager.history[swap_id]
    assert (entry["old_device"], entry["new_device"]) == ("Aqara", "IKEA")
    assert entry["pairs"][0] == {
        "old": OLD_TEMP,
        "new": "sensor.ikea_temperature",
        "final": OLD_TEMP,
    }
    assert "automation 'Bathroom too warm': triggers[0].device_id" in entry["changes"]
    assert [r["reason"] for r in entry["reviews"]] == [
        "device trigger 'device_offline' of zha"
    ]

    with patch.object(hass.config_entries, "async_reload", AsyncMock()):
        await manager.async_undo(swap_id)

    # The backup is gone, the history stays with the time of the undo.
    assert swap_id not in manager.backups
    assert manager.history[swap_id]["undone"] is not None
    reloaded = SwapManager(hass)
    await reloaded.async_load()
    assert reloaded.history[swap_id]["undone"] == manager.history[swap_id]["undone"]


async def test_old_backups_get_a_history_entry(hass: HomeAssistant, setup) -> None:
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    swap_id = await manager.async_apply(plan)
    # A swap from before the history existed: only the backup is stored.
    manager.history.clear()
    await manager._async_save()

    reloaded = SwapManager(hass)
    await reloaded.async_load()

    entry = reloaded.history[swap_id]
    assert [p["final"] for p in entry["pairs"]] == [OLD_TEMP, OLD_BATTERY]
    assert entry["changes"] == []


async def test_no_undo_once_the_old_device_is_removed(
    hass: HomeAssistant, setup
) -> None:
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    swap_id = await manager.async_apply(plan)
    assert manager.can_undo(swap_id)

    # What happens when the user removes the old device from its integration.
    dr.async_get(hass).async_remove_device(setup["old_dev"].id)

    assert manager.old_device_removed(swap_id)
    assert not manager.can_undo(swap_id)
    with pytest.raises(SwapError, match="old device was removed"):
        await manager.async_undo(swap_id)


async def _remove_old_device(hass: HomeAssistant, setup) -> None:
    """What happens when the old device is deleted in its manufacturer's app."""
    dr.async_get(hass).async_remove_device(setup["old_dev"].id)
    await hass.async_block_till_done()
    for entity_id in (OLD_TEMP, OLD_BATTERY):
        hass.states.async_remove(entity_id)


async def test_removed_device_is_found_with_its_entities(
    hass: HomeAssistant, setup
) -> None:
    await _remove_old_device(hass, setup)

    found = deleted.removed_devices(hass)

    assert [d.id for d in found] == [setup["old_dev"].id]
    assert [e.entity_id for e in found[0].entities] == [OLD_BATTERY, OLD_TEMP]
    assert found[0].name == "bathroom_battery, bathroom_temperature"


async def test_swap_from_a_removed_device(hass: HomeAssistant, setup) -> None:
    ent_reg = er.async_get(hass)
    ent_reg.async_update_entity_options(OLD_TEMP, "sensor", {"display_precision": 1})
    await _remove_old_device(hass, setup)
    manager = SwapManager(hass)

    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    assert plan.from_deleted
    swap_id = await manager.async_apply(plan)

    taken_over = ent_reg.async_get(OLD_TEMP)
    assert taken_over.unique_id == "ikea-temp"
    assert (taken_over.name, taken_over.icon) == ("Bad", "mdi:shower")
    assert taken_over.options["sensor"] == {"display_precision": 1}
    assert ent_reg.async_get(OLD_BATTERY).unique_id == "ikea-battery"
    text = setup["automations"].read_text(encoding="utf-8")
    assert setup["old_dev"].id not in text
    assert setup["old_temp"].id not in text
    # The old device cannot return, so there is nothing to undo and no backup kept.
    assert manager.history[swap_id]["from_deleted"]
    assert swap_id not in manager.backups
    assert not manager.can_undo(swap_id)


async def test_removed_device_entities_must_be_free(hass: HomeAssistant, setup) -> None:
    await _remove_old_device(hass, setup)
    # Someone gave another entity the old ID in the meantime.
    ent_reg = er.async_get(hass)
    ent_reg.async_update_entity(
        setup["new_battery"].entity_id, new_entity_id=OLD_BATTERY
    )

    with pytest.raises(SwapError, match="does not belong"):
        await async_plan(
            hass,
            setup["old_dev"].id,
            setup["new_dev"].id,
            [(OLD_TEMP, "sensor.ikea_temperature"), (OLD_BATTERY, OLD_BATTERY)],
        )


async def test_devices_removed_together_keep_their_own_entities(
    hass: HomeAssistant,
) -> None:
    """Two lights removed at once: unique IDs that contain the device identifier
    tell which entities belong to which device."""
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    bridge = MockConfigEntry(domain="matter")
    bridge.add_to_hass(hass)
    devices = {}
    for node in ("0C-45", "0C-27"):
        device = dev_reg.async_get_or_create(
            config_entry_id=bridge.entry_id,
            identifiers={("matter", f"deviceid_D8DE4CEB-{node}")},
        )
        devices[node] = device.id
        for kind in ("MatterLight-6-0", "IdentifyButton-3-1"):
            domain = "light" if "Light" in kind else "button"
            ent_reg.async_get_or_create(
                domain,
                "matter",
                f"D8DE4CEB-{node}-{node[-2:]}-{kind}",
                config_entry=bridge,
                device_id=device.id,
            )
    for device_id in devices.values():
        dev_reg.async_remove_device(device_id)
    await hass.async_block_till_done()

    found = {d.id: d for d in deleted.removed_devices(hass)}

    first = found[devices["0C-45"]]
    assert sorted(e.unique_id for e in first.entities) == [
        "D8DE4CEB-0C-45-45-IdentifyButton-3-1",
        "D8DE4CEB-0C-45-45-MatterLight-6-0",
    ]
    assert len(found[devices["0C-27"]].entities) == 2


def test_identifiers_with_more_than_two_parts() -> None:
    """Some integrations store identifiers as longer tuples."""
    device = SimpleNamespace(
        identifiers={
            ("legacy", "bridge-1234", "light-5678"),
            ("matter", "deviceid_ABC-0C-45"),
        }
    )

    patterns = deleted._identifier_patterns(device)

    assert any(p.search("light-5678-brightness") for p in patterns)
    assert any(p.search("ABC-0C-45-45-MatterLight-6-0") for p in patterns)


async def test_device_without_own_entities_takes_none_of_others(
    hass: HomeAssistant,
) -> None:
    """A light whose entities were already taken over must not offer those of
    another light removed in the same moment."""
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    bridge = MockConfigEntry(domain="matter")
    bridge.add_to_hass(hass)
    taken = dev_reg.async_get_or_create(
        config_entry_id=bridge.entry_id,
        identifiers={("matter", "deviceid_ABCDEF-0C-27")},
    )
    other = dev_reg.async_get_or_create(
        config_entry_id=bridge.entry_id,
        identifiers={("matter", "deviceid_ABCDEF-0C-45")},
    )
    ent_reg.async_get_or_create(
        "light",
        "matter",
        "ABCDEF-0C-45-45-MatterLight",
        config_entry=bridge,
        device_id=other.id,
    )
    dev_reg.async_remove_device(taken.id)
    dev_reg.async_remove_device(other.id)
    await hass.async_block_till_done()

    found = {d.id: d for d in deleted.removed_devices(hass)}

    assert taken.id not in found
    assert [e.unique_id for e in found[other.id].entities] == [
        "ABCDEF-0C-45-45-MatterLight"
    ]


async def test_removed_entity_id_used_by_an_earlier_device_too(
    hass: HomeAssistant,
) -> None:
    """Deleted entries can share an entity ID; the swap uses the removed device's."""
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    bridge = MockConfigEntry(domain="matter")
    bridge.add_to_hass(hass)

    def lamp(node: str, object_id: str = "dining"):
        device = dev_reg.async_get_or_create(
            config_entry_id=bridge.entry_id,
            identifiers={("matter", f"deviceid_ABCDEF-0C-{node}")},
        )
        entry = ent_reg.async_get_or_create(
            "light",
            "matter",
            f"ABCDEF-0C-{node}-{node}-MatterLight",
            config_entry=bridge,
            device_id=device.id,
            suggested_object_id=object_id,
        )
        return device, entry

    earlier, _ = lamp("11")
    dev_reg.async_remove_device(earlier.id)
    await hass.async_block_till_done()
    removed, removed_light = lamp("22")
    assert removed_light.entity_id == "light.dining"
    dev_reg.async_remove_device(removed.id)
    await hass.async_block_till_done()
    new, new_light = lamp("33", "new_lamp")

    plan = await async_plan(
        hass, removed.id, new.id, [("light.dining", new_light.entity_id)]
    )
    await SwapManager(hass).async_apply(plan)

    assert plan.id_map[removed_light.id] == new_light.id
    assert ent_reg.async_get("light.dining").unique_id == "ABCDEF-0C-33-33-MatterLight"


async def test_tidier_id_may_reuse_a_freed_new_entity_id(
    hass: HomeAssistant, setup
) -> None:
    """A tidier ID targeting a later pair's new_id succeeds in the second pass."""
    ent_reg = er.async_get(hass)
    manager = SwapManager(hass)
    plan = await async_plan(
        hass,
        setup["old_dev"].id,
        setup["new_dev"].id,
        setup["pairs"],
        {OLD_TEMP: "sensor.ikea_battery"},
    )
    backup_id = await manager.async_apply(plan)

    assert ent_reg.async_get("sensor.ikea_battery").unique_id == "ikea-temp"
    assert ent_reg.async_get(OLD_BATTERY).unique_id == "ikea-battery"

    with patch.object(hass.config_entries, "async_reload", AsyncMock()):
        await manager.async_undo(backup_id)
    assert ent_reg.async_get("sensor.ikea_temperature").unique_id == "ikea-temp"
    assert ent_reg.async_get("sensor.ikea_battery").unique_id == "ikea-battery"
    assert ent_reg.async_get(OLD_TEMP).unique_id == "aqara-temp"


async def test_suggest_ids_skips_state_collisions_and_duplicates(
    hass: HomeAssistant, setup
) -> None:
    hass.states.async_set(OLD_TEMP, "21", {"friendly_name": "Bad"})
    hass.states.async_set(OLD_BATTERY, "90", {"friendly_name": "Bad"})
    assert await async_suggest_ids(hass, [OLD_TEMP, OLD_BATTERY]) == {}

    hass.states.async_set(OLD_TEMP, "21", {"friendly_name": "Bad Temperatur"})
    hass.states.async_set("sensor.bad_temperatur", "1")
    assert await async_suggest_ids(hass, [OLD_TEMP]) == {}


async def test_hidden_disabled_and_extra_options_follow_swap(
    hass: HomeAssistant, setup
) -> None:
    ent_reg = er.async_get(hass)
    ent_reg.async_update_entity(OLD_TEMP, hidden_by=er.RegistryEntryHider.USER)
    ent_reg.async_update_entity(
        "sensor.ikea_temperature",
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    ent_reg.async_update_entity_options(
        "sensor.ikea_temperature", "sensor", {"display_precision": 2}
    )

    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    backup_id = await manager.async_apply(plan)

    swapped = ent_reg.async_get(OLD_TEMP)
    assert swapped.disabled_by is None
    assert swapped.hidden_by is er.RegistryEntryHider.USER
    assert "sensor" not in swapped.options

    with patch.object(hass.config_entries, "async_reload", AsyncMock()):
        await manager.async_undo(backup_id)
    reverted = ent_reg.async_get("sensor.ikea_temperature")
    assert reverted.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert reverted.hidden_by is None
    assert reverted.options["sensor"] == {"display_precision": 2}


async def test_subentry_references_block_tidier_id(hass: HomeAssistant, setup) -> None:
    entry = MockConfigEntry(
        domain="other_integration",
        title="Extra",
        subentries_data=[
            ConfigSubentryData(
                data={"entity_id": OLD_TEMP},
                subentry_type="item",
                title="Item",
                unique_id="item-1",
            )
        ],
    )
    entry.add_to_hass(hass)
    hass.states.async_set(OLD_TEMP, "21", {"friendly_name": "Bad Temperatur"})

    assert await async_suggest_ids(hass, [OLD_TEMP]) == {}
    with pytest.raises(SwapError, match="other_integration"):
        await async_plan(
            hass,
            setup["old_dev"].id,
            setup["new_dev"].id,
            setup["pairs"],
            {OLD_TEMP: "sensor.bad_temperatur"},
        )


async def test_malformed_yaml_raises_swap_error(hass: HomeAssistant, setup) -> None:
    setup["automations"].write_text(
        f"device_id: {setup['old_dev'].id}\n  bad: [unclosed\n", encoding="utf-8"
    )
    with pytest.raises(SwapError, match="automations.yaml"):
        await async_plan(hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"])


async def _undo(hass: HomeAssistant, manager: SwapManager, backup_id: str) -> list[str]:
    with patch.object(
        hass.config_entries, "async_reload", AsyncMock(return_value=True)
    ):
        return await manager.async_undo(backup_id)


def _give_own_area(hass: HomeAssistant, entity_id: str, name: str) -> str:
    """Put an entity with a name of its own into an area of its own."""
    area = ar.async_get(hass).async_create(name)
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "sensor",
        ent_reg.async_get(entity_id).platform,
        ent_reg.async_get(entity_id).unique_id,
        original_name="Reading",
    )
    ent_reg.async_update_entity(entity_id, name=None, area_id=area.id)
    return area.id


async def test_own_area_stays_with_a_named_entity(hass: HomeAssistant, setup) -> None:
    ent_reg = er.async_get(hass)
    kitchen = ar.async_get(hass).async_create("Kitchen").id
    ent_reg.async_update_entity(OLD_TEMP, area_id=kitchen)
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    assert plan.areas == []

    backup_id = await manager.async_apply(plan)

    assert ent_reg.async_get(OLD_TEMP).area_id == kitchen
    assert dr.async_get(hass).async_get(setup["new_dev"].id).area_id == "bathroom"

    assert await _undo(hass, manager, backup_id) == []
    assert ent_reg.async_get(OLD_TEMP).area_id == kitchen
    assert ent_reg.async_get("sensor.ikea_temperature").area_id is None


async def test_area_of_an_unnamed_entity_goes_to_the_device(
    hass: HomeAssistant, setup
) -> None:
    """Home Assistant refuses it on the entity; the swap must not stop halfway.

    The second pair has the area, so without the check the first one was already
    swapped when the error came, and the automation still used the old device.
    """
    ent_reg = er.async_get(hass)
    kitchen = _give_own_area(hass, OLD_BATTERY, "Kitchen")
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    expected = {
        "entity_id": OLD_BATTERY,
        "area": "Kitchen",
        "device_area": "Kitchen",
        "moves": True,
    }
    assert plan.as_dict()["areas"] == [expected]

    backup_id = await manager.async_apply(plan)

    assert ent_reg.async_get(OLD_BATTERY).unique_id == "ikea-battery"
    assert ent_reg.async_get(OLD_BATTERY).area_id is None
    new_dev = dr.async_get(hass).async_get(setup["new_dev"].id)
    assert (new_dev.area_id, new_dev.labels) == (kitchen, {"climate"})
    assert setup["old_dev"].id not in setup["automations"].read_text(encoding="utf-8")
    assert manager.history[backup_id]["areas"] == [expected]

    assert await _undo(hass, manager, backup_id) == []
    assert ent_reg.async_get(OLD_BATTERY).unique_id == "aqara-battery"
    assert ent_reg.async_get(OLD_BATTERY).area_id == kitchen
    assert dr.async_get(hass).async_get(setup["new_dev"].id).area_id is None


async def test_new_device_keeps_its_area(hass: HomeAssistant, setup) -> None:
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    _give_own_area(hass, OLD_TEMP, "Kitchen")
    hall = ar.async_get(hass).async_create("Hall").id
    dev_reg.async_update_device(setup["new_dev"].id, area_id=hall)
    plan = await async_plan(
        hass,
        setup["old_dev"].id,
        setup["new_dev"].id,
        setup["pairs"],
        {OLD_TEMP: "sensor.cooker"},
    )

    await SwapManager(hass).async_apply(plan)

    assert [(a.entity_id, a.area, a.device_area, a.moves) for a in plan.areas] == [
        ("sensor.cooker", "Kitchen", "Hall", False)
    ]
    assert ent_reg.async_get("sensor.cooker").area_id is None
    assert dev_reg.async_get(setup["new_dev"].id).area_id == hall


async def test_only_one_area_fits_the_new_device(hass: HomeAssistant, setup) -> None:
    kitchen = _give_own_area(hass, OLD_TEMP, "Kitchen")
    _give_own_area(hass, OLD_BATTERY, "Hall")
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )

    await SwapManager(hass).async_apply(plan)

    assert [(a.area, a.device_area, a.moves) for a in plan.areas] == [
        ("Kitchen", "Kitchen", True),
        ("Hall", "Kitchen", False),
    ]
    assert dr.async_get(hass).async_get(setup["new_dev"].id).area_id == kitchen


async def test_undo_skips_deleted_areas_and_labels(hass: HomeAssistant, setup) -> None:
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    area_reg = ar.async_get(hass)
    label_reg = lr.async_get(hass)
    kitchen = area_reg.async_create("Kitchen").id
    wet = label_reg.async_create("Wet").label_id
    ent_reg.async_update_entity(OLD_TEMP, area_id=kitchen, labels={wet, "climate"})
    dev_reg.async_update_device(
        setup["new_dev"].id, area_id=kitchen, labels={wet, "climate"}
    )
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    backup_id = await manager.async_apply(plan)
    area_reg.async_delete(kitchen)
    label_reg.async_delete(wet)
    await hass.async_block_till_done()

    notes = await _undo(hass, manager, backup_id)

    assert notes == [f"area_gone:{kitchen}", f"label_gone:{wet}"]
    assert manager.history[backup_id]["notes"] == notes
    old_temp = ent_reg.async_get(OLD_TEMP)
    assert old_temp.unique_id == "aqara-temp"
    assert (old_temp.name, old_temp.area_id) == ("Bad", None)
    assert old_temp.labels == {"climate"}
    new_dev = dev_reg.async_get(setup["new_dev"].id)
    assert (new_dev.area_id, new_dev.labels) == (None, {"climate"})
    assert setup["old_dev"].id in setup["automations"].read_text(encoding="utf-8")


@pytest.mark.parametrize("old_backup", [False, True])
async def test_undo_gives_the_new_entity_its_own_area_back(
    hass: HomeAssistant, setup, old_backup: bool
) -> None:
    """Undo creates the entry again; without its name the area would be refused."""
    ent_reg = er.async_get(hass)
    hall = _give_own_area(hass, "sensor.ikea_temperature", "Hall")
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    backup_id = await manager.async_apply(plan)
    if old_backup:
        # Backups from before 1.4.2 do not have these.
        for pair in manager.backups[backup_id]["pairs"]:
            for snap in pair.values():
                del snap["original_name"], snap["has_entity_name"]

    assert await _undo(hass, manager, backup_id) == []

    restored = ent_reg.async_get("sensor.ikea_temperature")
    assert (restored.unique_id, restored.area_id) == ("ikea-temp", hall)
    assert restored.original_name == "Reading"


async def test_undo_when_an_unnamed_entity_had_an_area(
    hass: HomeAssistant, setup
) -> None:
    """Home Assistant keeps such areas from before 2026.10 but refuses new ones."""
    ent_reg = er.async_get(hass)
    _give_own_area(hass, "sensor.ikea_temperature", "Hall")
    ent_reg.async_get_or_create("sensor", "matter", "ikea-temp", original_name=None)
    assert ent_reg.async_get("sensor.ikea_temperature").area_id == "hall"
    manager = SwapManager(hass)
    plan = await async_plan(
        hass, setup["old_dev"].id, setup["new_dev"].id, setup["pairs"]
    )
    backup_id = await manager.async_apply(plan)

    notes = await _undo(hass, manager, backup_id)

    assert notes == ["area_needs_name:sensor.ikea_temperature"]
    assert ent_reg.async_get("sensor.ikea_temperature").area_id is None
    assert ent_reg.async_get(OLD_TEMP).unique_id == "aqara-temp"
