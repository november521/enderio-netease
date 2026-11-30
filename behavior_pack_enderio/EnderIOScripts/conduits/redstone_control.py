ALWAYS_ACTIVE = "always_active"
ACTIVE_WITH_SIGNAL = "active_with_signal"
ACTIVE_WITHOUT_SIGNAL = "active_without_signal"
NEVER_ACTIVE = "never_active"
MODES = (ALWAYS_ACTIVE, ACTIVE_WITH_SIGNAL, ACTIVE_WITHOUT_SIGNAL, NEVER_ACTIVE)


def is_signal_sensitive(mode):
    return mode in (ACTIVE_WITH_SIGNAL, ACTIVE_WITHOUT_SIGNAL)


def is_active(mode, has_signal):
    return (mode == ALWAYS_ACTIVE
            or (mode == ACTIVE_WITH_SIGNAL and has_signal)
            or (mode == ACTIVE_WITHOUT_SIGNAL and not has_signal))
