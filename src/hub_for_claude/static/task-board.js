"use strict";

// The task board on the Sessions page: queued tasks, each in its own git worktree and session.
// The server runs the queue and moves it forward whenever this page asks, so it polls on every view while the page is visible.
// This file draws it and sends the buttons.
// Loaded after session-launcher.js, which adds tasks and calls refreshTasks.

const TASK_POLL_MS = 4000;
const TASK_STATUS_WORDS = { queued: "Queued", running: "Running", done: "Done", failed: "Failed", cancelled: "Cancelled" };
const TASK_FAILURE_WORDS = {
  cancel: "The task already started, so it cannot be cancelled.",
  remove: "The task is still running, so it cannot be removed.",
  "remove-worktree": "Git did not remove the worktree. It holds changes that are not committed. Commit or discard them first, or use Remove.",
};
const taskBoardUi = { loaded: false, tasks: [], limit: 0, openId: null, changes: null, changesError: "", fileKey: "", key: "" };

async function refreshTasks() {
  try {
    const answer = await api("/api/tasks");
    taskBoardUi.tasks = answer.tasks;
    taskBoardUi.limit = answer.limit;
  } catch (problem) {
    if (!taskBoardUi.loaded) element("wf-task-list").replaceChildren();
    return;
  }
  taskBoardUi.loaded = true;
  if (taskBoardUi.openId) await loadTaskChanges();
  renderTaskBoard();
}

async function loadTaskChanges() {
  const id = taskBoardUi.openId;
  try {
    const answer = await api(`/api/tasks/changes?id=${encodeURIComponent(id)}`);
    if (taskBoardUi.openId === id) Object.assign(taskBoardUi, { changes: answer, changesError: "" });
  } catch (problem) {
    if (taskBoardUi.openId === id) Object.assign(taskBoardUi, { changes: null, changesError: problem.message });
  }
}

function taskButton(text, action, task, title) {
  const button = makeElement("button", "ghost", text);
  button.type = "button";
  button.title = title;
  button.dataset.action = action;
  button.dataset.id = task.id;
  return button;
}

function taskButtons(task) {
  const buttons = [];
  if (task.worktree && task.status !== "queued") buttons.push(taskButton(taskBoardUi.openId === task.id ? "Hide changes" : "Changes", "changes", task, "The changes of this task against the commit it started from"));
  if (task.status === "queued") buttons.push(taskButton("Cancel", "cancel", task, "Take this task out of the queue"));
  if (task.status !== "queued" && task.status !== "running") buttons.push(taskButton("Remove", "remove", task, "Forget this task. The branch and the worktree stay."));
  if (task.worktree && (task.status === "done" || task.status === "failed")) buttons.push(taskButton("Remove and delete worktree", "remove-worktree", task, "Forget this task and delete its worktree folder. The branch stays."));
  return buttons;
}

function taskDetails(task) {
  const parts = [task.directory.replace(/^\/home\/[^/]+/, "~"), task.account];
  if (task.branch) parts.push(task.branch);
  const meta = makeElement("span", "task-meta mono");
  meta.append(...parts.map((text) => makeElement("span", null, text)));
  return meta;
}

function taskCard(task) {
  const card = makeElement("div", "task-card");
  card.dataset.status = task.status;
  const head = makeElement("div", "task-head");
  head.append(makeElement("strong", "task-title", task.title), makeElement("span", `task-status is-${task.status}`, TASK_STATUS_WORDS[task.status] || task.status));
  card.append(head, taskDetails(task));
  if (task.error) card.append(makeElement("p", "task-error", task.error));
  const buttons = makeElement("div", "task-buttons");
  buttons.append(...taskButtons(task));
  card.append(buttons);
  if (taskBoardUi.openId === task.id) card.append(taskChangesPanel());
  return card;
}

function taskChangesNote() {
  if (taskBoardUi.changesError) return taskBoardUi.changesError;
  if (!taskBoardUi.changes) return "Loading.";
  return taskBoardUi.changes.files && taskBoardUi.changes.files.length ? "" : "No changes yet.";
}

function taskChangesPanel() {
  const panel = makeElement("div", "task-changes");
  const note = taskChangesNote();
  if (note) return panel.append(changesMessage(note)), panel;
  const files = taskBoardUi.changes.files;
  const list = makeElement("div", "task-files");
  list.append(...files.map(taskFileButton));
  const shown = files.find((file) => file.path === taskBoardUi.fileKey) || files[0];
  panel.append(list, changesDiffPane(shown));
  return panel;
}

function taskFileButton(file) {
  const button = changesFileButton(file);
  button.setAttribute("aria-pressed", String(file.path === taskBoardUi.fileKey));
  return button;
}

function renderTaskBadge() {
  const active = taskBoardUi.tasks.filter((task) => task.status === "queued" || task.status === "running").length;
  const badge = element("tasks-count");
  badge.hidden = active === 0;
  setText(badge, String(active));
}

function renderTaskBoard() {
  const key = JSON.stringify([taskBoardUi.tasks, taskBoardUi.openId, taskBoardUi.changes, taskBoardUi.changesError, taskBoardUi.fileKey]);
  element("wf-tasks-empty").hidden = taskBoardUi.tasks.length > 0 || !taskBoardUi.loaded;
  renderTaskBadge();
  if (key === taskBoardUi.key) return;
  taskBoardUi.key = key;
  const running = taskBoardUi.tasks.filter((task) => task.status === "running").length;
  setText(element("wf-tasks-count"), `${running} running, at most ${taskBoardUi.limit} at once`);
  fillContent("wf-task-list", taskBoardUi.tasks.map(taskCard));
}

async function runTaskAction(action, id) {
  const answer = await post("/api/tasks/action", { id, action });
  if (!answer.done) showMessage(TASK_FAILURE_WORDS[action], true);
  if (taskBoardUi.openId === id && action !== "cancel") taskBoardUi.openId = null;
}

async function onTaskBoardClick(event) {
  const file = event.target.closest(".chg-file");
  if (file) {
    taskBoardUi.fileKey = file.dataset.path;
    return renderTaskBoard();
  }
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const { action, id } = button.dataset;
  if (action === "changes") {
    taskBoardUi.openId = taskBoardUi.openId === id ? null : id;
    Object.assign(taskBoardUi, { changes: null, changesError: "", fileKey: "" });
  } else {
    try {
      await runTaskAction(action, id);
    } catch (problem) {
      showMessage(problem.message, true);
    }
  }
  await refreshTasks();
}

function pollTasks() {
  if (document.hidden) return;
  refreshTasks();
}

function startTaskBoard() {
  fillSkeleton("wf-task-list", 2, taskSkeleton);
  element("wf-task-list").addEventListener("click", onTaskBoardClick);
  setInterval(pollTasks, TASK_POLL_MS);
  refreshTasks();
}

startTaskBoard();
