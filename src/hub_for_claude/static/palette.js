"use strict";

/* Command palette: one fuzzy search over views, actions, notes, projects,
   instruction files and tools. Opens with Ctrl+K. Uses the globals of app.js. */

const palette = { open: false, entries: [], results: [], index: 0, projectFiles: null };
const PALETTE_LIMIT = 40;

function paletteScoreText(token, text, allowFuzzy) {
  const lower = text.toLowerCase();
  const position = lower.indexOf(token);
  if (position >= 0) return paletteSubstringScore(lower, position);
  return allowFuzzy ? paletteSubsequenceScore(token, lower) : 0;
}

function paletteSubstringScore(lower, position) {
  const atWordStart = position === 0 || /[\s\-_/.]/.test(lower[position - 1]);
  return 100 - Math.min(position, 40) + (atWordStart ? 30 : 0) + (position === 0 ? 20 : 0);
}

function paletteSubsequenceScore(token, lower) {
  let best = 0;
  for (let start = lower.indexOf(token[0]); start >= 0; start = lower.indexOf(token[0], start + 1)) {
    best = Math.max(best, paletteSubsequenceFrom(token, lower, start));
  }
  return token.length > 2 || best >= token.length * 4 ? best : 0;
}

function paletteSubsequenceFrom(token, lower, start) {
  let cursor = start;
  let score = 0;
  let previous = -2;
  for (const letter of token) {
    const found = lower.indexOf(letter, cursor);
    if (found < 0 || found - start > token.length * 3) return 0;
    score += found === previous + 1 ? 6 : 2;
    if (found === 0 || /[\s\-_/.]/.test(lower[found - 1])) score += 4;
    previous = found;
    cursor = found + 1;
  }
  return score;
}

function paletteScoreEntry(entry, tokens) {
  let total = 0;
  for (const token of tokens) {
    const inTitle = paletteScoreText(token, entry.title, true) * 3;
    const inRest = paletteScoreText(token, entry.haystack, false);
    const best = Math.max(inTitle, inRest);
    if (!best) return 0;
    total += best;
  }
  return total;
}

function paletteSearch(query) {
  const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!tokens.length) return palette.entries.slice(0, PALETTE_LIMIT);
  const scored = palette.entries.map((entry) => ({ entry, score: paletteScoreEntry(entry, tokens) }));
  return scored
    .filter((item) => item.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, PALETTE_LIMIT)
    .map((item) => item.entry);
}

/* ---------- entries ---------- */

function paletteEntry(kind, title, detail, run) {
  return { kind, title, detail: detail || "", haystack: `${kind} ${title} ${detail || ""}`, run };
}

function paletteViewEntries() {
  const views = [["notes", "Notes"], ["projects", "Projects"], ["tools", "Tools"], ["cleanup", "Cleanup"], ["health", "Health"], ["workflows", "Sessions"], ["media", "Media"]];
  return views.map(([name, label]) => paletteEntry("View", `Go to ${label}`, "", () => selectTab(name)));
}

function paletteActionEntries() {
  return [
    paletteEntry("Action", "Sync now", "link shared notes into every account", () => whileBusy(element("sync-button"), guarded(syncNow))),
    paletteEntry("Action", "Switch theme", "auto, light or dark", () => cycleTheme()),
    paletteEntry("Action", "Cleanup: show stale notes", "review notes that may be stale", () => selectTab("cleanup")),
    paletteEntry("Action", "Health: show problems", "dangling links, duplicates, work terms", () => selectTab("health")),
  ];
}

function paletteNoteEntries() {
  return state.notes.map((note) => {
    const detail = `${note.description || ""} ${note.account} ${note.project_title} ${note.type || ""}`.trim();
    return paletteEntry("Note", note.name || note.filename, detail, () => openNote(note));
  });
}

async function paletteOpenProject(project) {
  selectTab("projects");
  if (!state.projects.length) await loadProjects();
  await openProject(project);
}

function paletteProjectEntries() {
  return state.projects.map((project) => {
    const detail = `${project.subtitle} - ${project.note_count} notes, ${project.file_count} files`;
    return paletteEntry("Project", project.name, detail, () => paletteOpenProject(project));
  });
}

function paletteProjectFileEntries() {
  const files = palette.projectFiles || [];
  return files.map(({ project, record }) =>
    paletteEntry("File", record.label, `${project.name} ${record.kind}`, () => openFile(record.path, "projects")),
  );
}

function paletteToolFile(kind, record) {
  const title = record.name || record.label;
  return paletteEntry(kind, title, record.description || record.label, () => openFile(record.path, "tools"));
}

function paletteToolSimple(kind, category, title, detail) {
  return paletteEntry(kind, title, detail, () => {
    state.toolCategory = category;
    selectTab("tools");
  });
}

function paletteToolEntries() {
  const inventory = state.inventory;
  if (!inventory) return [];
  return [
    ...inventory.skills.map((record) => paletteToolFile("Skill", record)),
    ...inventory.commands.map((record) => paletteToolFile("Command", record)),
    ...inventory.agents.map((record) => paletteToolFile("Agent", record)),
    ...inventory.plugins.map((record) => paletteToolSimple("Plugin", "plugins", record.name, record.description)),
    ...inventory.mcp_servers.map((record) => paletteToolSimple("MCP", "mcp_servers", record.name, record.transport)),
    ...inventory.hooks.map((record) => paletteToolSimple("Hook", "hooks", record.name, record.matcher)),
  ];
}

function paletteBuildEntries() {
  palette.entries = [
    ...paletteViewEntries(),
    ...paletteActionEntries(),
    ...paletteNoteEntries(),
    ...paletteProjectEntries(),
    ...paletteProjectFileEntries(),
    ...paletteToolEntries(),
  ];
}

async function paletteLoadSources() {
  if (!state.projects.length) state.projects = await api("/api/projects");
  if (!state.inventory) state.inventory = await api("/api/inventory");
  if (!palette.projectFiles) await paletteLoadProjectFiles();
}

async function paletteLoadProjectFiles() {
  const details = await Promise.all(
    state.projects.map((project) =>
      api(`/api/project?slug=${encodeURIComponent(project.slugs[0])}`).then((detail) => ({ project, detail })),
    ),
  );
  palette.projectFiles = details.flatMap(({ project, detail }) => detail.files.map((record) => ({ project, record })));
}

/* ---------- rendering ---------- */

function paletteRow(entry, position) {
  const row = makeElement("li", "palette-row");
  row.setAttribute("role", "option");
  row.dataset.position = String(position);
  row.setAttribute("aria-selected", String(position === palette.index));
  row.append(makeElement("span", "palette-kind", entry.kind));
  const text = makeElement("span", "palette-text");
  text.append(makeElement("span", "palette-title", entry.title));
  if (entry.detail) text.append(makeElement("span", "palette-detail", entry.detail));
  row.append(text);
  row.addEventListener("click", () => paletteRun(entry));
  return row;
}

function paletteRender() {
  const list = element("palette-list");
  list.replaceChildren(...palette.results.map(paletteRow));
  element("palette-empty").hidden = palette.results.length > 0;
  const active = list.querySelector('[aria-selected="true"]');
  if (active) active.scrollIntoView({ block: "nearest" });
}

function paletteRefresh() {
  palette.results = paletteSearch(element("palette-input").value);
  palette.index = Math.min(palette.index, Math.max(0, palette.results.length - 1));
  paletteRender();
}

/* ---------- open, close, keys ---------- */

function paletteRun(entry) {
  paletteClose();
  Promise.resolve(entry.run()).catch((problem) => showMessage(problem.message, true));
}

function paletteMove(step) {
  if (!palette.results.length) return;
  palette.index = (palette.index + step + palette.results.length) % palette.results.length;
  paletteRender();
}

function paletteKeys(event) {
  if (event.key === "ArrowDown" || (event.ctrlKey && event.key === "n")) paletteMove(1);
  else if (event.key === "ArrowUp" || (event.ctrlKey && event.key === "p")) paletteMove(-1);
  else if (event.key === "Enter" && palette.results[palette.index]) paletteRun(palette.results[palette.index]);
  else if (event.key === "Escape") paletteClose();
  else return;
  event.preventDefault();
  event.stopPropagation();
}

function paletteOpen() {
  palette.open = true;
  palette.index = 0;
  element("palette").hidden = false;
  element("palette-input").value = "";
  element("palette-input").focus();
  paletteBuildEntries();
  paletteRefresh();
  paletteLoadSources()
    .then(() => {
      paletteBuildEntries();
      if (palette.open) paletteRefresh();
    })
    .catch((problem) => showMessage(problem.message, true));
}

function paletteClose() {
  palette.open = false;
  element("palette").hidden = true;
}

function paletteGlobalKeys(event) {
  const isToggle = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k";
  if (isToggle) {
    event.preventDefault();
    event.stopPropagation();
    return palette.open ? paletteClose() : paletteOpen();
  }
  if (palette.open) paletteKeys(event);
}

function paletteStart() {
  document.addEventListener("keydown", paletteGlobalKeys, true);
  element("palette-input").addEventListener("input", () => {
    palette.index = 0;
    paletteRefresh();
  });
  element("palette-backdrop").addEventListener("click", paletteClose);
  element("palette-button").addEventListener("click", paletteOpen);
}

paletteStart();
