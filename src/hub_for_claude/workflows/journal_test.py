from hub_for_claude.workflows.conftest import DONE_AGENT, RUNNING_AGENT, sample
from hub_for_claude.workflows.journal import journal_agents
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.reading import read_json_lines


def test_a_real_journal_gives_one_finished_and_one_running_agent():
    agents = journal_agents(read_json_lines(sample("journal.jsonl")), Problems())
    assert list(agents) == [DONE_AGENT, RUNNING_AGENT]
    assert agents[DONE_AGENT]["finished"] and agents[DONE_AGENT]["result"]
    assert agents[RUNNING_AGENT]["finished"] is False
    assert agents[RUNNING_AGENT]["label"] == "audit:payments"
    assert agents[RUNNING_AGENT]["phase"] == "Build"


def test_a_result_of_null_still_counts_as_finished():
    agents = journal_agents(
        [{"type": "started", "agentId": "a"}, {"type": "result", "agentId": "a", "result": None}], Problems()
    )
    assert agents["a"]["finished"] and agents["a"]["result"] is None


def test_reports_unknown_line_types_and_started_lines_without_an_agent():
    problems = Problems()
    journal_agents([{"type": "paused"}, {"type": "started"}], problems)
    assert problems.as_list() == [
        "journal.jsonl: unknown line type 'paused'",
        "journal.jsonl: a started line without agentId",
    ]
