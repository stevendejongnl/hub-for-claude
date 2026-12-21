"use strict";

// The New session dialog and the Send prompt dialog of the Sessions tab. One dialog does both:
// a new session needs a project, an account and a terminal program; a prompt only needs the text.
// The server picks the terminal program that holds a running session, so this file never names one.
// Loaded after session-changes.js, which shows or hides the Terminal and Send prompt buttons.

const launcher = { mode: "start", session: null, backends: [], projects: [] };

function showLauncherProblem(text) {
  const problem = element("launch-problem");
  problem.textContent = text;
  problem.hidden = !text;
}

function backendOption(backend) {
  const label = backend.available ? backend.label : `${backend.label} (not running)`;
  const option = new Option(label, backend.name);
  option.disabled = !backend.available;
  return option;
}

function defaultBackend(backends) {
  const usable = backends.filter((backend) => backend.available && !backend.headless);
  return (usable[0] || backends.find((backend) => backend.available) || {}).name || "";
}

function launcherHint() {
  const backend = launcher.backends.find((entry) => entry.name === element("launch-backend").value);
  if (!backend) return "";
  if (backend.headless) return "Runs without a terminal, in print mode. It needs a prompt. The output goes to a log file.";
  return "Opens a new window or pane in that terminal program.";
}

function fillStartFields() {
  const projects = launcher.projects.filter((project) => project.exists && project.path);
  element("launch-project").replaceChildren(...projects.map((project) => new Option(project.name, project.path)));
  element("launch-account").replaceChildren(...state.accounts.map((account) => new Option(account, account)));
  element("launch-backend").replaceChildren(...launcher.backends.map(backendOption));
  element("launch-backend").value = defaultBackend(launcher.backends);
  setText(element("launch-hint"), launcherHint());
}

function showLauncher(mode) {
  launcher.mode = mode;
  const dialog = element("launch-dialog");
  dialog.dataset.mode = mode;
  setText(element("launch-title"), mode === "start" ? "New session" : "Send prompt");
  setText(element("launch-prompt-label"), mode === "start" ? "First prompt (optional)" : "Prompt");
  setText(element("launch-go"), mode === "start" ? "Start" : "Send");
  element("launch-prompt").value = "";
  showLauncherProblem("");
  dialog.hidden = false;
  element("launch-prompt").focus();
}

async function openNewSession() {
  try {
    [launcher.backends, launcher.projects] = await Promise.all([api("/api/terminals"), api("/api/projects")]);
  } catch (problem) {
    return showMessage(problem.message, true);
  }
  fillStartFields();
  showLauncher("start");
}

function openSendPrompt() {
  const session = changesSession();
  if (!session) return;
  launcher.session = session;
  showLauncher("prompt");
}

function closeLauncher() {
  element("launch-dialog").hidden = true;
}

function startBody() {
  return {
    account: element("launch-account").value,
    directory: element("launch-project").value,
    backend: element("launch-backend").value,
    prompt: element("launch-prompt").value,
  };
}

async function submitStart() {
  const answer = await post("/api/sessions/start", startBody());
  if (!answer.started) throw new Error("The terminal program did not start the session.");
  showMessage("Session started. It shows up here in a moment.");
}

async function submitPrompt() {
  const session = launcher.session;
  const body = { account: session.account, session: session.sessionId, text: element("launch-prompt").value };
  const answer = await post("/api/workflows/prompt", body);
  if (!answer.sent) throw new Error("The terminal program did not take the prompt.");
  showMessage("Prompt sent.");
}

async function submitLauncher() {
  try {
    await (launcher.mode === "start" ? submitStart() : submitPrompt());
    closeLauncher();
  } catch (problem) {
    showLauncherProblem(problem.message);
  }
}

function handleLauncherKeys(event) {
  if (element("launch-dialog").hidden) return;
  if (event.key === "Escape") {
    event.stopPropagation();
    closeLauncher();
  }
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) submitLauncher();
}

function startLauncher() {
  element("wf-new").addEventListener("click", openNewSession);
  element("wf-prompt").addEventListener("click", openSendPrompt);
  element("launch-go").addEventListener("click", submitLauncher);
  element("launch-cancel").addEventListener("click", closeLauncher);
  element("launch-backdrop").addEventListener("click", closeLauncher);
  element("launch-backend").addEventListener("change", () => setText(element("launch-hint"), launcherHint()));
  document.addEventListener("keydown", handleLauncherKeys, true);
}

startLauncher();
