# -*- coding: utf-8 -*-
"""content.py — 说明文案单一来源（网页与静态导出共用，避免两处不一致）"""

TITLE = "WaitingLi的AI模型评分榜"
SUBTITLE = "基于 Artificial Analysis 公开数据的重新加权与加工"

LEAD = (
    "需要先说明的是，这套评分并不是我亲自去跑测试得出的，而是基于第三方评测机构 "
    "Artificial Analysis（AA）的现有公开数据，重新加权、加工而成。这套标准的核心，是寻找一个"
    "“没有短板、能打硬仗的六边形战士”，而不是一个只会做题的偏科生。"
)

BODY_LEAD = (
    "AA 的评测里有大量知识类 benchmark，但现实工作可以联网检索，所以我不看重模型死记硬背了多少知识。"
    "我从 AA 的数据里挑了五个最能反映真实工作流的评测来考察它："
)

POINTS = [
    (
        "第一，看真实工程中的编程判断力",
        "（对应 FrontierCode 与 Terminal-Bench 数据）。不仅要能写代码，还要能在模糊的需求中交付可以直接合并的补丁，"
        "并在真实终端里把系统跑通。",
    ),
    (
        "第二，看复杂现实中的权衡能力",
        "（对应 AutomationBench 与 AA-Briefcase 数据）。面对满是噪音的信息和严格的业务红线，"
        "就看它能否准确提炼关键要求、守住底线，把事办对。",
    ),
    (
        "第三，看不浪费人类注意力的沟通质量",
        "（对应 AA-PersonalityBench 里的语言正确性与可扫读性数据）。写出的文档和回答必须没有病句，"
        "能让人一眼看懂，不给人增加阅读负担。",
    ),
]

CLOSING = (
    "最后，在计分机制上，我采用了“木桶效应”的乘法模型——坚决不搞“高分补低分”那一套。"
    "因为现实工作中，一个环节的拉胯往往会让其他环节的努力归零，所以任何一方面的严重短板都会受到严厉惩罚。"
    "综合表现最均衡、最没有硬伤的模型，才是这套标准的首选。"
)

# 成本 / 输出 token / 耗时三项在页面上的标题与脚注
USAGE_TITLE = "成本与效率"
USAGE_NOTE = "一般而言，AA 的成本是按官方 API 的按量计费价格计算的，DeepSeek 取的是高峰价。"


def intro_html() -> str:
    """返回说明区的 HTML 片段（class 由页面各自定义样式）。"""
    items = "".join(
        f'<li><strong>{head}</strong>{tail}</li>' for head, tail in POINTS
    )
    return (
        f'<p class="intro-lead">{LEAD}</p>'
        f'<p>{BODY_LEAD}</p>'
        f'<ol class="intro-points">{items}</ol>'
        f'<p class="intro-closing">{CLOSING}</p>'
    )
