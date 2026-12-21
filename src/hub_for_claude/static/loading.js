"use strict";

// Splash screen, skeletons and busy buttons. Loaded before app.js, and used only after app.js has run.
// One rule: placeholders have the shape of the real content, and content only fades in. Nothing moves.

const SPLASH_STEPS = { accounts: "Finding accounts", notes: "Reading notes", health: "Checking health", ready: "Ready" };
const SPLASH_MINIMUM_MS = 900;
const SPLASH_FADE_MS = 280;
const SHAPE_KEY = "hub-for-claude-shape";
const REMEMBERED_LABELS = ["version-label", "health-count", "cleanup-count"];
const SKELETON_WIDTHS = ["wide", "middle", "narrow", "wide", "narrow", "middle"];

function readShape() {
  try {
    return JSON.parse(localStorage.getItem(SHAPE_KEY)) || {};
  } catch (problem) {
    return {};
  }
}

function remember(name, value) {
  try {
    localStorage.setItem(SHAPE_KEY, JSON.stringify({ ...readShape(), [name]: value }));
  } catch (problem) {
    /* the memory only makes the placeholders more exact */
  }
}

function rememberedRows(name, fallback) {
  const rows = readShape()[name];
  return Number.isInteger(rows) ? Math.min(rows, 14) : fallback;
}

// The version and the tab badges arrive late. Their last values hold their place until then.
function rememberLabel(id) {
  const label = document.getElementById(id);
  remember(id, label.hidden ? "" : label.textContent);
}

function restoreLabels() {
  for (const id of REMEMBERED_LABELS) {
    const text = readShape()[id];
    const label = document.getElementById(id);
    if (!text) continue;
    label.textContent = text;
    label.hidden = false;
  }
}

/* ---------- splash ---------- */

function splashStep(name) {
  const splash = document.getElementById("splash");
  if (!splash) return;
  splash.dataset.step = name;
  document.getElementById("splash-step").textContent = SPLASH_STEPS[name];
}

function removeSplash() {
  const splash = document.getElementById("splash");
  if (!splash) return;
  splash.classList.add("leaving");
  setTimeout(() => splash.remove(), SPLASH_FADE_MS);
}

function finishSplash() {
  try {
    sessionStorage.setItem("hub-for-claude-started", "yes");
  } catch (problem) {
    /* without storage every load shows the splash screen */
  }
  if (document.documentElement.dataset.splash === "skip") return removeSplash();
  splashStep("ready");
  return setTimeout(removeSplash, Math.max(0, SPLASH_MINIMUM_MS - performance.now()));
}

/* ---------- skeletons ---------- */

function bar(width) {
  return makeElement("span", `skeleton-bar ${width}`, " ");
}

function line(tag, className, width) {
  const box = makeElement(tag, className);
  box.appendChild(bar(width));
  return box;
}

function placed(node, position) {
  node.classList.add("skeleton");
  node.setAttribute("aria-hidden", "true");
  node.style.setProperty("--position", String(position));
  return node;
}

function sideSkeleton(position) {
  return placed(line("li", "skeleton-side", SKELETON_WIDTHS[position % SKELETON_WIDTHS.length]), position);
}

function cardSkeleton(position) {
  const item = makeElement("li");
  const card = makeElement("div", "note-card skeleton-card");
  const foot = makeElement("div", "card-foot");
  foot.append(makeElement("span", "chip skeleton-chip", "personal"), makeElement("span", "chip skeleton-chip", "feedback"));
  card.append(line("div", "card-title", SKELETON_WIDTHS[position % 3]), line("div", "card-description", "wide"), foot);
  item.appendChild(card);
  return placed(item, position);
}

function rowSkeleton(position) {
  const item = makeElement("li", "row skeleton-card");
  item.append(line("div", "row-title", "narrow"), line("div", "row-detail", "wide"), line("div", "row-detail", "middle"));
  return placed(item, position);
}

function statSkeleton(position) {
  const cell = makeElement("div", "stat");
  cell.append(line("dt", "", "middle"), line("dd", "", "narrow"));
  return placed(cell, position);
}

function tabSkeleton(position) {
  return placed(makeElement("button", "ghost skeleton-chip", `${TOOL_CATEGORIES[position][1]} 0`), position);
}

function tileSkeleton(position) {
  const tile = makeElement("div", "media-card skeleton-card");
  tile.append(makeElement("span", "media-thumb"), line("span", "media-name", "wide"), line("span", "media-project", "narrow"));
  return placed(tile, position);
}

// The gallery of the Media view and of the Files tab: a day title and a grid of tiles.
function gallerySkeleton() {
  const section = makeElement("section", "media-day");
  section.appendChild(placed(line("h3", "media-day-title", "narrow"), 0));
  const grid = makeElement("div", "media-grid");
  grid.append(...Array.from({ length: 10 }, (unused, position) => tileSkeleton(position)));
  section.appendChild(grid);
  return section;
}

function sessionCardSkeleton(position) {
  const card = makeElement("div", "c-card skeleton-card");
  card.append(line("span", "c-title", "wide"), line("span", "c-sub", "narrow"), line("span", "c-sub", "middle"));
  return placed(card, position);
}

function taskSkeleton(position) {
  const card = makeElement("div", "task-card skeleton-card");
  card.append(line("div", "task-title", SKELETON_WIDTHS[position % 3]), line("div", "task-meta", "wide"));
  return placed(card, position);
}

function fillSkeleton(id, count, build) {
  document.getElementById(id).replaceChildren(...Array.from({ length: count }, (unused, position) => build(position)));
}

function showListSkeletons() {
  for (const [id, fallback] of [["scope-list", 4], ["type-list", 5], ["age-list", 4], ["project-list", 6]]) {
    fillSkeleton(id, rememberedRows(id, fallback), sideSkeleton);
  }
  fillSkeleton("notes-list", rememberedRows("notes-list", 7), cardSkeleton);
  fillSkeleton("stats", 4, statSkeleton);
  fillSkeleton("project-cards", rememberedRows("project-cards", 7), cardSkeleton);
  fillSkeleton("tool-tabs", TOOL_CATEGORIES.length, tabSkeleton);
  document.getElementById("tool-tabs").classList.add("tool-tabs");
  fillSkeleton("tool-list", 6, rowSkeleton);
  fillSkeleton("health-list", rememberedRows("health-list", 4), rowSkeleton);
  fillSkeleton("cleanup-list", rememberedRows("cleanup-list", 4), rowSkeleton);
}

function fadeIn(node) {
  node.classList.remove("reveal");
  void node.offsetWidth;
  node.classList.add("reveal");
}

// Puts real content in a list. It fades in only when it replaces a skeleton, so a later redraw does not blink.
function fillContent(id, nodes) {
  const box = document.getElementById(id);
  const replacesSkeleton = box.querySelector(".skeleton") !== null;
  box.replaceChildren(...nodes);
  remember(id, nodes.length);
  if (replacesSkeleton) fadeIn(box);
}

// For a load that failed: remove the placeholders, so that they do not wait forever.
function clearSkeletons() {
  for (const node of document.querySelectorAll(".skeleton:not(.skeleton-detail)")) node.remove();
  for (const node of document.querySelectorAll(".skeleton-detail")) node.hidden = true;
}

// kind is "note" or "project". The placeholder shows only while no other detail is on screen.
function showDetailSkeleton(kind) {
  const detail = document.getElementById(kind === "note" ? "detail" : "project-detail");
  if (!detail.hidden) return;
  document.getElementById(kind === "note" ? "empty" : "project-empty").hidden = true;
  document.getElementById(`${kind}-skeleton`).hidden = false;
}

function hideDetailSkeleton(kind) {
  const skeleton = document.getElementById(`${kind}-skeleton`);
  if (skeleton.hidden) return;
  skeleton.hidden = true;
  fadeIn(document.getElementById(kind === "note" ? "detail" : "project-detail"));
}

// The file view opens at once. Bars stand in for the text until the file arrives.
function showFileSkeleton() {
  element("file-name").replaceChildren(line("span", "", "middle"));
  element("file-meta").replaceChildren(line("span", "", "wide"));
  element("file-chips").replaceChildren();
  element("file-readonly").hidden = true;
  const bars = SKELETON_WIDTHS.map((width) => line("p", "", width));
  element("file-rendered").replaceChildren(...bars);
  element("file-rendered").classList.add("skeleton");
  selectTab("file");
}

function hideFileSkeleton() {
  element("file-rendered").classList.remove("skeleton");
}

/* ---------- busy buttons ---------- */

// A spinner covers the label. The button keeps its width, so its neighbours stay where they are.
async function whileBusy(button, action) {
  button.classList.add("busy");
  button.setAttribute("aria-busy", "true");
  try {
    return await action();
  } finally {
    button.classList.remove("busy");
    button.removeAttribute("aria-busy");
  }
}
