"""Run the shipped dashboard JS with synthetic JSON and a text-only DOM."""

# ruff: noqa: RUF001 -- localized UI assertions intentionally retain Chinese punctuation.

import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from pa_agent.dashboard_page import DASHBOARD_HTML


class _IDs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])


_HARNESS = r"""
const vm=require('node:vm'),assert=require('node:assert/strict');
const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.style={};this._text='';this.className='';this.open=false}
  append(...nodes){this.children.push(...nodes)}
  appendChild(node){this.append(node);return node}
  replaceChildren(...nodes){this.children=nodes;this._text=''}
  set textContent(value){this._text=String(value);this.children=[]}
  get textContent(){return this._text+this.children.map(n=>n.textContent).join('')}
  set innerHTML(value){throw Error('unsafe innerHTML assignment')}
  insertAdjacentHTML(){throw Error('unsafe HTML insertion')}
  setAttribute(key,value){assert.ok(!key.startsWith('on'),'unsafe event attribute');this.attrs[key]=String(value)}
  getAttribute(key){return this.attrs[key]??null}
  querySelectorAll(tag){return this.children.flatMap(n=>[...(n.tag===tag?[n]:[]),...n.querySelectorAll(tag)])}
  addEventListener(){}
}
const nodes=Object.fromEntries(input.ids.map(id=>[id,new Element('div')]));
const requests=[];
const context=vm.createContext({console,
  document:{getElementById:id=>{assert.ok(nodes[id],`unknown element: ${id}`);return nodes[id]},
    createElement:tag=>new Element(tag)},
  setInterval:()=>0,
  fetch:(url,options={})=>{requests.push({url,options});return new Promise(()=>{})}
});
vm.runInContext(input.script,context,{timeout:1000});
const box=nodes['forward-observation'];
const all=(node=box)=>[node,...node.children.flatMap(child=>all(child))];
const tagged=tag=>all().filter(node=>node.tag===tag);
const render=data=>{const before=JSON.stringify(data);context.payload=data;vm.runInContext('renderForward(payload)',context,{timeout:1000});assert.equal(JSON.stringify(data),before,'Host facts must stay immutable')};
const text=()=>box.textContent;
render(input.payload);
vm.runInNewContext(input.scenario,{assert,box,all,tagged,render,text,requests},{timeout:1000});
assert.ok(!all().some(node=>['script','img','iframe','button','input','select','a','form'].includes(node.tag)));
assert.ok(requests.every(call=>call.url==='/api/status'&&!call.options.method),'projection must remain read-only');
"""


def _node():
    node = shutil.which("node")
    if node is None and Path("D:/nodejs/node.exe").is_file():
        node = "D:/nodejs/node.exe"
    if node is None:
        pytest.skip("Node.js is required to execute dashboard DOM checks")
    return node


def _script():
    return re.search(r"<script>(.*?)</script>", DASHBOARD_HTML, re.DOTALL).group(1)


def _run_js(payload, scenario):
    dom = _IDs()
    dom.feed(DASHBOARD_HTML)
    result = subprocess.run(
        [_node(), "-e", _HARNESS],
        input=json.dumps(
            {"ids": dom.ids, "script": _script(), "payload": payload, "scenario": scenario}
        ),
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=8,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_scheduled_coverage_precedes_separate_registered_denominator():
    _run_js(
        {
            "status": "available",
            "coverage_groups": [
                {
                    "asset_key": "BTC|1h",
                    "cohort_id": "cohort-A",
                    "expected_source_closes": 24,
                    "scheduled_successful_closes": 18,
                    "scheduled_success_coverage": 0.75,
                    "unregistered_source_closes": 6,
                    "scheduled_coverage_status": "known",
                    "observed_source_closes": 18,
                    "successful_source_closes": 18,
                    "success_coverage": 1,
                    "failure_classes": {
                        "rate_limited": 2,
                        "circuit_open": 1,
                        "budget": 3,
                        "other": 4,
                    },
                    "queue_latency_p90_ms": 1234,
                    "queue_latency_p50_ms": 100,
                    "execution_latency_p50_ms": 2500,
                    "execution_latency_p90_ms": 4300,
                    "future_completion_count": 2,
                    "unknown_completion_time_count": 1,
                }
            ],
        },
        r"""
      assert.match(text(),/应有时段覆盖 75%/);
      assert.match(text(),/成功 18 \/ 应有 24/);
      assert.match(text(),/未登记时段 6/);
      assert.match(text(),/已登记任务口径.*100%/);
      assert.ok(text().indexOf('应有时段覆盖')<text().indexOf('已登记任务口径'));
      assert.match(text(),/UTC 1h.*左开右闭/);
      assert.match(text(),/限流 2.*熔断 1.*预算 3.*其他 4/);
      assert.match(text(),/排队 p50 100 ms.*p90 1,234 ms/);
      assert.match(text(),/运行 p50 2,500 ms.*p90 4,300 ms/);
      assert.match(text(),/晚于报告时钟的完成回执 2.*完成时钟缺失或无效 1/);
    """,
    )


def test_coverage_displays_distinct_quota_throttle_and_network_reasons():
    _run_js(
        {"status": "available", "coverage_groups": [{
            "failure_reasons": {
                "quota_exhausted": 2,
                "transient_rate_limit": 3,
                "rate_limit_unspecified": 1,
                "unknown_execution": 4,
                "network_connection": 6,
                "unavailable": 7,
                "internal": 8,
                "PRIVATE": 5,
            },
        }]},
        r"""
        assert.match(text(),/额度耗尽 2/);
        assert.match(text(),/普通限流 3/);
        assert.match(text(),/限流类型未确定 1/);
        assert.match(text(),/CLI 异常原因未确定 4/);
        assert.match(text(),/连接故障 6/);
        assert.match(text(),/服务不可用 7/);
        assert.match(text(),/内部错误原因未确定 8/);
        assert.doesNotMatch(text(),/PRIVATE/);
        """,
    )


def test_coverage_displays_first_outcome_and_distinct_recoveries():
    _run_js(
        {"status": "available", "coverage_groups": [{
            "first_accepted_terminal_outcomes": {"failed": 2, "successful": 4},
            "same_task_retry_success_closes": 1,
            "later_revision_success_closes": 3,
            "legacy_first_completion_count": 5,
        }]},
        r"""
        assert.match(text(),/首次受理终态.*成功 4.*失败 2/);
        assert.match(text(),/同任务重试后成功 1.*修订后成功 3.*旧任务首次终态未知 5/);
        """,
    )


def test_unregistered_eligibility_cannot_claim_registered_success_as_target_met():
    _run_js(
        {
            "status": "available",
            "coverage_groups": [
                {
                    "asset_key": "BTC",
                    "cohort_id": "a",
                    "observed_source_closes": 1,
                    "successful_source_closes": 1,
                    "success_coverage": 1,
                    "expected_source_closes": None,
                    "scheduled_success_coverage": None,
                }
            ],
        },
        """
      assert.match(text(),/资格未登记/);
      assert.match(text(),/应有时段覆盖 未知/);
      assert.match(text(),/已登记任务口径.*100%/);
      assert.ok(!text().includes('应有时段覆盖 100%'));
      assert.ok(!text().includes('达标'));
    """,
    )


def test_alerts_and_coverage_survive_unavailable_actual_ledger():
    _run_js(
        {
            "status": "unavailable",
            "alerts": [
                {
                    "code": "long_circuit_open",
                    "severity": "warn",
                    "message": "模型长时间熔断",
                    "asset_key": "BTC",
                    "cohort_id": "a",
                    "since_ms": 1800000000000,
                }
            ],
            "coverage_groups": [
                {
                    "asset_key": "BTC",
                    "cohort_id": "a",
                    "expected_source_closes": 24,
                    "scheduled_successful_closes": 2,
                    "scheduled_success_coverage": 2 / 24,
                    "below_scheduled_coverage_target": True,
                }
            ],
        },
        """
      assert.match(text(),/模型长时间熔断/);
      assert.match(text(),/应有时段覆盖/);
      assert.match(text(),/应有时段覆盖偏低/);
      const banners=all().filter(n=>n.attrs.role==='alert');
      assert.ok(banners.length>=2);
      assert.ok(banners.every(n=>n.className.includes('notice')&&n.className.includes('show')));
      assert.match(text(),/实际执行账本.*不可用/);
    """,
    )


def test_host_alert_without_coverage_or_global_status_is_still_visible():
    _run_js(
        {"alerts": [{"code": "low_coverage", "severity": "error", "message": "未登记小时缺失"}]},
        """
      assert.match(text(),/未登记小时缺失/);
      assert.ok(all().some(n=>n.attrs.role==='alert'));
    """,
    )


def test_actual_status_unavailable_does_not_hide_all_wait_formal_statistics():
    _run_js(
        {
            "status": "available",
            "actual_status": "unavailable",
            "formal_groups": [
                {
                    "symbol": "BTC",
                    "model_wait_count": 24,
                    "candidate_count": 0,
                    "execution_request_count": 0,
                    "denominator_status": "registered_active_window",
                    "summary": {
                        "episode_count": 24,
                        "known_count": 24,
                        "censored_count": 0,
                        "missing_count": 0,
                        "itt_net_r_mean": 0,
                        "itt_ci_95": [0, 0],
                    },
                }
            ],
        },
        """
      assert.match(text(),/实际执行账本.*不可用/);
      assert.match(text(),/候选 0 · 模型等待 24 · 执行请求 0/);
      assert.match(text(),/ITT净R均值 0 · 95%区间 0 – 0/);
      render({status:'available',actual_status:'available'});
      assert.ok(!text().includes('实际执行账本当前不可用'));
    """,
    )


def test_coverage_source_failures_and_runtime_decisions_are_literal_counts():
    _run_js(
        {
            "status": "available",
            "coverage_groups": [
                {
                    "source_failure_classes": {"fetch_timeout": 2, "<img src=x>": None},
                    "runtime_decisions": {"paused": 3, "stale_before_retry": 0},
                }
            ],
        },
        """
      assert.match(text(),/取数失败分类.*fetch_timeout: 2.*<img src=x>: 未知/);
      assert.match(text(),/运行决策分类.*paused: 3.*stale_before_retry: 0/);
      render({status:'available',coverage_groups:[{source_failure_classes:null,runtime_decisions:[]}]});
      assert.match(text(),/取数失败分类.*未知/);
      assert.match(text(),/运行决策分类.*未知/);
    """,
    )


def test_basis_table_keeps_product_cohort_unknowns_and_quote_scope_separate_from_fills():
    _run_js(
        {
            "status": "available",
            "actual_status": "unavailable",
            "basis_groups": [
                {
                    "cohort_id": "basis-cohort-A",
                    "source_symbol": "BTCUSDT",
                    "target_inst_id": "BTC-USDT-SWAP",
                    "protocol": "dual_book_comparison_v2",
                    "sample_count": 3,
                    "unknown_count": 2,
                    "p05_bps": -1.25,
                    "p50_bps": 0,
                    "p95_bps": 2.5,
                    "scope": "time_comparable_public_books_not_fill_benchmark",
                },
                {
                    "cohort_id": "basis-cohort-B",
                    "source_symbol": "<script>literal</script>",
                    "target_inst_id": "ETH-USDT-SWAP",
                    "sample_count": 0,
                    "unknown_count": 1,
                    "p05_bps": None,
                    "p50_bps": None,
                    "p95_bps": None,
                    "scope": "time_comparable_public_books_not_fill_benchmark",
                },
            ],
        },
        """
      assert.match(text(),/可比双边报价基差分布/);
      assert.match(text(),/不是实际成交滑点/);
      assert.match(text(),/bps/);
      const table=tagged('table').find(n=>n.textContent.includes('basis-cohort-A'));
      assert.ok(table);
      const body=table.children.find(n=>n.tag==='tbody');
      assert.equal(body.children.length,2);
      assert.deepEqual(Array.from(body.children[0].children,n=>n.textContent),[
        'basis-cohort-A','BTCUSDT','BTC-USDT-SWAP','dual_book_comparison_v2','3','2','-1.25','0','2.5',
        'time_comparable_public_books_not_fill_benchmark']);
      assert.deepEqual(Array.from(body.children[1].children,n=>n.textContent),[
        'basis-cohort-B','<script>literal</script>','ETH-USDT-SWAP','未知','0','1','未知','未知','未知',
        'time_comparable_public_books_not_fill_benchmark']);
      assert.match(text(),/实际执行账本.*不可用/);
      render({status:'available',basis_groups:[]});
      assert.ok(!text().includes('basis-cohort-A'));
      assert.match(text(),/暂无可比双边报价基差统计/);
    """,
    )


def test_basis_table_is_bounded_to_one_hundred_host_groups():
    _run_js(
        {"basis_groups": [{"cohort_id": f"basis-{i}"} for i in range(105)]},
        """
      const table=tagged('table').find(n=>n.textContent.includes('basis-0'));
      assert.ok(table);
      assert.equal(table.children.find(n=>n.tag==='tbody').children.length,100);
      assert.ok(!text().includes('basis-100'));
      assert.match(text(),/有界近期列表/);
    """,
    )


def test_basis_touch_projection_displays_anchor_level_and_missingness():
    _run_js(
        {'basis_touch_groups': [dict(cohort_id='basis-touch-cohort', source_symbol='XAUUSDT',
            target_inst_id='XAU-USDT-SWAP', intent_protocol='intent-v3', quote_protocol='dual_book_comparison_v2',
            quote_anchor='snapshot_freeze', entry_kind='trigger', plan_count=2,
            quote_known_count=1, quote_unknown_count=1, p50_bps=2.5,
            levels=[dict(level='stop', path_status='target_only_seen', paired_hours=2, unknown_hours=1,
                pending_hours=1, partial_boundary_hours=2, source_only_hours=0, target_only_hours=1,
                plan_count=2, quote_known_count=1, quote_unknown_count=1, p50_bps=2.5)])],
         'basis_touch_groups_truncated': True},
        """
        assert.match(text(),/基差与单边触价/);
        const group=tagged('details').find(n=>n.textContent.includes('basis-touch-cohort'));
        assert.ok(group);
        assert.match(group.textContent,/XAUUSDT.*XAU-USDT-SWAP.*冻结报价/);
        assert.match(group.textContent,/止损.*观察到仅目标侧触价/);
        assert.match(group.textContent,/配对 2.*缺失 1.*待收盘 1.*部分边界 2/);
        assert.match(group.textContent,/报价已知 1.*报价未知 1/);
        assert.match(text(),/有界近期列表/);
        render({basis_touch_groups:[]});
        assert.match(text(),/暂无逐计划基差与单边触价统计/);
        """,
    )


def test_null_numbers_are_unknown_and_real_zero_is_preserved():
    _run_js(
        {
            "status": "available",
            "actual_groups": [
                {
                    "symbol": "BTC",
                    "plan_count": None,
                    "known_closed_count": None,
                    "sum_net_r": None,
                    "gross_r": {"known_count": 0, "unknown_count": 1, "p05": None, "p50": None, "p95": None},
                    "probability": {"sample_count": None, "brier_score": None, "ece": None},
                }
            ],
            "formal_groups": [
                {
                    "symbol": "BTC",
                    "denominator_status": None,
                    "summary": {
                        "episode_count": None,
                        "known_count": 0,
                        "censored_count": None,
                        "missing_count": None,
                        "itt_net_r_mean": None,
                        "itt_ci_95": None,
                    },
                }
            ],
        },
        r"""
      assert.match(text(),/计划 未知.*有成交的账本平仓 未知.*佣金后R已知 未知.*佣金后R合计 未知/);
      assert.match(text(),/毛R.*已知 0.*未知或不适用 1.*p05 \/ p50 \/ p95 未知 \/ 未知 \/ 未知/);
      assert.match(text(),/可靠性样本 未知.*Brier 未知.*ECE 未知/);
      assert.match(text(),/时段 未知.*已知 0.*删失 未知.*缺失 未知/);
      assert.match(text(),/ITT净R均值 未知.*95%区间 未知/);
      assert.ok(!text().includes('null')&&!text().includes('undefined')&&!text().includes('NaN'));
    """,
    )


def test_reliability_bins_show_host_ci_and_low_sample_without_fitting():
    _run_js(
        {
            "status": "available",
            "actual_groups": [
                {
                    "symbol": "BTC",
                    "probability": {
                        "sample_count": 2,
                        "brier_score": 0.2,
                        "ece": 0.15,
                        "bins": [
                            {
                                "lower_percent": 60,
                                "upper_percent": 70,
                                "count": 2,
                                "mean_prior": 0.65,
                                "observed_tp_first_rate": 0.5,
                                "ci_lower": 0.025,
                                "ci_upper": 0.975,
                                "sample_sufficient": False,
                            }
                        ],
                    },
                }
            ],
        },
        """
      assert.match(text(),/原始概率可靠性/);
      assert.match(text(),/60%.*70%/);
      assert.match(text(),/样本 2.*均值 65%.*实际率 50%/);
      assert.match(text(),/95% CI 2.5%.*97.5%/);
      assert.match(text(),/低样本/);
      assert.match(text(),/未校准/);
      assert.match(text(),/ECE 0.15/);
    """,
    )


def test_formal_itt_and_counterfactual_statistics_are_separate_host_results():
    _run_js(
        {
            "status": "available",
            "formal_groups": [
                {
                    "asset_key": "BTC",
                    "symbol": "BTC",
                    "cohort_id": "formal-v1",
                    "denominator_status": "eligible_windows",
                    "candidate_count": 5,
                    "model_wait_count": 10,
                    "execution_request_count": 3,
                    "summary": {
                        "episode_count": 24,
                        "known_count": 20,
                        "censored_count": 1,
                        "missing_count": 3,
                        "itt_net_r_mean": None,
                        "itt_ci_95": None,
                        "fee_r": {
                            "count": 20,
                            "missing_count": 4,
                            "mean": 0.01,
                            "min": 0,
                            "max": 0.05,
                        },
                    },
                }
            ],
            "counterfactual_statistics": [
                {
                    "symbol": "BTC",
                    "cohort_id": "research-v1",
                    "assumption_version": "ohlc-v4",
                    "summary": {
                        "episode_count": 2,
                        "known_count": 2,
                        "censored_count": 0,
                        "missing_count": 0,
                        "itt_net_r_mean": 0.25,
                        "itt_ci_95": [-0.5, 1],
                    },
                    "probability": {"sample_count": 2},
                }
            ],
        },
        r"""
      assert.match(text(),/正式时段 ITT/);
      assert.match(text(),/分母依据 eligible_windows/);
      assert.match(text(),/候选 5.*模型等待 10.*执行请求 3/);
      assert.match(text(),/删失 1.*缺失 3/);
      assert.match(text(),/费用\/R.*均值 0.01.*缺失 4/);
      assert.match(text(),/反事实.*非真实成交/);
      assert.match(text(),/假设版本 ohlc-v4/);
      assert.match(text(),/ITT净R均值 0.25.*95%区间 -0.5.*1/);
    """,
    )


def test_reviews_and_freezes_are_collapsible_literal_host_facts():
    attack = '<img src=x onerror="globalThis.pwned=1">'
    _run_js(
        {
            "status": "available",
            "reviews": [
                {
                    "task_id": attack,
                    "run_id": "run-1",
                    "symbol": "BTC",
                    "cohort_id": "cohort-long-12345",
                    "state": "closed",
                    "reason": attack,
                    "net_r": "1.25",
                    "fees": "-0.04",
                    "raw_prior": 65,
                    "review": {
                        "entry_time_ms": 1800000000000,
                        "exit_time_ms": None,
                        "bars_to_entry": 0,
                        "bars_to_exit": None,
                        "mae_r": 0.1,
                        "mfe_r": 1.2,
                        "metrics_status": "partial",
                        "reasons": [attack],
                        "post_exit": {
                            "bars": 5,
                            "tp1_touched": False,
                            "stop_touched": None,
                            "status": "unknown",
                        },
                    },
                    "canonical_review": {"pa": {"reason": attack}},
                }
            ],
            "freeze_windows": [
                {
                    "freeze_id": attack,
                    "status": "prepared",
                    "recorded_at_ms": 1800000000000,
                    "started_at_ms": None,
                    "ended_at_ms": None,
                    "source_commit": attack,
                    "cohort_ids": [attack],
                    "sample_count": None,
                }
            ],
        },
        """
      assert.ok(tagged('details').length>=2);
      assert.ok(tagged('summary').some(n=>n.textContent.includes('run-1')));
      assert.match(text(),/MAE 0.1 R.*MFE 1.2 R/);
      assert.match(text(),/入场棒数 0.*退出棒数 未知/);
      assert.match(text(),/TP1触达 否.*SL触达 未知/);
      assert.match(text(),/原始先验 65%/);
      assert.match(text(),/Host原文/);
      assert.match(text(),/前向起点 未登记/);
      assert.match(text(),/样本数 未知/);
      assert.ok(tagged('pre').some(n=>n.textContent.includes('<img src=x')));
      assert.ok(text().includes('cohort-long-12345'));
      assert.ok(!text().includes('前向观察已开始'));
    """,
    )


def test_cross_venue_touches_remain_host_facts_with_ohlc_scope_explanation():
    _run_js(
        {
            "status": "available",
            "reviews": [
                {
                    "task_id": "cross-venue-task",
                    "cross_venue_touches": {
                        "scope": "closed_ohlc_level_range_contains_not_order_execution",
                        "paired_hours": 2,
                        "unknown_hours": 1,
                        "partial_boundary_hours": 1,
                        "pending_hours": 0,
                        "levels": {
                            "entry": {
                                "both": 1,
                                "source_only": 1,
                                "target_only": 0,
                                "neither": 0,
                                "source_only_rate": 0.5,
                                "target_only_rate": 0,
                            },
                            "stop": {
                                "both": 0,
                                "source_only": 0,
                                "target_only": 1,
                                "neither": 1,
                                "source_only_rate": 0,
                                "target_only_rate": 0.5,
                            },
                            "tp1": {
                                "both": None,
                                "source_only": None,
                                "target_only": None,
                                "neither": None,
                                "source_only_rate": None,
                                "target_only_rate": None,
                            },
                        },
                    },
                }
            ],
        },
        """
      const detail=tagged('details').find(n=>n.textContent.includes('cross-venue-task'));
      assert.ok(detail&&!detail.open);
      assert.match(detail.textContent,/完整同小时.*OHLC.*价位包含比较.*不是成交证据/);
      const host=JSON.parse(detail.children.find(n=>n.tag==='pre').textContent);
      assert.deepEqual(host.cross_venue_touches,{
        scope:'closed_ohlc_level_range_contains_not_order_execution',
        paired_hours:2,unknown_hours:1,partial_boundary_hours:1,pending_hours:0,
        levels:{
          entry:{both:1,source_only:1,target_only:0,neither:0,source_only_rate:.5,target_only_rate:0},
          stop:{both:0,source_only:0,target_only:1,neither:1,source_only_rate:0,target_only_rate:.5},
          tp1:{both:null,source_only:null,target_only:null,neither:null,source_only_rate:null,target_only_rate:null}
        }
      });
    """,
    )


def test_rerender_clears_stale_banners_and_review_list_is_bounded():
    _run_js(
        {
            "status": "available",
            "reviews": [{"task_id": f"task-{i}"} for i in range(105)],
            "alerts": [{"message": "OLD_ALERT"}],
        },
        """
      assert.equal(tagged('details').filter(n=>n.textContent.includes('task-')).length,100);
      render({status:'unavailable',freeze_windows:[]});
      assert.ok(!text().includes('OLD_ALERT')&&!text().includes('task-0'));
      assert.match(text(),/真实前向起点未登记/);
    """,
    )


def test_open_host_details_survive_refresh_without_opening_other_rows():
    _run_js(
        {
            "status": "available",
            "reviews": [{"task_id": "task-a", "run_id": "run-a"}],
            "freeze_windows": [{"freeze_id": "freeze-a", "status": "prepared"}],
        },
        """
      assert.ok(tagged('details').every(n=>!n.open));
      tagged('details')[0].open=true;
      render({status:'unavailable',reviews:[{task_id:'task-b'}, {task_id:'task-a',run_id:'run-a'}],
              freeze_windows:[{freeze_id:'freeze-a',status:'prepared'}]});
      assert.equal(tagged('details').find(n=>n.textContent.includes('task-a')).open,true);
      assert.equal(tagged('details').find(n=>n.textContent.includes('task-b')).open,false);
      assert.equal(tagged('details').find(n=>n.textContent.includes('freeze-a')).open,false);
    """,
    )


def test_formal_dimensions_strata_and_frozen_configuration_remain_literal():
    _run_js(
        {
            "status": "available",
            "formal_groups": [
                {
                    "dim": {
                        "symbol": "ETH",
                        "cohort_id": "formal-cohort",
                        "source": "binance_usdm",
                        "venue": "BINANCE",
                        "timeframe": "1h",
                    },
                    "strata": [
                        {
                            "cycle_position": "trend",
                            "direction": "bullish",
                            "gate_result": "allowed",
                            "scope": "conditional_on_observed_analysis_state",
                            "summary": {
                                "episode_count": 1,
                                "known_count": 1,
                                "missing_count": 0,
                                "censored_count": 0,
                                "itt_net_r_mean": 0,
                                "itt_ci_95": [0, 0],
                            },
                        }
                    ],
                }
            ],
            "freeze_windows": [
                {
                    "freeze_id": "frozen-1",
                    "status": "active",
                    "recorded_at_ms": 0,
                    "started_at_ms": 1,
                    "ended_at_ms": 2,
                    "source_commit": "commit-1",
                    "runtime_assets_digest": "digest-1",
                    "cohort_ids": ["formal-cohort"],
                    "sample_count": 0,
                    "profile": {"model": "host-model"},
                    "execution_policy": {"exit_order_type": "stop_market_tp_limit"},
                }
            ],
        },
        r"""
      assert.match(text(),/ETH.*formal-cohort.*binance_usdm.*BINANCE.*1h/);
      assert.match(text(),/条件分层.*trend.*bullish.*allowed.*conditional_on_observed_analysis_state/);
      assert.match(text(),/ITT净R均值 0.*95%区间 0 – 0/);
      assert.match(text(),/1970-01-01T00:00:00.000Z/);
      assert.match(text(),/前向起点 1970-01-01T00:00:00.001Z/);
      assert.match(text(),/结束时间 1970-01-01T00:00:00.002Z/);
      assert.match(text(),/来源 commit commit-1.*Runtime\/知识摘要 digest-1/);
      assert.match(text(),/样本数 0/);
      const host=tagged('pre').find(n=>n.textContent.includes('frozen-1'));
      assert.equal(JSON.parse(host.textContent).profile.model,'host-model');
      assert.equal(JSON.parse(host.textContent).execution_policy.exit_order_type,'stop_market_tp_limit');
    """,
    )


def test_freeze_list_is_bounded_and_raw_canonical_objects_are_preserved():
    canonical = {"pa": {"reason": "<script>alert('pa')</script>"}, "vpa": {"evidence": ["<&>"]}}
    _run_js(
        {
            "status": "available",
            "reviews": [{"task_id": "canonical-task", "canonical_review": canonical}],
            "freeze_windows": [{"freeze_id": f"freeze-{i}"} for i in range(105)],
        },
        """
      assert.equal(tagged('details').length,101);
      assert.ok(!text().includes('freeze-100'));
      const row=JSON.parse(tagged('pre')[0].textContent);
      assert.equal(row.canonical_review.pa.reason,"<script>alert('pa')</script>");
      assert.deepEqual(row.canonical_review.vpa.evidence,['<&>']);
      assert.match(text(),/有界近期列表/);
    """,
    )


@pytest.mark.parametrize("bad", [None, "", " ", True, False, "NaN", "Infinity", {}, []])
def test_invalid_numeric_fields_never_turn_into_zero(bad):
    _run_js(
        {
            "status": "available",
            "actual_groups": [
                {
                    "plan_count": bad,
                    "probability": {
                        "sample_count": bad,
                        "brier_score": bad,
                        "ece": bad,
                        "bins": [
                            {
                                "count": bad,
                                "mean_prior": bad,
                                "observed_tp_first_rate": bad,
                                "ci_lower": bad,
                                "ci_upper": bad,
                            }
                        ],
                    },
                }
            ],
        },
        """
      assert.match(text(),/计划 未知/);
      assert.match(text(),/可靠性样本 未知 · Brier 未知 · ECE 未知/);
      assert.match(text(),/样本 未知 · 均值 未知 · 实际率 未知 · 95% CI 未知 – 未知/);
    """,
    )


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"status": "unavailable"},
        {
            "status": "available",
            "coverage_groups": [None, 3],
            "actual_groups": "unknown",
            "alerts": [None],
            "formal_groups": [None],
            "counterfactual_statistics": [None],
            "reviews": [None],
            "freeze_windows": [None],
            "basis_groups": [None, 3],
        },
    ],
)
def test_missing_sections_do_not_throw_or_invent_forward_start(payload):
    _run_js(
        payload,
        "assert.match(text(),/未知|未登记|暂无/);assert.ok(!text().includes('前向观察已开始'));",
    )


def test_full_script_parses_and_existing_trading_navigation_is_preserved():
    result = subprocess.run(
        [_node(), "--check", "-"],
        input=_script(),
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=8,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert 'href="/trading"' in DASHBOARD_HTML
