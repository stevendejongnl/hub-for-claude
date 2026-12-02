"use strict";

// Open the current note or instruction file in the user's own editor (vim in a terminal, VS Code and so on).
// Loaded after app.js. The server decides which editors exist and how they start.

const EDITOR_KEY = "claude-hub-editor";
let editorChoices = [];

function storedEditor() {
  try {
    return localStorage.getItem(EDITOR_KEY) || "";
  } catch (problem) {
    return "";
  }
}

function storeEditor(id) {
  try {
    localStorage.setItem(EDITOR_KEY, id);
  } catch (problem) {
    /* the choice is only a convenience */
  }
}

function fillEditorSelects() {
  const wanted = storedEditor();
  for (const holder of document.querySelectorAll(".open-with")) {
    const select = holder.querySelector("select");
    select.replaceChildren(...editorChoices.map((choice) => new Option(choice.label, choice.id)));
    if (editorChoices.some((choice) => choice.id === wanted)) select.value = wanted;
    holder.hidden = editorChoices.length === 0;
    select.addEventListener("change", () => storeEditor(select.value));
  }
}

function openTarget(kind) {
  if (kind === "file") return { kind: "file", path: state.file.path };
  const note = state.current;
  return { kind: "note", account: note.account, slug: note.slug, filename: note.filename };
}

async function openExternally(holder) {
  const kind = holder.dataset.for;
  if (kind === "note" && state.editing) {
    showMessage("Save or cancel the inline edit first.", true);
    return;
  }
  try {
    const editor = holder.querySelector("select").value;
    const done = await post("/api/open-external", { ...openTarget(kind), editor });
    showMessage(`Opened in ${done.opened_with}. Save there, then come back: this page reloads.`);
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

function openInLastEditor() {
  const view = element("shell").dataset.view;
  const kind = view === "file" ? "file" : "note";
  const available = kind === "file" ? state.file && state.file.editable : state.current;
  if (!available) return;
  if (editorChoices.length === 0) {
    if (kind === "note") startEditing();
    return;
  }
  openExternally(document.querySelector(`.open-with[data-for="${kind}"]`));
}

async function reloadAfterExternalEdit() {
  if (document.hidden) return;
  if (state.current && !state.editing && element("shell").dataset.view === "notes") {
    const before = state.current.modified_ns;
    const query = new URLSearchParams({ account: state.current.account, slug: state.current.slug, filename: state.current.filename });
    const fresh = await api(`/api/note?${query}`).catch(() => null);
    if (fresh && fresh.modified_ns !== before) {
      await loadNotes();
      await openNote(fresh);
    }
  }
  if (state.file && !state.fileEditing && element("shell").dataset.view === "file") {
    const fresh = await api(`/api/file?path=${encodeURIComponent(state.file.path)}`).catch(() => null);
    if (fresh && fresh.modified_ns !== state.file.modified_ns) await openFile(state.file.path, state.fileReturn);
  }
}

async function startEditors() {
  editorChoices = await api("/api/editors").catch(() => []);
  fillEditorSelects();
  for (const holder of document.querySelectorAll(".open-with")) {
    holder.querySelector("button").addEventListener("click", () => openExternally(holder));
  }
  window.addEventListener("focus", () => reloadAfterExternalEdit().catch(() => {}));
}

startEditors();
