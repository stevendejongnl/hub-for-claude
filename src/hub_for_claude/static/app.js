"use strict";

const state = {
  notes: [],
  accounts: [],
  filters: { scope: "", type: "", project: "", age: "", query: "" },
  cleanup: [],
  healthItems: [],
  usage: null,
  projects: [],
  projectAccount: "",
  project: null,
  inventory: null,
  healthReady: Promise.resolve(),
  toolCategory: "skills",
  toolFilters: { account: "", used: "", sort: "name" },
  file: null,
  fileReturn: "projects",
  fileEditing: false,
  selected: new Set(),
  sortOrder: "recent",
  current: null,
  selectedKey: null,
  editing: false,
  picking: false,
  picked: new Set(),
};
const element = (id) => document.getElementById(id);
const ARM_SECONDS = 5;
const TOAST_SECONDS = 4;
const THEME_MODES = ["auto", "light", "dark"];
const AGE_STEPS = [
  { value: "", label: "Any time", days: 0 },
  { value: "30", label: "Older than 30 days", days: 30 },
  { value: "90", label: "Older than 90 days", days: 90 },
  { value: "180", label: "Older than 180 days", days: 180 },
];
const REASON_LABELS = {
  "folder-missing": "folder gone",
  old: "old",
  "dead-path": "missing path",
};
let toastTimer = null;
const renderedData = new Map();

function noteKey(note) {
  return [note.account, note.slug, note.filename].join("/");
}

async function api(path, options = {}) {
  const headers = { "X-Requested-With": "hub-for-claude", "Content-Type": "application/json" };
  const response = await fetch(path, { ...options, headers });
  const payload = await response.json().catch(() => {
    throw new Error(`The server answered "${response.status} ${response.statusText}". Restart Hub for Claude and try again.`);
  });
  if (!response.ok) {
    throw new Error(payload.error || response.statusText);
  }
  return payload;
}

function post(path, body, method = "POST") {
  return api(path, { method, body: JSON.stringify(body) });
}

function showMessage(text, isError = false) {
  const toast = element("message");
  clearTimeout(toastTimer);
  toast.hidden = !text;
  toast.textContent = text;
  toast.classList.toggle("error", isError);
  if (text) toastTimer = setTimeout(() => { toast.hidden = true; }, TOAST_SECONDS * 1000);
}

// True when the data differs from what the page drew last. Equal data is not drawn again, to prevent flicker.
function isNewData(key, data) {
  const text = JSON.stringify(data);
  if (renderedData.get(key) === text) return false;
  renderedData.set(key, text);
  return true;
}

function makeElement(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function chip(text, className) {
  return makeElement("span", `chip ${className || ""}`.trim(), text);
}

/* ---------- formatting ---------- */

function projectLabel(slug) {
  const note = state.notes.find((candidate) => candidate.slug === slug);
  return note ? { title: note.project_title, subtitle: note.project_subtitle } : null;
}

function prettyProject(slug) {
  const label = projectLabel(slug);
  return label ? label.title : slug;
}

const ACCOUNT_STYLES = ["acct-a", "acct-b", "acct-c", "acct-d"];

function accountClass(name) {
  if (["shared", "work", "personal"].includes(name)) return name;
  const sum = [...name].reduce((total, letter) => total + letter.charCodeAt(0), 0);
  return ACCOUNT_STYLES[sum % ACCOUNT_STYLES.length];
}

function relativeTime(modified) {
  const moment = Date.parse(`${modified.replace(" ", "T")}:00Z`);
  const minutes = Math.round((Date.now() - moment) / 60000);
  if (Number.isNaN(minutes)) return modified;
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`;
  if (minutes < 60 * 24 * 30) return `${Math.round(minutes / 60 / 24)} d ago`;
  return modified.slice(0, 10);
}

function unique(values) {
  return [...new Set(values)].sort();
}

/* ---------- filtering ---------- */

function matchesQuery(note, query) {
  if (!query) return true;
  const haystack = [note.name, note.description, note.filename].join(" ").toLowerCase();
  return haystack.includes(query.toLowerCase());
}

function matchesFilters(note, skip) {
  const { scope, type, project, age, query } = state.filters;
  if (skip !== "age" && age && note.age_days < Number(age)) return false;
  if (skip !== "scope" && scope && note.account !== scope) return false;
  if (skip !== "type" && type && note.type !== type) return false;
  if (skip !== "project" && project && note.slug !== project) return false;
  return matchesQuery(note, query.trim());
}

function visibleNotes() {
  const notes = state.notes.filter((note) => matchesFilters(note, null));
  if (state.sortOrder === "name") return notes.sort((a, b) => a.name.localeCompare(b.name));
  return notes.sort((a, b) => b.modified.localeCompare(a.modified));
}

function countBy(field, skip) {
  const counts = new Map();
  for (const note of state.notes.filter((candidate) => matchesFilters(candidate, skip))) {
    counts.set(note[field], (counts.get(note[field]) || 0) + 1);
  }
  return counts;
}

/* ---------- sidebar ---------- */

function sideButton(entry, activeValue, onPick) {
  const item = makeElement("li");
  const button = makeElement("button");
  button.type = "button";
  button.title = entry.title || entry.label;
  button.setAttribute("aria-pressed", String(entry.value === activeValue));
  if (entry.dot) button.appendChild(makeElement("span", `dot ${entry.dot}`));
  button.appendChild(makeElement("span", "side-label", entry.label));
  button.appendChild(makeElement("span", "side-count", String(entry.count)));
  button.addEventListener("click", () => onPick(entry.value));
  item.appendChild(button);
  return item;
}

function renderSide(listId, entries, activeValue, filterName) {
  const onPick = (value) => {
    state.filters[filterName] = value === state.filters[filterName] ? "" : value;
    renderAll();
  };
  fillContent(listId, entries.map((entry) => sideButton(entry, activeValue, onPick)));
}

function withAll(entries, total) {
  return [{ value: "", label: "All", count: total }, ...entries];
}

function renderScopes() {
  element("scope-list").parentElement.hidden = state.accounts.length < 2;
  const counts = countBy("account", "scope");
  const names = ["shared", ...state.accounts];
  const entries = names.map((name) => ({ value: name, label: name, count: counts.get(name) || 0, dot: accountClass(name) }));
  const total = [...counts.values()].reduce((sum, value) => sum + value, 0);
  renderSide("scope-list", withAll(entries, total), state.filters.scope, "scope");
}

function renderTypes() {
  const counts = countBy("type", "type");
  const entries = unique(state.notes.map((note) => note.type)).map((name) => ({
    value: name, label: name, count: counts.get(name) || 0,
  }));
  const total = [...counts.values()].reduce((sum, value) => sum + value, 0);
  renderSide("type-list", withAll(entries, total), state.filters.type, "type");
}

function renderProjects() {
  const counts = countBy("slug", "project");
  const entries = unique(state.notes.map((note) => note.slug))
    .map((slug) => ({ value: slug, label: prettyProject(slug), title: projectLabel(slug)?.subtitle || slug, count: counts.get(slug) || 0 }))
    .filter((entry) => entry.count > 0 || entry.value === state.filters.project)
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
  const total = [...counts.values()].reduce((sum, value) => sum + value, 0);
  renderSide("project-list", withAll(entries, total), state.filters.project, "project");
}

function renderAges() {
  const entries = AGE_STEPS.map((step) => ({
    value: step.value,
    label: step.label,
    count: state.notes.filter((note) => matchesFilters(note, "age") && note.age_days >= step.days).length,
  }));
  const onPick = (value) => {
    state.filters.age = value;
    renderAll();
  };
  fillContent("age-list", entries.map((entry) => sideButton(entry, state.filters.age, onPick)));
}

/* ---------- list ---------- */

function noteCard(note) {
  const item = makeElement("li");
  const card = makeElement("div", `note-card ${accountClass(note.account)}`);
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.dataset.key = noteKey(note);
  card.classList.toggle("selected", card.dataset.key === state.selectedKey);
  card.appendChild(makeElement("div", "card-title", note.name));
  if (note.description) card.appendChild(makeElement("div", "card-description", note.description));
  const foot = makeElement("div", "card-foot");
  foot.append(chip(note.account, accountClass(note.account)), chip(note.type));
  foot.appendChild(makeElement("span", "when", relativeTime(note.modified)));
  card.appendChild(foot);
  if (state.picking) addPickBox(card, note);
  const activate = () => (state.picking ? togglePicked(note) : openNote(note));
  card.addEventListener("click", activate);
  card.addEventListener("keydown", (event) => {
    if (event.key === "Enter") activate();
  });
  item.appendChild(card);
  return item;
}

function renderList() {
  const visible = visibleNotes();
  fillContent("notes-list", visible.map(noteCard));
  element("list-empty").hidden = visible.length > 0;
  element("count").textContent = `${visible.length} of ${state.notes.length} notes`;
}

function renderStats() {
  const counts = new Map();
  for (const note of state.notes) counts.set(note.account, (counts.get(note.account) || 0) + 1);
  const entries = [["Notes", state.notes.length], ["Shared", counts.get("shared") || 0]];
  for (const account of state.accounts) entries.push([account, counts.get(account) || 0]);
  const cells = entries.slice(0, 4).map(([label, value]) => {
    const cell = makeElement("div", "stat");
    cell.append(makeElement("dt", "", label), makeElement("dd", "", String(value)));
    return cell;
  });
  fillContent("stats", cells);
}

function renderAll() {
  renderScopes();
  renderTypes();
  renderProjects();
  renderAges();
  renderList();
}

async function loadNotes() {
  state.accounts = await api("/api/accounts");
  splashStep("notes");
  if (isNewData("accounts", state.accounts)) buildUnshareButtons();
  state.notes = await api("/api/notes");
  if (!isNewData("notes", [state.accounts, state.notes])) return;
  renderAll();
  renderStats();
}

/* ---------- detail ---------- */

function setButtonVisibility(note) {
  const shared = note.account === "shared";
  element("share-button").hidden = shared || state.accounts.length < 2;
  element("unshare-buttons").hidden = !shared || note.slug === "generic";
}

function buildUnshareButtons() {
  const buttons = state.accounts.map((account) => {
    const button = makeElement("button", "", `Keep only in ${account}`);
    button.type = "button";
    armButton(button, `Click again: keep only in ${account}`, () => unshareCurrent(account));
    return button;
  });
  element("unshare-buttons").replaceChildren(...buttons);
}

function flattenFrontMatter(frontMatter) {
  const rows = [];
  for (const [key, value] of Object.entries(frontMatter || {})) {
    if (value && typeof value === "object") {
      for (const [inner, innerValue] of Object.entries(value)) rows.push([`${key}.${inner}`, innerValue]);
    } else {
      rows.push([key, value]);
    }
  }
  return rows;
}

function renderFrontMatter(frontMatter) {
  const rows = flattenFrontMatter(frontMatter);
  const nodes = rows.flatMap(([key, value]) => [makeElement("dt", "", key), makeElement("dd", "", String(value))]);
  element("front-matter-list").replaceChildren(...nodes);
  element("front-matter").hidden = rows.length === 0;
}

function renderChips(note) {
  element("detail-chips").replaceChildren(
    chip(note.account, accountClass(note.account)),
    chip(note.type),
    chip(prettyProject(note.slug)),
  );
}

function renderDetail(note) {
  element("empty").hidden = true;
  element("detail").hidden = false;
  element("detail-name").textContent = note.name;
  element("detail-description").textContent = note.description;
  element("detail-description").hidden = !note.description;
  element("detail-meta").textContent = `${note.filename} - modified ${note.modified} (${relativeTime(note.modified)})`;
  element("rendered").innerHTML = note.html;
  renderChips(note);
  renderNoteHealth();
  renderFrontMatter(note.front_matter);
  stopEditing();
  setButtonVisibility(note);
  document.querySelector(".detail-pane").scrollTop = 0;
}

async function openNote(summary) {
  const query = new URLSearchParams({
    account: summary.account,
    slug: summary.slug,
    filename: summary.filename,
  });
  showDetailSkeleton("note");
  try {
    const note = await api(`/api/note?${query}`);
    // The health messages sit above the note text. Waiting for them prevents a jump.
    await state.healthReady;
    state.current = note;
  } catch (problem) {
    hideDetailSkeleton("note");
    element("empty").hidden = Boolean(state.current);
    showMessage(problem.message, true);
    return;
  }
  state.selectedKey = noteKey(state.current);
  location.hash = state.selectedKey;
  if (element("shell").dataset.view !== "notes") selectTab("notes");
  renderDetail(state.current);
  hideDetailSkeleton("note");
  renderList();
  scrollListToSelected();
}

function scrollListToSelected() {
  const card = element("notes-list").querySelector(".selected");
  if (card) card.scrollIntoView({ block: "nearest" });
}

function closeNote() {
  state.current = null;
  state.selectedKey = null;
  history.replaceState(null, "", "#notes");
  element("detail").hidden = true;
  element("empty").hidden = false;
  renderList();
}

/* ---------- editing ---------- */

function startEditing() {
  if (!state.current) return;
  state.editing = true;
  element("editor-text").value = state.current.raw;
  element("rendered").hidden = true;
  element("front-matter").hidden = true;
  element("editor").hidden = false;
  element("editor-text").focus();
}

function stopEditing() {
  state.editing = false;
  element("rendered").hidden = false;
  element("front-matter").hidden = !state.current || flattenFrontMatter(state.current.front_matter).length === 0;
  element("editor").hidden = true;
}

async function saveEdit() {
  const note = state.current;
  const body = {
    account: note.account,
    slug: note.slug,
    filename: note.filename,
    raw: element("editor-text").value,
    modified_ns: note.modified_ns,
  };
  try {
    await post("/api/note", body, "PUT");
  } catch (problem) {
    showMessage(problem.message, true);
    return;
  }
  await refreshAndReopen(note);
  showMessage("Saved.");
}

async function refreshAndReopen(note) {
  await loadNotes();
  await openNote(note);
}

/* ---------- confirm buttons and note actions ---------- */

function armButton(button, armedLabel, action) {
  const original = button.textContent;
  let timer = null;
  function disarm() {
    clearTimeout(timer);
    timer = null;
    button.textContent = original;
    button.classList.remove("armed");
  }
  button.addEventListener("click", async () => {
    if (timer === null) {
      button.textContent = armedLabel;
      button.classList.add("armed");
      timer = setTimeout(disarm, ARM_SECONDS * 1000);
      return;
    }
    disarm();
    await whileBusy(button, action);
  });
}

async function shareCurrent() {
  const note = state.current;
  try {
    await post("/api/share", { account: note.account, slug: note.slug, filename: note.filename });
  } catch (problem) {
    showMessage(problem.message, true);
    return;
  }
  await refreshAndReopen({ ...note, account: "shared" });
  showMessage("Shared. Every account now reads this note.");
}

async function unshareCurrent(keepAccount) {
  const note = state.current;
  try {
    await post("/api/unshare", { slug: note.slug, filename: note.filename, keep_account: keepAccount });
  } catch (problem) {
    showMessage(problem.message, true);
    return;
  }
  await refreshAndReopen({ ...note, account: keepAccount });
  showMessage(`Unshared. Only ${keepAccount} keeps this note.`);
}

async function deleteCurrent() {
  const note = state.current;
  try {
    await post("/api/delete", { account: note.account, slug: note.slug, filename: note.filename, confirm: true });
  } catch (problem) {
    showMessage(problem.message, true);
    return;
  }
  closeNote();
  await loadNotes();
  showMessage("Moved to trash.");
}

async function syncNow() {
  const report = await post("/api/sync", {});
  const lines = [...report.warnings, ...report.changes];
  const nothingToDo = report.remote
    ? "Already in sync, including the memory bank remote."
    : "The accounts on this machine are in sync. The memory bank has no remote, so nothing goes to other machines.";
  showMessage(lines.length ? lines.join("; ") : nothingToDo);
  await loadNotes();
  await loadHealth();
}

/* ---------- health ---------- */

function openFromHealth(item) {
  selectTab("notes");
  openNote({ account: item.account, slug: item.slug, filename: item.filename });
}

function renderNoteHealth() {
  const list = element("note-health");
  const note = state.current;
  const mine = note ? state.healthItems.filter((item) => item.account === note.account
    && item.slug === note.slug && item.filename === note.filename) : [];
  const rows = mine.map((item) => {
    const row = makeElement("li", `note-health-item ${item.severity}`);
    row.append(chip(item.severity, item.severity), makeElement("span", "", `${item.kind}: ${item.detail}`));
    return row;
  });
  list.replaceChildren(...rows);
  list.hidden = rows.length === 0;
}

function healthItem(item) {
  const row = makeElement("li", "health-item");
  row.appendChild(chip(item.severity, item.severity));
  row.appendChild(makeElement("span", "health-kind", item.kind));
  const open = makeElement("button", "", "Open note");
  open.type = "button";
  open.addEventListener("click", () => openFromHealth(item));
  row.appendChild(open);
  row.appendChild(makeElement("span", "what", item.detail));
  row.appendChild(makeElement("span", "where", [item.account, prettyProject(item.slug), item.filename].join(" / ")));
  return row;
}

function renderHealthSummary(items) {
  const counts = new Map();
  for (const item of items) counts.set(item.severity, (counts.get(item.severity) || 0) + 1);
  const chips = ["error", "warning", "info"]
    .filter((severity) => counts.has(severity))
    .map((severity) => chip(`${counts.get(severity)} ${severity}`, severity));
  element("health-summary").replaceChildren(...chips);
}

async function fixDeadIndexLines() {
  try {
    const done = await post("/api/health/fix-index", {});
    showMessage(`Removed ${done.removed} dead index line${done.removed === 1 ? "" : "s"} from MEMORY.md.`);
    await loadHealth();
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

async function loadHealth() {
  const items = await api("/api/health");
  state.healthItems = items;
  if (!isNewData("health", items)) return;
  renderNoteHealth();
  fillContent("health-list", items.map(healthItem));
  element("health-empty").hidden = items.length > 0;
  renderHealthSummary(items);
  const dead = items.filter((item) => item.kind === "index-without-file").length;
  element("fix-index").hidden = dead === 0;
  element("fix-index").textContent = `Remove ${dead} dead index line${dead === 1 ? "" : "s"}`;
  const badge = element("health-count");
  const urgent = items.filter((item) => item.severity !== "info").length;
  badge.hidden = urgent === 0;
  badge.textContent = String(urgent);
  rememberLabel("health-count");
}

const SEARCH_HINTS = {
  notes: "Search notes by name, description or file",
  projects: "Search projects and instruction files",
  tools: "Search plugins, MCP servers and skills",
  cleanup: "Search notes by name, description or file",
  health: "Search notes by name, description or file",
  workflows: "Search sessions by name, project or workflow",
  media: "Search files by name or project",
  tasks: "Search sessions by name, project or workflow",
  remotes: "Search sessions by name, project or workflow",
};
const VIEWS = ["notes", "projects", "tools", "cleanup", "health", "workflows", "media", "tasks", "remotes", "file"];

function showView(name) {
  for (const view of VIEWS) {
    element(`${view}-view`).hidden = view !== name;
    const tab = document.getElementById(`tab-${view}`);
    if (tab) tab.setAttribute("aria-selected", String(view === name));
  }
  element("shell").dataset.view = name;
  element("search").placeholder = SEARCH_HINTS[name] || SEARCH_HINTS.notes;
}

function reportLoadProblem(problem) {
  clearSkeletons();
  showMessage(problem.message, true);
}

function selectTab(name) {
  showView(name);
  const wanted = name === "notes" ? state.selectedKey || "notes" : name;
  if (name !== "file" && decodeURIComponent(location.hash.slice(1)) !== wanted) location.hash = wanted;
  const loaders = { cleanup: loadCleanup, projects: loadProjects, tools: loadInventory, media: loadMedia };
  if (loaders[name]) loaders[name]().catch(reportLoadProblem);
}

/* ---------- cleanup ---------- */

function candidateKey(candidate) {
  return noteKey(candidate);
}

function shownCandidates() {
  const reason = element("reason-filter").value;
  if (!reason) return state.cleanup;
  return state.cleanup.filter((candidate) => candidate.reasons.some((entry) => entry.kind === reason));
}

function selectedCandidates() {
  return state.cleanup.filter((candidate) => state.selected.has(candidateKey(candidate)));
}

function toggleCandidate(candidate, checked) {
  if (checked) state.selected.add(candidateKey(candidate));
  else state.selected.delete(candidateKey(candidate));
  updateCleanupActions();
}

function cleanupRow(candidate) {
  const row = makeElement("li", "health-item cleanup-item");
  const box = makeElement("input");
  box.type = "checkbox";
  box.checked = state.selected.has(candidateKey(candidate));
  box.setAttribute("aria-label", `Select ${candidate.name}`);
  box.addEventListener("change", () => toggleCandidate(candidate, box.checked));
  row.appendChild(box);
  row.appendChild(makeElement("span", "health-kind", candidate.name));
  const open = makeElement("button", "", "Open note");
  open.type = "button";
  open.addEventListener("click", () => openFromHealth(candidate));
  row.appendChild(open);
  const why = candidate.reasons.map((entry) => `${REASON_LABELS[entry.kind]}: ${entry.detail}`).join(" | ");
  row.appendChild(makeElement("span", "what", why));
  row.appendChild(makeElement("span", "where", [candidate.account, prettyProject(candidate.slug), candidate.filename].join(" / ")));
  return row;
}

function updateCleanupActions() {
  const count = state.selected.size;
  element("trash-selected").disabled = count === 0;
  element("merge-selected").disabled = count !== 2;
  element("cleanup-hint").textContent = count ? `${count} selected` : "Tick notes to trash them, or tick two to merge.";
}

function renderCleanup() {
  const shown = shownCandidates();
  fillContent("cleanup-list", shown.map(cleanupRow));
  element("cleanup-empty").hidden = shown.length > 0;
  const badge = element("cleanup-count");
  badge.hidden = state.cleanup.length === 0;
  badge.textContent = String(state.cleanup.length);
  rememberLabel("cleanup-count");
  updateCleanupActions();
}

async function loadCleanup() {
  const days = element("stale-days").value;
  state.cleanup = await api(`/api/cleanup?stale_days=${encodeURIComponent(days)}`);
  const present = new Set(state.cleanup.map(candidateKey));
  state.selected = new Set([...state.selected].filter((key) => present.has(key)));
  if (isNewData("cleanup", state.cleanup)) renderCleanup();
}

function selectShown(checked) {
  for (const candidate of shownCandidates()) toggleCandidate(candidate, checked);
  renderCleanup();
}

async function trashSelected() {
  const chosen = selectedCandidates();
  for (const note of chosen) {
    await post("/api/delete", { account: note.account, slug: note.slug, filename: note.filename, confirm: true });
  }
  state.selected.clear();
  showMessage(`Moved ${chosen.length} notes to trash.`);
  await reloadAfterCleanup();
}

async function mergeSelected() {
  const [first, second] = selectedCandidates();
  const [fold, keep] = first.modified <= second.modified ? [first, second] : [second, first];
  const reference = (note) => ({ account: note.account, slug: note.slug, filename: note.filename });
  await post("/api/merge", { keep: reference(keep), fold: reference(fold) });
  state.selected.clear();
  showMessage(`Merged ${fold.name} into ${keep.name}.`);
  await reloadAfterCleanup();
}

async function reloadAfterCleanup() {
  await loadNotes();
  await loadHealth();
  await loadCleanup();
}

function guarded(action) {
  return async () => {
    try {
      await action();
    } catch (problem) {
      showMessage(problem.message, true);
    }
  };
}

/* ---------- projects ---------- */

function rowButton(label, action) {
  const button = makeElement("button", "", label);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function count(number, word) {
  return `${number} ${word}${number === 1 ? "" : "s"}`;
}

function emptyLine(text) {
  return makeElement("li", "empty-text", text);
}

function matchesProject(project) {
  const query = state.filters.query.trim().toLowerCase();
  if (state.projectAccount && !project.accounts.includes(state.projectAccount)) return false;
  return !query || `${project.name} ${project.subtitle}`.toLowerCase().includes(query);
}

function renderProjectAccounts() {
  const found = [...new Set(state.projects.flatMap((project) => project.accounts))].sort();
  if (!found.includes(state.projectAccount)) state.projectAccount = "";
  const options = [new Option("All", ""), ...found.map((account) => new Option(accountLabel(account), account))];
  element("project-account").replaceChildren(...options);
  element("project-account").value = state.projectAccount;
  element("project-account-label").hidden = found.length < 2;
}

function projectCard(project) {
  const item = makeElement("li");
  const card = makeElement("div", "note-card");
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.classList.toggle("selected", state.project !== null && state.project.slugs[0] === project.slugs[0]);
  card.appendChild(makeElement("div", "card-title", project.name));
  card.appendChild(makeElement("div", "card-sub", project.subtitle));
  const foot = makeElement("div", "card-foot");
  foot.append(chip(count(project.note_count, "note")), chip(count(project.file_count, "file")));
  foot.append(...accountChips(project.accounts));
  if (project.server_count) foot.appendChild(chip(`${project.server_count} MCP`));
  if (!project.exists) foot.appendChild(chip("folder gone", "warning"));
  card.appendChild(foot);
  const open = () => openProject(project);
  card.addEventListener("click", open);
  card.addEventListener("keydown", (event) => {
    if (event.key === "Enter") open();
  });
  item.appendChild(card);
  return item;
}

function renderProjectList() {
  if (!state.projects.length && element("project-cards").querySelector(".skeleton")) return;
  const shown = state.projects.filter(matchesProject);
  fillContent("project-cards", shown.map(projectCard));
  element("project-list-empty").hidden = shown.length > 0;
  element("project-count").textContent = `${shown.length} of ${state.projects.length} projects`;
}

async function loadProjects() {
  state.projects = await api("/api/projects");
  if (!isNewData("projects", state.projects)) return;
  renderProjectAccounts();
  renderProjectList();
}

function fileRow(record, backTab) {
  const item = makeElement("li", "row");
  item.appendChild(makeElement("div", "row-title", record.label));
  item.appendChild(makeElement("div", "row-detail", `${record.kind} - modified ${relativeTime(record.modified)}`));
  item.appendChild(rowButton("Open", () => openFile(record.path, backTab)));
  return item;
}

function projectNoteRow(note) {
  const item = makeElement("li", "row");
  item.appendChild(makeElement("div", "row-title", note.name));
  item.appendChild(makeElement("div", "row-detail", note.description));
  const chips = makeElement("div", "chips");
  chips.append(chip(note.account, accountClass(note.account)), chip(note.type));
  item.appendChild(chips);
  item.appendChild(rowButton("Open note", () => {
    selectTab("notes");
    openNote(note);
  }));
  return item;
}

function projectServerRow(server) {
  const item = makeElement("li", "row");
  item.appendChild(makeElement("div", "row-title", server.name));
  const chips = makeElement("div", "chips");
  chips.appendChild(chip(server.account, accountClass(server.account)));
  item.appendChild(chips);
  return item;
}

function fillList(listId, rows, emptyText) {
  element(listId).replaceChildren(...(rows.length ? rows : [emptyLine(emptyText)]));
}

function renderProject(project) {
  element("project-empty").hidden = true;
  element("project-detail").hidden = false;
  element("project-name").textContent = project.name;
  element("project-path").textContent = project.path || "No folder on disk matches this project.";
  const chips = [chip(`${count(project.slugs.length, "folder")} in Claude`)];
  if (!project.exists) chips.push(chip("folder gone", "warning"));
  element("project-chips").replaceChildren(...chips);
  fillList("project-files", project.files.map((record) => fileRow(record, "projects")), "No instruction files found.");
  fillList("project-notes", project.notes.map(projectNoteRow), "No notes for this project.");
  fillList("project-servers", project.servers.map(projectServerRow), "No project-scoped MCP servers.");
  document.querySelector("#projects-view .detail-pane").scrollTop = 0;
}

async function openProject(summary) {
  showDetailSkeleton("project");
  try {
    state.project = await api(`/api/project?slug=${encodeURIComponent(summary.slugs[0])}`);
  } catch (problem) {
    hideDetailSkeleton("project");
    element("project-empty").hidden = Boolean(state.project);
    showMessage(problem.message, true);
    return;
  }
  renderProject(state.project);
  hideDetailSkeleton("project");
  renderProjectList();
}

/* ---------- tools ---------- */

const TOOL_CATEGORIES = [
  ["skills", "Skills"],
  ["plugins", "Plugins"],
  ["mcp_servers", "MCP servers"],
  ["connectors", "Connectors"],
  ["marketplaces", "Marketplaces"],
  ["hooks", "Hooks"],
  ["commands", "Commands"],
  ["agents", "Agents"],
];

const OUTSIDE_LABEL = "not in your accounts";

function accountLabel(account) {
  return account === "default" && !state.accounts.includes(account) ? OUTSIDE_LABEL : account;
}

function shownAccounts(accounts) {
  return accounts.includes("shared") ? ["shared"] : accounts;
}

function accountChips(accounts) {
  return shownAccounts(accounts).map((account) => chip(accountLabel(account), account));
}

function normalName(name) {
  return String(name).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
}

function combineUsage(entries) {
  if (!entries.length) return null;
  const tools = new Map();
  for (const entry of entries) for (const tool of entry.top_tools) tools.set(tool.name, (tools.get(tool.name) || 0) + tool.count);
  return {
    count: entries.reduce((sum, entry) => sum + entry.count, 0),
    recent: entries.reduce((sum, entry) => sum + entry.recent, 0),
    last: entries.map((entry) => entry.last).sort().pop(),
    first: entries.map((entry) => entry.first).filter(Boolean).sort()[0] || "",
    projects: Math.max(...entries.map((entry) => entry.projects)),
    top_tools: [...tools].map(([name, count]) => ({ name, count })).sort((a, b) => b.count - a.count).slice(0, 3),
  };
}

function usageEntries(prefix, match) {
  const usage = state.usage ? state.usage.usage : {};
  return Object.keys(usage).filter((key) => key.startsWith(prefix) && match(key.slice(prefix.length))).map((key) => usage[key]);
}

function skillUsage(record) {
  const matches = (found) => found === record.name || found === record.label;
  const calls = combineUsage(usageEntries("skill:", matches));
  const runs = combineUsage(usageEntries("script:", matches));
  if (!runs) return calls;
  const both = combineUsage([...usageEntries("skill:", matches), ...usageEntries("script:", matches)]);
  const direct = { count: calls ? calls.count : 0, recent: calls ? calls.recent : 0 };
  return { ...both, ...direct, scripts: runs.count, uses: both.count, recentUses: both.recent };
}

function usageFor(category, record) {
  const name = record.name;
  const exact = (prefix) => combineUsage(usageEntries(prefix, (found) => found === name));
  if (category === "skills") return skillUsage(record);
  if (category === "commands") return exact("command:");
  if (category === "agents") return exact("agent:");
  const slug = normalName(name);
  const server = (wanted) => combineUsage(usageEntries("mcp:", (found) => found === wanted));
  if (category === "mcp_servers") return server(record.plugin ? normalName(`plugin_${record.plugin}_${name}`) : slug);
  if (category === "connectors") return server(normalName(`claude.ai ${name}`));
  if (category !== "plugins") return null;
  const owned = (found) => found.startsWith(`${name}:`);
  const mine = ["skill:", "command:", "agent:"].flatMap((prefix) => usageEntries(prefix, owned));
  return combineUsage(mine.concat(usageEntries("mcp:", (found) => found.startsWith(`plugin_${slug}_`))));
}

function statusPart(label, value) {
  const part = makeElement("span", "status-part");
  part.append(makeElement("span", "status-label", label), makeElement("span", "status-value", value));
  return part;
}

function statusLine(usage) {
  const line = makeElement("div", "statusline");
  if (!usage) {
    line.appendChild(makeElement("span", "status-label", state.usage?.ready ? "never used in your sessions" : "counting..."));
    return line;
  }
  const last = usage.last ? relativeTime(usage.last.slice(0, 16).replace("T", " ")) : "-";
  line.append(statusPart("last used", last), statusPart("total", String(usage.count)), statusPart("30 days", String(usage.recent)),
    statusPart("projects", String(usage.projects)), statusPart("first", usage.first || "-"));
  if (usage.scripts) line.appendChild(statusPart("direct script runs", String(usage.scripts)));
  if (usage.top_tools.length) {
    line.appendChild(statusPart("top", usage.top_tools.map((tool) => `${tool.name} ${tool.count}`).join(", ")));
  }
  return line;
}

function externalLink({ label, url }) {
  const anchor = makeElement("a", "row-link", label);
  anchor.href = url;
  anchor.target = "_blank";
  anchor.rel = "noopener noreferrer";
  anchor.addEventListener("click", (event) => openInDefaultBrowser(event, url));
  return anchor;
}

function toolRow({ title, detail, mono, chips, openPath, usage, remove, link }) {
  const item = makeElement("li", "row");
  item.appendChild(makeElement("div", "row-title", title));
  if (detail) item.appendChild(makeElement("div", `row-detail${mono ? " mono" : ""}`, detail));
  const status = usage === undefined ? null : statusLine(usage);
  if (status) item.appendChild(status);
  const chipBox = makeElement("div", "chips");
  chipBox.append(...chips);
  item.appendChild(chipBox);
  const actions = makeElement("div", "row-actions");
  if (link) actions.appendChild(externalLink(link));
  if (openPath) actions.appendChild(rowButton("Open", () => openFile(openPath, "tools")));
  if (remove) actions.appendChild(removeButton(remove));
  item.appendChild(actions);
  return item;
}

const REMOVE_LABELS = {
  skills: "Delete", commands: "Delete", agents: "Delete",
  mcp_servers: "Unregister", hooks: "Unregister", plugins: "Uninstall", marketplaces: "Remove",
};

function removalTarget(accounts) {
  if (accounts.includes("shared")) return "all accounts";
  return accounts.map((account) => (accountLabel(account) === OUTSIDE_LABEL ? "the default folder" : account)).join(", ");
}

function removeButton(record) {
  const category = state.toolCategory;
  const label = REMOVE_LABELS[category];
  const button = makeElement("button", "danger", label);
  button.type = "button";
  const also = category === "marketplaces" && record.installed.length ? ` Also uninstalls ${record.installed.join(", ")}.` : "";
  armButton(button, `${label} from ${removalTarget(record.accounts)}?${also}`, () => removeTool(category, record));
  return button;
}

async function removeTool(category, record) {
  try {
    await post("/api/tools/remove", { category, id: record.id, confirm: true });
  } catch (problem) {
    showMessage(problem.message, true);
    await loadInventory();
    return;
  }
  await loadInventory();
  const byClaude = { plugins: "Uninstalled.", marketplaces: "Marketplace removed." };
  const kept = byClaude[category] || "Removed. A copy is in the trash.";
  showMessage(`${kept} Restart running Claude sessions to apply it.`);
}

function contentsText(contents) {
  const labels = { skills: "skills", commands: "commands", agents: "agents", mcp: "MCP" };
  const parts = Object.entries(labels).filter(([key]) => contents[key]).map(([key, label]) => `${contents[key]} ${label}`);
  return parts.join(", ");
}

const CONNECTORS_URL = "https://claude.ai/settings/connectors";
const WITHOUT_USAGE = ["hooks", "marketplaces"];
const TOOL_NOTES = {
  connectors: "From the records Claude Code keeps on this machine, not a live list. Connectors are added and removed on claude.ai.",
};

function serverOrigin(record) {
  if (record.plugin) return `plugin: ${record.plugin}`;
  return record.scope === "project" ? `project: ${record.project}` : "user";
}

const TOOL_ROWS = {
  skills: (record, usage) => toolRow({ usage, title: record.name, detail: record.description, chips: accountChips(record.accounts), openPath: record.path, remove: record }),
  plugins: (record, usage) => toolRow({
    usage,
    remove: record,
    title: `${record.name} ${record.version}`.trim(),
    detail: [record.description, contentsText(record.contents || {}), record.marketplace].filter(Boolean).join(" - "),
    chips: [chip(record.enabled ? "enabled" : "off", record.enabled ? "on" : "off"), ...accountChips(record.accounts)],
  }),
  mcp_servers: (record, usage) => toolRow({
    usage,
    remove: record.plugin ? undefined : record,
    title: record.name,
    detail: record.target,
    mono: true,
    chips: [
      chip(record.transport),
      chip(serverOrigin(record)),
      ...(record.enabled ? [] : [chip("off", "off")]),
      ...(record.secret_names.length ? [chip(`secrets set: ${record.secret_names.join(", ")}`)] : []),
      ...accountChips(record.accounts),
    ],
  }),
  connectors: (record, usage) => toolRow({
    usage,
    title: record.name,
    chips: [chip(record.status, record.status === "needs authentication" ? "warning" : "on"), ...accountChips(record.accounts)],
    link: { label: "Manage on claude.ai", url: CONNECTORS_URL },
  }),
  marketplaces: (record) => toolRow({
    remove: record,
    title: record.name,
    detail: record.target,
    mono: true,
    chips: [
      chip(record.source),
      chip(record.installed.length ? `installed: ${record.installed.join(", ")}` : "no plugins installed"),
      ...(record.updated ? [chip(`updated ${record.updated}`)] : []),
      ...accountChips(record.accounts),
    ],
  }),
  hooks: (record) => toolRow({
    remove: record,
    title: record.matcher ? `${record.name} (${record.matcher})` : record.name,
    detail: record.command,
    mono: true,
    chips: accountChips(record.accounts),
  }),
  commands: (record, usage) => toolRow({ usage, title: record.name, chips: accountChips(record.accounts), openPath: record.path, remove: record }),
  agents: (record, usage) => toolRow({ usage, title: record.name, chips: accountChips(record.accounts), openPath: record.path, remove: record }),
};

function renderToolTabs() {
  const buttons = TOOL_CATEGORIES.map(([key, label]) => {
    const button = makeElement("button", "ghost", `${label} ${state.inventory[key].length}`);
    button.type = "button";
    button.setAttribute("aria-pressed", String(key === state.toolCategory));
    button.addEventListener("click", () => {
      state.toolCategory = key;
      renderTools();
    });
    return button;
  });
  element("tool-tabs").classList.add("tool-tabs");
  fillContent("tool-tabs", buttons);
}

function renderAccountFilter() {
  const found = new Set(state.inventory[state.toolCategory].flatMap((record) => record.accounts));
  if (!found.has(state.toolFilters.account)) state.toolFilters.account = "";
  const options = [new Option("All", ""), ...[...found].sort().map((account) => new Option(accountLabel(account), account))];
  element("tool-account").replaceChildren(...options);
  element("tool-account").value = state.toolFilters.account;
}

function passesUsage(usage, wanted) {
  if (!wanted) return true;
  if (wanted === "never") return !usage;
  if (wanted === "used") return Boolean(usage);
  return !usage || (usage.recentUses ?? usage.recent) === 0;
}

const TOOL_SORTS = {
  name: () => 0,
  last: (a, b) => (b.usage?.last || "").localeCompare(a.usage?.last || ""),
  count: (a, b) => (b.usage?.uses ?? b.usage?.count ?? 0) - (a.usage?.uses ?? a.usage?.count ?? 0),
};

function filteredTools() {
  const query = state.filters.query.trim().toLowerCase();
  const { account, used, sort } = state.toolFilters;
  const hasUsage = !WITHOUT_USAGE.includes(state.toolCategory) && Boolean(state.usage?.ready);
  return state.inventory[state.toolCategory]
    .filter((record) => !query || JSON.stringify(record).toLowerCase().includes(query))
    .filter((record) => !account || record.accounts.includes(account))
    .map((record) => ({ record, usage: usageFor(state.toolCategory, record) }))
    .filter((entry) => !hasUsage || passesUsage(entry.usage, used))
    .sort(hasUsage ? TOOL_SORTS[sort] : TOOL_SORTS.name);
}

function renderTools() {
  if (!state.inventory) return;
  renderToolTabs();
  renderAccountFilter();
  for (const label of document.querySelectorAll(".tool-filters .usage-only")) label.hidden = WITHOUT_USAGE.includes(state.toolCategory);
  element("tool-note").textContent = TOOL_NOTES[state.toolCategory] || "";
  element("tool-note").hidden = !TOOL_NOTES[state.toolCategory];
  const entries = filteredTools();
  fillContent("tool-list", entries.map((entry) => TOOL_ROWS[state.toolCategory](entry.record, entry.usage)));
  element("tool-empty").hidden = entries.length > 0;
  element("tool-count").textContent = `${entries.length} of ${state.inventory[state.toolCategory].length} shown`;
}

function wireToolFilters() {
  for (const key of ["account", "used", "sort"]) {
    element(`tool-${key}`).addEventListener("change", (event) => {
      state.toolFilters[key] = event.target.value;
      renderTools();
    });
  }
}

async function loadUsage() {
  try {
    state.usage = await api("/api/usage");
  } catch (problem) {
    return;
  }
  if (isNewData("usage", state.usage)) renderTools();
  if (!state.usage.ready) setTimeout(loadUsage, 2000);
}

async function loadInventory() {
  state.inventory = await api("/api/inventory");
  if (isNewData("inventory", state.inventory)) renderTools();
  loadUsage();
}

/* ---------- file view ---------- */

function renderFile(record) {
  element("file-name").textContent = record.label;
  element("file-meta").textContent = `${record.path} - ${record.kind} - modified ${record.modified}`;
  element("file-chips").replaceChildren(chip(record.kind));
  element("file-rendered").innerHTML = record.html;
  document.querySelector('.split[data-for="file"]').classList.toggle("read-only", !record.editable);
  element("file-readonly").hidden = record.editable;
  stopFileEditing();
}

async function openFile(path, backTab) {
  const alreadyOpen = !element("file-view").hidden;
  if (!alreadyOpen) {
    state.fileReturn = backTab;
    showFileSkeleton();
  }
  try {
    state.file = await api(`/api/file?path=${encodeURIComponent(path)}`);
  } catch (problem) {
    hideFileSkeleton();
    if (!alreadyOpen) selectTab(backTab);
    showMessage(problem.message, true);
    return;
  }
  state.fileReturn = backTab;
  hideFileSkeleton();
  renderFile(state.file);
}

function startFileEditing() {
  state.fileEditing = true;
  element("file-text").value = state.file.raw;
  element("file-rendered").hidden = true;
  element("file-editor").hidden = false;
  element("file-text").focus();
}

function stopFileEditing() {
  state.fileEditing = false;
  element("file-rendered").hidden = false;
  element("file-editor").hidden = true;
}

async function saveFile() {
  const body = { path: state.file.path, raw: element("file-text").value, modified_ns: state.file.modified_ns };
  try {
    await post("/api/file", body, "PUT");
  } catch (problem) {
    showMessage(problem.message, true);
    return;
  }
  showMessage("Saved.");
  await openFile(state.file.path, state.fileReturn);
}

/* ---------- theme ---------- */

function storedTheme() {
  try {
    return localStorage.getItem("hub-for-claude-theme") || "auto";
  } catch (problem) {
    return "auto";
  }
}

function storeTheme(mode) {
  try {
    localStorage.setItem("hub-for-claude-theme", mode);
  } catch (problem) {
    return;
  }
}

function applyTheme(mode) {
  if (mode === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", mode);
  element("theme-button").textContent = mode.charAt(0).toUpperCase() + mode.slice(1);
}

function cycleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || "auto";
  const next = THEME_MODES[(THEME_MODES.indexOf(current) + 1) % THEME_MODES.length];
  applyTheme(next);
  storeTheme(next);
}

/* ---------- keyboard ---------- */

function isTyping(event) {
  const tag = event.target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

function moveSelection(step) {
  const visible = visibleNotes();
  if (!visible.length) return;
  const index = visible.findIndex((note) => noteKey(note) === state.selectedKey);
  const next = Math.min(visible.length - 1, Math.max(0, index + step));
  openNote(visible[next]);
  const card = document.querySelector(`[data-key="${CSS.escape(noteKey(visible[next]))}"]`);
  if (card) card.scrollIntoView({ block: "nearest" });
}

function handleEscape() {
  if (state.fileEditing) return stopFileEditing();
  if (!element("file-view").hidden) return selectTab(state.fileReturn);
  if (state.editing) return stopEditing();
  if (document.activeElement === element("search")) return element("search").blur();
  if (state.current) closeNote();
}

function handleEditorKeys(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    saveEdit();
  }
}

function handleFileEditorKeys(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    saveFile();
  }
}

function handleKeys(event) {
  if (event.key === "Escape") return handleEscape();
  if (state.fileEditing) return handleFileEditorKeys(event);
  if (state.editing) return handleEditorKeys(event);
  if (isTyping(event) || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key === "/") {
    event.preventDefault();
    element("search").focus();
  }
  const tabNumber = VIEWS.indexOf(["notes", "projects", "tools", "cleanup", "health", "workflows", "media", "tasks", "remotes"][Number(event.key) - 1]);
  if (tabNumber >= 0) selectTab(VIEWS[tabNumber]);
  if (event.key === "j") moveSelection(1);
  if (event.key === "k") moveSelection(-1);
  if (event.key === "e") openInLastEditor();
  if (event.key === "E") startEditing();
}

/* ---------- start-up ---------- */

function followNoteLink(event) {
  const link = event.target.closest("a.note-link");
  if (!link) return;
  event.preventDefault();
  const { account, slug, filename } = link.dataset;
  openNote({ account, slug, filename });
}

function hashParts() {
  return decodeURIComponent(location.hash.slice(1)).split("/");
}

function viewFromHash() {
  const parts = hashParts();
  if (parts.join("/") === "") return "workflows";
  return parts.length === 1 && VIEWS.includes(parts[0]) && parts[0] !== "file" ? parts[0] : "notes";
}

async function openFromHash() {
  const parts = hashParts();
  if (parts.length !== 3) return selectTab(viewFromHash());
  const [account, slug, filename] = parts;
  if (state.selectedKey !== parts.join("/")) return openNote({ account, slug, filename });
  if (element("shell").dataset.view !== "notes") selectTab("notes");
}

// selectTab writes the hash itself. Only a hash that names another place needs work.
async function followHash() {
  if (hashParts().join("/") === element("shell").dataset.view) return;
  await openFromHash();
}

function wireFilters() {
  wireToolFilters();
  element("search").addEventListener("input", (event) => {
    state.filters.query = event.target.value;
    renderAll();
    renderProjectList();
    renderTools();
  });
  element("sort-order").addEventListener("change", (event) => {
    state.sortOrder = event.target.value;
    renderList();
  });
}

function wireButtons() {
  element("tab-notes").addEventListener("click", () => selectTab("notes"));
  element("tab-health").addEventListener("click", () => selectTab("health"));
  element("fix-index").addEventListener("click", fixDeadIndexLines);
  element("tab-cleanup").addEventListener("click", () => selectTab("cleanup"));
  element("tab-projects").addEventListener("click", () => selectTab("projects"));
  element("tab-tools").addEventListener("click", () => selectTab("tools"));
  element("tab-workflows").addEventListener("click", () => selectTab("workflows"));
  element("tab-tasks").addEventListener("click", () => selectTab("tasks"));
  element("tab-remotes").addEventListener("click", () => selectTab("remotes"));
  element("file-back").addEventListener("click", () => selectTab(state.fileReturn));
  element("file-edit").addEventListener("click", startFileEditing);
  element("file-cancel").addEventListener("click", stopFileEditing);
  element("file-save").addEventListener("click", (event) => whileBusy(event.currentTarget, saveFile));
  element("stale-days").addEventListener("change", guarded(loadCleanup));
  element("reason-filter").addEventListener("change", renderCleanup);
  element("select-all").addEventListener("click", () => selectShown(true));
  element("select-none").addEventListener("click", () => selectShown(false));
  armButton(element("trash-selected"), "Click again to trash", guarded(trashSelected));
  armButton(element("merge-selected"), "Click again: merge into the newer note", guarded(mergeSelected));
  element("edit-button").addEventListener("click", startEditing);
  element("cancel-button").addEventListener("click", stopEditing);
  element("save-button").addEventListener("click", (event) => whileBusy(event.currentTarget, saveEdit));
  element("sync-button").addEventListener("click", (event) => whileBusy(event.currentTarget, guarded(syncNow)));
  element("project-account").addEventListener("change", (event) => {
    state.projectAccount = event.target.value;
    renderProjectList();
  });
  element("theme-button").addEventListener("click", cycleTheme);
  element("rendered").addEventListener("click", followNoteLink);
  armButton(element("share-button"), "Click again to share", shareCurrent);
  armButton(element("delete-button"), "Click again to delete", deleteCurrent);
}

function wireEvents() {
  wireFilters();
  wireButtons();
  document.addEventListener("keydown", handleKeys);
  window.addEventListener("hashchange", () => followHash().catch(reportLoadProblem));
}

// Draws the page frame with placeholders before any data is there.
function prepareScreen() {
  applyTheme(storedTheme());
  restoreLabels();
  showListSkeletons();
  showView(viewFromHash());
  if (hashParts().length === 3) showDetailSkeleton("note");
  document.documentElement.dataset.ready = "yes";
}

async function loadFirstData() {
  await loadNotes();
  splashStep("health");
  const health = loadHealth();
  state.healthReady = health.catch(() => {});
  await Promise.all([openFromHash(), health, loadCleanup()]);
}

async function start() {
  wireEvents();
  prepareScreen();
  try {
    await loadFirstData();
  } catch (problem) {
    reportLoadProblem(problem);
  } finally {
    finishSplash();
  }
}

start();
