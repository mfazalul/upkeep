"use strict";

const embedded = window.parent !== window && new URLSearchParams(location.search).get("ha") === "1";
const requests = new Map();
let requestId = 0;
if (embedded) {
  document.documentElement.classList.add("home-assistant");
  window.addEventListener("message", event => {
    if (event.origin !== location.origin || event.source !== window.parent) return;
    const reply = event.data;
    const pending = reply?.type === "upkeep:reply" && requests.get(reply.id);
    if (!pending) return;
    requests.delete(reply.id);
    clearTimeout(pending.timeout);
    if (reply.error) pending.reject(new Error(reply.error));
    else pending.resolve(reply.result);
  });
}

const content = document.querySelector("#content");
const notice = document.querySelector("#notice");
const dialog = document.querySelector("#dialog");
const editor = document.querySelector("#editor");
const fields = document.querySelector("#fields");
const formError = document.querySelector("#form-error");
const saveButton = document.querySelector("#save-dialog");
const pageNames = {
  schedule: "Schedule", equipment: "Equipment", vehicles: "Vehicles",
  history: "Service history", ideas: "Task ideas",
};
const statusOptions = {
  active: "Open tasks", overdue: "Overdue", upcoming: "Next 30 days",
  unscheduled: "Needs scheduling", complete: "Completed", archived: "Archived",
};
const dateFormat = new Intl.DateTimeFormat("en-CA", {
  day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
});
const longDate = new Intl.DateTimeFormat("en-CA", {
  weekday: "long", day: "numeric", month: "long", timeZone: "UTC",
});
const monthFormat = new Intl.DateTimeFormat("en-CA", {month: "long", timeZone: "UTC"});
const numberFormat = new Intl.NumberFormat("en-CA");
const numberFields = [
  "asset_id", "year", "odometer", "interval_value", "annual_month",
  "annual_day", "distance", "first_due_km",
];

let state;
let catalog = [];
let statusFilter = "active";
let assetFilter = "all";
let ideaFilter = "home";
let historyFilter = "all";
let showArchived = false;
let submitForm;
let busy = false;
let noticeTimeout;

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[character]));
}

function formatDate(value, formatter = dateFormat) {
  return value ? formatter.format(new Date(value + "T12:00:00Z")) : "—";
}

function km(value) {
  return value == null ? "—" : numberFormat.format(value) + " km";
}

function plural(number, word) {
  return number + " " + word + (number === 1 ? "" : "s");
}

function currentPage() {
  const hash = location.hash.slice(1);
  return Object.hasOwn(pageNames, hash) ? hash : "schedule";
}

async function api(path, method = "GET", body) {
  if (embedded) {
    return new Promise((resolve, reject) => {
      const id = ++requestId;
      const timeout = setTimeout(() => {
        requests.delete(id);
        reject(new Error("Home Assistant did not respond. Try again."));
      }, 12000);
      requests.set(id, {resolve, reject, timeout});
      window.parent.postMessage({type: "upkeep:request", id, path, method, data: body}, location.origin);
    });
  }
  const options = {method};
  if (body !== undefined) {
    options.headers = {"Content-Type": "application/json"};
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The request failed.");
  return result;
}

function announce(message, isError = false) {
  clearTimeout(noticeTimeout);
  notice.hidden = !message;
  notice.classList.toggle("error", isError);
  notice.textContent = message;
  if (message && !isError) noticeTimeout = setTimeout(() => { notice.hidden = true; }, 5500);
}

function assetFor(task) {
  return state.assets.find(asset => asset.id === task.asset_id);
}

function taskFor(id) {
  return state.tasks.find(task => task.id === id);
}

function option(value, text, selected) {
  return `<option value="${escapeHtml(value)}"${String(value) === String(selected) ? " selected" : ""}>${escapeHtml(text)}</option>`;
}

function button(label, action, id, style = "button") {
  return `<button type="button" class="${style}" data-action="${action}"${id == null ? "" : ` data-id="${escapeHtml(id)}"`}>${escapeHtml(label)}</button>`;
}

function selectFilter(id, caption, options) {
  return `<label class="filter-label">${caption}<select id="${id}">${options}</select></label>`;
}

function pageHeader(title, detail, action = "") {
  return `<header class="page-head"><div><h1>${title}</h1>${detail ? `<p class="page-detail">${detail}</p>` : ""}</div>${action}</header>`;
}

function paint({focusFilter} = {}) {
  if (!state) return;
  const page = currentPage();
  document.title = `${pageNames[page]} · Upkeep`;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.dataset.page === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const views = {schedule: scheduleView, equipment: () => assetsView("home"),
    vehicles: () => assetsView("vehicle"), history: historyView, ideas: ideasView};
  content.innerHTML = views[page]();
  if (focusFilter) document.getElementById(focusFilter)?.focus();
}

function visibleForStatus(task, status) {
  if (status === "active") return !["complete", "archived"].includes(task.status);
  if (status === "upcoming") {
    return !["overdue", "complete", "archived"].includes(task.status) &&
      task.days_left != null && task.days_left <= 30;
  }
  return task.status === status;
}

function scheduleView() {
  const scope = state.tasks.filter(task => assetFilter === "all" || String(task.asset_id) === assetFilter);
  const stats = ["overdue", "upcoming", "unscheduled"].map(filter => {
    const count = scope.filter(task => visibleForStatus(task, filter)).length;
    const label = filter === "upcoming" ? "Due in 30 days" : statusOptions[filter];
    return `<button type="button" class="stat" data-filter="${filter}" data-action="quick-filter"
      aria-pressed="${statusFilter === filter}"><strong class="${count ? "has-overdue" : ""}">${count}</strong><span>${label}</span></button>`;
  }).join("");
  const tasks = scope.filter(task => visibleForStatus(task, statusFilter));
  const availableAssets = state.assets.filter(asset => !asset.archived || statusFilter === "archived");
  const assetOptions = option("all", "All equipment and vehicles", assetFilter) +
    availableAssets.map(asset => option(asset.id, asset.name, assetFilter)).join("");
  return pageHeader("Maintenance schedule", formatDate(state.today, longDate),
    button("Add task", "add-task", null, "button primary")) +
    `<div class="stats" aria-label="Task overview">${stats}</div>
    <div class="toolbar"><h2>Tasks</h2><div class="filters">
    ${selectFilter("status-filter", "Status", Object.entries(statusOptions).map(([key, label]) => option(key, label, statusFilter)).join(""))}
    ${selectFilter("asset-filter", "Equipment or vehicle", assetOptions)}
    </div></div>${tasks.length ? scheduleTable(tasks) : scheduleEmpty()}
    <div class="lower-link"><span>Looking for jobs to add?</span><a class="text-button" href="#ideas">Browse task ideas</a></div>`;
}

function dueCell(task) {
  if (task.status === "complete") return '<span class="quiet">Completed</span>';
  if (task.status === "archived") return '<span class="quiet">Archived</span>';
  const values = [];
  const notes = [];
  if (task.next_due) {
    values.push(formatDate(task.next_due));
    if (task.days_left < 0) notes.push(plural(-task.days_left, "day") + " overdue");
    if (task.days_left === 0) notes.push("Due today");
  }
  if (task.next_due_km != null) {
    values.push(km(task.next_due_km));
    if (task.km_left < 0) notes.push(km(-task.km_left) + " overdue");
    if (task.km_left === 0) notes.push("Odometer target reached");
    if (task.km_left == null) notes.push("Add current odometer");
    if (task.km_left > 0 && task.km_left <= 500) notes.push(km(task.km_left) + " left");
  }
  if (!values.length) return '<span class="quiet">Needs scheduling</span>';
  return `<span class="due-value ${task.status}">${values.join(" · ")}</span>
    ${notes.length ? `<span class="status-note ${task.status}">${notes.join(" · ")}</span>` : ""}`;
}

function scheduleTable(tasks) {
  const rows = tasks.map(task => {
    const asset = assetFor(task);
    const action = task.status === "unscheduled"
      ? `<div class="actions">${button("Set schedule", "edit-task", task.id, "text-button")}${button("Mark done", "complete", task.id)}</div>`
      : ["complete", "archived"].includes(task.status)
        ? button("Details", "edit-task", task.id, "text-button")
        : button("Mark done", "complete", task.id);
    return `<tr>
      <td>${button(task.title, "edit-task", task.id, "text-button row-title")}<span class="row-subtitle">${escapeHtml(asset?.name || "Home")}</span></td>
      <td>${dueCell(task)}</td><td class="quiet">${formatDate(task.last_done)}</td>
      <td>${action}</td></tr>`;
  }).join("");
  return `<table class="schedule-table"><colgroup><col><col><col><col></colgroup><thead>
    <tr><th scope="col">Task</th><th scope="col">Next due</th><th scope="col">Last done</th><th scope="col">Action</th></tr>
    </thead><tbody>${rows}</tbody></table>`;
}

function scheduleEmpty() {
  const messages = {overdue: "Nothing is overdue.", upcoming: "Nothing is due in the next 30 days.",
    unscheduled: "Every open task has a schedule.", complete: "No completed one-time tasks.",
    archived: "No archived tasks.", active: "No open tasks for this selection."};
  return `<div class="empty"><p>${messages[statusFilter]}</p>${statusFilter === "active" ?
    '<a class="text-button" href="#ideas">Browse task ideas</a>' : ""}</div>`;
}

function assetsView(kind) {
  const vehicle = kind === "vehicle";
  const label = vehicle ? "vehicle" : "equipment";
  const filtered = state.assets.filter(asset => asset.kind === kind && (showArchived || !asset.archived));
  const rows = filtered.map(asset => {
    const metadata = [vehicle ? asset.year : asset.location, [asset.brand, asset.model].filter(Boolean).join(" "),
      vehicle && asset.odometer != null ? km(asset.odometer) : "", asset.archived ? "Archived" : ""].filter(Boolean);
    const tasks = state.tasks.filter(task => task.asset_id === asset.id && !["complete", "archived"].includes(task.status));
    return `<article class="asset-row">
      <div>${button(asset.name, "edit-asset", asset.id, "text-button asset-title")}
      <div class="asset-meta">${(metadata.length ? metadata : [vehicle ? "Add make and model" : "Add brand and model number"]).map(value => `<span>${escapeHtml(value)}</span>`).join("")}</div>
      ${asset.serial ? `<p class="asset-notes">${vehicle ? "VIN" : "Serial"} ${escapeHtml(asset.serial)}</p>` : ""}
      ${asset.notes ? `<p class="asset-notes">${escapeHtml(asset.notes)}</p>` : ""}</div>
      <div class="actions">${asset.archived ? "" : (vehicle ? button("Update km", "edit-asset", asset.id) : "") +
        button("Add task", "task-for-asset", asset.id)}
      ${button("Edit", "edit-asset", asset.id, "text-button")}</div>
      ${tasks.length ? `<div class="asset-task-links">${tasks.map(task => button(task.title, "edit-task", task.id, "text-button")).join("")}</div>` : ""}
    </article>`;
  }).join("");
  const archivedExists = state.assets.some(asset => asset.kind === kind && asset.archived);
  return pageHeader(vehicle ? "Vehicles" : "Equipment", vehicle ? "Odometer readings and maintenance by vehicle." : "Model numbers, replacement parts and maintenance by equipment.",
    button("Add " + label, "add-asset", kind, "button primary")) +
    (rows ? `<div class="asset-list">${rows}</div>` : `<div class="empty"><p>${vehicle ? "Add your car to track service by date or kilometres." : "No equipment recorded."}</p>${button("Add " + label, "add-asset", kind, "text-button")}</div>`) +
    (archivedExists ? `<div class="section-gap">${button(showArchived ? "Hide archived" : "Show archived", "toggle-archives", null, "text-button")}</div>` : "");
}

function ideasView() {
  const groups = groupIdeas();
  const seen = new Set(state.tasks.filter(task => task.status !== "archived").map(task => task.title.toLowerCase()));
  const sections = [...groups.entries()].map(([group, items]) => `<section class="idea-group"><h2>${escapeHtml(group)}</h2>
    ${items.map(item => `<article class="idea-row"><div><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.notes)}</p></div>
      ${button(seen.has(item.title.toLowerCase()) ? "Add another" : "Use task", "use-idea", item.id)}</article>`).join("")}</section>`).join("");
  return pageHeader("Task ideas", "Choose jobs that apply to your home or vehicle. Set intervals using the owner’s manual.") +
    `<div class="ideas-content"><div class="toolbar">${selectFilter("idea-filter", "Show ideas for",
      option("home", "Home", ideaFilter) + option("vehicle", "Vehicles", ideaFilter))}</div>${sections}</div>`;
}

function groupIdeas() {
  const groups = new Map();
  for (const item of catalog.filter(entry => entry.kind === ideaFilter)) {
    if (!groups.has(item.group)) groups.set(item.group, []);
    groups.get(item.group).push(item);
  }
  return groups;
}

function historyView() {
  const entries = state.history.filter(entry => historyFilter === "all" ||
    String(taskFor(entry.task_id)?.asset_id) === historyFilter);
  const assetOptions = option("all", "All equipment and vehicles", historyFilter) +
    state.assets.map(asset => option(asset.id, asset.name, historyFilter)).join("");
  const rows = entries.map(entry => {
    const task = taskFor(entry.task_id);
    const asset = task && assetFor(task);
    return `<tr><td>${escapeHtml(task?.title || "Task")}<span class="row-subtitle">${escapeHtml(asset?.name || "Home")}</span></td>
      <td>${formatDate(entry.completed_on)}</td><td>${km(entry.odometer)}</td>
      <td class="history-notes">${escapeHtml(entry.notes || "—")}</td></tr>`;
  }).join("");
  return pageHeader("Service history", "") +
    `<div class="toolbar">${selectFilter("history-filter", "Equipment or vehicle", assetOptions)}</div>` +
    (rows ? `<table class="history-table"><colgroup><col><col><col><col></colgroup>
      <thead><tr><th scope="col">Task</th><th scope="col">Completed</th><th scope="col">Odometer</th><th scope="col">Notes</th></tr></thead>
      <tbody>${rows}</tbody></table>` : '<div class="empty"><p>Completed tasks will appear here.</p></div>');
}

function fillForm(values) {
  for (const [key, value] of Object.entries(values)) {
    const field = editor.elements.namedItem(key);
    if (field && value != null) field.value = value;
  }
}

function dataFromForm() {
  const data = Object.fromEntries(new FormData(editor));
  for (const key of numberFields) {
    if (Object.hasOwn(data, key)) data[key] = data[key] === "" ? null : Number(data[key]);
  }
  return data;
}

function installForm(template, title, saveLabel, action) {
  fields.replaceChildren(document.querySelector(`#${template}`).content.cloneNode(true));
  document.querySelector("#dialog-title").textContent = title;
  saveButton.textContent = saveLabel;
  formError.hidden = true;
  submitForm = action;
}

function archiveControl(table, record) {
  const archiveButton = document.createElement("button");
  archiveButton.type = "button";
  archiveButton.className = "text-button";
  archiveButton.textContent = record.archived ? "Restore record" : "Archive record";
  archiveButton.addEventListener("click", async () => {
    if (busy) return;
    await write(archiveButton, async () => {
      await api(`/api/${table}/${record.id}/archive`, "POST", {archived: !record.archived});
      if (table === "assets" && !record.archived) assetFilter = "all";
      return record.archived ? "Record restored." : "Record archived.";
    });
  });
  fields.append(archiveButton);
}

function editAsset(kind, record) {
  const vehicle = kind === "vehicle";
  const noun = vehicle ? "vehicle" : "equipment";
  installForm("asset-form", record ? "Edit " + noun : "Add " + noun, "Save " + noun, async () => {
    await api(record ? `/api/assets/${record.id}` : "/api/assets", record ? "PATCH" : "POST",
      {...dataFromForm(), kind});
    return vehicle ? "Vehicle saved." : "Equipment saved.";
  });
  fields.querySelector("[data-vehicle]").hidden = !vehicle;
  fields.querySelector("[data-home]").hidden = vehicle;
  if (vehicle) {
    fields.querySelector("#brand-label span").textContent = "Make";
    fields.querySelector("#model-label span").textContent = "Model";
  }
  if (record) {
    fillForm(record);
    archiveControl("assets", record);
  }
  dialog.showModal();
}

function changeTaskFields(record) {
  const values = editor.elements;
  const mode = values.mode.value;
  const asset = state.assets.find(item => item.id === Number(values.asset_id.value));
  const sameCompletedMode = record?.mode === mode && record.last_done;
  fields.querySelector("[data-interval]").hidden = mode !== "interval";
  fields.querySelector("[data-first]").hidden = mode === "annual" || !!sameCompletedMode;
  fields.querySelector("[data-annual]").hidden = mode !== "annual";
  fields.querySelector("[data-distance]").hidden = mode === "annual" || asset?.kind !== "vehicle";
  fields.querySelector("[data-repeat-km]").hidden = mode !== "interval";
  values.first_due_km.closest("label").hidden = !!sameCompletedMode && record.last_odometer != null && !!values.distance.value;
  values.annual_day.required = mode === "annual";
  values.annual_month.required = mode === "annual";
}

function editTask(record, selectedAsset, idea) {
  if (idea?.kind === "vehicle" && !state.assets.some(asset => asset.kind === "vehicle" && !asset.archived)) {
    editAsset("vehicle");
    return;
  }
  installForm("task-form", record ? "Edit task" : "Add task", "Save task", async () => {
    const data = dataFromForm();
    if (idea?.kind === "vehicle" && data.asset_id == null) throw new Error("Choose a vehicle for this task.");
    await api(record ? `/api/tasks/${record.id}` : "/api/tasks", record ? "PATCH" : "POST", data);
    return "Task saved.";
  });
  const assets = state.assets.filter(asset => (!asset.archived || asset.id === record?.asset_id) &&
    (idea?.kind !== "vehicle" || asset.kind === "vehicle"));
  const initial = record?.asset_id ?? selectedAsset ?? (idea?.kind === "vehicle" ? assets[0]?.id : "");
  editor.elements.asset_id.innerHTML = (idea?.kind === "vehicle" ? "" : option("", "Home (general)", initial)) +
    assets.map(asset => option(asset.id, asset.name, initial)).join("");
  editor.elements.annual_month.innerHTML = Array.from({length: 12}, (_, index) =>
    option(index + 1, monthFormat.format(new Date(Date.UTC(2000, index, 1))), "")).join("");
  const values = record || (idea ? {title: idea.title, notes: idea.notes} : {});
  fillForm(values);
  if (record?.last_done) {
    for (const item of editor.elements.asset_id.options) {
      item.disabled = item.value !== editor.elements.asset_id.value;
    }
  }
  editor.elements.mode.onchange = () => changeTaskFields(record);
  editor.elements.asset_id.onchange = () => changeTaskFields(record);
  editor.elements.distance.oninput = () => changeTaskFields(record);
  changeTaskFields(record);
  if (record) archiveControl("tasks", record);
  dialog.showModal();
}

function completeTask(task) {
  const asset = assetFor(task);
  installForm("completion-form", "Record completion", "Mark done", async () => {
    await api(`/api/tasks/${task.id}/complete`, "POST", dataFromForm());
    return "Completion recorded.";
  });
  fields.querySelector("#completion-title").textContent = task.title;
  fields.querySelector("[data-completion-km]").hidden = asset?.kind !== "vehicle";
  editor.elements.odometer.required = Boolean(task.distance);
  editor.elements.completed_on.max = state.today;
  fillForm({completed_on: state.today, odometer: asset?.odometer});
  dialog.showModal();
}

async function write(control, action) {
  busy = true;
  control.disabled = true;
  formError.hidden = true;
  try {
    const message = await action();
    dialog.close();
    try {
      state = await api("/api/data");
      paint();
      document.querySelector("h1")?.setAttribute("tabindex", "-1");
      document.querySelector("h1")?.focus();
      announce(message);
    } catch {
      announce("The record was saved. Reload to see the latest changes.", true);
    }
  } catch (error) {
    formError.textContent = error.message;
    formError.hidden = false;
  } finally {
    busy = false;
    control.disabled = false;
  }
}

content.addEventListener("click", event => {
  const control = event.target.closest("[data-action]");
  if (!control || !state) return;
  const id = Number(control.dataset.id);
  switch (control.dataset.action) {
    case "add-task":
      editTask(null, assetFilter === "all" ? null : Number(assetFilter));
      break;
    case "edit-task":
      editTask(taskFor(id));
      break;
    case "complete":
      completeTask(taskFor(id));
      break;
    case "add-asset":
      editAsset(control.dataset.id);
      break;
    case "edit-asset": {
      const asset = state.assets.find(item => item.id === id);
      editAsset(asset.kind, asset);
      if (control.textContent === "Update km") editor.elements.odometer.focus();
      break;
    }
    case "task-for-asset":
      editTask(null, id);
      break;
    case "use-idea":
      editTask(null, null, catalog.find(item => item.id === control.dataset.id));
      break;
    case "quick-filter":
      statusFilter = statusFilter === control.dataset.filter ? "active" : control.dataset.filter;
      if (statusFilter !== "archived" && state.assets.find(asset => String(asset.id) === assetFilter)?.archived) assetFilter = "all";
      paint();
      content.querySelector(`[data-filter="${control.dataset.filter}"]`)?.focus();
      break;
    case "toggle-archives":
      showArchived = !showArchived;
      paint();
      content.querySelector('[data-action="toggle-archives"]')?.focus();
      break;
  }
});

content.addEventListener("change", event => {
  const {value, id} = event.target;
  if (id === "status-filter") {
    statusFilter = value;
    if (statusFilter !== "archived" && state.assets.find(asset => String(asset.id) === assetFilter)?.archived) assetFilter = "all";
  }
  if (id === "asset-filter") assetFilter = value;
  if (id === "history-filter") historyFilter = value;
  if (id === "idea-filter") ideaFilter = value;
  paint({focusFilter: id});
});

editor.addEventListener("submit", event => {
  event.preventDefault();
  if (!busy) write(saveButton, submitForm);
});
dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
for (const id of ["close-dialog", "cancel-dialog"]) {
  document.getElementById(id).addEventListener("click", () => { if (!busy) dialog.close(); });
}
window.addEventListener("hashchange", () => {
  showArchived = false;
  paint();
  document.querySelector("#main").focus();
});

async function start() {
  try {
    [state, catalog] = await Promise.all([api("/api/data"), api("/api/catalog")]);
    paint();
  } catch {
    content.innerHTML = '<h1>Upkeep</h1><p class="page-detail">Maintenance records could not be loaded. Reload the page to try again.</p>';
  }
}

document.addEventListener("visibilitychange", async () => {
  if (document.hidden || dialog.open || !state) return;
  try {
    state = await api("/api/data");
    paint();
  } catch {
    announce("Could not refresh. The records on screen may be out of date.", true);
  }
});

start();
