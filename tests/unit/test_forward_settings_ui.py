"""Execute the shipped trading-page script against a small, event-driven DOM."""

# ruff: noqa: RUF001 -- assertions intentionally match localized UI punctuation.

from __future__ import annotations

import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from pa_agent.trading_page import TRADING_HTML


class _FormDOM(HTMLParser):
    def __init__(self):
        super().__init__()
        self.nodes = {}
        self.select = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.nodes[attrs["id"]] = {"tag": tag, "attrs": attrs, "options": []}
        if tag == "select":
            self.select = attrs.get("id")
        elif tag == "option" and self.select:
            self.nodes[self.select]["options"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "select":
            self.select = None


_HARNESS = r"""
const vm=require('node:vm'),assert=require('node:assert/strict');
const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
class Element {
  constructor(tag='',attrs={},options=[]){
    this.tag=tag;this.children=[];this.attrs=attrs;this.events={};this._text='';
    this.disabled=Object.hasOwn(attrs,'disabled');this._value=attrs.value||'';
    for(const attrs of options)this.append(new Element('option',attrs));
    if(tag==='select')this._value=(options.find(o=>Object.hasOwn(o,'selected'))||options[0])?.value||'';
  }
  get value(){return this._value}
  set value(value){this._value=String(value);if(this.tag==='select'&&!this.children.some(o=>o.value===this._value))this._value=''}
  append(...children){this.children.push(...children)}
  replaceChildren(...children){this.children=children;this._text=''}
  set textContent(value){this._text=String(value);this.children=[]}
  get textContent(){return this._text+this.children.map(c=>c.textContent||'').join('')}
  setAttribute(key,value){this.attrs[key]=String(value)}
  addEventListener(key,handler){(this.events[key]??=[]).push(handler)}
  querySelectorAll(){return []}
  showModal(){}
  close(){}
  async fire(type){if(type==='click'&&this.disabled)return;for(const fn of this.events[type]||[])await fn({target:this,type})}
}
const nodes=Object.fromEntries(Object.entries(input.nodes).map(([id,n])=>[id,new Element(n.tag,n.attrs,n.options)]));
const calls=[],redirects=[];
const data={health:{state:'running'},runtime:{},demo_execution_settings:{supported:true,
  control_generation:8,pending:false,desired:{notional_usdt:'500',limit_validity_hours:3,generation:1},
  applied:{notional_usdt:'500',limit_validity_hours:3,generation:1}}};
let postStatus=202,postHook=()=>{};
const context=vm.createContext({console,AbortController,
  document:{getElementById:id=>{assert.ok(nodes[id],`missing form element ${id}`);return nodes[id]},
    createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag)},
  location:{replace:url=>redirects.push(url)},setInterval:()=>0,setTimeout:()=>0,clearTimeout:()=>{},
  fetch:async(url,options={})=>{calls.push({url,options});if(options.method==='POST'){
    postHook();return {status:postStatus,ok:postStatus>=200&&postStatus<300};
  }return {status:200,ok:true,json:async()=>data}}});
const run=source=>vm.runInContext(source,context,{timeout:1000});
vm.runInContext(input.script,context,{timeout:1000});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const posts=()=>calls.filter(c=>c.options.method==='POST');
const render=()=>{context.data=data;run('render(data)')};
const mode=()=>{assert.ok(nodes['demo-stop-exit-mode'],'missing exit-mode control');return nodes['demo-stop-exit-mode']};
const status=()=>nodes['demo-settings-status'].textContent;
const dirty=()=>run('demoSettingsDirty');
async function choose(value){mode().value=value;await mode().fire('change')}
async function edit(id,value){nodes[id].value=value;await nodes[id].fire('input')}
async function save(){await nodes['save-demo-settings'].fire('click')}
function setMode(value){for(const policy of [data.demo_execution_settings.desired,data.demo_execution_settings.applied]){
  if(value==='absent')delete policy.stop_exit_mode;else policy.stop_exit_mode=value;
}}
(async()=>{await tick();await tick();render();
  await vm.runInNewContext('(async()=>{'+input.scenario+'})()',{
    assert,nodes,data,calls,posts,render,mode,status,dirty,choose,edit,save,setMode,run,
    setPostStatus:value=>{postStatus=value},setPostHook:fn=>{postHook=fn},redirects
  },{timeout:1000});
})().catch(error=>{console.error(error);process.exitCode=1});
"""


def _run_js(scenario):
    node = shutil.which("node")
    if node is None and Path("D:/nodejs/node.exe").is_file():
        node = "D:/nodejs/node.exe"
    if node is None:
        pytest.skip("Node.js is required for trading form behavior checks")
    dom = _FormDOM()
    dom.feed(TRADING_HTML)
    script = re.search(r"<script>(.*?)</script>", TRADING_HTML, re.DOTALL).group(1)
    result = subprocess.run(
        [node, "-e", _HARNESS],
        input=json.dumps({"nodes": dom.nodes, "script": script, "scenario": scenario}),
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=8,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("value", "selected", "label"),
    [
        ("absent", "", "沿用历史/未指定"),
        (None, "", "沿用历史/未指定"),
        ("market", "market", "市价止损/限价止盈"),
        ("limit", "limit", "双限价退出"),
    ],
)
def test_forward_exit_mode_reads_desired_and_applied(value, selected, label):
    _run_js(
        f"setMode({json.dumps(value)});render();"
        f"assert.equal(mode().value,{json.dumps(selected)});"
        f"assert.ok(status().includes({json.dumps(label)}));"
        "assert.ok(status().includes('Host 已生效'));assert.equal(posts().length,0);"
    )


@pytest.mark.parametrize("value", ["market", "limit", ""])
def test_forward_exit_mode_saves_only_on_click_with_auth_and_cas(value):
    _run_js(
        ("setMode('limit');" if value != "limit" else "setMode(null);")
        + f"render();await choose({json.dumps(value)});"
        + "assert.equal(posts().length,0);assert.equal(dirty(),true);render();"
        + f"assert.equal(mode().value,{json.dumps(value)});await save();"
        + "assert.equal(posts().length,1);const call=posts()[0];"
        + "assert.equal(call.url,'/api/demo-execution-settings');"
        + "assert.equal(call.options.credentials,'same-origin');"
        + "assert.equal(call.options.headers['X-PA-Agent-Control'],'1');"
        + "assert.equal(call.options.headers['Content-Type'],'application/json');"
        + "const payload=JSON.parse(call.options.body);assert.equal(payload.expected_generation,8);"
        + "assert.equal(payload.settings.notional_usdt,'500');"
        + "assert.equal(payload.settings.limit_validity_hours,3);"
        + f"assert.equal(payload.settings.stop_exit_mode,{json.dumps(value or None)});"
        + "assert.equal(Object.keys(payload.settings).length,3);assert.equal(dirty(),false);"
    )


@pytest.mark.parametrize("value", ["absent", None, "market", "limit"])
def test_forward_amount_ttl_save_preserves_other_policies(value):
    _run_js(
        f"setMode({json.dumps(value)});"
        + "for(const p of [data.demo_execution_settings.desired,data.demo_execution_settings.applied]){"
        + "p.min_net_rr='1.25';p.stop_entry_policy={protocol:'stop_limit_entry_v1',max_bps:'5',max_risk_fraction:'0.1'}}"
        + "render();await edit('demo-notional','750');await edit('demo-validity','6');await save();"
        + "const payload=JSON.parse(posts()[0].options.body);"
        + "assert.equal(JSON.stringify(payload),JSON.stringify({expected_generation:8,settings:{notional_usdt:'750',limit_validity_hours:6}}));"
        + "assert.ok(status().includes('1.25'));assert.ok(status().includes('5 bps'));"
        + "assert.ok(status().includes('0.1R'));"
    )


def test_forward_edit_revert_reset_and_polling_share_one_baseline():
    _run_js(r"""
setMode('limit');render();await choose('market');assert.equal(dirty(),true);
await choose('limit');assert.equal(dirty(),false);
await edit('demo-notional','750');await choose('market');
data.demo_execution_settings.desired.stop_exit_mode=null;
data.demo_execution_settings.desired.notional_usdt='900';
data.demo_execution_settings.control_generation=9;render();
assert.equal(mode().value,'market');assert.equal(nodes['demo-notional'].value,'750');
assert.equal(posts().length,0);assert.equal(run('demoSettingsGeneration'),8);
assert.ok(status().includes('其他操作更新'));
await nodes['reset-demo-settings'].fire('click');
assert.equal(mode().value,'');assert.equal(nodes['demo-notional'].value,'900');
assert.equal(dirty(),false);assert.equal(run('demoSettingsGeneration'),9);
assert.equal(posts().length,0);assert.equal(nodes['reset-demo-settings'].disabled,true);
""")


def test_forward_pending_reports_both_policies_without_claiming_applied():
    _run_js(r"""
setMode('limit');data.demo_execution_settings.desired.stop_exit_mode='market';
data.demo_execution_settings.pending=true;render();assert.equal(mode().value,'market');
assert.ok(status().includes('等待 Host 空闲后生效'));
assert.ok(status().includes('当前：')&&status().includes('双限价退出'));
assert.ok(status().includes('待生效：')&&status().includes('市价止损/限价止盈'));
assert.ok(!status().includes('Host 已生效'));assert.equal(posts().length,0);
""")


def test_forward_save_acknowledgement_waits_for_host_and_locks_inflight_form():
    _run_js(r"""
setMode('limit');render();await choose('market');
setPostHook(()=>{
  for(const id of ['demo-notional','demo-validity','demo-stop-exit-mode','reset-demo-settings','save-demo-settings'])
    assert.equal(nodes[id].disabled,true,id);
  data.demo_execution_settings.desired.stop_exit_mode='market';
  data.demo_execution_settings.control_generation=9;
  data.demo_execution_settings.pending=true;
});
await save();assert.equal(posts().length,1);assert.equal(dirty(),false);
assert.equal(mode().value,'market');assert.equal(run('demoSettingsGeneration'),9);
assert.ok(status().includes('等待 Host 空闲后生效'));assert.ok(!status().includes('Host 已生效'));
data.demo_execution_settings.applied.stop_exit_mode='market';
data.demo_execution_settings.pending=false;render();
assert.ok(status().includes('Host 已生效'));assert.ok(!status().includes('双限价退出'));
assert.equal(posts().length,1);
""")


def test_forward_unknown_exit_mode_is_not_legacy_or_market():
    _run_js(r"""
setMode('future_mode');render();assert.equal(mode().value,'unknown');
assert.ok(status().includes('未知'));assert.ok(!status().includes('Host 已生效'));
assert.ok(!status().includes('USDT / 3 小时 / 沿用历史/未指定'));
assert.equal(nodes['save-demo-settings'].disabled,true);await save();assert.equal(posts().length,0);
""")


def test_forward_missing_optional_policy_stays_unspecified_not_zero():
    _run_js(r"""
setMode(null);render();
assert.ok(status().includes('最低净 RR：沿用历史/未指定'));
assert.ok(status().includes('突破触发容忍：沿用历史/未指定'));
for(const p of [data.demo_execution_settings.desired,data.demo_execution_settings.applied]){
  p.min_net_rr='invalid';p.stop_entry_policy={protocol:'future_mode',max_bps:'5',max_risk_fraction:'0.1'};
}
render();assert.ok(status().includes('最低净 RR：未知'));
assert.ok(status().includes('突破触发容忍：未知'));
assert.ok(!status().includes('5 bps'));assert.ok(!status().includes('0.1R'));
assert.equal(posts().length,0);
""")


@pytest.mark.parametrize("state", ["running", "paused"])
def test_forward_supported_host_still_accepts_explicit_save(state):
    _run_js(
        f"data.health.state={json.dumps(state)};render();await choose('market');await save();"
        "assert.equal(posts().length,1);"
    )


@pytest.mark.parametrize("state", ["offline", "stale", "unknown"])
def test_forward_unhealthy_host_cannot_save(state):
    _run_js(
        f"setMode('market');data.health.state={json.dumps(state)};render();"
        "assert.equal(nodes['save-demo-settings'].disabled,true);await save();"
        "assert.equal(posts().length,0);assert.ok(!status().includes('Host 已生效'));"
    )


@pytest.mark.parametrize("missing", ["supported", "applied", "desired", "pending", "generation"])
def test_forward_unknown_projection_is_never_enabled_or_saved(missing):
    _run_js(
        "setMode('market');"
        + {
            "supported": "data.demo_execution_settings.supported=false;",
            "applied": "data.demo_execution_settings.applied=null;",
            "desired": "data.demo_execution_settings.desired=null;",
            "pending": "delete data.demo_execution_settings.pending;",
            "generation": "delete data.demo_execution_settings.control_generation;",
        }[missing]
        + "render();assert.ok(!status().includes('Host 已生效'));"
        + "assert.equal(nodes['save-demo-settings'].disabled,true);await save();assert.equal(posts().length,0);"
    )


@pytest.mark.parametrize("code", [401, 409, 503])
def test_forward_failed_save_keeps_draft_and_never_claims_success(code):
    _run_js(
        f"setMode('limit');render();await choose('market');setPostStatus({code});await save();"
        + "assert.equal(posts().length,1);assert.equal(dirty(),true);assert.equal(mode().value,'market');"
        + (
            "assert.equal(redirects[0],'/login');"
            if code == 401
            else "assert.ok(status().includes('保存未确认'));"
        )
    )


def test_forward_policy_copy_and_editable_scope():
    dom = _FormDOM()
    dom.feed(TRADING_HTML)
    assert {key for key in dom.nodes if key.startswith("demo-")} == {
        "demo-settings-title",
        "demo-settings-status",
        "demo-notional",
        "demo-validity",
        "demo-stop-exit-mode",
        "demo-fills",
    }
    assert "已有任务、挂单和持仓保持各自冻结的退出方式，不重新绑定" in TRADING_HTML
    assert "最低净 RR 与突破触发容忍只读" in TRADING_HTML
