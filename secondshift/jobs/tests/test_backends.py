from secondshift.runner_protocol.agents import AgentBackend


def test_each_backend_states_what_its_runs_can_do() -> None:
    # Changing one of these changes planning, prompts and run pages together.
    assert {
        backend: (
            backend.runs_in_worker,
            backend.starts_subagents,
            backend.limits_model_calls,
        )
        for backend in AgentBackend
    } == {
        AgentBackend.PYDANTIC: (True, True, True),
        AgentBackend.CLAUDE_CODE: (False, True, True),
        AgentBackend.CODEX: (False, False, False),
    }
