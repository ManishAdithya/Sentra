"""Small security policies shared by the app: PIN rules for new profiles."""

WEAK = {"123456", "654321", "111111", "000000", "123123", "121212", "112233", "password", "qwerty", "abc123"}


def pin_problem(pin, name=""):
    """Why a PIN chosen for a NEW profile is too weak, or "" if it's fine. Existing profiles keep
    working with their old (4+ character) PINs: the PIN is part of the template key, so changing
    the rule for them would lock them out.

    The PIN is the key that scrambles the eye template (it is stretched with PBKDF2 and a random
    salt). It keeps templates unlinkable and revocable; it is not what stops a stranger at the
    desk, which is the eye match itself."""
    if len(pin) < 6:
        return "Your PIN needs at least 6 characters."
    if len(set(pin)) == 1:
        return "Use different characters, not the same one repeated."
    if pin.isdigit():
        steps = {int(b) - int(a) for a, b in zip(pin, pin[1:])}
        if steps in ({1}, {-1}):
            return "Avoid simple sequences like 123456."
    if pin.lower() in WEAK or (name and pin.lower() == name.lower()):
        return "That PIN is too easy to guess. Pick another."
    return ""
