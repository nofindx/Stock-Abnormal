# 3.0.1 发布交付记录

> 后续修复迭代已按用户要求升为[3.0.2](../3.0.2/README.md)，定义为基于3.0.1的整体BUG修复。以下保留3.0.1时点的版本、回执及约定；其中“继续3.0.1”和“无需重传”不适用于升版后的3.0.2。

日期：2026-11-30。小程序及后端版本 **3.0.1**，发布标识 **20261130.2**，当前文档修订 **20261201.2**，计算v76、公告解析v36。

按用户要求，后续前端页面修改统一归入3.0.1，不逐次升版本。当前分支`codex/watchlist-3.0.1`；主文档和本地运行代码同步。2.0.7冻结标签保持不变；3.0.0目录只保留早期本地证据，不改写成3.0.1验收。

## 当前第二轮复审

- [本轮复审验收](verification/review2-audit-20261130.json)：文档逐份核对，修正保留搜索词时自选跨日/下拉不刷新的遗漏；更新60秒配对、普通事实实际窗口、缺基线/缓存和发布步骤的历史冲突。
- [当前源码哈希](verification/review2-runtime-manifest.json)、[前端](verification/review2-frontend-tests.txt)、[后端](verification/review2-backend-tests.txt)、[文档一致性](verification/review2-document-checks.json)、[原生导航](verification/review2-navigation-native.json)、[搜索](verification/review2-search-native.json)、[分享/保存/返回](verification/review2-sharing-native.json)、[生产只读](verification/review2-production-readonly.json)。

## 前轮复核（历史）

- [整体复核](verification/final-audit-20261130.json)：按最终需求复核本地文档/前后端/测试/开发者工具；修复系统容器多退一层及隐藏详情广告条件，统一SDK与缓存说明。
- [当前运行哈希](verification/final-runtime-manifest.json)：本地运行文件全量快照，不是上传/生产回执。
- [前端23文件](verification/final-frontend-tests.txt)、[后端502项](verification/final-backend-tests.txt)、[编译与语法](verification/final-compile.json)、[UTC边界](verification/final-temporal.txt)、[低配本地模拟](verification/final-low-resource.json)。后端1项为既定取消演练跳过；模拟源耗时不是云端/真机性能验收。
- [完整导航及布局](verification/final-navigation-native.json)、[中文/删除/重输搜索](verification/final-search-native.json)、[真实画布、分享根路径和容器返回](verification/final-sharing-native.json)。画布测试模拟相册API，不申请权限或实际写相册，真实发送由用户操作。
- [Git只读](verification/final-git-state.json)、[生产只读](verification/final-production-readonly.json)：候选未提交/推送，云端仍2.0.7；v36待部署重解析。开发者工具实际基础库3.17.3。
- [逐项归口说明](../../archive/design/3.0.1/3.0.1-自选股效果稿检查记录.md)、[正式上线清单](../../docs/05-正式上线清单.md)。

## 历史过程证据

本目录verification内的version-sync、navigation、rules-trim、formula-inline、calculation-copy、my-polish、my-cleanup、my-order、no-motion、search-dismiss、search-ime等记录保留修改当时的结果；各自哈希不能代替上方当前哈希。新增监控/预测规则说明标签、20/10只上限、原生侧滑导航等曾有过程稿，已被最新需求替代。3.0.0证据保留原版本号，不冒充3.0.1验收。

用户已授权提交、推送、上传和部署；[交付进度](verification/release-progress.json)按实际回执更新。微信上传说明固定为“更新大版本，增加规则说明和我的。”，不附其他内容。不代提交微信代码审核或公开发布；广告继续关闭/free，2.0.7冻结基线保持。


## 微信交付

官方微信开发者工具上传3.0.1成功，包477656字节，运行源码5a22798；说明仅“更新大版本，增加规则说明和我的。”。[上传确认](verification/upload-confirmation-20261130.json)及[官方大小回执](verification/upload-3.0.1.json)。未代提交审核或公开发布。云托管执行结果继续按交付进度登记。


## Git与部署状态

生产分支f4a37d8已部署，原验收时170项运行文件与上传源码5a22798逐项相同；后续CODE-008仅修正1个后端运行文件，待部署，前端运行文件仍相同。后端已确认3.0.1/20261130.2，用户确认发布f4a37d8；开发分支另外保存最新文档和验收台账。后续纯台账提交仅推开发分支，避免重复触发生产构建，2.0.7冻结标签保留。

12月1日[生产补验](verification/production-acceptance-20261201.json)九项通过：单股、当日/次日预测S1/S2、跨股票授权拒绝、S1不可变、MySQL/Redis、公告完整覆盖、PDF及广告关闭/free。真视通在兼容详情和新版S1/S2均为上涨2次、下跌0次、待核验0，事实末日11-18/11-20；[连续复读](verification/truevis-reparse-20261201.json)通过。早期快照交替和partial记录保留为历史，未证实新的派生代码缺陷，也未据此再次部署。

最新公网顺序S1+S2样本：单股1.03～1.52秒、当日1.15秒、次日1.17秒；这些是接口样本，不代表真机渲染或并发全部达标。用户下一步真机验收后自行提审和公开发布；本轮微信上传说明仍仅为“更新大版本，增加规则说明和我的。”。

## 12月1日全量资料补审

[补审时的历史证据](verification/comprehensive-reaudit-20261201.json)新增CODE-008：旧兼容单股接口多股并发时公告质量可串股，导致待核验被误标为可用0次；[隔离HTTP复现](verification/legacy-quality-race-repro.py)已确认，v2隔离对照正确。补审当时业务代码尚未修复；后续本地修复结果见下节，原有九项生产冒烟不作为本补丁生产验收。

该次补审只补文档和不进入上传包的原生测试工具；README接口索引与测试结果日期/截图/诊断计数/失败回执已修正。补审时文档修订20261201.1，小程序和后端仍3.0.1/20261130.2，无重复部署或上传。待修项目及验收边界见[正式上线清单](../../docs/05-正式上线清单.md)。

## CODE-008后端修复（2026-12-01，待部署）

[修复验收](verification/code008-fix-20261201.json)：公告事实与质量改为同次调用一起返回，删除共享质量属性；旧详情、abnormal别名、v2 S1/S2及两种请求顺序共8场景通过。修复前旧路径4场景失败，修复后全绿；后端503项中502通过、1项既定跳过，独立诊断reproduced=false/v2Isolated=true。

小程序运行文件与上传包相同，无需重传；生产f4a37d8尚未包含这1个后端文件的修复。既有生产回执与全量补审原件保留，不改写为本补丁已部署。产品版本3.0.1、发布标识20261130.2、计算v76和解析v36不变，主文档修订20261201.2；下一步仅交付后端补丁并核验实际运行源码及接口。
