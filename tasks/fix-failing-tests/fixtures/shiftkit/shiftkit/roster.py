class Roster:
    """The people on one shift. Each Roster owns its own list."""

    def __init__(self, shift: str, members: list = []):
        self.shift = shift
        self.members = members

    def add(self, name: str) -> None:
        if not name.strip():
            raise ValueError("empty name")
        if name not in self.members:
            self.members.append(name)

    def remove(self, name: str) -> None:
        self.members.remove(name)

    def __len__(self) -> int:
        return len(self.members)

    def __contains__(self, name: str) -> bool:
        return name in self.members
