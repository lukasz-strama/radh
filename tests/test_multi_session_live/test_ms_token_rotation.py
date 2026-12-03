"""#123 / G13: rotacja wszystkich poświadczeń ról bez restartu backendu."""

import os
import signal
import time

import pytest

from helpers.multi_session_stack import ROLES, new_key


pytestmark = pytest.mark.live


def test_all_role_tokens_rotate_with_bounded_grace_and_no_global_outage(make_stack):
    stack = make_stack(nodes=False, env={"ROLE_TOKEN_GRACE_SECONDS": 3})
    nodes = {role: stack.node(role).register() for role in ROLES}
    backend_pid = stack.backend.pid
    assert stack.presence() == {role: {"online": True} for role in ROLES}

    for role in ROLES:
        old_node = nodes[role]
        old_token = old_node.token
        new_token = new_key()
        deadline = int(time.time()) + 2
        stack.previous_token_files[role].write_text(
            f"{old_token} {deadline}\n", encoding="ascii"
        )
        stack.token_files[role].write_text(new_token + "\n", encoding="ascii")
        os.kill(backend_pid, signal.SIGHUP)

        new_node = stack.node(role, new_token)
        new_node.instance = old_node.instance
        new_node.epoch = old_node.epoch
        stack.wait_for(new_node.discover, lambda response: response.status_code == 200)
        assert old_node.discover().status_code == 200
        assert stack.backend.pid == backend_pid
        assert stack.presence()[role]["online"] is True

        stack.wait_for(old_node.discover, lambda response: response.status_code == 401, timeout=5)
        assert new_node.discover().status_code == 200
        nodes[role] = new_node
        stack.tokens[role] = new_token

    assert stack.backend.pid == backend_pid
    assert stack.presence() == {role: {"online": True} for role in ROLES}
