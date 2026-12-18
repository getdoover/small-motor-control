import logging

log = logging.getLogger(__name__)

# A button that woke the device was pressed before this app was running. It
# is acted on only if the device started this recently, so that the app
# restarting later on does not replay the press.
WAKE_PRESS_MAX_UPTIME_SECS = 300


class PressDetector:
    """Presses of a momentary button, from its level and hardware pulse count.

    The level is only read once per app loop, so a quick press can come and go
    between two reads. The IO board counts those, and a count that has moved
    while the button reads released both times is taken as a press.
    """

    def __init__(self):
        self._active = None
        self._count = None

    def update(self, active: bool, count: int | None) -> bool:
        """Take this loop's reading; True if the button was newly pressed."""
        pressed = False
        # The first reading only sets the baseline: a button already held (or
        # stuck) when the app starts is not a press.
        if self._active is not None:
            if active and not self._active:
                pressed = True
            elif (
                not active
                and not self._active
                and count is not None
                and self._count is not None
                # A count that went down is the IO board restarting.
                and count > self._count
            ):
                pressed = True
        self._active = active
        self._count = count
        return pressed


def device_uptime_secs() -> float | None:
    """Seconds since the device booted, or None where that cannot be read."""
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None
