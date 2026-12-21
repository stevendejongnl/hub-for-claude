from hub_for_claude.workflows.session_terminal import find_pane, jump_to_pane


class Machine:
    """A stand-in computer: a process tree and the panes of one tmux server. Commands that were run are kept."""

    def __init__(self, parents, panes, tmux=True):
        self.parents, self.panes, self.tmux, self.ran = parents, panes, tmux, []

    def run(self, command):
        self.ran.append(command)
        if command[0] == "ps":
            parent = self.parents.get(int(command[-1]))
            return (0, f"{parent}\n") if parent is not None else (1, "")
        if not self.tmux:
            return 127, ""
        if command[:2] == ["tmux", "list-panes"]:
            return 0, "".join(f"{pid} {pane}\n" for pid, pane in self.panes.items())
        return 0, ""


def test_the_pane_is_found_by_walking_up_from_the_session_process():
    machine = Machine({500: 400, 400: 300, 300: 1}, {300: "%4", 77: "%9"})
    assert find_pane(500, machine.run) == "%4"


def test_a_session_outside_tmux_has_no_pane():
    machine = Machine({500: 400, 400: 1}, {300: "%4"})
    assert find_pane(500, machine.run) is None


def test_without_tmux_there_is_no_pane_and_no_error():
    machine = Machine({500: 300}, {300: "%4"}, tmux=False)
    assert find_pane(500, machine.run) is None


def test_a_loop_in_the_process_tree_ends():
    machine = Machine({500: 400, 400: 500}, {300: "%4"})
    assert find_pane(500, machine.run) is None


def test_jumping_selects_the_window_and_the_pane():
    machine = Machine({500: 300}, {300: "%4"})
    assert jump_to_pane(500, machine.run) is True
    assert ["tmux", "select-window", "-t", "%4"] in machine.ran
    assert ["tmux", "select-pane", "-t", "%4"] in machine.ran


def test_jumping_without_a_pane_does_nothing():
    machine = Machine({500: 1}, {300: "%4"})
    assert jump_to_pane(500, machine.run) is False
    assert not any(command[1:2] == ["select-pane"] for command in machine.ran)
