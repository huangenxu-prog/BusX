# 客户端文案审定记录

用户返回的 138 条翻译，以 741bd2f 为基准。正式页面采用用户原文；未修改的条目保持原样。此次仅修改显示文字与定位权限用途说明，不修改接口、状态码、内部判断、布局或数据处理。

暂缓条目：
- 008：译文误用了距离模板，缺少终点站占位符。继续使用“开往 {终点站}”。
- 012：未填写，继续使用“马上进站”。
- 013：译文“马上进站”与普通预计到站语义不同，继续使用“预计到站”，待用户确认。

本轮实际替换：
- BusX/BusXHomeUI.swift: 本站： → 本站 (1)
- BusX/BusXHomeUI.swift: 距离待确认 → 等等噶 (2)
- BusX/BusXHomeUI.swift: 票价：未知 → 票价：勿接头 (1)
- BusX/BusXHomeUI.swift: 昨日记录 → 昨天记录 (1)
- BusX/BusXHomeUI.swift: 后续记录 → 后头记录 (1)
- BusX/BusXHomeUI.swift: 重新定位并刷新 → 重新定位 (1)
- BusX/BusXApp.swift: 定位未启用 → 定位打开呀 (1)
- BusX/BusXApp.swift: 等待定位授权 → 等待定位 (1)
- BusX/BusXApp.swift: 定位权限未开启 → 要同意定位 (2)
- BusX/BusXApp.swift: 定位不可用 → 定位用勿来 (1)
- BusX/BusXApp.swift: 定位精度较低 → 定位勿大准 (1)
- BusX/BusXApp.swift: 定位失败，请重试 → 定位失败啦！ (1)
- BusX/BusXApp.swift: 约 \(Int(distance)) 米 → 大概\(Int(distance)) 米 (1)
- BusX/BusXApp.swift: 关闭 → 关掉 (1)
- BusX/BusXApp.swift: 查询失败，请重试 → 查不到，再试试看 (1)
- BusX/BusXApp.swift: 没有匹配结果 → 查不到 (1)
- BusX/BusXApp.swift: 共 \(Set(detail.stations.flatMap { ($0.lines ?? []).map(\.name) }).count) 条公交线路经停 → 共 \(Set(detail.stations.flatMap { ($0.lines ?? []).map(\.name) }).count) 条公交线路路过 (1)
- BusX/BusXApp.swift: 暂无站点数据 → 没有站点数据 (1)
- BusX/BusXApp.swift: 查询失败，重新加载 → 查不到，再试试 (1)
- BusX/BusXApp.swift: 昨日记录 → 昨天记录 (1)
- BusX/BusXApp.swift: 后续记录 → 后头记录 (1)
- BusX/BusXApp.swift: 切换方向 → 换个方向 (1)
- BusX/BusXApp.swift: 昨日实际记录，可能不完整，非计划时间表。 → 昨日实际记录，可能不完整，不是公交公司时间表。 (1)
- BusX/BusXApp.swift: 根据\(reference.sample_dates.max() ?? "近期")时间估算，非计划时间表。 → 根据\(reference.sample_dates.max() ?? "近期")时间估算，不是公交公司时间表。 (1)
- BusX/StationBoardStore.swift: 距离待确认 → 等等噶 (1)
- BusX/StationBoardStore.swift: 定位后查询本站公交 → 等一下下 (1)
- BusX/StationBoardStore.swift: 等待有效定位 → 等定位 (1)
- BusX/StationBoardStore.swift: 请开启定位或重新定位 → 定位不到你 (1)
- BusX/StationBoardStore.swift: 正在查找附近站台 → 正在看附近站台 (1)
- BusX/StationBoardStore.swift: 附近无公交站 → 旁边没公交站 (1)
- BusX/StationBoardStore.swift: 未找到可查询站台 → 哈哈哈，查不到 (1)
- project.yml: 用于在本机匹配附近公交站台。 → 定位公交站台要用的 (1)
