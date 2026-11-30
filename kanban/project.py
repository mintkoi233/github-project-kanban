"""看板本體：讀看板現況，並確保狀態、季度、Issue field、說明都照設定檔，也檢查組織的 Issue type。

每個 ensure_ 函式先讀現況、只補缺的，不刪使用者資料。dry=True 時只讀不寫：把「會做什麼」記進報告，
訊息開頭是「（試跑）」，放在真跑時會落入的那一類（created 或 changed），一個 mutation 都不送。
寫入被 GitHub 拒絕時記成 failed、不中斷後面的步驟；只有 ensure_project 例外：沒有看板，後面的步驟都
沒法做，所以它碰到的 GitHub 錯誤（GhError）照丟，由主程式決定怎麼收尾。
看板的簡短說明與 README 可能被人在網頁上改過：內容不同時預設不蓋，只在報告提醒（見 ensure_project_meta）。
ensure_issue_types 只讀不寫：Issue type 只能在組織設定的網頁上建立，缺的記成沒做成、請人去網頁上處理。
所有值都當 GraphQL 變數（JSON）傳，不串進查詢字串。
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import BoardConfig, OptionSpec
from .gh import Gh, GhError
from .report import Report

# GitHub 自己取的名稱（不是設定檔的內容）。
STATUS_FIELD = "Status"
SINGLE_SELECT = "SINGLE_SELECT"
ITERATION = "ITERATION"

# 一次讀看板卡片的張數；卡片比這多，就沒辦法確定哪個狀態還有卡片在用（見 ProjectState.items_truncated）。
CARDS_READ = 100

# ---------------------------------------------------------------- GraphQL（值一律用變數傳）

ORG_ID_QUERY = """
query($org: String!) {
  organization(login: $org) { id }
}
"""

REPO_ID_QUERY = """
query($org: String!, $repo: String!) {
  repository(owner: $org, name: $repo) { id }
}
"""

# 找看板、讀它的欄位（單選欄位連選項的顏色與說明）、分頁、以及前 CARDS_READ 張卡片的狀態。
READ_PROJECTS_QUERY = """
query($org: String!, $statusField: String!, $cards: Int!) {
  organization(login: $org) {
    projectsV2(first: 50) {
      nodes {
        id number url title shortDescription readme
        fields(first: 50) {
          nodes {
            ... on ProjectV2FieldCommon { id name dataType }
            ... on ProjectV2SingleSelectField { options { id name color description } }
          }
        }
        views(first: 50) {
          nodes {
            id number name layout filter
            fields(first: 50) { nodes { ... on ProjectV2FieldCommon { name } } }
          }
        }
        items(first: $cards) {
          pageInfo { hasNextPage }
          nodes {
            fieldValueByName(name: $statusField) {
              ... on ProjectV2ItemFieldSingleSelectValue { name }
            }
          }
        }
      }
    }
  }
}
"""

# 組織層級的 Issue field（欄位的 id 是接到看板時要用的）。
ISSUE_FIELDS_QUERY = """
query($org: String!) {
  organization(login: $org) {
    issueFields(first: 50) {
      nodes {
        ... on IssueFieldText { id name }
        ... on IssueFieldSingleSelect { id name }
        ... on IssueFieldDate { id name }
        ... on IssueFieldNumber { id name }
        ... on IssueFieldMultiSelect { id name }
      }
    }
  }
}
"""

# 組織層級的 Issue type（名稱，以及有沒有啟用）。
ISSUE_TYPES_QUERY = """
query($org: String!) {
  organization(login: $org) { issueTypes(first: 50) { nodes { name isEnabled } } }
}
"""

CREATE_PROJECT_MUTATION = """
mutation($input: CreateProjectV2Input!) {
  createProjectV2(input: $input) { projectV2 { id } }
}
"""

UPDATE_FIELD_MUTATION = """
mutation($input: UpdateProjectV2FieldInput!) {
  updateProjectV2Field(input: $input) { projectV2Field { ... on ProjectV2FieldCommon { id } } }
}
"""

CREATE_FIELD_MUTATION = """
mutation($input: CreateProjectV2FieldInput!) {
  createProjectV2Field(input: $input) { projectV2Field { ... on ProjectV2FieldCommon { id name } } }
}
"""

# 這支 mutation 只有兩個 id：拆成兩個變數，不另外宣告 input 的型別名稱。
CREATE_ISSUE_FIELD_MUTATION = """
mutation($projectId: ID!, $issueFieldId: ID!) {
  createProjectV2IssueField(input: {projectId: $projectId, issueFieldId: $issueFieldId}) { clientMutationId }
}
"""

UPDATE_PROJECT_MUTATION = """
mutation($input: UpdateProjectV2Input!) {
  updateProjectV2(input: $input) { projectV2 { id } }
}
"""

# ---------------------------------------------------------------- 讀到的看板現況


@dataclass(frozen=True)
class FieldState:
    """看板上的一個欄位；單選欄位的 options 是 (id, 名稱, 顏色, 說明)，其他欄位是空的。"""

    id: str
    name: str
    data_type: str
    options: tuple[tuple[str, str, str, str], ...] = ()


@dataclass(frozen=True)
class ViewState:
    """看板上的一個分頁（檢視）。layout 照 GitHub 回的值（BOARD_LAYOUT 等）；沒有篩選時 filter 是 None；
    field_names 是分頁上顯示的欄位名，照 GitHub 的順序。"""

    id: str
    number: int
    name: str
    layout: str
    filter: str | None
    field_names: tuple[str, ...]


@dataclass(frozen=True)
class ProjectState:
    """讀到的看板現況。short_description 與 readme 在 GitHub 回 null 時是空字串。

    status_counts 是「狀態名稱 → 卡片張數」，只算有狀態的卡片，最多讀前 CARDS_READ 張；
    看板上的卡片比這多時 items_truncated 是 True，張數就不完整。
    """

    id: str
    number: int
    url: str
    title: str
    short_description: str
    readme: str
    fields: dict[str, FieldState]
    views: tuple[ViewState, ...]
    status_counts: dict[str, int]
    items_truncated: bool = False


def _nodes(connection: dict | None) -> list[dict]:
    """GraphQL 連線（{"nodes": [...]}）裡有內容的節點；連線是 null、節點是 null 或空的都略過。"""
    return [node for node in ((connection or {}).get("nodes") or []) if node]


def _field_state(node: dict) -> FieldState:
    options = tuple(
        (option["id"], option["name"], option.get("color") or "", option.get("description") or "")
        for option in node.get("options") or []
    )
    return FieldState(node["id"], node["name"], node.get("dataType") or "", options)


def _view_state(node: dict) -> ViewState:
    return ViewState(
        id=node["id"],
        number=node["number"],
        name=node["name"],
        layout=node["layout"],
        filter=node.get("filter"),
        field_names=tuple(field["name"] for field in _nodes(node.get("fields"))),
    )


def _count_statuses(items: dict | None) -> tuple[dict[str, int], bool]:
    """數每個狀態有幾張卡片（沒有狀態的卡片略過），並回報卡片是不是比讀到的多。"""
    counts: dict[str, int] = {}
    for item in (items or {}).get("nodes") or []:
        name = ((item or {}).get("fieldValueByName") or {}).get("name")
        if name:
            counts[name] = counts.get(name, 0) + 1
    truncated = bool(((items or {}).get("pageInfo") or {}).get("hasNextPage"))
    return counts, truncated


def _project_state(node: dict) -> ProjectState:
    counts, truncated = _count_statuses(node.get("items"))
    fields = [_field_state(field) for field in _nodes(node.get("fields"))]
    return ProjectState(
        id=node["id"],
        number=node["number"],
        url=node["url"],
        title=node["title"],
        short_description=node.get("shortDescription") or "",
        readme=node.get("readme") or "",
        fields={field.name: field for field in fields},
        views=tuple(_view_state(view) for view in _nodes(node.get("views"))),
        status_counts=counts,
        items_truncated=truncated,
    )


def _organization(data: dict, org: str) -> dict:
    organization = data.get("organization")
    if not organization:
        raise GhError(f"找不到組織「{org}」，或這個 gh 登入沒有權限看它")
    return organization


def org_id(gh: Gh, org: str) -> str:
    """組織的 node id（建立看板時要填擁有者）。"""
    return _organization(gh.graphql(ORG_ID_QUERY, {"org": org}), org)["id"]


def repo_id(gh: Gh, org: str, repo: str) -> str:
    """repo 的 node id（建立看板時要把看板連到這個 repo）。"""
    node = gh.graphql(REPO_ID_QUERY, {"org": org, "repo": repo}).get("repository")
    if not node:
        raise GhError(f"找不到 repo「{org}/{repo}」，或這個 gh 登入沒有權限看它")
    return node["id"]


def same_text(first: str, second: str) -> bool:
    """兩段文字算不算一樣：換行字元（CRLF 或 LF）與結尾的空白、空行的差別不算，其餘要一字不差。

    GitHub 或編輯器存檔時可能換掉換行字元、補上或去掉最後的換行；那不是內容被改過，不能因此提醒，更不能因此去蓋。
    """

    def plain(text: str) -> str:
        return text.replace("\r\n", "\n").replace("\r", "\n").rstrip()

    return plain(first) == plain(second)


def read_project(gh: Gh, org: str, title: str) -> ProjectState | None:
    """在組織前 50 個看板裡照標題找；找不到回 None，同名有好幾個時取 number 最小的那個。

    欄位、分頁各讀前 50 個；status_counts 數前 CARDS_READ 張卡片的狀態。
    """
    data = gh.graphql(READ_PROJECTS_QUERY, {"org": org, "statusField": STATUS_FIELD, "cards": CARDS_READ})
    matches = [node for node in _nodes(_organization(data, org).get("projectsV2")) if node.get("title") == title]
    if not matches:
        return None
    return _project_state(min(matches, key=lambda node: node["number"]))


# ---------------------------------------------------------------- 確保：看板、狀態、季度、Issue field、說明


def _write(gh: Gh, report: Report, dry: bool, kind: str, query: str, variables: dict, what: str) -> None:
    """送出一次寫入，what 是這一步做的事（例：「更新狀態選項」）。

    試跑只記下「會做什麼」；GitHub 拒絕時記成沒做成，不中斷後面的步驟。
    """
    if dry:
        report.add(kind, f"（試跑）會{what}")
        return
    try:
        gh.graphql(query, variables)
    except GhError as exc:
        report.add("failed", f"{what}沒做成：{exc}")
        return
    report.add(kind, f"已{what}")


def ensure_project(gh: Gh, cfg: BoardConfig, report: Report, dry: bool) -> ProjectState | None:
    """看板已經有就讀回來；沒有就建立、再讀一次。

    只有「試跑而且看板還不存在」時回 None。GitHub 拒絕建立、或建立後讀不到它時丟 GhError。
    """
    title = cfg.project.title
    state = read_project(gh, cfg.org, title)
    if state is not None:
        report.add("kept", f"看板「{title}」本來就有（#{state.number}）")
        return state
    if dry:
        report.add("created", f"（試跑）會建立看板「{title}」")
        return None
    owner = org_id(gh, cfg.org)
    repository = repo_id(gh, cfg.org, cfg.repo)
    gh.graphql(CREATE_PROJECT_MUTATION, {"input": {"ownerId": owner, "title": title, "repositoryId": repository}})
    state = read_project(gh, cfg.org, title)
    if state is None:
        raise GhError(f"已經送出建立看板「{title}」，但重新讀不到它；請稍等一下再重跑一次")
    report.add("created", f"已建立看板「{title}」（#{state.number}）")
    return state


def _status_matches(field: FieldState, wanted: tuple[OptionSpec, ...]) -> bool:
    """看板上的選項跟設定檔的名稱、顏色、說明、順序全部一樣。"""
    current = [(name, color, description) for _id, name, color, description in field.options]
    return current == [(spec.name, spec.color, spec.description) for spec in wanted]


def _status_options(field: FieldState, wanted: tuple[OptionSpec, ...]) -> list[dict]:
    """要送出的選項（照設定檔順序）：同名的舊選項帶原本的 id（卡片上已選的狀態不會掉），新名字不帶 id。"""
    ids: dict[str, str] = {}
    for option_id, name, _color, _description in field.options:
        ids.setdefault(name, option_id)
    options = []
    for spec in wanted:
        option = {"name": spec.name, "color": spec.color, "description": spec.description}
        if spec.name in ids:
            option["id"] = ids[spec.name]
        options.append(option)
    return options


def _status_blocker(state: ProjectState, field: FieldState, wanted: tuple[OptionSpec, ...]) -> str | None:
    """要被拿掉的舊選項上還有卡片（或沒辦法確定有沒有）時，回一句不能動的原因；可以動就回 None。"""
    keep = {spec.name for spec in wanted}
    removed = [name for _id, name, _color, _description in field.options if name not in keep]
    in_use = [f"「{name}」有 {state.status_counts[name]} 張卡片" for name in removed if state.status_counts.get(name, 0) > 0]
    if in_use:
        return (
            f"狀態選項{'、'.join(in_use)}還在用，拿掉會讓這些卡片失去狀態，所以沒有更新狀態選項；"
            "請先把這些卡片改成別的狀態，再重跑一次"
        )
    if removed and state.items_truncated:
        return (
            f"看板上的卡片超過 {CARDS_READ} 張，沒辦法確認要拿掉的狀態選項（{'、'.join(removed)}）有沒有卡片在用，"
            "所以沒有更新狀態選項；請手動確認後再處理"
        )
    return None


def ensure_status(gh: Gh, cfg: BoardConfig, state: ProjectState, report: Report, dry: bool) -> None:
    """Status 的選項照設定檔：名稱、顏色、說明、順序都一樣就不動。

    要被拿掉的舊選項上還有卡片時不送（卡片會失去狀態），記成沒做成。
    """
    field = state.fields.get(STATUS_FIELD)
    if field is None or field.data_type != SINGLE_SELECT:
        report.add("failed", f"看板上找不到單選欄位 {STATUS_FIELD}，沒辦法設定狀態選項")
        return
    wanted = cfg.statuses
    names = "、".join(spec.name for spec in wanted)
    if _status_matches(field, wanted):
        report.add("kept", f"狀態選項本來就是設定檔的 {len(wanted)} 個（{names}）")
        return
    blocker = _status_blocker(state, field, wanted)
    if blocker:
        report.add("failed", blocker)
        return
    variables = {"input": {"fieldId": field.id, "singleSelectOptions": _status_options(field, wanted)}}
    _write(gh, report, dry, "changed", UPDATE_FIELD_MUTATION, variables, f"更新狀態選項（{names}）")


def ensure_quarters(gh: Gh, cfg: BoardConfig, state: ProjectState, report: Report, dry: bool) -> None:
    """看板上還沒有季度欄位就建（疊代欄位，季度照設定檔）；已經有就不動。"""
    spec = cfg.quarter_field
    if spec.name in state.fields:
        report.add("kept", f"季度欄位「{spec.name}」本來就在看板上，沒有更動")
        return
    first = spec.quarters[0]
    iterations = [
        {"startDate": quarter.start, "duration": quarter.days, "title": quarter.title} for quarter in spec.quarters
    ]
    variables = {
        "input": {
            "projectId": state.id,
            "dataType": ITERATION,
            "name": spec.name,
            "iterationConfiguration": {"startDate": first.start, "duration": first.days, "iterations": iterations},
        }
    }
    titles = "、".join(quarter.title for quarter in spec.quarters)
    _write(gh, report, dry, "created", CREATE_FIELD_MUTATION, variables, f"新增季度欄位「{spec.name}」（{titles}）")


def _org_issue_fields(gh: Gh, org: str) -> dict[str, str]:
    """組織的 Issue field：名稱 → id。"""
    nodes = _nodes(_organization(gh.graphql(ISSUE_FIELDS_QUERY, {"org": org}), org).get("issueFields"))
    fields: dict[str, str] = {}
    for node in nodes:
        fields.setdefault(node["name"], node["id"])
    return fields


def ensure_issue_fields(gh: Gh, cfg: BoardConfig, state: ProjectState, report: Report, dry: bool) -> None:
    """設定檔列的 Issue field，看板上還沒有同名欄位的就接上去；組織裡沒有的記成沒做成。"""
    present = [name for name in cfg.issue_fields if name in state.fields]
    absent = [name for name in cfg.issue_fields if name not in state.fields]
    if present:
        report.add("kept", f"Issue field 本來就在看板上：{'、'.join(present)}")
    if not absent:
        return
    try:
        org_fields = _org_issue_fields(gh, cfg.org)
    except GhError as exc:
        report.add("failed", f"讀不到組織的 Issue field，沒辦法把{'、'.join(absent)}接到看板：{exc}")
        return
    for name in absent:
        if name in org_fields:
            variables = {"projectId": state.id, "issueFieldId": org_fields[name]}
            _write(gh, report, dry, "created", CREATE_ISSUE_FIELD_MUTATION, variables, f"把 Issue field「{name}」接到看板")
    missing = [name for name in absent if name not in org_fields]
    if missing:
        report.add("failed", f"組織還沒有 Issue field：{'、'.join(missing)}，請先到組織設定 → Planning → Issue fields 建立")


def ensure_issue_types(gh: Gh, cfg: BoardConfig, report: Report) -> None:
    """設定檔列的 Issue type，組織裡都要有、而且是啟用的。只讀不寫：Issue type 要在組織設定的網頁上建立或啟用。

    都好了記一條「本來就有」；缺的或沒啟用的記成沒做成，指出是哪幾個、到哪裡處理。
    讀不到組織的 Issue type 也記成沒做成，不中斷後面的步驟（試跑也照樣檢查，因為它只是讀取）。
    """
    names = "、".join(cfg.issue_types)
    try:
        nodes = _nodes(_organization(gh.graphql(ISSUE_TYPES_QUERY, {"org": cfg.org}), cfg.org).get("issueTypes"))
    except GhError as exc:
        report.add("failed", f"讀不到組織的 Issue type，沒辦法確認{names}有沒有啟用：{exc}")
        return
    enabled: dict[str, bool] = {}
    for node in nodes:
        if node.get("name"):
            enabled[node["name"]] = enabled.get(node["name"], False) or bool(node.get("isEnabled"))
    missing = [name for name in cfg.issue_types if name not in enabled]
    disabled = [name for name in cfg.issue_types if name in enabled and not enabled[name]]
    problems = []
    if missing:
        problems.append(f"組織還沒有 Issue type：{'、'.join(missing)}")
    if disabled:
        problems.append(f"組織的 Issue type 還沒啟用：{'、'.join(disabled)}")
    if problems:
        report.add("failed", f"{'；'.join(problems)}，請先到組織設定 → Planning → Issue types 建立或啟用")
        return
    report.add("kept", f"組織的 Issue type 都已經啟用：{names}")


def ensure_project_meta(
    gh: Gh,
    state: ProjectState,
    short_description: str,
    readme: str,
    report: Report,
    dry: bool,
    update_existing: bool = False,
) -> None:
    """看板的簡短說明與 README，兩項各自處理：
    現況是空的就設；內容一樣就留著；內容不一樣預設不動（可能是大家在網頁上改過的），報告裡提醒怎麼蓋，
    update_existing 才蓋成設定檔與範本的內容。要設的項目合成一次 updateProjectV2 送出，只帶這幾項，沒有要設的就不送。
    比內容時忽略換行字元與結尾空白的差別（見 same_text），送出去的仍是原樣的文字。
    """
    items = (
        ("shortDescription", "簡短說明", "看板的簡短說明跟設定檔", "設定檔", state.short_description, short_description),
        ("readme", "README", "看板的 README 跟範本", "範本", state.readme, readme),
    )
    to_set: dict[str, str] = {}
    labels: list[str] = []
    kept: list[str] = []
    for key, label, subject, source, current, wanted in items:
        if same_text(current, wanted):
            kept.append(label)
        elif update_existing or not current.strip():
            to_set[key] = wanted
            labels.append(label)
        else:
            report.add("manual", f"{subject}不同，沒有覆蓋；要用{source}蓋過去，請加 --update-files 再跑一次")
    if kept:
        report.add("kept", f"看板說明本來就是最新的：{'、'.join(kept)}")
    if to_set:
        variables = {"input": {"projectId": state.id, **to_set}}
        _write(gh, report, dry, "changed", UPDATE_PROJECT_MUTATION, variables, f"更新看板說明（{'、'.join(labels)}）")
