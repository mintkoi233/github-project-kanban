"""看板的分頁（檢視）：照設定檔把分頁建好，並整理出只能在網頁上設的步驟。

ensure_views 先看看板現況、只補缺的：
- 看板上已經有的分頁（照名稱比對）預設完全不動，因為人在網頁上設過的分組、排序不能被重跑蓋掉。
  跟設定檔不同的地方只寫進報告的「要在網頁上做的步驟」；明確給 update_existing=True 才會改回設定檔的樣子，
  而且只送有差的那一部分。分頁的欄位只比「有哪些」、不比順序（GitHub 讀回來是它自己的順序）；設定檔 manual 的
  add_fields 是人在網頁上自己加的欄位，不比。更新欄位時，add_fields 裡看板上有 id 的（例：Milestone）分頁上有顯示就留著；
  看板上沒有 id 的（例：Type，GitHub 的 API 讀不到它）送不出去、留不住，報告會提醒人到網頁上確認它還在，不在就再加一次。
- 缺的分頁：GitHub 一開始給的「View 1」還在、設定檔又沒有用這個名字，就把它改成第一個缺的分頁（不留空分頁），
  其餘新建。GitHub 建立分頁時不收篩選，所以建好之後再補一次。
dry=True 時只讀不寫：把「會做什麼」記進報告，訊息開頭是「（試跑）」，放在真跑時會落入的那一類，一個 mutation
都不送。寫入被 GitHub 拒絕時記成 failed、不中斷後面的分頁。所有值都當 GraphQL 變數（JSON）傳，不串進查詢字串。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

from .config import BoardConfig, ViewSpec
from .gh import Gh, GhError
from .project import FieldState, ProjectState, ViewState
from .report import Report

# GitHub 自己取的名稱與值（不是設定檔的內容）。
DEFAULT_VIEW_NAME = "View 1"  # 新看板一開始就有的那個分頁
LAYOUT_ENUM = {"BOARD": "BOARD_LAYOUT", "TABLE": "TABLE_LAYOUT", "ROADMAP": "ROADMAP_LAYOUT"}

# 網頁步驟清單的第一行與最後一步（最後一步的寫法是固定的）。
WEB_ONLY_NOTE = "以下只能在網頁上設定，程式檢查不到；已經做過的不用再做。"
SAVE_STEP = "每個分頁設好後按「Save changes」存成大家的預設。"

# ---------------------------------------------------------------- GraphQL（值一律用變數傳）

CREATE_VIEW_MUTATION = """
mutation($input: CreateProjectV2ViewInput!) {
  createProjectV2View(input: $input) { projectV2View { id number name } }
}
"""

UPDATE_VIEW_MUTATION = """
mutation($input: UpdateProjectV2ViewInput!) {
  updateProjectV2View(input: $input) { projectV2View { id } }
}
"""

# ---------------------------------------------------------------- 寫入：試跑與失敗的處理跟 project.py 的 _write 一樣


def _send(gh: Gh, report: Report, query: str, variables: dict, what: str) -> dict | None:
    """送出一次寫入，what 是這一步做的事（例：「建立分頁「X」」）。

    成功回 GitHub 回的 data；GitHub 拒絕時記成沒做成並回 None，不中斷後面的步驟。
    """
    try:
        return gh.graphql(query, variables)
    except GhError as exc:
        report.add("failed", f"{what}沒做成：{exc}")
        return None


def _write(gh: Gh, report: Report, dry: bool, kind: str, query: str, variables: dict, what: str) -> dict | None:
    """跟 project.py 的 _write 一樣：試跑只記「會做什麼」、不送；成功記成 kind，被拒絕記成沒做成。

    差別只在這裡把 GitHub 的回應傳回去（新建分頁之後要用它的 id）；試跑與被拒絕時回 None。
    """
    if dry:
        report.add(kind, f"（試跑）會{what}")
        return None
    data = _send(gh, report, query, variables, what)
    if data is not None:
        report.add(kind, f"已{what}")
    return data


# ---------------------------------------------------------------- 單一分頁怎麼處理


def _configuration(fields: list[FieldState]) -> dict:
    """要送給 GitHub 的欄位設定；沒有欄位可設就什麼都不帶，免得把分頁原本顯示的欄位清空。

    甘特圖分頁也靠這一條：設定檔不讓它列欄位（見 config.py），GitHub 不收甘特圖的 visibleFieldIds。
    """
    return {"configuration": {"visibleFieldIds": [field.id for field in fields]}} if fields else {}


class _Difference(NamedTuple):
    """看板上的分頁跟設定檔不同的一個地方。"""

    label: str  # 版型、篩選、欄位
    web: str  # 網頁上現在的樣子
    wanted: str  # 設定檔要的樣子
    fix: dict  # 要改回設定檔的樣子時，updateProjectV2View 的 input 要加上的內容


def _differences(
    view: ViewState, spec: ViewSpec, fields: list[FieldState], board_fields: Mapping[str, FieldState]
) -> list[_Difference]:
    """看板上的分頁跟設定檔差在哪：版型、篩選、欄位。

    沒有篩選（None）與空的篩選算一樣。欄位只比看板上找得到的那些（fields）：找不到的欄位分頁本來就顯示不出來，
    另外提醒人去加，不算分頁跟設定不同；設定檔沒有要比的欄位（例：甘特圖）就不比。

    欄位比的是「有哪些」，不比順序：GitHub 讀回來的是它自己的順序（內建欄位在前，自訂欄位照建立先後），
    跟送出去的順序無關。manual 的 add_fields 是人在網頁上自己加的欄位（例：Type）：兩邊都不比，不當成分頁跟設定不同列進報告。
    要改回設定檔的欄位時，add_fields 裡分頁上已經有、而且看板的欄位清單（board_fields，看板的所有欄位）裡找得到的，
    有 id 可以送，一起送出去、留得住；分頁上沒有的不替人加。看板的欄位清單裡沒有的（例：Type，GitHub 的 API 讀不到它）
    沒有 id，送不出去、留不住，這裡不處理，由 _ensure_existing 在報告裡提醒人到網頁上確認它還在，不在就再加一次。
    """
    layout = LAYOUT_ENUM[spec.layout]
    differences = []
    if view.layout != layout:
        differences.append(_Difference("版型", view.layout.removesuffix("_LAYOUT"), spec.layout, {"layout": layout}))
    if (view.filter or "") != spec.filter:
        web, wanted = view.filter or "（沒有篩選）", spec.filter or "（沒有篩選）"
        differences.append(_Difference("篩選", web, wanted, {"filter": spec.filter}))
    by_hand = _hand_added(spec)
    shown = [name for name in view.field_names if name not in by_hand]
    names = [field.name for field in fields if field.name not in by_hand]
    if names and set(shown) != set(names):
        listed = {field.name for field in fields}
        keep = [
            board_fields[name]
            for name in by_hand
            if name in view.field_names and name in board_fields and name not in listed
        ]
        differences.append(
            _Difference("欄位", "、".join(shown) or "（沒有欄位）", "、".join(names), _configuration([*fields, *keep]))
        )
    return differences


def _after(value: str) -> str:
    """接在中文詞後面的值：全形括號開頭的說明（例：（沒有篩選））直接接上去，括號自己就有留白；
    其他（篩選語法、欄位名）前面留一個空白，跟中文隔開。"""
    return value if value.startswith("（") else f" {value}"


def _ensure_existing(
    gh: Gh,
    found: list[ViewState],
    spec: ViewSpec,
    fields: list[FieldState],
    board_fields: Mapping[str, FieldState],
    report: Report,
    dry: bool,
    update_existing: bool,
) -> bool:
    """看板上已經有這個分頁（found 是同名的所有分頁，編號小的在前）；回傳它是不是本來就跟設定檔一樣。

    更新欄位時，手加的欄位裡看板上沒有 id、程式留不住的（例：Type），另外記一行請人到網頁上確認它還在。
    """
    view = found[0]  # 同名有好幾個時，只認編號最小的那個，其他的完全不動
    if len(found) > 1:
        numbers = "、".join(str(other.number) for other in found)
        report.add(
            "manual",
            f"看板上有 {len(found)} 個同名分頁：{spec.name}（編號 {numbers}），"
            f"程式只照編號最小的 {view.number} 號處理，沒有動其他的；請在網頁上確認要不要刪掉重複的",
        )
    differences = _differences(view, spec, fields, board_fields)
    if not differences:
        return True
    if not update_existing:
        for item in differences:
            head = f"分頁「{spec.name}」的{item.label}跟設定不同"
            report.add("manual", f"{head}：網頁上是{_after(item.web)}，設定是{_after(item.wanted)}")
        return False
    fix = {"viewId": view.id}
    for item in differences:
        fix.update(item.fix)
    what = f"更新分頁「{spec.name}」的{'、'.join(item.label for item in differences)}"
    data = _write(gh, report, dry, "changed", UPDATE_VIEW_MUTATION, {"input": fix}, what)
    # 改了欄位，而人手加的欄位裡有看板上沒有 id 的（例：Type，GitHub 的 API 讀不到）：它們送不出去，多半被拿掉了，
    # 請人到網頁上確認。試跑也提醒（欄位還沒更新，所以說「會更新」、更新之後再確認）；
    # 寫入被拒絕時欄位沒有動，「沒做成」那一行就夠了。
    no_id = [name for name in _hand_added(spec) if name not in board_fields]
    if "configuration" in fix and no_id and (dry or data is not None):
        updated = "會照設定檔更新" if dry else "已照設定檔更新"
        check = "更新後請到網頁上確認它還在" if dry else "請到網頁上確認它還在"
        report.add(
            "manual",
            f"分頁「{spec.name}」的欄位{updated}；程式讀不到手動加的欄位 {'、'.join(no_id)}，{check}，不在就再加一次",
        )
    return False


def _rename_default(
    gh: Gh, default_view: ViewState, spec: ViewSpec, fields: list[FieldState], report: Report, dry: bool
) -> None:
    """把 GitHub 給的預設分頁改成設定檔的分頁：改名、版型、篩選、欄位一次送。"""
    variables = {
        "input": {
            "viewId": default_view.id,
            "name": spec.name,
            "layout": LAYOUT_ENUM[spec.layout],
            "filter": spec.filter,
            **_configuration(fields),
        }
    }
    what = f"把預設分頁「{default_view.name}」改成「{spec.name}」"
    _write(gh, report, dry, "changed", UPDATE_VIEW_MUTATION, variables, what)


def _create(
    gh: Gh, state: ProjectState, spec: ViewSpec, fields: list[FieldState], report: Report, dry: bool
) -> None:
    """新建一個分頁；GitHub 建立時不收篩選，建好之後用新分頁的 id 再補一次。"""
    variables = {
        "input": {
            "projectId": state.id,
            "name": spec.name,
            "layout": LAYOUT_ENUM[spec.layout],
            **_configuration(fields),
        }
    }
    data = _write(gh, report, dry, "created", CREATE_VIEW_MUTATION, variables, f"建立分頁「{spec.name}」")
    if data is None or not spec.filter:  # 試跑、被 GitHub 拒絕，或設定檔沒有篩選：沒有後續
        return
    view = (data.get("createProjectV2View") or {}).get("projectV2View") or {}
    if not view.get("id"):
        report.add("failed", f"分頁「{spec.name}」建好了，但 GitHub 的回應裡找不到它，沒辦法補上篩選")
        return
    variables = {"input": {"viewId": view["id"], "filter": spec.filter}}
    _send(gh, report, UPDATE_VIEW_MUTATION, variables, f"設定分頁「{spec.name}」的篩選")


# ---------------------------------------------------------------- 確保：設定檔的每個分頁


def ensure_views(
    gh: Gh, cfg: BoardConfig, state: ProjectState, report: Report, dry: bool, update_existing: bool = False
) -> None:
    """設定檔的每個分頁，照名稱跟看板上的分頁比對後各自處理（見模組說明）。

    欄位名稱轉成欄位 id 只看 state.fields，所以 state 要是欄位（季度、Issue field）都建好之後讀的現況。
    設定檔的欄位在看板上找不到時，不放進分頁，改在報告裡請人到網頁上加。
    """
    on_board: dict[str, list[ViewState]] = {}
    for view in sorted(state.views, key=lambda view: view.number):
        on_board.setdefault(view.name, []).append(view)

    # 還能拿去當缺的分頁的預設分頁；設定檔自己用了這個名字的話，看板上的 View 1 就是設定檔的分頁，不能拿。
    default_view = None
    if DEFAULT_VIEW_NAME in on_board and all(spec.name != DEFAULT_VIEW_NAME for spec in cfg.views):
        default_view = on_board[DEFAULT_VIEW_NAME][0]

    kept = []
    for spec in cfg.views:
        fields = [state.fields[name] for name in spec.fields if name in state.fields]
        unknown = [name for name in spec.fields if name not in state.fields]
        if spec.name in on_board:
            if _ensure_existing(gh, on_board[spec.name], spec, fields, state.fields, report, dry, update_existing):
                kept.append(spec.name)
        elif default_view is not None:
            _rename_default(gh, default_view, spec, fields, report, dry)
            default_view = None  # 改名被拒絕也算用掉：原因在報告裡，重跑時它還是 View 1，會再補給第一個缺的分頁
        else:
            _create(gh, state, spec, fields, report, dry)
        if unknown:
            report.add("manual", f"分頁「{spec.name}」：在網頁上把欄位 {'、'.join(unknown)} 加進來")
    if kept:
        report.add("kept", f"分頁本來就跟設定檔一樣：{'、'.join(kept)}")


# ---------------------------------------------------------------- 只能在網頁上設的步驟


def _names(value: object) -> list[str]:
    """設定檔 manual 的值可以是一個名稱或一串名稱，統一成名稱清單。"""
    return [str(item) for item in value] if isinstance(value, (list, tuple)) else [str(value)]


def _listed(value: object) -> str:
    """把名稱清單用「、」接起來：值是一個名稱就是它自己，是一串名稱就全部寫出來（不印成 Python 的 ['…', '…']）。"""
    return "、".join(_names(value))


def _hand_added(spec: ViewSpec) -> list[str]:
    """設定檔 manual 的 add_fields：要人在網頁上自己加進分頁的欄位名稱（例：Type）；沒設就是空的。

    程式不替人管這些欄位：比對分頁的欄位時兩邊都略過；更新欄位時，看板上有 id 的會留著，
    沒有 id 的（例：Type）留不住，報告會提醒人去確認（見 _differences、_ensure_existing）。
    """
    value = spec.manual.get("add_fields")
    return _names(value) if value else []


# 設定檔 manual 的每個鍵寫成哪一句（值是設定檔給的名稱，可以是一個或一串；show_hierarchy 的值是 true 或 false）；
# 不認得的鍵不寫。markers 是甘特圖 Markers 選單要勾的項目（例：Milestones，讓里程碑在時間軸上畫成直線）。
_MANUAL_PHRASES = {
    "column_by": lambda value: f"欄位依 {_listed(value)}",
    "group_by": lambda value: f"橫列分組依 {_listed(value)}",
    "slice_by": lambda value: f"左側切片依 {_listed(value)}",
    "dates": lambda value: f"甘特圖日期：{' → '.join(_names(value))}",
    "zoom": lambda value: f"刻度：{_listed(value)}",
    "markers": lambda value: f"標記：{_listed(value)}",
    "sort_by": lambda value: f"排序依 {_listed(value)}",
    "show_hierarchy": lambda value: "打開 Show hierarchy" if value else "關掉 Show hierarchy",
    "add_fields": lambda value: f"另外加欄位 {_listed(value)}",
}

# 值是 true 或 false 的項目：false 也是一步（GitHub 新建的表格分頁預設打開 Show hierarchy，設定檔寫 false 就是請人去關掉），
# 所以兩種值都寫；其他項目的空值（空字串、空清單）是沒設，不寫。
_ON_OFF_ITEMS = ("show_hierarchy",)


def _is_set(key: str, value: object) -> bool:
    """manual 的這一項要不要寫成一句：true 或 false 的項目只看是不是 true、false，其他項目看有沒有值。"""
    return isinstance(value, bool) if key in _ON_OFF_ITEMS else bool(value)


def manual_steps(cfg: BoardConfig, project_url: str) -> list[str]:
    """只能在網頁上做的步驟：先一行說明（程式檢查不到、做過的不用再做），接著是設定檔的 ui_steps，
    再來每個分頁一行，最後提醒存成預設。

    分頁那一行照 manual 的鍵在設定檔裡的順序寫；沒設（空的）與不認得的項目不寫，
    整個分頁沒有可寫的項目就不出現那一行。例外是 show_hierarchy（true 或 false）：true 寫成「打開 Show hierarchy」，
    false 寫成「關掉 Show hierarchy」（GitHub 新建的表格分頁預設是打開的，false 是請人去關掉）；這個鍵沒寫的分頁兩句都不出現。
    project_url 是看板網址：現有的每一行都用不到它，參數先收著。
    """
    steps = [WEB_ONLY_NOTE, *cfg.ui_steps]
    for spec in cfg.views:
        parts = [
            _MANUAL_PHRASES[key](value)
            for key, value in spec.manual.items()
            if key in _MANUAL_PHRASES and _is_set(key, value)
        ]
        if parts:
            steps.append(f"分頁「{spec.name}」：{'、'.join(parts)}")
    steps.append(SAVE_STEP)
    return steps
