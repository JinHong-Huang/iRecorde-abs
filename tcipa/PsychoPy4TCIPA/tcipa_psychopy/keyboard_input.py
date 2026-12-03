from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class InputKey:
    name: str
    rt: float | None


class EventKeyboardInput:
    """Linux adapter that reads PsychoPy's event queue without Keyboard's broken event wrapper."""

    backend_name = "event-direct"

    def __init__(self, event_module, clock):
        self.event = event_module
        self.clock = clock

    def clear_events(self) -> None:
        self.event.clearEvents(eventType="keyboard")

    def reset_on_flip(self, window) -> None:
        self.clear_events()
        window.callOnFlip(self.clock.reset)

    def get_keys(self, key_list: list[str]) -> list[InputKey]:
        events = self.event.getKeys(keyList=key_list, timeStamped=self.clock)
        keys = []
        for item in events:
            if isinstance(item, str):
                keys.append(InputKey(item, float(self.clock.getTime())))
            else:
                name, rt = item[0], item[-1]
                keys.append(InputKey(str(name), float(rt)))
        return keys


def create_keyboard_input():
    from psychopy import core, event

    return EventKeyboardInput(event, core.Clock())
