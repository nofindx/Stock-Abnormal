# 历史资料统一归档

这是项目历史资料的唯一入口。日常运行代码在miniprogram/server，当前正式版原发布证据在releases/3.1.0，现行文档在docs；历史资料不与它们混放。

```text
archive/
├── manifest.json     统一清单：原路径、字节、逐文件及整包SHA-256
├── restore.py        校验后恢复到项目外，不覆盖当前文件
├── releases/         已替代版本，每版一个tar.xz
├── design/           旧HTML效果稿、截图和设计过程
├── documents/        文档整理前的必要原始快照
└── legacy/           早期独立仓库冻结包，仅本机保留
```

| 归档 | 原文件数 | 压缩大小 |
| --- | ---: | ---: |
| [1.0.21](releases/1.0.21.tar.xz) | 3 | 0.00 MiB |
| [2.0.3](releases/2.0.3.tar.xz) | 22 | 18.79 MiB |
| [2.0.4](releases/2.0.4.tar.xz) | 12 | 0.02 MiB |
| [2.0.5](releases/2.0.5.tar.xz) | 14 | 0.02 MiB |
| [2.0.6](releases/2.0.6.tar.xz) | 20 | 0.02 MiB |
| [2.0.7](releases/2.0.7.tar.xz) | 9 | 0.07 MiB |
| [3.0.0](releases/3.0.0.tar.xz) | 12 | 0.01 MiB |
| [3.0.1](releases/3.0.1.tar.xz) | 118 | 0.05 MiB |
| [3.0.2](releases/3.0.2.tar.xz) | 19 | 0.12 MiB |
| [3.0.3](releases/3.0.3.tar.xz) | 60 | 0.05 MiB |
| [3.0.4](releases/3.0.4.tar.xz) | 78 | 0.05 MiB |
| [3.0.5](releases/3.0.5.tar.xz) | 134 | 6.15 MiB |
| [3.0.6](releases/3.0.6.tar.xz) | 18 | 0.93 MiB |
| [3.0.7](releases/3.0.7.tar.xz) | 104 | 4.62 MiB |
| [3.0.8](releases/3.0.8.tar.xz) | 154 | 6.49 MiB |
| [3.0.9](releases/3.0.9.tar.xz) | 159 | 7.01 MiB |
| [design-history](design/design-history.tar.xz) | 61 | 4.88 MiB |
| [document-baseline-20261208](documents/document-baseline-20261208.tar.xz) | 11 | 0.13 MiB |

## 查看与恢复

在项目根目录运行：

```sh
python3 archive/restore.py 3.0.9 --destination /tmp/stock-history-review
python3 archive/restore.py design-history --destination /tmp/stock-design-review
python3 tools/check_project_layout.py --verify-archives
```

3.0.9恢复为目标目录下的releases/3.0.9，设计和文档同样按清单原路径恢复。目标必须位于当前项目之外，已有文件拒绝覆盖，归档SHA/文件数量/逐文件SHA全部核验后才写入。恢复标识为上表第一列；文档快照标识document-baseline-20261208。旧文档中的路径按原目录查阅，不批量改写原证据。

legacy/Stock-Abnormal-frozen-20261029.tar.xz原SHA-256为e97458a89ecebc25b3e69b5aeb3513839ec097a70032e06e487392bfbe3cb433，原样本机保存。它包含独立Git及可能的旧私有资料，不进入公开Git、不分发、不作当前运行配置，也不纳入普通恢复命令。更早清理前源码可查Git标签archive/pre-cleanup-20261122；当前运行源码使用freeze/v3.1.0-20261206，标签未移动。

后续归档严格执行[目录规范](../docs/07-项目目录与归档规范.md)。原生诊断仍要使用的资料已独立放到[tools/fixtures](../tools/fixtures/README.md)，不依赖解压历史包。

[当前发布证据](../releases/README.md) · [现行文档](../docs/README.md)
