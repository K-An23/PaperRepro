"""Build the offline acceptance paper with ReportLab and Windows fonts."""

from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

for name, font in [("text", "msyh.ttc"), ("bold", "msyhbd.ttc"), ("mono", "consola.ttf")]:
    pdfmetrics.registerFont(TTFont(name, "C:/Windows/Fonts/" + font))
dest = Path(__file__).with_name("signed-channel.pdf")
c = Canvas(str(dest), pagesize=A4, invariant=1)
W, H = A4
ink = "#17243C"
muted = "#4E6079"
accent = "#335CAB"
green = "#117969"
rule = "#C9D5E7"
title = "信号通道的方向与强度如何影响分类决策？"
c.setTitle(title)
c.setAuthor("PaperRepro · Synthetic benchmark")


def txt(x, y, s, size=11, font="text", col=ink, anchor="left"):
    c.setFont(font, size)
    c.setFillColor(HexColor(col))
    {"left": c.drawString, "center": c.drawCentredString, "right": c.drawRightString}[anchor](
        x, H - y, str(s)
    )


def line(x, y, z, u, col=rule, w=0.65):
    c.setStrokeColor(HexColor(col))
    c.setLineWidth(w)
    c.line(x, H - y, z, H - u)


def box(x, y, w, h, col):
    c.setFillColor(HexColor(col))
    c.roundRect(x, H - y - h, w, h, 7, stroke=0, fill=1)


def page(n):
    txt(45, 43, "PAPERREPRO    /    METHODS NOTE     01", 10, "mono", accent)
    txt(W - 45, 43, "合成研究 · 仅供系统验收", 9, "text", muted, "right")
    line(45, 56, W - 45, 56)
    line(45, 787, W - 45, 787)
    txt(45, 807, "SIGNED CHANNEL     /     REPRODUCIBILITY BENCHMARK", 9, "mono", muted)
    txt(W - 45, 807, f"{n}   /   2", 10, "mono", muted, "right")


def head(y, n, s):
    txt(45, y, n, 13, "mono", accent)
    txt(78, y, s, 14, "bold")


def body(y, *words):
    for i, s in enumerate(words):
        assert pdfmetrics.stringWidth(s, "text", 11) < 506, s
        txt(45, y + 20 * i, s, 11, "text", ink)


def correct(k, permute=False):
    total = 0
    for a in [0, 1]:
        for d in range(8):
            u = (3 * d + 1) % 8 if permute else d
            total += int((k * (2 * a - 1) + 2 * u - 7 > 0) == bool(a))
    return total


points = [(k, correct(k)) for k in [0, 2, 4, 6, 8]]
assert [n for _, n in points] == [8, 10, 12, 14, 16] and correct(-4) == 4 and correct(4, True) == 12
page(1)
txt(45, 109, title, 22, "bold")
txt(46, 138, "A controlled intervention on a two-channel classifier", 13, "mono", accent)
box(45, 163, 505, 100, "#EFF4FC")
txt(60, 188, "摘要", 11, "bold", accent)
txt(60, 211, "我们用一个可穷举的二分类器研究信号通道对预测的贡献。固定干扰项后，正向增大信号")
txt(60, 231, "可以提高准确率。保持强度并反转方向则会降低准确率。结论仅适用于本文的有限样本")
txt(60, 251, "和给定的加性分类器。")
head(300, "01", "引言现象")
body(
    327,
    "干扰项不携带标签信息。仅保留干扰项时，每对具有相同干扰的样本恰有一个预测正确。",
    "我们由此得到一个可核对的现象。在 k = 0 时，共有 8 个样本正确，准确率为 50.00%。",
)
head(394, "02", "样本与分类器")
body(421, "样本编号 i 取从 0 到 15 的全部整数，每个样本权重相同。标签 a 与干扰编号 d 按下式定义。")
box(45, 440, 505, 86, "#F1F5F8")
for j, s in enumerate(
    [
        "a = i % 2                   d = i // 2",
        "score = k * (2 * a - 1) + (2 * d - 7)",
        "prediction = 1 if score > 0 else 0",
    ]
):
    txt(62, 463 + j * 23, s, 12, "mono", ink)
body(
    552,
    "这里 % 表示非负余数，// 表示整数除法。标签与信号共同来自同一二值因素。信号与干扰",
    "相加得到分数，只有分数严格大于零时才预测为 1。预测与 a 相同即为正确。",
    "所有实验均使用这 16 个样本。准确率以百分数报告，计算方式为正确数除以 16 再乘 100。",
    "我们逐个枚举样本，不涉及训练、抽样、外部模型或数据集。本文没有配套的开源仓库。",
)
head(666, "03", "主实验")
body(
    693,
    "主实验将强度固定为 k = 4。在这一条件下，12 个样本预测正确，准确率为 75.00%。",
    "相比引言中的零信号条件，正确样本数增加 4 个。下一页分别检验方向、强度与干扰次序。",
)
c.showPage()
page(2)
head(98, "04", "消融实验 · 改变信号强度")
body(125, "保持数据和预测规则不变。我们将 k 依次设为 0、2、4、6、8，并在每个点重新计算全部预测。")
box(45, 149, 505, 220, "#F4F7FC")
txt(63, 173, "准确率（%）", 10, "bold", muted)
for v in [50, 75, 100]:
    y = 320 - (v - 50) * 2.3
    line(104, y, 510, y)
    txt(91, y + 3, str(v), 10, "mono", muted, "right")
for j, (k, count) in enumerate(points):
    val = count * 100 / 16
    x = 112 + j * 97
    y = 320 - (val - 50) * 2.3
    if j:
        line(x - 97, y + 28.75, x, y, accent, 2.2)
    c.setFillColor(HexColor(accent))
    c.circle(x, H - y, 4, stroke=0, fill=1)
    txt(x, y - 12, f"{val:.2f}", 11, "mono", accent, "center")
    txt(x, 341, k, 10, "mono", muted, "center")
txt(303, 359, "信号系数 k", 9, "text", muted, "center")
txt(45, 393, "图 1　五个预设强度的完整消融曲线。各点的样本数相同。", 10, "text", muted)
body(
    422,
    "图 1 的五个准确率依次为 50.00%、62.50%、75.00%、87.50% 和 100.00%。",
    "在本实验中，k 每增加 2，恰好多出 2 个正确样本。这个规律不能外推到任意强度。",
)
head(494, "05", "机制分析 · 保持强度，反转方向")
body(
    521,
    "将主实验中的 k 从 4 改为 -4，其余条件不变。此时正确样本数降至 4，准确率为 25.00%。",
    "两个方向的绝对强度相同，结果却相差 50 个百分点。该现象支持方向对预测有因果影响。",
)
head(595, "A", "附录验证 · 重新排列干扰项")
body(622, "固定 k = 4。仅将分数中的 d 替换为下式给出的 u，不改变样本标签。")
box(45, 640, 505, 41, "#F1F5F8")
txt(61, 666, "u = (3 * d + 1) % 8       score = 4 * (2 * a - 1) + (2 * u - 7)", 11, "mono")
body(
    706,
    "变换后仍有 12 个样本预测正确，准确率为 75.00%。这一排列保持了条件分布，因而总准确率",
    "不变。上述结果来自有限集合上的确定性枚举，没有独立训练重复，也不能作为大模型实证。",
)
c.save()
print(dest)
