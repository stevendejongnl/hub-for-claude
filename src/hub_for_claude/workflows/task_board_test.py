from hub_for_claude.workflows.task_board import TaskBoard, title_of
from hub_for_claude.workflows.task_worktree import slug_of


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class World:
    """A stand-in git, a terminal program and a list of live sessions."""

    def __init__(self, tmp_path, repository=True):
        self.tmp_path, self.repository = tmp_path, repository
        self.directory = tmp_path / "repo"
        self.directory.mkdir()
        self.git_ran, self.launched, self.live, self.launch_works = [], [], [], True
        self.clock = Clock()
        self.board = TaskBoard(
            tmp_path / "tasks.json", tmp_path / "trees", lambda: self.live, self.launch, self.git, self.clock, limit=2
        )

    def git(self, folder, arguments):
        self.git_ran.append(arguments)
        if arguments[0] == "rev-parse" and arguments[1] == "--show-toplevel":
            return (0, "/repo\n") if self.repository else (128, "")
        if arguments[0] == "rev-parse":
            return 0, "abc123\n"
        return 0, ""

    def launch(self, task):
        self.launched.append(task["id"])
        return self.launch_works

    def session(self, task, status):
        return {"account": task["account"], "cwd": task["worktree"], "sessionId": "s1", "status": status}


def add(world, prompt="Fix the login bug\nmore detail"):
    return world.board.add("work", world.directory, prompt, "tmux")


def test_a_task_waits_in_the_queue_until_the_ticker_starts_it(tmp_path):
    world = World(tmp_path)
    task = add(world)
    assert world.board.find(task["id"])["status"] == "queued"
    started = world.board.tick()[0]
    assert started["status"] == "running"
    assert started["base"] == "abc123" and started["branch"].startswith(f"hub/{task['id']}-fix-the-login-bug")
    assert ["worktree", "add", "-b", started["branch"], started["worktree"], "abc123"] in world.git_ran
    assert world.launched == [task["id"]]


def test_only_as_many_tasks_run_at_once_as_the_limit_allows(tmp_path):
    world = World(tmp_path)
    for index in range(3):
        add(world, f"task {index}")
    assert [task["status"] for task in world.board.tick()] == ["running", "running", "queued"]
    assert len(world.launched) == 2


def test_a_finished_task_makes_room_for_the_next_one(tmp_path):
    world = World(tmp_path)
    for index in range(3):
        add(world, f"task {index}")
    first = world.board.tick()[0]
    world.live = [world.session(first, "busy")]
    world.board.tick()
    world.live = []
    statuses = [task["status"] for task in world.board.tick()]
    assert statuses == ["done", "running", "running"]


def test_a_session_that_goes_idle_after_work_marks_the_task_done(tmp_path):
    world = World(tmp_path)
    task = add(world)
    started = world.board.tick()[0]
    world.live = [world.session(started, "busy")]
    assert world.board.tick()[0]["status"] == "running"
    world.live = [world.session(started, "idle")]
    done = world.board.tick()[0]
    assert done["status"] == "done" and done["sessionId"] == "s1" and done["id"] == task["id"]


def test_an_idle_session_that_was_never_seen_busy_is_done_after_a_short_wait(tmp_path):
    world = World(tmp_path)
    add(world)
    started = world.board.tick()[0]
    world.live = [world.session(started, "idle")]
    assert world.board.tick()[0]["status"] == "running"
    world.clock.now += 25
    assert world.board.tick()[0]["status"] == "done"


def test_a_session_that_never_appears_fails_the_task(tmp_path):
    world = World(tmp_path)
    add(world)
    world.board.tick()
    world.clock.now += 200
    failed = world.board.tick()[0]
    assert failed["status"] == "failed" and failed["error"] == "The session did not start."


def test_a_terminal_that_cannot_start_the_session_fails_the_task(tmp_path):
    world = World(tmp_path)
    world.launch_works = False
    add(world)
    failed = world.board.tick()[0]
    assert failed["status"] == "failed" and "terminal program" in failed["error"]


def test_a_folder_that_is_not_a_repository_fails_the_task(tmp_path):
    world = World(tmp_path, repository=False)
    add(world)
    failed = world.board.tick()[0]
    assert failed["status"] == "failed" and "not a git repository" in failed["error"]
    assert world.launched == []


def test_only_a_queued_task_can_be_cancelled(tmp_path):
    world = World(tmp_path)
    queued = add(world)
    assert world.board.cancel(queued["id"]) is True
    assert world.board.find(queued["id"])["status"] == "cancelled"
    assert world.board.cancel(queued["id"]) is False
    running = add(world)
    world.board.tick()
    assert world.board.cancel(running["id"]) is False


def test_forgetting_a_task_keeps_a_running_one_and_removes_the_worktree_only_on_request(tmp_path):
    world = World(tmp_path)
    task = add(world)
    started = world.board.tick()[0]
    assert world.board.forget(task["id"], False) is False
    world.live = [world.session(started, "busy")]
    world.board.tick()
    world.live = []
    world.board.tick()
    assert world.board.forget(task["id"], True) is True
    assert ["worktree", "remove", started["worktree"]] in world.git_ran
    assert world.board.tasks() == []


def test_a_task_in_a_worktree_that_git_will_not_remove_stays(tmp_path):
    world = World(tmp_path)
    task = add(world)
    started = world.board.tick()[0]
    world.live = [world.session(started, "idle")]
    world.clock.now += 25
    world.board.tick()
    world.git = lambda folder, arguments: (1, "") if arguments[:2] == ["worktree", "remove"] else (0, "")
    world.board.git = world.git
    assert world.board.forget(task["id"], True) is False
    assert world.board.find(task["id"]) is not None


def test_a_broken_task_file_reads_as_an_empty_board(tmp_path):
    (tmp_path / "tasks.json").write_text("not json")
    assert TaskBoard(tmp_path / "tasks.json", tmp_path, lambda: [], lambda task: True).tasks() == []


def test_titles_and_branch_names_are_short_and_plain():
    assert title_of("  first line\nsecond") == "first line"
    assert slug_of("Fix: the Login bug!!") == "fix-the-login-bug"
    assert slug_of("???") == "task"
