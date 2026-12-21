# PaperRepro 0.2 · 论文复现实验工作台

输入标题、可选 PDF 和资源需求，探查运行主机后执行经你确认的实验命令。PDF 用于摘录，仓库地址只记录来源。当前版本仍需提供实验脚本和评测设置，尚不能根据论文独立实现方法。

## 从脚本到实测对照

1. 在运行目标中选择本机或 SSH。SSH 使用该主机的 python，远端工作目录需可写。首次运行和资源条件变化时检查空闲显存，降配要先确认。脚本可通过环境变量 PAPER_REPRO_SETTINGS 读取 JSON 形式的方案，实际配置仍需核对。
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
