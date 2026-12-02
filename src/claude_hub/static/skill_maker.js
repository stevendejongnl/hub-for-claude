"use strict";

// Turns one or more notes into a skill. Loaded after app.js, which provides state, element, api, post and helpers.

const skillDraft = { notes: [] };

function addPickBox(card, note) {
  const box = makeElement("input", "pick-box");
  box.type = "checkbox";
  box.tabIndex = -1;
  box.checked = state.picked.has(noteKey(note));
  box.setAttribute("aria-label", `Pick ${note.name}`);
  card.classList.toggle("picked", box.checked);
  card.prepend(box);
}

function pickedNotes() {
  return state.notes.filter((note) => state.picked.has(noteKey(note)));
}

function updatePickBar() {
  const count = state.picked.size;
  element("pick-bar").hidden = !state.picking;
  element("pick-count").textContent = count ? `${count} picked` : "Click notes to pick them.";
  element("pick-make").disabled = count === 0;
  element("pick-button").textContent = state.picking ? "Done" : "Select";
}

function togglePicked(note) {
  const key = noteKey(note);
  if (state.picked.has(key)) state.picked.delete(key);
  else state.picked.add(key);
  renderList();
  updatePickBar();
}

function setPicking(on) {
  state.picking = on;
  if (!on) state.picked.clear();
  renderList();
  updatePickBar();
}

function reference(note) {
  return { account: note.account, slug: note.slug, filename: note.filename };
}

function defaultAccount(notes) {
  const own = notes.map((note) => note.account).find((account) => state.accounts.includes(account));
  return own || state.accounts[0];
}

function showSkillProblem(text) {
  element("skill-problem").hidden = !text;
  element("skill-problem").textContent = text || "";
}

function showSkillWarning(preview) {
  const lines = [];
  if (preview.shared_with.length) {
    lines.push(`This skills folder is shared with ${preview.shared_with.join(", ")}. The skill will be visible there too.`);
  }
  if (preview.term_hits.length) {
    lines.push(`The text matches your work terms: ${preview.term_hits.join(", ")}.`);
  }
  if (lines.length) lines.push("A skill is a copy. Later edits to the notes do not update it.");
  element("skill-warning").hidden = lines.length === 0;
  element("skill-warning").textContent = lines.join(" ");
}

async function rebuildSkillText() {
  const body = {
    account: element("skill-account").value,
    name: element("skill-name").value.trim(),
    description: element("skill-description").value,
    notes: skillDraft.notes.map(reference),
  };
  try {
    const preview = await post("/api/skill/preview", body);
    element("skill-text").value = preview.text;
    element("skill-path").textContent = preview.exists ? `Already exists, will not overwrite: ${preview.path}` : `Will be written to ${preview.path}`;
    element("skill-prompt").value = preview.prompt;
    showSkillProblem("");
    showSkillWarning(preview);
  } catch (problem) {
    showSkillProblem(problem.message);
  }
}

function openSkillDialog(notes) {
  skillDraft.notes = notes;
  const names = notes.map((note) => note.name).join(", ");
  element("skill-sources").textContent = `From ${notes.length} ${notes.length === 1 ? "note" : "notes"}: ${names}`;
  element("skill-name").value = skillNameFrom(notes[0].name);
  element("skill-description").value = joinedDescriptions(notes);
  const select = element("skill-account");
  select.replaceChildren(...state.accounts.map((account) => new Option(account, account)));
  select.value = defaultAccount(notes);
  element("skill-text").value = "";
  element("skill-prompt").value = "";
  element("skill-path").textContent = "";
  showSkillProblem("");
  showSkillWarning({ shared_with: [], term_hits: [] });
  element("skill-dialog").hidden = false;
  element("skill-name").focus();
  rebuildSkillText();
}

async function copyPrompt() {
  const text = element("skill-prompt").value;
  try {
    await navigator.clipboard.writeText(text);
    showMessage("Prompt copied.");
  } catch (problem) {
    element("skill-prompt").select();
    showMessage("Copy failed. The prompt is selected: press Ctrl+C.", true);
  }
}

function closeSkillDialog() {
  element("skill-dialog").hidden = true;
}

function joinedDescriptions(notes) {
  const seen = notes.map((note) => (note.description || "").trim()).filter(Boolean);
  return [...new Set(seen)].join("; ");
}

function skillNameFrom(text) {
  return text.toLowerCase().match(/[a-z0-9]+/g)?.join("-").slice(0, 64) || "";
}

async function createSkill() {
  try {
    const body = {
      account: element("skill-account").value,
      name: element("skill-name").value.trim(),
      text: element("skill-text").value,
    };
    const created = await post("/api/skill", body);
    closeSkillDialog();
    setPicking(false);
    showMessage(`Created skill ${body.name}.`);
    if (typeof loadInventory === "function") await loadInventory();
    return created;
  } catch (problem) {
    showSkillProblem(problem.message);
  }
}

function handleSkillDialogKeys(event) {
  if (element("skill-dialog").hidden) return;
  if (event.key === "Escape") {
    event.stopPropagation();
    closeSkillDialog();
  }
}

function wireSkillMaker() {
  element("pick-button").addEventListener("click", () => setPicking(!state.picking));
  element("pick-cancel").addEventListener("click", () => setPicking(false));
  element("pick-make").addEventListener("click", () => openSkillDialog(pickedNotes()));
  element("skill-button").addEventListener("click", () => state.current && openSkillDialog([state.current]));
  element("skill-cancel").addEventListener("click", closeSkillDialog);
  element("skill-backdrop").addEventListener("click", closeSkillDialog);
  element("skill-create").addEventListener("click", createSkill);
  element("skill-copy").addEventListener("click", copyPrompt);
  for (const id of ["skill-name", "skill-description", "skill-account"]) {
    element(id).addEventListener("change", rebuildSkillText);
  }
  document.addEventListener("keydown", handleSkillDialogKeys, true);
}

wireSkillMaker();
