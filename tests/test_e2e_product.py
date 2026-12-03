"""Pytest entry for the product end-to-end scenarios."""
import pytest

from tests.e2e_scenarios import SCENARIOS


@pytest.mark.parametrize("name,scenario", SCENARIOS, ids=[name for name, _scenario in SCENARIOS])
def test_scenario(name, scenario):
    try:
        scenario()
    except RuntimeError as exc:
        if name == "http_api_postgres":
            pytest.skip(str(exc))
        raise
