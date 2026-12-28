"""Plan, apply and undo a device swap.

The new entities take over the entity IDs of the old ones, so everything that refers
to an entity ID (automations, dashboards, templates, history) keeps working. To keep
the history continuous, the old registry entries are removed before the new entities
are renamed: the recorder then leaves the old history under the ID and the new entity
continues it. Home Assistant keeps removed entries as "deleted entities", so when the
old integration creates them again, they come back with their registry ID and settings,
which is what undo relies on.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import os
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from homeassistant.config import (
    AUTOMATION_CONFIG_PATH,
    SCENE_CONFIG_PATH,
    SCRIPT_CONFIG_PATH,
)
from homeassistant.core import HomeAssistant, callback, valid_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.file import write_utf8_file_atomic
from homeassistant.util.yaml import dump, parse_yaml

from . import deleted, energy, followers, notice, scan
from .const import DOMAIN
from .references import Change, Review, rewrite

CONFIG_FILES = {
    "automation": AUTOMATION_CONFIG_PATH,
    "script": SCRIPT_CONFIG_PATH,
    "scene": SCENE_CONFIG_PATH,
}

_LOGGER = logging.getLogger(__name__)
# The recorder logs that it cannot move the new entity's history onto the taken-over
# ID. That is intended (the old history stays there), so these messages are hidden.
_RECORDER_LOGGERS = (
    "homeassistant.components.recorder.entity_registry",
    "homeassistant.components.recorder.table_managers.statistics_meta",
)
_FILTER_SECONDS = 120

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.backups"


class SwapError(HomeAssistantError):
    """The swap cannot be planned or applied."""


@dataclass
class FilePlan:
    """What happens to one of the config files."""

    kind: str
    path: str
    original: str
    new_text: str | None = None
    changes: list[Change] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)
    blocked: str | None = None


@dataclass
class AreaChange:
    """The area of an old entity that its successor cannot have itself.

    moves tells whether the new device takes the area over. Otherwise the device is
    already in another one (device_area), which it keeps.
    """

    entity_id: str
    area: str
    device_area: str
    moves: bool


@dataclass
class Plan:
    """Everything a swap will change, shown as preview before it is applied."""

    old_device_id: str
    new_device_id: str
    pairs: list[tuple[str, str]]
    id_map: dict[str, str]
    files: list[FilePlan]
    dashboards: list[scan.DashboardPlan] = field(default_factory=list)
    reports: list[scan.Report] = field(default_factory=list)
    # Tidier IDs the user chose: old entity ID -> ID the new entity ends up with.
    new_ids: dict[str, str] = field(default_factory=dict)
    # The old device is already removed; the old entities are deleted registry entries.
    from_deleted: bool = False
    # Helpers and the energy dashboard that use an entity whose ID changes.
    settings: list[scan.SettingsPlan] = field(default_factory=list)
    # Other integrations on the old device: Battery Notes moves along, others stay.
    attached: list[dict[str, Any]] = field(default_factory=list)
    # Areas of old entities that go to the new device or are left out.
    areas: list[AreaChange] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "old_device_id": self.old_device_id,
            "new_device_id": self.new_device_id,
            "pairs": [
                {"old": o, "new": n, "final": self.new_ids.get(o, o)}
                for o, n in self.pairs
            ],
            "files": [
                {
                    "kind": f.kind,
                    "changes": [asdict(c) for c in f.changes],
                    "reviews": [asdict(r) for r in f.reviews],
                    "blocked": f.blocked,
                }
                for f in self.files
            ]
            + [
                {
                    "kind": "dashboard",
                    "changes": [asdict(c) for c in d.changes],
                    "reviews": [asdict(r) for r in d.reviews],
                    "blocked": None,
                }
                for d in self.dashboards
            ]
            + [
                {
                    "kind": p.kind,
                    "changes": [asdict(c) for c in p.changes],
                    "reviews": [],
                    "blocked": None,
                }
                for p in self.settings
            ],
            "reports": [asdict(r) for r in self.reports],
            "from_deleted": self.from_deleted,
            "attached": self.attached,
            "areas": [asdict(a) for a in self.areas],
        }


def _needs_device_area(entry: er.RegistryEntry, name: str | None) -> bool:
    """Whether Home Assistant refuses this entity an area of its own.

    An entity without a name of its own stands for its device and is where the device
    is. name is the one the user gives it, None for the name from the integration.
    """
    if name is None:
        name = entry.original_name_unprefixed
    return not (entry.original_name if name is None else name)


def _plan_areas(
    hass: HomeAssistant,
    entities: list[tuple[str, str | None, str | None, er.RegistryEntry]],
    device_area: str | None,
) -> tuple[list[AreaChange], str | None]:
    """Where the old entities' own areas go when their successors cannot have them.

    entities lists the final ID, name and area of each old entity with its successor.
    Also returns the area the new device ends up in: its own one, else the first area
    it takes over from an entity.
    """
    area_reg = ar.async_get(hass)

    def _name(area_id: str) -> str:
        area = area_reg.async_get_area(area_id)
        return area.name if area else area_id

    changes = []
    for entity_id, name, area_id, successor in entities:
        if (
            area_id is None
            or area_id == device_area
            or area_reg.async_get_area(area_id) is None
            or not _needs_device_area(successor, name)
        ):
            continue
        moves = device_area is None
        device_area = device_area or area_id
        changes.append(AreaChange(entity_id, _name(area_id), _name(device_area), moves))
    return changes, device_area


def _drop_missing(hass: HomeAssistant, saved: dict[str, Any]) -> list[str]:
    """Drop an area and labels that were deleted meanwhile; return notes about them.

    Home Assistant refuses them since 2026.12.
    """
    notes = []
    area_id = saved["area_id"]
    if area_id is not None and ar.async_get(hass).async_get_area(area_id) is None:
        saved["area_id"] = None
        notes.append(f"area_gone:{area_id}")
    label_reg = lr.async_get(hass)
    missing = [i for i in saved["labels"] if label_reg.async_get_label(i) is None]
    saved["labels"] = [i for i in saved["labels"] if i not in missing]
    return notes + [f"label_gone:{label_id}" for label_id in missing]


def _item_label(kind: str, data: Any, key: Any) -> str:
    """A readable name for one automation, script or scene."""
    if isinstance(data, dict):
        name = data.get("alias") or data.get("name") or data.get("id")
        if name:
            return f"{kind} '{name}'"
    return f"{kind} {key}"


def _plan_file(
    kind: str,
    path: str,
    text: str,
    id_map: dict[str, str],
    entity_domains: dict[str, str],
    new_integrations: set[str],
    renames: dict[str, str] | None = None,
) -> FilePlan:
    plan = FilePlan(kind, path, text)
    renames = renames or {}
    if not any(old_id in text for old_id in id_map) and not any(
        scan.is_referenced(old, [text]) for old in renames
    ):
        return plan
    if scan.YAML_TAG_RE.search(text):
        # A code the panel translates: the file uses !secret, !include and the like.
        plan.blocked = "yaml_tags"
        return plan

    try:
        data = parse_yaml(text)
    except HomeAssistantError as err:
        raise SwapError(f"Cannot read {os.path.basename(path)}: {err}") from err
    items = data.items() if isinstance(data, dict) else enumerate(data or [])
    new_data: dict | list = {} if isinstance(data, dict) else []
    for key, item in items:
        result = rewrite(item, id_map, entity_domains, new_integrations, renames)
        label = _item_label(kind, item, key)
        plan.changes += [
            Change(f"{label}: {c.path}", c.old, c.new) for c in result.changes
        ]
        plan.reviews += [Review(f"{label}: {r.path}", r.reason) for r in result.reviews]
        if isinstance(new_data, dict):
            new_data[key] = result.config
        else:
            new_data.append(result.config)
    if plan.changes:
        plan.new_text = dump(new_data)
    return plan


def _read(path: str) -> str | None:
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as file:
        return file.read()


async def async_plan(
    hass: HomeAssistant,
    old_device_id: str,
    new_device_id: str,
    pairs: list[tuple[str, str]],
    new_ids: dict[str, str] | None = None,
) -> Plan:
    """Check the request and work out every change, without changing anything.

    new_ids optionally gives a tidier ID for some old entity IDs; it is only allowed
    when nothing refers to the old ID.
    """
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    if old_device_id == new_device_id:
        raise SwapError("Old and new device are the same")
    from_deleted = dev_reg.async_get(old_device_id) is None
    removed = deleted.removed_device(hass, old_device_id) if from_deleted else None
    if from_deleted and removed is None:
        raise SwapError("Device not found")
    if not dev_reg.async_get(new_device_id):
        raise SwapError("Device not found")
    if not pairs:
        raise SwapError("No entities to swap")
    olds = [o for o, _ in pairs]
    news = [n for _, n in pairs]
    if len(set(olds)) != len(olds) or len(set(news)) != len(news):
        raise SwapError("Every entity may only be used once")

    id_map = {old_device_id: new_device_id}
    entity_domains: dict[str, str] = {}
    entities = []
    for old, new in pairs:
        new_entry = ent_reg.async_get(new)
        if from_deleted:
            old_entry = deleted.removed_entry(removed, old) if removed else None
            if old_entry is None:
                raise SwapError(f"{old} does not belong to the old device")
        else:
            old_entry = ent_reg.async_get(old)
            if not old_entry or old_entry.device_id != old_device_id:
                raise SwapError(f"{old} does not belong to the old device")
        if not new_entry or new_entry.device_id != new_device_id:
            raise SwapError(f"{new} does not belong to the new device")
        if old_entry.domain != new_entry.domain:
            raise SwapError(f"{old} and {new} are of different types")
        id_map[old_entry.id] = new_entry.id
        entity_domains[new_entry.id] = new_entry.domain
        entities.append((old, old_entry.name, old_entry.area_id, new_entry))

    new_device = dev_reg.async_get(new_device_id)
    new_integrations = set()
    if new_device and new_device.config_entry_id:
        entry = hass.config_entries.async_get_entry(new_device.config_entry_id)
        if entry:
            new_integrations.add(entry.domain)

    new_ids = await _async_check_new_ids(hass, olds, news, new_ids or {})
    files = []
    for kind, name in CONFIG_FILES.items():
        path = hass.config.path(name)
        text = await hass.async_add_executor_job(_read, path)
        if text is not None:
            files.append(
                _plan_file(
                    kind, path, text, id_map, entity_domains, new_integrations, new_ids
                )
            )
    dashboards, reports = await scan.async_plan_dashboards(
        hass, id_map, entity_domains, new_integrations, new_ids
    )
    reports += await scan.async_yaml_reports(hass, id_map)
    settings, setting_reports = await scan.async_plan_settings(hass, new_ids)
    reports += setting_reports
    areas, _ = _plan_areas(
        hass,
        [(new_ids.get(old, old), *rest) for old, *rest in entities],
        new_device.area_id if new_device else None,
    )
    attached = await followers.async_preview(
        hass, old_device_id, dev_reg.async_get(new_device_id), set(olds)
    )
    return Plan(
        old_device_id,
        new_device_id,
        pairs,
        id_map,
        files,
        dashboards,
        reports,
        new_ids,
        from_deleted,
        settings,
        attached,
        areas,
    )


async def _async_check_new_ids(
    hass: HomeAssistant, olds: list[str], news: list[str], new_ids: dict[str, str]
) -> dict[str, str]:
    """Only unused old IDs may change, and only to a free ID of the same type."""
    new_ids = {old: new for old, new in new_ids.items() if new and new != old}
    if not new_ids:
        return {}
    ent_reg = er.async_get(hass)
    usage = await scan.async_entity_usage(hass, list(new_ids))
    targets = list(new_ids.values())
    for old, target in new_ids.items():
        if old not in olds:
            raise SwapError(f"{old} is not swapped")
        if not valid_entity_id(target) or target.split(".")[0] != old.split(".")[0]:
            raise SwapError(f"{target} is not a valid ID for {old}")
        if targets.count(target) > 1 or target in olds:
            raise SwapError(f"{target} is used twice")
        taken = ent_reg.async_get(target) or hass.states.get(target)
        if taken and target not in news:
            raise SwapError(f"{target} is already taken")
        # Places Nine Lives cannot adjust keep the ID from changing.
        if blocked := usage[old][1]:
            raise SwapError(
                f"{old} is used in {', '.join(blocked)}, its ID cannot change there"
            )
    return new_ids


async def async_suggest_ids(
    hass: HomeAssistant, entity_ids: list[str]
) -> dict[str, dict[str, Any]]:
    """Tidier IDs for old entities whose ID no longer matches their name.

    Offered when the tidier ID is free and every place using the old ID can be
    adjusted; used_in lists those places, so the panel can say what changes along.
    """
    ent_reg = er.async_get(hass)
    candidates = {}
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        name = state.attributes.get("friendly_name") if state else None
        suggestion = scan.suggested_entity_id(entity_id, name)
        if (
            suggestion
            and suggestion not in entity_ids
            and not ent_reg.async_get(suggestion)
            and hass.states.get(suggestion) is None
        ):
            candidates[entity_id] = suggestion
    counts = Counter(candidates.values())
    candidates = {old: new for old, new in candidates.items() if counts[new] == 1}
    if not candidates:
        return {}
    usage = await scan.async_entity_usage(hass, list(candidates))
    return {
        old: {"id": new, "used_in": usage[old][0]}
        for old, new in candidates.items()
        if not usage[old][1]
    }


def _entity_snapshot(entry: er.RegistryEntry) -> dict[str, Any]:
    return {
        "entity_id": entry.entity_id,
        "platform": entry.platform,
        "unique_id": entry.unique_id,
        "config_entry_id": entry.config_entry_id,
        "name": entry.name,
        "original_name": entry.original_name,
        "has_entity_name": entry.has_entity_name,
        "icon": entry.icon,
        "area_id": entry.area_id,
        "labels": sorted(entry.labels),
        "aliases": [None if a is er.COMPUTED_NAME else a for a in entry.aliases],
        "disabled_by": entry.disabled_by.value if entry.disabled_by else None,
        "hidden_by": entry.hidden_by.value if entry.hidden_by else None,
        "options": {domain: dict(opts) for domain, opts in entry.options.items()},
    }


def _restore_customizations(
    ent_reg: er.EntityRegistry, entity_id: str, snap: dict[str, Any]
) -> list[str]:
    """Give an entity its saved settings back; return notes for the user."""
    notes = []
    area_id = snap["area_id"]
    entry = ent_reg.async_get(entity_id)
    if (
        area_id is not None
        and entry is not None
        and entry.area_id != area_id
        and _needs_device_area(entry, snap["name"])
    ):
        area_id = None
        notes.append(f"area_needs_name:{entity_id}")
    kwargs: dict[str, Any] = {
        "name": snap["name"],
        "icon": snap["icon"],
        "area_id": area_id,
        "labels": set(snap["labels"]),
        "aliases": [er.COMPUTED_NAME if a is None else a for a in snap["aliases"]],
    }
    if "disabled_by" in snap:
        kwargs["disabled_by"] = (
            er.RegistryEntryDisabler(snap["disabled_by"])
            if snap["disabled_by"]
            else None
        )
    if "hidden_by" in snap:
        kwargs["hidden_by"] = (
            er.RegistryEntryHider(snap["hidden_by"]) if snap["hidden_by"] else None
        )
    ent_reg.async_update_entity(entity_id, **kwargs)
    current = ent_reg.async_get(entity_id)
    for domain in set(current.options if current else {}) - set(snap["options"]):
        ent_reg.async_update_entity_options(entity_id, domain, None)
    for domain, options in snap["options"].items():
        ent_reg.async_update_entity_options(entity_id, domain, options)
    return notes


def _copy_customizations(
    ent_reg: er.EntityRegistry, old: dict[str, Any], new_entity_id: str
) -> None:
    """Give the new entity what the user set on the old one (a snapshot of it)."""
    old_disabled = old.get("disabled_by")
    disabled_by = (
        None
        if old_disabled in (None, er.RegistryEntryDisabler.DEVICE.value)
        else er.RegistryEntryDisabler(old_disabled)
    )
    hidden_by = (
        er.RegistryEntryHider(old["hidden_by"]) if old.get("hidden_by") else None
    )
    ent_reg.async_update_entity(
        new_entity_id,
        name=old["name"],
        icon=old["icon"],
        area_id=old["area_id"],
        labels=set(old["labels"]),
        aliases=[er.COMPUTED_NAME if a is None else a for a in old["aliases"]],
        disabled_by=disabled_by,
        hidden_by=hidden_by,
    )
    current = ent_reg.async_get(new_entity_id)
    for domain in set(current.options if current else {}) - set(old["options"]):
        ent_reg.async_update_entity_options(new_entity_id, domain, None)
    for domain, options in old["options"].items():
        ent_reg.async_update_entity_options(new_entity_id, domain, dict(options))


async def _async_write_files(
    hass: HomeAssistant, texts: dict[str, tuple[str, str]]
) -> None:
    """Write the given files and reload the matching integrations."""
    for kind, (path, text) in texts.items():
        await hass.async_add_executor_job(write_utf8_file_atomic, path, text)
        if hass.services.has_service(kind, "reload"):
            await hass.services.async_call(kind, "reload", blocking=True)


async def _async_current_dashboard(
    hass: HomeAssistant, url_path: str | None
) -> dict[str, Any] | None:
    for dashboard, config in await scan.async_dashboards(hass):
        if dashboard.url_path == url_path:
            return config
    return None


class _ExpectedRenameFilter(logging.Filter):
    """Drop the recorder's rename messages for the entity pairs of one swap."""

    def __init__(self, renames: set[tuple[str, str]]) -> None:
        super().__init__()
        self.renames = renames

    def filter(self, record: logging.LogRecord) -> bool:
        return not (isinstance(record.args, tuple) and record.args in self.renames)


def _hide_expected_recorder_messages(
    hass: HomeAssistant,
    renames: set[tuple[str, str]],
    on_done: Callable[[], None] | None = None,
) -> Callable[[], None]:
    log_filter = _ExpectedRenameFilter(renames)
    loggers = [logging.getLogger(name) for name in _RECORDER_LOGGERS]
    for logger in loggers:
        logger.addFilter(log_filter)
    removed = False

    @callback
    def _remove(_now: Any) -> None:
        nonlocal removed
        if removed:
            return
        removed = True
        for logger in loggers:
            logger.removeFilter(log_filter)
        if on_done is not None:
            on_done()

    cancel_timer = async_call_later(hass, _FILTER_SECONDS, _remove)

    @callback
    def _remove_now() -> None:
        cancel_timer()
        _remove(None)

    return _remove_now


def _free_entity_id(hass: HomeAssistant, entity_id: str) -> None:
    """Drop a leftover state so the ID can be taken over right away."""
    if hass.states.get(entity_id) is not None:
        hass.states.async_remove(entity_id)


def _history_entry(backup: dict[str, Any], plan: Plan | None = None) -> dict[str, Any]:
    """What a swap did, in a form the panel can show later."""
    new_ids = backup.get("new_ids", {})
    entry: dict[str, Any] = {
        "created": backup["created"],
        "old_device": backup["old_device"]["name"],
        "new_device": backup["new_device"]["name"],
        "pairs": [
            {
                "old": p["old"]["entity_id"],
                "new": p["new"]["entity_id"],
                "final": new_ids.get(p["old"]["entity_id"], p["old"]["entity_id"]),
            }
            for p in backup["pairs"]
        ],
        "changes": [],
        "reviews": [],
        "reports": [],
        "areas": [],
        "corrections": [],
        "undone": None,
        "notes": [],
        "from_deleted": bool(backup["old_device"].get("removed")),
    }
    if plan is not None:
        details = plan.as_dict()
        entry["changes"] = [c["path"] for f in details["files"] for c in f["changes"]]
        entry["reviews"] = [r for f in details["files"] for r in f["reviews"]]
        entry["reports"] = details["reports"] + [
            {"where": f["kind"], "reason": f["blocked"]}
            for f in details["files"]
            if f["blocked"]
        ]
        entry["areas"] = details["areas"]
    return entry


class SwapManager:
    """Applies swaps and keeps the backups needed to undo them."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.backups: dict[str, dict[str, Any]] = {}
        # What each swap did, kept after an undo as well so it stays traceable.
        self.history: dict[str, dict[str, Any]] = {}
        # Meter sum corrections waiting for the recorder to compile their period.
        self.pending: list[dict[str, Any]] = []
        self._unsubs: set[Callable[[], None]] = set()
        self._lock = asyncio.Lock()

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.backups = data.get("backups", {})
        self.history = data.get("history", {})
        self.pending = data.get("pending", [])
        # Swaps made before the history existed: what the backup still tells.
        for swap_id, backup in self.backups.items():
            self.history.setdefault(swap_id, _history_entry(backup))
        for item in self.pending:
            self._schedule(item, energy.next_check(item))

    @callback
    def async_unload(self) -> None:
        for unsub in list(self._unsubs):
            unsub()
        self._unsubs.clear()

    @callback
    def _hide_recorder_messages(self, renames: set[tuple[str, str]]) -> None:
        unsub: Callable[[], None] | None = None

        @callback
        def _done() -> None:
            if unsub is not None:
                self._unsubs.discard(unsub)

        unsub = _hide_expected_recorder_messages(self.hass, renames, _done)
        self._unsubs.add(unsub)

    async def _async_save(self) -> None:
        await self._store.async_save(
            {"backups": self.backups, "history": self.history, "pending": self.pending}
        )

    async def _async_add_corrections(
        self, handovers: list[tuple[str, Any, Any]], swap_id: str, phase: str
    ) -> None:
        """Queue sum corrections for meters handing over (statistic, before, after).

        phase is "swap" or "undo"; the swap's history lists each correction.
        """
        if "recorder" not in self.hass.config.components:
            return
        now = dt_util.utcnow()
        for statistic_id, before, after in handovers:
            item = energy.pending_adjustment(statistic_id, before, after, now)
            if item:
                item["id"] = uuid.uuid4().hex
                item["swap_id"] = swap_id
                self.pending.append(item)
                if entry := self.history.get(swap_id):
                    entry.setdefault("corrections", []).append(
                        {
                            "id": item["id"],
                            "phase": phase,
                            "statistic_id": statistic_id,
                            "adjustment": item["adjustment"],
                            "unit": item["unit"],
                            "status": "pending",
                        }
                    )
                self._schedule(item, energy.next_check(item))
        await self._async_save()

    def _mark_correction(self, item: dict[str, Any], status: str) -> None:
        entry = self.history.get(item.get("swap_id", ""))
        for correction in (entry or {}).get("corrections", []):
            if correction["id"] == item.get("id"):
                correction["status"] = status

    @callback
    def _schedule(self, item: dict[str, Any], when: Any) -> None:
        async def _run(_now: Any) -> None:
            self._unsubs.discard(unsub)
            if item not in self.pending:
                return
            result = await energy.async_try_apply(self.hass, item)
            if result is False:
                self._schedule(item, dt_util.utcnow() + energy.RETRY_DELAY)
                return
            self.pending.remove(item)
            self._mark_correction(item, "applied" if result else "failed")
            await self._async_save()

        unsub = async_track_point_in_utc_time(
            self.hass, _run, max(when, dt_util.utcnow())
        )
        self._unsubs.add(unsub)

    async def async_apply(self, plan: Plan) -> str:
        """Apply a plan and return the ID of its backup."""
        async with self._lock:
            return await self._async_apply_locked(plan)

    async def _async_apply_locked(self, plan: Plan) -> str:
        hass = self.hass
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
        new_device = dev_reg.async_get(plan.new_device_id)
        if plan.from_deleted:
            removed = deleted.removed_device(hass, plan.old_device_id)
            old_device = None
            if removed is None or new_device is None:
                raise SwapError("Device not found")
            old_info = {
                "id": removed.id,
                "name": removed.name,
                "disabled_by": None,
                "removed": True,
            }
            old_area, old_labels = removed.area_id, set(removed.labels)
            old_snapshots = {}
            for old, _ in plan.pairs:
                entry = deleted.removed_entry(removed, old)
                if entry is None:
                    raise SwapError(f"{old} does not belong to the old device")
                old_snapshots[old] = deleted.snapshot(entry)
        else:
            old_device = dev_reg.async_get(plan.old_device_id)
            if old_device is None or new_device is None:
                raise SwapError("Device not found")
            old_info = {
                "id": old_device.id,
                "name": old_device.name_by_user or old_device.name,
                "disabled_by": old_device.disabled_by,
            }
            old_area, old_labels = old_device.area_id, set(old_device.labels)
            old_snapshots = {}
            for old, _ in plan.pairs:
                entry = ent_reg.async_get(old)
                if entry is None:
                    raise SwapError(f"{old} no longer exists")
                old_snapshots[old] = _entity_snapshot(entry)

        new_snapshots = {}
        entities = []
        for old, new in plan.pairs:
            entry = ent_reg.async_get(new)
            if entry is None:
                raise SwapError(f"{new} no longer exists")
            new_snapshots[new] = _entity_snapshot(entry)
            name, area_id = old_snapshots[old]["name"], old_snapshots[old]["area_id"]
            entities.append((plan.new_ids.get(old, old), name, area_id, entry))

        # Work out areas and labels Home Assistant would refuse before anything
        # changes: an error in the middle would leave the swap half done.
        plan.areas, device_area = _plan_areas(hass, entities, new_device.area_id)
        customizations = copy.deepcopy(old_snapshots)
        for (_, name, _, entry), (old, _) in zip(entities, plan.pairs, strict=True):
            _drop_missing(hass, customizations[old])
            if _needs_device_area(entry, name):
                customizations[old]["area_id"] = None
        old_place = {"area_id": old_area, "labels": sorted(old_labels)}
        _drop_missing(hass, old_place)

        backup_id = uuid.uuid4().hex
        backup_data = {
            "created": dt_util.utcnow().isoformat(),
            "old_device": old_info,
            "new_device": {
                "id": new_device.id,
                "name": new_device.name_by_user or new_device.name,
                "area_id": new_device.area_id,
                "labels": sorted(new_device.labels),
            },
            "pairs": [
                {
                    "old": old_snapshots[old],
                    "new": new_snapshots[new],
                }
                for old, new in plan.pairs
            ],
            "id_map": plan.id_map,
            "new_ids": plan.new_ids,
            "dashboards": [
                {"url_path": d.url_path, "text": d.original, "written": d.new_config}
                for d in plan.dashboards
                if d.new_config is not None
            ],
            "files": {
                f.kind: {"path": f.path, "text": f.original, "written": f.new_text}
                for f in plan.files
                if f.new_text is not None
            },
            "settings": [
                {"kind": p.kind, "key": p.key, "text": p.original, "written": p.new}
                for p in plan.settings
            ],
        }
        # Swaps from already-removed devices cannot be undone, so only keep history.
        if not plan.from_deleted:
            self.backups[backup_id] = backup_data
        self.history[backup_id] = _history_entry(backup_data, plan)
        await self._async_save()

        # The new meters continue the old meters' sums from here on. An old meter
        # that is unavailable hands over the reading the recorder compiled last.
        handovers = []
        for old_id, new_id in plan.pairs:
            before = hass.states.get(old_id)
            if energy.state_value(before) is None:
                # A removed entity keeps no capabilities; its successor has the same.
                live = ent_reg.async_get(old_id)
                after = hass.states.get(new_id)
                state_class = (
                    (live.capabilities or {}).get("state_class")
                    if live
                    else after.attributes.get("state_class")
                    if after
                    else None
                )
                before = await energy.async_last_known_state(hass, old_id, state_class)
            _LOGGER.debug(
                "Meter handover %s: before=%s after=%s",
                old_id,
                before,
                hass.states.get(new_id),
            )
            handovers.append(
                (plan.new_ids.get(old_id, old_id), before, hass.states.get(new_id))
            )

        # Entities: customizations over, old entry out, new entity takes the old ID.
        self._hide_recorder_messages({(n, o) for o, n in plan.pairs})
        for old_id, new_id in plan.pairs:
            _copy_customizations(ent_reg, customizations[old_id], new_id)
            if not plan.from_deleted:
                ent_reg.async_remove(old_id)
            _free_entity_id(hass, old_id)
            _free_entity_id(hass, new_id)
            ent_reg.async_update_entity(new_id, new_entity_id=old_id)
            _LOGGER.info("%s now continues %s", new_id, old_id)
        # Tidier IDs in a second pass so a target may reuse a new_id freed above.
        for old_id, target in plan.new_ids.items():
            _free_entity_id(hass, old_id)
            _free_entity_id(hass, target)
            ent_reg.async_update_entity(old_id, new_entity_id=target)

        # Battery Notes and the like: their note moves to the new device.
        try:
            moved = await followers.async_move(hass, plan.old_device_id, new_device)
        except Exception:  # noqa: BLE001 - the swap itself is done, keep going
            _LOGGER.exception("Moving the device note failed")
            moved = None
        if moved and backup_id in self.backups:
            self.backups[backup_id]["followers"] = moved
            await self._async_save()

        # Devices: area and labels to the new one, the old one is switched off.
        dev_reg.async_update_device(
            new_device.id,
            area_id=device_area or old_place["area_id"],
            labels=set(new_device.labels) | set(old_place["labels"]),
        )
        if old_device is not None and old_device.disabled_by is None:
            dev_reg.async_update_device(
                old_device.id, disabled_by=dr.DeviceEntryDisabler.USER
            )

        await _async_write_files(
            hass,
            {f.kind: (f.path, f.new_text) for f in plan.files if f.new_text},
        )
        for dashboard in plan.dashboards:
            if dashboard.new_config is not None:
                await scan.async_save_dashboard(
                    hass, dashboard.url_path, dashboard.new_config
                )
        for settings in plan.settings:
            await scan.async_apply_settings(hass, settings)
        await self._async_add_corrections(handovers, backup_id, "swap")
        notice.async_swapped(
            hass,
            backup_id,
            old_info["name"] or old_info["id"],
            new_device.name_by_user or new_device.name or new_device.id,
            len(plan.pairs),
            [r.where for r in plan.reports]
            + [os.path.basename(f.path) for f in plan.files if f.blocked],
        )
        return backup_id

    def old_device_removed(self, swap_id: str) -> bool:
        """Whether the old device of a swap is gone from Home Assistant."""
        backup = self.backups.get(swap_id)
        if backup is None:
            return False
        return dr.async_get(self.hass).async_get(backup["old_device"]["id"]) is None

    def can_undo(self, swap_id: str) -> bool:
        """Undo needs the backup and the old device: without it, it could not return."""
        entry = self.history.get(swap_id, {})
        return (
            swap_id in self.backups
            and not entry.get("undone")
            and not self.old_device_removed(swap_id)
        )

    async def async_undo(self, backup_id: str) -> list[str]:
        """Put everything back as it was before the swap; return notes for the user."""
        async with self._lock:
            return await self._async_undo_locked(backup_id)

    async def _async_undo_locked(self, backup_id: str) -> list[str]:
        hass = self.hass
        notes: list[str] = []
        backup = self.backups.get(backup_id)
        if backup is None:
            raise SwapError("Backup not found")
        if self.old_device_removed(backup_id):
            raise SwapError("The old device was removed, the swap cannot be undone")
        # Areas and labels deleted since the swap cannot come back.
        backup = copy.deepcopy(backup)
        saved = [snap for p in backup["pairs"] for snap in (p["old"], p["new"])]
        for item in (*saved, backup["new_device"]):
            notes += [n for n in _drop_missing(hass, item) if n not in notes]
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)

        # Where the new entities are now: the old ID, or a tidier one chosen at the
        # swap. A tidier ID goes back to the old ID first, so the old history (which
        # moved along with it) ends up under the old ID again.
        last_states = {}
        new_ids = backup.get("new_ids", {})
        for pair in backup["pairs"]:
            old, new = pair["old"], pair["new"]
            current = ent_reg.async_get_entity_id(
                new["entity_id"].split(".", 1)[0], new["platform"], new["unique_id"]
            )
            state = hass.states.get(current) if current else None
            if current and energy.state_value(state) is None:
                live = ent_reg.async_get(current)
                state_class = (
                    (live.capabilities or {}).get("state_class") if live else None
                )
                state = await energy.async_last_known_state(hass, current, state_class)
            last_states[old["entity_id"]] = state
            final_id = new_ids.get(old["entity_id"])
            if (
                current
                and final_id
                and current == final_id
                and current != old["entity_id"]
                and not ent_reg.async_get(old["entity_id"])
            ):
                _free_entity_id(hass, current)
                ent_reg.async_update_entity(current, new_entity_id=old["entity_id"])

        # Re-enable the old device before restoring its entities and any device notes.
        old_device = backup["old_device"]
        if dev_reg.async_get(old_device["id"]):
            disabled_by = old_device["disabled_by"]
            dev_reg.async_update_device(
                old_device["id"],
                disabled_by=dr.DeviceEntryDisabler(disabled_by)
                if disabled_by
                else None,
            )

        # Release old IDs without letting the recorder move old_id's history and
        # statistics onto new_id (which may have no recorder metadata yet). Removing
        # the new entry leaves old_id's history intact; after old_id is reclaimed, the
        # new entry is restored and renamed to its own ID.
        reload_entries: set[str] = set()
        removed_new: list[dict[str, Any]] = []
        fallback_pairs: list[tuple[str, dict[str, Any]]] = []
        for pair in backup["pairs"]:
            old, new = pair["old"], pair["new"]
            domain = new["entity_id"].split(".", 1)[0]
            current = ent_reg.async_get_entity_id(
                domain, new["platform"], new["unique_id"]
            )
            if current is None:
                continue
            has_new_cfg = bool(
                new["config_entry_id"]
                and hass.config_entries.async_get_entry(new["config_entry_id"])
            )
            if current != new["entity_id"] and has_new_cfg:
                # Backups from before 1.4.2 lack the names the integration gave.
                live = ent_reg.async_get(current)
                new.setdefault("original_name", live.original_name)
                new.setdefault("has_entity_name", live.has_entity_name)
                ent_reg.async_remove(current)
                _free_entity_id(hass, current)
                removed_new.append(new)
                reload_entries.add(new["config_entry_id"])
            else:
                fallback_pairs.append((current, new))
        fallback_renames = {
            (current, new["entity_id"])
            for current, new in fallback_pairs
            if current != new["entity_id"]
        }
        if fallback_renames:
            self._hide_recorder_messages(fallback_renames)
        for current, new in fallback_pairs:
            if current != new["entity_id"]:
                _free_entity_id(hass, current)
                ent_reg.async_update_entity(current, new_entity_id=new["entity_id"])
            notes += _restore_customizations(ent_reg, new["entity_id"], new)

        # Old entities reclaim their original IDs before the new ones are restored.
        for pair in backup["pairs"]:
            old = pair["old"]
            domain, object_id = old["entity_id"].split(".", 1)
            current = ent_reg.async_get_entity_id(
                domain, old["platform"], old["unique_id"]
            )
            if current is None:
                old_cfg = (
                    hass.config_entries.async_get_entry(old["config_entry_id"])
                    if old["config_entry_id"]
                    else None
                )
                restored = ent_reg.async_get_or_create(
                    domain,
                    old["platform"],
                    old["unique_id"],
                    suggested_object_id=object_id,
                    config_entry=old_cfg,
                    device_id=old_device["id"],
                    original_name=old.get("original_name"),
                    has_entity_name=old.get("has_entity_name", False),
                )
                final_old_id = restored.entity_id
                if restored.entity_id != old["entity_id"] and not ent_reg.async_get(
                    old["entity_id"]
                ):
                    _free_entity_id(hass, restored.entity_id)
                    ent_reg.async_update_entity(
                        restored.entity_id, new_entity_id=old["entity_id"]
                    )
                    final_old_id = old["entity_id"]
                notes += _restore_customizations(ent_reg, final_old_id, old)
                if old["config_entry_id"]:
                    reload_entries.add(old["config_entry_id"])
                continue
            if current != old["entity_id"]:
                _free_entity_id(hass, current)
                ent_reg.async_update_entity(current, new_entity_id=old["entity_id"])
            notes += _restore_customizations(ent_reg, old["entity_id"], old)

        # Restore removed new entities; because old_id is taken, they never touch it.
        new_device = backup["new_device"]
        new_device_id = (
            new_device["id"] if dev_reg.async_get(new_device["id"]) else None
        )
        for new in removed_new:
            domain, object_id = new["entity_id"].split(".", 1)
            new_cfg = (
                hass.config_entries.async_get_entry(new["config_entry_id"])
                if new["config_entry_id"]
                else None
            )
            restored = ent_reg.async_get_or_create(
                domain,
                new["platform"],
                new["unique_id"],
                suggested_object_id=object_id,
                config_entry=new_cfg,
                device_id=new_device_id,
                original_name=new.get("original_name"),
                has_entity_name=new.get("has_entity_name", False),
            )
            final_entity_id = restored.entity_id
            if restored.entity_id != new["entity_id"] and not ent_reg.async_get(
                new["entity_id"]
            ):
                _free_entity_id(hass, restored.entity_id)
                ent_reg.async_update_entity(
                    restored.entity_id, new_entity_id=new["entity_id"]
                )
                final_entity_id = new["entity_id"]
            notes += _restore_customizations(ent_reg, final_entity_id, new)

        # Reload affected integrations so live entities re-attach to the restored IDs.
        for entry_id in reload_entries:
            if hass.config_entries.async_get_entry(entry_id):
                await hass.config_entries.async_reload(entry_id)

        try:
            await followers.async_restore(hass, backup.get("followers"))
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Moving the device note back failed")
            notes.append("device_note_restore_failed")

        if dev_reg.async_get(new_device["id"]):
            dev_reg.async_update_device(
                new_device["id"],
                area_id=new_device["area_id"],
                labels=set(new_device["labels"]),
            )

        # Files untouched since the swap get their old text back. Files edited since
        # then keep those edits and only have the device references turned back.
        texts = {}
        reverse_map = {new: old for old, new in backup["id_map"].items()}
        reverse_renames = {new: old for old, new in new_ids.items()}
        for kind, f in backup["files"].items():
            current = await hass.async_add_executor_job(_read, f["path"])
            if current is None or current == f["written"]:
                texts[kind] = (f["path"], f["text"])
                continue
            reverted = _plan_file(
                kind, f["path"], current, reverse_map, {}, set(), reverse_renames
            )
            if reverted.blocked:
                notes.append(f"yaml_tags:{os.path.basename(f['path'])}")
            elif reverted.new_text:
                texts[kind] = (f["path"], reverted.new_text)
        await _async_write_files(hass, texts)

        for dashboard in backup.get("dashboards", []):
            config = await _async_current_dashboard(hass, dashboard["url_path"])
            if config is None:
                continue
            if config == dashboard["written"]:
                restored = dashboard["text"]
            else:
                restored = rewrite(
                    config, reverse_map, entity_renames=reverse_renames
                ).config
            await scan.async_save_dashboard(hass, dashboard["url_path"], restored)

        for saved in backup.get("settings", []):
            current = await scan.async_current_settings(
                hass, saved["kind"], saved["key"]
            )
            if current is None:
                continue
            if current == saved["written"]:
                restored = saved["text"]
            else:
                restored = rewrite(current, {}, entity_renames=reverse_renames).config
            await scan.async_apply_settings(
                hass,
                scan.SettingsPlan(saved["kind"], saved["key"], "", current, restored),
            )

        # The old meters take their sums back over from the new ones.
        if entry := self.history.get(backup_id):
            entry["undone"] = dt_util.utcnow().isoformat()
            entry["notes"] = notes
        await self._async_add_corrections(
            [(eid, last, hass.states.get(eid)) for eid, last in last_states.items()],
            backup_id,
            "undo",
        )

        notice.async_undone(hass, backup_id)
        del self.backups[backup_id]
        await self._async_save()
        return notes
