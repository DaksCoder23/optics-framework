"""Press Element on an element whose first locator is stale, through a web source that polls for its element (#1654).

Today the step waits out the web lookup's element timeout on the stale locator before the fallback ladder tries the
next one. Once a later locator of the step is on the screen, the lookup stops waiting after a head start.
"""
from types import SimpleNamespace

import pytest

from optics_framework.api.keywords import build_keywords
from optics_framework.common import fallback, poll_wait
from optics_framework.common.base_factory import InstanceFallback
from optics_framework.common.config_handler import Config, ConfigHandler
from optics_framework.common.error import undefined_element
from optics_framework.common.models import ElementData, ModuleData
from optics_framework.common.strategies import NEXT_LOCATOR_AFTER_S as HEAD_START
from tests.units.fakes import Node, Phone, PhoneBuilder, PhoneSource

CONTINUE, SIGN_IN = (10, 10), (60, 80)
TIMEOUT_S = 10.0
NEVER = float("inf")
HIDDEN = "hidden"  # in the page from the start, but not shown


class PollingSource(PhoneSource):
    """A web page's find-element source: it polls for its element until the element timeout, like Selenium's. A node
    named in ``shows_at`` is on the page only from that second on, or is ``HIDDEN``: in the page but not shown, which
    the lookup still finds, as Selenium's does."""

    polls_for_element = True

    def __init__(self, phone, driver, shows_at):
        super().__init__(phone, driver)
        self.shows_at = shows_at

    def _on_page(self, element):
        at = self.shows_at.get(element, 0.0)
        return at == HIDDEN or poll_wait.time.now >= at

    def locate(self, element, index=None):
        looks = poll_wait.Looks(0.25, poll_wait.time.monotonic() + TIMEOUT_S)
        while True:
            found = super().locate(element, index) if self._on_page(element) else None
            if found is not None or looks.over():
                return found

    def check_elements(self, elements, visible=False):
        return [self._on_page(element) and not (visible and self.shows_at.get(element) == HIDDEN)
                and self.phone.find(element) is not None for element in elements]


@pytest.fixture
def web(tmp_path, fake_time, monkeypatch):
    monkeypatch.setattr(poll_wait, "time", fake_time)

    def build(setting, shows_at):
        phone = Phone([Node("Continue", CONTINUE), Node("Sign in", SIGN_IN)])
        extra = {} if setting is None else {"next_locator_while_waiting": setting}
        config = Config(execution_output_path=str(tmp_path), **extra)
        builder = PhoneBuilder(phone, config)
        driver = builder._driver.instances[0]
        driver.event_sdk = SimpleNamespace(config_handler=ConfigHandler(config))  # where a source reads its session's config
        builder._source = InstanceFallback([PollingSource(phone, driver, shows_at)])
        session = SimpleNamespace(optics=builder, modules=ModuleData(modules={}), elements=ElementData(),
                                  config_handler=ConfigHandler(config))
        return phone, build_keywords(session).action_keyword

    return SimpleNamespace(build=build, clock=fake_time)


def press(action, locators):
    """Press Element over the locators of one element, as the fallback ladder runs it. The step's candidates resolve
    when first read, as the runner binds them, and a ``${name}`` no elements file defines fails to resolve."""
    def resolve():
        for locator in locators:
            if locator.startswith("${"):
                raise undefined_element(locator[2:-1])
        return locators

    def attempt(combo):
        fallback.bind_alternatives("element", resolve)
        return action.press_element(combo[0])

    return fallback.run([list(locators)], attempt, "press_element")


@pytest.mark.parametrize(("locators", "shows_at", "setting", "pressed", "done_within"), [
    pytest.param(("Old sign in", "Sign in"), {}, None, SIGN_IN, (HEAD_START, HEAD_START + 1),
                 id="a stale first locator stops waiting once the next one shows"),
    pytest.param(("Continue", "Sign in"), {}, None, CONTINUE, (0, HEAD_START),
                 id="the first locator wins when both show"),
    pytest.param(("Continue", "Sign in"), {"Continue": HEAD_START / 2}, None, CONTINUE, (HEAD_START / 2, HEAD_START),
                 id="a first locator that shows within the head start wins"),
    pytest.param(("Continue", "Sign in"), {"Continue": 2.0, "Sign in": 4.0}, None, CONTINUE, (2.0, 4.0),
                 id="a first locator that shows after the head start wins while the next one is not there yet"),
    pytest.param(("Old sign in", "Missing button", "Sign in"), {"Sign in": 4.0}, None, SIGN_IN, (4.0, TIMEOUT_S),
                 id="a later locator that is not on the screen ends no wait"),
    pytest.param(("Continue", "text_only:Sign in"), {"Continue": 2.0}, None, CONTINUE, (2.0, TIMEOUT_S),
                 id="an OCR-only later locator ends no wait, though its text is on the page"),
    pytest.param(("Continue", "id:"), {}, None, CONTINUE, (0, HEAD_START),
                 id="a later id with no id does not stop the first lookup"),
    pytest.param(("Continue", "${missing}"), {"Continue": 2.0}, None, CONTINUE, (2.0, TIMEOUT_S),
                 id="a later locator that does not resolve ends no wait and does not stop the first lookup"),
    pytest.param(("Continue", "Sign in"), {"Continue": 2.0, "Sign in": HIDDEN}, None, CONTINUE, (2.0, TIMEOUT_S),
                 id="a later locator that is in the page but hidden ends no wait"),
    pytest.param(("Old sign in", "Sign in"), {}, False, SIGN_IN, (TIMEOUT_S, NEVER),
                 id="with the setting off the step waits out the stale locator as before"),
])
def test_a_step_stops_waiting_for_its_locator_only_once_a_later_one_shows(
    web, locators, shows_at, setting, pressed, done_within,
):
    phone, action = web.build(setting, shows_at)

    press(action, locators)

    assert phone.taps == [pressed]
    assert done_within[0] <= web.clock.now < done_within[1]
