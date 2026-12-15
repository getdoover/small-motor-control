from pathlib import Path

from pydoover import config


STOP_ENERGISE_TO_RUN = "Energise to Run"
STOP_ENERGISE_TO_STOP = "Energise to Stop"
STOP_SOLENOID_MODES = [STOP_ENERGISE_TO_RUN, STOP_ENERGISE_TO_STOP]

# Seconds of horn warning before the first crank. Fixed, see StartAttempt.
PRE_CRANK_SECS = 10
# Slack after the last crank before a start is called failed.
START_TIMEOUT_MARGIN_SECS = 2

RANGE_COLOURS = ("blue", "green", "yellow", "orange", "red", "grey")

# (label, from, to, colour). Used when no RPM ranges are configured.
DEFAULT_RPM_RANGES = [
    ("Low", 0.0, 1000.0, "blue"),
    ("Normal", 1000.0, 3000.0, "green"),
    ("High", 3000.0, 4000.0, "red"),
]


def _optional_value(element):
    """The element's value, or None when it was left blank."""
    try:
        return element.value
    except ValueError:
        return None


class NullSafeArray(config.Array):
    """A ``config.Array`` that reads ``null`` as "no items".

    The site writes ``null`` for a cleared optional field, which
    ``Array.load_data`` would try to iterate.
    """

    def load_data(self, data):
        super().load_data(data or [])


class RpmRange(config.Object):
    """One coloured band on the RPM gauge."""

    label = config.String(
        "Label",
        description="Shown on the gauge for this band (e.g. Idle, Normal). Optional.",
        default="",
        name="label",
    )
    # No numeric defaults: a row that is added and left blank is skipped.
    min_val = config.Number(
        "From",
        description="RPM this band starts at.",
        default=None,
        name="min_val",
    )
    max_val = config.Number(
        "To",
        description="RPM this band ends at.",
        default=None,
        name="max_val",
    )
    colour = config.Enum(
        "Colour",
        description="Colour of this band on the gauge.",
        default=RANGE_COLOURS[1],
        choices=list(RANGE_COLOURS),
        name="colour",
    )


class SmallMotorControlConfig(config.Schema):
    ignition_in_pin = config.Integer(
        "Ignition In Pin",
        description="This pin is used to detect the ignition state. AI are Pin 4-5",
        default=4,
        minimum=0,
    )
    no_charge_in_pin = config.Integer(
        "No Charge In Pin",
        description=(
            "This pin is used to detect the alternator charging state. AI are "
            "Pin 4-5. Not used when RPM Detection is enabled."
        ),
        default=5,
        minimum=0,
    )
    estop_in_pin = config.Integer(
        "Estop In Pin",
        description="This pin is used to detect the emergency stop state. AI are Pin 4-5",
        default=0,
        minimum=0,
    )
    ignition_out_pin = config.Integer(
        "Ignition Out Pin",
        description="This pin is used to control the ignition relay. AO are Pin 6-7",
        default=0,
        minimum=0,
    )
    starter_pin = config.Integer(
        "Starter Pin",
        description="This pin is used to control the starter relay. AO are Pin 6-7",
        default=6,
        minimum=0,
    )
    horn_pin = config.Integer(
        "Horn Pin",
        description="This pin is used to control the horn relay. AO are Pin 6-7",
        default=7,
        minimum=0,
    )

    stop_solenoid_mode = config.Enum(
        "Stop Solenoid Mode",
        description=(
            "Energise to Run: the ignition output is held on while the engine "
            "runs and dropped to stop it. Energise to Stop: for engines that "
            "keep running when the ignition output drops (e.g. mechanical "
            "injection diesels), a separate stop output is pulsed to stop it."
        ),
        default=STOP_ENERGISE_TO_RUN,
        choices=STOP_SOLENOID_MODES,
        name="stop_solenoid_mode",
    )
    stop_solenoid_pin = config.Integer(
        "Stop Solenoid Pin",
        description="This pin is pulsed to stop the engine. AO are Pin 6-7",
        default=1,
        minimum=0,
        name="stop_solenoid_pin",
        show_if=config.equal(stop_solenoid_mode, STOP_ENERGISE_TO_STOP),
    )
    stop_pulse_secs = config.Number(
        "Stop Pulse (secs)",
        description=(
            "How long the stop solenoid is held on to stop the engine. Long "
            "enough for the engine to come to rest."
        ),
        default=10.0,
        minimum=1.0,
        maximum=60.0,
        name="stop_pulse_secs",
        show_if=config.equal(stop_solenoid_mode, STOP_ENERGISE_TO_STOP),
    )

    crank_secs = config.Number(
        "Crank Time (secs)",
        description="How long the starter is held on for each start attempt.",
        default=6.0,
        minimum=1.0,
        maximum=15.0,
        name="crank_secs",
    )
    crank_rest_secs = config.Number(
        "Crank Rest (secs)",
        description="Pause between start attempts, to let the starter cool.",
        default=6.0,
        minimum=1.0,
        maximum=60.0,
        name="crank_rest_secs",
    )
    crank_attempts = config.Integer(
        "Crank Attempts",
        description="Start attempts before the start is reported as failed.",
        default=2,
        minimum=1,
        maximum=5,
        name="crank_attempts",
    )

    rpm_enabled = config.Boolean(
        "Enable RPM Detection",
        description=(
            "Read engine speed from a pulse sensor and show an RPM gauge. The "
            "engine then counts as running from its RPM, not the No Charge input."
        ),
        default=False,
        name="rpm_enabled",
    )
    rpm_pin = config.Integer(
        "RPM Sensor Pin",
        description=(
            "Digital input the RPM pulse sensor is wired to. Pulses are counted "
            "in hardware, so this must be a digital input (Pin 0-3)."
        ),
        default=1,
        minimum=0,
        maximum=3,
        name="rpm_pin",
        show_if=rpm_enabled,
    )
    rpm_pulses_per_rev = config.Number(
        "Pulses Per Revolution",
        description=(
            "Pulses the sensor gives per crankshaft revolution, e.g. 1 for a "
            "single magnet, or the tooth count for a flywheel pickup."
        ),
        default=1.0,
        exclusive_minimum=0.0,
        name="rpm_pulses_per_rev",
        show_if=rpm_enabled,
    )
    rpm_running_threshold = config.Number(
        "Running RPM",
        description=(
            "The engine counts as running at or above this speed. Set it above "
            "cranking speed and below idle."
        ),
        default=400.0,
        exclusive_minimum=0.0,
        name="rpm_running_threshold",
        show_if=rpm_enabled,
    )
    rpm_debounce_ms = config.Integer(
        "RPM Input Debounce (ms)",
        description=(
            "Debounce set on the RPM input. It must be shorter than a pulse at "
            "top speed, or pulses are filtered out. 1 ms suits one pulse per "
            "revolution; use 0 for a toothed flywheel pickup."
        ),
        default=1,
        minimum=0,
        maximum=50,
        name="rpm_debounce_ms",
        show_if=rpm_enabled,
    )
    rpm_ranges = NullSafeArray(
        "RPM Ranges",
        element=RpmRange("Range"),
        default=[],
        description=(
            "Coloured bands on the RPM gauge; they also set its span. Leave "
            "empty for the defaults: 0-1000 Low, 1000-3000 Normal, 3000-4000 "
            "High."
        ),
        name="rpm_ranges",
        show_if=rpm_enabled,
    )

    @property
    def energise_to_stop(self) -> bool:
        value = self.stop_solenoid_mode.value
        return str(getattr(value, "value", value)) == STOP_ENERGISE_TO_STOP

    @property
    def start_timeout_secs(self) -> float:
        """How long a start may take before it is reported as failed."""
        attempts = int(self.crank_attempts.value)
        cranking = attempts * float(self.crank_secs.value)
        resting = (attempts - 1) * float(self.crank_rest_secs.value)
        return PRE_CRANK_SECS + cranking + resting + START_TIMEOUT_MARGIN_SECS

    @property
    def rpm_settings(self) -> tuple:
        """Everything the RPM sensor and gauge are built from."""
        if not self.rpm_enabled.value:
            return (False,)
        return (
            True,
            int(self.rpm_pin.value),
            float(self.rpm_pulses_per_rev.value),
            int(self.rpm_debounce_ms.value),
            tuple(self.rpm_gauge_ranges),
        )

    @property
    def rpm_gauge_ranges(self) -> list[tuple[str, float, float, str]]:
        """RPM bands as (label, low, high, colour), lowest first.

        Rows missing either end, or with no width, are left out. With none
        left, the defaults are used.
        """
        bands = []
        for element in self.rpm_ranges.elements:
            low = _optional_value(element.min_val)
            high = _optional_value(element.max_val)
            if low is None or high is None or low == high:
                continue
            low, high = sorted((float(low), float(high)))
            label = (_optional_value(element.label) or "").strip()
            colour = _optional_value(element.colour) or RANGE_COLOURS[1]
            bands.append((label, low, high, str(getattr(colour, "value", colour))))
        if not bands:
            return list(DEFAULT_RPM_RANGES)
        return sorted(bands, key=lambda band: (band[1], band[2]))


def export():
    SmallMotorControlConfig.export(
        Path(__file__).parents[2] / "doover_config.json",
        "small_motor_control",
    )
