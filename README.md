# PaperRepro 0.4.2 · 论文复现实验工作台

## Windows 双击启动

在项目根目录双击 [PaperRepro.exe](PaperRepro.exe)。启动器会使用现有的 .venv，在后台静默启动服务，就绪后打开 http://127.0.0.1:8791 。再次双击会复用已运行的服务，关闭浏览器后后台仍可继续执行任务。启动失败时会弹出提示，日志保存在 D:/ZIAN_Cache/PaperRepro/launcher/backend.log（无 D 盘时使用项目下的 .launcher 目录）。

EXE 需要与项目源码和已安装依赖的 .venv 一起使用。重新构建时在项目目录运行 PowerShell 脚本 windows/build.ps1。


## 从 PDF 到代码

1. 新建任务时可直接选择 PDF，也可填写本机路径。选中的文件保存在本机工作区 uploads 文件夹。选择本机或 SSH 目标并探查算力。
2. 在「从论文生成代码」填写实验目标和 PDF 物理页码，例如第 4.1 节的主实验与消融，页码填 3,4,5,6。留空时自动选择实验，默认发送全文。单次限 60 页和 12 万字符，扫描件需先 OCR。
3. 选择 DeepSeek 或 Codex CLI，再点击「生成实验代码」。所选模型收到指定页的文字和目标，输出代码、实验清单、证据页和假设。校验未通过时最多再请求一次。Codex CLI 使用工作台所在电脑的 CLI 登录，需要 `codex` 在 PATH 中。DeepSeek 通过官方 API 计费。仓库链接目前用于记录出处。
4. 核对原文和生成代码，确认算力与预览清单后批准运行。代码静态检查会拦截部分危险调用，执行进程仍有操作系统账户权限，建议使用隔离的实验环境。生成、预览和正式执行分开，修改 PDF 或生成文件后需重新核对。
5. 查看逐种子指标、消融判断与重放包。缺少精确论文值时只报告实测结果，不依据图形猜测数值。页码和数字存在性检查不能证明数据集、单位与实验行对应正确。AI 生成的结果可手动归档，但不直接作为已核验经验导出。

运行成功或失败后，可点击「用 Codex 分析结果」。它读取当前实验设计、指标和近期日志，并建议结束、修改方案、修复执行或补充证据。继续运行时使用工作台原有的预览或执行入口。

MNIST 分类模式由模型生成网络、优化器和损失，工作台负责校验数据、固定种子、训练和评估，执行端需要 PyTorch 和 NumPy。首次批准时从公开 MNIST 镜像获取 4 个压缩文件，核对指纹后按需同步至 SSH，重放包包含数据。可提前把标准压缩文件放入工作区 datasets/mnist。二值输入按 0.5 阈值处理。内置过程使用打乱后的整批数据，不足一批的尾部跳过。

通用模式生成 run_experiment(variant, seed, data_dir, device) 函数。运行端需准备依赖与 data 目录下的数据。每次复现聚焦一组实验，其他数据集、需额外权重或分布式训练的论文依赖实际资源及实现核验。自动生成不保证任意论文都能运行。

## DeepSeek 配置

两套工作台均优先从本机进程的 DEEPSEEK_API_KEY 读取密钥。Windows 还支持当前用户 DPAPI 凭据。默认使用 deepseek-flash，可通过 ZIAN_DEEPSEEK_MODEL 指定其他可用模型。更新凭据时在本机 PowerShell 中运行以下命令，密钥输入不会回显。

~~~powershell
$dir = Join-Path $env:LOCALAPPDATA 'ZIAN_AI'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Read-Host 'DeepSeek API key' -AsSecureString | ConvertFrom-SecureString | Set-Content -Encoding ascii -LiteralPath (Join-Path $dir 'deepseek.dpapi')
~~~

## 按清单执行并诊断

在工作台中新建任务，填入可信的本机 Python 脚本路径，展开「自主实验」。点击预览并核对清单、脚本指纹、目标主机和单项超时。批准后执行主实验和消融。主实验达到论文参考水平但原消融未能支持归因时，自动执行清单内的诊断对照。每个对照都需要写明检验的假设。补充对照独立报告收益与校正后的显著性，不会据此认定原主张有效。

可以用装有 PyTorch 的主机运行 examples/interaction.py。任务标题请用「[示例] 交互特征」。它使用合成数据和示例参考值，可检查去掉噪声和去掉乘积特征的结果。不要用它作为论文证据。

- 脚本支持 --variant 和 --seeds，完整清单见上述脚本顶部的单行 # PAPER_REPRO_PLAN: 声明。也可以直接在界面粘贴 JSON。预览只读取文件。修改脚本、清单或任务状态后需要重新预览。
- 一份清单固定一组数据和一个指标、3 至 100 个配对种子、一项主实验及至少一项消融，总项数不超过 24。每项进程输出一条下文格式的指标，实验名、实验类型、数据集、指标、方向和种子顺序必须一致。主实验和消融的参考值在清单中填写。多指标脚本可使用下方的单条命令模式。
- 重新运行会在任务的 campaigns 目录保存旧状态快照，分开保存每次清单的重放包。需要停止时可选择「本项结束后停止」。中断、错误或输出不一致时不评估残缺结果。重新探查算力后可以从头运行。
- 在清单重放目录运行 python replay.py，检查脚本摘要、实验身份和每个种子的结果。允许相对误差 1e-6、绝对误差 1e-8。脚本以当前用户权限运行，重放前应复核脚本及依赖。脚本自行负责正确使用种子和适配参数。
- API 先 POST /api/tasks/{id}/preview，提供 script_path 和可选 plan。再向同任务的 /campaign 提交相同请求并附上预览返回的 approval。只有用户确认后才归档到知识库。

## 从脚本到实测对照

1. 在运行目标中选择本机或 SSH。可直接填本机 OpenSSH 配置中的主机别名，留空用户名和端口以沿用其配置。SSH 使用该主机的 python，远端工作目录需可写。首次运行和资源条件变化时检查空闲显存，降配要先确认。脚本可通过环境变量 PAPER_REPRO_SETTINGS 读取 JSON 形式的方案，实际配置仍需核对。
2. 填本机 .py 文件路径，在命令框输入 python {script} main，应用自动归档脚本并按需上传。消融可切换实验阶段后输入 python {script} ablation，参数取决于你的脚本。使用已有环境也可直接输入命令。
3. 各实验每项指标向标准输出写一行。用 dataset 区分数据集或不同实验设置，用同名指标和同一组种子进行配对。每条记录包含该组全部种子的实测值，重跑同一变体时替换同名指标。下面是格式示例。

    PAPER_REPRO_METRIC: {"experiment_type":"main","variant_name":"full","dataset":"dev","metric_name":"F1","higher_is_better":true,"paper_value":80,"seeds":[42,123,456],"repro_values":[80.2,79.9,80.1]}

4. 点击「汇总已有指标并评估」。均值与论文固定参考值的差距和消融提供的机制证据分别报告。消融至少需要各三次有效观测。明确给出种子时按 ID 配对，否则以独立样本假设作 Welch 检验。不同种子集合、方差不足或缺消融都不能作为可靠归因。
5. 确认归档后，仅新版实跑、通过证据条件且用户确认的记录可导出。示例及手工数据只作本地归档。旧记录需重新运行并评估。更新或撤回后请在 RSI 再次同步。
6. 记录中显示重放包目录。核对源码与命令后用 python replay.py 重放。外部模型、数据和依赖由运行环境提供，Dockerfile 是参考模板。仅对可信脚本使用本机回环服务。

## 本地启动

从已有环境升级时，用项目解释器安装新增的 scipy>=1.11 依赖。首次安装可执行 uv sync --extra dev 或 pip install -e ".[dev]"。



```bash
cd E:\personel_projects\PaperRepro
.\.venv\Scripts\python.exe -m paper_repro serve --port 8761
# 浏览器访问 http://127.0.0.1:8761
```
