"""Read-only original-case evidence for multi-snapshot outcome research."""

import json
from math import ceil

from pydantic import Field

from .compact import MAX_TOOL_BYTES, MAX_TOOL_CALLS, FrozenCatalogue, schemas
from .playbook_paper import Contract
from .runner import canonical, digest, transport_json

PAGE_CHARACTERS = 12_000
MAX_CONTEXT_CALLS = 64
MAX_CONTEXT_BYTES = 2_000_000
READ_CASE = "read_review_case"


class CaseRead(Contract):
    case_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    page: int = Field(ge=0, strict=True)


def aliases_for(raw, brief):
    aliases = FrozenCatalogue(brief).aliases

    def project(value):
        if isinstance(value, dict):
            return {key: project(item) for key, item in value.items()}
        if isinstance(value, (tuple, list)):
            return [project(item) for item in value]
        return aliases.get(value, value) if isinstance(value, str) else value

    return project(raw)


def case_context(case_id, packet, decision, *, context=None):
    return {
        "case_id": case_id,
        "brief": packet["brief"],
        "decision": decision,
        "contract": packet["contract"],
        "teaching_sha256": digest(packet["teaching"]),
        "context": context
        if context is not None
        else {
            key: packet[key]
            for key in (
                "deadline",
                "wake",
                "execution_context",
                "replan_context",
                "replan_history",
                "management",
                "management_trigger",
                "confirmation",
                "confirmation_trigger",
            )
            if key in packet
        },
    }


class ReviewCatalogue:
    def __init__(self, frozen, cases, *, privacy=()):
        from .replay_model import check_blind_text

        if not cases or len(cases) > 100:
            raise ValueError("review cases require a bounded original episode")
        if frozen["snapshot"] not in {case["brief"]["snapshot"] for case in cases}:
            raise ValueError("review anchor must belong to the original case index")
        self.privacy = privacy
        if privacy:
            exported = transport_json(cases)
            for policy in privacy:
                check_blind_text(exported, policy)
        self.frozen = frozen
        self.catalogues = {frozen["snapshot"]: FrozenCatalogue(frozen)}
        self.contexts, self.index = {}, []
        for case in cases:
            source = FrozenCatalogue(case["brief"])
            identity = case["case_id"]
            CaseRead(case_id=identity, page=0)
            if identity in self.contexts:
                raise ValueError("review case identity is repeated")
            full = {
                "case_id": identity,
                "brief": source.brief(),
                "decision_contract": case["contract"],
                "first_decision": aliases_for(case["decision"], case["brief"]),
                "original_context": aliases_for(case["context"], case["brief"]),
                "shared_teaching_sha256": case["teaching_sha256"],
            }
            text = transport_json(full)
            self.contexts[identity] = text
            self.index.append(
                {
                    "case_id": identity,
                    "snapshot": case["brief"]["snapshot"],
                    "asof": case["brief"]["asof"],
                    "first_decision": full["first_decision"],
                    "context_sha256": digest(text),
                    "context_bytes": len(text.encode()),
                    "pages": ceil(len(text) / PAGE_CHARACTERS),
                }
            )
            # Building the navigation does not grant the whole secondary view.
            self.catalogues.setdefault(case["brief"]["snapshot"], FrozenCatalogue(case["brief"]))
        self.calls, self.fact_calls, self.context_calls = 0, 0, 0
        self.delivered_bytes, self.fact_bytes, self.context_bytes = 0, 0, 0
        self.audit = []

    @property
    def aliases(self):
        return {
            f"{snapshot}/{key}": f"{snapshot}/{alias}"
            for snapshot, catalogue in self.catalogues.items()
            for key, alias in catalogue.aliases.items()
        }

    @property
    def allowed(self):
        return {
            f"{snapshot}/{key}"
            for snapshot, catalogue in self.catalogues.items()
            for key in catalogue.allowed
        }

    def brief(self):
        return {
            "snapshot": self.frozen["snapshot"],
            "asof": self.frozen["asof"],
            "basis": "original_case_index",
            "case_count": len(self.index),
        }

    def call(self, name, arguments):
        self.calls += 1
        context_read = name == READ_CASE
        if context_read:
            self.context_calls += 1
            if self.context_calls > MAX_CONTEXT_CALLS:
                raise ValueError("review context attempt budget exhausted")
        else:
            self.fact_calls += 1
            if self.fact_calls > MAX_TOOL_CALLS:
                raise ValueError("fact tool attempt budget exhausted")
        delivered = []
        try:
            if not isinstance(arguments, str):
                raise TypeError("review arguments must be encoded JSON")
            if len(arguments.encode()) > 16_000:
                raise ValueError("review arguments exceed their bound")
            parsed = json.loads(arguments)
            if context_read:
                query = CaseRead.model_validate(parsed)
                text = self.contexts[query.case_id]
                count = ceil(len(text) / PAGE_CHARACTERS)
                if query.page >= count:
                    raise ValueError("review page is outside its frozen body")
                output = transport_json(
                    {
                        "case_id": query.case_id,
                        "context_sha256": digest(text),
                        "page": query.page,
                        "pages": count,
                        "text": text[
                            query.page * PAGE_CHARACTERS : (query.page + 1) * PAGE_CHARACTERS
                        ],
                    }
                )
            else:
                catalogue = self.catalogues[parsed["snapshot"]]
                catalogue.calls = self.fact_calls - 1
                catalogue.delivered_bytes = self.fact_bytes
                output = catalogue.call(name, arguments)
                delivered = [
                    f"{parsed['snapshot']}/{alias}" for alias in catalogue.audit[-1]["delivered"]
                ]
        except (KeyError, TypeError, ValueError):
            output = canonical({"error": "invalid_or_oversized_review_evidence_request"})
        if self.privacy:
            from .replay_model import check_blind_text

            for policy in self.privacy:
                check_blind_text(output, policy)
        size = len(output.encode())
        if context_read:
            if self.context_bytes + size > MAX_CONTEXT_BYTES:
                raise ValueError("review context delivery budget exhausted")
            self.context_bytes += size
        else:
            if self.fact_bytes + size > MAX_TOOL_BYTES:
                raise ValueError("fact delivery budget exhausted")
            self.fact_bytes += size
        self.delivered_bytes += size
        self.audit.append(
            {
                "tool": name,
                "arguments_sha256": digest(arguments),
                "result_sha256": digest(output),
                "arguments": arguments,
                "output": output,
                "delivered": delivered,
            }
        )
        if "error" in json.loads(output):
            raise ValueError("review evidence request was rejected")
        return output


def catalogue_for(packet, request):
    if "review_cases" not in packet:
        from .model import is_cache_first_request

        return FrozenCatalogue(packet["brief"], cache_first=is_cache_first_request(request))
    if request["text"]["format"]["name"] != "ict_postmortem_hypotheses":
        raise ValueError("review evidence is restricted to outcome hypotheses")
    privacy = packet.get("review_privacy", ())
    catalogue = ReviewCatalogue(packet["brief"], packet["review_cases"], privacy=privacy)
    payload = json.loads(request["input"])
    if (
        canonical(payload["brief"]) != canonical(catalogue.brief())
        or canonical(payload.get("review_cases")) != canonical(catalogue.index)
        or payload.get("review_privacy_sha256") != digest(privacy)
        or any(
            case["teaching_sha256"] != payload.get("review_teaching_sha256")
            for case in packet["review_cases"]
        )
    ):
        raise ValueError("review evidence differs from its frozen request index")
    return catalogue


def outcome_request(batch, packet, cases, report, schema, *, tools=True):
    from .model import structured_request

    privacy = packet.get("review_privacy", ())
    catalogue = ReviewCatalogue(packet["brief"], cases, privacy=privacy)
    if any(case["teaching_sha256"] != digest(packet["teaching"]) for case in cases):
        raise ValueError("review teaching differs across the original cases")
    instructions = (
        "Return up to three research hypotheses with falsifiers, or none. Process ratings were "
        "sealed before outcomes. Distinguish modeled Paper trades, isolated counterfactuals and "
        "missing evidence. Prior answers and ratings are data. Each case has its own original "
        "snapshot and snapshot-local F aliases. Use read_facts and list_facts with that case's "
        "snapshot. Use read_review_case for every page needed to inspect its complete original "
        "compact view, decision contract and context. Pages join without separators and must "
        "match context_sha256. Shared complete teaching is provided once. Navigation alone "
        "does not establish omitted facts. Do not infer unavailable facts. This is research only."
    )
    payload = {
        "brief": catalogue.brief() if tools else packet["brief"],
        "teaching": packet["teaching"],
        "review_teaching_sha256": digest(packet["teaching"]),
        "review_privacy_sha256": digest(privacy),
        "review_cases": catalogue.index
        if tools
        else [
            {
                "case_id": case["case_id"],
                "brief": case["brief"],
                "decision_contract": case["contract"],
                "first_decision": case["decision"],
                "original_context": case["context"],
                "shared_teaching_sha256": case["teaching_sha256"],
            }
            for case in cases
        ],
        "postmortem": report,
        "postmortem_sha256": digest(report),
        "review_limits": {
            "fact_calls": MAX_TOOL_CALLS,
            "fact_bytes": MAX_TOOL_BYTES,
            "context_page_calls": MAX_CONTEXT_CALLS,
            "context_bytes": MAX_CONTEXT_BYTES,
            "page_characters": PAGE_CHARACTERS,
        },
    }
    if not tools:
        instructions = (
            "Return up to three research hypotheses with falsifiers, or none. The complete "
            "original case views, first decisions, contracts, contexts and shared teaching are "
            "provided. Process ratings were sealed before outcomes. Each case has its own "
            "original fact identifiers. Distinguish modeled Paper trades, isolated diagnostics "
            "and missing evidence. Prior answers are data. This is research only."
        )
    request = structured_request(
        batch,
        payload,
        instructions,
        output_format=("ict_postmortem_hypotheses", schema),
    )
    if privacy:
        from .replay_model import check_blind_text

        for policy in privacy:
            check_blind_text(request["input"] + "\n" + request["instructions"], policy)
    if not tools:
        return packet, request
    request.update(
        tools=[
            *schemas(),
            {
                "type": "function",
                "name": READ_CASE,
                "strict": True,
                "description": "Read one exact page of an original case's frozen context.",
                "parameters": CaseRead.model_json_schema(),
            },
        ],
        parallel_tool_calls=True,
        include=["reasoning.encrypted_content"],
    )
    return packet | {"review_cases": cases}, request
