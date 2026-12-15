"""Shapes that were not as expected, so the page can say the format changed instead of showing nothing."""

MAXIMUM = 20


class Problems:
    def __init__(self):
        self.messages = []

    def add(self, source, message):
        line = f"{source}: {message}"
        if line not in self.messages and len(self.messages) < MAXIMUM:
            self.messages.append(line)

    def as_list(self):
        return list(self.messages)
