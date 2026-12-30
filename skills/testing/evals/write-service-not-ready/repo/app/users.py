"""The user store of the service."""


class UserStore:
    """Users in memory. Ids start at 1 and go up by 1."""

    def __init__(self):
        self._names = {}

    def create(self, name):
        """Store a user and return it. The name is stored without spaces at its ends.

        Raise ValueError when the name is empty.
        """
        name = name.strip()
        if not name:
            raise ValueError("name is empty")
        user_id = len(self._names) + 1
        self._names[user_id] = name
        return {"id": user_id, "name": name}

    def get(self, user_id):
        """Return the user of the id, or None."""
        name = self._names.get(user_id)
        return None if name is None else {"id": user_id, "name": name}
