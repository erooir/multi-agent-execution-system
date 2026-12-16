"""Request and result contracts shared by FastAPI, the final agent and response validation."""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AfterValidator, ConfigDict, Field, create_model, model_validator

from ..contracts import AutonomousTextResult, Contract


class Strict(Contract):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)


def _period(text):
    start, sep, end = text.partition("/")
    if not sep or date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError("起始日不得晚于结束日")
    return text


def _unique(values):
    if len(set(values)) != len(values):
        raise ValueError("列表项不得重复")
    return values


def _chronological(periods):
    if periods != sorted(periods):
        raise ValueError("时段须按起始日升序排列")
    return _unique(periods)


Key = Annotated[str, Field(min_length=1, max_length=100)]
Item = Annotated[str, Field(min_length=1, max_length=200)]
Text = Annotated[str, Field(min_length=1, max_length=12000)]
Question = Annotated[str, Field(min_length=1, max_length=2000)]
Interval = Annotated[
    str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}/[0-9]{4}-[0-9]{2}-[0-9]{2}$"), AfterValidator(_period)
]
Periods = Annotated[list[Interval], Field(min_length=2, max_length=32), AfterValidator(_chronological)]
Names = Annotated[list[Item], Field(min_length=1, max_length=16), AfterValidator(_unique)]
Rate = Annotated[str, Field(pattern=r"^(100(\.0{1,4})?|([0-9]|[1-9][0-9])(\.[0-9]{1,4})?)%$")]


class Submission(Strict):
    project_id: Key = Field(description="已授权项目编号")
    idempotency_key: str = Field(
        min_length=1, max_length=140, description="本项目和账号内唯一的提交键，同内容重试沿用"
    )
    source_ids: Annotated[list[Item], AfterValidator(_unique)] = Field(
        default_factory=list, max_length=32, description="预先登记的项目来源键，非路径。追问时只需给新增来源"
    )
    public_egress_authorized: bool = Field(description="每次必须显式为 true 才能提交模型任务，未授权拒绝外发")
    parent_run_id: Key | None = Field(
        None, description="同项目、同账号、同业务的已完成运行编号。追问或补充时提供"
    )
    workflow_id: Key | None = Field(None, description="已保存的技能流程编号，省略时由平台规划")
    workflow_version: int | None = Field(None, ge=1, description="显式引用流程时必须指定的不可变版本")
    service_class: Literal["batch", "interactive"] | None = Field(
        None, description="默认问答走 interactive，其他走 batch"
    )

    @model_validator(mode="after")
    def paired(self):
        if any(
            key.startswith(("/", "\\", "./", "../"))
            or "\\" in key
            or "://" in key
            or ":/" in key
            or ".." in key.split("/")
            for key in self.source_ids
        ):
            raise ValueError("来源键不能是文件路径或 URL")
        if (self.workflow_id is None) != (self.workflow_version is None):
            raise ValueError("workflow_id 与 workflow_version 必须同时指定")
        return self


class TopicRequest(Submission):
    topic: Item = Field(description="综述对象或研究主题")
    period: Interval | None = Field(None, description="资料时段，省略按资料实际范围")
    focus: Names | None = Field(None, description="按关注顺序列出需要覆盖的方面")


class ChangeRequest(Submission):
    topic: Item = Field(description="比较对象")
    periods: Periods = Field(description="至少两个比较时段，允许多期")
    question: Question | None = Field(None, description="具体比较问题或补充说明")


class VerifyRequest(Submission):
    question: Question = Field(description="待核对的陈述，允许多项，由智能体根据证据拆分")


class TrackRequest(Submission):
    topic: Item | None = Field(None, description="研究方向，首次必填，更新时可继承")
    periods: (
        Annotated[list[Interval], Field(min_length=1, max_length=32), AfterValidator(_chronological)] | None
    ) = Field(None, description="一个或多个跟踪期")
    question: Question | None = Field(None, description="需解释的变化或复测问题")

    @model_validator(mode="after")
    def initial_topic(self):
        if not self.parent_run_id and not self.topic:
            raise ValueError("首次梳理须指定 topic")
        return self


class QARequest(Submission):
    question: Question = Field(description="本次问题，追问时只写新问题")
    reference: Item | None = Field(None, description="指定页、图、表或附录，如第 2 页表 1")


class CompareRequest(Submission):
    schemes: Annotated[list[Item], Field(min_length=2, max_length=16), AfterValidator(_unique)] = Field(
        description="待比较方案名称，至少两个"
    )
    metrics: Names = Field(description="按优先级从高到低给出指标名称")
    question: Question | None = Field(None, description="评价要求，可注明目标值、单位和比较条件")

    @model_validator(mode="after")
    def bounded(self):
        if len(self.metrics) * len(self.schemes) > 64:
            raise ValueError("方案与指标的组合最多 64 项")
        return self


class Report(Strict):
    topic: Item = Field(description="报告标题")
    sections: Names = Field(description="章节名，按交付顺序填写")
    length: int = Field(ge=1, le=4000, description="期望正文篇幅，按中文字符数计，为写作目标")


class GeoRequest(Submission):
    topic: Item | None = Field(None, description="研究区域或对象，首次必填")
    question: Question | None = Field(None, description="问答时必填，与 report 二选一")
    report: Report | None = Field(None, description="需要报告时传入，与 question 二选一")

    @model_validator(mode="after")
    def one_mode(self):
        if not self.topic and not self.parent_run_id:
            raise ValueError("首次调用须指定 topic")
        if bool(self.question) == bool(self.report):
            raise ValueError("必须且只能选择 question 或 report")
        return self


class OverviewRequest(GeoRequest):
    period: Interval | None = Field(None, description="统一资料时段，首次必填，追问可继承")
    reference: Item | None = Field(None, description="可选的资料图号、图斑编号或文字描述")

    @model_validator(mode="after")
    def needs_period(self):
        if not self.parent_run_id and not self.period:
            raise ValueError("首次调用须指定 period")
        return self


class GeoChangeRequest(GeoRequest):
    periods: Periods | None = Field(None, description="首次至少两期，后续省略则继承原时段")

    @model_validator(mode="after")
    def needs_periods(self):
        if not self.parent_run_id and not self.periods:
            raise ValueError("首次调用须指定 periods")
        return self


class Area(Strict):
    area: Text = Field(description="分区名")
    summary: Text = Field(description="该分区的摘要")


class Summary(Strict):
    overview: Text = Field(description="总体综述")
    areas: list[Area] = Field(min_length=1, description="区域综述与事件综述都必须给出分区数组")
    pending: list[Text] = Field(description="待核实事项，无则空数组")


class Changes(Strict):
    changes: list[Text] = Field(description="按阶段列出的变化事项")
    continuing: list[Text] = Field(description="持续存在的现象")
    judgment: Text = Field(description="总体判断和修订说明")


class Verification(Strict):
    finding: Text = Field(description="核验结论")
    sources: list[Text] = Field(min_length=1, description="所据资料说明，标注同源关系")
    confirmed: list[Text] = Field(description="已核实事项")
    conflicts: list[Text] = Field(description="相互矛盾或仍有争议的事项")


class Discovery(Strict):
    direction: Text = Field(description="研究方向")
    problem: Text = Field(description="研究问题")
    methods: list[Text] = Field(description="代表性方法")
    progress: Text = Field(description="进展和代表性成果")
    tracking: list[Text] = Field(description="后续需跟踪的对象或指标")
    recommendations: list[Text] = Field(description="建议采取的研究或核查动作")


class Tracking(Strict):
    previous: Text | None = Field(description="此前情况，缺少前期依据时为 null")
    change: Text | None = Field(description="本期变化，无法比较时为 null")
    progress: Text = Field(description="当前路线、研究团队、结果与分歧")
    replication: Text | None = Field(description="复测或复现结果，未提供时为 null")
    revision: Text | None = Field(description="对原结论的修订，首次无原结论时为 null")


class Record(Strict):
    scheme: Text = Field(description="方案或分组名称")
    total: int = Field(gt=0, description="样本总数")
    matched: int = Field(ge=0, description="符合条件的记录数")
    rate: Rate = Field(description="matched / total 的百分比字符串，最多四位小数")

    @model_validator(mode="after")
    def reconciled(self):
        rate = Decimal(self.rate[:-1])
        if self.matched > self.total or abs(rate - Decimal(self.matched) * 100 / self.total) > Decimal(
            5
        ).scaleb(rate.as_tuple().exponent - 1):
            raise ValueError("matched、total 和 rate 不一致")
        return self


class Answer(Strict):
    answer: Text = Field(description="本轮答复")
    method_source: Text | None = Field(description="方法、条款或附录出处，无此项时为 null")
    data_source: Text | None = Field(description="数据出处或页码、图表位置，无此项时为 null")
    records: list[Record] = Field(description="可复算记录，纯文本问答仍返回空数组 []")


class ComparisonItem(Strict):
    scheme: Item = Field(description="与请求一致的方案名称")
    metric: Item = Field(description="与请求一致的指标名称")
    value: float | None = Field(description="原单位下的数值，百分数 78% 填 78，未知为 null")
    unit: Item = Field(description="计量单位，如 %、秒、件")
    rate: Rate | None = Field(description="百分比字符串，非百分比或未知为 null")
    meets_target: bool | None = Field(description="是否达标，无依据或未设目标时为 null")

    @model_validator(mode="after")
    def consistent(self):
        if self.value is None and self.meets_target is not None:
            raise ValueError("无测量值不得判断达标")
        if self.unit == "%" and self.value is not None:
            if not self.rate or float(self.rate[:-1]) != self.value:
                raise ValueError("百分比的 rate 与 value 必须一致")
        elif self.rate is not None:
            raise ValueError("非百分比或缺失值时 rate 必须为 null")
        return self


class Comparison(Strict):
    comparison: list[ComparisonItem] = Field(
        min_length=2, max_length=64, description="每个方案与指标组合恰好一条"
    )
    difference: Text = Field(description="差异、适用条件和可比性")
    recommendation: Text = Field(description="综合评价建议及依据")


class GeoAnswer(Strict):
    profile: Text = Field(description="研究对象概况")
    feature: Text = Field(description="所关注的要素")
    location: Text = Field(description="资料中的位置说明")
    answer: Text = Field(description="问题答复")
    sources: list[Text] = Field(min_length=1, description="所依据的来源说明")


class Section(Strict):
    name: Text = Field(description="章节名")
    text: Text = Field(description="章节正文")


class GeoReport(Strict):
    title: Text = Field(description="报告标题")
    summary: Text = Field(description="报告摘要")
    sections: list[Section] = Field(min_length=1, description="按指定章节顺序组织的正文")
    sources: list[Text] = Field(min_length=1, description="所依据的来源说明")


# Fixed route names, accepted payloads and final JSON use one shared registry.
OPERATIONS = {
    "events/summary": ("区域或事件综述", TopicRequest, Summary),
    "events/change": ("多阶段变化分析", ChangeRequest, Changes),
    "events/verify": ("多源交叉核验", VerifyRequest, Verification),
    "research/discover": ("前沿技术发现", TopicRequest, Discovery),
    "research/track": ("技术进展跟踪", TrackRequest, Tracking),
    "research/qa": ("文献与图表问答", QARequest, Answer),
    "research/compare": ("技术方案比较", CompareRequest, Comparison),
    "geo/overview": ("空间要素分析", OverviewRequest, GeoAnswer),
    "geo/change": ("地理环境变化研判", GeoChangeRequest, GeoAnswer),
}


def result_type(operation, params):
    return GeoReport if operation.startswith("geo/") and params.get("report") else OPERATIONS[operation][2]


@lru_cache(maxsize=16)
def agent_schema(result_model):
    return create_model(
        f"Delivered{result_model.__name__}", __base__=AutonomousTextResult, delivery=(result_model, ...)
    )


def validate_result(operation, params, value):
    result = result_type(operation, params).model_validate(value)
    if isinstance(result, Comparison):
        expected = {(name, metric) for name in params["schemes"] for metric in params["metrics"]}
        seen = {(v.scheme, v.metric) for v in result.comparison}
        if seen != expected or len(seen) != len(result.comparison):
            raise ValueError("方案和指标组合必须完整且不重复")
    if isinstance(result, GeoReport):
        report = params["report"]
        if result.title != report["topic"] or [s.name for s in result.sections] != report["sections"]:
            raise ValueError("报告标题或章节与请求不一致")
    return result.model_dump()
