"""RPM sensing from a hardware pulse counter, and its gauge."""

import pytest
from pydoover.docker.platform.platform_types import DIReading

from small_motor_control import rpm as rpm_module
from small_motor_control.app_config import SmallMotorControlConfig
from small_motor_control.app_tags import SmallMotorControlTags
from small_motor_control.app_ui import SmallMotorControlUI
from small_motor_control.rpm import RpmSensor


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 500.0

        def advance(self, seconds):
            self.now += seconds

    c = Clock()
    monkeypatch.setattr(rpm_module.time, "monotonic", lambda: c.now)
    return c


def counted(count):
    return DIReading(pin=1, value=False, pulse_count=count)


def test_uses_the_hardware_rate_when_there_is_one():
    sensor = RpmSensor(pulses_per_rev=1)
    assert sensor.update(DIReading(pin=1, value=True, pulse_rate_hz=40.0)) == 2400


def test_pulses_per_rev_scales_the_reading():
    sensor = RpmSensor(pulses_per_rev=60)
    reading = DIReading(pin=1, value=True, pulse_rate_hz=2400.0)
    assert sensor.update(reading) == 2400


def test_falls_back_to_the_change_in_pulse_count(clock):
    sensor = RpmSensor(pulses_per_rev=1)
    assert sensor.update(counted(1000)) is None  # nothing to compare with yet
    clock.advance(0.5)
    assert sensor.update(counted(1020)) == 2400


def test_an_unrefreshed_count_holds_the_last_reading(clock):
    sensor = RpmSensor(pulses_per_rev=1)
    sensor.update(counted(1000))
    clock.advance(0.5)
    sensor.update(counted(1020))
    clock.advance(0.5)
    assert sensor.update(counted(1020)) == 2400


def test_a_still_count_reads_as_stopped(clock):
    sensor = RpmSensor(pulses_per_rev=1)
    sensor.update(counted(1000))
    clock.advance(0.5)
    sensor.update(counted(1020))
    clock.advance(rpm_module.STOPPED_AFTER_SECS)
    assert sensor.update(counted(1020)) == 0

    # The long gap before the first new pulse is not a pulse period.
    clock.advance(600)
    assert sensor.update(counted(1021)) == 0
    clock.advance(0.5)
    assert sensor.update(counted(1041)) == 2400


def test_a_counter_reset_does_not_give_a_negative_speed(clock):
    sensor = RpmSensor(pulses_per_rev=1)
    sensor.update(counted(1000))
    clock.advance(0.5)
    sensor.update(counted(1020))
    clock.advance(0.5)
    assert sensor.update(counted(5)) == 2400
    clock.advance(0.5)
    assert sensor.update(counted(25)) == 2400


def test_no_counter_or_a_failed_read_gives_no_reading():
    sensor = RpmSensor(pulses_per_rev=1)
    assert sensor.update(DIReading(pin=1, value=True)) is None
    assert sensor.update(None) is None


async def gauge(**overrides):
    config = SmallMotorControlConfig()
    config._inject_deployment_config(overrides)
    ui = SmallMotorControlUI(config, SmallMotorControlTags, "small_motor_control_1")
    await ui.setup()
    return ui.rpm.to_dict()


@pytest.mark.asyncio
async def test_gauge_is_hidden_unless_enabled():
    assert (await gauge())["hidden"] is True
    assert (await gauge(rpm_enabled=True))["hidden"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("ranges", [{}, {"rpm_ranges": []}, {"rpm_ranges": None}])
async def test_gauge_has_default_ranges(ranges):
    element = await gauge(rpm_enabled=True, **ranges)
    assert element["form"] == "radialGauge"
    assert [(r["label"], r["min"], r["max"], r["colour"]) for r in element["ranges"]] == [
        ("Low", 0.0, 1000.0, "blue"),
        ("Normal", 1000.0, 3000.0, "green"),
        ("High", 3000.0, 4000.0, "red"),
    ]


@pytest.mark.asyncio
async def test_gauge_ranges_follow_config():
    element = await gauge(
        rpm_enabled=True,
        rpm_ranges=[
            {"label": "Rated", "min_val": 1500, "max_val": 2400, "colour": "green"},
            {"label": "Idle", "min_val": 0, "max_val": 1500, "colour": "blue"},
            {"label": "Blank"},
        ],
    )
    assert [(r["label"], r["min"], r["max"], r["colour"]) for r in element["ranges"]] == [
        ("Idle", 0.0, 1500.0, "blue"),
        ("Rated", 1500.0, 2400.0, "green"),
    ]
