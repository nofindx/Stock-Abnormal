# 3.0.4 包体积优化交付

版本3.0.4，发布标识20261203.3，文档修订20261203.8。继承3.0.3最新自选刷新修正，已完成提交推送、官方上传和后端发布验收；运行源码96dd9b5。3.0.3/20261203.2历史基线保留。

## 变化

- 启用官方JavaScript压缩，WXML/WXSS已有压缩继续保留；ES6兼容、source map不变。
- 删除8个无运行引用的旧菜单PNG，当前首页/我的图标保留。
- 分享fallback及清空图标PNG无损重新编码，像素/尺寸/透明度一致；保存图品牌、动态资源、WeUI许可保留。
- 三份元数据与默认关闭广告白名单同步3.0.4；无规则、接口或数据结构变化，无生产基础数据改写。

## 官方编译实测

| 口径 | 字节 |
| --- | ---: |
| 3.0.3同源码preview基线，JS压缩关 | 571752 |
| 仅开启JS压缩的preview | 374159 |
| 3.0.4最终preview，含资源清理/无损压缩 | 363771 |
| 同口径减少 | 207981（36.38%） |
| 前一3.0.3正式上传（不混作preview基线） | 572342 |
| 3.0.4正式上传 | 364361 |
| 正式上传同口径减少 | 207981（36.34%） |

最终预览约355.2 KiB；本轮正式上传364361字节，与preview分开记录。包更小不代表取价/公告接口已更快，不据此承诺手机端2秒达标。

## 测试与边界

29个前端文件、51项语法、16项后端版本/配置测试通过；官方preview成功。原生模拟器自选卡片、好友封面、实际保存图导出及模拟输入保留通过；相册写入mock，未申请相册权限或写相册。PNG解码逐像素核验。手机、公众平台审核/发布不在本地验收结论内。

[包大小](verification/package-size-20261203.json) · [资源](verification/asset-audit-20261203.json) · [前端](verification/frontend-regression-20261203.json) · [后端](verification/backend-regression-20261203.json) · [卡片](verification/watch-card-layout-native-20261203.json) · [分享导出](verification/sharing-native-20261203.json)。

继承待办：停牌4条逐股归因、旧容器实例核验、用户真机与平台结果；广告关闭/free，资格与真实单元投放另行验收。详见[上线清单](../../docs/05-正式上线清单.md)。历史3.0.3回执不改写。

## 最终交付（20261203.8）

官方CLI上传3.0.4成功，364361字节，说明“优化小程序包体积，提升加载体验。”；开发/生产运行源码96dd9b5。生产连续返回3.0.4/20261203.3，健康/Redis/来源门禁、8股S1/S2、单股/监控、授权隔离及API契约通过。本轮8股公网样本约2.652秒，非手机计时。最终验收回执只向开发分支追加，运行文件与生产分支一致，不为纯文档再次构建。

[正式上传](verification/upload-confirmation-20261203.json) · [生产验收](verification/production-acceptance-20261203.json) · [部署观察](verification/deployment-observations-20261203.json) · [API契约](verification/api-contract-20261203.json) · [交付对齐](verification/delivery-alignment-20261203.json)。用户仍需最新体验包真机验收、提审及公开发布；旧实例与停牌数据待办保持。

健康检查补充：部署后首个并行健康请求10秒超时，顺序复查通过、0告警；已保留[检查尝试](verification/health-check-attempts-20261203.json)，不据最终通过声称不存在冷启动/并发延迟。

## 同版反馈修正（20261203.9，交付执行中）

北纬同日一般监管合并误把已生效期推迟1天，修正后11月25日至12月8日，12月3日为05天。体验版PDF改为与业务API共用云托管二进制通道；搜索选中/切页清空，保留在途响应失效保护。版本仍3.0.4，发布标识20261203.4、公告v37。

30组前端/51语法、545后端（544通过/1既定跳过）、实际云通道PDF与搜索模拟器验证通过。官方preview364879字节；正在重新上传部署，最终成功以修正轮次回执为准。此前364361字节上传和20261203.3生产结果为首轮历史，不能作为这次修正已交付证据。

[北纬根因](verification/beiw-period-root-cause-20261203.json) · [旧实现红测](verification/period-red-test-20261203.json) · [前端](verification/feedback-fixes-frontend-20261203.json) · [后端](verification/feedback-fixes-backend-20261203.json) · [实际云通道/搜索](verification/feedback-fixes-native-20261203.json)。
