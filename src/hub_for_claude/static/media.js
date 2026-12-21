"use strict";

// Media: the files and images that were shared with Claude, or that Claude made or downloaded.
// The server builds the index (GET /api/media). Filtering is done here. Loaded after app.js and workflows.js.

const MEDIA_ORIGINS = [
  ["all", "All"],
  ["shared", "Shared"],
  ["pasted", "Pasted"],
  ["screenshot", "Screenshots"],
  ["created", "Created"],
  ["downloaded", "Downloaded"],
];
const MEDIA_KINDS = [
  ["all", "All kinds"],
  ["image", "Images"],
  ["pdf", "PDFs"],
  ["text", "Text"],
  ["other", "Other"],
];
const MEDIA_ORIGIN_WORDS = { shared: "Shared", pasted: "Pasted", screenshot: "Screenshot", created: "Created", downloaded: "Downloaded" };
const MEDIA_TEXT_LIMIT = 200000;
const MEDIA_THUMB_LIMIT = 4 * 1024 * 1024;

const mediaState = { items: [], accounts: [], omitted: 0, loaded: false, failed: false, origin: "all", kind: "all", account: "", shown: [], current: null, openerId: "" };

function mediaFileUrl(item, download) {
  const base = `/api/media/file?id=${encodeURIComponent(item.id)}`;
  return download ? `${base}&download=1` : base;
}

function mediaFormatSize(bytes) {
  if (bytes === null || bytes === undefined) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function mediaAgo(milliseconds) {
  if (!milliseconds) return "";
  return formatAgo(Date.now() - milliseconds);
}

function mediaDayKey(milliseconds) {
  if (!milliseconds) return "unknown";
  const day = new Date(milliseconds);
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
}

function mediaDayLabel(key) {
  if (key === "unknown") return "Unknown date";
  const today = mediaDayKey(Date.now());
  if (key === today) return "Today";
  if (key === mediaDayKey(Date.now() - 86400000)) return "Yesterday";
  return key;
}

function mediaExtension(item) {
  const match = /\.([A-Za-z0-9]{1,5})$/.exec(item.name);
  return match ? match[1].toUpperCase() : item.kind.toUpperCase();
}

/* ---------- filtering ---------- */

function mediaMatchesSearch(item, query) {
  if (!query) return true;
  return `${item.name} ${item.project}`.toLowerCase().includes(query);
}

function mediaMatchesKind(item) {
  if (mediaState.kind === "all") return true;
  if (mediaState.kind === "other") return !["image", "pdf", "text"].includes(item.kind);
  return item.kind === mediaState.kind;
}

function mediaMatchesAccount(item) {
  return !mediaState.account || item.account === mediaState.account;
}

/* Everything except the origin, so that the origin chips can show their counts. */
function mediaBaseItems() {
  const query = element("search").value.trim().toLowerCase();
  return mediaState.items.filter((item) => mediaMatchesKind(item) && mediaMatchesAccount(item) && mediaMatchesSearch(item, query));
}

function mediaVisibleItems() {
  const base = mediaBaseItems();
  if (mediaState.origin === "all") return base;
  return base.filter((item) => item.origin === mediaState.origin);
}

/* ---------- toolbar ---------- */

function mediaCount(base, origin) {
  return origin === "all" ? base.length : base.filter((item) => item.origin === origin).length;
}

function mediaOriginButton(origin) {
  const button = makeElement("button");
  button.type = "button";
  button.setAttribute("role", "tab");
  button.dataset.origin = origin;
  button.addEventListener("click", () => chooseMediaOrigin(origin));
  return button;
}

/* The buttons are made once and updated in place, so keyboard focus stays on the chip that was used. */
function renderMediaOrigins() {
  const base = mediaBaseItems();
  const row = element("media-origins");
  if (row.children.length !== MEDIA_ORIGINS.length) row.replaceChildren(...MEDIA_ORIGINS.map(([origin]) => mediaOriginButton(origin)));
  MEDIA_ORIGINS.forEach(([origin, label], index) => {
    const button = row.children[index];
    button.textContent = `${label} ${mediaCount(base, origin)}`;
    button.setAttribute("aria-selected", String(mediaState.origin === origin));
  });
}

function renderMediaKinds() {
  const select = element("media-kind");
  if (select.options.length) return;
  for (const [value, label] of MEDIA_KINDS) select.add(new Option(label, value));
}

function renderMediaAccounts() {
  const select = element("media-account");
  select.hidden = mediaState.accounts.length < 2;
  const names = ["", ...mediaState.accounts];
  if (select.options.length === names.length && names.every((name, index) => select.options[index].value === name)) return;
  select.replaceChildren(...names.map((name) => new Option(name || "All accounts", name)));
  select.value = mediaState.account;
}

function chooseMediaOrigin(origin) {
  mediaState.origin = origin;
  renderMedia();
}

/* ---------- gallery ---------- */

function mediaTile(item) {
  const tile = makeElement("span", "media-tile");
  tile.dataset.kind = item.kind;
  tile.appendChild(makeElement("span", "media-tile-sheet"));
  tile.appendChild(makeElement("span", "media-tile-label", mediaExtension(item)));
  return tile;
}

function mediaThumbnail(item) {
  const frame = makeElement("span", "media-thumb");
  if (item.kind !== "image" || item.size > MEDIA_THUMB_LIMIT) {
    frame.appendChild(mediaTile(item));
    return frame;
  }
  const image = makeElement("img");
  image.loading = "lazy";
  image.alt = "";
  image.src = mediaFileUrl(item);
  image.addEventListener("error", () => frame.replaceChildren(mediaTile(item)));
  frame.appendChild(image);
  return frame;
}

function mediaCardFacts(item) {
  const facts = makeElement("span", "media-facts");
  facts.appendChild(chip(MEDIA_ORIGIN_WORDS[item.origin] || item.origin, `media-origin media-origin-${item.origin}`));
  const when = [mediaAgo(item.at), mediaFormatSize(item.size)].filter(Boolean).join(" / ");
  if (when) facts.appendChild(makeElement("span", "muted small", when));
  return facts;
}

function mediaCard(item) {
  const card = makeElement("button", "media-card");
  card.type = "button";
  card.dataset.id = item.id;
  card.setAttribute("aria-label", `Open ${item.name}, ${MEDIA_ORIGIN_WORDS[item.origin] || item.origin}`);
  card.appendChild(mediaThumbnail(item));
  const name = makeElement("span", "media-name", item.name);
  name.title = item.path || item.name;
  card.appendChild(name);
  card.appendChild(makeElement("span", "media-project muted small", item.project || item.account));
  card.appendChild(mediaCardFacts(item));
  card.addEventListener("click", () => openMediaPreview(item, card));
  return card;
}

function mediaDayGroups(items) {
  const groups = new Map();
  for (const item of items) {
    const key = mediaDayKey(item.at);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return groups;
}

function mediaDaySection(key, items) {
  const section = makeElement("section", "media-day");
  section.appendChild(makeElement("h3", "media-day-title", `${mediaDayLabel(key)} (${items.length})`));
  const grid = makeElement("div", "media-grid");
  grid.append(...items.map(mediaCard));
  section.appendChild(grid);
  return section;
}

function mediaEmptyText() {
  if (mediaState.failed) return "The media could not be loaded.";
  if (!mediaState.loaded) return "Loading the media.";
  if (!mediaState.items.length) return "No shared, created or downloaded files found yet.";
  return "No files match these filters.";
}

function renderMediaNote() {
  const note = element("media-note");
  note.hidden = mediaState.omitted === 0;
  note.textContent = `${mediaState.omitted} older files are not shown.`;
}

function renderMediaGallery() {
  const items = mediaVisibleItems();
  mediaState.shown = items;
  const waiting = !mediaState.loaded && !mediaState.failed;
  element("media-empty").hidden = items.length > 0 || waiting;
  element("media-empty").textContent = mediaEmptyText();
  const sections = [...mediaDayGroups(items)].map(([key, group]) => mediaDaySection(key, group));
  fillContent("media-gallery", waiting ? [gallerySkeleton()] : sections);
}

function renderMedia() {
  renderMediaKinds();
  renderMediaAccounts();
  renderMediaOrigins();
  renderMediaNote();
  renderMediaGallery();
  renderMediaNavigation();
}

/* ---------- loading ---------- */

async function loadMedia() {
  if (!mediaState.loaded) renderMediaGallery();
  let answer;
  try {
    answer = await api("/api/media");
  } catch (problem) {
    mediaState.failed = true;
    if (!mediaState.loaded) renderMediaGallery();
    throw problem;
  }
  mediaState.failed = false;
  mediaState.loaded = true;
  mediaState.omitted = answer.omitted || 0;
  mediaState.accounts = answer.accounts || [];
  if (!isNewData("media", answer.items)) return renderMediaNote();
  mediaState.items = answer.items;
  renderMedia();
}

/* ---------- preview ---------- */

function mediaPreviewBody(item) {
  if (item.kind === "image") return mediaPreviewImage(item);
  if (item.kind === "pdf") return mediaPreviewFrame(item);
  if (item.kind === "video" || item.kind === "audio") return mediaPreviewPlayer(item);
  if (item.kind === "text") return mediaPreviewText(item);
  return makeElement("p", "empty-text", "This file type has no preview. Use Download.");
}

function mediaPreviewImage(item) {
  const image = makeElement("img", "media-zoom");
  image.alt = item.name;
  image.src = mediaFileUrl(item);
  const toggle = () => image.classList.toggle("is-full");
  image.tabIndex = 0;
  image.setAttribute("role", "button");
  image.setAttribute("aria-label", `Toggle full size of ${item.name}`);
  image.addEventListener("click", toggle);
  image.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    toggle();
  });
  return image;
}

function mediaPreviewFrame(item) {
  const frame = makeElement("iframe", "media-frame");
  frame.title = item.name;
  frame.src = mediaFileUrl(item);
  return frame;
}

function mediaPreviewPlayer(item) {
  const player = makeElement(item.kind === "video" ? "video" : "audio", "media-player");
  player.controls = true;
  player.src = mediaFileUrl(item);
  return player;
}

function mediaPreviewText(item) {
  const block = makeElement("pre", "media-text", "Loading.");
  fetch(mediaFileUrl(item), { headers: { Range: `bytes=0-${MEDIA_TEXT_LIMIT}` } })
    .then((response) => response.text())
    .then((text) => { block.textContent = text.slice(0, MEDIA_TEXT_LIMIT); })
    .catch(() => { block.textContent = "The file could not be read."; });
  return block;
}

function mediaPreviewFacts(item) {
  const parts = [MEDIA_ORIGIN_WORDS[item.origin], item.project, item.account, mediaAgo(item.at), mediaFormatSize(item.size), item.path];
  return parts.filter(Boolean).join(" / ");
}

function mediaCurrentIndex() {
  const current = mediaState.current;
  return current ? mediaState.shown.findIndex((candidate) => candidate.id === current.id) : -1;
}

/* The list can change while the preview is open, so the position is found again each time. */
function renderMediaNavigation() {
  const index = mediaCurrentIndex();
  element("media-prev").disabled = index <= 0;
  element("media-next").disabled = index < 0 || index >= mediaState.shown.length - 1;
}

function showMediaPreview(item) {
  mediaState.current = item;
  element("media-preview-title").textContent = item.name;
  element("media-preview-facts").textContent = mediaPreviewFacts(item);
  element("media-preview-body").replaceChildren(mediaPreviewBody(item));
  element("media-copy").disabled = !item.path;
  element("media-session").disabled = !item.session;
  element("media-folder").disabled = !item.path;
  renderMediaNavigation();
}

function openMediaPreview(item, opener) {
  if (opener) mediaState.openerId = item.id;
  element("media-dialog").hidden = false;
  showMediaPreview(item);
  element("media-close").focus();
}

function mediaOpenerCard() {
  const cards = [...document.querySelectorAll(".media-card")];
  return cards.find((card) => card.dataset.id === mediaState.openerId) || null;
}

function closeMediaPreview() {
  element("media-dialog").hidden = true;
  element("media-preview-body").replaceChildren();
  const opener = mediaOpenerCard();
  mediaState.openerId = "";
  mediaState.current = null;
  if (opener) opener.focus();
}

function stepMediaPreview(step) {
  const index = mediaCurrentIndex();
  const next = index < 0 ? null : mediaState.shown[index + step];
  if (next) showMediaPreview(next);
}

function currentMediaItem() {
  return mediaState.current;
}

function isMediaPreviewOpen() {
  return !element("media-dialog").hidden;
}

/* Tab moves inside the dialog: from the last button to the first, and back. */
function trapMediaFocus(event) {
  const box = element("media-dialog").querySelector(".media-box");
  const buttons = [...box.querySelectorAll("button, [tabindex='0']")].filter((button) => !button.disabled);
  if (!buttons.length) return false;
  const first = buttons[0];
  const last = buttons[buttons.length - 1];
  const outside = !box.contains(document.activeElement);
  if (event.shiftKey && (outside || document.activeElement === first)) last.focus();
  else if (!event.shiftKey && (outside || document.activeElement === last)) first.focus();
  else return false;
  return true;
}

/* Runs before the page shortcuts, so Escape and the arrows stay inside the preview. */
function handleMediaKeys(event) {
  if (!isMediaPreviewOpen()) return;
  const steps = { ArrowLeft: -1, ArrowRight: 1 };
  if (event.key === "Tab") {
    if (trapMediaFocus(event)) event.preventDefault();
    return;
  }
  if (event.key === "Escape") closeMediaPreview();
  else if (event.key in steps) stepMediaPreview(steps[event.key]);
  else return;
  event.preventDefault();
  event.stopImmediatePropagation();
}

/* ---------- actions ---------- */

function downloadMedia() {
  const item = currentMediaItem();
  if (!item) return;
  const link = makeElement("a");
  link.href = mediaFileUrl(item, true);
  link.download = item.name;
  link.click();
}

async function copyMediaPath() {
  const item = currentMediaItem();
  if (!item || !item.path) return;
  try {
    await navigator.clipboard.writeText(item.path);
    showMessage("Path copied.");
  } catch (problem) {
    showMessage("The browser blocked the copy.", true);
  }
}

function openMediaSession() {
  const item = currentMediaItem();
  if (!item || !item.session) return;
  closeMediaPreview();
  selectTab("workflows");
  chooseSelection(new Set([`${item.account}/${item.session}`]));
}

async function openMediaFolder() {
  const item = currentMediaItem();
  if (!item) return;
  try {
    await post("/api/media/open", { id: item.id, action: "folder" });
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

/* ---------- wiring ---------- */

function onMediaSearch() {
  if (element("shell").dataset.view === "media") renderMedia();
}

function wireMedia() {
  element("tab-media").addEventListener("click", () => selectTab("media"));
  element("media-kind").addEventListener("change", (event) => { mediaState.kind = event.target.value; renderMedia(); });
  element("media-account").addEventListener("change", (event) => { mediaState.account = event.target.value; renderMedia(); });
  element("media-close").addEventListener("click", closeMediaPreview);
  element("media-backdrop").addEventListener("click", closeMediaPreview);
  element("media-prev").addEventListener("click", () => stepMediaPreview(-1));
  element("media-next").addEventListener("click", () => stepMediaPreview(1));
  element("media-download").addEventListener("click", downloadMedia);
  element("media-copy").addEventListener("click", copyMediaPath);
  element("media-session").addEventListener("click", openMediaSession);
  element("media-folder").addEventListener("click", openMediaFolder);
  element("search").addEventListener("input", onMediaSearch);
  window.addEventListener("keydown", handleMediaKeys, true);
}

wireMedia();
