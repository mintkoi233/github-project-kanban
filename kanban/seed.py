"""範例資料放上 GitHub：把 demo-data.json 的範例工作項目建到看板上（seed），或整批移出看板並關閉（clear）。

read_seed_context 先一次把要用的東西讀好，變成不可變的 SeedContext：誰在登入、repo 與它的標籤、帶範例標籤的工作項目
（開著與已經關閉的都算）、組織的 Issue type 與 Issue field、看板的 Status 選項與季度。seed 與 clear 之後只看
SeedContext 與 DemoData，不再讀 GitHub（只有等 Status 的時候會輪詢剛建的那個項目）。所有值都當 GraphQL 變數傳。

seed 的每個工作項目（上層在前，接著是它的子任務）：
- 標題（子任務再加上它的上層）跟 GitHub 上已經有的範例一樣就留著不動，所以重跑只會補缺的，不會重複。
- 沒有才建：先把用得到的名稱全部換成 id，缺什麼就整個不建（記成沒做成、點名缺什麼，一個字都沒寫），其他項目照做。
- 建好之後依序：確認在看板上、等看板的「Item added to project」流程填好 Status 再改成想要的狀態（先改會被它蓋掉；
  等不到也照樣改，記一行請人到看板上確認）、填季度（填不了就說是哪一種原因）、已完成的關閉、有進度留言的留言。
- 任何一步被 GitHub 拒絕，那個項目記成沒做完、後面的步驟跳過（它的子任務也不建），不中斷後面的項目。
  已經建出來的那張下次重跑會被當成「本來就有」，不會補完它沒做完的步驟；它的子任務重跑時會補建。
dry=True 時只用 SeedContext 判斷、不碰 GitHub：把「會做什麼」記進報告，訊息開頭是「（試跑）」，放在真跑時會落入的那一類。

clear 只動「認得的範例」：標題對得上範例資料，而且上下層也對得上（認人的規則跟 seed 一樣，見 _split_demo_issues）；
帶範例標籤但不是範例資料的工作項目（例如同事自己貼了標籤）一律不動，只在報告裡點名。
認得的範例：還開著就關閉（NOT_PLANNED）、還在看板上就移出看板，不刪任何工作項目、標籤或欄位；先關閉、再移出看板。
看板的「Auto-add to project」流程（篩選是 is:issue，沒有 is:open）可能在關閉之後的幾秒把剛移出的又加回來，
所以全部做完要等幾秒、再讀一次這些範例還在不在看板上，加回來的再移出（只移出、不再關閉），最多 REMOVE_ROUNDS 輪；
還是移不乾淨的，一張記一行請人到看板上手動移除。已經移出、已經關閉的不再動，所以可以重複清。
清掉的範例仍然帶著範例標籤，之後再 seed 會把它們當成「本來就有」，不會重建；要重新放一份，得先到 GitHub 上把它們刪掉。
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from .config import BoardConfig
from .demo import DemoData, DemoItem
from .gh import Gh, GhError
from .project import STATUS_FIELD, ProjectState
from .report import Report

# 一次讀 repo 的標籤與帶範例標籤的工作項目的張數；工作項目比這多，就沒辦法確定哪些已經建過（會重複建），所以直接停下來。
LABELS_READ = 100
ISSUES_READ = 100

# 等看板的「Item added to project」流程填好 Status：每隔幾秒問一次。
POLL_SECONDS = 2

# clear 做完之後確認範例有沒有被加回看板：看板的「Auto-add to project」流程不是馬上跑，每一輪先等幾秒再讀；
# 加回來的最多再移出 REMOVE_ROUNDS 輪，之後還在看板上的就請人手動移除。
RECHECK_SECONDS = 5
REMOVE_ROUNDS = 3

# 項目沒建成功時，它的子任務看到的原因。
NOT_CREATED = "沒建立"
NOT_FINISHED = "沒做完"  # 工作項目建出來了，但後面的步驟被 GitHub 拒絕

# 試跑時還不存在的標籤與工作項目的 id 佔位字：只拿來比對、不會送出去。
DRY_RUN_ID = "（試跑，還沒建立）"

NOT_DELETED = "範例工作項目只移出看板並關閉，沒有刪除；要永久刪除，請到 GitHub 上逐張刪除（刪了救不回來）"

# 單選欄位送選項的 id，日期與文字欄位直接送值；欄位的鍵同時是 DemoItem 的屬性名稱與 DemoData.field_names 的鍵。
SELECT, DATE, TEXT = "singleSelectOptionId", "dateValue", "textValue"
ISSUE_FIELDS = (
    ("group", SELECT),
    ("priority", SELECT),
    ("effort", SELECT),
    ("start", DATE),
    ("due", DATE),
    ("recent", TEXT),
)

# ---------------------------------------------------------------- GraphQL（值一律用變數傳）

# 讀：登入的人、repo（id、標籤、帶範例標籤的工作項目連同上層與它在哪些看板上）、組織的 Issue type 與 Issue field。
SEED_READ_QUERY = """
query($org: String!, $repo: String!, $label: String!, $labelCount: Int!, $issueCount: Int!) {
  viewer { id }
  repository(owner: $org, name: $repo) {
    id
    labels(first: $labelCount) { nodes { id name } }
    issues(first: $issueCount, labels: [$label], states: [OPEN, CLOSED]) {
      pageInfo { hasNextPage }
      nodes {
        id number title state
        parent { id }
        projectItems(first: 10) { nodes { id project { id } } }
      }
    }
  }
  organization(login: $org) {
    issueTypes(first: 25) { nodes { id name } }
    issueFields(first: 50) {
      nodes {
        __typename
        ... on IssueFieldSingleSelect { id name options { id name } }
        ... on IssueFieldText { id name }
        ... on IssueFieldDate { id name }
      }
    }
  }
}
"""

# 季度欄位（疊代欄位）有哪些季度。
ITERATIONS_QUERY = """
query($id: ID!) {
  node(id: $id) {
    ... on ProjectV2IterationField { configuration { iterations { id title } } }
  }
}
"""

# 看板項目現在的 Status（還沒有值是 null）。
STATUS_QUERY = """
query($id: ID!, $field: String!) {
  node(id: $id) {
    ... on ProjectV2Item {
      fieldValueByName(name: $field) {
        ... on ProjectV2ItemFieldSingleSelectValue { name }
      }
    }
  }
}
"""

CREATE_ISSUE_MUTATION = """
mutation($input: CreateIssueInput!) {
  createIssue(input: $input) {
    issue { id number projectItems(first: 10) { nodes { id project { id } } } }
  }
}
"""

ADD_ITEM_MUTATION = """
mutation($input: AddProjectV2ItemByIdInput!) {
  addProjectV2ItemById(input: $input) { item { id } }
}
"""

SET_VALUE_MUTATION = """
mutation($input: UpdateProjectV2ItemFieldValueInput!) {
  updateProjectV2ItemFieldValue(input: $input) { projectV2Item { id } }
}
"""

CLOSE_ISSUE_MUTATION = """
mutation($input: CloseIssueInput!) {
  closeIssue(input: $input) { issue { id } }
}
"""

ADD_COMMENT_MUTATION = """
mutation($input: AddCommentInput!) {
  addComment(input: $input) { commentEdge { node { id } } }
}
"""

DELETE_ITEM_MUTATION = """
mutation($input: DeleteProjectV2ItemInput!) {
  deleteProjectV2Item(input: $input) { deletedItemId }
}
"""

# 一批工作項目現在在哪些看板上（clear 做完之後確認有沒有被加回來）。nodes 一次最多 100 個 id；
# 認得的範例是 read_seed_context 讀到的（最多 ISSUES_READ 張）的一部分，不會超過。
BOARD_ITEMS_QUERY = """
query($ids: [ID!]!) {
  nodes(ids: $ids) {
    ... on Issue { id projectItems(first: 10) { nodes { id project { id } } } }
  }
}
"""

# ---------------------------------------------------------------- 讀到的現況


@dataclass(frozen=True)
class ExistingIssue:
    """GitHub 上已經有的範例工作項目（帶範例標籤；開著或已經關閉都算）。item_id 是它在這個看板上的項目 id，不在看板上就是 None。"""

    id: str
    number: int
    title: str
    open: bool
    parent_id: str | None
    item_id: str | None


@dataclass(frozen=True)
class SeedContext:
    """放範例要用到的 GitHub 資料，全部先讀好；每個字典都是「名稱 → GitHub 的 id」。

    iterations 是季度欄位的季度（標題 → id），看板上沒有季度欄位時 quarter_field_id 是 None、iterations 是空的；
    fields 是組織所有讀得到的 Issue field，field_options 是其中單選欄位的選項（欄位名稱 → {選項名稱 → id}）。
    repo_full_name 是「組織/repo」：建標籤走 REST，路徑要用名稱，id 用不上。
    """

    repo_id: str
    viewer_id: str
    project_id: str
    status_field_id: str
    status_options: dict[str, str]
    quarter_field_id: str | None
    iterations: dict[str, str]
    issue_types: dict[str, str]
    fields: dict[str, str]
    field_options: dict[str, dict[str, str]]
    labels: dict[str, str]
    existing: tuple[ExistingIssue, ...]
    repo_full_name: str


def _nodes(connection: dict | None) -> list[dict]:
    """GraphQL 連線（{"nodes": [...]}）裡有內容的節點；連線是 null、節點是 null 或空的都略過。"""
    return [node for node in ((connection or {}).get("nodes") or []) if node]


def _dig(data: object, *path: str) -> object:
    """一層一層取下去；中間有一層是 null、沒有這個鍵、或不是一組「名稱：值」就回 None。"""
    for key in path:
        data = data.get(key) if isinstance(data, dict) else None
    return data


def _board_item(issue: dict, project_id: str) -> str | None:
    """這張工作項目在指定看板上的項目 id；不在這個看板上就是 None（它可能在別的看板上）。"""
    for node in _nodes(issue.get("projectItems")):
        if _dig(node, "project", "id") == project_id:
            return node.get("id")
    return None


def read_seed_context(gh: Gh, cfg: BoardConfig, demo: DemoData, state: ProjectState) -> SeedContext:
    """讀 GitHub 現況，換成 SeedContext。讀不到、或讀到的東西不能信（沒有 repo、工作項目多到讀不完）時丟 GhError。

    看板上的 Status 欄位與季度欄位取自 state（看板現況，不再讀一次）；季度有哪些要再讀一次欄位本身。
    """
    status = state.fields.get(STATUS_FIELD)
    if status is None:
        raise GhError(f"看板上找不到 {STATUS_FIELD} 欄位，沒辦法設定範例的狀態")
    variables = {
        "org": cfg.org,
        "repo": cfg.repo,
        "label": demo.label.name,
        "labelCount": LABELS_READ,
        "issueCount": ISSUES_READ,
    }
    data = gh.graphql(SEED_READ_QUERY, variables)
    viewer_id = _dig(data, "viewer", "id")
    if not viewer_id:
        raise GhError("讀不到目前登入的 GitHub 帳號")
    repository = data.get("repository")
    if not repository:
        raise GhError(f"找不到 repo「{cfg.org}/{cfg.repo}」，或這個 gh 登入沒有權限看它")
    organization = data.get("organization")
    if not organization:
        raise GhError(f"找不到組織「{cfg.org}」，或這個 gh 登入沒有權限看它")
    issues = repository.get("issues")
    if _dig(issues, "pageInfo", "hasNextPage"):
        raise GhError(f"帶「{demo.label.name}」標籤的工作項目超過 {ISSUES_READ} 張，沒辦法確認哪些範例已經建過")

    fields: dict[str, str] = {}
    field_options: dict[str, dict[str, str]] = {}
    for node in _nodes(organization.get("issueFields")):
        name, field_id = node.get("name"), node.get("id")
        if not name or not field_id or name in fields:  # 沒有名稱與 id 的是這裡用不到的欄位種類；同名的取第一個
            continue
        fields[name] = field_id
        if "options" in node:
            field_options[name] = {option["name"]: option["id"] for option in node["options"] or []}

    quarter = state.fields.get(cfg.quarter_field.name)
    iterations: dict[str, str] = {}
    if quarter is not None:
        found = gh.graphql(ITERATIONS_QUERY, {"id": quarter.id})
        for node in _dig(found, "node", "configuration", "iterations") or []:
            iterations.setdefault(node["title"], node["id"])

    return SeedContext(
        repo_id=repository["id"],
        viewer_id=viewer_id,
        project_id=state.id,
        status_field_id=status.id,
        status_options={name: option_id for option_id, name, _color, _description in status.options},
        quarter_field_id=quarter.id if quarter is not None else None,
        iterations=iterations,
        issue_types={node["name"]: node["id"] for node in _nodes(organization.get("issueTypes"))},
        fields=fields,
        field_options=field_options,
        labels={node["name"]: node["id"] for node in _nodes(repository.get("labels"))},
        existing=tuple(
            ExistingIssue(
                id=node["id"],
                number=node["number"],
                title=node["title"],
                open=node.get("state") == "OPEN",
                parent_id=_dig(node, "parent", "id"),
                item_id=_board_item(node, state.id),
            )
            for node in _nodes(issues)
        ),
        repo_full_name=f"{cfg.org}/{cfg.repo}",
    )


# ---------------------------------------------------------------- seed：把範例放上看板


class _Plan(NamedTuple):
    """一個工作項目送出去之前，用到的名稱都已經換成 id 的樣子。"""

    type_id: str
    label_ids: list[str]
    issue_fields: list[dict]
    status_option_id: str
    iteration_id: str | None  # 找不到這個季度（或截止日不在任何一季）就是 None


class _Created(NamedTuple):
    """剛建好的工作項目：id、編號，以及它在這個看板上的項目 id（建的時候沒有一起放上看板就是 None）。"""

    id: str
    number: int
    item_id: str | None


def _ensure_label(gh: Gh, ctx: SeedContext, demo: DemoData, report: Report, dry: bool) -> str | None:
    """範例標籤的 id：repo 裡有就用，沒有就建（REST，用回傳的 node_id）。建不成回 None，原因已經記在報告裡。"""
    label = demo.label
    if label.name in ctx.labels:
        return ctx.labels[label.name]
    if dry:
        report.add("created", f"（試跑）會建立標籤「{label.name}」")
        return DRY_RUN_ID
    body = {"name": label.name, "color": label.color, "description": label.description}
    try:
        made = gh.rest("POST", f"/repos/{ctx.repo_full_name}/labels", body)
        label_id = made.get("node_id") if isinstance(made, dict) else None
        if not label_id:
            raise GhError("GitHub 回的標籤資料裡找不到 node_id")
    except GhError as exc:
        report.add("failed", f"標籤「{label.name}」沒建立，範例都沒有放上看板：{exc}")
        return None
    report.add("created", f"已建立標籤「{label.name}」")
    return label_id


class _Seeder:
    """一次 seed 的執行：逐個工作項目放上看板，結果記進報告。"""

    def __init__(
        self,
        gh: Gh,
        ctx: SeedContext,
        demo: DemoData,
        report: Report,
        dry: bool,
        sleep: Callable[[float], None],
        wait_seconds: float,
        label_id: str,
    ) -> None:
        self.gh = gh
        self.ctx = ctx
        self.demo = demo
        self.report = report
        self.dry = dry
        self.sleep = sleep
        self.wait_seconds = wait_seconds
        self.label_id = label_id
        # 認人：最上層的靠標題（沒有上層），子任務靠標題加上它的上層；同樣的標題有好幾個時取先讀到的。
        self.existing: dict[tuple[str, str | None], ExistingIssue] = {}
        for issue in ctx.existing:
            self.existing.setdefault((issue.title, issue.parent_id), issue)
        self.kept: list[str] = []

    def run(self) -> None:
        for item in self.demo.items:
            issue_id, why = self.seed_item(item, None)
            for sub in item.subtasks:
                if issue_id is None:
                    self.report.add("failed", f"範例「{sub.title}」沒建立：上層的「{item.title}」{why}")
                else:
                    self.seed_item(sub, issue_id)
        if self.kept:
            self.report.add("kept", f"範例本來就有：{'、'.join(self.kept)}")

    def seed_item(self, item: DemoItem, parent_id: str | None) -> tuple[str | None, str]:
        """一個工作項目（上層或子任務）：本來就有就留著，沒有才建。

        回傳 (它的 id, 沒有 id 時要告訴子任務的原因)；沒建成、沒做完時 id 是 None，子任務也就不建。
        """
        found = self.existing.get((item.title, parent_id))
        if found is not None:
            self.kept.append(item.title)
            return found.id, ""
        plan, problems = self.plan(item)
        if plan is None:
            self.report.add("failed", f"範例「{item.title}」沒建立：{'；'.join(problems)}")
            return None, NOT_CREATED
        if self.dry:
            self.report.add("created", f"（試跑）會建立範例「{item.title}」")
            if plan.iteration_id is None:
                self.note_missing_quarter(item)
            return DRY_RUN_ID, ""
        return self.create(item, plan, parent_id)

    def plan(self, item: DemoItem) -> tuple[_Plan | None, list[str]]:
        """把工作項目用到的名稱都換成 id；有找不到的就回 (None, 找不到的每一樣)，一樣都不寫。"""
        ctx, names = self.ctx, self.demo.field_names
        problems: list[str] = []

        type_id = ctx.issue_types.get(item.type)
        if type_id is None:
            problems.append(f"組織沒有「{item.type}」這個 Issue type")

        entries: list[dict] = []
        for key, kind in ISSUE_FIELDS:
            shown = getattr(item, key)
            if not shown:  # 工作量沒填、近況是空的：不送
                continue
            name = names[key]
            field_id = ctx.fields.get(name)
            if field_id is None:
                problems.append(f"組織沒有「{name}」這個 Issue field")
                continue
            sent = ctx.field_options.get(name, {}).get(shown) if kind == SELECT else shown
            if sent is None:
                problems.append(f"組織沒有 {name}「{shown}」這個選項")
                continue
            entries.append({"fieldId": field_id, kind: sent})

        label_ids = [self.label_id]
        for label in item.labels:
            label_id = ctx.labels.get(label)
            if label_id is None:
                problems.append(f"repo 裡沒有「{label}」這個標籤")
            else:
                label_ids.append(label_id)

        status_option_id = ctx.status_options.get(item.status)
        if status_option_id is None:
            problems.append(f"看板的 {STATUS_FIELD} 沒有「{item.status}」這個選項")

        if problems:
            return None, problems
        iteration_id = ctx.iterations.get(item.quarter) if item.quarter and ctx.quarter_field_id else None
        return _Plan(type_id, label_ids, entries, status_option_id, iteration_id), []

    def create(self, item: DemoItem, plan: _Plan, parent_id: str | None) -> tuple[str | None, str]:
        """建立一個工作項目，再依序做完看板上的設定；任何一步被 GitHub 拒絕就停在那裡，記成沒做完。"""
        issue_id = None
        try:
            issue = self.create_issue(item, plan, parent_id)
            issue_id = issue.id
            self.report.add("created", f"已建立範例「{item.title}」（#{issue.number}）")
            item_id = issue.item_id or self.add_to_board(issue.id)
            self.settle_status(item_id, item, plan)
            if plan.iteration_id is None:
                self.note_missing_quarter(item)
            else:
                self.set_value(item_id, self.ctx.quarter_field_id, {"iterationId": plan.iteration_id})
            if item.status == self.demo.closed_status:
                self.send(CLOSE_ISSUE_MUTATION, {"issueId": issue.id, "stateReason": "COMPLETED"})
            if item.comment:
                self.send(ADD_COMMENT_MUTATION, {"subjectId": issue.id, "body": item.comment})
        except GhError as exc:
            self.report.add("failed", f"範例「{item.title}」沒做完：{exc}")
            return None, NOT_CREATED if issue_id is None else NOT_FINISHED
        return issue_id, ""

    def send(self, query: str, spec: dict) -> dict:
        """送出一次寫入（input 就是 spec）；GitHub 拒絕時丟 GhError。"""
        return self.gh.graphql(query, {"input": spec})

    def create_issue(self, item: DemoItem, plan: _Plan, parent_id: str | None) -> _Created:
        """建工作項目：指派給登入的人、一起放上看板、帶著類型、標籤與 Issue field 的值；子任務掛在上層底下。"""
        ctx = self.ctx
        spec: dict = {
            "repositoryId": ctx.repo_id,
            "title": item.title,
            "body": item.body,
            "assigneeIds": [ctx.viewer_id],
            "labelIds": plan.label_ids,
            "issueTypeId": plan.type_id,
            "projectV2Ids": [ctx.project_id],
            "issueFields": plan.issue_fields,
        }
        if parent_id is not None:
            spec["parentIssueId"] = parent_id
        issue = _dig(self.send(CREATE_ISSUE_MUTATION, spec), "createIssue", "issue")
        if not isinstance(issue, dict) or "id" not in issue or "number" not in issue:
            raise GhError("GitHub 的回應裡找不到剛建立的工作項目")
        return _Created(issue["id"], issue["number"], _board_item(issue, ctx.project_id))

    def add_to_board(self, issue_id: str) -> str:
        """建的時候沒有一起放上看板的，補放上去，回傳看板上的項目 id。"""
        data = self.send(ADD_ITEM_MUTATION, {"projectId": self.ctx.project_id, "contentId": issue_id})
        item_id = _dig(data, "addProjectV2ItemById", "item", "id")
        if not item_id:
            raise GhError("GitHub 的回應裡找不到放上看板的項目")
        return item_id

    def settle_status(self, item_id: str, item: DemoItem, plan: _Plan) -> None:
        """等看板的「Item added to project」流程填好 Status，再改成想要的（流程會把剛加進來的項目填成待辦事項，先改會被蓋掉）。

        等不到不算失敗：照樣改成想要的狀態，記一行 manual 請人到看板上確認（流程晚點才跑的話，可能把它蓋回去）。
        """
        current = self.wait_for_status(item_id)
        if current != item.status:
            self.set_value(item_id, self.ctx.status_field_id, {"singleSelectOptionId": plan.status_option_id})
        if current is None:  # 設成功了才說「已直接設成」；set_value 被拒絕會丟 GhError，由 create 記成沒做完
            self.report.add("manual", f"範例「{item.title}」等不到看板流程填狀態，已直接設成「{item.status}」；請到看板上確認")

    def wait_for_status(self, item_id: str) -> str | None:
        """輪詢項目的 Status 直到有值，每 POLL_SECONDS 秒問一次，加起來最多等 wait_seconds 秒；等不到回 None。"""
        waited = 0.0
        while True:
            data = self.gh.graphql(STATUS_QUERY, {"id": item_id, "field": STATUS_FIELD})
            name = _dig(data, "node", "fieldValueByName", "name")
            if name is not None or waited + POLL_SECONDS > self.wait_seconds:
                return name
            self.sleep(POLL_SECONDS)
            waited += POLL_SECONDS

    def set_value(self, item_id: str, field_id: str, value: dict) -> None:
        self.send(
            SET_VALUE_MUTATION,
            {"projectId": self.ctx.project_id, "itemId": item_id, "fieldId": field_id, "value": value},
        )

    def note_missing_quarter(self, item: DemoItem) -> None:
        """季度填不了：照原因分三種，各一行，才知道要改的是截止日、看板的欄位、還是看板的季度。"""
        if item.quarter is None:  # 項目自己就沒有季度（截止日不在設定檔任何一季裡），看板怎麼樣都沒差
            message = f"範例「{item.title}」的截止日不在設定的季度裡，季度沒有填"
        elif self.ctx.quarter_field_id is None:
            message = f"看板上沒有季度欄位，範例「{item.title}」的季度沒有填"
        else:
            message = f"看板的季度欄位沒有「{item.quarter}」，範例「{item.title}」的季度沒有填"
        self.report.add("manual", message)


def seed(
    gh: Gh,
    ctx: SeedContext,
    demo: DemoData,
    report: Report,
    dry: bool,
    *,
    sleep: Callable[[float], None] = time.sleep,
    wait_seconds: float = 30.0,
) -> None:
    """把範例放上看板（見模組說明）；結果記進 report。

    sleep 與 wait_seconds 是等 Status 用的：每隔 POLL_SECONDS 秒問一次，最多等 wait_seconds 秒；測試換掉 sleep，不真的等。
    範例標籤建不成就整個停下來，什麼都不寫。
    """
    label_id = _ensure_label(gh, ctx, demo, report, dry)
    if label_id is None:
        return
    _Seeder(gh, ctx, demo, report, dry, sleep, wait_seconds, label_id).run()


# ---------------------------------------------------------------- clear：把範例移出看板並關閉


def _split_demo_issues(ctx: SeedContext, demo: DemoData) -> tuple[list[ExistingIssue], list[ExistingIssue]]:
    """帶範例標籤的工作項目分成（認得的範例，其他的），各自照 ctx.existing 的順序。

    認人的規則跟 seed 一樣（見 _Seeder.existing）：最上層的靠標題（是範例資料某個工作項目的標題，而且沒有上層）；
    子任務靠標題加上它的上層（標題是上層那個範例的某個子任務的標題，而且它的上層是認得的最上層範例）。
    同事自己貼了範例標籤的、標題不對的、掛在別人底下的，都不是範例資料。
    """
    subtask_titles = {item.title: {sub.title for sub in item.subtasks} for item in demo.items}
    top = {issue.id: issue.title for issue in ctx.existing if issue.parent_id is None and issue.title in subtask_titles}
    mine: list[ExistingIssue] = []
    others: list[ExistingIssue] = []
    for issue in ctx.existing:
        if issue.parent_id is None:
            known = issue.id in top
        else:
            parent_title = top.get(issue.parent_id)
            known = parent_title is not None and issue.title in subtask_titles[parent_title]
        (mine if known else others).append(issue)
    return mine, others


def _items_on_board(gh: Gh, ctx: SeedContext, issues: list[ExistingIssue]) -> dict[str, str]:
    """這幾張工作項目現在還在這個看板上的：工作項目 id → 看板上的項目 id（被加回來的項目 id 是新的）。讀不到丟 GhError。"""
    data = gh.graphql(BOARD_ITEMS_QUERY, {"ids": [issue.id for issue in issues]})
    found: dict[str, str] = {}
    for node in _nodes(data):
        item_id = _board_item(node, ctx.project_id)
        if item_id and node.get("id"):
            found[node["id"]] = item_id
    return found


def _remove_what_came_back(
    gh: Gh,
    ctx: SeedContext,
    report: Report,
    pending: list[ExistingIssue],
    sleep: Callable[[float], None],
) -> None:
    """看板的流程可能把剛移出的範例又加回看板：等幾秒、讀一次，加回來的再移出（只移出、不再關閉）。

    每一輪先等 RECHECK_SECONDS 秒再讀 pending 這幾張現在在不在這個看板上：都不在了就結束；有在的，已經移出過
    REMOVE_ROUNDS 輪了就一張記一行 manual 請人手動移除（不算失敗），否則把它們再移出一輪。所以最後一輪移出之後
    也會再等再讀一次，才知道有沒有移乾淨。被 GitHub 拒絕移出的記成沒清除完、不再試；讀不到記成沒做成、不再往下。
    pending 是還要確認的範例（前面已經沒清除完的不在裡面）。
    """
    pending = list(pending)
    for rounds_done in range(REMOVE_ROUNDS + 1):
        if not pending:
            return
        sleep(RECHECK_SECONDS)
        try:
            items = _items_on_board(gh, ctx, pending)
        except GhError as exc:
            report.add("failed", f"讀不到範例現在還在不在看板上，沒辦法確認有沒有被加回來：{exc}")
            return
        back = [issue for issue in pending if issue.id in items]
        if not back:
            return
        if rounds_done == REMOVE_ROUNDS:
            for issue in back:
                report.add("manual", f"範例「{issue.title}」移出看板後又被加回來，請到看板上手動移除")
            return
        for issue in back:
            try:
                gh.graphql(DELETE_ITEM_MUTATION, {"input": {"projectId": ctx.project_id, "itemId": items[issue.id]}})
            except GhError as exc:
                report.add("failed", f"範例「{issue.title}」沒清除完：{exc}")
                pending.remove(issue)


def clear(
    gh: Gh,
    ctx: SeedContext,
    demo: DemoData,
    report: Report,
    dry: bool,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """認得的範例（子任務在前、上層在後）：還開著就關閉（NOT_PLANNED），還在看板上就移出看板；先關閉、再移出。

    只動認得的範例（見 _split_demo_issues）；其他帶範例標籤的工作項目不動，合成一行 manual 點名。
    都已經做過的不再動、合成一行「本來就」記著，所以可以重複清。只關閉與移出，不刪任何東西（報告最後一定提醒）。
    被 GitHub 拒絕的那張記成沒做成、後面的步驟跳過，其他張照做。
    真跑而且寫過東西，全部做完再確認有沒有被看板的流程加回來（見 _remove_what_came_back）；試跑不寫、不等、不讀。
    sleep 是等看板的流程用的：測試換掉它，不真的等。
    """
    mine, others = _split_demo_issues(ctx, demo)
    ordered = sorted(mine, key=lambda existing: existing.parent_id is None)
    done: list[str] = []
    unfinished: set[str] = set()  # 被 GitHub 拒絕、沒清除完的工作項目 id
    wrote = False
    for issue in ordered:
        steps = (["移出看板"] if issue.item_id else []) + (["關閉"] if issue.open else [])
        if not steps:
            done.append(issue.title)
            continue
        what = f"把範例「{issue.title}」{'並'.join(steps)}"  # 報告裡照習慣說「移出看板並關閉」；實際的動作是先關閉、再移出
        if dry:
            report.add("changed", f"（試跑）會{what}")
            continue
        try:
            if issue.open:
                gh.graphql(CLOSE_ISSUE_MUTATION, {"input": {"issueId": issue.id, "stateReason": "NOT_PLANNED"}})
                wrote = True
            if issue.item_id:
                gh.graphql(DELETE_ITEM_MUTATION, {"input": {"projectId": ctx.project_id, "itemId": issue.item_id}})
                wrote = True
        except GhError as exc:
            report.add("failed", f"範例「{issue.title}」沒清除完：{exc}")
            unfinished.add(issue.id)
            continue
        report.add("changed", f"已{what}")
    if wrote:
        _remove_what_came_back(gh, ctx, report, [issue for issue in ordered if issue.id not in unfinished], sleep)
    if done:
        report.add("kept", f"範例本來就已經移出看板並關閉：{'、'.join(done)}")
    elif not ctx.existing:
        report.add("kept", f"沒有找到帶「{demo.label.name}」標籤的工作項目，沒有東西要清除")
    if others:
        titles = "、".join(issue.title for issue in others)
        report.add("manual", f"這些工作項目有「{demo.label.name}」標籤，但不是範例資料，沒有動：{titles}")
    report.add("manual", NOT_DELETED)
