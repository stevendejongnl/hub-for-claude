/* The Sessions page shows one panel at a time: Agents, Graph, Code or Files. */

const SESSION_TABS = ["agents", "graph", "code", "files"];
const sessionTabState = { name: "agents" };

function showSessionTab(name) {
  if (!SESSION_TABS.includes(name)) return;
  const wasCode = sessionTabState.name === "code";
  sessionTabState.name = name;
  document.querySelector("#workflows-view .wf-page").dataset.tab = name;
  for (const tab of SESSION_TABS) element(`wf-tab-${tab}`).setAttribute("aria-selected", String(tab === name));
  if (wasCode && name !== "code") {
    closeChanges();
    closeIde();
  }
  if (name === "code" && !wasCode) {
    openChanges();
    activateIde();
  }
  if (name === "files") refreshSessionFiles();
}

/* Called after every card update: the strip follows the sessions, and a tab without content is disabled. */
function updateSessionTabs() {
  const hasSessions = !element("wf-sessions").hidden;
  element("wf-tabs").hidden = !hasSessions;
  const hasRun = !element("wf-run-panel").hidden;
  element("wf-tab-graph").disabled = !hasRun;
  element("wf-tab-graph").title = hasRun ? "The agents of the workflow as a graph" : "This session has no workflow run";
  if (!hasRun && sessionTabState.name === "graph") showSessionTab("agents");
  if (sessionTabState.name === "files" || mediaState.loaded) renderSessionFiles();
}

function onSessionTabClick(event) {
  const button = event.target.closest("[data-tab]");
  if (button && !button.disabled) showSessionTab(button.dataset.tab);
}

function startSessionTabs() {
  element("wf-tabs").addEventListener("click", onSessionTabClick);
  showSessionTab("agents");
}

startSessionTabs();
