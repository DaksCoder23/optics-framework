"""Press Element on an element whose first locator is stale, through a web source that polls for its element (#1654).

Today the step waits out the web lookup's element timeout on the stale locator before the fallback ladder tries the
next one. Once a later locator of the step is on the screen, the lookup stops waiting after a head start.
"""
from types import SimpleNamespace

import pytest

from optics_framework.api.keywords import build_keywords
from optics_framework.common import fallback, poll_wait, strategies
from optics_framework.common.base_factory import InstanceFallback
from optics_framework.common.config_handler import Config, ConfigHandler
from optics_framework.common.models import ElementData, ModuleData
from tests.units.fakes import Node, Phone, PhoneBuilder, PhoneSource

SIGN_IN = (60, 80)
TIMEOUT_S = 10.0


class PollingSource(PhoneSource):
    """A web page's find-element source: it polls for its element until the element timeout, like Playwright's. A node
    named in ``shows_at`` is on the page only from that second on."""

    polls_for_element = True

    def __init__(self, phone, driver, shows_at):
        super().__init__(phone, driver)
        self.shows_at = shows_at

    def _on_page(self, element):
        return poll_wait.time.now >= self.shows_at.get(element, 0.0)

    def locate(self, element, index=None):
        looks = poll_wait.Looks(0.25, poll_wait.time.monotonic() + TIMEOUT_S)
        while True:
            found = super().locate(element, index) if self._on_page(element) else None
            if found is not None or looks.over():
                return found

    def count(self, element):
        return int(self._on_page(element) and self.phone.find(element) is not None)


@pytest.fixture
def web(tmp_path, fake_time, monkeypatch):
    monkeypatch.setattr(poll_wait, "time", fake_time)

    def build(*nodes, setting=None, shows_at=None):
        phone = Phone(list(nodes))
        extra = {} if setting is None else {"next_locator_while_waiting": setting}
        config = Config(execution_output_path=str(tmp_path), **extra)
        builder = PhoneBuilder(phone, config)
        driver = builder._driver.instances[0]
        driver.event_sdk = SimpleNamespace(config_handler=ConfigHandler(config))  # where a source reads its session's config
        builder._source = InstanceFallback([PollingSource(phone, driver, shows_at or {})])
        session = SimpleNamespace(optics=builder, modules=ModuleData(modules={}), elements=ElementData(),
                                  config_handler=ConfigHandler(config))
        return phone, build_keywords(session).action_keyword

    return SimpleNamespace(build=build, clock=fake_time)


def press(action, *locators):
    """Press Element over the locators of one element, as the fallback ladder runs it."""
    def attempt(combo):
        fallback.bind_alternatives("element", locators)
        return action.press_element(combo[0])

    return fallback.run([list(locators)], attempt, "press_element")


def test_a_stale_first_locator_stops_waiting_once_the_next_one_shows(web):
    phone, action = web.build(Node("Sign in", SIGN_IN))

    press(action, "Old sign in", "Sign in")

    assert phone.taps == [SIGN_IN]
    assert web.clock.now < strategies.NEXT_LOCATOR_AFTER_S + 1


def test_the_first_locator_wins_when_both_show(web):
    phone, action = web.build(Node("Continue", (10, 10)), Node("Sign in", SIGN_IN))

    press(action, "Continue", "Sign in")

    assert phone.taps == [(10, 10)]


def test_a_first_locator_that_shows_within_the_head_start_still_wins(web):
    late = strategies.NEXT_LOCATOR_AFTER_S / 2
    phone, action = web.build(Node("Continue", (10, 10)), Node("Sign in", SIGN_IN), shows_at={"Continue": late})

    press(action, "Continue", "Sign in")

    assert phone.taps == [(10, 10)]


def test_a_later_locator_that_is_not_shown_does_not_end_the_wait(web):
    phone, action = web.build(Node("Sign in", SIGN_IN), shows_at={"Sign in": 4.0})

    press(action, "Old sign in", "Missing button", "Sign in")

    assert phone.taps == [SIGN_IN]
    assert web.clock.now >= 4.0  # no lookup stopped waiting before "Sign in" showed
    assert web.clock.now < TIMEOUT_S


def test_with_the_setting_off_the_step_waits_out_the_stale_locator_as_before(web):
    phone, action = web.build(Node("Sign in", SIGN_IN), setting=False)

    press(action, "Old sign in", "Sign in")

    assert phone.taps == [SIGN_IN]
    assert web.clock.now >= TIMEOUT_S
