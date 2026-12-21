"use strict";

// The Files tab of the Sessions page: the files that belong to the selected sessions.
// It reuses the Media index: pasted images, screenshots, created and downloaded files.

const sessionFilesState = { items: [] };

function sessionFilesOfSelection() {
  const keys = new Set(selectedSessions().map((session) => sessionKey(session)));
  return mediaState.items.filter((item) => item.session && keys.has(`${item.account}/${item.session}`));
}

function sessionFilesText(count) {
  if (!selectedSessions().length) return "Select a session to see its files.";
  if (!mediaState.loaded) return "";
  if (!count) return "No pasted, screenshot, created or downloaded files in the selected sessions.";
  return "";
}

function renderSessionFilesTab() {
  const count = sessionFilesState.items.length;
  const label = mediaState.loaded && count ? `Files (${count})` : "Files";
  element("wf-tab-files").textContent = label;
}

function renderSessionFiles() {
  sessionFilesState.items = sessionFilesOfSelection();
  mediaState.shown = sessionFilesState.items;
  const text = sessionFilesText(sessionFilesState.items.length);
  element("wf-files-empty").hidden = text === "";
  element("wf-files-empty").textContent = text;
  const sections = [...mediaDayGroups(sessionFilesState.items)].map(([key, group]) => mediaDaySection(key, group));
  const waiting = !mediaState.loaded && selectedSessions().length > 0;
  fillContent("wf-files-list", waiting ? [gallerySkeleton()] : sections);
  renderSessionFilesTab();
}

async function refreshSessionFiles() {
  try {
    await loadMedia();
  } catch (problem) {
    element("wf-files-empty").hidden = false;
    element("wf-files-empty").textContent = "The files could not be loaded.";
    return;
  }
  renderSessionFiles();
}

function startSessionFiles() {
  element("wf-files-list").addEventListener("click", () => {
    mediaState.shown = sessionFilesState.items;
  }, true);
}

startSessionFiles();
