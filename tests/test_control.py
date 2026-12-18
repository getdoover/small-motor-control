"""Tests for starting and stopping the engine and the UI command hand-off."""

import pytest
import pytest_asyncio
from pydoover.docker.platform.platform_types import DIReading

from small_motor_control import application
from small_motor_control.application import SmallMotorControlApplication


class FakePlatform:
    """Ignition input follows the ignition output, as it does when wired."""

    IGNITION_DO = 0
    STOP_DO = 1
    STARTER_AO = 0

    def __init__(self):
        self.do = {}
        self.ao = {}
        self.key_on = False
        self.charging = False
        self.rpm_reading = None
        self.di_config = {}
        # Local control inputs, by pin: level, and optionally a pulse count.
        self.di_level = {}
        self.di_count = {}
        self.wake_config = {}
        self.wake_reason = None

    @property
    def ignition_out(self):
        return bool(self.do.get(self.IGNITION_DO))

    @property
    def stop_out(self):
        return bool(self.do.get(self.STOP_DO))

    @property
    def starter_out(self):
        return bool(self.ao.get(self.STARTER_AO))

    async def fetch_di(self, pin):
        return False  # e-stop

    async def fetch_ai(self, pin):
        if pin == 0:  # ignition in
            return 12.0 if (self.ignition_out or self.key_on) else 0.0
        return 0.0 if self.charging else 12.0  # no-charge in

    async def fetch_di_readings(self, *pins):
        if any(pin in self.di_level for pin in pins):
            return [
                DIReading(
                    pin=pin,
                    value=self.di_level.get(pin, False),
                    pulse_count=self.di_count.get(pin),
                )
                for pin in pins
            ]
        return self.rpm_reading and [self.rpm_reading]

    async def set_di_config(self, pin, debounce_ms=None, wake_on_event=None):
        if debounce_ms is not None:
            self.di_config[pin] = debounce_ms
        if wake_on_event is not None:
            self.wake_config[pin] = wake_on_event
        return True

    async def fetch_wake_reason(self):
        return self.wake_reason

    async def set_do(self, pin, state):
        self.do[pin] = state

    async def set_ao(self, pin, value):
        self.ao[pin] = value


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1000.0

        def advance(self, seconds):
            self.now += seconds

    c = Clock()
    monkeypatch.setattr(application.time, "time", lambda: c.now)
    monkeypatch.setattr(application.time, "monotonic", lambda: c.now)
    return c


@pytest.fixture
def make_app(clock):
    async def make(platform=None, **config):
        app = SmallMotorControlApplication()
        app.platform_iface = platform or FakePlatform()
        app.published_ui = []

        async def update_channel_aggregate(channel, data, **kwargs):
            app.published_ui.append((channel, data))

        app.update_channel_aggregate = update_channel_aggregate
        app.config._inject_deployment_config(config)  # the rest at defaults
        await app.setup()
        return app

    return make


@pytest_asyncio.fixture
async def app(make_app):
    return await make_app()


async def loop(app):
    await app.main_loop()
    return app.state.state


async def run_engine(app, clock):
    await app.on_start_now(None, None)
    assert await loop(app) == "starting_user"
    clock.advance(9)  # past the horn, ignition now on
    await loop(app)
    app.platform_iface.charging = True
    await loop(app)
    clock.advance(3)  # past the running grace period
    assert await loop(app) == "running_user"


@pytest.mark.asyncio
async def test_stop_goes_to_off_not_manual(app, clock):
    await run_engine(app, clock)

    await app.on_stop_now(None, None)
    assert await loop(app) == "ignition_off"
    assert app.platform_iface.ignition_out is False

    app.platform_iface.charging = False
    for _ in range(10):
        clock.advance(0.5)
        assert await loop(app) == "ignition_off"


@pytest.mark.asyncio
async def test_key_left_on_after_stop_becomes_manual(app, clock):
    await run_engine(app, clock)
    app.platform_iface.key_on = True

    await app.on_stop_now(None, None)
    assert await loop(app) == "ignition_off"
    clock.advance(application.IGNITION_RELEASE_SETTLE_SECS + 0.5)
    assert await loop(app) in ("ignition_manual_on", "running_manual")


@pytest.mark.asyncio
async def test_key_on_at_startup_is_manual(app, clock):
    app.platform_iface.key_on = True
    assert await loop(app) == "ignition_manual_on"


@pytest.mark.asyncio
async def test_press_during_a_loop_is_kept_for_the_next(app, clock):
    assert await loop(app) == "ignition_off"

    app.take_pending_commands()
    await app.on_start_now(None, None)  # arrives while the loop is running
    await app.state.spin_state()
    assert app.state.state == "ignition_off"

    assert await loop(app) == "starting_user"


@pytest.mark.asyncio
async def test_unusable_press_is_dropped(app, clock):
    await run_engine(app, clock)

    # Start means nothing while running; it must not fire after the stop.
    await app.on_start_now(None, None)
    assert await loop(app) == "running_user"
    await app.on_stop_now(None, None)
    assert await loop(app) == "ignition_off"
    clock.advance(0.5)
    assert await loop(app) == "ignition_off"


async def crank_profile(app, clock, seconds):
    await app.on_start_now(None, None)
    on = []
    for second in range(seconds):
        if await loop(app) != "starting_user":
            break
        if app.platform_iface.starter_out:
            on.append(second)
        clock.advance(1)
    return on


@pytest.mark.asyncio
async def test_default_crank_timing_is_unchanged(app, clock):
    on = await crank_profile(app, clock, 40)
    assert on == [10, 11, 12, 13, 14, 15, 22, 23, 24, 25, 26, 27]
    assert app.config.start_timeout_secs == 30


@pytest.mark.asyncio
async def test_crank_timing_follows_config(make_app, clock):
    app = await make_app(crank_secs=3, crank_rest_secs=4, crank_attempts=3)
    on = await crank_profile(app, clock, 40)
    assert on == [10, 11, 12, 17, 18, 19, 24, 25, 26]
    # 10 s warning + 3 cranks of 3 s + 2 rests of 4 s + 2 s margin
    assert app.config.start_timeout_secs == 29


@pytest.mark.asyncio
async def test_energise_to_run_never_drives_the_stop_pin(app, clock):
    await run_engine(app, clock)
    await app.on_stop_now(None, None)
    await loop(app)
    assert FakePlatform.STOP_DO not in app.platform_iface.do


@pytest.mark.asyncio
async def test_energise_to_stop_pulses_the_stop_solenoid(make_app, clock):
    app = await make_app(stop_solenoid_mode="Energise to Stop", stop_pulse_secs=5)
    await run_engine(app, clock)
    assert app.platform_iface.stop_out is False

    await app.on_stop_now(None, None)
    assert await loop(app) == "ignition_off"
    assert app.platform_iface.ignition_out is False
    assert app.platform_iface.stop_out is True

    clock.advance(4)
    await loop(app)
    assert app.platform_iface.stop_out is True
    clock.advance(1.5)
    await loop(app)
    assert app.platform_iface.stop_out is False


@pytest.mark.asyncio
async def test_energise_to_stop_pulses_when_a_run_fails(make_app, clock):
    app = await make_app(stop_solenoid_mode="Energise to Stop")
    await run_engine(app, clock)

    app.platform_iface.charging = False  # engine died
    assert await loop(app) == "error"
    assert app.platform_iface.stop_out is True


@pytest.mark.asyncio
async def test_energise_to_stop_pulses_on_estop_in_manual(make_app, clock):
    app = await make_app(stop_solenoid_mode="Energise to Stop")
    app.platform_iface.key_on = True
    assert await loop(app) == "ignition_manual_on"
    assert app.platform_iface.stop_out is False

    app._last_estop_input = True

    async def estop_held():
        app._last_estop_input = True

    app.update_inputs = estop_held
    assert await loop(app) == "estopped"
    assert app.platform_iface.stop_out is True


@pytest.mark.asyncio
async def test_restart_ends_the_stop_pulse_before_cranking(make_app, clock):
    app = await make_app(stop_solenoid_mode="Energise to Stop", stop_pulse_secs=60)
    await run_engine(app, clock)
    await app.on_stop_now(None, None)
    await loop(app)
    assert app.platform_iface.stop_out is True

    app.platform_iface.charging = False
    clock.advance(1)
    await app.on_start_now(None, None)
    assert await loop(app) == "starting_user"
    for _ in range(30):
        clock.advance(0.5)
        await loop(app)
        if app.platform_iface.starter_out:
            break
    assert app.platform_iface.starter_out
    assert app.platform_iface.stop_out is False


@pytest.mark.asyncio
async def test_rpm_is_published_when_enabled(make_app, clock):
    app = await make_app(rpm_enabled=True, rpm_pin=2, rpm_pulses_per_rev=2)
    app.platform_iface.rpm_reading = DIReading(
        pin=2, value=True, pulse_count=100, pulse_rate_hz=80.0
    )
    await loop(app)
    assert app.tags.rpm.get() == 2400


@pytest.mark.asyncio
async def test_rpm_is_not_read_when_disabled(app, clock):
    app.platform_iface.rpm_reading = DIReading(pin=1, value=True, pulse_rate_hz=80.0)
    await loop(app)
    assert app.rpm_sensor is None
    assert app.tags.rpm.get() is None


def reconfigure(app, **config):
    """A config change arriving while the app runs, as pydoover delivers it."""
    app.config._inject_deployment_config(config)


@pytest.mark.asyncio
async def test_start_timeout_follows_a_live_config_change(app, clock):
    await loop(app)
    reconfigure(app, crank_secs=10, crank_attempts=3)
    await loop(app)

    machine = app.state.state_machine
    assert machine.get_state("starting_user").timeout == 54
    assert machine.get_state("starting_auto").timeout == 54


@pytest.mark.asyncio
async def test_rpm_can_be_enabled_without_a_restart(app, clock):
    await loop(app)
    assert app.published_ui == []

    reconfigure(app, rpm_enabled=True, rpm_pin=2)
    app.platform_iface.rpm_reading = DIReading(pin=2, value=True, pulse_rate_hz=40.0)
    await loop(app)

    assert app.tags.rpm.get() == 2400
    assert app.platform_iface.di_config == {2: 1}
    channel, data = app.published_ui[-1]
    assert channel == "ui_state"
    gauge = data["state"]["children"][app.app_key]["children"]["rpm"]
    assert gauge["hidden"] is False

    # Nothing changed, so nothing is set or published again.
    await loop(app)
    assert len(app.published_ui) == 1

    reconfigure(app, rpm_enabled=False)
    await loop(app)
    assert app.tags.rpm.get() is None
    assert app.published_ui[-1][1]["state"]["children"][app.app_key]["children"][
        "rpm"
    ]["hidden"] is True


@pytest.mark.asyncio
async def test_rpm_debounce_is_set_at_startup(make_app, clock):
    app = await make_app(rpm_enabled=True, rpm_pin=3, rpm_debounce_ms=0)
    assert app.platform_iface.di_config == {3: 0}
    assert app.published_ui == []


@pytest.mark.asyncio
async def test_switching_mode_mid_pulse_releases_the_stop_solenoid(make_app, clock):
    app = await make_app(stop_solenoid_mode="Energise to Stop", stop_pulse_secs=60)
    await run_engine(app, clock)
    await app.on_stop_now(None, None)
    await loop(app)
    assert app.platform_iface.stop_out is True

    reconfigure(app, stop_solenoid_mode="Energise to Run")
    clock.advance(0.5)
    await loop(app)
    assert app.platform_iface.stop_out is False


def turning(rpm):
    return DIReading(pin=1, value=True, pulse_rate_hz=rpm / 60)


async def run_engine_on_rpm(app, clock):
    """Start an engine that only ever reports RPM, never a charge signal."""
    app.platform_iface.rpm_reading = turning(0)
    await app.on_start_now(None, None)
    assert await loop(app) == "starting_user"
    clock.advance(11)  # cranking
    app.platform_iface.rpm_reading = turning(250)
    assert await loop(app) == "starting_user"
    app.platform_iface.rpm_reading = turning(1200)  # fired
    await loop(app)
    clock.advance(3)  # past the running grace period
    assert await loop(app) == "running_user"


@pytest.mark.asyncio
async def test_rpm_is_the_running_signal_when_enabled(make_app, clock):
    app = await make_app(rpm_enabled=True)
    await run_engine_on_rpm(app, clock)
    assert app.tags.is_running.get() is True

    app.platform_iface.rpm_reading = turning(0)  # engine died
    assert await loop(app) == "error"
    assert app.last_error == "Problem running engine. Most likely out of fuel"


@pytest.mark.asyncio
async def test_charge_signal_is_ignored_when_rpm_is_enabled(make_app, clock):
    app = await make_app(rpm_enabled=True)
    app.platform_iface.rpm_reading = turning(0)
    app.platform_iface.charging = True
    await app.on_start_now(None, None)
    await loop(app)
    clock.advance(9)  # ignition on, so the old signal would say running
    await loop(app)
    clock.advance(3)
    assert await loop(app) == "starting_user"


@pytest.mark.asyncio
async def test_running_threshold_follows_config(make_app, clock):
    app = await make_app(rpm_enabled=True, rpm_running_threshold=1500)
    app.platform_iface.rpm_reading = turning(1200)
    await app.on_start_now(None, None)
    await loop(app)
    clock.advance(3)
    assert await loop(app) == "starting_user"


@pytest.mark.asyncio
async def test_a_brief_rpm_dropout_does_not_stop_the_engine(make_app, clock):
    app = await make_app(rpm_enabled=True)
    await run_engine_on_rpm(app, clock)

    app.platform_iface.rpm_reading = None  # reads failing
    clock.advance(3)
    assert await loop(app) == "running_user"

    clock.advance(3)  # now too long to ride through
    assert await loop(app) == "error"
    assert app.last_error == "Lost the RPM reading while the engine was running"


@pytest.mark.asyncio
async def test_no_cranking_without_an_rpm_reading(make_app, clock):
    app = await make_app(rpm_enabled=True)
    clock.advance(10)  # the sensor has had its chance to read
    await app.on_start_now(None, None)
    await loop(app)
    assert await loop(app) == "error"
    assert "No RPM reading" in app.last_error
    assert app.platform_iface.starter_out is False


@pytest.mark.asyncio
async def test_editing_the_gauge_does_not_stop_a_running_engine(make_app, clock):
    app = await make_app(rpm_enabled=True)
    await run_engine_on_rpm(app, clock)

    # Only a pulse count from here on, which needs two readings to give a speed.
    app.platform_iface.rpm_reading = DIReading(pin=1, value=True, pulse_count=10)
    reconfigure(
        app,
        rpm_enabled=True,
        rpm_ranges=[{"label": "All", "min_val": 0, "max_val": 2400, "colour": "green"}],
    )
    assert await loop(app) == "running_user"
    assert len(app.published_ui) == 1


async def hand_start(app, clock):
    """Engine started by hand: turning, with no ignition input to show for it."""
    app.platform_iface.rpm_reading = turning(1200)
    await loop(app)
    clock.advance(3)  # past the running grace period
    assert await loop(app) == "ignition_off"
    assert app.tags.is_running.get() is True


def shown(app):
    names = ["start_now", "stop_now", "manual_mode_warning"]
    return {n for n in names if not getattr(app.tags, f"{n}_hidden").get()}


@pytest.mark.asyncio
async def test_stop_works_on_a_hand_started_engine(make_app, clock):
    app = await make_app(
        rpm_enabled=True, stop_solenoid_mode="Energise to Stop", stop_pulse_secs=5
    )
    await hand_start(app, clock)
    assert shown(app) == {"stop_now"}
    assert app.platform_iface.stop_out is False

    await app.on_stop_now(None, None)
    await loop(app)
    assert app.platform_iface.stop_out is True

    app.platform_iface.rpm_reading = turning(0)
    clock.advance(6)
    await loop(app)
    assert app.platform_iface.stop_out is False
    assert shown(app) == {"start_now"}


@pytest.mark.asyncio
async def test_hand_started_engine_we_cannot_stop_shows_as_manual(make_app, clock):
    app = await make_app(rpm_enabled=True)  # energise to run: nothing to pulse
    await hand_start(app, clock)
    assert shown(app) == {"manual_mode_warning"}


@pytest.mark.asyncio
async def test_spin_down_after_our_stop_is_not_a_hand_start(make_app, clock):
    app = await make_app(rpm_enabled=True)
    await run_engine_on_rpm(app, clock)

    await app.on_stop_now(None, None)
    assert await loop(app) == "ignition_off"
    clock.advance(5)  # still turning as it comes to rest
    await loop(app)
    assert shown(app) == {"start_now"}

    # Still turning long after: our stop did not take, so say so.
    clock.advance(application.SPIN_DOWN_SECS)
    await loop(app)
    assert shown(app) == {"manual_mode_warning"}
