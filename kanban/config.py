"""讀 board-config.json：所有名稱、選項、篩選、欄位、檔案路徑都只從這份設定檔來。

load_config 把檔案讀成不可變的 dataclass；有任何不對的地方丟 ConfigError，
訊息是白話一行，指出是設定檔的哪一項、哪個鍵。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

LAYOUTS = ("BOARD", "TABLE", "ROADMAP")
STATUS_COLORS = ("GRAY", "BLUE", "GREEN", "YELLOW", "ORANGE", "RED", "PINK", "PURPLE")

_DATE_FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class ConfigError(Exception):
    """設定檔有問題；訊息是白話一行。"""


@dataclass(frozen=True)
class OptionSpec:
    """Status 單選欄位的一個選項。"""

    name: str
    color: str
    description: str


@dataclass(frozen=True)
class Quarter:
    title: str
    start: str  # YYYY-MM-DD
    days: int


@dataclass(frozen=True)
class QuarterField:
    name: str
    quarters: tuple[Quarter, ...]


@dataclass(frozen=True)
class LabelSpec:
    name: str
    color: str  # 6 位十六進位，不含 #
    description: str


@dataclass(frozen=True)
class ViewSpec:
    name: str
    layout: str  # BOARD、TABLE、ROADMAP
    filter: str
    fields: tuple[str, ...]
    manual: dict  # 只能在網頁上設的項目，鍵的順序照設定檔；有寫 show_hierarchy 的話，值一定是 True 或 False


@dataclass(frozen=True)
class FileSpec:
    """要放進 repo 的一個檔案。template 和 source 剛好有一個有寫：

    template：文字範本，代入 {{鍵}} 之後寫上去；source：原樣上傳的檔案（例：PDF），一個位元組都不改。
    兩個路徑都相對於設定檔所在的資料夾。
    """

    repo: str
    path: str
    template: str = ""
    source: str = ""


@dataclass(frozen=True)
class RepoSpec:
    name: str
    description: str
    private: bool


@dataclass(frozen=True)
class ProjectSpec:
    title: str
    short_description: str
    readme_template: str


@dataclass(frozen=True)
class BoardConfig:
    org: str
    repo: str
    project: ProjectSpec
    statuses: tuple[OptionSpec, ...]
    quarter_field: QuarterField
    issue_fields: tuple[str, ...]
    issue_types: tuple[str, ...]
    labels: tuple[LabelSpec, ...]
    default_labels_to_remove: tuple[str, ...]
    views: tuple[ViewSpec, ...]
    extra_repos: tuple[RepoSpec, ...]
    files: tuple[FileSpec, ...]
    ui_steps: tuple[str, ...]


# ---------------------------------------------------------------- 取值與檢查的小工具
# 每個工具的 where 是「設定檔的哪一項」，錯誤訊息一律寫成「位置：問題」。


def _show(value: object) -> str:
    """錯誤訊息裡顯示目前的值；太長就截短。"""
    text = repr(value)
    return text if len(text) <= 40 else text[:40] + "…"


def _where(noun: str, item: dict, index: int, key: str = "name") -> str:
    """清單裡某一項的名字：有名稱就用名稱，沒有就用第幾個。"""
    name = item.get(key)
    if isinstance(name, str) and name:
        return f"設定檔的{noun}「{name}」"
    return f"設定檔的第 {index + 1} 個{noun}"


def _need(obj: dict, key: str, where: str) -> object:
    if key not in obj:
        raise ConfigError(f"{where}：缺少必填的項目 {key}")
    return obj[key]


def _text(obj: dict, key: str, where: str, *, allow_empty: bool = False) -> str:
    value = _need(obj, key, where)
    if not isinstance(value, str):
        raise ConfigError(f"{where}：{key} 要寫成文字，目前是 {_show(value)}")
    if not value and not allow_empty:
        raise ConfigError(f"{where}：{key} 不能是空的")
    return value


def _whole_number(obj: dict, key: str, where: str) -> int:
    value = _need(obj, key, where)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(f"{where}：{key} 要寫成大於 0 的整數，目前是 {_show(value)}")
    return value


def _flag(obj: dict, key: str, where: str) -> bool:
    value = _need(obj, key, where)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}：{key} 要寫成 true 或 false，目前是 {_show(value)}")
    return value


def _texts(obj: dict, key: str, where: str) -> tuple[str, ...]:
    items = _need(obj, key, where)
    if not isinstance(items, list) or not all(isinstance(item, str) and item for item in items):
        raise ConfigError(f"{where}：{key} 要寫成文字清單，目前是 {_show(items)}")
    return tuple(items)


def _mapping(obj: dict, key: str, where: str) -> dict:
    value = _need(obj, key, where)
    if not isinstance(value, dict):
        raise ConfigError(f"{where}：{key} 要寫成一組「名稱：值」，目前是 {_show(value)}")
    return value


def _parse_list(obj: dict, key: str, where: str, parse_item, *, at_least_one: bool = False) -> tuple:
    """把一串「名稱：值」的項目，逐項交給 parse_item(item, index)，收成 tuple。"""
    items = _need(obj, key, where)
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ConfigError(f"{where}：{key} 要寫成一串項目（每項是一組「名稱：值」），目前是 {_show(items)}")
    if at_least_one and not items:
        raise ConfigError(f"{where}：{key} 至少要有一項")
    return tuple(parse_item(item, index) for index, item in enumerate(items))


def _is_calendar_date(text: str) -> bool:
    if not _DATE_FORMAT.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


# ---------------------------------------------------------------- 每一種項目怎麼讀


def _parse_project(obj: dict) -> ProjectSpec:
    where = "設定檔的 project"
    return ProjectSpec(
        title=_text(obj, "title", where),
        short_description=_text(obj, "short_description", where, allow_empty=True),
        readme_template=_text(obj, "readme_template", where),
    )


def _parse_status(item: dict, index: int) -> OptionSpec:
    where = _where("狀態", item, index)
    name = _text(item, "name", where)
    color = _text(item, "color", where)
    if color not in STATUS_COLORS:
        raise ConfigError(f"{where}：color 只能是 {'、'.join(STATUS_COLORS)}，目前寫的是 {color}")
    return OptionSpec(name, color, _text(item, "description", where, allow_empty=True))


def _parse_quarter(item: dict, index: int) -> Quarter:
    where = _where("季度", item, index, key="title")
    title = _text(item, "title", where)
    start = _text(item, "start", where)
    if not _is_calendar_date(start):
        raise ConfigError(f"{where}：start 要寫成 YYYY-MM-DD（例：2027-01-01），目前寫的是 {start}")
    return Quarter(title, start, _whole_number(item, "days", where))


def _parse_quarter_field(obj: dict) -> QuarterField:
    where = "設定檔的 quarter_field"
    name = _text(obj, "name", where)
    return QuarterField(name, _parse_list(obj, "quarters", where, _parse_quarter, at_least_one=True))


def _parse_label(item: dict, index: int) -> LabelSpec:
    where = _where("標籤", item, index)
    name = _text(item, "name", where)
    # 標籤顏色是 GitHub 要的 6 位十六進位（不含 #），原樣讀進來，不套用看板狀態的顏色表。
    return LabelSpec(name, _text(item, "color", where), _text(item, "description", where, allow_empty=True))


def _parse_view(item: dict, index: int) -> ViewSpec:
    where = _where("檢視", item, index)
    name = _text(item, "name", where)
    layout = _text(item, "layout", where)
    if layout not in LAYOUTS:
        raise ConfigError(f"{where}：layout 只能是 {'、'.join(LAYOUTS)}，目前寫的是 {layout}")
    filter_ = _text(item, "filter", where, allow_empty=True)
    fields = _texts(item, "fields", where)
    if layout == "ROADMAP" and fields:
        # GitHub 的限制：建立甘特圖分頁時帶 visibleFieldIds 會被拒絕（Roadmap views do not support visible fields.）
        raise ConfigError(f"{where}：layout 是 ROADMAP（甘特圖），GitHub 不讓甘特圖指定顯示欄位，fields 請留空清單 []")
    manual = dict(_mapping(item, "manual", where))
    if "show_hierarchy" in manual:
        # 網頁步驟靠它決定寫「打開」還是「關掉 Show hierarchy」：要寫成 true 或 false；
        # 別的值（例：文字 "false"）網頁步驟不認得，那一行會悄悄略過它，請人去關掉的那一句就不見了，所以在這裡擋下來
        _flag(manual, "show_hierarchy", f"{where}的 manual")
    return ViewSpec(
        name=name,
        layout=layout,
        filter=filter_,
        fields=fields,
        manual=manual,
    )


def _parse_repo(item: dict, index: int) -> RepoSpec:
    where = _where("額外 repo", item, index)
    name = _text(item, "name", where)
    return RepoSpec(name, _text(item, "description", where, allow_empty=True), _flag(item, "private", where))


def _parse_file(item: dict, index: int) -> FileSpec:
    where = _where("檔案", item, index, key="path")
    repo = _text(item, "repo", where)
    path = _text(item, "path", where)
    # 兩個鍵「有寫」就算：寫成空字串的那個，留給 _text 說它不能是空的
    if ("template" in item) == ("source" in item):
        raise ConfigError(
            f"{where}：template（範本，代入後寫上去）和 source（原樣上傳的檔案）要寫其中一個，不能都寫也不能都不寫"
        )
    if "template" in item:
        return FileSpec(repo, path, template=_text(item, "template", where))
    return FileSpec(repo, path, source=_text(item, "source", where))


def _reject_duplicate_views(views: tuple[ViewSpec, ...]) -> None:
    seen: set[str] = set()
    for view in views:
        if view.name in seen:
            raise ConfigError(f"設定檔：有兩個同名的檢視「{view.name}」，檢視名稱不能重複")
        seen.add(view.name)


def _build(raw: object) -> BoardConfig:
    if not isinstance(raw, dict):
        raise ConfigError("設定檔：最外層要寫成一組「名稱：值」")
    top = "設定檔"
    org = _text(raw, "org", top)
    repo = _text(raw, "repo", top)
    project = _parse_project(_mapping(raw, "project", top))
    statuses = _parse_list(raw, "statuses", top, _parse_status, at_least_one=True)
    quarter_field = _parse_quarter_field(_mapping(raw, "quarter_field", top))
    issue_fields = _texts(raw, "issue_fields", top)
    issue_types = _texts(raw, "issue_types", top)
    labels = _parse_list(raw, "labels", top, _parse_label)
    default_labels_to_remove = _texts(raw, "default_labels_to_remove", top)
    views = _parse_list(raw, "views", top, _parse_view)
    _reject_duplicate_views(views)
    extra_repos = _parse_list(raw, "extra_repos", top, _parse_repo)
    files = _parse_list(raw, "files", top, _parse_file)
    ui_steps = _texts(raw, "ui_steps", top)
    return BoardConfig(
        org,
        repo,
        project,
        statuses,
        quarter_field,
        issue_fields,
        issue_types,
        labels,
        default_labels_to_remove,
        views,
        extra_repos,
        files,
        ui_steps,
    )


def load_config(path: Path) -> BoardConfig:
    """讀設定檔並檢查：必填的鍵、layout、狀態顏色、檢視名不重複、檢視 manual 的 show_hierarchy 要是 true 或 false、
    季度的開始日、檔案的 template（範本）和 source（原樣上傳的檔案）要寫其中一個。"""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")  # utf-8-sig：檔案開頭有 BOM 也讀得進來，沒有 BOM 照常
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"讀不到設定檔（檔案要存在，而且是 UTF-8 編碼）：{path}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"設定檔格式有誤：第 {exc.lineno} 行第 {exc.colno} 個字附近看不懂（JSON 語法錯誤）") from exc
    return _build(raw)
