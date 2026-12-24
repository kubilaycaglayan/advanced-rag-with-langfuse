"""Preserve full provider exchanges in experiment traces without changing requests."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from unittest.mock import patch

from app.models import agent
from app.observability import observation, update


@contextmanager
def full_provider_traces():
    active = ContextVar("distillation_provider_exchange", default=None)
    chat, record = agent._agent_chat, agent.record_request

    def request(payload, messages, settings, endpoint):
        record(payload, messages, settings, endpoint)
        update(active.get(), input=deepcopy(payload),
               metadata={"provider": settings.provider, "model": settings.model,
                         "endpoint": endpoint, "payload_capture": "complete"})

    def exchange(*args, **kwargs):
        with observation("provider exchange (complete request and response)",
                         metadata={"payload_capture": "complete", "affects_model_request": False}) as span:
            token = active.set(span)
            try:
                reply = chat(*args, **kwargs)
                update(span, output=deepcopy(reply))
                return reply
            finally:
                active.reset(token)

    with patch.object(agent, "record_request", request), patch.object(agent, "_agent_chat", exchange):
        yield
