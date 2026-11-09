"""Forward trading policy reaches Direct and frozen roles without schema expansion."""
from __future__ import annotations

import copy

import pytest

from pa_agent.agent_runtime.knowledge_bundle import build_knowledge_bundle
from pa_agent.ai.pa_provider_contracts import schema_for_joint_stage2_draft
from pa_agent.ai.prompt_assembler import PromptAssembler, stage2_prompt_txt_files
from pa_agent.ai.router import route_strategy_files
from pa_agent.config.paths import PROMPT_DIR
from pa_agent.config.settings import PromptSettings
from tests.integration.conftest import VALID_STAGE1, make_frame


def _delivered(backend: str, joint: bool, *, full_library: bool = False) -> tuple[str, str]:
    stage1 = copy.deepcopy(VALID_STAGE1)
    stage1.update(cycle_position="trading_range", direction="neutral",
                  detected_patterns=["h2", "breakout_failure"])
    stage1["bar_analysis"]["always_in"] = "neutral"
    assembler = PromptAssembler(
        PROMPT_DIR,
        prompt_settings=PromptSettings(stage2_load_full_strategy_library=full_library),
    )
    frame = make_frame()
    strategies = route_strategy_files(stage1)
    if backend == "direct":
        messages = assembler.build_stage2_continuation(
            frame=frame, stage1_messages=[], stage1_reply_content="",
            stage1_json=stage1, strategy_files=strategies, experience_entries=[],
            use_prefix_chain=False, joint_stage2=joint,
        )
        return messages[0]["content"], messages[-1]["content"]
    modules, manifest = build_knowledge_bundle(
        prompt_dir=PROMPT_DIR,
        knowledge_ids=stage2_prompt_txt_files(
            strategies, direction="neutral", load_full_strategy_library=full_library,
        ),
        role="stage2", joint_stage2=joint,
    )
    assert all(item["loading_policy"] == "mandatory" for item in manifest["modules"])
    persona = modules["提示词大纲_人设与思维方式.txt"]
    policy = "".join(section["text"] for section in persona["sections"])
    knowledge = "\n".join(
        section["text"] for module in modules.values() for section in module["sections"]
    )
    protocol = assembler.build_stage2_agent_protocol(
        frame=frame, stage1_json=stage1, joint_stage2=joint,
        decision_stance="balanced", previous_record=None, enable_next_bar_prediction=False,
    )
    return policy, knowledge + "\n" + "\n".join(protocol["embedded_rules"])


@pytest.mark.parametrize("backend", ["direct", "codex"])
@pytest.mark.parametrize("joint", [False, True])
def test_neutral_boundary_permission_is_delivered_without_old_blanket_veto(backend, joint):
    policy, task = _delivered(backend, joint)
    for condition in ("cycle_position=trading_range", "direction=neutral",
                      "always_in=neutral", "上下边界", "二次入场", "失败突破",
                      "单次只选一侧", "MTR", "Barbwire"):
        assert condition in policy
    # These previously delivered absolute rules revoke the newly authorized path.
    for conflict in (
        "§2.4 答案为「否」（非 Always In）→ §9.0P 默认 **wait**",
        "`direction=neutral` 且非 AIL/AIS → wait",
        "neutral 按 §9.0P 既有例外；二次入场标签不替代资格，禁止双边边界方案",
        "若测试失败 → wait 或仅写 `breakout_failure` 诊断",
    ):
        assert conflict not in task
    assert "区间中部" in policy
    assert "不改写" in policy
    if not joint:
        assert "Host 已验收的 VPA 报告" not in policy + task


@pytest.mark.parametrize("backend", ["direct", "codex"])
def test_joint_disagreement_is_candidate_specific_in_existing_analysis_fields(backend):
    _, task = _delivered(backend, True)
    for effect in ("否定资格", "降低把握", "无关", "等待的代价"):
        assert effect in task
    assert "entry_reachability" in task and "selection_vs_wait" in task
    schema = schema_for_joint_stage2_draft()
    assert schema["properties"]["protocol_version"]["const"] == "pa_vpa_stage2_draft_v1"
    assert set(schema["properties"]["joint_analysis"]["properties"]) == {
        "support", "challenge", "selection_vs_wait", "entry_reachability",
        "target_barriers", "invalidation", "vpa_evidence_refs",
    }


def test_policy_remains_in_existing_persona_selection_for_both_stages():
    from pa_agent.ai.prompt_assembler import stage1_prompt_txt_files

    for role, ids in (("stage1", stage1_prompt_txt_files()),
                      ("stage2", stage2_prompt_txt_files())):
        modules, manifest = build_knowledge_bundle(
            prompt_dir=PROMPT_DIR, knowledge_ids=ids, role=role,
        )
        persona_id = "提示词大纲_人设与思维方式.txt"
        delivered = "".join(s["text"] for s in modules[persona_id]["sections"])
        assert "neutral 区间边界权限" in delivered
        entry = next(m for m in manifest["modules"] if m["knowledge_module_id"] == persona_id)
        assert entry["loading_policy"] == "mandatory"
        assert entry["source_sha256"]
    # Delivery stays role-specific; the diagnostic packet is not an execution prompt.
    messages = PromptAssembler(PROMPT_DIR).build_stage1(make_frame())
    assert "只评估 §1-§2" in messages[-1]["content"]


def test_single_policy_file_is_resolved_identically_and_missing_policy_fails_closed(tmp_path):
    from pa_agent.ai.product_policy import PERSONA, POLICY_FILE, POLICY_INCLUDE
    (tmp_path/PERSONA).write_text('<!-- knowledge: overview -->\n'+POLICY_INCLUDE, encoding='utf-8')
    with pytest.raises(OSError):
        PromptAssembler(tmp_path)._load(PERSONA)
    with pytest.raises(OSError):
        build_knowledge_bundle(prompt_dir=tmp_path, knowledge_ids=[PERSONA], role='stage1')
    (tmp_path/POLICY_FILE).write_text('唯一政策：保留合法候选与反证。', encoding='utf-8')
    direct = PromptAssembler(tmp_path)._load(PERSONA)
    modules, _ = build_knowledge_bundle(prompt_dir=tmp_path, knowledge_ids=[PERSONA], role='stage1')
    assert ''.join(s['text'] for s in modules[PERSONA]['sections']) == direct


@pytest.mark.parametrize("backend", ["direct", "codex"])
def test_joint_full_library_has_one_product_policy_without_price_only_revocations(backend):
    policy, delivered = _delivered(backend, True, full_library=True)
    assert "Host 已验收的 VPA 报告" in policy
    assert "neutral 区间边界权限" in policy
    for stale_rule in (
        "**PA Agent 硬约束**",
        "4. **不依赖成交量**：成交量不作为识别或下单必要条件。",
        "禁止仓位管理。不依赖成交量。",
        "**PA Agent 不依赖成交量**识别或决策",
        "**PA Agent 不依赖成交量**",
        "PA Agent 不依赖成交量",
    ):
        assert stale_rule not in delivered, stale_rule
    # Keep both directions and the actual Brooks examples, including context
    # that the current execution policy does not authorize as a new order.
    for concept in ("High 1/High 2", "Low 1/Low 2", "MTR", "SPS", "微型通道"):
        assert concept in delivered


@pytest.mark.parametrize("backend", ["direct", "codex"])
def test_price_only_full_library_keeps_its_own_role_and_single_product_policy(backend):
    policy, delivered = _delivered(backend, False, full_library=True)
    assert "只依赖 K 线与 EMA20" in policy
    assert "neutral 区间边界权限" in policy
    assert "Host 已验收的 VPA 报告" not in policy + delivered
    assert "**PA Agent 硬约束**" not in delivered
