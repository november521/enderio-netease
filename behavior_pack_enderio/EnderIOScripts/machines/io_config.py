from EnderIOScripts.block_faces import FACES


NONE = "none"
PUSH = "push"
PULL = "pull"
BOTH = "both"
DISABLED = "disable"
MODES = (NONE, PUSH, PULL, BOTH, DISABLED)


def mode_at(faces, face):
    mode = faces.get(face, NONE) if isinstance(faces, dict) else NONE
    return mode if mode in MODES else NONE


def mode_variables(faces):
    return {"variable.eio_" + face: float(MODES.index(mode_at(faces, face))) for face in FACES}


def can_connect(mode):
    return mode != DISABLED


def can_input(mode):
    return mode in (NONE, PULL, BOTH)


def can_output(mode):
    return mode in (NONE, PUSH, BOTH)


def can_pull(mode):
    return mode in (PULL, BOTH)


class IOConfig(object):
    """Read and edit the face map stored alongside a machine's block entity state."""

    def __init__(self, state_key, supports_mode=None):
        self.state_key = state_key
        self.supports_mode = supports_mode

    def get_modes(self, data):
        faces = (data[self.state_key] or {}).get("faces")
        return faces if isinstance(faces, dict) else {}

    def get_mode(self, data, face):
        return mode_at(self.get_modes(data), face)

    def cycle_mode(self, data, face):
        if face not in FACES:
            return
        state = dict(data[self.state_key] or {})
        faces = state.get("faces")
        index = MODES.index(mode_at(faces, face))
        for mode in MODES[index + 1:] + MODES[:index]:
            if self.supports_mode is None or self.supports_mode(face, mode):
                updated = dict(faces) if isinstance(faces, dict) else {}
                updated[face] = mode
                state["faces"] = updated
                data[self.state_key] = state
                if self.get_modes(data) == updated:
                    return updated
                return None
