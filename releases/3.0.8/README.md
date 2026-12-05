# 3.0.8 交付记录

2026-12-06，发布标识20261206.1，计算v76/公告v38保持。运行源码017db2e已推开发分支codex/iteration-3.0.8及生产分支Stock-Abnormal，本地/上传清单一致；后端357已上线，3.0.8官方上传385571字节并确认为体验版。用户指定名称统一为“源自异动助手”，本版本承接3.0.7，不改变计算和数据功能。

## 范围

- 首页引导标题、全页脚、我的品牌区、股票/语录保存图统一新名；默认导航标题、开发配置与页面索引描述同步。Logo图形、版式和好友封面内容不变。
- 三份前后端元数据为3.0.8/20261206.1；展示/激励与启动广告默认版本白名单加入3.0.8，保持关闭/free。
- 相关导出/原生名称断言更新；原生搜索诊断增加reLaunch后的稳定等待，避免自动化旧页面句柄错误。
- 七份当前文档同步，3.0.7提审与生产证据保留原时点；用户验收回执误用时区已纠正为Asia/Singapore。

## 验证与包体积

前端37个测试文件、48个运行JS语法及JSON/UTC边界通过；后端553项（552通过/1项既定跳过）通过。原生首页/测算/监控/详情的文案与免责声明、股票保存图、语录长短句及保存图、首页/语录/My页脚基线、中文/拼音/代码检索与删空重输通过；相册API模拟，没有真实消息或相册写入。3.0.7本轮已验20条导航路径，改名不修改导航代码。

源码包相对3.0.7为457415→457415字节（137运行文件、74990素材字节），无净增长；官方preview为384981字节，比3.0.7同口径385023少42字节。此前指定二维码文件输出路径被CLI拒绝，改为终端二维码后明确preview成功并取得size回执；未改安全配置。正式upload已成功385571字节，比3.0.7同口径385613少42字节；preview与upload回执分别保存。

[前端与语法](verification/frontend-tests.json) · [后端](verification/backend-tests.txt) · [源码体积](verification/package-source.json) · [官方预览](verification/preview.json) · [名称与版本对齐](verification/alignment.json) · [运行文件哈希](verification/runtime-manifest.json) · [原生声明与股票图](verification/native-tool/tool-native.json) · [原生语录与图片](verification/native-quotes/native-check.json) · [原生搜索](verification/native-search.json)。

原生股票图使用隔离数据夹具和2099目标日期，仅验证文案/版式，不能作为真实行情或未来预测证据；线上真实行情验收仍以3.0.7本轮生产记录为准。包内不增加图片、字体、依赖或完整语录库，原20条种子和1752条后端内容不变。

## 当前环境与待办

| 范围 | 状态 |
| --- | --- |
| 本地/前后端 | 3.0.8/20261206.1，新名“源自异动助手” |
| Git运行源码 | 017db2e，开发/生产分支运行文件一致，后续纯文档提交不重复构建 |
| 官方体验包 | 3.0.8，385571字节，平台显示2026-12-06 07:15:24上传；说明“统一小程序名称，完善工具展示。” |
| 后端 | 357，3.0.8/20261206.1，正常1实例 |
| 平台 | 代码3.0.7及新名称修改仍审核中，公众版3.0.1 |
| 3.0.8真机/提审/公开发布 | 未完成，不沿用3.0.7验收字段 |

功能验收通过：健康0告警、MySQL/Redis、来源门禁、v76/v38、广告展示/激励/启动关闭/free且白名单包含3.0.8；S1/S2、跨股403、原S1不变，37条监管自然日、北纬区间、8股同向及真实公告PDF通过。语录1752条/55人、242028个UTF-8字节及摘要与本机一致，实际微信callContainer同样通过。无公告补采、事实改写、相册/消息写入或容器删除。

**性能仍需收尾**：单股公网S1→S2初次3748毫秒、后续3698毫秒，仍超既有3秒目标；8股自选1769/2344毫秒、测算1018/1093毫秒。保留两次样本，不能把功能通过或更快的列表读数当成单股性能已达标。这些是公网接口样本，不是手机计时。

待用户3.0.8真机、新版本提审及公众发布；3.0.7审核不自动撤回。名称审核尚未结束。切流时356仍1实例、355为0，未删除；继承停牌证据及真实广告投放边界保持。

[上传确认](verification/upload-confirmation.json) · [实际平台](verification/platform-release-observation.json) · [云托管](verification/cloud-console-online.json) · [健康](verification/production-health.json) · [0告警](verification/production-health-alert.json) · [API契约](verification/production-api-contract.txt) · [S1/S2及授权](verification/production-read-contract.json) · [首轮慢样本](verification/production-read-contract-initial.json) · [配置和内容](verification/production-checks.json) · [监管/PDF](verification/production-facts-pdf.json) · [微信云通道](verification/native-production-cloud.json)。

平台配置补记（2026-12-06）：用户提供[版本设置截图](verification/platform-version-settings-20261206.png)，最低小程序3.0.1、最低基础库3.17.3、优先使用本地版本未设置。[结构化回执](verification/platform-version-settings-20261206.json)。仅更新文档与台账，发布标识、代码和包不变。
