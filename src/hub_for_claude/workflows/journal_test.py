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


def test_a_retry_with_the_same_key_takes_the_place_of_the_earlier_attempt():
    journal = [
        {"type": "started", "key": "k1", "agentId": "a", "label": "first", "phase": "P"},
        {"type": "started", "key": "k2", "agentId": "b", "label": "second", "phase": "P"},
        {"type": "started", "key": "k1", "agentId": "c", "label": "first", "phase": "P"},
        {"type": "result", "agentId": "c", "result": {"ok": True}},
    ]
    agents = journal_agents(journal, Problems())
    assert list(agents) == ["c", "b"]
    assert agents["c"]["attempt"] == 2 and agents["c"]["finished"]
    assert agents["b"]["attempt"] == 1


def test_started_lines_without_a_key_never_replace_each_other():
    journal = [{"type": "started", "agentId": "a"}, {"type": "started", "agentId": "b"}]
    assert list(journal_agents(journal, Problems())) == ["a", "b"]
