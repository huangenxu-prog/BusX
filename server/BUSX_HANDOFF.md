# BusX 绍兴公交服务端交接

开发分支 `integration/shaoxing-data`，起点 `7accd462ae85305fce39db2c8a371dea1ade96d7`。部署记录的 `DEPLOY_OK` 行给出安装版本的完整 Git SHA。应用访问入口为内部 HTTP 服务 127.0.0.1:8788，实时适配器使用原有的 127.0.0.1:8787。

## 验收状态

| 层次 | 已取得的证据 |
|---|---|
| 代码 | 完成下述治理、审批保护、批量查询、版本切换、备份和回滚工具 |
| 模拟 SQLite 与上游 | 原有 16 项与新增 15 项测试通过，涵盖历史多数冲突、倒置端点、环线重复停靠、身份歧义、两线路分别回包、官方修订、退役、超时、并发上限、缓存容量和事务失败 |
| HTTP 和部署演练 | Linux 临时目录中的合成 19 站样本，实际启动 Python HTTP 服务。首次部署、启动失败后恢复旧服务、显式回滚到初始数据库均已演练。systemctl 是进程管理替身，unit 另经 systemd-analyze verify 检查 |
| 小样本性能 | 4 并发混合静态、健康和未获审批的批量查询，200 次 HTTP 200。中位 4.90 ms、P95 11.22 ms、最大 17.55 ms、API 进程峰值 RSS 19,288 KiB。该结果来自开发机单区段样本 |
| 真实数据库与生产 | 本次没有生产库副本、SSH 或真实 8787 返回。647 条线路、317 个已有站序区段、862 个待恢复区段和 1 个实时区段均为接管基线。新增覆盖量、未决冲突清单、生产资源占用、systemd 启动及运营中 ETA 均待现场验收 |

## 治理与审核

`busx_govern.py` 读现有完整线路详情、官方关系、区段所属线路和站点主表。线路名归一化仅用于找候选。每个站序须在该官方区段内对应唯一同名官方站，并与主表的字符串编号及站名一致。整条线路还须满足站数、端点和顺序约束，同一来源详情被多个区段完整匹配时隔离。重复原始行只记作一个选项。端点元数据相反时以有证据的实际站序写入融合表。环线须获得完整有序详情，重复停靠保留每次 position。无可信父子编号、缺号、占位、断序、无法消歧的同名站或多方向冲突进入审核。原始表继续保存原编号与关系。该工具只恢复可确认的既有官方区段，没有为缺号站点分配新编号。

默认预览；`--apply` 在同一个 SQLite 写事务中写入缺失的静态序列、修订、失效标记及审计事件。已有站序与新证据不符时保留原序并暂停该区段的实时映射。每个区段的最近一次判定、历史判定、涉及编号、候选详情、冲突站序和修订指纹可从 `busx_govern_history` 和 JSON 报告核对。证据不足的已激活区段也会暂停，部署会复核既有 D1001 基准。旧的 `busx_restore.py` 可独立预览原先的纯官方静态候选；部署默认采用交叉核验规则。

`busx_approve.py` 继续单独审批方向，`busx_approve_stop.py` 继续按方向、站序和物理站分别审批。审批要求完整站序与已发布静态序列相同，物理站要求坐标差在原定 30 米内且无身份冲突。打印预览后使用原有 `--reviewed --apply` 参数。不能由站名、坐标邻近或站序出现次数单独推断物理站。已证实的停运区段从线路和站点线路列表中滤除，按区段编号仍可查历史站表。

### 两类增量输入

1. 实时来源的既有线路详情由 `python3 busx_sync.py --db "$db" --authorized --line-id <来源方向编号>` 刷新。命令只接受已登记方向，每批最多 10 个，使用原有一天 TTL、5 秒请求间隔，遇错中止。线路身份、顺序、站点编号、方向及坐标相同时保留审批。证据变更保留前后记录，暂停方向并要求逐站复核。之后重新运行治理、方向审批和物理站审批。
2. 官方更新采用人工确认来源的本地 UTF-8 JSON，每个出现的区段给完整当前站序。用 `python3 busx_govern.py --db "$db" --official-current official.json` 预览，复核后加 `--apply`。未出现的区段不作删除。修订须附可追溯的版本或原始文件摘要；修改已导入修订时填上一次报告中的 `revision_sha256` 到 `supersedes`。字段 `line_id` 可选，提供时核验官方父线路。下面是**格式示例**，仅可用于测试数据库。

```json
[{"segment_id":"10","line_id":"1","revision":"sample-export-v1","stops":[{"position":1,"station_id":"001","station_name":"甲"},{"position":2,"station_id":"002","station_name":"乙"}]}]
```

明确停运使用 `{"segment_id":"10","revision":"sample-retirement","operating_status":"retired"}`（放在数组内，已有修订还需 supersedes）。单凭旧记录的年份、站名或近期无车不足以判断停运。没有来源详情时，明确选定的完整官方现行修订可以恢复两端不同、编号和站名均一致的静态区段。官方凭证认证、原始接口字段到此文件格式的转换、新线路/新区段/新站点主档的首次建档、历史别名考证仍需要实际数据及字段说明。定时自动抓取未启用。

## 安装与回滚

在 Ubuntu 服务器使用 root，或对整个命令使用 sudo。需要 git、python3、systemd、ss 和 flock。部署期间暂停自行运行的 BusX 数据导入或审批程序。固定使用本交付提交时，在下方 checkout 后执行 `git -C "$work/BusX" reset --keep <交付完整SHA>`（只针对刚创建的临时克隆），再运行脚本。

```bash
work=$(mktemp -d) && git clone --single-branch -b integration/shaoxing-data https://github.com/huangenxu-prog/BusX.git "$work/BusX" && bash "$work/BusX/server/busx_deploy.sh"
```

脚本先运行回归与生产库只读验收、生成全市治理预览、做 SQLite 在线备份，然后事务治理、索引检查、再验收、切换 release、启用专用 systemd unit、测试真实 HTTP 入口。安装范围为 /opt/busx-fusion/managed、融合库和 busx-fusion-api.service。已被其他服务占用的 8788 或非本工具管理的同名 unit 会导致退出。服务器和数据库备份需有足够磁盘空间。

```bash
run=$(readlink -f /opt/busx-fusion/managed/last-deploy)
cat "$run/after.json" "$run/http.json"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["counts"]); print(d["invalid_details"])' "$run/governance.json"
python3 /opt/busx-fusion/managed/current/busx_accept.py --live
```

`preview.json` 给预计可恢复区段，`governance.json` 给各区段判断及原因，`before.json` 与 `after.json` 给实际数据库行数、索引查询计划、查询耗时及 D1001 第 11 站身份。验收脚本 `--live` 会实际查询一次该站到站、一次该区段车辆，并重新检查静态站表。退出码 3 表示当次没有同时观察到有效预测与车辆，具体是停运时段、上游失败还是映射问题，以返回状态判读。数据状态为 unavailable 或 not_verified 时不得宣称通过实时验收。

```bash
bash /opt/busx-fusion/managed/current/busx_deploy.sh rollback
```

显式回滚会先备份当前库，再恢复最近一次部署前的 SQLite 快照、release 和服务启用状态。部署以后发生的数据修改保存在 before-rollback 快照中。首次安装回滚会移除本工具安装的 unit，保留备份与审计文件。部署失败的自动回滚会在错误输出给出本次 run 目录。单独备份使用 `python3 busx_backup.py 来源库 新备份路径`。

## 客户端 API

全部 GET，JSON UTF-8。编号为字符串。区段编号标识方向，position 标识该方向在目标物理站的那次停靠。手机端需要未来提供可访问的业务入口，127.0.0.1 仅供服务器本机使用。

| 路径 | 输入 | 主要返回及使用方式 |
|---|---|---|
| /v1/health | 无 | status、live_enabled、arrival_enabled、route_coverage；开关表示已装载适配器 |
| /v1/lines、/v1/stations | q、limit、offset | items；搜索结果保留 official_id |
| /v1/lines/{line_id} | BusX 线路编号 | line、segments，可选方向 |
| /v1/segments/{segment_id} | BusX 区段编号 | segment、stations、station_status、official_retirement。优先渲染静态卡片 |
| /v1/stations/{station_id}/routes | 物理站编号、分页 | items 包含线路、区段和 position，环线可能出现多次 |
| /v1/stops/nearby | lat、lng、radius、分页 | 按距离排序，radius 为 1–3000 米，坐标状态随响应提供 |
| /v1/segments/{segment_id}/live | 方向编号 | vehicles 含 bus_id、order、latitude、longitude；fresh、empty、stale、unavailable、not_verified |
| /v1/segments/{segment_id}/arrivals | position=1..998 | arrivals 含 bus_id、arrival_epoch（Unix 秒）、travel_seconds |
| /v1/arrivals/batch | 重复参数 target=区段编号,站序，1–10 项 | items 与输入逐项同序，每项有 segment_id、position、status、arrivals；相同目标复用一次结果 |

例如 `/v1/arrivals/batch?target=202617301149,11&target=202617301149,12`。批量逐目标复用原有 /v1/lines/realtime 适配器，校验返回 lineId 和 targetOrder；如返回 targetStationId 则一并校验。上游 /lines/refresh 的文档示例缺少目标站序回显，因此此处采用可逐项核对的接口。来源文档见 [车来了接口](https://github.com/Justintunsday/chelaile-api-server/blob/main/docs/API.md)。

批量最多同时占用原有两个上游名额，车辆和到站共用此上限，并共享上游 429 或带 Retry-After 的 503 冷却时间。一次只运行一个批量任务，同时来的批量请求逐项收到 refresh_pending。到站缓存 15 秒、最多 128 项，过期预测会丢弃。单次上游超时 6 秒，冷缓存的 10 项批量可能分五轮等待。客户端应仅提交当前可见卡片。predicted 表示取得有效预测，empty 表示来源明确无车，no_prediction 表示有车辆但无有效 ETA，unavailable、not_verified、refresh_pending 返回 null。未知批量目标返回 not_verified，单条资源地址不存在返回 404，参数错误 400，数据库不可读 503。实时失败时保留此前取得的静态站表。

## 文件清单

| 文件（server/ 下） | 内容 |
|---|---|
| busx_govern.py、busx_detail.py | 治理、增量修订、审计、共用来源校验 |
| busx_fusion.py、busx_restore.py | 审批候选复用治理证据，保护已导入的官方修订 |
| busx_sync.py、busx_approve.py、busx_approve_stop.py | 变更留痕、审批失效与逐站恢复 |
| busx_api.py、busx_arrivals.py、busx_live.py、busx_backoff.py | 批量、目标验证、车辆缓存和退役筛选 |
| busx_preflight.py、busx_accept.py、test_busx_govern.py | 只读库验收、HTTP 验收和新增回归 |
| busx_backup.py、busx_maintenance.py、busx_deploy.sh、busx-fusion-api.service | 备份、发布、恢复与服务配置 |
| BUSX_HANDOFF.md | 本交接及接入约定 |
