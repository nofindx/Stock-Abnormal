# 3.0.8 交付记录

## 2026-12-06整体复核（当前）

版本仍3.0.8/20261206.1，文档修订20261206.7；运行代码无新增变更，体验包继续为12:05:32上传的386060字节/d4dcbba。前后端完整回归、原生九类页脚、20导航路径/30返回帧、搜索/保存和生产契约重验通过，实际生产为360/1实例，旧359～356均0，后台业务代码与首轮357一致。新名称已通过，平台另提示尽快更新备案信息；查看详情需管理员扫码，尚未核实备案名称。性能有8股4413ms慢样本，既有性能/停牌/广告边界保持。旧版状态和逐次上传均保留历史，最新结论见[整体复核](verification/full-review-20261206/README.md)。本轮只归档文档，不重复上传或手动发布。


## 2026-12-06文档页声明范围修订（历史上传）

版本仍3.0.8/20261206.1，七份文档修订20261206.6。仅规则说明、用户协议和隐私协议不挂载品牌行上方的两行DisclaimerBar，不留占位；用户协议原有“免责声明”正文保留。三类页面的Logo/名称、内容和返回逻辑保留。首页/自选、详情、测算、监控、语录、我的及股票/语录保存图继续使用当前两行无句号原文。

公共模板默认展示，规则/privacy控制器设置hideToolDisclaimer=true，原生入口与页内组件同源；兼容all协议入口也隐藏。前端全量与原生九类页面检查、版本/文档/包体及运行哈希复核后重新上传体验版，证据位于verification/revision-20261206-3。后端与357一致，不重复部署/后端全量测试；原553项结果、语录保存画布及敏感词复核沿用前轮，当前改动不改变相关模块。广告关闭/free、启动关闭，激励机制及用户暂缓的待办不改。运行源码`d4dcbba`已推开发/生产分支；官方上传386060字节，比上包增加76字节，平台确认12:05:32新包为体验版。[上传](verification/revision-20261206-3/upload-confirmation.json) · [平台](verification/revision-20261206-3/platform-release-observation.json) · [复核](verification/revision-20261206-3/alignment.json)。


## 2026-12-06文案顺序修订（历史回执）

版本仍3.0.8/20261206.1，文档修订20261206.5。所有页面及股票/语录保存图共用有序DISCLAIMER_LINES，文字固定为：

```text
本工具依公开规则与数据进行测算，结果不构成投资建议
股市有风险，投资需谨慎
```

顺序同步，两行末尾均无句号；两行20rpx/#9CA3AF/30rpx行高及品牌上方10rpx间距保持。好友封面不变，广告整体关闭/free、启动关闭，原广告位和激励会话机制不变。三份元数据、后端业务文件/内容库与357一致，本轮无需重复部署。语录关键词与既有待办不因缩短免责声明自动关闭。

本轮证据集中verification/revision-20261206-2；前端全量/语法/JSON/UTC边界、全局原生页面及两类实际保存图、包体与版本/文档/运行哈希核验后重新上传体验版。后端无业务变更，完整553项测试沿用前轮revision-20261206/backend-tests.txt，不声称本轮重跑。当前上传说明仍为“完善工具使用说明与页面展示。”，代码审核与正式发布不自动执行。运行源码`a5cd569`已推开发/生产分支；官方新包385984字节，比上次交付386043减少59字节；平台确认11:57:16体验版。[最新上传](verification/revision-20261206-2/upload-confirmation.json) · [平台](verification/revision-20261206-2/platform-release-observation.json) · [复核](verification/revision-20261206-2/alignment.json)。中途带句号/“理财”的上传已标记为被替代，不当作最终体验包。


## 2026-12-06第一次同版修订（历史回执）

版本仍3.0.8/20261206.1，文档修订20261206.4。全局公共页脚首行“理财有风险，投资需谨慎”，第二行规则计算免责声明，20rpx/#9CA3AF/每行30rpx；首页、详情、测算、监控、语录、我的、规则及双协议统一显示。股票/语录保存图包含两行、Logo名称及留白，好友封面不变。

广告按用户最新确认：保留展示位与现有激励会话机制，整体关闭/free，启动关闭；基础功能免费，不新增会员/支付/订单或付费交易信号。以后实际投放两周后看收入和留存，不预设收益。语录顶部仍仅布局预留。

本轮37组前端、48项运行JS语法、553项后端（552通过/1既定跳过）、UTC边界通过。原生工具已检查首页/自选、详情、测算、监控及其保存图；语录长短句、实际封面/保存图和三个主页面品牌基线通过；扩展检查规则/用户协议/隐私协议全局声明。测试相册写入为mock，不当作用户手机验收。

docs仅留七份现行文档；旧设计稿、截图和两份3.0.1历史设计文档集中archive/design；清理约1.9MB生成缓存及空目录，历史发布证据和本机运营资料保留。Operations包含私有资料，已整体排除Git及Docker上下文。后端业务代码与357一致，本轮不重复部署。前端同版包以Git提交、哈希及独立回执区分。

上传说明：“完善工具使用说明与页面展示。”备注如实描述查询、规则对照、模拟、本机自选及公告/语录阅读，不隐瞒业务或承诺审核结果。UI未检出收益保证或信号售卖表述；远程1752条语录中95条命中交易方法类关键词，原内容保留，内容与主体/类目问题仍需平台实质判断，新增声明不保证过审。

本轮证据：[全量前端](verification/revision-20261206/frontend-tests.json) · [后端](verification/revision-20261206/backend-tests.txt) · [原生页面/股票图](verification/revision-20261206/native-tool/tool-native.json) · [语录/页脚/图片](verification/revision-20261206/native-quotes/native-check.json) · [体积](verification/revision-20261206/package-source.json) · [官方预览](verification/revision-20261206/preview.json) · [文案复核](verification/revision-20261206/copy-review.json) · [目录](verification/revision-20261206/directory-cleanup.json) · [生产只读核验](verification/revision-20261206/production-checks.json)。运行源码`e19949e`已推开发/生产分支；官方上传386043字节（比首轮增加472字节），平台确认11:41:40的新备注及体验版标识。[新上传](verification/revision-20261206/upload-confirmation.json) · [新平台观察](verification/revision-20261206/platform-release-observation.json)。三份元数据及190项运行清单匹配；3.0.7仍审核中、公众版3.0.1，新名尚未确认获批。未提交代码审核或公开发布。

## 首轮交付（历史回执）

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
