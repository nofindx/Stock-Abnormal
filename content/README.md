# 内容与素材维护

本目录是当前维护工具和编辑资料，不进入小程序包或生产镜像；后端活动语录位于`server/content/quotes/library.json`。

| 位置 | 用途 |
| --- | --- |
| `quotes/游资语录摘录_2026-12-01.md` | 唯一保留的原始语录附件，根目录重复副本已按SHA核对合并 |
| `quotes/library-v*.json`、`review-v*.json`、`seed-v*.json` | 当前审校链的不可变基线与回归输入，仍有测试和重建引用，不作为无用旧版本删除 |
| `quotes/update.py`、`curate.py`、`build.py` | 语录新增、修改、撤下的预检与发布工具 |
| `quotes/banner-artwork.json`、构图脚本和测试 | 现有素材的来源、重建和完整性验证 |
| `branding/` | 导出的PNG及Mac ICNS图标，源字形仍为`miniprogram/assets/brand-mark.svg`，不混入docs |
| `check_miniprogram_package.py`、`optimize_miniprogram_png.py` | 包体检查与无损资源维护 |

来源核对、导入报告和网络材料是内容审校依据；公开可读不等于已取得任意商业使用授权。日常维护遵守`docs/06-语录设计与存储刷新方案.md`，不从原始附件直接覆盖线上内容库。
