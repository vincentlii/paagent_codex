"""Build the source-referenced research catalogue; never edit a knowledge release."""
# Chinese editorial strings intentionally retain their original punctuation.
# ruff: noqa: RUF001

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "knowledge_base/releases/0.5.0-experience-and-claim-boundaries"
COURSE = "source_snapshot/source_archive/courses/"


def rows(name):
    return [json.loads(line) for line in (SOURCE / name).read_text(encoding="utf-8").splitlines()]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def span(lesson, start, end):
    return [f"{lesson}-K{i:02}" for i in range(start, end + 1)]


def case_span(lesson, start, end):
    return [f"{lesson}-C{i:02}" for i in range(start, end + 1)]


def make_catalog():
    units = {u["id"]: u for u in rows(COURSE + "knowledge.jsonl")}
    cases = rows(COURSE + "cases.jsonl")
    claims = rows("ambiguity/claim_boundaries.jsonl")
    concepts = {c["id"]: c for c in rows("source_snapshot/unified/concepts.jsonl")}
    prior = {c["id"]: c for c in rows("experience/case_coverage.jsonl")}
    common_concepts = [f"ICT-C{i:02}" for i in range(1, 21)]
    common_units = ["AF06-K01", "AF07-K01", "AF07-K05", "AF12-K01", "AF12-K19",
                    "AP11-K14", "AP12-K01", "AP14-K01", "AP14-K15", "AP14-K16",
                    "AP14-K17", "AP15-K01", "AP15-K14"]

    def model(mid, title, anchors, cases_, context, sequence, invalidation, limits):
        return {
            "id": mid, "title": title, "kind": "candidate_model_family",
            "basis": "researcher_source_synthesis", "runtime_ready": False,
            "author_named_complete_software_model": False,
            "unit_ids": anchors, "concept_ids": common_concepts,
            "case_ids": cases_, "context": context, "decision_sequence": sequence,
            "invalidation": invalidation, "limits": limits,
            "risk_and_management": [
                "计划构思时一并说明结构失效、剩余空间、风险基数和管理，不等形态选完才附加风控。",
                "目标与首次管理参照分别说明；当前预期支阻不成立时重评，不能用最终到达B倒填持有。",
                "保护性硬止损与LLM主动退出是不同机制，不能相互取代。",
            ],
            "abstain_conditions": [
                "完整背景/目标/位置或该变体必需确认无法解释。",
                "关键源主张仍未决且本次推断依赖争议部分。",
                "US100/US500对应市场、摆动与尺度适用性未验证，不能声明已经观察到有效SMT。",
                "数据、观察频率、模拟动作或成本覆盖不支持该参与方式。",
            ],
            "runtime_blockers": ["source_dependency_review", "market_pair_applicability",
                                 "target_model_and_visual_validation", "causal_simulation_acceptance"],
        }

    models = [
        model("ICT-MODEL-REVERSAL", "在既定背景、目标与POI中研究反转参与",
              span("AP14", 2, 3) + span("AP14", 6, 14) + span("AP10", 2, 7)
              + span("AP10", 12, 14) + ["AP15-K09", "AP15-K10"],
              ["AP14-C01", "AP10-C01", "AP10-C04", "AP13-C01", "AP13-C04", "AF01-C01", "AF01-C02"],
              "先由高/中间周期解释方向和DOL，再在反向运行到相关POI的过程中等待时间与变化证据。局部越界本身不叫反转。",
              ["明确交易尺度、高周期IOF及竞争路径。", "区分大DOL、小DOL与等待位置POI。",
               "在对应时间背景中观察相关市场/匹配尺度SMT，不由单市场扫取替代。",
               "结合原阵列作用变化、相反新失衡和重要摆动，判断CSD是否足够。",
               "LLM选择有依据的参与方式、结构失效、目标及管理；未形成完整依据就等待。"],
              ["期待的原阻力转支撑/原支撑转阻力没有出现。", "关键反向位移损害所选结构或背景目标已经变化。"],
              ["AP14六步是来源支持的基础反转序列，不是代码阈值或所有市场定律。",
               "Breaker、Mitigation、FVG属于参与/位置工具，不能计成三个无需背景的独立策略。",
               "个人化变量与核心依赖的源内张力保留，不授权删除SMT或其他必需前提。"]),
        model("ICT-MODEL-CONTINUATION", "较大A到B未完成时研究较小分型延续",
              ["AP14-K04", "AP05-K15", "AP05-K16", "AP05-K17", "AP05-K23", "AP05-K24",
               "AF02-K08", "AF02-K09", "AP11-K05", "AP11-K09", *span("AP10", 15, 21)],
              ["AF02-C04", "AP05-C06", "AP05-C08", "AP10-C05", "AP10-C06", "AP11-C01"],
              "较大目标仍未到达，已发生的反转/扩张和后续阵列作用继续支持原交付；在较小尺度等待新的可参与结构。",
              ["复核更大A→B是否仍成立，是否已有目标完成或反向证据。",
               "区分已发生反转后的延续与尚未确认反转；前者不要求每个新周期重新扫前低/高。",
               "结合回撤所在阵列、前周期参照与新的交付确认解释延续，必要配对仍需完整。",
               "不同入场阶段分别核查剩余目标空间与结构失效，错过早期不必追价。",
               "持仓期间核查新支阻与进度；目标耗尽后中立重评，而非无限续抱。"],
              ["关键阵列不再按预期支阻，或所选失效结构被反向位移破坏。",
               "更大目标已完成却仍沿旧方向机械寻找同一延续。"],
              ["AP14未列全每种延续变体；本目录跨课综合，不宣称作者已给统一软件协议。",
               "已有反转不必每周期重扫，不等于可以省略整体背景或确认。",
               "加仓与重新入场分别计算风险，不能由延续叙事自动放行。"]),
    ]

    def scenario(sid, title, unit_ids, case_ids, condition, action, support="requires_validation"):
        return {"id": sid, "title": title, "basis": "researcher_source_synthesis",
                "runtime_ready": False, "unit_ids": unit_ids, "case_ids": case_ids,
                "condition": condition, "decision_branch": action,
                "five_minute_support": support, "is_independent_trading_model": False}

    scenarios = [
        scenario("ICT-SC-WAIT", "位置或确认尚未齐备", ["AP14-K02", "AP14-K04", "AF04-K14"],
                 ["AP14-C01", "AF04-C07"], "到POI或扫极值，但必要背景/时间/确认未完整。",
                 "说明缺什么和等待什么，不由未来结果补齐。"),
        scenario("ICT-SC-SAME-SHAPE", "同一越界可以反转或延续", ["AP02-K05", "AP02-K06"],
                 ["AP02-C01"], "局部同样越前高/低，背景与后续交付不同。",
                 "比较竞争解释，不能由单一形状固定方向。"),
        scenario("ICT-SC-NO-RESWEEP", "已有反转后的新周期不必重扫", ["AP05-K15", "AP05-K16", "AP05-K17"],
                 ["AP05-C06"], "已有SMR且大目标未达，新周期回撤维持支撑/阻力。",
                 "判断延续依据是否保持，避免强求再次扫极值。"),
        scenario("ICT-SC-EARLY-CSD", "早期变化与重要摆动确认", ["AP04-K03", "AP04-K04", "AP04-K05", "AP04-K06"],
                 ["AP04-C01", "AP09-C01"], "先越较近失衡但关键摆动尚未确认。",
                 "解释警告与更充分确认的差异，不把任意高低突破叫CSD。"),
        scenario("ICT-SC-LATE-ENTRY", "确认更晚但目标空间不足", ["AF12-K03", "AF12-K04", "AP10-K17", "AP10-K18"],
                 ["AF05-C02", "AP10-C05"], "后续出现回撤机会，但已经接近B。",
                 "结构失效和剩余空间共同判断，允许放弃。"),
        scenario("ICT-SC-AT-B", "到达B后的延续、反转与盘整", ["AP01-K12", "AP15-K09", "AP14-K08"],
                 ["AP15-C03", "AP05-C05"], "原目标已到。", "先中立，新的计划重新建立依据，不自动反手。"),
        scenario("ICT-SC-PAIR-MISSING", "必要SMT配对无法验证", ["AP14-K11", "AP08-K03", "AP08-K06"],
                 ["AP08-C02", "AP08-C03"], "相关市场、日期、尺度或数据不同步。",
                 "保持不足；US100/US500不自动继承NQ/ES身份与有效性。"),
        scenario("ICT-SC-HTF-CONFLICT", "大背景与局部逆向并存", ["AF12-K05", "AP15-K11", "AP15-K13"],
                 ["AF05-C09", "AP15-C03"], "局部反向结构与更大背景不同。",
                 "分别说明交易尺度和较近目标；未闭合的逆势边界不放行。"),
        scenario("ICT-SC-TIME-CONFLICT", "时间主张仍有源内冲突", ["AP07-K07", "AP07-K13", "AP14-K10"],
                 ["AP07-C05"], "口述/英文画面与幻灯片窗口不一致。",
                 "不平均、投票或用第三方指标裁决作者；只限制依赖争议精确时间的推断。"),
        scenario("ICT-SC-MANAGE", "交付持续与主动退出", ["AF12-K19", "AP11-K13", "AP11-K14"],
                 ["AF12-C02", "AP11-C02"], "已有持仓，检查原支阻和反向位移。",
                 "持有、减仓、主动退出与硬止损分开，不能每次影线越界自动退出。"),
        scenario("ICT-SC-REENTRY", "退出后新证据与重新参与", ["AF07-K05", "AF05-K27"],
                 ["AF07-C01", "AF05-C09"], "先前已退出，后来出现新结构。",
                 "新任务重查背景、确认和预算，不把两笔拼成从未退出。"),
        scenario("ICT-SC-RISK", "权益、回撤及风险分母", ["AP12-K03", "AP12-K05", "AP12-K06", "AP14-K16"],
                 ["AP12-C01", "AP12-C02", "AF14-C01"], "账户阶段/分母/回撤或风险序列发生变化。",
                 "先核基数与阶段，源内冲突不通过漂亮曲线关闭。"),
        scenario("ICT-SC-ENVIRONMENT", "高影响事件和不清晰交付", ["AF06-K08", "AF06-K09", "AF11-K07"],
                 ["AF06-C01", "AF06-C02", "AF11-C02"], "事件背景或目标耗尽使路径反复。",
                 "判断是否值得参与，不因末端大行情强迫事前入场。"),
        scenario("ICT-SC-SUBMINUTE", "依赖15秒执行/管理的变体", ["AF09-K13", "AP09-K17"],
                 ["AF09-C03", "AP09-C06"], "原教学参与依赖当前5分钟判断无法观察的细节。",
                 "知识保留，当前频率不支持；不能改写成五分钟阈值。", "unsupported"),
        scenario("ICT-SC-OUTSIDE-SESSION", "日盘外与波段管理", ["AF15-K15", "AF15-K16", "AF15-K17"],
                 ["AF15-C04"], "计划需要盘外主观管理或未定义隔夜政策。",
                 "标明当前覆盖不足，不能自行添加16:00强平或假定可隔夜。", "unsupported"),
        scenario("ICT-SC-OPERATOR", "人的心理纪律与机器运行约束", ["AP14-K17", "AF07-K10", "AF07-K11"],
                 ["AF07-C02", "AP14-C02"], "教学涉及焦虑、FOMO或人的执行纪律。",
                 "保留人的语境；机器的预算、审计和停止条件另作工程设计。"),
    ]

    def action(aid, title, units_, cases_, principle, forbidden, status="source_backed_research"):
        return {"id": aid, "title": title, "basis": "researcher_source_synthesis",
                "runtime_ready": False, "status": status, "unit_ids": units_, "case_ids": cases_,
                "principle": principle, "excluded_inferences": forbidden,
                "implementation_owner": "llm_intent_host_math_and_state_validation"}

    actions = [
        action("ICT-MGMT-HOLD", "复核继续持有", ["AF12-K15", "AF12-K19", "AP11-K09"],
               ["AF12-C04", "AP11-C01"], "持续交付及相关阵列的支阻仍支持A到B时，由LLM解释持有依据。",
               ["远目标未到就无条件持有。", "模型故障自动记作持有建议。"]),
        action("ICT-MGMT-EXIT", "结构受损后的主动退出", ["AF12-K08", "AF09-K07", "AP11-K13", "AP11-K14"],
               ["AF09-C02", "AP11-C02"], "原预期作用失败或反向交付改变论点时，主动退出与实际保护分别存在。",
               ["所有影线越界自动平仓。", "最终又到目标证明早退错误。", "主动监控替代硬止损。"]),
        action("ICT-MGMT-REDUCE", "按目标与背景减仓", ["AF12-K07", "AF12-K13", "AF12-K15", "AF12-K05"],
               ["AF12-C03", "AF12-C04", "AF12-C01"], "首次管理参照、近目标或逆背景均衡可有减仓语境，比例并未统一。",
               ["自动填50%减仓比例。", "所有模型到中点全平。"]),
        action("ICT-MGMT-PROTECT", "结构保护更新", ["AP11-K12", "AP11-K14", "AF09-K04"],
               ["AP11-C02", "AF09-C01"], "新扩张/回撤结构可改变保护参照，保留过早追踪的教学失败。",
               ["固定ATR/跳数追踪。", "每棒机械保本。", "用放宽旧SL为原论点无限容错。"]),
        action("ICT-MGMT-REENTRY", "退出后独立重新参与", ["AF07-K05", "AF05-K27"],
               ["AF07-C01", "AF05-C09"], "重新出现有依据的扩张/回撤后才研究新计划，分别记录原退出。",
               ["止损后立刻同向重发。", "以新计划补写原单盈利。"]),
        action("ICT-MGMT-ADD", "加仓的独立风险要求", ["AP11-K05", "AF05-K17", "AF05-K18"],
               ["AP11-C01", "AF05-C05"], "作者有盈利加仓和失败加仓案例；组合风险、数量和成交边界未闭合。",
               ["浮盈等于免费风险。", "延续模型自动允许加仓。"], "requires_separate_risk_and_simulation_design"),
        action("ICT-MGMT-CANCEL", "待成交计划失效时的撤销边界", ["AF07-K01", "AF07-K03", "AP14-K16"],
               ["AF07-C01"], "由无效想法停止参与推导出的项目模拟动作；来源没有完整撤单/晚到成交协议。",
               ["声称作者给出本项目撤单软件协议。", "撤单回执当作没有成交。"], "project_application_extension_not_author_order_protocol"),
    ]

    def unit_closure(ids):
        found = set()
        pending = list(ids)
        while pending:
            uid = pending.pop()
            if uid in found:
                continue
            if uid not in units:
                raise ValueError("unknown source unit " + uid)
            found.add(uid)
            pending.extend(units[uid].get("requires", []))
        return found

    for m in models:
        relevant = set(m["unit_ids"] + common_units)
        for cid in m["concept_ids"]:
            relevant.update(uid for uid in concepts[cid]["knowledge_ids"] if uid in units)
        m["dependency_unit_ids"] = sorted(unit_closure(relevant))
        m["claim_ids"] = [a["id"] for a in claims if set(a["affected_unit_ids"]) & set(m["dependency_unit_ids"])]
        m["management_action_ids"] = [a["id"] for a in actions]

    # Case attribution is editorial source-text indexing, never a market classifier.
    relevance = {"reversal": set(), "continuation": set()}
    reversal_groups = {
        "AF01": [1, 2, 3, 4, 5, 6, 8, 9], "AF02": [1, 2, 3, 4, 5],
        "AF03": list(range(1, 10)), "AF04": list(range(1, 14)), "AF05": list(range(1, 10)),
        "AF06": [3, 5], "AF07": [1], "AF08": [2, 3, 4, 5, 6],
        "AF09": [1, 2, 3, 4, 5, 6], "AF10": [2, 3, 4], "AF11": [1, 3],
        "AF12": [1, 2, 3, 4, 5], "AF15": [1, 2, 3, 5],
        "AP02": [1, 3, 4, 6, 7, 8, 9], "AP03": [1, 2, 4, 5, 6, 7, 9, 10],
        "AP04": list(range(1, 8)), "AP05": [1, 2, 3, 7, 8, 9],
        "AP06": [2, 3, 4, 5], "AP07": [1, 2, 3, 4, 6, 7],
        "AP08": [2, 3, 4, 7], "AP09": [1, 3, 4, 5, 6],
        "AP10": list(range(1, 7)), "AP11": [1, 2], "AP13": list(range(1, 11)),
        "AP14": [1], "AP15": [1, 3],
    }
    continuation_groups = {
        "AF01": [5, 6, 8, 9], "AF02": [4, 5], "AF03": [1, 2, 5, 8, 9],
        "AF04": [3, 5, 7, 10, 11], "AF05": list(range(2, 10)), "AF06": [3, 4, 5],
        "AF07": [1], "AF08": [1, 3, 4, 5, 6], "AF09": list(range(1, 7)),
        "AF10": [2, 3], "AF11": [3, 4], "AF12": [1, 2, 3, 4, 5], "AF15": [2, 3, 4],
        "AP01": [1, 2], "AP02": [1, 2, 4, 5, 7, 9], "AP03": [3, 8],
        "AP04": [2, 3, 5, 6, 7], "AP05": [4, 5, 6, 7, 8, 9],
        "AP06": [1, 2, 3, 4, 5], "AP07": [4, 7], "AP08": [5, 6],
        "AP09": [2, 3, 5, 6], "AP10": [2, 3, 5, 6], "AP11": [1, 2],
        "AP13": [1, 5, 9, 10], "AP14": [1], "AP15": [1, 2, 3],
    }
    for label, groups in [("reversal", reversal_groups), ("continuation", continuation_groups)]:
        relevance[label] = {f"{lesson}-C{i:02}" for lesson, nums in groups.items() for i in nums}

    assignments = []
    for c in cases:
        claim_ids = [a["id"] for a in claims if set(a["affected_unit_ids"]) & set(c["knowledge_ids"])]
        models_ = ["ICT-MODEL-" + family.upper() for family in relevance if c["id"] in relevance[family]]
        topics = sorted({topic for uid in c["knowledge_ids"] for topic in units[uid].get("topics", [])})
        if not topics:
            topics = ["untranscribed_visual_process", "evidence_limits"]
        if not c["knowledge_ids"]:
            priority, next_ = "critical_evidence_gap", "字幕空档执行片段：需原音和连续操作/图像核验，不能由标记补操作或PnL。"
        elif claim_ids:
            priority, next_ = "claim_review_first", "先补该案例相交主张证据，再核对连续画面；本轮不升级未决。"
        elif c["id"] in {"AF12-C01", "AF12-C02", "AF12-C03", "AF12-C04", "AF12-C05", "AP11-C01", "AP11-C02"}:
            priority, next_ = "management_distillation", "优先复核管理参照、支阻失效、主动退出和实际保护的区别。"
        elif prior[c["id"]]["experience_ids"]:
            priority, next_ = "existing_card_crosscheck", "已有经验卡，继续核查模型分支覆盖与来源限制，不重复生成同义卡。"
        else:
            priority, next_ = "source_sequence_distillation", "按当前source sequence/alternative/limits进一步看图沉淀条件经验；相同行情重标合并来源。"
        assignments.append({
            "id": c["id"], "title": c["title"], "source_case_sha256": digest(c),
            "unit_ids": c["knowledge_ids"], "topic_ids": topics, "model_ids": models_,
            "attribution_basis": "editorial_source_text_review_not_market_detection",
            "source_text_reviewed": True, "new_visual_review": False, "new_audio_review": False,
            "prior_distillation_status": prior[c["id"]]["status"],
            "experience_ids": prior[c["id"]]["experience_ids"],
            "processing_state": "source_text_indexed_visual_distillation_not_upgraded",
            "priority": priority, "next_work": next_, "claim_ids": claim_ids,
            "source_family": c.get("family"), "source_limits": c["limits"],
            "historical_replay_ready": False, "empirical_trade_evidence": False,
        })

    claim_links = []
    for a in claims:
        claim_links.append({
            "id": a["id"], "source_status": a["status"], "priority": a["priority"],
            "source_claim_sha256": digest(a), "affected_unit_ids": a["affected_unit_ids"],
            "model_ids": [m["id"] for m in models if set(a["affected_unit_ids"]) & set(m["dependency_unit_ids"])],
            "case_ids": [c["id"] for c in cases if set(a["affected_unit_ids"]) & set(c["knowledge_ids"])],
            "known_claims": a["known_claims"], "unknown_claims": a["unknown_claims"],
            "excluded_inferences": a["excluded_inferences"], "evidence_needed": a["evidence_needed"],
            "usage_policy": "只限制依赖争议部分的具体推断；不能自动封禁整模型，也不能默默跳过核心前提。",
            "new_evidence_checked": False, "source_status_changed": False,
        })

    for item in [*scenarios, *actions]:
        item["model_ids"] = [m["id"] for m in models]
    for m in models:
        m["attributed_case_ids"] = [a["id"] for a in assignments if m["id"] in a["model_ids"]]

    return {
        "schema_version": "ict_application_catalog_v1", "catalog_version": "0.1.0-research",
        "basis": "researcher_source_synthesis", "runtime_ready": False, "trade_authorization": False,
        "source_release_id": SOURCE.name, "source_manifest_sha256": sha(SOURCE / "manifest.json"),
        "source_path_relative_to_catalog": "../knowledge_base/releases/" + SOURCE.name,
        "market_scope": {"primary": "US100-USDT-SWAP", "pair_candidate": "US500-USDT-SWAP",
                         "venue": "OKX", "not_equivalent_to": ["CME NQ", "CME ES"],
                         "smt_applicability": "not_verified", "decision_timeframe": "5m",
                         "session_timezone": "America/New_York", "session": "09:30-16:00_official_calendar",
                         "execution_scope": "read_only_and_local_simulation_only"},
        "common_concept_ids": common_concepts, "common_unit_ids": common_units,
        "model_selection_owner": "llm", "models": models, "scenarios": scenarios,
        "management_actions": actions, "case_assignments": assignments, "claim_links": claim_links,
        "coverage_policy": [
            "模型数是当前归并得到的两个候选家族，不是宙斯全部模型的总数。",
            "场景目录是跨来源研究者归纳，分支不自动成为独立交易策略。",
            "178案例本轮完成源文本归属和优先级索引；新增视觉精炼0，旧16已精炼/162未精炼状态不升级。",
            "62项全部关联用途边界，新增关闭0；无可靠新增证据不改变原状态。",
            "369/SMRT保留独立研究身份，默认运行不纳入。",
            "人的心理教育不直接生成机器冷却时间、风险百分比或交易次数Gate。",
        ],
    }


def _legacy_document_text(catalog):
    """Preserve complete source-catalogue projections as version-labelled data."""
    documents = {}
    model_lines = [
        "# 交易模型研究目录",
        "",
        "两个候选家族是本项目对已取得正文的归并，不是宙斯全部策略的数量。所有模型runtime_ready=false。",
        "",
        "共同前提：",
        "",
    ]
    model_lines.extend("- " + line for line in catalog["coverage_policy"])
    for m in catalog["models"]:
        model_lines += ["", "## " + m["id"] + " · " + m["title"], "", m["context"], ""]
        for heading, key in [
            ("判断流程", "decision_sequence"),
            ("风险与管理", "risk_and_management"),
            ("失效与反证", "invalidation"),
            ("等待/不参与", "abstain_conditions"),
            ("来源和适用限制", "limits"),
        ]:
            model_lines += ["### " + heading, ""]
            model_lines.extend("- " + item for item in m[key])
            model_lines.append("")
        model_lines += [
            "直接来源单元：" + "、".join(m["unit_ids"]),
            "",
            "教学案例：" + "、".join(m["case_ids"]),
            "",
            "依赖主张数量："
            + str(len(m["dependency_unit_ids"]))
            + "；相交未决："
            + "、".join(m["claim_ids"]),
            "",
            "宽读取基线仍包含20核心概念及其前提；不是已验证的生产最小知识集。",
        ]
    documents["MODELS.md"] = "\n".join(model_lines) + "\n"

    lines = [
        "# 场景与变体矩阵",
        "",
        "这些是研究者根据源知识归纳的决策分支，不是16个独立交易模型。",
        "",
        "| ID / 场景 | 当前条件 | 判断分支 | 5分钟适用状态 | 来源 |",
        "|---|---|---|---|---|",
    ]
    for s in catalog["scenarios"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    s["id"] + " / " + s["title"],
                    s["condition"],
                    s["decision_branch"],
                    s["five_minute_support"],
                    "、".join(s["unit_ids"]),
                ]
            )
            + " |"
        )
    documents["SCENARIOS.md"] = "\n".join(lines) + "\n"

    lines = [
        "# 持仓管理动作与知识边界",
        "",
        "动作是应用层归纳；LLM判断交付和结构，Host只管事实、数量、时序与安全。全部未运行验收。",
        "",
        "代码不能因为触区、影线、固定ATR或每根棒就自动决定退出/保本。",
        "",
    ]
    for a in catalog["management_actions"]:
        lines += [
            "## " + a["id"] + " · " + a["title"],
            "",
            a["principle"],
            "",
            "状态：" + a["status"],
            "",
            "不能推导：",
            "",
        ]
        lines.extend("- " + v for v in a["excluded_inferences"])
        lines += [
            "",
            "来源：" + "、".join(a["unit_ids"]) + "；案例：" + "、".join(a["case_ids"]),
            "",
        ]
    documents["MANAGEMENT.md"] = "\n".join(lines) + "\n"

    lines = [
        "# 178案例源文本索引与后续加工",
        "",
        "本轮读取已归档case sequence/alternative/limits及关联知识，进行模型关联和优先级登记。",
        "没有声称重看全部视频或连续画面；新增视觉精炼0。旧版16例已有经验卡、162未精炼状态保持。",
        "model_ids表示可补充该家族的教学，不表示该例就是完整可交易模型。心理/资本/纯证据片段可无模型归属。",
        "",
        "| 案例 | 主题（源知识标签） | 相关家族 | 加工优先级 | 旧精炼状态 | 后续工作 |",
        "|---|---|---|---|---|---|",
    ]
    for c in catalog["case_assignments"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    c["id"] + " " + c["title"],
                    "、".join(c["topic_ids"]),
                    "、".join(c["model_ids"]) or "非独立模型材料",
                    c["priority"],
                    c["prior_distillation_status"],
                    c["next_work"],
                ]
            )
            + " |"
        )
    documents["CASE_COVERAGE.md"] = "\n".join(lines) + "\n"

    lines = [
        "# 62项主张的应用关联",
        "",
        "本轮新增原音/图像补证0、关闭0。相交关系用于提示读取与取证，不作为全部模型一票否决。",
        "只限制本次判断确实依赖的争议范围，同时不能跳过核心必要前提。",
        "",
        "| 未决 | 原状态 / 优先级 | 已知 | 未知 | 模型 / 关联案例 |",
        "|---|---|---|---|---|",
    ]
    for a in catalog["claim_links"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    a["id"],
                    a["source_status"] + " / " + a["priority"],
                    "；".join(a["known_claims"]),
                    "；".join(a["unknown_claims"]),
                    "、".join(a["model_ids"])
                    + " / "
                    + ("、".join(a["case_ids"]) or "暂无直接案例"),
                ]
            )
            + " |"
        )
    documents["CLAIM_LINKS.md"] = "\n".join(lines) + "\n"

    return documents


def render_documents(catalog):
    """Render navigation without writing or changing any frozen source."""
    support = json.loads((HERE / "support_scope.json").read_bytes())
    legacy = _legacy_document_text(catalog)
    header = [
        "# 模型、场景与管理目录",
        "",
        "> 自动生成，请修改生成器而非本文件；重建命令见应用README。",
        "",
        "本页是发现与来源导航，不是完整教材、自动策略路由或执行许可。",
        "当前知识为0.6.1＋0.5父版；2家族、16分支、7管理意图只作组织。",
        "本地Paper工程已接入；真实前向、专业/性能效果及交易所Demo未验收。",
        "固定support中的pending/runtime_admitted是编译时状态，不能覆盖当前代码或当作新授权。",
        "完整条件、前提、反证、修订与审计仍须按当前冻结知识读取。",
        "",
        (
            "[当前支持范围](SUPPORT_SCOPE.md) · [统一知识](../knowledge_base/README.md) · "
            "[案例视图](generated/CASE_COVERAGE.md) · [未决视图](generated/CLAIM_LINKS.md)"
        ),
        "",
        "## 当前关系与动作边界",
        "",
        "盘外、15秒和ADD不支持；REENTRY是原计划终态后重新判断的新计划。",
        "本地管理仅hold/cancel/exit/reduce/amend_stop；保护独立于模型。",
        "",
    ]
    for group in ("models", "scenarios", "management"):
        header += ["### " + group, ""]
        for row in support[group]:
            conditions = row.get("unified_condition_ids", row.get("discovery_condition_ids", []))
            header.append(
                "- **"
                + row["id"]
                + "**："
                + row.get("title", "")
                + "；UK发现："
                + ("、".join(conditions) or "按具体来源读取")
                + "；动作类型："
                + row["dispatch_kind"]
                + "；本地命令："
                + str(row.get("management_command"))
            )
            if row.get("linked_scenario_ids"):
                header.append("  - 场景关系：" + "、".join(row["linked_scenario_ids"]))
            if row.get("linked_management_ids"):
                header.append("  - 管理关系：" + "、".join(row["linked_management_ids"]))
        header.append("")
    header += [
        "## 固定0.5 catalog的完整来源定义",
        "",
        (
            "以下保留原定义、来源、例外和旧覆盖口径。16/162及未运行等句子仅说明该旧catalog，"
            "当前178例处理及5缺证用途见案例视图；不回写固定JSON或把研究定义升级为可交易策略。"
        ),
        "",
    ]
    for name in ("MODELS.md", "SCENARIOS.md", "MANAGEMENT.md"):
        # Nest original headings; retain every original narrative and identifier.
        header.append(
            "\n".join(
                "##" + line if line.startswith("#") else line for line in legacy[name].splitlines()
            )
        )
    case_lines = [
        "# 案例用途与来源关系",
        "",
        "> 自动生成；0.6.1用途与0.5旧catalog口径分别列出。",
        "",
        "[应用入口](../README.md) · [知识版本](../../knowledge_base/README.md)",
        "",
        "178例均有处理记录，5例只界定缺正文；全部例子缺可验证原始OHLC/cutoff，不是因果成交标签。",
        "## 当前support用途",
        "",
        "| ID | 教学用途 | 当前候选 | 旧经验 |",
        "|---|---|---|---|",
    ]
    for row in support["cases"]:
        case_lines.append(
            "| "
            + " | ".join(
                [
                    row["id"],
                    row["knowledge_use"],
                    row.get("new_candidate_id") or "—",
                    "、".join(row["parent_experience_ids"]) or "—",
                ]
            )
            + " |"
        )
    case_lines += [
        "",
        "## 0.5 catalog历史来源与排程",
        "",
        "下列旧16/162和后续工作文字仅作原目录记录，不代表当前未处理数量。",
        "",
        legacy["CASE_COVERAGE.md"],
    ]
    claim = (
        "# 未决主张用途视图\n\n> 自动生成；固定catalog的62项状态不升级。\n\n"
        "[应用入口](../README.md) · [知识边界](../../knowledge_base/README.md)\n\n"
        + legacy["CLAIM_LINKS.md"]
    )
    documents = {
        "MODEL_CATALOG.md": "\n".join(header) + "\n",
        "generated/CASE_COVERAGE.md": "\n".join(case_lines) + "\n",
        "generated/CLAIM_LINKS.md": claim,
    }
    return documents


def write_documents(catalog, output_dir=None):
    """Write generated views, never the retired five-file layout."""
    output = Path(output_dir) if output_dir is not None else HERE
    documents = render_documents(catalog)
    for name, text in documents.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return documents


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--docs-only",
        action="store_true",
        help="Read the pinned existing catalogue; never rewrite runtime JSON",
    )
    parser.add_argument("--output", type=Path, default=HERE)
    args = parser.parse_args(argv)
    if args.docs_only:
        raw = (HERE / "catalog.json").read_bytes()
        support = json.loads((HERE / "support_scope.json").read_bytes())
        if hashlib.sha256(raw).hexdigest() != support["legacy_catalog_sha256"]:
            raise ValueError("fixed catalogue identity differs")
        catalog = json.loads(raw)
    else:
        catalog = make_catalog()
        (HERE / "catalog.json").write_text(
            json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    write_documents(catalog, args.output)
    print(
        json.dumps(
            {
                "models": len(catalog["models"]),
                "scenarios": len(catalog["scenarios"]),
                "actions": len(catalog["management_actions"]),
                "cases": len(catalog["case_assignments"]),
                "claims": len(catalog["claim_links"]),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
