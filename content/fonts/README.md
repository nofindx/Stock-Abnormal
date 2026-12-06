# 语录字体构建记录

3.0.9 语录横幅使用马善政楷书 Regular，正文和人物署名使用霞鹜文楷 Regular。两款字体均为 SIL Open Font License 1.1；完整许可随 `server/content/quote-fonts/` 发布，不将原始字体或字体构建依赖放入服务镜像或小程序包。

在项目根目录创建独立开发环境（例如 `python3 -m venv /tmp/quote-font-build`，激活后安装 `fonttools==4.69.1`、`brotli==1.2.1`）。从下方官方来源下载字体并按源SHA核对，不依赖一次会话的临时目录。输入文件名固定为 `wenkai.ttf` 与 `mashan.ttf`，源文件 SHA 会在脚本中校验：

```sh
python content/fonts/build.py --font-dir /path/to/official-fonts
```

脚本从当前活动语录库、人物署名和固定横幅提取字符，检查缺字后生成确定性的 WOFF 子集、SHA manifest、完整许可和 `build-report.json`。重复构建应得到相同文件；部署前检查 manifest 中的字节数、SHA、语录 `contentVersion` 和 `server/content/quotes/library.json` 一致。

当前子集覆盖 1,262 条语录、55 位人物和横幅文案，无缺字。文楷正文和署名共用子集约439 KiB，马善政横幅子集约7 KiB；小程序只按需通过 `/api/quotes/fonts` 下载、校验并缓存，不携带字体文件。未来新增语录若出现缺字，先重新构建并通过缺字检查；原生加载失败时页面和图片回退到系统衬线字体。

官方来源：[霞鹜文楷 v1.530](https://github.com/lxgw/LxgwWenKai/releases/tag/v1.530)、[马善政楷书 Google Fonts](https://github.com/google/fonts/tree/main/ofl/mashanzheng)。源SHA和字符覆盖见build-report.json，SIL OFL许可随资源发布。
