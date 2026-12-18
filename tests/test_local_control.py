"""Tests for the local start/stop controls (Local Start Mode)."""

import pytest

from small_motor_control import application
from small_motor_control.local_control import PressDetector

from .test_control import FakePlatform, clock, loop, make_app  # noqa: F401

BUTTON = 2
STOP = 3


async def press(app, pin=BUTTON):
    """Press and release a normally open button, one loop each."""
    app.platform_iface.di_level[pin] = True
    await loop(app)
    app.platform_iface.di_level[pin] = False
    return await loop(app)


async def press_stop(app):
    """Press and release a normally closed Stop button."""
    app.platform_iface.di_level[STOP] = False
    await loop(app)
    app.platform_iface.di_level[STOP] = True
    return await loop(app)


async def fire(app, clock, expect):
    """Carry a start that is under way through to a running engine."""
    clock.advance(9)
    await loop(app)
    app.platform_iface.charging = True
    await loop(app)
    clock.advance(3)
    assert await loop(app) == expect


def _levels(levels):
    p = FakePlatform()
    p.di_level.update(levels)
    return p


async def one_wire(make_app):
    return await make_app(
        platform=_levels({BUTTON: False}), local_start_mode="1-Wire"
    )


async def three_wire(make_app, **config):
    return await make_app(
        platform=_levels({BUTTON: False, STOP: True}),
        local_start_mode="3-Wire",
        **config,
    )


async def two_wire(make_app, on=False):
    return await make_app(
        platform=_levels({BUTTON: on}), local_start_mode="2-Wire"
    )


# --- no local mode -------------------------------------------------------


@pytest.mark.asyncio
async def test_no_local_mode_touches_no_inputs(make_app, clock):
    p = _levels({BUTTON: True})
    app = await make_app(platform=p)
    assert await loop(app) == "ignition_off"
    p.di_level[BUTTON] = False
    await loop(app)
    p.di_level[BUTTON] = True
    assert await loop(app) == "ignition_off"
    assert p.wake_config == {}
    assert await app.check_can_shutdown() is True


# --- press detection -----------------------------------------------------


def test_press_seen_from_the_level():
    d = PressDetector()
    assert d.update(False, 5) is False
    assert d.update(True, 6) is True
    assert d.update(True, 6) is False  # held
    assert d.update(False, 6) is False  # released


def test_quick_press_seen_from_the_pulse_count():
    d = PressDetector()
    d.update(False, 5)
    assert d.update(False, 6) is True
    assert d.update(False, 6) is False


def test_button_held_at_startup_is_not_a_press():
    d = PressDetector()
    assert d.update(True, 5) is False
    assert d.update(True, 5) is False


def test_count_reset_is_not_a_press():
    d = PressDetector()
    d.update(False, 500)
    assert d.update(False, 0) is False


# --- 1-wire --------------------------------------------------------------


@pytest.mark.asyncio
async def test_one_wire_press_starts_and_press_again_stops(make_app, clock):
    app = await one_wire(make_app)
    assert app.platform_iface.wake_config == {BUTTON: True}

    assert await press(app) == "starting_user"
    await fire(app, clock, "running_user")

    assert await press(app) == "ignition_off"
    assert app.platform_iface.ignition_out is False
    clock.advance(5)
    assert await loop(app) == "ignition_off"


@pytest.mark.asyncio
async def test_one_wire_press_cancels_a_start(make_app, clock):
    app = await one_wire(make_app)
    await press(app)
    clock.advance(3)
    assert await press(app) == "ignition_off"


@pytest.mark.asyncio
async def test_one_wire_quick_press_between_loops_starts(make_app, clock):
    p = _levels({BUTTON: False})
    p.di_count[BUTTON] = 10
    app = await make_app(platform=p, local_start_mode="1-Wire")
    await loop(app)
    p.di_count[BUTTON] = 11  # pressed and released between two reads
    assert await loop(app) == "starting_user"


@pytest.mark.asyncio
async def test_one_wire_press_does_nothing_when_estopped(make_app, clock):
    app = await one_wire(make_app)

    async def estop_pressed(pin):
        return True

    app.platform_iface.fetch_di = estop_pressed
    assert await press(app) == "estopped"

    async def estop_released(pin):
        return False

    app.platform_iface.fetch_di = estop_released
    assert await loop(app) == "ignition_off"
    clock.advance(1)
    assert await loop(app) == "ignition_off"  # the press did not linger


@pytest.mark.asyncio
async def test_one_wire_press_retries_after_a_problem(make_app, clock):
    app = await one_wire(make_app)
    await press(app)
    clock.advance(31)
    await app.state.trigger_error()
    assert await loop(app) == "error"
    assert await press(app) == "starting_user"


@pytest.mark.asyncio
async def test_one_wire_stop_of_an_automatic_run_restarts_it(make_app, clock):
    app = await one_wire(make_app)
    await app.tags.run_request_reason.set("Irrigating")
    assert await loop(app) == "starting_auto"
    await fire(app, clock, "running_auto")

    # Stopped, then the request starts it again with a fresh horn warning.
    app.platform_iface.di_level[BUTTON] = True
    assert await loop(app) == "ignition_off"
    assert app.platform_iface.ignition_out is False
    app.platform_iface.di_level[BUTTON] = False
    assert await loop(app) == "starting_auto"
    assert app.platform_iface.ignition_out is False
    assert app.start_attempt.get_age() == 0


@pytest.mark.asyncio
async def test_wake_press_starts_the_engine(make_app, clock, monkeypatch):
    monkeypatch.setattr(application, "device_uptime_secs", lambda: 70.0)
    p = _levels({BUTTON: False})
    p.wake_reason = f"di_{BUTTON}_event"
    app = await make_app(platform=p, local_start_mode="1-Wire")
    assert await loop(app) == "starting_user"


@pytest.mark.asyncio
async def test_old_wake_press_is_not_replayed(make_app, clock, monkeypatch):
    monkeypatch.setattr(application, "device_uptime_secs", lambda: 4000.0)
    p = _levels({BUTTON: False})
    p.wake_reason = f"di_{BUTTON}_event"
    app = await make_app(platform=p, local_start_mode="1-Wire")
    assert await loop(app) == "ignition_off"


@pytest.mark.asyncio
async def test_other_wake_reasons_do_not_start(make_app, clock, monkeypatch):
    monkeypatch.setattr(application, "device_uptime_secs", lambda: 70.0)
    p = _levels({BUTTON: False})
    p.wake_reason = "scheduled"
    app = await make_app(platform=p, local_start_mode="1-Wire")
    assert await loop(app) == "ignition_off"


@pytest.mark.asyncio
async def test_device_stays_awake_while_running(make_app, clock):
    app = await one_wire(make_app)
    assert await app.check_can_shutdown() is True
    await press(app)
    assert await app.check_can_shutdown() is False
    await press(app)
    assert await app.check_can_shutdown() is True


# --- 2-wire --------------------------------------------------------------


@pytest.mark.asyncio
async def test_two_wire_runs_while_the_switch_is_on(make_app, clock):
    app = await two_wire(make_app)
    assert await loop(app) == "ignition_off"

    app.platform_iface.di_level[BUTTON] = True
    assert await loop(app) == "starting_auto"
    await fire(app, clock, "running_auto")
    assert app.tags.local_status.get() == "Run switch on"
    assert app.tags.start_now_hidden.get() is True
    assert await app.check_can_shutdown() is False

    app.platform_iface.di_level[BUTTON] = False
    assert await loop(app) == "ignition_off"
    assert app.tags.local_status_hidden.get() is True


@pytest.mark.asyncio
async def test_two_wire_switch_on_at_startup_runs(make_app, clock):
    # As it is after the switch has woken the device.
    app = await two_wire(make_app, on=True)
    assert await loop(app) == "starting_auto"


@pytest.mark.asyncio
async def test_two_wire_switch_off_stops_an_app_started_run(make_app, clock):
    app = await two_wire(make_app)
    await app.on_start_now(None, None)
    assert await loop(app) == "starting_user"
    await fire(app, clock, "running_user")

    app.platform_iface.di_level[BUTTON] = True
    assert await loop(app) == "running_user"
    app.platform_iface.di_level[BUTTON] = False
    assert await loop(app) == "ignition_off"


@pytest.mark.asyncio
async def test_two_wire_off_and_on_retries_after_a_problem(make_app, clock):
    app = await two_wire(make_app, on=True)
    await loop(app)
    await app.state.trigger_error()
    assert await loop(app) == "error"
    clock.advance(5)
    assert await loop(app) == "error"  # no retry by itself

    app.platform_iface.di_level[BUTTON] = False
    await loop(app)
    app.platform_iface.di_level[BUTTON] = True
    assert await loop(app) == "starting_auto"


# --- 3-wire --------------------------------------------------------------


@pytest.mark.asyncio
async def test_three_wire_start_and_stop(make_app, clock):
    app = await three_wire(make_app)
    assert app.platform_iface.wake_config == {BUTTON: True}

    assert await press(app) == "starting_user"
    await fire(app, clock, "running_user")
    # Start again does nothing to a running engine.
    assert await press(app) == "running_user"

    app.platform_iface.di_level[STOP] = False
    assert await loop(app) == "ignition_off"
    app.platform_iface.di_level[STOP] = True
    assert await loop(app) == "ignition_off"


@pytest.mark.asyncio
async def test_three_wire_stop_wins_over_start(make_app, clock):
    app = await three_wire(make_app)
    app.platform_iface.di_level[STOP] = False
    assert await press(app) == "ignition_off"
    assert app.tags.local_status.get() == "Stop active - starting blocked"
    assert app.tags.start_now_hidden.get() is True

    # Also blocks a start from the app, and an automatic one.
    await app.on_start_now(None, None)
    assert await loop(app) == "ignition_off"
    await app.tags.run_request_reason.set("Irrigating")
    assert await loop(app) == "ignition_off"

    app.platform_iface.di_level[STOP] = True
    assert await loop(app) == "starting_auto"


@pytest.mark.asyncio
async def test_three_wire_broken_stop_wire_at_startup_blocks_starts(make_app, clock):
    app = await make_app(
        platform=_levels({BUTTON: False, STOP: False}), local_start_mode="3-Wire"
    )
    assert await press(app) == "ignition_off"


@pytest.mark.asyncio
async def test_three_wire_normally_open_stop(make_app, clock):
    app = await make_app(
        platform=_levels({BUTTON: False, STOP: False}),
        local_start_mode="3-Wire",
        local_stop_contact="Normally Open",
    )
    assert await press(app) == "starting_user"
    assert await press(app, STOP) == "ignition_off"


@pytest.mark.asyncio
async def test_three_wire_stop_allows_automatic_override_by_default(make_app, clock):
    app = await three_wire(make_app)
    await app.tags.run_request_reason.set("Irrigating")
    assert await loop(app) == "starting_auto"
    await fire(app, clock, "running_auto")

    app.platform_iface.di_level[STOP] = False
    assert await loop(app) == "ignition_off"
    assert app.platform_iface.ignition_out is False
    app.platform_iface.di_level[STOP] = True
    assert await loop(app) == "starting_auto"
    assert app.tags.local_stop_hold.get() is False


@pytest.mark.asyncio
async def test_three_wire_quick_stop_still_stops_an_automatic_run(make_app, clock):
    p = _levels({BUTTON: False, STOP: True})
    p.di_count[STOP] = 3
    app = await make_app(platform=p, local_start_mode="3-Wire")
    await app.tags.run_request_reason.set("Irrigating")
    assert await loop(app) == "starting_auto"
    await fire(app, clock, "running_auto")

    p.di_count[STOP] = 4  # pressed and released between two reads
    assert await loop(app) == "ignition_off"
    assert p.ignition_out is False
    assert await loop(app) == "starting_auto"


@pytest.mark.asyncio
async def test_three_wire_stop_can_hold_off_automatic_starts(make_app, clock):
    app = await three_wire(
        make_app, local_stop_auto_mode="Hold Off Automatic Starts"
    )
    await app.tags.run_request_reason.set("Irrigating")
    assert await loop(app) == "starting_auto"
    await fire(app, clock, "running_auto")

    assert await press_stop(app) == "ignition_off"
    clock.advance(60)
    assert await loop(app) == "ignition_off"
    assert app.tags.local_status.get() == (
        "Stopped locally - automatic starts held off"
    )
    assert app.tags.start_now_hidden.get() is False
    assert app.tags.auto_reason_hidden.get() is True

    # Local Start lets the automatic request have the engine back.
    assert await press(app) == "starting_auto"
    assert app.tags.local_stop_hold.get() is False


@pytest.mark.asyncio
async def test_start_in_the_app_releases_a_local_hold(make_app, clock):
    app = await three_wire(
        make_app, local_stop_auto_mode="Hold Off Automatic Starts"
    )
    await app.tags.run_request_reason.set("Irrigating")
    await loop(app)
    assert await press_stop(app) == "ignition_off"

    await app.on_start_now(None, None)
    assert await loop(app) == "starting_auto"


@pytest.mark.asyncio
async def test_held_off_engine_starts_locally_without_a_request(make_app, clock):
    app = await three_wire(
        make_app, local_stop_auto_mode="Hold Off Automatic Starts"
    )
    assert await press_stop(app) == "ignition_off"
    assert app.tags.local_stop_hold.get() is True
    assert await press(app) == "starting_user"
    assert app.tags.local_stop_hold.get() is False


@pytest.mark.asyncio
async def test_local_mode_can_be_changed_without_a_restart(make_app, clock):
    p = _levels({BUTTON: False, STOP: True})
    app = await make_app(platform=p, local_start_mode="1-Wire")
    await loop(app)
    app.config._inject_deployment_config({"local_start_mode": "None"})
    await loop(app)
    assert p.wake_config == {BUTTON: False}
    assert await press(app) == "ignition_off"
