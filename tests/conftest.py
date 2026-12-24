import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
ROOT = pathlib.Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, socket_enabled):
    """Load the add-on from this repository and let the pretend lamps talk."""


@pytest.fixture
def hass_config_dir() -> str:
    return str(ROOT)
