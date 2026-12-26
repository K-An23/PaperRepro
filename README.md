# PaperRepro 0.6.0 · 论文复现实验工作台

## Windows 双击启动

在项目根目录双击 [PaperRepro.exe](PaperRepro.exe)。启动器会使用现有的 .venv，在后台静默启动服务，就绪后打开 http://127.0.0.1:8791 。再次双击会复用已运行的服务，关闭浏览器后后台仍可继续执行任务。启动失败时会弹出提示，日志保存在 D:/ZIAN_Cache/PaperRepro/launcher/backend.log（无 D 盘时使用项目下的 .launcher 目录）。

EXE 需要与项目源码和已安装依赖的 .venv 一起使用。重新构建时在项目目录运行 PowerShell 脚本 windows/build.ps1。


## 从 PDF 到代码

1. 上传 PDF，选择本机或 SSH 以及搜索强度。发布后由已登录的 Codex CLI 阅读论文，规划现象、主实验、消融和附录实验。当前文本提取上限为 60 页、12 万字符，扫描件需先 OCR。
2. 工作台会自动执行生成的 Python 脚本。静态检查不能隔离执行权限，请在独立的实验环境运行可信任务。仓库链接记录出处，生成的实验代码按自行实现标注。
3. 在任务面板查看进度。暂停会等待当前操作结束并保存检查点。再次运行默认继续优化，备注“重新跑”可重置搜索。搜索强度指导探索范围，单次命令仍有运行超时保护。
4. 点击子实验查看原文对照、参数与命令。完整试验记录在任务目录 research.json，运行日志在 STATE.json。网页流程自动归档，价值与是否达标分开判断。

## 准备模型和数据

Codex 根据原文及可用仓库内容选择资源，工作台锁定版本与校验值。SSH 先检查实验目录的资源缓存与 Hugging Face 对应快照。缺失文件经工作台下载、校验并同步至 SSH，服务器再次校验后才发布到资源目录。当前支持公开 Hugging Face 模型与数据文件、GitHub 已固定提交的源码文件。需要登录或接受许可的资源会返回错误。

脚本从 `PAPER_REPRO_SETTINGS` 的 `assets` 取得资源名与执行端路径。生成草稿可以用 `prepared_asset(name)` 和 `load_prepared_causal_lm(name, device)` 读取已准备资源。依赖官方数据生成器的实验使用受审阅脚本入口。重放包记录实际运行的清单、校验值与执行端路径，跨机器重放需先准备对应资源并调整路径。

MNIST 分类模式由模型生成网络、优化器和损失，工作台负责校验数据、固定种子、训练和评估，执行端需要 PyTorch 和 NumPy。首次执行时从公开 MNIST 镜像获取 4 个压缩文件，核对指纹后按需同步至 SSH，重放包包含数据。可提前把标准压缩文件放入工作区 datasets/mnist。二值输入按 0.5 阈值处理。内置过程使用打乱后的整批数据，不足一批的尾部跳过。

通用模式生成 run_experiment(variant, seed, data_dir, device) 函数。运行端需准备依赖与 data 目录下的数据。每次复现聚焦一组实验，其他数据集、需额外权重或分布式训练的论文依赖实际资源及实现核验。自动生成不保证任意论文都能运行。

## DeepSeek 配置

两套工作台均优先从本机进程的 DEEPSEEK_API_KEY 读取密钥。Windows 还支持当前用户 DPAPI 凭据。默认使用 deepseek-flash，可通过 ZIAN_DEEPSEEK_MODEL 指定其他可用模型。更新凭据时在本机 PowerShell 中运行以下命令，密钥输入不会回显。

~~~powershell
$dir = Join-Path $env:LOCALAPPDATA 'ZIAN_AI'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Read-Host 'DeepSeek API key' -AsSecureString | ConvertFrom-SecureString | Set-Content -Encoding ascii -LiteralPath (Join-Path $dir 'deepseek.dpapi')
~~~

## 兼容接口

旧版清单、生成和执行接口保留用于脚本接入，接口定义见本机服务的 /docs。网页发布使用 /api/tasks/{task_id}/research，暂停使用 /api/tasks/{task_id}/pause。任务目录中的 research.json 记录逐条件进度、参数和错误。网页实测自动归档，归档不代表通过 RSI 导出条件。

## 本地启动

从已有环境升级时，用项目解释器安装新增的 scipy>=1.11 依赖。首次安装可执行 uv sync --extra dev 或 pip install -e ".[dev]"。



```bash
cd E:\personel_projects\PaperRepro
.\.venv\Scripts\python.exe -m paper_repro serve --port 8761
# 浏览器访问 http://127.0.0.1:8761
```
