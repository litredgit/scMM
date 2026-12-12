# 开发与验证

[返回文档索引](README.md) · [部署与运维](deployment.md) · [主体方法插件协议](method-plugins.md) · [内部接口与数据契约](internal-reference.md)

## 代码结构与状态所有权

- **领域与科学计算**（`scMM/`）：`CyESIData` 为稳定数据门面，AnnData 承载分析矩阵、细胞/特征注释、层、嵌入及处理溯源；离子体系按不可变测量根（L0）、独立来源视图（L1/L2）与版本化候选覆盖层（L3）组织。
- **应用与工作区层**（`scMM/application/`）：`web_workspace.py` 按登录用户隔离内存工作区，检查工作区修订与项目磁盘修订；`ai_docs.py` 提供白名单指南摘录。
- **HTTP 边界**（`scMM/api/`）：FastAPI 单进程服务，静态托管 `scMM/api/static`。
- **前端工作台**（`frontend/src/`）：Vue 3 + TypeScript + Vite，仅持有表单与展示状态，不持有计算矩阵或模型；按 `projects`、`samples`、`raw`、`extraction`、`annotation`、`ions`、`preprocess`、`analysis`、`results`、`account`、`parameters`、`documentation` 模块划分。

## 开发环境

1. 后端：`uv sync --locked --all-extras --dev`，本地开发服务 `scmm-dev.service` 运行于 `http://127.0.0.1:5007`。
2. 前端：`cd frontend && npm install`，修改后执行 `npm run build` 更新 `scMM/api/static` 并重启 `scmm-dev.service` 供验收。

## 完整验证

```bash
# 前端格式、类型、单元测试与构建
cd frontend
npm run format:check
npm run typecheck
npm run test:unit
npm run build

# 后端全量或受影响测试
cd ..
.venv/bin/python -m pytest tests/tooling/test_documentation.py tests/api/test_ai_assistant.py -q
.venv/bin/python -m pytest -q

# 前端 1920x1080 Playwright 端到端验收
cd frontend
npx playwright test
```

## 专项验证与复现

真实实验对照（如 Thermo WT-1）、合成基准与原始机器报告统一登记于[验证报告](validation/README.md)，与远端 CI 及人工验收结论分开记录。

### 自动检查范围

自动 CI 对科学核心、项目存储与恢复、共享组件、发布脚本和检查规则的变更启用全量计划，路径见 `scripts/test_blocks.py` 的 `needs_full_ci`。其他常规变更按受影响范围运行轻量检查。手动触发或添加 `full-ci` 标签可强制完整验证。生产分支仅快进到已在开发分支检查的提交时沿用已有检查。

### 脂质注释规模检查

脂质查库与同位素关系生成的规模上限、耗时与内存预算在合成基准与真实注释样本中单独验证。

## 未完成事项与恢复条件

### 明确暂缓

- 上游统计方法中尚未完成数学定义与数值反例验收的候选算法暂缓接入，评估记录见[上游统计方法评估](appendix/statistical-method-notes.md)。

### 活动待办

- 独立提取验证需提供各批次确认的参考离子、人工窗口及对照矩阵。wt-1 重复性和其他 RAW 读谱检查不代替独立准确性。
- 离子归组、候选及二级证据验证需独立样本、标准品或已审阅谱库。定量同位素解卷积、空白校准和正式锁质量校正须先确定算法、对照和数值验收条件。
- PRM／tMS² 清单需在对应机型的 Method Editor 核对导入数量及参数。Exploris 原生方法文件生成需另行核实格式与实机结果。

## 上游源码快照

`scMM-new/` 与 `SCMM-GUI-0.2.0-source/` 仅作上游算法与需求对照参考，不直接替代当前实现。
