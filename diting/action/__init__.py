"""行动闭环（action）：从「给结论」到「给证据 + 给路径 + 帮执行」。

- complaint  由甄别报告生成结构化投诉材料草稿（事实陈述 / 证据清单带来源 /
             涉嫌违反的规定条目 / 诉求 / 建议渠道），Markdown + dict 双形态；
             措辞遵守风险提示框架，不下法律结论
- tracker    投诉处理进度跟踪（草稿→已提交→平台受理→处理中→已解决/驳回），
             复用 longtask 的任务与检查点存储

红线：草稿只整理用户可核验的事实与证据，结论以平台及监管部门认定为准；
画像数据不进入草稿内容与风险判定（D-08）。
"""

from .complaint import (DISCLAIMER, SUSPECTED_WORDING, ComplaintDraft, draft_complaint,
                        normalize_report, wording_violations)
from .tracker import (STAGE_LABEL, STAGES, ComplaintStatus, ComplaintTracker, parse_stage,
                      render_status)

__all__ = [
                        "DISCLAIMER",
                        "STAGES",
                        "STAGE_LABEL",
                        "SUSPECTED_WORDING",
                        "ComplaintDraft",
                        "ComplaintStatus",
                        "ComplaintTracker",
                        "draft_complaint",
                        "normalize_report",
                        "parse_stage",
                        "render_status",
                        "wording_violations",
]
