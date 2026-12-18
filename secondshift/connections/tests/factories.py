from typing import Any

from secondshift.connections.execution import choose_execution
from secondshift.connections.models import Connection
from secondshift.workspaces.models import Workspace

MODEL = "claude-opus-5-5"


def connect_model(workspace: Workspace, **fields: Any) -> Connection:
    """A connected Anthropic model that the workspace runs jobs on."""
    values: dict[str, Any] = {
        "provider": Connection.Provider.ANTHROPIC,
        "kind": Connection.Kind.MODEL,
        "display_name": "Anthropic",
        "status": Connection.Status.CONNECTED,
        "allowed_models": [MODEL],
        "default_model": MODEL,
    }
    model = Connection.objects.create(workspace=workspace, **(values | fields))
    choose_execution(workspace, model=model)
    return model
