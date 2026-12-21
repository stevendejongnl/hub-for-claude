"use strict";

// Keeps the page up to date: it asks the server for a fingerprint of the files and redraws what changed.
// Loaded after app.js. The requests also stop the server from going idle while a window is open.

const POLL_SECONDS = 3;
let knownRevision = null;
let checking = false;

function viewName() {
  return element("shell").dataset.view;
}

// A redraw would reset a button that waits for its second click.
function isWaitingForClick() {
  return document.querySelector("button.armed") !== null;
}

function keepScroll(selector, draw) {
  const pane = document.querySelector(selector);
  const top = pane.scrollTop;
  draw();
  pane.scrollTop = top;
}

function forgetOpenNote() {
  const view = viewName();
  closeNote();
  if (view !== "notes") history.replaceState(null, "", `#${view}`);
  showMessage("The open note is no longer on disk.");
}

async function refreshOpenNote() {
  if (!state.current || state.editing) return;
  if (!state.notes.some((note) => noteKey(note) === state.selectedKey)) return forgetOpenNote();
  const { account, slug, filename } = state.current;
  const fresh = await api(`/api/note?${new URLSearchParams({ account, slug, filename })}`);
  if (state.editing || noteKey(fresh) !== state.selectedKey) return;
  if (fresh.modified_ns === state.current.modified_ns) return;
  state.current = fresh;
  keepScroll("#notes-view .detail-pane", () => renderDetail(fresh));
}

async function refreshOpenProject() {
  if (!state.project) return;
  const fresh = await api(`/api/project?slug=${encodeURIComponent(state.project.slugs[0])}`);
  if (JSON.stringify(fresh) === JSON.stringify(state.project)) return;
  state.project = fresh;
  keepScroll("#projects-view .detail-pane", () => renderProject(fresh));
}

// Instruction files of projects are not part of the fingerprint, so the open file is compared on its own.
async function refreshOpenFile() {
  if (!state.file || state.fileEditing || viewName() !== "file") return;
  const fresh = await api(`/api/file?path=${encodeURIComponent(state.file.path)}`);
  if (state.fileEditing || fresh.path !== state.file.path || fresh.modified_ns === state.file.modified_ns) return;
  state.file = fresh;
  keepScroll('.split[data-for="file"]', () => renderFile(fresh));
}

async function refreshCurrentView() {
  if (viewName() === "tools") await loadInventory();
  if (viewName() === "media") await loadMedia();
  if (viewName() === "workflows" && sessionTabState.name === "files") await refreshSessionFiles();
  if (viewName() !== "projects") return;
  await loadProjects();
  await refreshOpenProject();
}

async function refreshPage() {
  await loadNotes();
  await loadHealth();
  await loadCleanup();
  await refreshCurrentView();
  await refreshOpenNote();
}

async function applyChanges() {
  const { revision } = await api("/api/revision");
  if (knownRevision === null) knownRevision = revision;
  if (document.hidden || isWaitingForClick()) return;
  if (revision !== knownRevision) await refreshPage();
  knownRevision = revision;
  await refreshOpenFile();
}

async function checkForChanges() {
  if (checking) return;
  checking = true;
  try {
    await applyChanges();
  } catch (problem) {
    console.warn("Hub for Claude could not refresh:", problem.message);
  } finally {
    checking = false;
  }
}

async function pollForChanges() {
  await checkForChanges();
  setTimeout(pollForChanges, POLL_SECONDS * 1000);
}

function startAutoRefresh() {
  window.addEventListener("focus", checkForChanges);
  document.addEventListener("visibilitychange", checkForChanges);
  pollForChanges();
}

startAutoRefresh();
