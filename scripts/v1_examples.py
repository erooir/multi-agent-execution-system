"""Synthetic, public-safe contract fixtures. Never imported by the runtime."""

PERIODS = [f"2026-0{i}-01/2026-0{i}-28" for i in (1, 2, 3)]
TOPIC = "南园图书馆开放服务"
RESEARCH = "图书标签识别"
QA = "南园图书馆设有哪两个阅览区？"
TEXT = (
    "合成联调资料。南园图书馆设有东区和西区两个阅览区。2026 年 1 至 3 月各月前 28 天，"
    "东区每月均开放，西区仅三月开放。公告与开放登记表均记载西区三月开放。"
    "馆内试验关注纸质标签识别。相同样本和照明条件下，甲方案使用模板匹配，识别率 80%，"
    "耗时 2 秒。乙方案使用轮廓匹配，识别率 90%，耗时 3 秒。尚未复测。"
)
REPORT = {"topic": "南园分区开放情况", "sections": ["东区", "西区"], "length": 100}
GEO = {
    "profile": "南园图书馆分两个阅览区。",
    "feature": "开放情况",
    "location": "南园图书馆西区",
    "answer": "西区仅三月开放。",
    "sources": ["南园开放记录"],
}
GEO_REPORT = {
    "title": REPORT["topic"],
    "summary": "东区持续开放，西区三月开放。",
    "sections": [
        {"name": "东区", "text": "记录覆盖一至三月各月前 28 天，东区均开放。"},
        {"name": "西区", "text": "前两期未开放，第三期开放。登记表和公告一致。"},
    ],
    "sources": ["南园开放记录"],
}
EXAMPLES = {
    "events/summary": (
        {"topic": TOPIC, "period": PERIODS[2], "focus": ["分区开放情况"]},
        {
            "overview": "三月前 28 天两个阅览区均开放。",
            "areas": [{"area": "东区", "summary": "持续开放。"}, {"area": "西区", "summary": "本月开放。"}],
            "pending": ["月末其余日期暂无记录。"],
        },
    ),
    "events/change": (
        {"topic": TOPIC, "periods": PERIODS, "question": "哪些分区开放情况发生变化？"},
        {
            "changes": ["一月仅东区开放。", "二月与一月相同。", "三月西区开放。"],
            "continuing": ["东区各期均开放。"],
            "judgment": "第三期新增西区开放，比较仅覆盖各月前 28 天。",
        },
    ),
    "events/verify": (
        {"question": "三月两个阅览区是否都开放，公告与登记表是否一致？"},
        {
            "finding": "在记录范围内一致。",
            "sources": ["同一份材料中对公告与登记表的转述，非独立原件。"],
            "confirmed": ["三月前 28 天两区均开放。"],
            "conflicts": [],
        },
    ),
    "research/discover": (
        {"topic": RESEARCH, "focus": ["方法", "后续验证"]},
        {
            "direction": "纸质标签识别",
            "problem": "兼顾识别率和耗时。",
            "methods": ["模板匹配", "轮廓匹配"],
            "progress": "同条件下乙的识别率较高，耗时较长。",
            "tracking": ["识别率", "耗时"],
            "recommendations": ["补充重复试验。"],
        },
    ),
    "research/track": (
        {"topic": RESEARCH, "periods": [PERIODS[2]], "question": "首次梳理现有结果。"},
        {
            "previous": None,
            "change": None,
            "progress": "两种方法已有同条件测试，尚无复测。",
            "replication": None,
            "revision": None,
        },
    ),
    "research/qa": (
        {"question": QA, "reference": "南园开放记录的分区说明"},
        {
            "answer": "东区和西区。",
            "method_source": None,
            "data_source": "南园开放记录的分区说明",
            "records": [],
        },
    ),
    "research/compare": (
        {
            "schemes": ["甲", "乙"],
            "metrics": ["识别率", "耗时"],
            "question": "要求识别率至少 85%，耗时不超过 3 秒。",
        },
        {
            "comparison": [
                {
                    "scheme": name,
                    "metric": metric,
                    "value": value,
                    "unit": unit,
                    "rate": f"{value}%" if unit == "%" else None,
                    "meets_target": ok,
                }
                for name, metric, value, unit, ok in [
                    ("甲", "识别率", 80, "%", False),
                    ("甲", "耗时", 2, "秒", True),
                    ("乙", "识别率", 90, "%", True),
                    ("乙", "耗时", 3, "秒", True),
                ]
            ],
            "difference": "在相同照明与样本条件下乙较准确，甲较快。",
            "recommendation": "乙满足两项要求，建议复测。",
        },
    ),
    "geo/overview": (
        {"topic": TOPIC, "period": PERIODS[2], "question": "本期西区是否开放？", "reference": "南园开放记录"},
        {**GEO, "answer": "三月前 28 天西区开放。"},
    ),
    "geo/change": ({"topic": TOPIC, "periods": PERIODS, "report": REPORT}, GEO_REPORT),
}
ALTERNATES = {
    "geo/overview": ({"topic": TOPIC, "period": "2026-01-01/2026-03-28", "report": REPORT}, GEO_REPORT),
    "geo/change": ({"topic": TOPIC, "periods": PERIODS, "question": "西区何时开放？"}, GEO),
}
