// Nine Lives sidebar panel. Plain web component without build step or dependencies;
// it talks to the integration through the nine_lives/* WebSocket commands.

const STRINGS = {
  en: {
    intro:
      "Replace a device with another one. The new entities take over the entity IDs, " +
      "settings and history of the old ones, so automations and dashboards keep working.",
    domains: {
      binary_sensor: "Binary sensor", camera: "Camera", climate: "Climate", cover: "Cover",
      event: "Button or remote", fan: "Fan", light: "Light", lock: "Lock",
      media_player: "Media player", sensor: "Sensor", switch: "Switch", vacuum: "Vacuum",
    },
    functionLabel: "Main function",
    functionNone: "none, only diagnostics and settings",
    mismatchTitle: "These devices have no main function in common",
    mismatchText:
      "Nine Lives is meant for replacing a device with one of the same kind. With a different " +
      "kind, the new device takes over IDs and history that do not fit, and automations act on " +
      "wrong values.",
    mismatchAck: "I know what I am doing and want to continue anyway",
    pairUnfit: "Does not fit: automations and history would get wrong values.",
    unfitTitle: "These pairs do not fit",
    unfitText: "The new entities take over IDs and history of a different kind of value.",
    backupNote:
      "Create a Home Assistant backup first. The undo here only covers what Nine Lives changes. " +
      "Use at your own risk, without warranty or liability (see the license).",
    backupLink: "Open backups",
    oldDevice: "Old device",
    newDevice: "New device",
    choose: "Choose a device…",
    search: "Filter devices",
    next: "Pair entities",
    pairs: "Entity pairs",
    pairsHint: "Choose which new entity replaces each old one. Skipped entities stay with the old device.",
    skip: "— skip —",
    unmatchedNew: "New entities without a partner",
    preview: "Preview",
    back: "Back",
    previewTitle: "What will change",
    renames: "Entity IDs taken over",
    deviceChanges: "Devices",
    deviceArea: "The new device gets the area and labels of the old one.",
    deviceDisable: "The old device is disabled.",
    areaMoves: (a) =>
      `Area "${a.area}" of ${a.entity_id} moves to the new device: the new entity has no name of its own, so Home Assistant allows the area only there.`,
    areaDropped: (a) =>
      `Area "${a.area}" of ${a.entity_id} is not taken over: the new entity has no name of its own and gets the area of the new device, "${a.device_area}".`,
    refs: "References rewritten",
    noRefs: "No automation, script, scene or dashboard refers to the old device.",
    reviews: "Please check afterwards",
    blocked: "Not changed",
    manual: "Please adjust by hand",
    attached: "Also on the old device",
    attachedMoves: (n, battery, own) =>
      `moves to the new device (${n} entities keep their IDs)` +
      (battery ? `, battery type from its library: ${battery}` : "") +
      (own ? ", replaces the note the new device already has" : ""),
    attachedStays: (n) => `stays on the old device (${n} entities), adjust by hand if needed`,
    reason_yaml_file: "refers to the old device",
    reason_yaml_dashboard: "YAML dashboard, refers to the old device",
    reason_yaml_tags: "uses YAML tags such as !secret or !include",
    tidy: "New ID",
    tidyHint: "the old ID is not used anywhere",
    tidyAlong: "references are adjusted along in",
    reason_integration_settings: "settings of this integration use the old ID",
    apply: "Swap devices",
    confirm: "Swap the devices now? A backup is kept and the swap can be undone.",
    confirmDeleted: "Take over the removed entries now? This swap cannot be undone.",
    note_device_note_restore_failed:
      "The device note could not be moved back automatically; please move it back to the old device by hand.",
    note_yaml_tags: (file) => `${file} uses YAML tags, turn its device references back by hand.`,
    note_area_gone: (area) => `The area ${area} no longer exists and was not restored.`,
    note_label_gone: (label) => `The label ${label} no longer exists and was not restored.`,
    note_area_needs_name: (entity) =>
      `${entity} did not get its own area back: it has no name of its own, so Home Assistant allows the area only on its device.`,
    done: "Done. The new device now uses the old entity IDs.",
    removeHint: "Once everything works, remove the old device from its integration.",
    again: "Swap another device",
    history: "Completed swaps",
    noHistory: "No swaps yet.",
    dEntities: "Entities",
    dChanges: "References rewritten",
    dAreas: "Areas",
    dReviews: "Flagged for review",
    dReports: "Left for manual editing",
    dCorrections: "Meter corrections",
    dNotes: "Notes on undo",
    newIdMark: "new ID",
    previously: "was",
    duringUndo: "on undo",
    status_pending: "pending",
    status_applied: "applied",
    status_failed: "not possible",
    undoneAt: "undone",
    oldRemoved: "old device removed, cannot be undone",
    nothingElse: "No device references had to be rewritten.",
    undo: "Undo",
    undoConfirm: "Undo this swap?",
    undone: "Swap undone.",
    error: "Error",
    entities: "Entities",
    pending: "Meter corrections in progress",
    isNew: "new",
    since: "since",
    today: "today",
    yesterday: "yesterday",
    unavailable: "unavailable",
    swappedHint: "The device chosen as old was added after the new one. Mixed up?",
    swapSides: "Swap old and new",
    identify: "Identify",
    removedLink: "Old device no longer in the list? Take over from removed entries",
    normalLink: "Back to the devices in Home Assistant",
    removedHint:
      "Devices removed from Home Assistant, for example after deleting them in the manufacturer's app. Their entities are kept as deleted entries and can be taken over.",
    removedAt: "removed",
    noRemoved: "No removed devices with entities that could be taken over.",
    deviceFromDeleted: "The old device is already removed; its stored entries are taken over. This swap cannot be undone.",
    fromDeletedMark: "taken over from removed entries",
    identifyHint: "Makes the device blink or beep so you can find it.",
    pendingHint: "applied after the recorder's next 5-minute run, around",
  },
  de: {
    intro:
      "Ein Gerät durch ein anderes ersetzen. Die neuen Entitäten übernehmen Entity-IDs, " +
      "Einstellungen und Verlauf der alten, Automationen und Dashboards laufen weiter.",
    domains: {
      binary_sensor: "Binärsensor", camera: "Kamera", climate: "Heizung/Klima", cover: "Abdeckung",
      event: "Taster oder Fernbedienung", fan: "Lüfter", light: "Licht", lock: "Schloss",
      media_player: "Mediaplayer", sensor: "Sensor", switch: "Schalter", vacuum: "Staubsauger",
    },
    functionLabel: "Hauptfunktion",
    functionNone: "keine, nur Diagnose und Einstellungen",
    mismatchTitle: "Diese Geräte haben keine gemeinsame Hauptfunktion",
    mismatchText:
      "Nine Lives ist für den Ersatz eines Geräts durch ein gleichartiges gedacht. Bei einem " +
      "anderen Gerätetyp übernimmt das neue Gerät IDs und Verlauf, die nicht passen, und " +
      "Automationen reagieren auf falsche Werte.",
    mismatchAck: "Ich weiß, was ich tue, und möchte trotzdem weitermachen",
    pairUnfit: "Passt nicht: Automationen und Verlauf bekämen falsche Werte.",
    unfitTitle: "Diese Paare passen nicht zusammen",
    unfitText: "Die neuen Entitäten übernehmen IDs und Verlauf einer anderen Art von Wert.",
    backupNote:
      "Erstelle vorher ein Home-Assistant-Backup. Das Rückgängig hier deckt nur ab, was Nine Lives " +
      "ändert. Nutzung auf eigene Gefahr, ohne Gewähr und Haftung (siehe Lizenz).",
    backupLink: "Backups öffnen",
    oldDevice: "Altes Gerät",
    newDevice: "Neues Gerät",
    choose: "Gerät auswählen …",
    search: "Geräte filtern",
    next: "Entitäten zuordnen",
    pairs: "Zuordnung",
    pairsHint: "Wähle, welche neue Entität jede alte ersetzt. Übersprungene bleiben beim alten Gerät.",
    skip: "— überspringen —",
    unmatchedNew: "Neue Entitäten ohne Partner",
    preview: "Vorschau",
    back: "Zurück",
    previewTitle: "Was sich ändert",
    renames: "Übernommene Entity-IDs",
    deviceChanges: "Geräte",
    deviceArea: "Das neue Gerät bekommt Bereich und Labels des alten.",
    deviceDisable: "Das alte Gerät wird deaktiviert.",
    areaMoves: (a) =>
      `Bereich „${a.area}“ von ${a.entity_id} geht an das neue Gerät: Die neue Entität hat keinen eigenen Namen, deshalb erlaubt Home Assistant den Bereich nur dort.`,
    areaDropped: (a) =>
      `Bereich „${a.area}“ von ${a.entity_id} wird nicht übernommen: Die neue Entität hat keinen eigenen Namen und bekommt den Bereich des neuen Geräts, „${a.device_area}“.`,
    refs: "Umgeschriebene Verweise",
    noRefs: "Keine Automation, kein Skript, keine Szene und kein Dashboard verweist auf das alte Gerät.",
    reviews: "Bitte danach prüfen",
    blocked: "Nicht geändert",
    manual: "Bitte von Hand anpassen",
    attached: "Außerdem am alten Gerät",
    attachedMoves: (n, battery, own) =>
      `zieht zum neuen Gerät um (${n} Entitäten behalten ihre IDs)` +
      (battery ? `, Batterietyp laut Bibliothek: ${battery}` : "") +
      (own ? ", ersetzt die Notiz, die das neue Gerät schon hat" : ""),
    attachedStays: (n) => `bleibt am alten Gerät (${n} Entitäten), bei Bedarf von Hand anpassen`,
    reason_yaml_file: "verweist auf das alte Gerät",
    reason_yaml_dashboard: "YAML-Dashboard, verweist auf das alte Gerät",
    reason_yaml_tags: "nutzt YAML-Tags wie !secret oder !include",
    tidy: "Neue ID",
    tidyHint: "die alte ID wird nirgends verwendet",
    tidyAlong: "Verweise werden mit angepasst in",
    reason_integration_settings: "Einstellungen dieser Integration nutzen die alte ID",
    apply: "Geräte tauschen",
    confirm: "Geräte jetzt tauschen? Es wird eine Sicherung angelegt, der Tausch lässt sich rückgängig machen.",
    confirmDeleted: "Gelöschte Einträge jetzt übernehmen? Dieser Tausch lässt sich nicht rückgängig machen.",
    note_device_note_restore_failed:
      "Die Gerätenotiz konnte nicht automatisch zurückgezogen werden; bitte von Hand wieder dem alten Gerät zuordnen.",
    note_yaml_tags: (file) => `${file} nutzt YAML-Tags, bitte die Geräte-Verweise dort von Hand zurückdrehen.`,
    note_area_gone: (area) => `Den Bereich ${area} gibt es nicht mehr, er wurde nicht wiederhergestellt.`,
    note_label_gone: (label) => `Das Label ${label} gibt es nicht mehr, es wurde nicht wiederhergestellt.`,
    note_area_needs_name: (entity) =>
      `${entity} hat den eigenen Bereich nicht zurückbekommen: Ohne eigenen Namen erlaubt Home Assistant ihn nur am Gerät.`,
    done: "Fertig. Das neue Gerät nutzt jetzt die alten Entity-IDs.",
    removeHint: "Wenn alles läuft, entferne das alte Gerät aus seiner Integration.",
    again: "Weiteres Gerät tauschen",
    history: "Durchgeführte Gerätetausche",
    noHistory: "Noch keine Gerätetausche.",
    dEntities: "Entitäten",
    dChanges: "Umgeschriebene Verweise",
    dAreas: "Bereiche",
    dReviews: "Zur Prüfung markiert",
    dReports: "Zum Anpassen von Hand gemeldet",
    dCorrections: "Zähler-Korrekturen",
    dNotes: "Hinweise beim Rückgängigmachen",
    newIdMark: "neue ID",
    previously: "vorher",
    duringUndo: "beim Rückgängigmachen",
    status_pending: "ausstehend",
    status_applied: "angewandt",
    status_failed: "nicht möglich",
    undoneAt: "rückgängig gemacht",
    oldRemoved: "altes Gerät entfernt, nicht mehr rückgängig zu machen",
    nothingElse: "Es mussten keine Geräte-Verweise umgeschrieben werden.",
    undo: "Rückgängig",
    undoConfirm: "Diesen Tausch rückgängig machen?",
    undone: "Tausch rückgängig gemacht.",
    error: "Fehler",
    entities: "Entitäten",
    pending: "Zähler-Korrekturen in Arbeit",
    isNew: "neu",
    since: "seit",
    today: "heute",
    yesterday: "gestern",
    unavailable: "nicht erreichbar",
    swappedHint: "Das als alt gewählte Gerät wurde nach dem neuen hinzugefügt. Vertauscht?",
    swapSides: "Alt und neu tauschen",
    identify: "Identifizieren",
    removedLink: "Altes Gerät nicht mehr in der Liste? Aus gelöschten Einträgen übernehmen",
    normalLink: "Zurück zu den Geräten in Home Assistant",
    removedHint:
      "Geräte, die aus Home Assistant entfernt wurden, etwa nach dem Löschen in der App des Herstellers. Ihre Entitäten sind als gelöschte Einträge erhalten und lassen sich übernehmen.",
    removedAt: "gelöscht",
    noRemoved: "Keine gelöschten Geräte mit Entitäten, die sich übernehmen lassen.",
    deviceFromDeleted: "Das alte Gerät ist schon gelöscht; seine gespeicherten Einträge werden übernommen. Dieser Tausch lässt sich nicht rückgängig machen.",
    fromDeletedMark: "aus gelöschten Einträgen übernommen",
    identifyHint: "Lässt das Gerät blinken oder piepen, damit du es findest.",
    pendingHint: "wird nach dem nächsten 5-Minuten-Lauf der Statistik angewandt, gegen",
  },
};

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

class NineLivesPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._state = { step: "select", oldId: "", newId: "", filter: "" };
    this._backups = [];
    this._deviceList = [];
    this._open = new Set();
    this._pending = [];
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._loadBackups();
      this._loadDevices();
      this._render();
    }
  }

  set narrow(narrow) {
    const changed = this._narrow !== narrow;
    this._narrow = narrow;
    if (changed && this._hass) this._render();
  }

  get _t() {
    const lang = (this._hass?.language || "en").split("-")[0];
    return STRINGS[lang] || STRINGS.en;
  }

  _deviceName(id) {
    const own = this._device?.(id) || (this._removedList || []).find((d) => d.id === id);
    if (own) return own.name;
    const d = this._hass.devices?.[id];
    if (!d) return id;
    return d.name_by_user || d.name || id;
  }

  _entityLabel(entityId) {
    const state = this._hass.states[entityId];
    const name =
      state?.attributes.friendly_name || this._state.removedDetails?.[entityId]?.name;
    return name ? `${name} (${entityId})` : entityId;
  }

  // Old device: alphabetical. New device: the most recently added first.
  _devices(newestFirst, keepId = "") {
    const filter = this._state.filter.toLowerCase();
    return this._deviceList
      .map((d) => ({ ...d, label: this._deviceLabel(d) }))
      .filter((d) => !filter || d.id === keepId || d.label.toLowerCase().includes(filter))
      .sort((a, b) =>
        newestFirst ? b.created_at.localeCompare(a.created_at) : a.label.localeCompare(b.label)
      );
  }

  async _call(message) {
    try {
      return await this._hass.callWS(message);
    } catch (err) {
      this._state.error = err.message || String(err);
      this._render();
      throw err;
    }
  }

  async _loadBackups() {
    clearTimeout(this._refresh);
    try {
      [this._backups, this._pending] = await Promise.all([
        this._call({ type: "nine_lives/backups" }),
        this._call({ type: "nine_lives/pending" }),
      ]);
      this._render();
    } catch {
      // Keep polling if meter corrections were still pending before a brief reconnect.
    }
    if (this._pending.length) this._refresh = setTimeout(() => this._loadBackups(), 60000);
  }

  connectedCallback() {
    if (this._hass && this._pending.length) {
      clearTimeout(this._refresh);
      this._refresh = setTimeout(() => this._loadBackups(), 60000);
    }
  }

  disconnectedCallback() {
    clearTimeout(this._refresh);
  }

  _ids() {
    return { old_device_id: this._state.oldId, new_device_id: this._state.newId };
  }

  _integrationName(domain) {
    if (domain === "battery_notes") return "Battery Notes";
    const name = this._hass?.localize?.(`component.${domain}.title`);
    return name || domain.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  }

  _reason(code) {
    return this._t[`reason_${code}`] || code;
  }

  _note(note) {
    // "code" or "code:detail"; codes with a detail have a function as text.
    const [code] = note.split(":", 1);
    const text = this._t[`note_${code}`];
    return (typeof text === "function" ? text(note.slice(code.length + 1)) : text) || note;
  }

  _areaChange(change) {
    return change.moves ? this._t.areaMoves(change) : this._t.areaDropped(change);
  }

  _chosenPairs() {
    return this._state.pairs
      .filter((p) => p.new)
      .map((p) => ({ old: p.old, new: p.new, new_entity_id: p.useTidy ? p.tidy : null }));
  }

  // What the chosen devices are for. A later answer replaces an earlier one only if
  // the selection is still the same.
  async _compare() {
    const s = this._state;
    s.ack = false;
    s.compare = null;
    this._render();
    if (!s.oldId && !s.newId) return;
    const key = `${s.oldId}|${s.newId}`;
    const result = await this._call({
      type: "nine_lives/compare",
      ...(s.oldId ? { old_device_id: s.oldId } : {}),
      ...(s.newId ? { new_device_id: s.newId } : {}),
    });
    if (key !== `${s.oldId}|${s.newId}`) return;
    s.compare = result;
    this._render();
  }

  _functionText(functions) {
    const hass = this._hass;
    const label = ({ domain, device_class: cls }) =>
      (cls && hass.localize?.(`component.${domain}.entity_component.${cls}.name`)) ||
      (!cls && (this._t.domains[domain] || hass.localize?.(`component.${domain}.title`))) ||
      (cls || domain).replaceAll("_", " ");
    return functions.length ? [...new Set(functions.map(label))].join(", ") : this._t.functionNone;
  }

  _functionLine(functions) {
    if (!functions) return "";
    return `<p class="function"><strong>${esc(this._t.functionLabel)}:</strong> ${esc(this._functionText(functions))}</p>`;
  }

  _mismatch() {
    return this._state.compare?.compatible === false;
  }

  _unfitPairs() {
    const s = this._state;
    return s.pairs.filter((p) => p.new && !(s.fits?.[p.old] || []).includes(p.new));
  }

  _danger(title, text, extra = "") {
    return `<div class="danger" role="alert"><strong>⚠ ${esc(title)}</strong><p>${esc(text)}</p>${extra}</div>`;
  }

  _backupNote() {
    const t = this._t;
    return `<p class="note">${esc(t.backupNote)} <a href="/config/backup">${esc(t.backupLink)}</a></p>`;
  }

  async _propose() {
    const result = await this._call({ type: "nine_lives/propose", ...this._ids() });
    const byOld = Object.fromEntries(result.pairs.map((p) => [p.old, p.new]));
    const olds = [...result.pairs.map((p) => p.old), ...result.unmatched_old];
    this._state.newEntities = [...result.pairs.map((p) => p.new), ...result.unmatched_new];
    const tidy = result.suggested_ids || {};
    this._state.removedDetails = result.removed_details || {};
    this._state.tidyUsage = result.suggested_usage || {};
    this._state.fits = result.fits || {};
    this._state.pairs = olds.map((old) => ({
      old,
      new: byOld[old] || "",
      tidy: tidy[old] || null,
      useTidy: Boolean(tidy[old]),
    }));
    this._go("pairs");
  }

  async _preview() {
    this._state.plan = await this._call({
      type: "nine_lives/preview",
      ...this._ids(),
      pairs: this._chosenPairs(),
    });
    this._state.applyAck = false;
    this._go("preview");
  }

  async _apply() {
    if (this._state.busy) return;
    const prompt = this._state.plan?.from_deleted ? this._t.confirmDeleted : this._t.confirm;
    if (!confirm(prompt)) return;
    this._state.busy = true;
    this._render();
    try {
      await this._call({ type: "nine_lives/apply", ...this._ids(), pairs: this._chosenPairs() });
      this._go("done");
      this._loadBackups();
    } finally {
      this._state.busy = false;
      this._render();
    }
  }

  async _undo(backupId) {
    if (this._state.busy) return;
    if (!confirm(this._t.undoConfirm)) return;
    this._state.busy = true;
    this._render();
    try {
      const result = await this._call({ type: "nine_lives/undo", backup_id: backupId });
      this._state.message = [this._t.undone, ...result.notes.map((n) => this._note(n))].join(" ");
      this._loadBackups();
    } finally {
      this._state.busy = false;
      this._render();
    }
  }

  _go(step) {
    this._state.step = step;
    this._state.error = null;
    this._state.message = null;
    this._render();
  }

  _reset() {
    this._state = { step: "select", oldId: "", newId: "", filter: "" };
    this._loadDevices();
    this._render();
  }

  async _loadDevices() {
    let removed;
    [this._deviceList, removed] = await Promise.all([
      this._call({ type: "nine_lives/devices" }),
      this._call({ type: "nine_lives/removed_devices" }),
    ]);
    this._removedSupported = removed.supported;
    this._removedList = removed.devices;
    this._render();
  }

  _removedLabel(d) {
    const area = d.area_id && this._hass.areas?.[d.area_id]?.name;
    const when = new Date(d.removed_at).toLocaleString(this._locale());
    return [d.name, area, `${this._t.removedAt} ${when}`, `${this._t.entities}: ${d.entities.length}`]
      .filter(Boolean)
      .join(" · ");
  }

  _device(id) {
    return this._deviceList.find((d) => d.id === id);
  }

  _locale() {
    return this._hass.locale?.language || this._hass.language;
  }

  // "new, today 18:46" for devices added within a week, "since 03/05/2025" otherwise.
  _age(device) {
    const t = this._t;
    const created = new Date(device.created_at);
    const days = (Date.now() - created) / 86400000;
    const locale = this._locale();
    if (days > 7) return `${t.since} ${created.toLocaleDateString(locale)}`;
    const time = created.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
    const today = new Date().toDateString();
    const yesterday = new Date(Date.now() - 86400000).toDateString();
    const day =
      created.toDateString() === today
        ? t.today
        : created.toDateString() === yesterday
          ? t.yesterday
          : created.toLocaleDateString(locale);
    return `${t.isNew}, ${day} ${time}`;
  }

  _deviceLabel(d) {
    const area = d.area_id && this._hass.areas?.[d.area_id]?.name;
    const parts = [
      [d.manufacturer, d.model].filter(Boolean).join(" "),
      area,
      d.integration,
      this._age(d),
      d.available ? null : this._t.unavailable,
    ].filter(Boolean);
    return `${d.name} · ${parts.join(" · ")}`;
  }

  _stateText(entityId) {
    const state = this._hass.states[entityId];
    if (!state) return this._state.removedDetails?.[entityId]?.value || "";
    if (this._hass.formatEntityState) return this._hass.formatEntityState(state);
    const unit = state.attributes.unit_of_measurement;
    return unit ? `${state.state} ${unit}` : state.state;
  }

  async _identify(entityId) {
    try {
      await this._hass.callService("button", "press", { entity_id: entityId });
    } catch (err) {
      this._state.error = err.message || String(err);
      this._render();
    }
  }

  _identifyButton(deviceId, role) {
    const d = deviceId && this._device(deviceId);
    if (!d?.identify) return "";
    const text = role ? `${this._t.identify}: ${role}` : this._t.identify;
    return `<button class="small" data-identify="${esc(d.identify)}" title="${esc(this._t.identifyHint)}">${esc(text)}</button>`;
  }

  _renderSelect() {
    const t = this._t;
    const options = (selected, exclude, newestFirst) =>
      `<option value="">${esc(t.choose)}</option>` +
      this._devices(newestFirst, selected)
        .filter((d) => d.id !== exclude)
        .map(
          (d) =>
            `<option value="${esc(d.id)}" ${d.id === selected ? "selected" : ""}>${esc(d.label)}</option>`
        )
        .join("");
    const s = this._state;
    const oldDevice = this._device(s.oldId);
    const newDevice = this._device(s.newId);
    const mixedUp =
      !s.fromDeleted && oldDevice && newDevice && oldDevice.created_at > newDevice.created_at;
    const filter = s.filter.toLowerCase();
    const removed = (this._removedList || [])
      .map((d) => ({ ...d, label: this._removedLabel(d) }))
      .filter((d) => !filter || d.id === s.oldId || d.label.toLowerCase().includes(filter));
    const oldSelect = s.fromDeleted
      ? `<p class="muted">${esc(t.removedHint)}</p>` +
        ((this._removedList || []).length
          ? `<select id="old"><option value="">${esc(t.choose)}</option>${removed
              .map(
                (d) =>
                  `<option value="${esc(d.id)}" ${d.id === s.oldId ? "selected" : ""}>${esc(d.label)}</option>`
              )
              .join("")}</select>`
          : `<p class="warn">${esc(t.noRemoved)}</p>`)
      : `<select id="old">${options(s.oldId, s.newId, false)}</select>`;
    return `
      <p class="muted">${esc(t.intro)}</p>
      <input id="filter" type="search" placeholder="${esc(t.search)}" value="${esc(s.filter)}">
      <label>${esc(t.oldDevice)}${oldSelect}</label>
      ${s.oldId ? this._functionLine(s.compare?.old) : ""}
      ${this._removedSupported === false && !s.fromDeleted ? "" : `<p><a href="#" id="mode">${esc(s.fromDeleted ? t.normalLink : t.removedLink)}</a></p>`}
      ${s.fromDeleted ? "" : this._identifyButton(s.oldId)}
      <label>${esc(t.newDevice)}<select id="new">${options(s.newId, s.oldId, true)}</select></label>
      ${s.newId ? this._functionLine(s.compare?.new) : ""}
      ${this._identifyButton(s.newId)}
      ${
        this._mismatch()
          ? this._danger(
              t.mismatchTitle,
              t.mismatchText,
              `<label class="ack"><input id="ack" type="checkbox" ${s.ack ? "checked" : ""}> ${esc(t.mismatchAck)}</label>`
            )
          : ""
      }
      ${mixedUp ? `<p class="warn">${esc(t.swappedHint)} <button id="swap-sides" class="small">${esc(t.swapSides)}</button></p>` : ""}
      ${this._backupNote()}
      <div class="actions">
        <button id="next" class="primary" ${s.oldId && s.newId && s.compare?.compatible != null && (!this._mismatch() || s.ack) ? "" : "disabled"}>${esc(t.next)}</button>
      </div>`;
  }

  _renderPairs() {
    const t = this._t;
    const s = this._state;
    const used = new Set(s.pairs.map((p) => p.new).filter(Boolean));
    const rows = s.pairs
      .map((p, i) => {
        const options =
          `<option value="">${esc(t.skip)}</option>` +
          s.newEntities
            .filter((n) => n === p.new || !used.has(n))
            .filter((n) => n.split(".")[0] === p.old.split(".")[0])
            .map(
              (n) =>
                `<option value="${esc(n)}" ${n === p.new ? "selected" : ""}>${esc(this._entityLabel(n))}</option>`
            )
            .join("");
        const tidy =
          p.tidy && p.new
            ? `<tr class="tidy"><td colspan="3"><label><input type="checkbox" data-tidy="${i}" ${p.useTidy ? "checked" : ""}>
                ${esc(t.tidy)}: <code>${esc(p.tidy)}</code> <span class="muted">(${esc(
                  (s.tidyUsage?.[p.old] || []).length
                    ? `${t.tidyAlong}: ${s.tidyUsage[p.old].join(", ")}`
                    : t.tidyHint
                )})</span></label></td></tr>`
            : "";
        const value = (id) =>
          id && this._stateText(id) ? `<div class="value">${esc(this._stateText(id))}</div>` : "";
        const unfit =
          p.new && !(s.fits?.[p.old] || []).includes(p.new)
            ? `<div class="unfit">⚠ ${esc(t.pairUnfit)}</div>`
            : "";
        return `<tr><td>${esc(this._entityLabel(p.old))}${value(p.old)}</td><td class="arrow">←</td>
          <td><select data-pair="${i}">${options}</select>${value(p.new)}${unfit}</td></tr>${tidy}`;
      })
      .join("");
    const free = s.newEntities.filter((n) => !used.has(n));
    return `
      <h2>${esc(this._deviceName(s.oldId))} → ${esc(this._deviceName(s.newId))}</h2>
      <p>${this._identifyButton(s.oldId, t.oldDevice)} ${this._identifyButton(s.newId, t.newDevice)}</p>
      <p class="muted">${esc(t.pairsHint)}</p>
      <table><tr><th>${esc(t.oldDevice)}</th><th></th><th>${esc(t.newDevice)}</th></tr>${rows}</table>
      ${free.length ? `<p class="muted">${esc(t.unmatchedNew)}: ${free.map(esc).join(", ")}</p>` : ""}
      <div class="actions">
        <button id="back">${esc(t.back)}</button>
        <button id="preview" class="primary" ${this._chosenPairs().length ? "" : "disabled"}>${esc(t.preview)}</button>
      </div>`;
  }

  _renderPreview() {
    const t = this._t;
    const plan = this._state.plan;
    const renames = plan.pairs
      .map((p) => `<li><code>${esc(p.new)}</code> → <code>${esc(p.final)}</code></li>`)
      .join("");
    const changes = plan.files.flatMap((f) => f.changes);
    const reviews = plan.files.flatMap((f) => f.reviews);
    const blocked = plan.files.filter((f) => f.blocked);
    const reports = plan.reports || [];
    const list = (items, fn) => `<ul>${items.map(fn).join("")}</ul>`;
    const unfit = this._unfitPairs();
    const risky = this._mismatch() || unfit.length > 0;
    const ack = risky
      ? `<label class="ack"><input id="apply-ack" type="checkbox" ${this._state.applyAck ? "checked" : ""}> ${esc(t.mismatchAck)}</label>`
      : "";
    const unfitList = unfit.length
      ? (this._mismatch() ? `<p>${esc(t.unfitTitle)}:</p>` : "") +
        list(
          unfit,
          (p) =>
            `<li><code>${esc(p.new)}</code> → <code>${esc(plan.pairs.find((x) => x.new === p.new)?.final || p.old)}</code></li>`
        )
      : "";
    return `
      <h2>${esc(t.previewTitle)}</h2>
      ${
        risky
          ? this._danger(
              this._mismatch() ? t.mismatchTitle : t.unfitTitle,
              this._mismatch() ? t.mismatchText : t.unfitText,
              unfitList + ack
            )
          : ""
      }
      <h3>${esc(t.renames)}</h3><ul>${renames}</ul>
      <h3>${esc(t.deviceChanges)}</h3>
      <ul><li>${esc(t.deviceArea)}</li>${(plan.areas || [])
        .map((a) => `<li>${esc(this._areaChange(a))}</li>`)
        .join("")}<li>${esc(plan.from_deleted ? t.deviceFromDeleted : t.deviceDisable)}</li></ul>
      ${
        (plan.attached || []).length
          ? `<h3>${esc(t.attached)}</h3>` +
            list(
              plan.attached,
              (a) =>
                `<li><b>${esc(this._integrationName(a.integration))}</b>: ${esc(
                  a.moves ? t.attachedMoves(a.entities.length, a.battery, a.replaces_own) : t.attachedStays(a.entities.length)
                )}${a.moves ? "" : `<br><span class="muted">${a.entities.map((e) => `<code>${esc(e)}</code>`).join(" ")}</span>`}</li>`
            )
          : ""
      }
      <h3>${esc(t.refs)}</h3>
      ${changes.length ? list(changes, (c) => `<li>${esc(c.path)}</li>`) : `<p class="muted">${esc(t.noRefs)}</p>`}
      ${reviews.length ? `<h3 class="warn">${esc(t.reviews)}</h3>` + list(reviews, (r) => `<li>${esc(r.path)}: ${esc(r.reason)}</li>`) : ""}
      ${blocked.length ? `<h3 class="warn">${esc(t.blocked)}</h3>` + list(blocked, (f) => `<li>${esc(f.kind)}: ${esc(this._reason(f.blocked))}</li>`) : ""}
      ${reports.length ? `<h3 class="warn">${esc(t.manual)}</h3>` + list(reports, (r) => `<li>${esc(r.where)}: ${esc(this._reason(r.reason))}</li>`) : ""}
      ${this._backupNote()}
      <div class="actions">
        <button id="back" ${this._state.busy ? "disabled" : ""}>${esc(t.back)}</button>
        <button id="apply" class="primary" ${this._state.busy || (risky && !this._state.applyAck) ? "disabled" : ""}>${esc(t.apply)}</button>
      </div>`;
  }

  _renderDone() {
    const t = this._t;
    return `
      <p class="ok">${esc(t.done)}</p>
      ${this._state.plan?.from_deleted ? "" : `<p class="muted">${esc(t.removeHint)}</p>`}
      <div class="actions"><button id="again" class="primary">${esc(t.again)}</button></div>`;
  }

  _renderPending() {
    const t = this._t;
    if (!this._pending.length) return "";
    const locale = this._hass.locale?.language || this._hass.language;
    const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 3, signDisplay: "always" });
    const time = (iso) => new Date(iso).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
    return `<h3>${esc(t.pending)}</h3><ul>${this._pending
      .map(
        (p) => `<li><code>${esc(p.statistic_id)}</code>: ${esc(number.format(p.adjustment))} ${esc(p.unit)}
          <span class="muted">– ${esc(t.pendingHint)} ${esc(time(p.due))}</span></li>`
      )
      .join("")}</ul>`;
  }

  _renderSwapDetails(b) {
    const t = this._t;
    const locale = this._locale();
    const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 3, signDisplay: "always" });
    const section = (title, items) =>
      items.length ? `<h4>${esc(title)}</h4><ul>${items.join("")}</ul>` : "";
    const pairs = b.pairs.map(
      (p) => `<li><code>${esc(p.new)}</code> → <code>${esc(p.final)}</code>${
        p.final !== p.old ? ` <span class="muted">(${esc(t.newIdMark)}, ${esc(t.previously)} <code>${esc(p.old)}</code>)</span>` : ""
      }</li>`
    );
    const corrections = (b.corrections || []).map(
      (c) => `<li><code>${esc(c.statistic_id)}</code>: ${esc(number.format(c.adjustment))} ${esc(c.unit)}
        <span class="muted">– ${esc(t[`status_${c.status}`] || c.status)}${c.phase === "undo" ? `, ${esc(t.duringUndo)}` : ""}</span></li>`
    );
    return `<div class="details">
      ${section(t.dEntities, pairs)}
      ${b.changes.length ? section(t.dChanges, b.changes.map((c) => `<li>${esc(c)}</li>`)) : `<p class="muted">${esc(t.nothingElse)}</p>`}
      ${section(t.dAreas, (b.areas || []).map((a) => `<li>${esc(this._areaChange(a))}</li>`))}
      ${section(t.dReviews, b.reviews.map((r) => `<li>${esc(r.path)}: ${esc(r.reason)}</li>`))}
      ${section(t.dReports, b.reports.map((r) => `<li>${esc(r.where)}: ${esc(this._reason(r.reason))}</li>`))}
      ${section(t.dCorrections, corrections)}
      ${section(t.dNotes, (b.notes || []).map((n) => `<li>${esc(this._note(n))}</li>`))}
    </div>`;
  }

  _renderBackups() {
    const t = this._t;
    if (!this._backups.length) return this._renderPending() + `<p class="muted">${esc(t.noHistory)}</p>`;
    const locale = this._locale();
    const when = (iso) => new Date(iso).toLocaleString(locale);
    return this._renderPending() + `<ul class="backups">${this._backups
      .map(
        (b) => `<li><details data-swap="${esc(b.backup_id)}" ${this._open.has(b.backup_id) ? "open" : ""}>
          <summary><span><strong>${esc(b.old_device)} → ${esc(b.new_device)}</strong><br>
          <span class="muted">${esc(when(b.created))} · ${esc(t.entities)}: ${b.pairs.length}${
            b.undone ? ` · ${esc(t.undoneAt)} ${esc(when(b.undone))}` : ""
          }${
            b.from_deleted
              ? ` · ${esc(t.fromDeletedMark)}`
              : b.old_device_removed && !b.undone
                ? ` · ${esc(t.oldRemoved)}`
                : ""
          }</span></span>
          ${b.can_undo ? `<button data-undo="${esc(b.backup_id)}" ${this._state.busy ? "disabled" : ""}>${esc(t.undo)}</button>` : ""}</summary>
          ${this._renderSwapDetails(b)}</details></li>`
      )
      .join("")}</ul>`;
  }

  _render() {
    if (!this._hass) return;
    const t = this._t;
    const s = this._state;
    const body = {
      select: () => this._renderSelect(),
      pairs: () => this._renderPairs(),
      preview: () => this._renderPreview(),
      done: () => this._renderDone(),
    }[s.step]();
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <header>
        ${this._narrow ? `<button id="menu" class="icon" title="Menu">☰</button>` : ""}
        <h1>Nine Lives</h1>
      </header>
      <main>
        ${s.error ? `<p class="error">${esc(t.error)}: ${esc(s.error)}</p>` : ""}
        ${s.message ? `<p class="ok">${esc(s.message)}</p>` : ""}
        <section class="card">${body}</section>
        <section class="card"><h2>${esc(t.history)}</h2>${this._renderBackups()}</section>
      </main>`;
    this._bind();
  }

  _bind() {
    const $ = (sel) => this.shadowRoot.querySelector(sel);
    const on = (sel, ev, fn) => $(sel)?.addEventListener(ev, fn);
    on("#menu", "click", () =>
      this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }))
    );
    on("#filter", "input", (e) => {
      this._state.filter = e.target.value;
      const pos = e.target.selectionStart;
      this._render();
      const input = $("#filter");
      input.focus();
      input.setSelectionRange(pos, pos);
    });
    on("#old", "change", (e) => {
      this._state.oldId = e.target.value;
      this._compare();
    });
    on("#new", "change", (e) => {
      this._state.newId = e.target.value;
      this._compare();
    });
    on("#ack", "change", (e) => {
      this._state.ack = e.target.checked;
      this._render();
    });
    on("#apply-ack", "change", (e) => {
      this._state.applyAck = e.target.checked;
      this._render();
    });
    on("#next", "click", () => this._propose());
    on("#mode", "click", (e) => {
      e.preventDefault();
      this._state.fromDeleted = !this._state.fromDeleted;
      this._state.oldId = "";
      this._compare();
    });
    on("#swap-sides", "click", () => {
      [this._state.oldId, this._state.newId] = [this._state.newId, this._state.oldId];
      this._compare();
    });
    this.shadowRoot.querySelectorAll("button[data-identify]").forEach((el) =>
      el.addEventListener("click", () => this._identify(el.dataset.identify))
    );
    on("#back", "click", () => this._go(this._state.step === "preview" ? "pairs" : "select"));
    on("#preview", "click", () => this._preview());
    on("#apply", "click", () => this._apply());
    on("#again", "click", () => this._reset());
    this.shadowRoot.querySelectorAll("select[data-pair]").forEach((el) =>
      el.addEventListener("change", (e) => {
        this._state.pairs[Number(e.target.dataset.pair)].new = e.target.value;
        this._render();
      })
    );
    this.shadowRoot.querySelectorAll("input[data-tidy]").forEach((el) =>
      el.addEventListener("change", (e) => {
        this._state.pairs[Number(e.target.dataset.tidy)].useTidy = e.target.checked;
      })
    );
    this.shadowRoot.querySelectorAll("button[data-undo]").forEach((el) =>
      el.addEventListener("click", (e) => {
        // The button sits in the summary; keep it from opening the details.
        e.preventDefault();
        this._state.message = null;
        this._undo(el.dataset.undo);
      })
    );
    this.shadowRoot.querySelectorAll("details[data-swap]").forEach((el) =>
      el.addEventListener("toggle", () => {
        if (el.open) this._open.add(el.dataset.swap);
        else this._open.delete(el.dataset.swap);
      })
    );
  }
}

const STYLE = `
  :host { display: block; min-height: 100%; background: var(--primary-background-color);
    color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  header { display: flex; align-items: center; gap: 8px; height: 56px; padding: 0 12px;
    background: var(--app-header-background-color, var(--primary-color));
    color: var(--app-header-text-color, #fff); }
  header h1 { font-size: 20px; font-weight: 400; margin: 0; }
  main { max-width: 860px; margin: 0 auto; padding: 16px; }
  .card { background: var(--card-background-color, #fff); border-radius: var(--ha-card-border-radius, 12px);
    border: 1px solid var(--divider-color); padding: 16px; margin-bottom: 16px; }
  h2 { font-size: 18px; font-weight: 500; margin: 0 0 8px; }
  h3 { font-size: 15px; font-weight: 500; margin: 16px 0 4px; }
  label { display: block; margin: 12px 0; font-weight: 500; }
  select, input { display: block; width: 100%; box-sizing: border-box; margin-top: 4px; padding: 8px;
    font: inherit; color: inherit; background: var(--secondary-background-color);
    border: 1px solid var(--divider-color); border-radius: 6px; }
  table { width: 100%; border-collapse: collapse; }
  th { text-align: left; font-weight: 500; padding: 4px; }
  td { padding: 4px; vertical-align: middle; word-break: break-word; }
  td select { margin: 0; }
  .value { font-size: 13px; color: var(--secondary-text-color); margin-top: 2px; }
  tr.tidy td { padding-top: 0; font-size: 13px; }
  tr.tidy label { margin: 0 0 8px; font-weight: 400; display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  tr.tidy input { width: auto; display: inline; margin: 0; }
  .arrow { width: 24px; text-align: center; color: var(--secondary-text-color); }
  .actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
  button { font: inherit; padding: 8px 16px; border-radius: 6px; cursor: pointer;
    border: 1px solid var(--divider-color); background: transparent; color: var(--primary-color); }
  button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: transparent; }
  button:disabled { opacity: .5; cursor: default; }
  button.small { padding: 4px 10px; font-size: 13px; }
  button.icon { border: 0; color: inherit; font-size: 20px; padding: 4px 8px; }
  .muted { color: var(--secondary-text-color); }
  a { color: var(--primary-color); font-size: 14px; }
  .warn { color: var(--warning-color, #ff9800); }
  .function { margin: 6px 0 10px; font-size: 14px; }
  .danger { margin: 16px 0; padding: 12px 14px; border: 2px solid var(--error-color, #db4437);
    border-radius: 8px; background: color-mix(in srgb, var(--error-color, #db4437) 12%, transparent); }
  .danger > strong { color: var(--error-color, #db4437); font-size: 16px; }
  .danger p { margin: 6px 0; }
  label.ack { display: flex; gap: 8px; align-items: center; margin: 10px 0 0; font-weight: 500; }
  label.ack input { width: auto; margin: 0; }
  .unfit { margin-top: 4px; font-size: 13px; font-weight: 500; color: var(--error-color, #db4437); }
  .note { margin: 16px 0 0; font-size: 13px; color: var(--secondary-text-color); }
  .note a { font-size: inherit; color: inherit; }
  .error { color: var(--error-color, #db4437); }
  .ok { color: var(--success-color, #43a047); font-weight: 500; }
  code { font-size: 13px; }
  ul { padding-left: 20px; margin: 4px 0; }
  ul.backups { list-style: none; padding: 0; }
  ul.backups > li { padding: 8px 0; border-top: 1px solid var(--divider-color); }
  ul.backups summary { display: flex; justify-content: space-between; align-items: center; gap: 8px;
    cursor: pointer; list-style: none; }
  ul.backups summary::-webkit-details-marker { display: none; }
  ul.backups summary > span::before { content: "▸ "; color: var(--secondary-text-color); }
  ul.backups details[open] summary > span::before { content: "▾ "; }
  .details { margin: 8px 0 4px 18px; font-size: 14px; }
  .details h4 { font-size: 14px; font-weight: 500; margin: 10px 0 2px; }
  @media (max-width: 600px) { main { padding: 8px; } }
`;

customElements.define("nine-lives-panel", NineLivesPanel);
