"""The agent relay: the one thing agents reach on the runner."""

from django.http import Http404, HttpRequest, HttpResponse

from secondshift.runner.relay import call_limit, on_relay_port, relay_call


def agent_relay(request: HttpRequest, model_path: str = "") -> HttpResponse:
    """Take an agent's tool or model call and answer with the worker's answer.

    Served only on the relay port, and the runner API never is.
    """
    if not on_relay_port(request):
        raise Http404
    if request.method != "POST":
        return HttpResponse(status=405)
    path = request.path.removeprefix("/")
    token = request.headers.get("Authorization", "").removeprefix("Bearer ")
    # Read the stream: the runner's upload limit is far smaller than a call.
    body = request.read(call_limit(path) + 1)
    answer = relay_call(path, token, body, dict(request.headers))
    return HttpResponse(
        answer.body,
        status=answer.status,
        headers={"Content-Type": "application/json"} | title_case(answer.headers),
    )


def title_case(headers: dict[str, str]) -> dict[str, str]:
    """As Django names them, so an answer's content type replaces the default."""
    return {name.title(): value for name, value in headers.items()}
