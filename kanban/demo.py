"""讀範例資料檔 demo-data.json：只讀檔、檢查、算日期，不碰 GitHub。

load_demo 把檔案讀成不可變的 dataclass，同時做完這幾件事：
- start／due 在檔案裡是「離今天幾天」（負數是過去），換成 YYYY-MM-DD；季度用截止日對照設定檔的季度表算出來。
- recent、body、comment 裡的 {today} 換成今天的 MM/DD；body 的每一節組成「### 標題」加內文的 Markdown。
- 子任務的類型固定是 subtask_type，組別與標籤跟著專案，自己底下不能再有子任務。
有任何不對的地方丟 DemoError，訊息是白話一行，指出是哪個工作項目的哪個鍵（最上層的鍵就點名那個鍵）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .config import BoardConfig, LabelSpec, Quarter

RECENT_LIMIT = 50  # 「近況」欄位的字數上限（PRD 的欄位表：MM/DD 做了什麼／接下來，50 字內）
TODAY_MARK = "{today}"  # 檔案裡寫這個，載入時換成今天的 MM/DD
FIELD_KEYS = ("group", "priority", "effort", "start", "due", "recent")  # field_names 要列的欄位


class DemoError(Exception):
    """範例資料檔有問題；訊息是白話一行，指出是哪個工作項目的哪個鍵。"""


@dataclass(frozen=True)
class DemoItem:
    """一個要放上看板的範例工作項目（專案、任務、例行或子任務）；字串都已經是最後要寫進 GitHub 的樣子。"""

    title: str  # 已經加上標題前綴
    type: str
    group: str
    priority: str
    effort: str | None
    status: str
    start: str  # YYYY-MM-DD
    due: str  # YYYY-MM-DD
    quarter: str | None  # 截止日不在設定檔任何一季裡就是 None
    labels: tuple[str, ...]
    recent: str  # 已換好 {today}；"" 是沒有近況
    body: str
    comment: str  # 已換好 {today}；"" 是沒有進度留言
    subtasks: tuple[DemoItem, ...]


@dataclass(frozen=True)
class DemoData:
    """整份範例資料：範例專用的標籤、欄位名稱、哪個狀態要關閉，以及所有工作項目。"""

    label: LabelSpec  # 範例資料專用的標籤，清除範例時靠它找出所有範例
    subtask_type: str
    closed_status: str  # 這個狀態的範例要關閉（對應 GitHub 的 closed）
    field_names: dict[str, str]  # 鍵：group、priority、effort、start、due、recent；值：組織裡的欄位名稱
    items: tuple[DemoItem, ...]


@dataclass(frozen=True)
class _Context:
    """讀每個工作項目都用得到的東西：設定檔裡的名稱表、今天、標題前綴、子任務類型。"""

    types: tuple[str, ...]
    statuses: tuple[str, ...]
    labels: tuple[str, ...]
    quarters: tuple[Quarter, ...]
    today: date
    prefix: str
    subtask_type: str


def quarter_of(day: date, quarters: tuple[Quarter, ...]) -> str | None:
    """day 落在哪一季（start <= day < start + days）；不在任何一季就回 None。"""
    for quarter in quarters:
        start = date.fromisoformat(quarter.start)
        if start <= day < start + timedelta(days=quarter.days):
            return quarter.title
    return None


# ---------------------------------------------------------------- 取值與檢查的小工具
# 每個工具的 where 是「檔案的哪一項」，錯誤訊息一律寫成「位置：問題」（寫法同 kanban/config.py）。


def _show(value: object) -> str:
    """錯誤訊息裡顯示目前的值；太長就截短。"""
    text = repr(value)
    return text if len(text) <= 40 else text[:40] + "…"


def _need(obj: dict, key: str, where: str) -> object:
    if key not in obj:
        raise DemoError(f"{where}：缺少必填的項目 {key}")
    return obj[key]


def _text(obj: dict, key: str, where: str, *, allow_empty: bool = False) -> str:
    value = _need(obj, key, where)
    if not isinstance(value, str):
        raise DemoError(f"{where}：{key} 要寫成文字，目前是 {_show(value)}")
    if not value and not allow_empty:
        raise DemoError(f"{where}：{key} 不能是空的")
    return value


def _optional_text(obj: dict, key: str, where: str) -> str | None:
    """沒寫或寫 null 就是沒有；有寫就要是文字。"""
    return None if obj.get(key) is None else _text(obj, key, where)


def _texts(obj: dict, key: str, where: str) -> tuple[str, ...]:
    items = _need(obj, key, where)
    if not isinstance(items, list) or not all(isinstance(item, str) and item for item in items):
        raise DemoError(f"{where}：{key} 要寫成文字清單，目前是 {_show(items)}")
    return tuple(items)


def _mapping(obj: dict, key: str, where: str) -> dict:
    value = _need(obj, key, where)
    if not isinstance(value, dict):
        raise DemoError(f"{where}：{key} 要寫成一組「名稱：值」，目前是 {_show(value)}")
    return value


def _entries(obj: dict, key: str, where: str, *, required: bool) -> list[dict]:
    """一串項目（每項是一組「名稱：值」）；required 為 False 時沒寫就是空的。"""
    value = _need(obj, key, where) if required else obj.get(key, [])
    if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
        raise DemoError(f"{where}：{key} 要寫成一串項目（每項是一組「名稱：值」），目前是 {_show(value)}")
    return value


def _choice(obj: dict, key: str, where: str, allowed: tuple[str, ...], source: str) -> str:
    """文字，而且要是設定檔 source 這一項裡有的名稱。"""
    value = _text(obj, key, where)
    if value not in allowed:
        raise DemoError(f"{where}：{key} 要用設定檔 {source} 裡有的名稱（{'、'.join(allowed)}），目前寫的是 {value}")
    return value


def _day(obj: dict, key: str, where: str, today: date) -> date:
    """start／due：離今天幾天的整數（負數是過去），換成實際日期。"""
    offset = _need(obj, key, where)
    if isinstance(offset, bool) or not isinstance(offset, int):
        raise DemoError(f"{where}：{key} 要寫成整數（離今天幾天，負數是過去），目前是 {_show(offset)}")
    try:
        return today + timedelta(days=offset)
    except OverflowError as exc:  # 數字大到日期放不下，不讓它變成一長串程式錯誤
        raise DemoError(f"{where}：{key} 是 {offset}，算出來的日期超出可以表示的範圍") from exc


def _fill(text: str, today: date) -> str:
    """把 {today} 換成今天的 MM/DD。"""
    return text.replace(TODAY_MARK, today.strftime("%m/%d"))


# ---------------------------------------------------------------- 每一種項目怎麼讀


def _name(entry: dict, index: int, noun: str, owner: str, prefix: str) -> str:
    """錯誤訊息裡這個項目的名字：有標題就用完整標題（含前綴），沒有就說「owner 的第幾個」。"""
    title = entry.get("title")
    if isinstance(title, str) and title:
        return f"範例資料檔的{noun}「{prefix}{title}」"
    return f"{owner}的第 {index + 1} 個{noun}"


def _parse_label(obj: dict) -> LabelSpec:
    where = "範例資料檔的 label"
    return LabelSpec(
        _text(obj, "name", where),
        _text(obj, "color", where),
        _text(obj, "description", where, allow_empty=True),
    )


def _parse_field_names(obj: dict) -> dict[str, str]:
    where = "範例資料檔的 field_names"
    return {key: _text(obj, key, where) for key in FIELD_KEYS}


def _parse_labels(obj: dict, where: str, ctx: _Context) -> tuple[str, ...]:
    labels = _texts(obj, "labels", where)
    for name in labels:
        if name not in ctx.labels:
            raise DemoError(f"{where}：labels 裡的「{name}」不在設定檔的 labels 裡（{'、'.join(ctx.labels)}）")
    return labels


def _render_body(sections: dict, where: str, ctx: _Context) -> str:
    """body 的每一節照檔案裡的順序寫成「### 標題」空一行接內文，節與節之間空一行。"""
    parts = []
    for heading, text in sections.items():
        if not isinstance(text, str) or not text:
            raise DemoError(f"{where}：body 的「{heading}」要寫成文字（不能是空的），目前是 {_show(text)}")
        parts.append(f"### {heading}\n\n{text}")
    return _fill("\n\n".join(parts), ctx.today)


def _reject_duplicate_titles(items: tuple[DemoItem, ...], where: str, noun: str) -> None:
    """同一批項目（最上層的工作項目，或同一個專案底下的子任務）的標題不能重複。

    放上 GitHub 的那一步靠標題（子任務再加上它的專案）認出已經建過的項目，同名的兩個重跑時分不出來。
    """
    seen: set[str] = set()
    for item in items:
        if item.title in seen:
            raise DemoError(f"{where}：有兩個同名的{noun}「{item.title}」，標題不能重複（重跑時靠標題認出已經建過的項目）")
        seen.add(item.title)


def _parse_subtasks(obj: dict, where: str, group: str, labels: tuple[str, ...], ctx: _Context) -> tuple[DemoItem, ...]:
    """子任務跟專案一樣讀，只是類型固定、組別與標籤跟著專案、自己底下沒有子任務（寫了也不理）；標題不能重複。"""
    inherited = {"type": ctx.subtask_type, "group": group, "labels": list(labels), "subtasks": []}
    subtasks = tuple(
        _parse_item({**entry, **inherited}, _name(entry, index, "子任務", where, ctx.prefix), ctx)
        for index, entry in enumerate(_entries(obj, "subtasks", where, required=False))
    )
    _reject_duplicate_titles(subtasks, where, "子任務")
    return subtasks


def _parse_item(obj: dict, where: str, ctx: _Context) -> DemoItem:
    title = ctx.prefix + _text(obj, "title", where)
    type_ = _choice(obj, "type", where, ctx.types, "issue_types")
    group = _text(obj, "group", where)
    priority = _text(obj, "priority", where)
    effort = _optional_text(obj, "effort", where)
    status = _choice(obj, "status", where, ctx.statuses, "statuses")
    start = _day(obj, "start", where, ctx.today)
    due = _day(obj, "due", where, ctx.today)
    if due < start:
        raise DemoError(f"{where}：due（{due.isoformat()}）比 start（{start.isoformat()}）還早，截止日不能早於開始日")
    labels = _parse_labels(obj, where, ctx)
    recent = _fill(_text(obj, "recent", where, allow_empty=True), ctx.today)
    if len(recent) > RECENT_LIMIT:
        raise DemoError(f"{where}：recent 換好日期之後有 {len(recent)} 個字，超過 {RECENT_LIMIT} 個字的上限")
    body = _render_body(_mapping(obj, "body", where), where, ctx)
    comment = _fill(_text(obj, "comment", where, allow_empty=True), ctx.today) if "comment" in obj else ""
    return DemoItem(
        title=title,
        type=type_,
        group=group,
        priority=priority,
        effort=effort,
        status=status,
        start=start.isoformat(),
        due=due.isoformat(),
        quarter=quarter_of(due, ctx.quarters),
        labels=labels,
        recent=recent,
        body=body,
        comment=comment,
        subtasks=_parse_subtasks(obj, where, group, labels, ctx),
    )


def _read(path: Path) -> object:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")  # utf-8-sig：檔案開頭有 BOM 也讀得進來，沒有 BOM 照常
    except (OSError, UnicodeDecodeError) as exc:
        raise DemoError(f"讀不到範例資料檔（檔案要存在，而且是 UTF-8 編碼）：{path}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise DemoError(f"範例資料檔格式有誤：第 {exc.lineno} 行第 {exc.colno} 個字附近看不懂（JSON 語法錯誤）") from exc


def load_demo(path: Path, cfg: BoardConfig, today: date) -> DemoData:
    """讀範例資料檔並對照設定檔檢查：類型、狀態、標籤要是設定檔有的，日期、近況字數、必填的鍵。

    標題要唯一：最上層的工作項目之間不能重複，同一個專案底下的子任務之間也不能重複（不同專案底下的子任務可以同名）。
    放上 GitHub 的那一步靠標題（子任務再加上它的專案）認出已經建過的項目，同名的兩個重跑時分不出來，所以這裡先擋下。
    """
    raw = _read(path)
    top = "範例資料檔"
    if not isinstance(raw, dict):
        raise DemoError(f"{top}：最外層要寫成一組「名稱：值」")
    statuses = tuple(status.name for status in cfg.statuses)
    ctx = _Context(
        types=cfg.issue_types,
        statuses=statuses,
        labels=tuple(label.name for label in cfg.labels),
        quarters=cfg.quarter_field.quarters,
        today=today,
        prefix=_text(raw, "title_prefix", top),
        subtask_type=_choice(raw, "subtask_type", top, cfg.issue_types, "issue_types"),
    )
    label = _parse_label(_mapping(raw, "label", top))
    closed_status = _choice(raw, "closed_status", top, statuses, "statuses")
    field_names = _parse_field_names(_mapping(raw, "field_names", top))
    items = tuple(
        _parse_item(entry, _name(entry, index, "工作項目", top, ctx.prefix), ctx)
        for index, entry in enumerate(_entries(raw, "items", top, required=True))
    )
    _reject_duplicate_titles(items, top, "工作項目")
    return DemoData(
        label=label,
        subtask_type=ctx.subtask_type,
        closed_status=closed_status,
        field_names=field_names,
        items=items,
    )
