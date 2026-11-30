# 3.0.1 发布交付记录

日期：2026-11-30。小程序及本地后端版本 **3.0.1**，发布标识及文档修订 **20261130.2**，计算v76、公告解析v36。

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
- [逐项归口说明](../../docs/3.0.1-自选股效果稿检查记录.md)、[正式上线清单](../../docs/05-正式上线清单.md)。

## 历史过程证据

本目录verification内的version-sync、navigation、rules-trim、formula-inline、calculation-copy、my-polish、my-cleanup、my-order、no-motion、search-dismiss、search-ime等记录保留修改当时的结果；各自哈希不能代替上方当前哈希。新增监控/预测规则说明标签、20/10只上限、原生侧滑导航等曾有过程稿，已被最新需求替代。3.0.0证据保留原版本号，不冒充3.0.1验收。

用户已授权提交、推送、上传和部署；[交付进度](verification/release-progress.json)按实际回执更新。微信上传说明固定为“更新大版本，增加规则说明和我的。”，不附其他内容。不代提交微信代码审核或公开发布；广告继续关闭/free，2.0.7冻结基线保持。


## 微信交付

官方微信开发者工具上传3.0.1成功，包477656字节，运行源码5a22798；说明仅“更新大版本，增加规则说明和我的。”。[上传确认](verification/upload-confirmation-20261130.json)及[官方大小回执](verification/upload-3.0.1.json)。未代提交审核或公开发布。云托管执行结果继续按交付进度登记。


## Git与部署状态

开发/生产分支均已推送f4a37d8，运行文件与上传源码5a22798逐项相同（170项核对）。旧2.0.7标签保留。当前健康仍2.0.7；Safari页面脚本禁止访问流水线，已请求用户在原prod/flask-9a5y发布f4a37d8。发布后再验S1/S2、PDF及v36真视通计次，不能把推送记为部署成功。后续纯台账提交仅推开发分支，保持生产流水线的运行源码不变。
