# VPS备份外盘归档与保留策略

## 范围与恢复原则

用户于2026-10-29授权将日常运行不读取的旧备份和历史发布资料迁移到E盘，完整校验后删除
VPS原件。只操作`/var/backups/pa-agent`及`/var/backups/pa-agent-demo`下的明确旧目录；
不移动或删除`/var/lib`生产数据库、原始分析记录、Frozen jobs、接受标记、恢复任务、订单或凭据。
既有ICT源码、面板改动和测试不属于本次任务。

E盘已通过系统信息确认：USB THUNDEROBOT、exFAT、卷序列号1252487922，初始可用约971 GB。
本次归档目标为`E:/PAAgent_Archives/VPS_43.155.205.49/20261029-backup-cleanup/`。
归档含私有运行记录，外盘应妥善保管；VPS原件移除后，旧资料可能只剩这份外盘副本，校验不
等于后续介质不会损坏。建议另留一份离线副本，不自动上传第三方。

归档采用`sha256_object_tar_v1`：相同内容只存一份SHA-256对象，原目录、文件路径、owner、
mode及纳秒mtime完整保存在digest-bound清单。17142份唯一内容共5.27 GB，覆盖原14.29 GB。
不能把objects目录当作原备份直接解包使用。先核对`verified.json`中的压缩包SHA-256及恢复
脚本摘要，再在Linux运行`sudo python restore_archive.py paagent-history.tar.gz 一个不存在的新目录`。
恢复器完整校验对象后按清单复制成独立文件，不用hardlink，保留UID/GID、权限、时间与路径；
恢复备份还需核对原manifest及SQLite quick_check。归档相对根为`/var/backups`，不能直接覆盖生产运行目录。
执行sudo前须核对旁路`restore_archive.py`摘要等于`verified.json.restore_script_sha256`，或从
已验证压缩包提取脚本。完整恢复临时缓存约5.27 GB，另需14.29 GB输出及文件系统开销，建议
准备至少25 GB空闲隔离恢复卷；默认缓存为/tmp，可用`sudo env TMPDIR=/恢复缓存卷 python ...`
明确指定有足够空间的缓存目录，不能假设当前VPS临时目录足够。
实际恢复数据库前暂停并停止对应服务、备份当前数据、审查版本兼容；旧Frozen Job不自动续跑。

## 保留与校验设计

迁移前VPS备份占19.89 GB：14份全量Host备份占19.33 GB，发布资料约0.55 GB；另有约24 MB
Demo备份。全量无压缩/去重，重复保存冻结知识/行情、数据库和原记录是主要原因，不是19 GB源码。

VPS保留最近3份Host全量及最近3份Demo备份，先逐文件核验其原manifest，再检查SQLite完整性；
保留当前`cycle-readiness-20261029`及前版`structure-protection-20261026`发布目录。
旧版本文档引用的备份路径可能已归档；需要这些更早恢复点时先从外盘恢复，不能认定资料丢失。

PA/VPA审查：不修改事实、历史结果、交易判断或权限。工程审查：只停止备份timer并确认backup
service不在执行，四项运行服务持续工作；E盘身份、传输退出状态、压缩包校验及逐成员内容/数量/
大小及清单中的Unix owner/mode/mtime均校验，删除前再次核对外盘身份及源完整文件集合/哈希，任何失败保留源。
保留`.partial`至全部验证成功，避免把中断压缩包误当归档成功。tar直接流向E盘，VPS不额外占用
一个大压缩包。异常路径恢复timer原启用状态，删除仅按白名单真实路径、拒绝symlink。

未来Host保留数通过独立systemd drop-in改为3：先清空ExecStart，再设置原备份命令的`--keep 3`；
每日timer、原程序/源码默认14不改，安装base unit不会覆盖独立drop-in。Demo仅本次保留3份，
其程序没有新增自动保留逻辑。未来自动轮换不自动写入可能离线的E盘，外盘长期归档需定期执行。

## 本次证据

准备清单：38个旧目录、204033个文件、218907个文件/目录条目，逻辑大小14294626100字节；
manifest SHA-256为`d8014788a32386338c9978c2a73ce50bbbd46217a100f1dd84410c0ebe3450d6`。
审计脚本及回执位于忽略的`docs/changelog/releases/20261029-backup-archive/`；
VPS操作回执位于`/var/backups/pa-agent/archive-operations/20261029-e-drive/`；完整清单已在外盘
压缩包和`ARCHIVE_MANIFEST.json.gz`保留，源临时清单核验后清理，不保留重复大索引。

首次流式压缩因Python3.11对stream模式compresslevel参数不兼容在初始化阶段停止（仅21字节
不完整包），已保留错误、恢复timer，源未删；最小复现后改为GzipFile包tar流并通过字节往返。
随后实测网络约0.65 MiB/s，主动停止尚未完成的重复全量传输，保留日志、源文件及恢复timer，
转为上述内容去重格式。该变化不改任何历史数据；隔离恢复测试已通过独立inode、分别的mode/
纳秒时间及损坏对象拒绝，且失败时不创建恢复目标。不能把这些中止算成已完整归档。

## 完成结果（2026-10-29）

E盘完整归档`paagent-history.tar.gz`为1221842772字节（约1.22 GB）；压缩包SHA-256为
`090d4defd2602ffe36b18f1b7872dcee5f084bf7d90cc017b70cac60e0139b70`。
17142份唯一对象逐一重读校验，204033个原文件全部通过内容/大小绑定及完整218907条路径/权限
清单校验，逻辑内容14294626100字节。恢复脚本SHA-256为
`5da5d6f9e896d8249cbffc97de83fbddd7b03b01b004f24bf03d5c5e6d991810`。
完整外盘解压恢复未执行，验证范围是完整压缩/对象/原路径清单校验及Linux隔离恢复样例，不能
把样例称为全量灾备演练。恢复说明、SHA256SUMS、原校验及源删除回执均在同一外盘目录。

删除前再次校验全部204033个源文件、218907条集合与metadata，全部一致后删除38个明确旧目录。
释放文件系统分配空间14876950528字节（约14.88 GB）；另清理64 MB临时清单。
PA Agent备份目录由约19.89 GB降为5019238400字节（约5.02 GB），Demo备份保留13504512字节。
最终VPS可用20173512704字节（约20.17 GB），初始约5.36 GB；期间自然运行仍有新数据写入，
不能把前后free差与删除大小当作严格恒等式。

保留Host：20261027T192610Z、20261028T165157Z、20261028T192002Z；Demo保留
1792948253064、1793023486362、1793206360373。三份Host/三份Demo原manifest及SQLite完整性
已核验。独立drop-in `retention.conf`读回有效`--keep 3`，timer恢复active/enabled，下一次
2026-10-30 03:20:28 CST；没有启动额外备份、重启四运行服务或修改生产状态。

最终四服务active/running且NRestarts=0，Host running74、无恢复或控制错误；Demo ready、
七项coverage全true，空仓空单。清理未涉及程序、运行库、生产记录、Frozen任务、凭据或订单。
外盘两份失败/中断临时压缩包在正式归档及删除回执均核验后移除，原错误日志保留。
用户本次未要求commit或重新发布应用；只修改现场备份保留配置并更新本地知识记录。
