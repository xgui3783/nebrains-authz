
class Unauthenticated(Exception):
    """No session, or a token we can't accept -> 401 -> login."""

