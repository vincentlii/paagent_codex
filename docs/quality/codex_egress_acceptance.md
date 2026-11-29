# Codex域名出站控制与验收

本项对应简化v1 I11和审查报告R17。目标Ubuntu已完成隔离Squid九项安全断言、单进程DNS TTL刷新、IPv4/IPv6切换与私网拒绝、隔离nft、安装回滚、代理恢复、Worker依赖及systemd系统调用验证。候选536c5a9修复了旧配置终止真实CLI的问题，Windows与目标Ubuntu非live各通过2967项。真实CLI在隔离场景通过systemd、nft和Squid完成两次TLS Responses及样例stdio MCP。现装`d5b8826`已按维护顺序完成配置合并和暂停安装，随后经正式代理完成XAU、BTC、ETH三角色真实任务。真实浏览器验收已由用户在2026-11-15明确跳过。[隔离证据](pa_vpa_v1_implementation.md#i11a-目标linux代理nft与systemd组件) [现装版](evidence/pa_vpa_v1_i12_d5b8826_paused_install.json) [三品种回执](evidence/pa_vpa_v1_d5b8826_live_analysis_open.json)

## 访问链与控制位置

生产Worker的Codex客户端用ChatGPT认证，现有Evidence MCP通过stdio子进程读取冻结材料。模型及认证请求由客户端发起。v1的策略子Agent研究按D08关闭。

Codex内置的命令网络代理不覆盖客户端模型/认证连接，也不覆盖独立MCP连接。因此本实现使用服务外层的专用Squid和nftables，覆盖分析用户进程及子进程的IPv4/IPv6出站。代理按域名解析DNS/CDN，TLS由客户端到目标端到端校验。[Codex网络控制范围](https://learn.chatgpt.com/docs/agent-approvals-security)

2026-11-30北京时间现场确认，正式Worker的精确主机清单为`chatgpt.com`及`auth.openai.com`。冻结任务所用Codex CLI为`0.162.0`，二进制SHA-256为`61b0194f3bb6534439c8d26a3ed57d0805f84b884588b761795323eeb92fcf70`，与成功自然任务的冻结值相等。代理及专用UID防火墙处于活动状态，Worker禁止提权，地址族仅`AF_INET`、`AF_INET6`，使用私有临时目录和严格系统保护。额外Provider或认证目标经明确核对后，由管理员在独立清单逐个加入。禁止通配、父域放行、IP和URL。验证器只输出主机数量。

首次同版手动任务期间，现有认证文件的修改时钟从`1794976988523750815`更新至`1795960810606880014`纳秒，权限为`0600`且归专用Worker账户，认证投影保持健康。6条已收自然任务也取得完整结果。该范围现场验证了二进制、出站和已有认证的实跑。代理设置`access_log none`，OAuth事务的具体请求和响应没有现场日志证据，凭据内容也未读取。继续按原配置运行。[三品种回执](evidence/pa_vpa_v1_d5b8826_live_analysis_open.json) [自然样本](evidence/pa_vpa_v1_v02_first_two_closes.json)

生产部署使用以下独立资源。

| 资源 | 职责 |
| --- | --- |
| deploy/egress/allowed-domains.txt | 精确域名初始清单 |
| deploy/egress/squid.conf | 127.0.0.1的18443端口，仅CONNECT到清单主机的443，peek ClientHello后按白名单SNI splice，拒绝已解析的私网/回环/链路本地地址 |
| deploy/egress/proxy.env | root管理的最终代理变量文件 |
| deploy/egress/codex.nft | 独立inet表，仅允许pa-agent-codex用户到代理的IPv4端口，其余该用户出站拒绝 |
| pa-agent-codex-egress.service | 启动时原子加载本项目防火墙表，服务停止后规则继续保留 |
| pa-agent-codex-proxy.service | 独立pa-agent-egress用户运行Squid，系统目录只读，隐藏应用状态及凭据目录 |
| pa-agent-codex-egress.conf | Worker依赖防火墙与代理，追加最终环境文件，移除NO_PROXY，限制新建套接字为IPv4/IPv6 |
| deploy/install_codex_egress.sh | 停止分析服务后校验并安装，保留已有明确域名清单，安装结束交给现场验收 |

MCP的stdio通信无额外网络放行。Worker服务限制新建套接字族为IPv4/IPv6，约束通过本地AF_UNIX解析服务委托DNS的通道。实际CLI、缓存认证与stdio兼容属于Linux必验。v1不开放旧研究的本地HTTP挑战端点。交易执行Worker使用自己的用户和服务，域名代理与防火墙规则只绑定分析用户。

Worker同时限制系统调用ABI为native，并隐藏常见本地解析/DBus路径。三个io_uring调用返回ENOSYS，兼容会探测该能力的CLI，同时继续拒绝这三个调用。目标Linux已复核stdio、地址族、替代ABI及io_uring拒绝效果。[CLI与系统调用回执](evidence/pa_vpa_v1_i11_cli_systemd.json)

Squid以精确dstdomain和-n规则禁用IP URL的反向DNS匹配，拒绝非CONNECT和非443连接。UID级防火墙约束直接连接、NO_PROXY和UDP绕行。代理解析目标域名，适应正常DNS/CDN地址变化。日志禁用URL访问记录及缓存调试输出，端点验证只记录固定测试名称和状态。[Squid ACL](https://www.squid-cache.org/Doc/config/acl/) [日志配置](https://www.squid-cache.org/Doc/config/access_log/) [nftables元信息匹配](https://wiki.nftables.org/wiki-nftables/index.php/Quick_reference-nftables_in_10_minutes)

TLS ClientHello经peek后，白名单SNI才可splice，其他路径terminate。客户端继续核验目标服务器证书。Squid官方规则在无SNI时使用CONNECT目标作为server_name，因此该情形须现场记录其实际行为。此规则约束CONNECT及可见SNI，HTTP请求内容和加密ClientHello仍属于TLS通道内的信息。Linux需要覆盖错配SNI、无SNI、非TLS及该CLI实际握手的测试，完整生效结论保持待验。[Squid peek/splice](https://www.squid-cache.org/Doc/config/ssl_bump/) [server_name语义](https://www.squid-cache.org/Doc/config/acl/)

Squid需要可初始化的静态TLS context来维持ClientHello检查。安装器在本机生成独立的自签名终端证书/key，basicConstraints限定CA:FALSE；代理按peek/splice转发，客户端的信任存储由原环境管理。私钥为root所有、pa-agent-egress组可读的0640文件。已有完整证书对沿用并核对有效期、public key匹配。该本地context证书与用户Provider密钥分别管理。必须现场验证启动后ssl-bump检查保持生效，包括错配SNI终止，不能只依据parse通过。

## Linux准备与安装

按I12先核验暂停状态、分析任务和执行计划。Codex分析队列必须排空，停止分析Worker后才安装。交易执行Worker继续按原计划对账与保护。已接受任务的协议、会话与历史输出沿自身冻结身份。

在独立Linux环境先安装发行版支持的Squid 5–7 OpenSSL构建、nftables及现有Python环境。SSL ClientHello检查要求Squid编译选项含--with-openssl，部分发行版使用单独的squid-openssl包。v8移除了本配置使用的指令，安装器会拒绝该主版本。当前Windows已完成Bash语法和本地契约测试，Linux语义及实际包版本仍须确认。

基础安装器deploy/install_vps.sh准备项目用户和Python包后，本v1必须再执行出站安装器。以下路径均为既有Linux部署布局。

```bash
sudo /opt/pa-agent/deploy/install_codex_egress.sh
sudo systemctl restart pa-agent-codex-egress.service
sudo systemctl start pa-agent-codex-proxy.service
sudo systemctl start pa-agent-codex-worker.service
```

管理员需要调整域名时，传入已核对的独立清单。

```bash
sudo /opt/pa-agent/deploy/install_codex_egress.sh /root/codex-exact-domains.txt
```

安装前拒绝仍活动的分析Worker/代理，要求现有分析用户和必要可执行文件。先校验域名，暂存副本再校验，随后Squid parse和nft --check通过才替换策略文件并安装systemd drop-in。替换前备份九个既有目标文件，提交失败时恢复旧文件及权限、移除本次新文件并重载systemd。恢复失败则保留暂存备份及固定错误提示，交由管理员处理。过程失败时不启动Worker，修复后重新校验和安装。原防火墙表继续约束分析用户；表的刷新及新规则由nft一次事务提交。

管理员应核对systemctl cat的最终合并结果，包括本项目drop-in与其他本机覆盖，确认依赖、User和代理变量。最终文件必须root所有，分析和代理用户无写权限。安装后仍需新鲜验收回执才能进入v1前向。

## 隔离环境必须验证的结果

1. 以实际分析UID访问清单HTTPS目标，代理可用。IP字面量、非清单域名、伪子域、其他端口、普通HTTP、私网及云元数据地址均被拒绝。错配SNI必须终止，单列无SNI及非TLS结果。
2. 清空代理或设置NO_PROXY后，分析UID的直接IPv4、IPv6和DNS/UDP访问被防火墙拒绝。验证systemd-resolved/DBus等本地AF_UNIX委托路径受限。检查inet表作用域及计数，核对其他用户的原有网络访问。
3. 为白名单测试主机构造至少两次DNS地址变化及IPv4/IPv6路径，确认代理解析与拒绝私网的行为。测试在隔离网络内进行，记录解析/连接结果，保留未知。
4. 以实际CLI和只读MCP走完整冻结任务，校验结果和知识读取。按受支持的认证流程验证刷新，输出仅保留认证状态。密码、token、auth.json内容由本人处理。
5. 检查代理退出时Worker被依赖停止，代理重启和规则重复加载可恢复，重启系统后规则与服务启动顺序有效。规则校验或代理配置错误时Worker保持不可用，Host按运行失败报告。合成旧环境文件代理覆盖并核对最终值。注入文件安装、daemon-reload和恢复失败，验证九文件回滚及备份保留。
6. 对比部署前后固定知识/Runtime/源码指纹、权限及任务cohort，记录允许、拒绝、DNS/CDN、MCP、认证和恢复各自回执。Linux not-live与产品canary另按I10/V01执行。

命令级代理开关和静态文件检查仅证明相应配置，完整生效结论以上述内核与进程结果为准。认证可用性按官方缓存/刷新语义验收。[Codex认证](https://learn.chatgpt.com/docs/auth)

## 故障恢复

保持Host暂停，等待或取消有明确归属的分析交付后停止分析Worker。保存失败时的域名清单摘要、规则计数和安全状态，排查CLI版本及实际被拒目标。恢复此前验收的清单和策略，重新执行安装器的parse与nft检查，再启动防火墙、代理并重做允许/拒绝验证，最后显式启动分析Worker。

停止防火墙oneshot不会删除规则。彻底撤销本组件属于维护操作，须先停止分析Worker并防止再次启动，移除其egress.conf及本组件服务后再显式删除本项目的pa_agent_codex_egress表，随后daemon-reload。其他防火墙表由其原管理者维护。v1恢复运行仍需完成域名控制的独立验收。
