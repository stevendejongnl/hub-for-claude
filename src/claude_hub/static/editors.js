"use strict";

// The Edit button has a menu: edit here, or open the note or file in your own editor (vim in a terminal,
// VS Code and so on). Loaded after app.js. The server decides which editors exist and how they start.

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

function lastEditor() {
  return editorChoices.find((choice) => choice.id === storedEditor()) || editorChoices[0];
}

function openTarget(kind) {
  if (kind === "file") return { kind: "file", path: state.file.path };
  const note = state.current;
  return { kind: "note", account: note.account, slug: note.slug, filename: note.filename };
}

async function openExternally(kind, editorId) {
  if (kind === "note" && state.editing) {
    showMessage("Save or cancel the inline edit first.", true);
    return;
  }
  try {
    const done = await post("/api/open-external", { ...openTarget(kind), editor: editorId });
    storeEditor(editorId);
    showMessage(`Opened in ${done.opened_with}. Save there, then come back: this page reloads.`);
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

function closeMenus() {
  for (const split of document.querySelectorAll(".split")) {
    split.querySelector(".split-menu").hidden = true;
    split.querySelector(".split-caret").setAttribute("aria-expanded", "false");
  }
}

function menuItem(label, hint, action) {
  const item = makeElement("li");
  item.setAttribute("role", "none");
  const button = makeElement("button", "", label);
  button.type = "button";
  button.setAttribute("role", "menuitem");
  if (hint) button.appendChild(makeElement("span", "last", hint));
  button.addEventListener("click", () => {
    closeMenus();
    action();
  });
  item.appendChild(button);
  return item;
}

function fillMenu(split) {
  const kind = split.dataset.for;
  const inline = kind === "file" ? startFileEditing : startEditing;
  const last = lastEditor();
  const items = [menuItem("Edit here", "inline", inline)];
  for (const choice of editorChoices) {
    const hint = last && choice.id === last.id ? "last used" : "";
    items.push(menuItem(choice.label, hint, () => openExternally(kind, choice.id)));
  }
  split.querySelector(".split-menu").replaceChildren(...items);
}

function toggleMenu(split) {
  const menu = split.querySelector(".split-menu");
  const opening = menu.hidden;
  closeMenus();
  if (!opening) return;
  fillMenu(split);
  menu.hidden = false;
  split.querySelector(".split-caret").setAttribute("aria-expanded", "true");
  menu.querySelector("button").focus();
}

function openInLastEditor() {
  const kind = element("shell").dataset.view === "file" ? "file" : "note";
  const available = kind === "file" ? state.file && state.file.editable : state.current;
  if (!available) return;
  const choice = lastEditor();
  if (choice) openExternally(kind, choice.id);
  else if (kind === "note") startEditing();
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
  for (const split of document.querySelectorAll(".split")) {
    split.querySelector(".split-caret").hidden = editorChoices.length === 0;
    split.querySelector(".split-caret").addEventListener("click", () => toggleMenu(split));
  }
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".split")) closeMenus();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeMenus();
  }, true);
  window.addEventListener("focus", () => reloadAfterExternalEdit().catch(() => {}));
}

startEditors();
