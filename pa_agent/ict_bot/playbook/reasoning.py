"""Responses reasoning configuration shared by forward, replay and diagnostics."""

from typing import Literal

from pydantic import TypeAdapter, model_serializer

from .cli_transport import CliTransport
from .playbook_paper import Contract

Effort = Literal["provider_default", "none", "minimal", "low", "medium", "high", "xhigh", "max"]


def effort_for(profile):
    return TypeAdapter(Effort).validate_python(profile.get("reasoning_effort", "provider_default"))


class ReasonedContract(Contract):
    reasoning_effort: Effort = "provider_default"
    transport: CliTransport | None = None

    @model_serializer(mode="wrap")
    def compatible_dump(self, handler):
        value = handler(self)
        if self.reasoning_effort == "provider_default":
            value.pop("reasoning_effort", None)
        if self.transport is None:
            value.pop("transport", None)
        return value


def request_options(batch):
    effort = effort_for(
        {"reasoning_effort": getattr(batch, "reasoning_effort", "provider_default")}
    )
    return {} if effort == "provider_default" else {"reasoning": {"effort": effort}}
