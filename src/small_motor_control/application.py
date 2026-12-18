import logging
import time

from pydoover.docker import Application
from pydoover import ui

from .app_config import (
    LOCAL_1_WIRE,
    LOCAL_2_WIRE,
    LOCAL_3_WIRE,
    LOCAL_NONE,
    PRE_CRANK_SECS,
    SmallMotorControlConfig,
)
from .local_control import (
    WAKE_PRESS_MAX_UPTIME_SECS,
    PressDetector,
    device_uptime_secs,
)
from .app_notifications import SmallMotorControlNotifications
from .app_state import DEFAULT_ERROR, SmallMotorControlState
from .app_tags import SmallMotorControlTags
from .app_ui import SmallMotorControlUI
from .rpm import RpmSensor

# Set up logging
log = logging.getLogger()

# After we drop our own ignition output the ignition input takes a moment to
# fall. Until it has had this long to settle, a high input is our own relay
# and not somebody turning the key.
IGNITION_RELEASE_SETTLE_SECS = 2

# After we stop the engine it keeps turning for a while. Only once it has had
# this long to come to rest is a turning engine one that we are not running.
SPIN_DOWN_SECS = 15

# States in which this app is starting or running the engine.
OWNED_STATES = ("starting_user", "running_user", "starting_auto", "running_auto")


class StartAttempt:

    def __init__(
        self,
        start_time: float,
        crank_secs: float = 6,
        crank_rest_secs: float = 6,
        crank_attempts: int = 2,
    ):
        self.start_time = start_time
        self.crank_secs = crank_secs
        self.crank_rest_secs = crank_rest_secs
        self.crank_attempts = crank_attempts

    def get_age(self) -> float:
        return time.time() - self.start_time

    def get_horn_state(self) -> bool:
        # Horn should be on for 3 seconds before start attempt
        if time.time() < self.start_time + 3:
            return True
        if time.time() < self.start_time + 6:
            return False
        if time.time() < self.start_time + 9:
            return True
        return False

    def get_ignition_state(self) -> bool:
        # Ignition should be on for 6 seconds before start attempt
        if time.time() < self.start_time + 8:
            return False
        return True

    def get_starter_state(self) -> bool:
        # After the horn warning: crank, rest, crank... for each attempt
        since_first_crank = time.time() - self.start_time - PRE_CRANK_SECS
        if since_first_crank < 0:
            return False
        cycle = self.crank_secs + self.crank_rest_secs
        attempt = int(since_first_crank // cycle)
        if attempt >= self.crank_attempts:
            return False
        return since_first_crank % cycle < self.crank_secs


class SmallMotorControlApplication(Application):
    config_cls = SmallMotorControlConfig
    tags_cls = SmallMotorControlTags
    ui_cls = SmallMotorControlUI
    notifications_cls = SmallMotorControlNotifications

    async def setup(self):
        self.started = time.time()
        self.state = SmallMotorControlState(
            self, start_timeout=self.config.start_timeout_secs
        )

        self.loop_target_period = 0.5  # seconds

        self.last_error = None

        self._last_estop_input = None
        self._last_ignition_input = None
        self._last_no_charge_input = None

        self._last_ignition_output = None
        self._last_starter_output = None
        self._last_horn_output = None
        self._last_stop_output = None
        self._ignition_released_at = None

        # Energise-to-stop only: when the current stop pulse began.
        self._stop_pulse_started_at = None
        self._was_estopped = False

        self.rpm_sensor = None
        self._applied_rpm_settings = None
        self._rpm_pin = None

        # Local start/stop controls (Local Start Mode).
        self._applied_local_settings = None
        self._local_wake_pin = None
        self.reset_local_inputs()
        # This loop's local Stop, however it was given. Taken once by a run
        # that an automatic request owns, so the request can start it again.
        self._local_stop_press = False
        # After a local Stop of an automatic run, the request waits for the
        # engine to actually stop before it may start it again.
        self._local_stop_settling = False
        # The press that woke the device, waiting for the first loop.
        self._wake_press = False
        # The UI has already read the config for itself by this point.
        await self.follow_config(republish_ui=False)

        self._last_io_is_running = None
        self._last_io_is_running_change = time.time()

        self.start_attempt: StartAttempt | None = None

        # UI commands. The button handlers set the pending flags at any time;
        # each loop takes them over as that loop's commands. A press that the
        # current state has no use for is dropped at the end of the loop, so it
        # cannot fire later (e.g. a Start pressed while e-stopped).
        self._pending_start_command = False
        self._pending_stop_command = False
        self._pending_clear_error_command = False
        self._start_command = False
        self._stop_command = False
        self._clear_error_command = False

        await self.update_inputs()
        await self.check_wake_press()

    async def main_loop(self):

        await self.follow_config()
        await self.update_inputs()

        self.take_pending_commands()
        await self.apply_local_control(self.state.state)
        state = await self.state.spin_state()

        await self.update_tags(state)

        ## Do different things based on the state
        if state in [
            "ignition_off",
            "ignition_manual_on",
            "running_manual",
            "estopped",
            "error",
        ]:
            self.start_attempt = None
            ignition, starter, horn = False, False, False

        elif state in ["starting_user", "starting_auto"] and self.rpm_signal_lost():
            # Without it a start cannot be seen, and the starter would be
            # cranked into an engine that may already be running.
            await self.state.trigger_error(
                "No RPM reading, so the engine cannot be started safely"
            )
            self.start_attempt = None
            ignition, starter, horn = False, False, False

        elif state in ["starting_user", "starting_auto"]:
            ## If we are starting, we need to set the ignition and starter based on the start attempt
            if self.start_attempt is None:
                self.start_attempt = StartAttempt(
                    time.time(),
                    crank_secs=float(self.config.crank_secs.value),
                    crank_rest_secs=float(self.config.crank_rest_secs.value),
                    crank_attempts=int(self.config.crank_attempts.value),
                )

            ignition = self.start_attempt.get_ignition_state()
            starter = self.start_attempt.get_starter_state()
            horn = self.start_attempt.get_horn_state()

        elif state in ["running_user", "running_auto"]:
            self.start_attempt = None
            ignition, starter, horn = True, False, False

        else:
            raise RuntimeError(f"Unhandled state: {state}")

        # Worked out before the ignition is written, from what it was.
        # Stop pressed on an engine we did not start (e.g. hand-started).
        stop_pressed = state == "ignition_off" and (
            self._stop_command or self._local_stop_press
        )
        stop = self.get_stop_solenoid_state(state, ignition, stop_pressed)

        await self.set_ignition(ignition)
        await self.set_starter(starter)
        await self.set_horn(horn)
        # Also when the mode has just been switched away mid-pulse, so the
        # solenoid is never left on.
        if self.config.energise_to_stop or self._last_stop_output:
            await self.set_stop_solenoid(stop)

    @ui.handler("start_now")
    async def on_start_now(self, ctx: ui.InteractionContext, _value):
        self._pending_start_command = True

    @ui.handler("stop_now")
    async def on_stop_now(self, ctx: ui.InteractionContext, _value):
        self._pending_stop_command = True

    @ui.handler("clear_error")
    async def on_clear_error(self, ctx: ui.InteractionContext, _value):
        self._pending_clear_error_command = True

    async def follow_config(self, republish_ui: bool = True):
        """Pick up config changes, which arrive without the app restarting."""
        # Takes effect from the next start; one in progress keeps its timing.
        self.state.set_start_timeout(self.config.start_timeout_secs)
        await self.follow_local_config()

        settings = self.config.rpm_settings
        if settings == self._applied_rpm_settings:
            return
        self._applied_rpm_settings = settings

        enabled = settings[0]
        if not enabled:
            self.rpm_sensor = None
            self._rpm_pin = None
        else:
            _, pin, pulses_per_rev, debounce_ms, _ = settings
            if self.rpm_sensor is None or pin != self._rpm_pin:
                self.rpm_sensor = RpmSensor(pulses_per_rev)
                self._rpm_pin = pin
            else:
                # Same sensor, so keep its readings: it is the running signal,
                # and a gap in it would stop a running engine.
                self.rpm_sensor.pulses_per_rev = pulses_per_rev
            await self.set_rpm_debounce(pin, debounce_ms)

        if republish_ui:
            await self.republish_ui()

    async def set_rpm_debounce(self, pin: int, debounce_ms: int):
        # Nothing sets this for us, and the default is long enough to filter
        # out pulses at engine speed.
        try:
            result = await self.platform_iface.set_di_config(
                pin, debounce_ms=debounce_ms
            )
        except Exception as e:
            result = None
            log.error(f"Error setting debounce on RPM pin {pin}: {e}", exc_info=e)
        if result is None:
            log.warning(
                f"Could not set a {debounce_ms} ms debounce on RPM pin {pin}; "
                "RPM may read low at speed"
            )

    def reset_local_inputs(self):
        """Forget the local inputs, so the next reading is a fresh baseline."""
        self._local_start_detector = PressDetector()
        self._local_stop_detector = PressDetector()
        self._local_input_level = None
        self._local_start_event = False
        self._local_stop_event = False
        self._local_stop_active = False
        self._local_run_rose = False
        self._local_run_fell = False

    async def follow_local_config(self):
        """Pick up a change of local start mode or of its inputs."""
        cfg = self.config
        mode = cfg.local_mode
        three_wire = mode == LOCAL_3_WIRE
        settings = (
            mode,
            cfg.local_input_pin,
            int(cfg.local_stop_pin.value) if three_wire else None,
            cfg.local_stop_is_nc if three_wire else None,
            cfg.local_stop_holds_off_auto,
        )
        previous = self._applied_local_settings
        if settings == previous:
            return
        self._applied_local_settings = settings
        self.reset_local_inputs()

        # Not at startup: a hold set before the device slept still stands.
        if previous is not None and not cfg.local_stop_holds_off_auto:
            await self.tags.local_stop_hold.set(False)

        # The start input wakes the device, so the controls work while it
        # sleeps. With no local mode, no input is touched.
        wake_pin = cfg.local_input_pin
        if self._local_wake_pin is not None and self._local_wake_pin != wake_pin:
            await self.set_wake_on_input(self._local_wake_pin, False)
        if wake_pin is not None:
            await self.set_wake_on_input(wake_pin, True)
        self._local_wake_pin = wake_pin

    async def set_wake_on_input(self, pin: int, wake: bool):
        try:
            result = await self.platform_iface.set_di_config(pin, wake_on_event=wake)
        except Exception as e:
            result = None
            log.error(f"Error setting wake-on-input for pin {pin}: {e}", exc_info=e)
        if result is None and wake:
            log.warning(
                f"Could not set input {pin} to wake the device; the local "
                "start control will not work while the device sleeps"
            )

    async def check_wake_press(self):
        """Treat the button press that woke the device as a press."""
        # A run switch needs nothing here: it is still on when we get going.
        if self.config.local_mode not in (LOCAL_1_WIRE, LOCAL_3_WIRE):
            return
        pin = self.config.local_input_pin
        try:
            reason = await self.platform_iface.fetch_wake_reason()
        except Exception as e:
            log.warning(f"Could not read why the device woke: {e}")
            return
        if reason != f"di_{pin}_event":
            return
        uptime = device_uptime_secs()
        if uptime is None or uptime > WAKE_PRESS_MAX_UPTIME_SECS:
            log.info(f"Woken by input {pin}, but too long ago to act on")
            return
        log.info(f"Woken by the local start button on input {pin}")
        self._wake_press = True

    async def update_local_inputs(self):
        self._local_start_event = False
        self._local_stop_event = False
        self._local_run_rose = False
        self._local_run_fell = False

        mode = self.config.local_mode
        if mode == LOCAL_NONE:
            return
        pins = [self.config.local_input_pin]
        if mode == LOCAL_3_WIRE:
            pins.append(int(self.config.local_stop_pin.value))

        try:
            readings = await self.platform_iface.fetch_di_readings(*pins)
        except Exception as e:
            readings = None
            log.error(f"Error reading the local control inputs: {e}", exc_info=e)
        if not readings or len(readings) != len(pins):
            # Ride through a failed read on what was last seen.
            return

        level = bool(readings[0].value)
        previous = self._local_input_level
        self._local_input_level = level
        if mode == LOCAL_2_WIRE:
            if previous is not None:
                self._local_run_rose = level and not previous
                self._local_run_fell = previous and not level
            return

        self._local_start_event = self._local_start_detector.update(
            level, readings[0].pulse_count
        )
        if mode == LOCAL_3_WIRE:
            stop_level = bool(readings[1].value)
            active = not stop_level if self.config.local_stop_is_nc else stop_level
            self._local_stop_active = active
            self._local_stop_event = self._local_stop_detector.update(
                active, readings[1].pulse_count
            )

    async def apply_local_control(self, state: str):
        """Turn this loop's local inputs into start and stop commands."""
        self._local_stop_press = False
        if (
            self._local_stop_settling
            and state == "ignition_off"
            and not self.get_io_is_running()
        ):
            self._local_stop_settling = False

        # A Start from the app also releases a local Stop's hold.
        if self._start_command and self.local_hold_active():
            await self.tags.local_stop_hold.set(False)
            if self.run_request_reason() is not None:
                # The automatic request takes the engine from here.
                self._start_command = False

        mode = self.config.local_mode
        if mode == LOCAL_NONE:
            return

        start_press = self._local_start_event or self._wake_press
        self._wake_press = False

        if mode == LOCAL_1_WIRE:
            if start_press:
                if state in OWNED_STATES or self.running_without_us(state):
                    self._local_stop_press = True
                else:
                    self.local_start(state)

        elif mode == LOCAL_2_WIRE:
            if self._local_run_rose and state == "error":
                # Switching off and on again retries after a problem.
                self._clear_error_command = True
            if self._local_run_fell:
                self._local_stop_press = True

        elif mode == LOCAL_3_WIRE:
            # Stop wins over a Start pressed with it.
            if self._local_stop_event or self._local_stop_active:
                if self._local_stop_event:
                    self._local_stop_press = True
                    if self.config.local_stop_holds_off_auto:
                        await self.tags.local_stop_hold.set(True)
            elif start_press:
                if self.local_hold_active():
                    await self.tags.local_stop_hold.set(False)
                self.local_start(state)

    def local_start(self, state: str):
        if self.running_without_us(state):
            return  # already running; never crank into it
        if state == "error":
            self._clear_error_command = True
        # With an automatic request waiting, the request owns the run, so the
        # engine still stops when the request ends.
        if not self.auto_request_active():
            self._start_command = True

    def local_run_request(self) -> bool:
        """Whether a 2-wire run switch is asking for the engine."""
        return (
            self.config.local_mode == LOCAL_2_WIRE
            and bool(self._local_input_level)
        )

    def local_stop_active(self) -> bool:
        """Whether a 3-wire Stop is being held (or its wire is broken)."""
        return self._local_stop_active

    def local_hold_active(self) -> bool:
        """Whether a local Stop is holding off automatic starts."""
        return (
            self.config.local_stop_holds_off_auto
            and bool(self.tags.local_stop_hold.get())
        )

    def auto_request_active(self) -> bool:
        """Whether another app's run request currently counts."""
        return self.run_request_reason() is not None and not self.local_hold_active()

    def take_local_stop_press(self) -> bool:
        pressed = self._local_stop_press
        self._local_stop_press = False
        if pressed:
            self._local_stop_settling = True
        return pressed

    async def check_can_shutdown(self) -> bool:
        # With local controls the device may have been woken just to run the
        # engine, so it must not go back to sleep with the engine in hand.
        if self.config.local_mode == LOCAL_NONE:
            return True
        return self.state.state not in OWNED_STATES and not self.local_run_request()

    async def republish_ui(self):
        """Show or hide the RPM gauge and redraw its bands."""
        try:
            await self.ui.setup()
            await self.update_channel_aggregate(
                "ui_state",
                {"state": {"children": {self.app_key: self.ui.to_schema()}}},
                max_age_secs=-1,
            )
        except Exception as e:
            log.error(f"Failed to republish the UI: {e}", exc_info=e)

    def take_pending_commands(self):
        # No awaits in here, so a handler cannot run part way through: a press
        # is either in this loop's commands or still pending for the next.
        self._start_command = self._pending_start_command
        self._stop_command = self._pending_stop_command
        self._clear_error_command = self._pending_clear_error_command
        self._pending_start_command = False
        self._pending_stop_command = False
        self._pending_clear_error_command = False

    async def update_inputs(self):
        # This is where you would read inputs from the device

        ## For getting either digital or analog inputs
        async def get_input(pin):
            # config integers can arrive as floats from JSON
            pin = int(pin)
            if pin > 3:
                return await self.platform_iface.fetch_ai(pin - 4)
            else:
                return await self.platform_iface.fetch_di(pin)

        self._last_estop_input = await get_input(self.config.estop_in_pin.value)
        self._last_ignition_input = await get_input(self.config.ignition_in_pin.value)
        if self.rpm_sensor is None:
            self._last_no_charge_input = await get_input(self.config.no_charge_in_pin.value)
        else:
            # RPM is the running signal, so the charge input is not needed.
            self._last_no_charge_input = None
            readings = await self.platform_iface.fetch_di_readings(
                int(self.config.rpm_pin.value)
            )
            self.rpm_sensor.update(readings[0] if readings else None)

        await self.update_local_inputs()

    async def update_tags(self, state: str):
        await self.tags.state.set(self.state.state)
        await self.tags.app_display_name.set(f"{self.app_display_name} - {self.state.get_state_string()}")

        await self.tags.ignition_on.set(self.last_ignition_input)
        await self.tags.is_running.set(self.get_io_is_running())
        rpm = None if self.rpm_sensor is None else self.rpm_sensor.rpm
        await self.tags.rpm.set(None if rpm is None else round(rpm))

        ## Show exactly one control surface, in priority order
        estopped = state == "estopped"
        errored = not estopped and state == "error"
        # Running, but not because of us: with a stop solenoid we can still
        # stop it, otherwise it is out of our hands like any manual run.
        unowned = self.running_without_us(state)
        can_stop_unowned = unowned and self.config.energise_to_stop
        manual = not estopped and not errored and (
            state in ["ignition_manual_on", "running_manual"]
            or (unowned and not can_stop_unowned)
        )
        # A run switch holds the engine on the same way another app does.
        auto = (
                not estopped and not errored and not manual
                and (self.auto_request_active() or self.local_run_request())
        )
        stoppable = (
                not estopped and not errored and not manual and not auto
                and (state in ["starting_user", "running_user"] or can_stop_unowned)
        )
        # A held local Stop blocks every start, so Start is not offered.
        startable = not (
            estopped or errored or manual or auto or stoppable
            or self.local_stop_active()
        )

        if self.local_stop_active():
            local_status = "Stop active - starting blocked"
        elif self.local_hold_active():
            local_status = "Stopped locally - automatic starts held off"
        elif self.local_run_request():
            local_status = "Run switch on"
        else:
            local_status = None
        await self.tags.local_status.set(local_status)
        await self.tags.local_status_hidden.set(local_status is None)

        await self.tags.estop_warning_hidden.set(not estopped)
        await self.tags.error_warning_hidden.set(not errored)
        await self.tags.clear_error_hidden.set(not errored)
        await self.tags.manual_mode_warning_hidden.set(not manual)
        await self.tags.auto_reason_hidden.set(
            not (auto and self.auto_request_active())
        )
        await self.tags.stop_now_hidden.set(not stoppable)
        await self.tags.start_now_hidden.set(not startable)

    def has_run_request(self) -> bool:
        if self.local_stop_active() or self._local_stop_settling:
            return False
        return self.auto_request_active() or self.local_run_request()

    def run_request_reason(self) -> str | None:
        return self.tags.run_request_reason.get()

    def manual_ignition_detected(self) -> bool:
        """Whether the ignition input is high because of the key, not us."""
        if not self.last_ignition_input:
            return False
        if self._last_ignition_output:
            return False
        if self._ignition_released_at is None:
            return True
        age = time.monotonic() - self._ignition_released_at
        return age >= IGNITION_RELEASE_SETTLE_SECS

    def get_stop_solenoid_state(
        self, state: str, ignition: bool, stop_pressed: bool = False
    ) -> bool:
        """Whether an energise-to-stop solenoid should be on this loop.

        A stop pulse starts when we stop holding the engine on, when Stop is
        pressed on an engine we did not start, and whenever the e-stop is
        pressed (which also stops an engine started on the key). It is cut
        short if the engine is being run again.
        """
        if not self.config.energise_to_stop:
            return False

        estopped = state == "estopped"
        if (
            (self._last_ignition_output and not ignition)
            or (estopped and not self._was_estopped)
            or stop_pressed
        ):
            self._stop_pulse_started_at = time.monotonic()
        self._was_estopped = estopped

        if ignition or self._stop_pulse_started_at is None:
            self._stop_pulse_started_at = None
            return False

        age = time.monotonic() - self._stop_pulse_started_at
        if age >= float(self.config.stop_pulse_secs.value):
            self._stop_pulse_started_at = None
            return False
        return True

    def check_start_command(self):
        # Set by the start_now button handler, or by a local start control
        return self._start_command and not self.local_stop_active()

    def check_stop_command(self):
        # Set by the stop_now button handler, or by a local stop control
        return (
            self._stop_command
            or self._local_stop_press
            or self.local_stop_active()
        )

    def check_clear_error_command(self):
        # Set by the clear_error button handler
        return self._clear_error_command

    def running_without_us(self, state: str) -> bool:
        """Whether the engine is running though we are not running it.

        Seen with an RPM sensor when the engine is started by hand, where
        there is no ignition input to say that somebody turned a key.
        """
        if state != "ignition_off" or not self.get_io_is_running():
            return False
        if self._ignition_released_at is None:
            return True
        return time.monotonic() - self._ignition_released_at > SPIN_DOWN_SECS

    def rpm_signal_lost(self) -> bool:
        return self.rpm_sensor is not None and self.rpm_sensor.lost

    def get_stopped_error(self) -> str:
        """Why an engine that was running no longer counts as running."""
        if self.rpm_signal_lost():
            return "Lost the RPM reading while the engine was running"
        return DEFAULT_ERROR

    def get_io_is_running(self, start_grace_period=2) -> bool:
        if self.rpm_sensor is not None:
            # With an RPM sensor, the engine turning is the running signal.
            rpm = self.rpm_sensor.recent_rpm()
            threshold = float(self.config.rpm_running_threshold.value)
            result = rpm is not None and rpm >= threshold
        elif self.last_ignition_input and not self.last_no_charge_input:
            result = True
        else:
            result = False

        if self._last_io_is_running != result:
            self._last_io_is_running_change = time.time()
        self._last_io_is_running = result

        if result and self.get_io_is_running_age() < start_grace_period:
            return False
        return result

    def get_io_is_running_age(self) -> float:
        if self._last_io_is_running_change is None:
            return 0
        return time.time() - self._last_io_is_running_change

    @property
    def last_estop_input(self):
        if self._last_estop_input is None:
            return False
        if isinstance(self._last_estop_input, bool):
            return self._last_estop_input
        return self._last_estop_input > 2

    @property
    def last_ignition_input(self):
        if self._last_ignition_input is None:
            return False
        if isinstance(self._last_ignition_input, bool):
            return self._last_ignition_input
        return self._last_ignition_input > 2

    @property
    def last_no_charge_input(self):
        if self._last_no_charge_input is None:
            return False
        if isinstance(self._last_no_charge_input, bool):
            return self._last_no_charge_input
        return self._last_no_charge_input > 2

    async def set_ignition(self, state: bool):
        pin = int(self.config.ignition_out_pin.value)
        log.debug(f"Setting ignition to {state} on pin {pin}")
        if state != self._last_ignition_output:
            if pin > 5:
                await self.platform_iface.set_ao(pin - 6, 100 if state else 0)
            else:
                await self.platform_iface.set_do(pin, state)
            if self._last_ignition_output and not state:
                self._ignition_released_at = time.monotonic()
        self._last_ignition_output = state

    async def set_stop_solenoid(self, state: bool):
        pin = int(self.config.stop_solenoid_pin.value)
        log.debug(f"Setting stop solenoid to {state} on pin {pin}")
        if state != self._last_stop_output:
            if pin > 5:
                await self.platform_iface.set_ao(pin - 6, 100 if state else 0)
            else:
                await self.platform_iface.set_do(pin, state)
        self._last_stop_output = state

    async def set_starter(self, state: bool):
        pin = int(self.config.starter_pin.value)
        log.debug(f"Setting starter to {state} on pin {pin}")
        if state != self._last_starter_output:
            if pin > 5:
                await self.platform_iface.set_ao(pin - 6, 100 if state else 0)
            else:
                await self.platform_iface.set_do(pin, state)
        self._last_starter_output = state

    async def set_horn(self, state: bool):
        pin = int(self.config.horn_pin.value)
        log.debug(f"Setting horn to {state} on pin {pin}")
        if state != self._last_horn_output:
            if pin > 5:
                await self.platform_iface.set_ao(pin - 6, 100 if state else 0)
            else:
                await self.platform_iface.set_do(pin, state)
        self._last_horn_output = state
