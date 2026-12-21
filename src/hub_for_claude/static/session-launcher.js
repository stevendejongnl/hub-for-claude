"use strict";

// The New session dialog and the Send prompt dialog of the Sessions tab. One dialog does both:
// a new session needs a project, an account and a terminal program; a prompt only needs the text.
// The server picks the terminal program that holds a running session, so this file never names one.
// Loaded after session-changes.js, which shows or hides the Terminal and Send prompt buttons.

const launcher = { mode: "start", session: null, backends: [], projects: [], visible: [], chosen: "" };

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

function launchProjectMatches(project, words) {
  const haystack = `${project.name} ${project.path}`.toLowerCase();
  return words.every((word) => haystack.includes(word));
}

function visibleLaunchProjects() {
  const words = element("launch-project-filter").value.toLowerCase().split(/\s+/).filter(Boolean);
  return launcher.projects.filter((project) => project.exists && project.path && launchProjectMatches(project, words));
}

function launchProjectRow(project) {
  const row = document.createElement("div");
  row.className = "launch-project";
  row.setAttribute("role", "option");
  row.dataset.path = project.path;
  row.setAttribute("aria-selected", String(project.path === launcher.chosen));
  row.append(launchTextNode("strong", project.name), launchTextNode("span", project.path.replace(/^\/home\/[^/]+/, "~")));
  row.addEventListener("click", () => chooseLaunchProject(project.path));
  return row;
}

function launchTextNode(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function renderLaunchProjects() {
  launcher.visible = visibleLaunchProjects();
  if (!launcher.visible.some((project) => project.path === launcher.chosen)) launcher.chosen = (launcher.visible[0] || {}).path || "";
  const list = element("launch-project-list");
  list.replaceChildren(...launcher.visible.map(launchProjectRow));
  if (!launcher.visible.length) list.append(launchTextNode("p", "No project matches."));
  const selected = list.querySelector('[aria-selected="true"]');
  if (selected) selected.scrollIntoView({ block: "nearest" });
}

function chooseLaunchProject(path) {
  launcher.chosen = path;
  const project = launcher.projects.find((entry) => entry.path === path);
  const account = project && state.accounts.find((name) => project.accounts.includes(name));
  if (account) element("launch-account").value = account;
  renderLaunchProjects();
}

function moveLaunchProject(step) {
  const paths = launcher.visible.map((project) => project.path);
  if (!paths.length) return;
  const index = Math.max(0, Math.min(paths.length - 1, paths.indexOf(launcher.chosen) + step));
  chooseLaunchProject(paths[index]);
}

function handleLaunchProjectKeys(event) {
  if (event.key === "ArrowDown") moveLaunchProject(1);
  else if (event.key === "ArrowUp") moveLaunchProject(-1);
  else return;
  event.preventDefault();
}

function fillStartFields() {
  element("launch-project-filter").value = "";
  launcher.chosen = "";
  element("launch-account").replaceChildren(...state.accounts.map((account) => new Option(account, account)));
  element("launch-backend").replaceChildren(...launcher.backends.map(backendOption));
  element("launch-backend").value = defaultBackend(launcher.backends);
  setText(element("launch-hint"), launcherHint());
  chooseLaunchProject((visibleLaunchProjects()[0] || {}).path || "");
}

const LAUNCHER_WORDS = {
  start: { title: "New session", prompt: "First prompt (optional)", go: "Start" },
  prompt: { title: "Send prompt", prompt: "Prompt", go: "Send" },
  task: { title: "Add task", prompt: "What should Claude do? (the task runs in its own git worktree)", go: "Add" },
};

function showLauncher(mode) {
  launcher.mode = mode;
  const dialog = element("launch-dialog");
  dialog.dataset.mode = mode;
  setText(element("launch-title"), LAUNCHER_WORDS[mode].title);
  setText(element("launch-prompt-label"), LAUNCHER_WORDS[mode].prompt);
  setText(element("launch-go"), LAUNCHER_WORDS[mode].go);
  element("launch-prompt").value = "";
  showLauncherProblem("");
  dialog.hidden = false;
  (mode === "start" ? element("launch-project-filter") : element("launch-prompt")).focus();
}

async function openLauncherWithProjects(mode) {
  try {
    [launcher.backends, launcher.projects] = await Promise.all([api("/api/terminals"), api("/api/projects")]);
  } catch (problem) {
    return showMessage(problem.message, true);
  }
  fillStartFields();
  showLauncher(mode);
}

function openNewSession() {
  return openLauncherWithProjects("start");
}

function openAddTask() {
  return openLauncherWithProjects("task");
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
    directory: launcher.chosen,
    backend: element("launch-backend").value,
    prompt: element("launch-prompt").value,
  };
}

async function submitStart() {
  if (!launcher.chosen) throw new Error("Pick a project first.");
  const answer = await post("/api/sessions/start", startBody());
  if (!answer.started) throw new Error("The terminal program did not start the session.");
  showMessage("Session started. It shows up here in a moment.");
}

async function submitTask() {
  if (!launcher.chosen) throw new Error("Pick a project first.");
  const body = startBody();
  if (!body.prompt.trim()) throw new Error("A task needs a prompt.");
  await post("/api/tasks", body);
  showMessage("Task added.");
  await refreshTasks();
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
    await { start: submitStart, task: submitTask, prompt: submitPrompt }[launcher.mode]();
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
  element("wf-add-task").addEventListener("click", openAddTask);
  element("wf-prompt").addEventListener("click", openSendPrompt);
  element("launch-go").addEventListener("click", submitLauncher);
  element("launch-cancel").addEventListener("click", closeLauncher);
  element("launch-backdrop").addEventListener("click", closeLauncher);
  element("launch-project-filter").addEventListener("input", renderLaunchProjects);
  element("launch-project-filter").addEventListener("keydown", handleLaunchProjectKeys);
  element("launch-backend").addEventListener("change", () => setText(element("launch-hint"), launcherHint()));
  document.addEventListener("keydown", handleLauncherKeys, true);
}

startLauncher();
