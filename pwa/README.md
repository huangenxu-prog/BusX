# 我爱绍兴 PWA

独立的静态网页前端，复用 BusX 既有 /busx/v1 API。此分支不修改 iOS App，不触发 IPA 构建。UI 使用当前 SwiftUI 的设计色值、字号、布局和原始 1024 PNG 图标。无登录、无外部 JS/CSS/CDN，收藏保存在浏览器本地。API 不进入 Service Worker 缓存。首页卡片布局不变。站台确认后，线路及实时车辆由车来了提供；仅在没有可用实时到站时间时展示精确匹配的官方历史估时（参考到站），不把估时冒充车辆。已有站台 URL 与收藏保留。

## 部署（仅 Vultr 45.32.66.185）
在已有 Caddy、证书和 m.artfish.top:8443 测试站点的服务器运行：

```bash
git clone --depth 1 --branch rebuild/pwa https://github.com/huangenxu-prog/BusX.git /opt/busx-pwa
cd /opt/busx-pwa
sudo python3 pwa/deploy.py
```

脚本先验证原 Caddyfile 只替换 m.artfish.top:8443 站点内的精确 `respond "BusX PWA Server OK"` 占位行，以及上游 HTTPS 证书和真实 API。默认上游是当前 iOS 配置中的 https://8.153.96.190；如实际后端改用受信任的域名证书，可显式传入 `--upstream https://已验证的后端域名`。不跳过 TLS 校验。首次配置不符合预期时停止，不覆写现有站点。不会变更代理服务、防火墙、证书或 443 监听。部署后通过本机 TLS 及 API 冒烟验证，失败自动恢复 Caddy 配置和静态站点指针。

验收标志：PWA_UPSTREAM_OK、PWA_HTTPS_API_SMOKE_OK、PWA_DEPLOY_OK。

## 更新

```bash
cd /opt/busx-pwa && git pull --ff-only && sudo python3 pwa/deploy.py
```

若首次指定了不同上游，更新时沿用相同 --upstream 参数。新版本需由本站 Caddy 通过同源 HTTPS 转发四个只读 `/transit/v1/` 路径；不更新公交后端。在测试站部署前可加 `--check-only`，验证上游及现有 Caddy 配置。脚本只认 `m.artfish.top:8443`，不能用来盲改家用站点。

## 回滚

```bash
cd /opt/busx-pwa && sudo python3 pwa/deploy.py --rollback
```

恢复上一版本；若 Caddy 配置被外部修改，停止以免覆盖别的服务。第一次部署回滚会恢复原测试页。

## iPhone 真机验收

关闭代理，Safari 打开 https://m.artfish.top:8443，确认可连接、定位、选择真实站台并出现真实线路。点击分享 > 添加到主屏幕（如果显示“作为网页 App 打开”，保持开启），检查图标、独立窗口、收藏持久化。切换站台、查询线路、进入详情、返回、下拉更新。关闭网络，检查旧数字立即消失；恢复网络后重新查询。历史参考必须使用灰/墨色，且带有参考标识，不冒充实时。分别以中国大陆 Wi-Fi 和蜂窝网络测试，记录 DNS/TLS、首屏、API 延迟和中断恢复。模拟 WebKit 测试不能代替真机或国内运营商网络实测。

## 本地/CI
```bash
cd pwa
npm test
npm install --no-save --no-package-lock playwright@1.56.1
npx playwright install --with-deps webkit
npm run test:browser
```

Node/Playwright 只用于测试，不属于部署依赖。Caddy 静态托管和反向代理，无新增应用后端。实时数据按后端接收时间最多60秒展示，历史参考只使用当日的服务器指定候选，车辆位置超过15秒清除；缺失字段显示未知。站点/线路与实时覆盖仍由原有公交后端决定。
