# 3.1.0系统字体与保存图片修正

程序3.1.0/20261206.7，文档20261206.18；内容1.1.1/1262条/55人及v76/v38不变。横幅固定字形转成本地图片，正文/署名系统sans-serif，移除前后端字体资源、接口、加载/缓存和构建逻辑。App不再读写旧字体缓存，自选/语录缓存保留。

最终方向：页面仍原生文字、SVG Logo和3.0.9底部布局；保存图片单独读取当前页面实际矩形与文字样式绘制，排除导航/按钮/广告，保留完整正文、署名、横幅、页码及Logo/名称/数量。原256px导出Logo已恢复。曾尝试的页面位图和全局固定底栏已撤销，不属于最终实现。好友封面原5:4简洁布局不改。

后台555测试（554通过/1既定跳过）对应字体接口退役；最新37组前端/48项运行语法及原生长短句/页面/保存/品牌基线检查通过，不沿用已撤回候选截图。运行源码dee4b0c已推开发分支codex/iteration-3.1.0和生产分支Stock-Abnormal。官方开发者工具上传397734字节（比3.0.9增加4290字节），平台确认2026-12-06 20:07:59为3.1.0体验版。

后端flask-9a5y-367已上线，health为3.1.0/20261206.7；数据库/Redis、来源策略、语录全文及1262条完整性、字体旧接口404、中文/代码/简拼搜索、公告PDF、单股/8股自选/当日及次日S1→S2均通过。真实wx.cloud.callContainer健康与语录同步也通过。公网串行样本单股1.38秒、8股1.29秒、当日测算2.33秒、次日测算1.79秒；这些是接口样本，不能代替手机性能验收。部署时平台内部服务发现错误已恢复，不修改环境变量或资源配置。

实际上传说明：**优化文字展示和图片保存体验，清理冗余资源。** 无新增权限/依赖、交易引导或收益保证，保留真实工具说明；不通过改词隐藏实际股票规则业务，不保证平台审核结果。广告关闭/free。改名备案已通过，GitHub令牌不列收尾。

[台账](release-progress.json) · [前端](verification/frontend-tests.json) · [后端](verification/backend-tests.txt) · [包体](verification/package-audit.json)。

用户取消的底部改造已全部撤回：共享页脚、样式、My页面、首页间距与原256px Logo逐文件和3.0.9运行源c92444d一致，证据见[底部回退](verification/footer-rollback.json)。页面文字为原生text，不再位图化；最终原生证据见[目录](verification/native-final/)。本轮只交付体验版及后端，尚未提交3.1.0审核或公众发布；正式版仍3.0.7。下一步用户真机核验字体、滑动、分享、保存图片与刷新，再决定提审。发布后的文档和回执只推开发分支，避免触发无必要的生产构建。

[上传回执](verification/upload-confirmation.json) · [平台体验版](verification/platform-observation.json) · [后端发布](verification/cloud-rollout-final.json) · [生产复验](verification/production-review.json) · [微信云通道](verification/native-production-cloud.json) · [上传源码一致性](verification/source-upload-alignment.json)。

2026-12-06用户补充确认：旧366实例已无，移除该资源待办；用户开始验收3.1.0体验版，真机结果仍待反馈。此前发布回执保留当时1实例的历史观察，不覆盖原证据。见[用户确认](verification/old366-user-confirmation.json)。
