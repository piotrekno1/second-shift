"""The runner deployment exposes only its narrow machine-to-machine API."""

from django.urls import path

from secondshift.runner.api import api
from secondshift.runner.views import agent_relay
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH
from secondshift.runner_protocol.relay import MODEL_PREFIX

# Agents call the relay at the gateway's own paths, so their configuration is
# the same whichever one answers.
urlpatterns = [
    path(AGENT_BROKER_PATH, agent_relay),
    path(f"{MODEL_PREFIX}<path:model_path>", agent_relay),
    path("", api.urls),
]
