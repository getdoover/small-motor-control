import logging
import time

log = logging.getLogger(__name__)

# With only a pulse count to go on, no new pulses for this long reads as stopped.
STOPPED_AFTER_SECS = 3
# A failed read is ridden through on the last good reading for this long.
HOLD_SECS = 5


class RpmSensor:
    """Engine speed from a digital input's hardware pulse counter.

    The pulses are counted on the IO board, not by this app, so the reading
    holds at engine speeds far faster than the app loop. The board's own
    frequency measurement is used where it has one; otherwise the rate is
    worked out from the change in the pulse count between readings.
    """

    def __init__(self, pulses_per_rev: float):
        self.pulses_per_rev = float(pulses_per_rev)
        self.rpm: float | None = None

        self._created_at = time.monotonic()
        self._good_rpm = None
        self._good_at = None

        self._count = None
        self._count_at = None
        self._stopped = False
        self._warned = False

    def update(self, reading) -> float | None:
        """Take a ``DIReading`` (or None if the read failed) and return RPM."""
        hz = self._pulse_rate(reading)
        self.rpm = None if hz is None else hz * 60 / self.pulses_per_rev
        if self.rpm is not None:
            self._good_rpm, self._good_at = self.rpm, time.monotonic()
        return self.rpm

    def recent_rpm(self) -> float | None:
        """The last good reading, unless it is too old to act on."""
        if self._good_at is None:
            return None
        if time.monotonic() - self._good_at > HOLD_SECS:
            return None
        return self._good_rpm

    @property
    def lost(self) -> bool:
        """Whether there has been no usable reading for too long to trust."""
        if self.recent_rpm() is not None:
            return False
        return time.monotonic() - self._created_at > HOLD_SECS

    def _pulse_rate(self, reading) -> float | None:
        if reading is None:
            return None
        if reading.pulse_rate_hz is not None:
            return max(float(reading.pulse_rate_hz), 0.0)
        if reading.pulse_count is None:
            if not self._warned:
                log.warning(
                    "RPM pin %s has no hardware pulse counter; no RPM available",
                    reading.pin,
                )
                self._warned = True
            return None
        return self._rate_from_count(reading.pulse_count)

    def _rate_from_count(self, count: int) -> float | None:
        now = time.monotonic()
        previous = None if self.rpm is None else self.rpm * self.pulses_per_rev / 60

        if self._count is None or count < self._count:
            # First reading, or the counter wrapped or was reset.
            self._count, self._count_at = count, now
            return previous

        elapsed = now - self._count_at
        if count == self._count:
            # The count may simply not have been refreshed yet, so hold the
            # last rate until it has been still for long enough to mean stopped.
            if elapsed >= STOPPED_AFTER_SECS:
                self._stopped = True
                return 0.0
            return previous

        pulses = count - self._count
        self._count, self._count_at = count, now
        if self._stopped:
            # The gap since the last pulse is not a pulse period.
            self._stopped = False
            return 0.0
        return pulses / elapsed if elapsed > 0 else previous
