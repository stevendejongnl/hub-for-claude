"""The background backend. It needs no terminal program: the session runs detached, in print mode, with a log file."""

import subprocess
import time


def start_detached(command, directory, log_path):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(log_path, "ab") as log:
            subprocess.Popen(
                command, cwd=directory, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
            )
    except OSError:
        return False
    return True


class Background:
    name = "background"
    label = "Background process"
    headless = True

    def __init__(self, log_directory, start=start_detached, clock=time.time):
        self.log_directory = log_directory
        self.start = start
        self.clock = clock

    def available(self):
        return True

    def find(self, pid):
        return None

    def focus(self, handle):
        return False

    def launch(self, command, directory):
        log_path = self.log_directory / f"session-{int(self.clock())}.log"
        return self.start(command, directory, log_path)

    def send(self, handle, text):
        return False
