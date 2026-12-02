"use strict";

// Version label, "newer version" bar with an update button, and the Feedback menu that opens GitHub issues.
// Loaded last. The hub only asks GitHub for the newest release; it sends nothing about you.

const FALLBACK_ABOUT = {
  version: "unknown", python: "", system: "", installer: "pip", update: null,
  issues_url: "https://github.com/stevendejongnl/hub-for-claude/issues",
};
let aboutInfo = FALLBACK_ABOUT;

function issueLink(template) {
  const environment = `hub-for-claude ${aboutInfo.version}, Python ${aboutInfo.python}, ${aboutInfo.system}`;
  const query = new URLSearchParams({ template, environment });
  return `${aboutInfo.issues_url}/new?${query}`;
}

async function openInDefaultBrowser(event, url) {
  closeFeedbackMenu();
  event.preventDefault();
  try {
    await post("/api/open-url", { url });
  } catch (problem) {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

function feedbackItem(label, href) {
  const item = makeElement("li");
  item.setAttribute("role", "none");
  const link = makeElement("a", "", label);
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.setAttribute("role", "menuitem");
  link.addEventListener("click", (event) => openInDefaultBrowser(event, link.href));
  item.appendChild(link);
  return item;
}

function fillFeedbackMenu() {
  element("feedback-menu").replaceChildren(
    feedbackItem("Suggest an idea", issueLink("idea.yml")),
    feedbackItem("Report a bug", issueLink("bug.yml")),
    feedbackItem("Give feedback", issueLink("feedback.yml")),
    feedbackItem("Browse all issues", aboutInfo.issues_url),
  );
}

function closeFeedbackMenu() {
  element("feedback-menu").hidden = true;
  element("feedback-button").setAttribute("aria-expanded", "false");
}

function toggleFeedbackMenu() {
  const opening = element("feedback-menu").hidden;
  closeFeedbackMenu();
  if (!opening || !aboutInfo) return;
  element("feedback-menu").hidden = false;
  element("feedback-button").setAttribute("aria-expanded", "true");
}

function showUpdateBar(update) {
  const source = aboutInfo.installer === "source";
  element("update-text").textContent = source
    ? `Version ${update.version} is available. This copy runs from a source checkout: update it with git pull.`
    : `Version ${update.version} is available (you have ${aboutInfo.version}).`;
  element("update-notes").href = update.page;
  element("update-notes").addEventListener("click", (event) => openInDefaultBrowser(event, update.page));
  element("update-button").hidden = source;
  element("update-button").textContent = "Update now";
  element("update-bar").hidden = false;
}

function waitUntilBack() {
  const attempt = () => fetch("/api/about").then((response) => (response.ok ? location.reload() : retry())).catch(retry);
  const retry = () => setTimeout(attempt, 1000);
  setTimeout(attempt, 1500);
}

async function restartHub() {
  element("update-text").textContent = "Restarting...";
  element("update-button").hidden = true;
  try {
    await post("/api/restart", {});
  } catch (problem) {
    showMessage(problem.message, true);
    return;
  }
  waitUntilBack();
}

async function installUpdate() {
  const button = element("update-button");
  button.disabled = true;
  element("update-text").textContent = "Downloading and installing...";
  try {
    const done = await post("/api/update", {});
    element("update-text").textContent = `Updated to ${done.installed}. Restart to use it.`;
    button.textContent = "Restart now";
    button.dataset.step = "restart";
  } catch (problem) {
    showMessage(problem.message, true);
    element("update-text").textContent = problem.message;
    button.textContent = "Try again";
  }
  button.disabled = false;
}

function onUpdateClick() {
  const button = element("update-button");
  if (button.dataset.step === "restart") return restartHub();
  if (button.dataset.step !== "confirm") {
    button.dataset.step = "confirm";
    button.textContent = "Install now? Click again";
    return undefined;
  }
  button.dataset.step = "";
  return installUpdate();
}

async function startAbout() {
  wireFeedback();
  try {
    aboutInfo = await api("/api/about");
  } catch (problem) {
    return;
  }
  element("version-label").textContent = `v${aboutInfo.version}`;
  element("version-label").hidden = false;
  rememberLabel("version-label");
  element("update-button").addEventListener("click", onUpdateClick);
  if (aboutInfo.update) showUpdateBar(aboutInfo.update);
}

function wireFeedback() {
  element("feedback-button").addEventListener("click", () => {
    if (element("feedback-menu").hidden) fillFeedbackMenu();
    toggleFeedbackMenu();
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".menu-wrap")) closeFeedbackMenu();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeFeedbackMenu();
  }, true);
}

startAbout();
