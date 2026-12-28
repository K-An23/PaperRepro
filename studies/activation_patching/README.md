# Zhang 与 Nanda 的激活修补实验

对应 [ICLR 2024 会议记录](https://proceedings.iclr.cc/paper_files/paper/2024/hash/06a52a54c8ee03cd86771136bc91eb1f-Abstract-Conference.html) 和 [arXiv v2 原文](https://arxiv.org/pdf/2309.16042v2)。本目录保存专用复现实验，原始测量、模型和数据库保存在运行目录或算力主机。

## 原文与实现的关系

- 原文附录 B 指向 [Easy-Transformer](https://github.com/redwoodresearch/Easy-Transformer/tree/ea15315dd24481e9e2ac5c3ef335d82907a1dc34)。复用其中的 IOI 生成器，按 SHA-256 校验再移除失效或未用的导入。注意力头经输出投影后的增量与残差相加。S-Inhibition 机制实验单独替换值向量。
- [PairedFacts](https://www.jsonkeeper.com/b/P1GL) 来自附录 I 的脚注。对 145 组全部做双向测试，检查答案为单个词元、两侧等长、关系后缀匹配。事实任务含起始符。MLP 滑动窗口在每层恢复干净状态的 MLP 输出，边界截断。偶数窗口向较早层多延伸一层。
- 文档字符串使用 [ACDC 的模板与词表](https://github.com/ArthurConmy/Automatic-Circuit-Discovery/blob/bc99ace817974b5584b7ee203d596a8e2bbcd399/acdc/docstring/prompts.py)，年份使用 [Hanna 的名词表](https://github.com/hannamw/gpt2-greater-than/tree/0e6dc8c2da87f7d2befeb2a4dd432fae404ea35a)。这些生成任务没有论文作者逐样本发布的随机数记录，因而只能按设定重新抽样。
- 论文未明确算术空格格式。保留带空格的首次运行，再做四种格式的配对诊断，并对紧凑格式做两次独立实验。答对首词元与完整答案的差别在单独的诊断中报告。减法的首词元有时只是负号。
- 模型权重固定到可获得的公开版本。模型仓库的提交号与文件校验值见 manifest.json 和 prepare.py，论文未逐项给出训练仓库的确切提交。使用 PyTorch 与 Transformers 重写修补逻辑，未发现覆盖本文全部实验的作者专用代码库。

## 在受信任的研究环境中重放

在包含本目录文件的独立工作目录执行。已测环境为 Python 3.9、PyTorch 2.5.1+cu121、Transformers 4.47.1、Accelerate、NumPy、tokenizers、requests 与 RTX 4090。请为模型、运行缓存和原始输出预留足够空间。prepare.py 先检验本地文件，再从固定来源补齐缺失文件。遇到校验冲突停止并列出路径。GPT-2 small 与 IOI 使用 AP_CACHE 指定的缓存，其余资产按当前目录查找。压缩或浏览器下载可能改变文本换行，请保留原始字节。

```powershell
python prepare.py
python heads.py 42 ioi pair abc years
python heads.py 43 ioi pair abc years
python docstrings.py
python mlp.py large fast-large facts
python mlp.py xl fast-xl facts
python mlp.py j fast-j add sub mul facts
python arithmetic_check.py
python mlp.py j fast-j tight-add tight-sub tight-mul
$env:AP_SEED = '43'
python mlp.py j fast-j tight-add tight-sub tight-mul
Remove-Item Env:AP_SEED
```

首次部署实际通过本地和 SSH 主机分段下载并复核文件摘要。上面的脚本使用固定的上游下载地址。原始图示条件缺失、随机种子和提示格式不能从模型权重中恢复。峰值、位置分组、指标归一化与逐头筛选的计算见 report.py。阈值为本次复核选择，定性相符与数值相符分开解释。

## 验证归档

在项目根目录用工作台 Python 环境运行以下命令。传入包含 report.json 和 verified 子目录的运行目录。程序核对资产摘要、原始测量与传输清单，并重新生成每项数值、判定、曲线和热图进行比较。此步骤无需 GPU。

```powershell
python -m studies.activation_patching.verify <运行目录>
```

collect.py 是这次已中断任务的本地恢复工具，要求 PDF、实验清单和测量摘要一致，且记录未被其他工作进程接管。没有开放网页写入任意测量的接口。通用执行器执行模型生成的脚本仍需可信隔离镜像。
