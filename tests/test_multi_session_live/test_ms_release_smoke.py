"""Nowe scenariusze smoke na rzeczywistym backendzie i węzłach."""

import pytest

from deploy.release import backend_epoch
from deploy.smoke import Client, verify_rsa, verify_signed

pytestmark = pytest.mark.live


def test_release_smoke_rsa_and_signed_dh(make_stack):
    stack = make_stack(nodes=False)
    stack.env_overrides["RADH_ALLOWED_ORIGINS"] = stack.url
    stack.env_overrides["RADH_LEGACY_API_ENABLED"] = "false"
    stack.restart_backend()
    stack.start_nodes()
    client = Client(stack.url)
    verify_rsa(client)
    verify_signed(client, backend_epoch(client), diagnostics=True)
