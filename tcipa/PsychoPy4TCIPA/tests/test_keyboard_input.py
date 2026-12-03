from tcipa_psychopy.keyboard_input import EventKeyboardInput, InputKey


class FakeWindow:
    def __init__(self):
        self.callback = None

    def callOnFlip(self, callback):
        self.callback = callback


class FakeClock:
    def __init__(self):
        self.reset_count = 0

    def reset(self):
        self.reset_count += 1

    def getTime(self):
        return .5


class FakeEventModule:
    def __init__(self):
        self.cleared = None

    def clearEvents(self, eventType=None):
        self.cleared = eventType

    def getKeys(self, keyList=None, timeStamped=None):
        assert keyList == ["j", "escape"]
        assert timeStamped is not None
        return [("j", .125), "escape"]


def test_linux_event_adapter_returns_plain_key_names_and_rts():
    adapter = EventKeyboardInput(FakeEventModule(), FakeClock())
    assert adapter.get_keys(["j", "escape"]) == [InputKey("j", .125), InputKey("escape", .5)]


def test_linux_event_adapter_clears_queue_and_resets_clock_on_flip():
    events, clock, window = FakeEventModule(), FakeClock(), FakeWindow()
    adapter = EventKeyboardInput(events, clock)
    adapter.reset_on_flip(window)
    assert events.cleared == "keyboard"
    window.callback()
    assert clock.reset_count == 1


def test_factory_uses_direct_event_backend(monkeypatch):
    import sys
    from types import SimpleNamespace
    from tcipa_psychopy.keyboard_input import create_keyboard_input

    event, clock = FakeEventModule(), FakeClock()
    monkeypatch.setitem(sys.modules, "psychopy", SimpleNamespace(
        core=SimpleNamespace(Clock=lambda: clock), event=event,
    ))
    adapter = create_keyboard_input()
    assert isinstance(adapter, EventKeyboardInput)
    assert adapter.event is event
    assert adapter.clock is clock
