"""Sessions, agents and workflow runs of the Claude Code sessions that are running now, for the live Sessions view.

Read-only. Claude Code does not document these files, so each file type has its own small module,
and every shape that is not as expected is reported as a problem instead of being skipped quietly:

- sessions.py: `<account>/sessions/<pid>.json`, one per running session.
- scripts.py: `<session>/workflows/scripts/<name>-wf_<id>.js`, written at launch; its `meta` names the phases.
- journal.py: `<session>/subagents/workflows/wf_<id>/journal.jsonl`, a started and a result line per agent.
- transcripts.py: `agent-<id>.jsonl` next to the journal, read from where the previous read stopped.
- live_runs.py: a run that is still going, built from the files above.
- finished_runs.py: `<session>/workflows/wf_<id>.json`, written when the run ends.
- agents.py: the main transcript `projects/<project>/<session>.jsonl` and the plain subagents in
  `<session>/subagents/agent-<id>.jsonl`, the ones the Agent tool starts outside a workflow.
- prices.py: an estimate of the API list price of the tokens in a transcript.
- snapshot.py: puts it together for the API.
"""
