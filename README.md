# scMM

scMM 是面向 CyESI 单细胞质谱的服务器网页工作台（当前版本 0.2.0 Alpha），模仿 MetaboAnalyst 的分步交互组织，以 1920 × 1080 桌面为设计基准。支持从 Thermo profile RAW、mzML、mzXML 提取“细胞 × 特征”定量矩阵，或直接导入特征表／定量矩阵完成注释与统计分析。

## 三大工作流板块

| 手上的数据 | 对应板块 | 操作指南 |
|---|---|---|
| 原始谱（RAW / mzML / mzXML），可选 m/z 清单 | **细胞提取** | [细胞提取指南](docs/extraction.md) |
| m/z 特征表或待注释定量矩阵 | **特征注释** | [特征注释指南](docs/annotation.md) |
| 细胞或样本定量矩阵 | **统计分析** | [统计分析指南](docs/statistics.md) |

## 快速开始

1. 使用管理员创建的账号登录 `scmm-web` 网页。
2. 在**项目首页**新建或打开项目，按左侧边栏带编号的步骤依次推进；每页顶部横幅提示当前目标与下一步主操作。
3. 随时点击顶栏绿色**保存项目**写入当前快照；在**结果与保存**页通过分组下载清单导出表格、报告或独立 H5AD。

更多入口：[项目与数据管理](docs/projects-and-data.md) · [文档导航](docs/README.md) · [AI 分析助手](docs/projects-and-data.md#ai-分析助手)
