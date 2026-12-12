# 部署与运维

[返回文档索引](README.md) · [开发与验证](development.md)

## 环境与依赖

使用 `uv` 管理 Python 环境与锁文件（Python 版本以 `pyproject.toml` 为准；日常同步不主动升级锁定依赖）：

```bash
uv sync --locked --extra web
```

- 前端构建产物输出至 `scMM/api/static`（`cd frontend && npm run build`）。
- 唯一正式入口为单进程 `scmm-web`（Vue + FastAPI），禁止使用多 ASGI worker 分割内存工作区。

## Thermo RAW 额外依赖

读取 Thermo `.raw` profile 文件需独立部署 .NET / Thermo RawFileReader 外部组件（不隐式转换为 mzML；centroid 谱直接报错）：

- 配置外部 reader 可执行路径（通过服务器配置或环境变量指定），确保运行用户具备读取权限。
- 每次调用遵循协议、超时与进程资源回收检查；reader 失败时返回明确错误。

## 服务器配置与账号

服务器资源配置、认证数据库、监控数据库与个人 AI 凭据均保存在仓库外目录：

- **开发服务**：`dev` 分支（`~/scMM`），用户级 `scmm-dev.service` 监听 **5007**，项目根 `~/.local/state/scmm/dev/results`。
- **生产服务**：`main` 分支 worktree（`~/scMM-prod`），用户级 `scmm-ui.service` 监听 **5006**，项目根 `~/data/results`。
- **共享只读原始目录**：`~/data`；回收区共用 `~/data/results/recycle`。
- 必须启用认证（不降级匿名）；管理员在**我的账号 → 团队管理**创建成员账号并分发 24 小时一次性凭据。

## 数据库与可选资源

- **注释数据库**：官方脂质数据库与离子背景资源由管理员在**我的账号 → 服务器维护**或运维脚本更新，旧版本保留以兼容历史项目。
- **插件启用**：相关网络、监督与 SHAP、伪时间与趋势由服务器配置按需启用；可选资源按用途校验，失效不回退到错误路径。

## 监控、维护与发布回滚

- **部署优先维护**：使用 `scripts/scmm_env.py release` 发布生产时，先通知在线用户并限时收集草稿、逐工作区尽力暂存/恢复；正式项目写入须安全结束、后台计算任务须限时停止并核实进程退出后再更新代码与重启服务。
- **失联与未保存状态**：未保存草稿、失联页面与单个恢复失败独立记录，不无限阻塞部署。
- **回滚**：使用 `python3 scripts/scmm_env.py rollback <提交或标签>` 仅恢复代码与锁定依赖，不恢复数据、不强推远端。
