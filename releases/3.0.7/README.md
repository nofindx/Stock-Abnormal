# 3.0.7 交付记录

2026-12-05，发布标识20261205.2，计算v76/公告v38保持。继承未发布3.0.6的背景、语录数量、内容维护与版本页脚，本轮只新增经用户确认的展示改动。整体复核及技术交付完成：49fafe4已推开发/生产分支，官方体验包385613字节，后端356已上线并验收。用户已确认真机验证完成并提交代码审核，等待结果；本次提审依用户反馈记录，尚未确认正式发布。平台重读确认公众版3.0.1、3.0.5审核因个人主体未开放金融相关类目被驳回。

版本更新说明：**明确小程序工具属性，完善规则测算及使用说明。**

该说明描述产品用途，不作为微信已批准工具类目的声明；实际行情、规则计算和公告功能如实保留。

## 改动对照

| 文件/位置 | 原文 | 3.0.7 |
| --- | --- | --- |
| templates/business-footer.wxml：首页入口 | 异动预测 | 规则测算 |
| pages/prediction/index.wxml：两个标签 | 当日预测 / 次日预测 | 当日测算 / 次日测算 |
| utils/stock-status.js、pages/stock/controller.js：详情首行 | 按基准日收盘数据预测目标日 | 按基准日收盘数据测算目标日 |
| 同上：无候选次行 | 未发现下一交易日可触发的异动规则 | 未发现下一交易日可达到阈值的规则 |
| 同上：有候选次行 | 次日可能触发：规则 | 次日可能达到阈值：规则；当日范围沿既有逻辑显示当日 |
| pages/stock/index.wxml：自选标题及数量 | 自选股 N / 8、自选股 | 自选 N / 8、自选 |
| stock-status/watchlist/stock-share：绿色兜底标签 | 安全 | 无异动；内部safe及判断条件不变 |
| prediction/controller、secondary-host等可见状态 | 预测类标题/错误/许可说明 | 测算；兼容旧后台字符串，不改内部变量/路由/请求 |
| pages/prediction/index.wxml | 原新增顶部口径说明 | 已按同版反馈删除，顶部无说明占位；底部免责声明保留 |
| components/disclaimer-bar及tool-copy.js | 无 | 公共组件和唯一免责声明常量 |
| pages/rules/index.wxml | 新增展示范围及测算说明 | 展示范围段落已按同版反馈删除；测算说明及其余原内容保留，末句为“只展示计算结果，不预测股票走势。” |

截图要求以8处精确映射为准；此外保留无异动与统一免责声明；测算页顶部口径说明按最新反馈删除，口径内容仅在规则说明页保留。未执行附件中的红边取消、倒三角删除、入口下沉、分页20条或排序调整。

## 公共免责声明

统一文本：**本工具依据交易所公开规则对公开数据进行计算，结果不构成投资建议。**

同一个全局注册组件，20rpx/#9CA3AF、30rpx行高、单行，不可点击。位置统一以重点监控页为准：首页（无自选引导态与自选列表）、详情、测算、监控都在既有公共品牌页脚内，位于Logo/名称上方，间隔10rpx。首页删除卡内声明，不增加第二个页脚；语录和我的不额外显示。详情保存图从实际品牌段完整捕获该声明；好友封面只同步无异动标签及测算用词，布局和其他元素保持。

“无异动”仅替换原安全标签，沿用原上涨侧/3日/监管/缺口展示规则；四项数值、触发、未知与监管状态均不改。原安全缓存只做显示映射，不写回或清空自选。旧后台关闭次日功能的“预测”原因会先映射再显示，仍进入相同关闭提示分支。

## 验证

| 范围 | 本轮结果 |
| --- | --- |
| 前端 | 37个测试文件通过，包含旧后台/旧缓存兼容、状态矩阵、模拟/刷新/缓存/权限/导航/广告/PDF/分享保存 |
| 语法 | 48个运行JS语法及小程序JSON解析通过；UTC业务边界、时间策略通过 |
| 后端与维护 | 本轮全量553项：552通过、1项用户已取消的隔离演练跳过；内容维护另3项通过。此前23项专项回执保留 |
| 原生编译 | 微信开发者工具实际WXML显示3.0.7；首页/语录卡位置尺寸与我的品牌基线保持 |
| 原生文案/声明 | 首页、当日/次日标签、监控尾部、详情无异动及两行测算、自选标题检查通过；免责声明位于品牌上方 |
| 实际保存图 | 原生stock-save画布导出含完整声明/品牌，图片已目视核对；相册API模拟，不写真实相册/生产库 |
| 包内源码 | 相比3.0.6本地基线454678→457415字节，净增2737字节，约2.7 KiB；不增加图片/字体或运行依赖 |
| 官方压缩包 | 官方preview385023字节，较3.0.5同口径增加7836字节（2.08%）；官方upload385613字节，较3.0.5正式包增加7836字节（2.07%），已确认为3.0.7体验版。使用已登录开发者工具CLI，未改CI白名单 |

[前端](verification/frontend-tests.json) · [语法](verification/syntax.json) · [后端](verification/backend-tests.txt) · [本版源码增量](verification/package-vs-local-3.0.6.json) · [相对Git基线](verification/package-source.json) · [原生页面](verification/native/native-check.json) · [文案/声明/存图](verification/native/tool-native.json)。

[首页](verification/native/home-tool.png) · [测算页](verification/native/measurement.png) · [监控页](verification/native/monitor.png) · [详情保存图](verification/native/detail-saved.png) · [自选标题](verification/native/watchlist-title.png)。详情保存图使用本机测试夹具（2099目标日期只用于稳定校验两行文案），不作为真实行情证据；测算/监控仅只读现有线上接口，没有更新后台。

## 待办

- 用户已确认3.0.7真机验证完成；未提供逐项设备结果或时延，不扩展整体验收结论。
- Git、官方上传、后端发布及用户真机验收已完成，用户已提交代码审核；等待审核结果，通过后再正式发布并复验。
- 平台已确认3.0.5驳回原文及个人主体/金融相关类目原因，后续核实实际功能对应主体及类目要求。工具定位及免责声明不代替主体/类目资质；不做审核差异页面或隐藏功能。

同版页脚位置补验：免责声明全部统一为重点监控的公共品牌行上方，首页从引导卡内移出、自选列表也显示；原生4页与保存图检查通过，声明到品牌行间距均为5 CSS px（当前设备比例下约10rpx）。[位置回执](verification/disclaimer-position.json)。

本轮最终复核：[37前端/48语法](verification/final-frontend-tests.json)、[后端全量及维护](verification/final-backend-tests.txt)、[最终页面与保存图](verification/final-native/tool-native.json)、[最终语录与图片](verification/final-quotes-native/native-check.json)、[官方预览](verification/preview-delivery.json)。

## 实际交付与线上验收

- 运行源码：49fafe4f13825f116cda5f782d849e454e6db266，已推codex/iteration-3.0.7及Stock-Abnormal；前端137文件及后端53项运行清单与该提交一致。纯文档/证据收尾只推开发分支，不为台账再构建生产镜像。
- 官方体验包：385613字节，公众平台确认3.0.7；平台显示上传时间2026-12-05 23:10:31。该时间保留平台原显示值，具体观察采用UTC；用户所在时区不由平台值推断。
- 后端：flask-9a5y-356正常1实例，3.0.7/20261205.2；MySQL/Redis、来源门禁、v76/v38、API契约和健康0告警通过。广告展示/激励/启动均关闭，10日模拟/次日测算free，3.0.7在版本白名单内。
- 普通短期单股/8股自选/测算S1→S2均fresh，跨股403和原S1不变通过；后续顺序公网样本864/1299/919毫秒。初期检查有超时和5861/8393/1356毫秒样本；保留initial-*证据，后续通过不能证明真机永远3秒内。
- 语录manifest/全文与本机活动库一致，1752条/55人、242028个UTF-8字节及SHA-256校验通过；真实wx.cloud.callContainer同样通过。本机测试语录缓存已恢复，无自选名单、相册、消息或基础数据写入，无公告补采。
- 切流初期旧355仍1实例；未执行删除，最终状态以控制台回执为准。公众版仍3.0.1，3.0.5因个人主体未开放金融相关类目驳回；未发送审核反馈或提交3.0.7审核。

[上传及哈希](verification/upload-confirmation.json) · [云托管控制台](verification/cloud-console-online.json) · [线上健康](verification/production-after.json) · [API契约](verification/production-api-contract.txt) · [0告警](verification/production-health-alert.json) · [S1/S2及授权](verification/production-read-contract.json) · [广告/语录](verification/production-content-config.json) · [微信云通道](verification/native-production-cloud.json) · [平台状态](verification/platform-version-observation.json)。

手机重点：新文字和单行声明是否完整；搜索/自选与当日/次日测算刷新；监控→详情→返回及公告PDF；语录左右滑动/下拉数量、发给朋友和保存图；冷启动及再次进入时延。用户现已反馈真机验证完成，deviceAccepted依该确认记录；未提供逐项结果，不由桌面结果代填。

## 用户真机验收与提审确认（2026-12-05）

用户确认“真机验证完成，我也已经提代码审核了。”，已记录3.0.7真机验收完成及审核已提交。设备型号、逐项明细、量化时延和准确提审时间未提供；提审来源是用户反馈，本次没有重读平台。上方交付时“代理未提审”和原始回执保留原时点，当前状态见[用户确认回执](verification/user-acceptance-review-20261205.json)和release-progress。等待审核结果，通过后再正式发布并复验；运行源码、体验包、后端和广告开关保持，不重复上传或部署。
