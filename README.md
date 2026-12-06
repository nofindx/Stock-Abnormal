# Stock-Abnormal

源自异动助手由微信小程序前端和Python行情服务组成，提供股票异动规则计算与公告查询。

## 当前版本

3.1.0（20261206.7/文档20261206.20）已推送Git、上传体验版并部署后端367；运行源码dee4b0c，官方上传397734字节，线上接口和真实微信云通道核验通过。语录/署名使用系统默认无衬线字体，横幅为保留原字形的本地图片；页面保留原生渲染，保存图单独读取页面布局绘制，取消全部远程字体加载。不再读写字体缓存，自选和语录缓存保留。内容1.1.1/1262条及计算v76、公告v38不变。用户已于2026-12-06确认真机验收完成并提交审核；最终全量复核通过、源码冻结标签为`freeze/v3.1.0-20261206`。微信后台仍审核中，正式发布尚未完成；最新交付状态见[3.1.0记录](releases/3.1.0/README.md)。

3.0.9最终字体方案已由3.1.0替代；其上传393444字节、后端366和15:52:09体验包作为上版基线保留。

**3.0.9首轮历史交付（20261206.2，文档修订20261206.8）**：性能代码已合并共同窗口计算，稳定后真实微信云通道8股连续样本为0.55～1.17秒；语录库由1.0.0/1752条逐条审校为1.1.0/1263条，新增7条有公开转载依据的完整句段，20条离线种子同步。后端已更新并通过接口和语录完整性验收，官方3.0.9包385937字节已上传；后台体验版标记已确认，用户随后真机验收。广告关闭/free，未增加权限、会员或支付。

3.0.8的386060字节体验包、后端360及完整验收证据保留于[3.0.8归档](releases/3.0.8/README.md)，不作为3.0.9当前状态。

**3.0.7历史交付**：真机已通过，2026-12-06 17:12:47已审核通过并正式发布；原体验包385613字节和后端356/49fafe4证据保留，该轮后续体验与后端更新为3.0.9。名称修改及改名备案均已通过，公众正式版为3.0.7。历史见[3.0.7复核](releases/3.0.7/verification/audit-20261206/README.md)，当前状态与手机清单见[3.0.9最终复核](releases/3.0.9/verification/final-review/README.md)。

**2.0.7冻结版**保留于`freeze/v2.0.7-20261128`。备案、认证及隐私指引已完成，历史3.0.5的主体/类目驳回保留；当前3.1.0已由用户完成真机验收并提交审核，改名备案已由用户确认通过。

日常从[文档目录](docs/README.md)进入。各版本上传、生产与验收回执见[版本归档](releases/README.md)。

## 目录结构

```text
.
├── docs/                 # 现行产品、开发、测试和运维文档
├── releases/             # 按版本保存发布记录、证据和快照
├── archive/              # Git 历史索引和本机冻结包
├── .local/               # 本机凭据，Git 与容器构建均忽略
├── miniprogram/          # 微信原生小程序，开发者工具打开此目录
├── server/               # Python HTTP 服务、规则和测试
├── container.config.json # 微信云托管配置
└── README.md             # 项目统一入口
```

## 启动后端

```bash
TUSHARE_TOKEN=你的token \
MYSQL_HOST=127.0.0.1 \
MYSQL_PORT=3306 \
MYSQL_USER=... \
MYSQL_PASSWORD=... \
MYSQL_DATABASE=stock_abnormal \
python3 -m server.app
```

默认监听 `http://127.0.0.1:8787`。此示例仅启动服务；S1/S2 还需要签名密钥、已初始化的共享发布表、Redis 及匹配的来源配置，按[生产操作手册](docs/04-生产操作手册.md#11-本地联调与来源配置)准备。环境字段见 `server/.env.example`；凭据通过环境注入。

## 微信开发者工具

使用微信开发者工具导入 `miniprogram/`。生产环境通过 `wx.cloud.callContainer` 调用云托管服务；开发者工具 `develop` 环境默认请求云托管地址，上传的开发版本可直接访问真实数据。需要本地联调时临时把 `app.js` 的 `devApiBaseUrl` 改为 `http://127.0.0.1:8787`，云端验收和上传前恢复云托管地址。真实页面编译、下拉刷新和截图验收按测试文档执行。

## 测试

使用已激活的Python3.11或3.12隔离环境，先安装运行与测试依赖；完整测试入口见[测试规范](docs/03-测试规范与用例.md)。

```bash
python3 -m pip install -r server/requirements.txt -r server/requirements-test.txt
python3 -m unittest discover -s server -t .
node miniprogram/app.test.js
node miniprogram/utils/api.test.js
node miniprogram/pages/monitor/index.test.js
node miniprogram/pages/prediction/prediction.test.js
node miniprogram/pages/prediction/index.test.js
node miniprogram/pages/refresh-lifecycle.test.js
node miniprogram/pages/stock/simulation.test.js
node miniprogram/pages/business-boundary.test.js
node miniprogram/pages/temporal-policy.check.js
python3 server/tools/api_contract_check.py
python3 server/tools/api_contract_check.py --require-data  # 生产验收
python3 server/tools/prediction_migration_check.py --require-zero-legacy-reads --require-complete-stock-basic  # 迁移验收
python3 server/tools/health_alert_check.py --base-url http://127.0.0.1:8787  # 健康告警检查
find miniprogram -name '*.js' -print0 | xargs -0 -n1 node --check
python3 -m json.tool miniprogram/app.json >/dev/null
git diff --check
```

## 接口速查

```text
GET  /health
GET  /health/ui
GET  /api/stocks/search?q=...
GET  /api/v2/context?page=stock|prediction&role=current|next&entry_id=...&include_s1=1
GET  /api/v2/stocks/detail?security_id=...&read_token=...
GET  /api/v2/predictions?role=current|next&read_token=...
POST /api/v2/realtime/refresh
GET  /api/v2/jobs/{id}?read_token=...
GET  /api/predictions/next-status
GET  /api/client-config
GET  /api/launch-ad-config
GET  /api/quotes/manifest
GET  /api/quotes/library?version=1.0.0
GET  /api/monitor?status=current&type=all|risk|severe|delisting
GET  /api/monitor/announcement?token=...
```

当前小程序单股和预测使用 v2 主链路，优先由 context 嵌入授权 S1，再获取 S2；单股 context 还须带 `security_id`，具体字段见架构设计。以下保留兼容与诊断入口，不作为新增页面的默认调用方式：

`/api/quotes/manifest` 和 `/api/quotes/library` 已随3.0.5部署355并完成完整库校验。后续增补语录使用 `content/quotes/update.py`，只更新内容库并发布后端，不改小程序；详见[内容维护](docs/04-生产操作手册.md#12-语录日常增补306起)。每次升版运行 `content/check_miniprogram_package.py` 审阅包体积。

```text
GET  /api/stocks/detail?ts_code=...
GET  /api/market/history-coverage?offset=0&limit=100
GET  /api/market/calculation-bases?ts_codes=...
GET  /api/market/dataset-status
GET  /api/market/jobs
GET  /api/predictions?scope=today|next_day
POST /api/predictions/refresh
POST /api/quotes/realtime
```

接口完整字段和阶段规则见工程说明；不要依据旧方案文档或旧字段实现新功能。

浏览器直接打开 `/health/ui` 可查看人类可读的发布状态摘要；`/health` 默认仍返回机器可读 JSON。浏览器以 `Accept: text/html` 请求 `/health` 时也会显示同一页面，脚本使用 `Accept: application/json` 时不受影响。

## 微信云托管部署

服务：`flask-9a5y`。代码源选择 GitHub，仓库 `nofindx/Stock-Abnormal`，分支
`Stock-Abnormal`。控制台构建配置固定为：

- 目标目录：留空（仓库根目录）
- Dockerfile：有
- Dockerfile 名称：`Dockerfile`
- 端口：`80`

根目录 `Dockerfile` 负责安装 `server/requirements.txt` 并启动
`python -m server.release`，幂等应用选定的共享发布迁移后启动 `server.app`。旧的 `server/Dockerfile` 已移除；根镜像同时安装公告 OCR 依赖。
当前云托管沿用腾讯云 Redis 进行短时报价缓存与跨实例请求协调；已发布数据集、公告事实与授权视图由共享 MySQL 管理，盘中结果不覆盖正式收盘数据集。发布后先检查 `/health`，再按测试文档执行 API 和小程序验收。生产发布使用微信云托管控制台，不使用 CloudBase CLI。


当前版本以页首和正式上线清单为准，历史逐轮上传、发布和验收保留在[版本记录](releases/README.md)。
