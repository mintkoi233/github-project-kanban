"""執行報告：每個步驟把結果記成五類之一，最後印成一份白話報告。"""
from __future__ import annotations

from dataclasses import dataclass, field

# （屬性名, 報告裡的標題），順序就是報告裡的順序。
_SECTIONS = (
    ("created", "新建"),
    ("changed", "更新"),
    ("kept", "本來就有"),
    ("failed", "沒做成"),
    ("manual", "要在網頁上做的步驟"),
)
_KINDS = tuple(attr for attr, _ in _SECTIONS)


@dataclass
class Report:
    created: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)

    def add(self, kind: str, msg: str) -> None:
        """kind 是 created、changed、kept、failed、manual 其中之一。"""
        if kind not in _KINDS:
            raise ValueError(f"報告沒有「{kind}」這一類，只有：{'、'.join(_KINDS)}")
        getattr(self, kind).append(msg)

    def exit_code(self) -> int:
        """有任何一件沒做成就回 1，否則 0。"""
        return 1 if self.failed else 0

    def render(self) -> str:
        """五段中文標題；空的段落寫（無）；網頁步驟編號，方便照著一步一步做。"""
        blocks = []
        for attr, title in _SECTIONS:
            lines = getattr(self, attr)
            if not lines:
                body = ["（無）"]
            elif attr == "manual":
                body = [f"{number}. {line}" for number, line in enumerate(lines, start=1)]
            else:
                body = [f"- {line}" for line in lines]
            blocks.append("\n".join([f"【{title}】", *body]))
        return "\n\n".join(blocks)
