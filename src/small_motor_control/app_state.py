import logging
import asyncio

from pydoover.state import StateMachine

log = logging.getLogger(__name__)

STATE_NAME_LOOKUP = {
    "ignition_off": "Off",
    "error": "Problem",
    "estopped": "E-Stopped",
    "ignition_manual_on": "Key On",
    "running_manual": "Running",
    "starting_user": "Starting",
    "running_user": "Running",
    "starting_auto": "Starting",
    "running_auto": "Running",
}

DEFAULT_ERROR = "Problem running engine. Most likely out of fuel"


class SmallMotorControlState:
    state: str

    error_timeout = 60 * 60 * 24 * 2  # 2 days

    @classmethod
    def build_states(cls, start_timeout: float = 30):
        return [
            {"name": "ignition_off"},
            {"name": "error", "timeout": cls.error_timeout, "on_timeout": "reset_error", "on_enter": "on_error", "on_exit": "clear_error"},
            {"name": "estopped"},
            {"name": "ignition_manual_on"},
            {"name": "running_manual"},
            ## These states are used when the user has pressed the start button
            {"name": "starting_user", "timeout": start_timeout, "on_timeout": "trigger_error"},
            {"name": "running_user"},
            ## These states are used when another system has requested the motor to run
            {"name": "starting_auto", "timeout": start_timeout, "on_timeout": "trigger_error"},
            {"name": "running_auto"},
        ]

    transitions = [
        {"trigger": "ignition_detected_on", "source": "ignition_off", "dest": "ignition_manual_on"},
        {"trigger": "ignition_detected_off", "source": ["ignition_manual_on", "running_manual"], "dest": "ignition_off"},
        {"trigger": "manual_start", "source": "ignition_manual_on", "dest": "running_manual"},
        {"trigger": "user_run_start", "source": ["ignition_off", "error"], "dest": "starting_user"},
        {"trigger": "user_has_started", "source": "starting_user", "dest": "running_user"},
        {"trigger": "auto_run_start", "source": "ignition_off", "dest": "starting_auto"},
        {"trigger": "auto_has_started", "source": "starting_auto", "dest": "running_auto"},
        {"trigger": "stop_motor", "source": ["starting_user", "running_user", "starting_auto", "running_auto"], "dest": "ignition_off"},
        {"trigger": "estop", "source": "*", "dest": "estopped"},
        {"trigger": "reset_estop", "source": "estopped", "dest": "ignition_off"},
        {"trigger": "set_error", "source": "*", "dest": "error"},
        {"trigger": "unset_error", "source": "error", "dest": "ignition_off"},
    ]

    def __init__(self, app, start_timeout: float = 30):
        self.app = app
        # The start window follows the configured crank timing.
        self.states = self.build_states(start_timeout)

        self.state_machine = StateMachine(
            states=self.states,
            transitions=self.transitions,
            model=self,
            initial="ignition_off",
            queued=True,
        )

    def set_start_timeout(self, start_timeout: float):
        """Change the start window. Applies from the next start."""
        for name in ("starting_user", "starting_auto"):
            self.state_machine.get_state(name).timeout = start_timeout

    def get_state_string(self):
        """
        Returns the display string of the current state.
        """
        ## Iterate through the states to find the one with "name" matching the current state
        for state in self.states:
            if state["name"] == self.state:
                return STATE_NAME_LOOKUP.get(state["name"], "...")
        return "..."

    async def spin_state(self): 
        last_state = None
        ## keep spinning until state has stabilised
        while last_state != self.state:
            last_state = self.state
            await self.evaluate_state()
            # log.info(f"State spin complete for {self.name} - {self.state}")

        log.info(f"State is: {self.state}")
        return self.state

    async def evaluate_state(self):
        s = self.state

        ## No matter what state, if the emergency stop is pressed, we go to estopped
        if self.app.last_estop_input:
            await self.estop()

        elif s == "estopped":
            if not self.app.last_estop_input:
                await self.reset_estop()

        elif s == "ignition_off":
            if self.app.manual_ignition_detected():
                await self.ignition_detected_on()
            elif self.app.check_start_command():
                await self.user_run_start()
            elif self.app.has_run_request():
                await self.auto_run_start()

        elif s == "error":
            if self.app.check_clear_error_command():
                await self.reset_error()
            elif self.app.check_start_command():
                await self.user_run_start()

        elif s == "ignition_manual_on":
            if not self.app.last_ignition_input:
                await self.ignition_detected_off()
            if self.app.get_io_is_running():
                await self.manual_start()

        elif s == "running_manual":
            if not self.app.last_ignition_input:
                await self.ignition_detected_off()
            elif not self.app.get_io_is_running():
                await self.ignition_detected_off()

        elif s == "starting_user":
            if self.app.get_io_is_running():
                await self.user_has_started()
            elif self.app.check_stop_command():
                await self.stop_motor()

        elif s == "running_user":
            if not self.app.get_io_is_running():
                await self.trigger_error(self.app.get_stopped_error())
            elif self.app.check_stop_command():
                await self.stop_motor()

        elif s == "starting_auto":
            if self.app.get_io_is_running():
                await self.auto_has_started()
            elif not self.app.has_run_request() or self.app.take_local_stop_press():
                await self.stop_motor()

        elif s == "running_auto":
            if not self.app.get_io_is_running():
                await self.trigger_error(self.app.get_stopped_error())
            elif not self.app.has_run_request() or self.app.take_local_stop_press():
                # A local Stop stops this run too. If the request is still
                # there the engine is started again, horn warning and all.
                await self.stop_motor()

    async def trigger_error(self, error: str = DEFAULT_ERROR):
        """
        Set the state to error.
        """
        log.error("Setting state to error : " + error)
        self.app.last_error = error
        if self.state != "error":
            await self.set_error()

    async def on_error(self):
        """
        Called when the state is set to error.
        """
        try:
            await self.app.notifications.engine_problem.send(self.app.last_error)
        except Exception as e:
            log.error(f"Failed to send error notification: {e}", exc_info=e)

    async def reset_error(self):
        """
        Reset the error state.
        """
        log.info("Resetting error state")
        if self.state == "error":
            await self.unset_error()
        self.clear_error()

    def clear_error(self):
        self.app.last_error = None