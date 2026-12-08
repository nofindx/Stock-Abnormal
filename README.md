# Stock-Abnormal · 源自异动助手

微信原生小程序与Python服务，提供公开数据查询、规则计算、公告和语录阅读。

**当前正式版3.1.0／20261206.7，2026-12-07 10:46:34发布并冻结。** 运行源dee4b0c，冻结标签freeze/v3.1.0-20261206；内容1.1.1／1262条，计算v76、公告v38。广告关闭，两项高级功能免费；目录维护不改运行代码。

## 项目目录

```text
Stock-Abnormal/
├── AGENTS.md             后续维护必须执行的工作约定
├── miniprogram/          当前微信原生前端、同模块测试
├── server/               当前后端、数据库迁移、夹具和测试
├── content/              语录底稿/审校、素材、品牌导出及维护工具
├── tools/                项目目录检查、原生诊断夹具
├── docs/                 一套现行Markdown文档；research为未来能力评估
├── releases/             当前正式版及在交付新版本的发布证据
├── archive/              历史资料唯一入口：旧版、设计、文档、早期独立仓库
├── 运营/                 本机手动工具、每次结果、数据和私有运营资料
├── .local/               既有本机运维凭据
├── Dockerfile            云托管唯一构建入口
└── container.config.json 云托管配置
```

- [现行文档](docs/README.md)：PRD、设计、测试、操作、状态、语录和目录规则。
- [当前发布证据](releases/README.md)：冻结、上传、部署及正式上线回执。
- [历史归档](archive/README.md)：统一校验清单与项目外恢复方式。
- [内容与素材](content/README.md)：原始语录、审校链及图标PNG/ICNS。
- [目录规范](docs/07-项目目录与归档规范.md)：后续新增文件严格按此存放；[AGENTS.md](AGENTS.md)及[检查工具](tools/README.md)共同约束。

## 手动运营

双击桌面的“源自异动助手-运营巡检.command”，指向本项目运营/运行巡检.command。只在手动运行时读取状态及微信官方汇总，结果保存到运营/巡检结果/日期/时间，长期统计保存在运营/数据。后续按用户要求读取这些结果做周报；自动巡检已取消。

运营/使用说明.md为本机入口；凭据不进入报告。运营与.local均排除Git及容器，archive/legacy也不进入Git。本机私有数据按既有私人备份保管，源码Git不包含它们。

## 开发与维护

微信开发者工具导入miniprogram，Python3.11/3.12环境与测试见[测试规范](docs/03-测试规范与用例.md)，配置字段见server/.env.example，发布步骤见[生产手册](docs/04-生产操作手册.md)。云托管沿用nofindx/Stock-Abnormal仓库的Stock-Abnormal生产分支、根Dockerfile和80端口；推送该生产分支可能自动构建，纯目录/文档维护不触发生产。

```sh
python3 tools/check_project_layout.py --verify-archives --verify-runtime
```

冻结源码和当前发布回执原样保留；业务修复另起版本。仍被重建/测试引用的内容快照与兼容模块继续保留，不能按旧版本文件名直接删除。完整库在server/content/quotes/library.json，前端仅20条种子；正常内容更新流程见语录方案及生产手册。
