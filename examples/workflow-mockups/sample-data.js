// Fake data for the workflow view mockups. The shape follows the real files:
//   accounts/<account>/sessions/<pid>.json                       (a running session)
//   accounts/<account>/projects/<project>/<session>/workflows/wf_*.json   (workflowProgress)
// All names are invented. A small simulator moves the runs forward so the mockups can animate.

const SAMPLE_SESSIONS = [
  { account: "work", sessionId: "s-work-1", name: "Order export retries", project: "orders-service", cwd: "~/workspace/acme/orders-service", status: "busy", startedAt: -95 * 60, runIds: ["wf_a1"] },
  { account: "personal", sessionId: "s-pers-1", name: "Printer dashboard audit", project: "print-farm", cwd: "/mnt/data/personal/print-farm", status: "busy", startedAt: -40 * 60, runIds: ["wf_b1", "wf_b0"] },
  { account: "personal", sessionId: "s-pers-2", name: "Notes cleanup", project: "hub-for-claude", cwd: "/mnt/data/personal/tools/hub-for-claude", status: "idle", startedAt: -12 * 60, runIds: [] },
  { account: "work", sessionId: "s-work-2", name: "Coupon rules review", project: "pricing", cwd: "~/workspace/acme/pricing", status: "busy", startedAt: -6 * 60, runIds: ["wf_c1"] },
];

function makeRun(runId, workflowName, description, phases, agentsPerPhase, model) {
  const agents = [];
  let index = 1;
  phases.forEach((phase, phaseIndex) => {
    agentsPerPhase[phaseIndex].forEach((label) => {
      agents.push({
        index: index++, label, phaseIndex: phaseIndex + 1, phaseTitle: phase.title,
        model, state: "pending", tokens: 0, toolCalls: 0, durationMs: 0,
        lastToolName: "", lastToolSummary: "",
        promptPreview: `Do the "${label}" step of ${workflowName}. Read the real code, return structured findings.`,
        resultPreview: "",
        // pipeline(): an item in a later phase depends on the same item in the earlier phase
        dependsOn: phaseIndex === 0 ? [] : [label.split(":")[1]],
      });
    });
  });
  return { runId, workflowName, summary: description, status: "running", phases, agents, logs: [], startOffset: 0, totalTokens: 0, totalToolCalls: 0 };
}

const AREAS = ["persistence", "routes", "integrations", "detection", "frontend-core", "frontend-ui"];
const SAMPLE_RUNS = {
  wf_b1: makeRun("wf_b1", "dashboard-audit", "Audit the printer dashboard for bugs, verify each, design target layers",
    [{ title: "Audit", detail: "one auditor per area" }, { title: "Verify", detail: "adversarial check per area" }, { title: "Architect" }, { title: "Critic" }],
    [AREAS.map((a) => "audit:" + a), AREAS.map((a) => "verify:" + a), ["architect:layers"], ["critic:missing"]], "claude-sonnet-5-5"),
  wf_b0: makeRun("wf_b0", "fix-bugs", "Fix confirmed bugs in worktrees",
    [{ title: "Fix" }, { title: "Review" }], [["fix:db", "fix:cache"], ["review:db", "review:cache"]], "claude-opus-5-5"),
  wf_a1: makeRun("wf_a1", "export-retry-review", "Review the order export retry path",
    [{ title: "Find" }, { title: "Verify" }], [["find:queue", "find:http", "find:logging"], ["verify:queue", "verify:http", "verify:logging"]], "claude-opus-5-5"),
  wf_c1: makeRun("wf_c1", "coupon-rules", "Check coupon stacking rules against the spec",
    [{ title: "Read" }, { title: "Judge" }, { title: "Synthesize" }], [["read:spec", "read:code", "read:tests"], ["judge:a", "judge:b", "judge:c"], ["synth:report"]], "claude-sonnet-5-5"),
};
SAMPLE_RUNS.wf_b0.status = "completed";
SAMPLE_RUNS.wf_b0.agents.forEach((a) => { a.state = "done"; a.tokens = 60000; a.toolCalls = 12; a.durationMs = 180000; });

const TOOL_NAMES = ["Read", "Grep", "Bash", "Edit", "Glob", "Read", "Grep", "StructuredOutput"];
const TOOL_SUMMARIES = ["app/db.py", "PRAGMA foreign_keys", "uv run pytest -q", "app/cache.py", "**/*_test.py", "frontend/src/main.ts", "def open_connection", "findings returned"];

// Advance every running run one tick. Returns a list of events for animations:
// {type: "start"|"tool"|"done"|"failed"|"phase", runId, agentIndex?}
const MAX_CONCURRENT = 4;
function simulateTick(runs) {
  const events = [];
  Object.values(runs).forEach((run) => {
    if (run.status !== "running") return;
    const byLabel = Object.fromEntries(run.agents.map((a) => [a.label.split(":")[1] + "@" + a.phaseIndex, a]));
    const running = run.agents.filter((a) => a.state === "running");
    running.forEach((a) => {
      a.durationMs += 1000; a.tokens += 800 + ((a.index * 337) % 1500);
      if (Math.random() < 0.45) {
        const i = (a.toolCalls + a.index) % TOOL_NAMES.length;
        a.toolCalls++; a.lastToolName = TOOL_NAMES[i]; a.lastToolSummary = TOOL_SUMMARIES[i];
        events.push({ type: "tool", runId: run.runId, agentIndex: a.index });
      }
      if (a.toolCalls > 6 + (a.index % 5) && Math.random() < 0.3) {
        a.state = Math.random() < 0.06 ? "failed" : "done";
        a.resultPreview = a.state === "done" ? '{"findings":[{"id":"' + a.label + '-001","severity":"medium"}]}' : "API error after 3 retries";
        events.push({ type: a.state, runId: run.runId, agentIndex: a.index });
      }
    });
    let slots = MAX_CONCURRENT - run.agents.filter((a) => a.state === "running").length;
    run.agents.filter((a) => a.state === "pending").forEach((a) => {
      if (slots <= 0) { return; }
      const prior = run.agents.filter((p) => p.phaseIndex < a.phaseIndex);
      const ready = a.phaseIndex === 1 || (a.dependsOn.length && byLabel[a.dependsOn[0] + "@" + (a.phaseIndex - 1)]
        ? ["done", "failed"].includes(byLabel[a.dependsOn[0] + "@" + (a.phaseIndex - 1)].state)
        : prior.every((p) => ["done", "failed"].includes(p.state)));
      if (ready) { a.state = "running"; a.startedAt = Date.now(); slots--; events.push({ type: "start", runId: run.runId, agentIndex: a.index }); }
    });
    run.totalTokens = run.agents.reduce((s, a) => s + a.tokens, 0);
    run.totalToolCalls = run.agents.reduce((s, a) => s + a.toolCalls, 0);
    if (run.agents.every((a) => ["done", "failed"].includes(a.state))) { run.status = "completed"; events.push({ type: "phase", runId: run.runId }); }
  });
  return events;
}

// Restart a finished run so a mockup can loop forever.
function resetRun(run) {
  run.status = "running";
  run.agents.forEach((a) => { a.state = "pending"; a.tokens = 0; a.toolCalls = 0; a.durationMs = 0; a.lastToolName = ""; a.lastToolSummary = ""; a.resultPreview = ""; });
}
