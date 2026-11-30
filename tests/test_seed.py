"""kanban.seed 與 seed_demo（把範例放上看板、整批清除）的測試。

全程用 FakeGh（假的 GitHub），不呼叫真的 gh，也不真的等：sleep 都換成記錄器。
Github 是一個會記住建立結果的假組織：建出來的工作項目下次讀得到，所以可以測「跑兩次不會重複」「清除之後再清除什麼都不做」。
它也照真 GitHub 的規定檢查送來的內容（輸入的鍵、值的種類），送錯就讓測試紅。
它還可以打開看板的「Auto-add to project」流程（篩選 is:issue，沒有 is:open）：被關閉的工作項目過幾秒不在看板上，就被加回來；
測試裡「過幾秒」就是 sleep 的那一刻（Github.nap），所以清除裡的「等幾秒再確認」才測得到。
"""
import dataclasses
import runpy
import sys
from datetime import date
from pathlib import Path

import pytest

from kanban import seed as seed_module
from kanban.config import load_config
from kanban.demo import load_demo
from kanban.gh import GhError
from kanban.project import FieldState, ProjectState
from kanban.report import Report
from kanban.seed import ExistingIssue, SeedContext, clear, read_seed_context, seed
from kanban_setup import DRY_RUN_NOTICE
from seed_demo import main
from tests.fake_gh import FakeGh

ROOT = Path(__file__).resolve().parent.parent
CFG = load_config(ROOT / "board-config.json")
TODAY = date(2026, 11, 29)
DEMO = load_demo(ROOT / "demo-data.json", CFG, TODAY)
NAMES = DEMO.field_names

LABEL_PATH = f"/repos/{CFG.org}/{CFG.repo}/labels"
# 讀 GitHub 現況時送出的變數：只讀帶範例標籤的工作項目；標籤與工作項目各讀前 100 個
READ_VARIABLES = {"org": CFG.org, "repo": CFG.repo, "label": "範例", "labelCount": 100, "issueCount": 100}
PROJECT = "PVT_board"
STATUS_FIELD_ID = "F_status"
QUARTER_FIELD_ID = "F_quarter"
VIEWER = "U_viewer"
NOT_DELETED = "範例工作項目只移出看板並關閉，沒有刪除；要永久刪除，請到 GitHub 上逐張刪除（刪了救不回來）"

FIRST = "【範例】年終活動頁改版"
# 第一個工作項目送給 GitHub 的 Issue field：欄位 id 與選項 id 是 make_ctx 排好的假 id
FIRST_FIELDS = [
    {"fieldId": "IF_組別", "singleSelectOptionId": "O_組別_第一組"},
    {"fieldId": "IF_優先級", "singleSelectOptionId": "O_優先級_高"},
    {"fieldId": "IF_工作量", "singleSelectOptionId": "O_工作量_大"},
    {"fieldId": "IF_開始日", "dateValue": "2026-11-19"},
    {"fieldId": "IF_截止日", "dateValue": "2026-12-11"},
    {"fieldId": "IF_近況", "textValue": "11/29 手機版 Wireframe 進行中／下週給設計確認"},
]
FIRST_SUBS = ["【範例】活動頁文案", "【範例】手機版 Wireframe", "【範例】上線前檢查"]
TEST_AB = "【範例】投放素材 A/B 測試"
EDM = "【範例】會員回購 EDM 系列"
WEEKLY = "【範例】每週會員數據週報"
TRACKING = "【範例】追蹤碼盤點"
MONTHLY = "【範例】每月系統帳號權限檢查"
KNOWLEDGE = "【範例】部門知識庫整理"


@pytest.fixture(autouse=True)
def no_real_sleep(monkeypatch):
    """seed 與 clear 的 sleep 預設是 time.sleep；經過 main 的測試沒辦法注入 sleep，所以把預設值換成不會真的等的。"""
    for function in (seed_module.seed, seed_module.clear):
        monkeypatch.setitem(function.__kwdefaults__, "sleep", lambda seconds: None)


# ---------------------------------------------------------------- 排好的資料


def every_item(demo=DEMO):
    """每個工作項目，照放上看板的順序：上層，接著是它的子任務。"""
    for item in demo.items:
        yield item
        yield from item.subtasks


TITLES = [item.title for item in every_item()]


def only(*titles, demo=DEMO):
    """範例資料（預設是 DEMO）只留下指定標題的最上層工作項目（連同它的子任務）。"""
    return dataclasses.replace(demo, items=tuple(item for item in demo.items if item.title in titles))


def make_ctx(**changes):
    """看板與組織都照設定檔排好的 SeedContext；id 都是看得懂的假字串（例：IF_組別、O_組別_第一組）。"""
    options = {
        NAMES[key]: {
            value: f"O_{NAMES[key]}_{value}"
            for value in sorted({getattr(item, key) for item in every_item() if getattr(item, key)})
        }
        for key in ("group", "priority", "effort")
    }
    ctx = SeedContext(
        repo_id="R_tasks",
        viewer_id=VIEWER,
        project_id=PROJECT,
        status_field_id=STATUS_FIELD_ID,
        status_options={spec.name: f"S_{spec.name}" for spec in CFG.statuses},
        quarter_field_id=QUARTER_FIELD_ID,
        iterations={quarter.title: f"IT_{quarter.title}" for quarter in CFG.quarter_field.quarters},
        issue_types={name: f"T_{name}" for name in CFG.issue_types},
        fields={name: f"IF_{name}" for name in NAMES.values()},
        field_options=options,
        labels={spec.name: f"L_{spec.name}" for spec in (DEMO.label, *CFG.labels)},
        existing=(),
        repo_full_name=f"{CFG.org}/{CFG.repo}",
    )
    return dataclasses.replace(ctx, **changes)


def without(table, *names):
    """table 拿掉幾個鍵之後的複本。"""
    return {key: value for key, value in table.items() if key not in names}


def old(title, parent=None, *, open=True, on_board=True):
    """GitHub 上已經有的範例工作項目；id 用標題做，一看就知道是誰。parent 是上層的標題。"""
    return ExistingIssue(
        f"E_{title}", 1, title, open, f"E_{parent}" if parent else None, f"EI_{title}" if on_board else None
    )


def all_old(**state):
    """範例資料的 14 個工作項目都已經在 GitHub 上。"""
    issues = []
    for item in DEMO.items:
        issues.append(old(item.title, **state))
        issues.extend(old(sub.title, parent=item.title, **state) for sub in item.subtasks)
    return tuple(issues)


def org_field_nodes():
    """組織的 Issue field 照 GitHub 回的樣子：單選欄位帶選項，加上一個這裡用不到的種類（只有 __typename）。"""
    ctx = make_ctx()
    nodes = []
    for name, field_id in ctx.fields.items():
        if name in ctx.field_options:
            options = [{"id": option_id, "name": option} for option, option_id in ctx.field_options[name].items()]
            nodes.append({"__typename": "IssueFieldSingleSelect", "id": field_id, "name": name, "options": options})
        else:
            kind = "IssueFieldDate" if name in (NAMES["start"], NAMES["due"]) else "IssueFieldText"
            nodes.append({"__typename": kind, "id": field_id, "name": name})
    nodes.append({"__typename": "IssueFieldNumber"})
    return nodes


# ---------------------------------------------------------------- 假的 GitHub 組織

CREATE_KEYS = {
    "repositoryId",
    "title",
    "body",
    "assigneeIds",
    "labelIds",
    "projectV2Ids",
    "issueTypeId",
    "parentIssueId",
    "issueFields",
}
FIELD_VALUE_KEYS = {"textValue", "dateValue", "singleSelectOptionId"}


class Github:
    """假的 GitHub 組織，記住建出來的工作項目，讀得回來；events 照發生順序記下每個動作。

    polls_before_status：看板的「Item added to project」流程讓項目有狀態（待辦事項）之前，輪詢要先落空幾次；
    None 是這個流程一直沒動。auto_add：建立工作項目的回應裡已經帶著看板上的項目（projectV2Ids 的效果）。
    auto_add_workflow：看板的「Auto-add to project」流程（篩選 is:issue，沒有 is:open）；打開時，每張被關閉的工作項目，
    過幾秒（測試裡是 nap，也就是 seed／clear 的 sleep）如果不在看板上，就被加回看板，項目 id 是新的（跟真的一樣）。
    stubborn[工作項目 id] = n：這張的項目每被移出看板一次，過幾秒又被加回來，一共加回 n 次（一直加回來的情形）。
    elsewhere[工作項目 id] = 項目 id：這張同時也在別的看板上（讀回來的 projectItems 裡，別的看板的排在前面）。
    demo_label：repo 裡已經有範例標籤。
    refuse[操作名稱] = 函式(input)：回一句話就拒絕這次寫入（丟 GhError），回 None 就照常。
    """

    def __init__(self, *, polls_before_status=0, auto_add=True, demo_label=True, auto_add_workflow=False):
        self.polls_before_status = polls_before_status
        self.auto_add = auto_add
        self.auto_add_workflow = auto_add_workflow
        self.stubborn = {}
        self.elsewhere = {}
        self.coming_back = []  # 下次 nap 的時候，要看一眼是不是該加回看板的工作項目 id
        self.readds = 0  # 到目前為止被加回看板幾次（新的項目 id 靠它編號）
        self.refuse = {}
        self.events = []
        self.issues = {}  # 工作項目 id → {id, number, title, state, parent, labels}
        self.items = {}  # 看板項目 id → {issue, status, polls}
        # repo 裡本來就有設定檔的標籤；demo_label 是範例專用的標籤（False：還沒建，要靠 seed 建）
        self.labels = {spec.name: f"L_{spec.name}" for spec in (*CFG.labels, *([DEMO.label] if demo_label else []))}

    def add_unrelated_issue(self, *, labelled=False):
        """範例以外的一張工作項目（沒有範例標籤；labelled=True 是同事自己貼了範例標籤的），開著、在看板上；
        回傳 (工作項目 id, 看板項目 id)。"""
        number = len(self.issues) + 1
        issue_id = f"I_{number}"
        self.issues[issue_id] = {
            "id": issue_id,
            "number": number,
            "title": "別人的工作項目",
            "state": "OPEN",
            "parent": None,
            "labels": [self.labels[DEMO.label.name]] if labelled else [],
        }
        return issue_id, self._item_of(issue_id)

    def adopt(self, *existing):
        """讓假組織裡有這幾張已經存在的工作項目（帶範例標籤）：ExistingIssue（例如 old() 排的）說它開著或關閉、
        上層是誰、在看板上的項目 id 是什麼，這裡就照辦；之後的讀寫都跟它們一致。"""
        for issue in existing:
            self.issues[issue.id] = {
                "id": issue.id,
                "number": issue.number,
                "title": issue.title,
                "state": "OPEN" if issue.open else "CLOSED",
                "parent": issue.parent_id,
                "labels": [self.labels[DEMO.label.name]],
            }
            if issue.item_id:
                self.items[issue.item_id] = {"issue": issue.id, "status": None, "polls": 0}

    def nap(self, seconds):
        """給 seed 與 clear 當 sleep：不真的等，只記下等了幾秒；時間過去了，看板的流程這時才處理它看到的事：
        排隊的工作項目如果不在看板上，就加回去（新的項目 id）。"""
        self.events.append(("sleep", seconds))
        queue, self.coming_back = self.coming_back, []
        for issue_id in queue:
            if not any(item["issue"] == issue_id for item in self.items.values()):
                self.readds += 1
                self.items[f"PVTI_{issue_id}#{self.readds}"] = {"issue": issue_id, "status": None, "polls": 0}
                self.events.append(("auto-add", issue_id))

    def fake(self):
        return FakeGh(
            graphql_handlers={
                "viewer": self._read,
                "nodes": self._nodes,
                "organization": self._projects,
                "node": self._node,
                "createIssue": self._create_issue,
                "addProjectV2ItemById": self._add_item,
                "updateProjectV2ItemFieldValue": self._set_value,
                "closeIssue": self._close_issue,
                "addComment": self._add_comment,
                "deleteProjectV2Item": self._remove_item,
            },
            rest_handlers={("POST", LABEL_PATH): self._create_label},
        )

    def _check(self, operation, spec):
        message = self.refuse.get(operation, lambda _spec: None)(spec)
        if message:
            raise GhError(message)

    def _item_of(self, issue_id):
        item_id = f"PVTI_{issue_id}"
        self.items.setdefault(item_id, {"issue": issue_id, "status": None, "polls": 0})
        return item_id

    # ---- 讀

    def _project_items(self, issue_id):
        """工作項目現在在看板上的項目，照 GitHub 回的 projectItems 的樣子（在別的看板上的也會列出來）。"""
        nodes = []
        if issue_id in self.elsewhere:
            nodes.append({"id": self.elsewhere[issue_id], "project": {"id": "PVT_other"}})
        for item_id, item in self.items.items():
            if item["issue"] == issue_id:
                nodes.append({"id": item_id, "project": {"id": PROJECT}})
        return {"nodes": nodes}

    def _nodes(self, query, variables):
        """依 id 讀工作項目現在在看板上的項目（clear 等幾秒之後，確認範例有沒有被加回來）。
        跟真的一樣：一次最多 100 個 id，id 找不到就整個讀取被拒絕。"""
        ids = variables["ids"]
        assert set(variables) == {"ids"} and len(ids) <= 100 and "nodes(ids: $ids)" in query
        unknown = [issue_id for issue_id in ids if issue_id not in self.issues]
        if unknown:
            raise GhError(f"Could not resolve to a node with the global id of '{unknown[0]}'")
        return {"nodes": [{"id": issue_id, "projectItems": self._project_items(issue_id)} for issue_id in ids]}

    def _read(self, query, variables):
        assert variables == READ_VARIABLES
        label_id = self.labels.get(DEMO.label.name)
        issues = [
            {
                "id": issue["id"],
                "number": issue["number"],
                "title": issue["title"],
                "state": issue["state"],
                "parent": {"id": issue["parent"]} if issue["parent"] else None,
                "projectItems": self._project_items(issue["id"]),
            }
            for issue in self.issues.values()
            # 查詢有 labels: [$label] 才只回帶範例標籤的；沒有這個篩選就是 repo 裡全部的工作項目
            if "labels: [$label]" not in query or label_id in issue["labels"]
        ]
        return {
            "viewer": {"id": VIEWER},
            "repository": {
                "id": "R_tasks",
                "labels": {"nodes": [{"id": label, "name": name} for name, label in self.labels.items()]},
                "issues": {"pageInfo": {"hasNextPage": False}, "nodes": issues},
            },
            "organization": {
                "issueTypes": {"nodes": [{"id": f"T_{name}", "name": name} for name in CFG.issue_types]},
                "issueFields": {"nodes": org_field_nodes()},
            },
        }

    def _projects(self, query, variables):
        status = [
            {"id": f"S_{spec.name}", "name": spec.name, "color": spec.color, "description": spec.description}
            for spec in CFG.statuses
        ]
        board = {
            "id": PROJECT,
            "number": 1,
            "url": f"https://github.com/orgs/{CFG.org}/projects/1",
            "title": CFG.project.title,
            "shortDescription": None,
            "readme": None,
            "fields": {
                "nodes": [
                    {"id": STATUS_FIELD_ID, "name": "Status", "dataType": "SINGLE_SELECT", "options": status},
                    {"id": QUARTER_FIELD_ID, "name": CFG.quarter_field.name, "dataType": "ITERATION"},
                ]
            },
            "views": {"nodes": []},
            "items": {"pageInfo": {"hasNextPage": False}, "nodes": []},
        }
        return {"organization": {"projectsV2": {"nodes": [board]}}}

    def _node(self, query, variables):
        if "fieldValueByName" not in query:  # 讀季度欄位有哪些選項
            quarters = CFG.quarter_field.quarters
            iterations = [{"id": f"IT_{quarter.title}", "title": quarter.title} for quarter in quarters]
            return {"node": {"configuration": {"iterations": iterations}}}
        assert variables["field"] == "Status"
        item = self.items[variables["id"]]
        self.events.append(("poll", item["issue"]))
        waited = self.polls_before_status is not None and item["polls"] >= self.polls_before_status
        if item["status"] is None and waited:
            item["status"] = CFG.statuses[0].name  # 「Item added to project」流程填上待辦事項
        item["polls"] += 1
        return {"node": {"fieldValueByName": {"name": item["status"]} if item["status"] else None}}

    # ---- 寫

    def _create_issue(self, query, variables):
        spec = variables["input"]
        assert set(spec) <= CREATE_KEYS, f"createIssue 不認得這些鍵：{set(spec) - CREATE_KEYS}"
        for entry in spec["issueFields"]:
            assert set(entry) - {"fieldId"} <= FIELD_VALUE_KEYS and len(entry) == 2, f"issueFields 的項目不對：{entry}"
        self._check("createIssue", spec)
        number = len(self.issues) + 1
        issue_id = f"I_{number}"
        self.issues[issue_id] = {
            "id": issue_id,
            "number": number,
            "title": spec["title"],
            "state": "OPEN",
            "parent": spec.get("parentIssueId"),
            "labels": spec["labelIds"],
        }
        self.events.append(("create", spec["title"]))
        on_board = []
        if self.auto_add and PROJECT in spec["projectV2Ids"]:
            on_board = [{"id": self._item_of(issue_id), "project": {"id": PROJECT}}]
        return {"createIssue": {"issue": {"id": issue_id, "number": number, "projectItems": {"nodes": on_board}}}}

    def _add_item(self, query, variables):
        spec = variables["input"]
        assert set(spec) == {"projectId", "contentId"} and spec["projectId"] == PROJECT
        self.events.append(("add", spec["contentId"]))
        return {"addProjectV2ItemById": {"item": {"id": self._item_of(spec["contentId"])}}}

    def _set_value(self, query, variables):
        spec = variables["input"]
        assert set(spec) == {"projectId", "itemId", "fieldId", "value"} and spec["projectId"] == PROJECT
        assert set(spec["value"]) in ({"singleSelectOptionId"}, {"iterationId"})
        self._check("updateProjectV2ItemFieldValue", spec)
        self.events.append(("set", spec["itemId"], spec["fieldId"], spec["value"]))
        if spec["fieldId"] == STATUS_FIELD_ID:
            self.items[spec["itemId"]]["status"] = spec["value"]["singleSelectOptionId"].removeprefix("S_")
        return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": spec["itemId"]}}}

    def _close_issue(self, query, variables):
        spec = variables["input"]
        assert set(spec) == {"issueId", "stateReason"} and spec["stateReason"] in ("COMPLETED", "NOT_PLANNED")
        self._check("closeIssue", spec)
        if spec["issueId"] not in self.issues:
            raise GhError(f"Could not resolve to a node with the global id of '{spec['issueId']}'")
        self.events.append(("close", spec["issueId"], spec["stateReason"]))
        self.issues[spec["issueId"]]["state"] = "CLOSED"
        if self.auto_add_workflow:
            self.coming_back.append(spec["issueId"])  # 看板的流程過幾秒才會處理這一次更新
        return {"closeIssue": {"issue": {"id": spec["issueId"]}}}

    def _add_comment(self, query, variables):
        spec = variables["input"]
        assert set(spec) == {"subjectId", "body"}
        self._check("addComment", spec)
        self.events.append(("comment", spec["subjectId"], spec["body"]))
        return {"addComment": {"commentEdge": {"node": {"id": "C_1"}}}}

    def _remove_item(self, query, variables):
        spec = variables["input"]
        assert set(spec) == {"projectId", "itemId"} and spec["projectId"] == PROJECT
        self._check("deleteProjectV2Item", spec)
        if spec["itemId"] not in self.items:  # 項目 id 不是現在看板上有的（例如拿舊的 id 去移出）：真的 GitHub 會拒絕
            raise GhError(f"Could not resolve to a node with the global id of '{spec['itemId']}'")
        self.events.append(("remove", spec["itemId"]))
        issue_id = self.items.pop(spec["itemId"])["issue"]
        if self.stubborn.get(issue_id, 0) > 0:
            self.stubborn[issue_id] -= 1
            self.coming_back.append(issue_id)
        return {"deleteProjectV2Item": {"deletedItemId": spec["itemId"]}}

    def _create_label(self, method, path, body):
        assert set(body) == {"name", "color", "description"}
        self.events.append(("label", body))
        self.labels[body["name"]] = f"LA_{body['name']}"  # 剛建的標籤，id 跟 make_ctx 排好的不一樣
        return {"node_id": self.labels[body["name"]], "name": body["name"]}


# ---------------------------------------------------------------- 跑一次的小工具


def run_seed(github, *, demo=DEMO, ctx=None, dry=False, wait_seconds=30.0):
    """用假的 GitHub 跑一次 seed，回傳 (假的 gh, 報告)。sleep 一律是 github.nap：不真的等。"""
    fake, report = github.fake(), Report()
    seed(fake, ctx or make_ctx(), demo, report, dry, sleep=github.nap, wait_seconds=wait_seconds)
    return fake, report


def run_main(args, fake, today=TODAY):
    """跑一次 main：回傳 (結束碼, 印出來的全部文字)。"""
    lines = []
    code = main(args, fake, out=lines.append, today=today)
    return code, "\n".join(lines)


def graphql_inputs(fake, field_name):
    """送給 GitHub 的某一種 GraphQL，每一次的 input（照送出順序）。"""
    return [call[3]["input"] for call in fake.calls if call[0] == "graphql" and call[1] == field_name]


def sets(github, field_id):
    """工作項目在看板上被設定某個欄位的每一次：(項目 id, 值)。"""
    return [(event[1], event[3]) for event in github.events if event[0] == "set" and event[2] == field_id]


def titles_by_id(github):
    return {issue["id"]: issue["title"] for issue in github.issues.values()}


# ================================================================ seed：計畫指定的測試


def test_dry_run_writes_nothing_and_lists_everything():
    fake, report = FakeGh(), Report()  # 沒有任何 handler：只要碰到 GitHub 就紅

    seed(fake, make_ctx(labels=without(make_ctx().labels, "範例")), DEMO, report, True, sleep=None)

    assert fake.mutations == [] and fake.calls == []
    assert len(report.created) == 15
    assert report.created == ["（試跑）會建立標籤「範例」", *[f"（試跑）會建立範例「{title}」" for title in TITLES]]
    assert report.failed == [] and report.kept == [] and report.manual == []


def test_real_run_creates_parents_before_subtasks_with_the_right_inputs():
    github = Github()
    fake, report = run_seed(github)

    inputs = graphql_inputs(fake, "createIssue")
    assert [spec["title"] for spec in inputs] == TITLES  # 14 次，上層在前、接著是它的子任務
    first = inputs[0]
    assert first["issueTypeId"] == "T_專案"
    assert first["repositoryId"] == "R_tasks"
    assert first["assigneeIds"] == [VIEWER]
    assert first["projectV2Ids"] == [PROJECT]
    assert first["labelIds"] == ["L_範例", "L_網站／網頁／產品"]
    assert first["body"].startswith("### 背景目的\n\n年底檔期")
    assert "parentIssueId" not in first
    assert first["issueFields"] == FIRST_FIELDS

    parent_id = next(issue["id"] for issue in github.issues.values() if issue["title"] == FIRST)
    for spec in inputs[1:4]:
        assert spec["parentIssueId"] == parent_id  # 子任務掛在上層建出來的那一張底下
        assert spec["issueTypeId"] == "T_子任務"
    assert sum("parentIssueId" in spec for spec in inputs) == 6

    by_title = {spec["title"]: spec for spec in inputs}

    def fields_of(title):
        return {entry["fieldId"] for entry in by_title[title]["issueFields"]}

    assert "IF_近況" not in fields_of("【範例】上線前檢查")  # 沒有近況的不送
    assert "IF_近況" not in fields_of(TRACKING)
    assert "IF_工作量" not in fields_of("【範例】活動頁文案")  # 子任務沒有工作量
    assert "IF_工作量" in fields_of(TRACKING)
    assert by_title[EDM]["labelIds"] == ["L_範例", "L_活動／企劃／社群"]
    assert by_title["【範例】名單分眾"]["labelIds"] == ["L_範例", "L_活動／企劃／社群"]  # 子任務的標籤跟著專案

    assert report.created[0] == f"已建立範例「{FIRST}」（#1）"
    assert len(report.created) == 14 and report.failed == [] and report.manual == []
    assert graphql_inputs(fake, "addProjectV2ItemById") == []  # 建立時已經在看板上，不用另外加


@pytest.mark.parametrize(
    "polls_before_status, expected_naps", [(2, 2), (0, 0)], ids=["workflow-fills-it-after-two-polls", "already-filled"]
)
def test_status_waits_for_the_add_workflow_then_sets_the_wanted_status(polls_before_status, expected_naps):
    github = Github(polls_before_status=polls_before_status)

    run_seed(github, demo=only(WEEKLY, TRACKING))

    # 每週週報（進行中）：等到流程把狀態填成待辦事項，才改成進行中；追蹤碼盤點（待辦事項）不用再改
    timeline = [
        event
        for event in github.events
        if event[0] in ("poll", "sleep") or (event[0] == "set" and event[2] == STATUS_FIELD_ID)
    ]
    waiting = [("poll", "I_1")] + [("sleep", 2), ("poll", "I_1")] * expected_naps
    tracking = [("poll", "I_2")] + [("sleep", 2), ("poll", "I_2")] * expected_naps
    assert timeline == [*waiting, ("set", "PVTI_I_1", STATUS_FIELD_ID, {"singleSelectOptionId": "S_進行中"}), *tracking]


@pytest.mark.parametrize("wait_seconds, expected_naps", [(6, 3), (5, 2), (0, 0)])
def test_poll_gives_up_after_wait_seconds_and_still_sets_status(wait_seconds, expected_naps):
    github = Github(polls_before_status=None)  # 流程一直沒動：狀態永遠是空的

    _, report = run_seed(github, demo=only(WEEKLY), wait_seconds=wait_seconds)

    naps = [event for event in github.events if event[0] == "sleep"]
    assert naps == [("sleep", 2)] * expected_naps  # 一次兩秒，加起來不超過 wait_seconds
    assert len([event for event in github.events if event[0] == "poll"]) == expected_naps + 1
    assert sets(github, STATUS_FIELD_ID) == [("PVTI_I_1", {"singleSelectOptionId": "S_進行中"})]  # 等不到還是照樣改
    assert report.failed == []  # 等不到不算失敗
    assert report.manual == [f"範例「{WEEKLY}」等不到看板流程填狀態，已直接設成「進行中」；請到看板上確認"]  # 但要說一聲


def test_a_status_the_workflow_never_filled_is_not_announced_when_the_direct_set_is_refused():
    github = Github(polls_before_status=None)
    github.refuse["updateProjectV2ItemFieldValue"] = lambda spec: "boom" if spec["fieldId"] == STATUS_FIELD_ID else None

    _, report = run_seed(github, demo=only(WEEKLY))

    assert report.failed == [f"範例「{WEEKLY}」沒做完：boom"]
    assert report.manual == []  # 沒設成：不能說「已直接設成」，失敗那一行就是交代


def test_completed_items_are_closed_and_commented():
    github = Github()
    run_seed(github)

    title = titles_by_id(github)
    closed = [(title[event[1]], event[2]) for event in github.events if event[0] == "close"]
    assert closed == [
        ("【範例】活動頁文案", "COMPLETED"),
        ("【範例】名單分眾", "COMPLETED"),
        (MONTHLY, "COMPLETED"),
    ]
    comments = {title[event[1]]: event[2] for event in github.events if event[0] == "comment"}
    assert set(comments) == {FIRST, TEST_AB, EDM, MONTHLY, KNOWLEDGE}  # 沒有進度留言的（含全部子任務）不留言
    assert comments[MONTHLY].startswith("**進度更新 11/29**")
    assert WEEKLY not in comments
    # 同一個項目：先關閉，再留言
    monthly = next(issue["id"] for issue in github.issues.values() if issue["title"] == MONTHLY)
    order = [event[0] for event in github.events if len(event) > 1 and event[1] == monthly]
    assert order.index("close") < order.index("comment")


def test_the_status_that_closes_an_item_comes_from_the_data_file():
    demo = dataclasses.replace(DEMO, closed_status="已暫停")  # 檔案說「已暫停」的才關閉，「已完成」的不關
    github = Github()

    run_seed(github, demo=demo)

    title = titles_by_id(github)
    assert [title[event[1]] for event in github.events if event[0] == "close"] == [KNOWLEDGE]


def test_field_names_come_from_the_data_file():
    renamed = {key: f"新{name}" for key, name in NAMES.items()}  # 檔案裡的欄位名稱換掉，組織那邊跟著換
    ctx = make_ctx()
    ctx = dataclasses.replace(
        ctx,
        fields={f"新{name}": field_id for name, field_id in ctx.fields.items()},
        field_options={f"新{name}": options for name, options in ctx.field_options.items()},
    )
    github = Github()

    fake, report = run_seed(github, demo=dataclasses.replace(only(FIRST), field_names=renamed), ctx=ctx)

    assert graphql_inputs(fake, "createIssue")[0]["issueFields"] == FIRST_FIELDS  # 找到的欄位與選項跟原本是同一批
    assert report.failed == []


def test_missing_quarter_is_reported():
    ctx = make_ctx(iterations=without(make_ctx().iterations, "2027 Q1"))
    github = Github()

    _, report = run_seed(github, ctx=ctx)

    knowledge = next(issue["id"] for issue in github.issues.values() if issue["title"] == KNOWLEDGE)
    quarter_sets = sets(github, QUARTER_FIELD_ID)
    assert f"PVTI_{knowledge}" not in [item for item, _ in quarter_sets]  # 找不到 2027 Q1：這個項目不填季度
    assert len(quarter_sets) == 13 and all(value == {"iterationId": "IT_2026 Q4"} for _, value in quarter_sets)
    # 截止日是 2027 Q1，設定檔也有這一季，是看板的季度欄位沒有它：要說是看板缺這一季，不是截止日的問題
    assert report.manual == [f"看板的季度欄位沒有「2027 Q1」，範例「{KNOWLEDGE}」的季度沒有填"]
    assert report.failed == []
    assert any(event[0] == "comment" and event[1] == knowledge for event in github.events)  # 後面的步驟照做


FAR = load_demo(ROOT / "demo-data.json", CFG, date(2030, 1, 1))  # 所有截止日都在設定的季度之外（quarter 是 None）


def test_a_due_date_outside_every_quarter_leaves_the_quarter_empty():
    assert all(item.quarter is None for item in every_item(FAR))
    github = Github()

    _, report = run_seed(github, demo=FAR)

    assert sets(github, QUARTER_FIELD_ID) == []
    assert report.manual == [f"範例「{item.title}」的截止日不在設定的季度裡，季度沒有填" for item in every_item(FAR)]
    assert len(github.issues) == 14 and report.failed == []  # 只是季度沒填，不影響其他


@pytest.mark.parametrize("dry", [False, True], ids=["real-run", "dry-run"])
@pytest.mark.parametrize(
    "demo, changes, expected",
    [
        pytest.param(
            only(FIRST, demo=FAR),
            {},
            [f"範例「{title}」的截止日不在設定的季度裡，季度沒有填" for title in (FIRST, *FIRST_SUBS)],
            id="due-date-outside-every-quarter",
        ),
        pytest.param(
            only(WEEKLY),
            {"quarter_field_id": None, "iterations": {}},
            [f"看板上沒有季度欄位，範例「{WEEKLY}」的季度沒有填"],
            id="board-has-no-quarter-field",
        ),
        pytest.param(
            only(KNOWLEDGE),
            {"iterations": without(make_ctx().iterations, "2027 Q1")},
            [f"看板的季度欄位沒有「2027 Q1」，範例「{KNOWLEDGE}」的季度沒有填"],
            id="board-quarter-field-lacks-the-quarter",
        ),
        pytest.param(
            only(WEEKLY, demo=FAR),
            {"quarter_field_id": None, "iterations": {}},
            [f"範例「{WEEKLY}」的截止日不在設定的季度裡，季度沒有填"],  # 兩個原因都有：項目自己沒有季度，先說這個
            id="no-quarter-for-the-item-and-no-quarter-field",
        ),
    ],
)
def test_a_quarter_that_cannot_be_filled_says_why(dry, demo, changes, expected):
    github = Github()
    fake, report = github.fake(), Report()

    seed(fake, make_ctx(**changes), demo, report, dry, sleep=github.nap)

    assert report.manual == expected  # 一個原因一行，試跑與真跑說的一樣
    assert (fake.calls == []) == dry
    assert report.failed == []


def test_existing_items_are_kept_and_not_duplicated():
    existing = (old(FIRST), old("【範例】活動頁文案", parent=FIRST, open=False, on_board=False))
    github = Github()

    fake, report = run_seed(github, ctx=make_ctx(existing=existing))

    inputs = graphql_inputs(fake, "createIssue")
    assert [spec["title"] for spec in inputs] == [title for title in TITLES if title not in (FIRST, "【範例】活動頁文案")]
    for spec in inputs:
        if spec["title"] in FIRST_SUBS:
            assert spec["parentIssueId"] == f"E_{FIRST}"  # 另外兩個子任務掛在本來就有的那一張底下
    assert report.kept == [f"範例本來就有：{FIRST}、【範例】活動頁文案"]
    assert len(report.created) == 12

    # 全部都已經在 GitHub 上：什麼都不寫，也不讀
    fake, report = FakeGh(), Report()
    seed(fake, make_ctx(existing=all_old()), DEMO, report, False, sleep=None)
    assert fake.mutations == [] and fake.calls == []
    assert report.kept == [f"範例本來就有：{'、'.join(TITLES)}"]
    assert report.created == [] and report.failed == []


def test_missing_option_fails_that_item_and_its_subtasks_only():
    options = make_ctx().field_options
    ctx = make_ctx(field_options={**options, "組別": without(options["組別"], "第一組")})
    github = Github()

    _, report = run_seed(github, ctx=ctx)

    missing = "組織沒有 組別「第一組」這個選項"
    blocked = f"上層的「{FIRST}」沒建立"
    assert report.failed == [
        f"範例「{FIRST}」沒建立：{missing}",
        *[f"範例「{title}」沒建立：{blocked}" for title in FIRST_SUBS],  # 子任務不管自己的選項，只說上層沒建立
        f"範例「{TEST_AB}」沒建立：{missing}",
    ]
    assert [issue["title"] for issue in github.issues.values()] == [
        title for title in TITLES if title not in (FIRST, *FIRST_SUBS, TEST_AB)
    ]  # 其他 9 個照常建立，被擋下的一個都沒寫
    assert len(report.created) == 9
    assert report.exit_code() == 1


def test_a_write_error_is_reported_and_the_run_continues():
    github = Github()
    github.refuse["createIssue"] = lambda spec: "boom" if spec["title"] == TEST_AB else None

    _, report = run_seed(github)

    assert report.failed == [f"範例「{TEST_AB}」沒做完：boom"]
    # 其他 13 個照常建立，包括排在它後面的
    assert [issue["title"] for issue in github.issues.values()] == [title for title in TITLES if title != TEST_AB]
    assert report.exit_code() == 1


def test_clear_closes_then_removes_from_board_then_checks_again_after_a_pause():
    github = Github()
    existing = (old(FIRST),)
    github.adopt(*existing)
    ctx = make_ctx(existing=existing)

    report, fake = Report(), github.fake()
    clear(fake, ctx, DEMO, report, False, sleep=github.nap)

    # 先關閉（它還在看板上的時候），再移出看板；全部做完等 5 秒，再讀一次看有沒有被加回來
    assert github.events == [("close", f"E_{FIRST}", "NOT_PLANNED"), ("remove", f"EI_{FIRST}"), ("sleep", 5)]
    assert [call[1] for call in fake.calls] == ["closeIssue", "deleteProjectV2Item", "nodes"]
    assert graphql_inputs(fake, "closeIssue") == [{"issueId": f"E_{FIRST}", "stateReason": "NOT_PLANNED"}]
    assert graphql_inputs(fake, "deleteProjectV2Item") == [{"projectId": PROJECT, "itemId": f"EI_{FIRST}"}]
    assert fake.calls[2][3] == {"ids": [f"E_{FIRST}"]}  # 讀的是剛清的這張現在在哪些看板上
    assert github.items == {} and github.issues[f"E_{FIRST}"]["state"] == "CLOSED"
    assert report.changed == [f"已把範例「{FIRST}」移出看板並關閉"]
    assert report.manual == [NOT_DELETED]
    assert report.failed == [] and report.kept == []

    report, fake, naps = Report(), FakeGh(), []  # 試跑：不碰 GitHub、不等、不讀
    clear(fake, ctx, DEMO, report, True, sleep=naps.append)
    assert fake.mutations == [] and fake.calls == [] and naps == []
    assert report.changed == [f"（試跑）會把範例「{FIRST}」移出看板並關閉"]
    assert report.manual == [NOT_DELETED]


def test_clear_removes_again_what_the_boards_auto_add_puts_back():
    existing = (
        old(FIRST),  # 開著、在看板上：關閉、移出
        old("【範例】活動頁文案", parent=FIRST, open=False),  # 已經關了、還在看板上：只移出
        old("【範例】手機版 Wireframe", parent=FIRST, on_board=False),  # 開著、不在看板上：只關閉（關閉之後會被加進看板）
        old(TEST_AB, open=False, on_board=False),  # 什麼都不用做
    )
    github = Github(auto_add_workflow=True)
    github.adopt(*existing)
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    wireframe = f"E_{existing[2].title}"
    assert github.events == [
        ("remove", "EI_【範例】活動頁文案"),
        ("close", wireframe, "NOT_PLANNED"),
        ("close", f"E_{FIRST}", "NOT_PLANNED"),
        ("remove", f"EI_{FIRST}"),
        ("sleep", 5),  # 過了幾秒：看板的流程把關閉過、又不在看板上的那兩張加回來
        ("auto-add", wireframe),
        ("auto-add", f"E_{FIRST}"),
        ("remove", f"PVTI_{wireframe}#1"),  # 用重新讀到的項目 id 移出，不是一開始讀到的舊 id
        ("remove", f"PVTI_E_{FIRST}#2"),
        ("sleep", 5),  # 再等再讀：這次乾淨了
    ]
    assert github.items == {}  # 範例都不在看板上
    assert [event for event in github.events if event[0] == "close"] == [
        ("close", wireframe, "NOT_PLANNED"),
        ("close", f"E_{FIRST}", "NOT_PLANNED"),
    ]  # 加回來的只移出、不再關閉
    reads = [set(call[3]["ids"]) for call in fake.calls if call[1] == "nodes"]
    assert reads == [{issue.id for issue in existing}] * 2  # 兩次都是讀這四張
    assert report.changed == [
        "已把範例「【範例】活動頁文案」移出看板",
        "已把範例「【範例】手機版 Wireframe」關閉",
        f"已把範例「{FIRST}」移出看板並關閉",
    ]
    assert report.kept == [f"範例本來就已經移出看板並關閉：{TEST_AB}"]
    assert report.failed == [] and report.manual == [NOT_DELETED]


def test_closing_an_open_issue_that_is_not_on_the_board_puts_it_there_and_clear_takes_it_off_again():
    existing = (old(TEST_AB, on_board=False),)  # 還開著、已經不在看板上：只要關閉，關閉就會讓看板的流程把它加進去
    github = Github(auto_add_workflow=True)
    github.adopt(*existing)
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert github.events == [
        ("close", f"E_{TEST_AB}", "NOT_PLANNED"),
        ("sleep", 5),
        ("auto-add", f"E_{TEST_AB}"),
        ("remove", f"PVTI_E_{TEST_AB}#1"),
        ("sleep", 5),
    ]
    assert github.items == {} and report.failed == [] and report.manual == [NOT_DELETED]
    assert report.changed == [f"已把範例「{TEST_AB}」關閉"]


def test_clear_checks_again_even_when_it_only_took_closed_issues_off_the_board():
    existing = (old(FIRST, open=False),)
    github = Github(auto_add_workflow=True)
    github.adopt(*existing)
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert github.events == [("remove", f"EI_{FIRST}"), ("sleep", 5)]  # 有寫過東西就要確認；這次沒有東西被加回來
    assert [call[1] for call in fake.calls] == ["deleteProjectV2Item", "nodes"]
    assert report.changed == [f"已把範例「{FIRST}」移出看板"] and report.failed == []


def test_clear_of_the_whole_demo_set_leaves_nothing_on_the_board_when_auto_add_puts_closed_issues_back():
    github = Github()
    run_seed(github)  # 14 張範例放上看板：11 張開著、3 張已完成（已經關閉）
    github.auto_add_workflow = True
    ctx = read_seed_context(github.fake(), CFG, DEMO, make_state())
    assert sum(issue.open for issue in ctx.existing) == 11 and all(issue.item_id for issue in ctx.existing)
    report, fake = Report(), github.fake()

    clear(fake, ctx, DEMO, report, False, sleep=github.nap)

    assert github.items == {}  # 沒有任何範例留在看板上
    assert [issue["state"] for issue in github.issues.values()] == ["CLOSED"] * 14
    assert len([event for event in github.events if event[0] == "auto-add"]) == 11  # 這次關閉的 11 張都被加回來了
    assert len([event for event in github.events if event[0] == "remove"]) == 14 + 11  # 都再移出了一次
    not_planned = [event for event in github.events if event[0] == "close" and event[2] == "NOT_PLANNED"]
    assert len(not_planned) == 11  # 沒有再關閉
    assert [event for event in github.events if event[0] == "sleep"] == [("sleep", 5)] * 2
    assert report.failed == [] and report.manual == [NOT_DELETED] and report.exit_code() == 0
    assert len(report.changed) == 14


@pytest.mark.parametrize("auto_add_workflow", [False, True], ids=["auto-add-off", "auto-add-on"])
def test_every_open_issue_on_the_board_is_closed_before_it_is_removed(auto_add_workflow):
    github = Github()
    run_seed(github)
    github.auto_add_workflow = auto_add_workflow
    ctx = read_seed_context(github.fake(), CFG, DEMO, make_state())

    clear(github.fake(), ctx, DEMO, Report(), False, sleep=github.nap)

    closed_at = {
        event[1]: index
        for index, event in enumerate(github.events)
        if event[0] == "close" and event[2] == "NOT_PLANNED"  # 範例放上看板時，已完成的也關閉過（COMPLETED），那不算
    }
    first_removed_at = {}
    for index, event in enumerate(github.events):
        if event[0] == "remove":
            first_removed_at.setdefault(event[1], index)
    on_board_at_the_start = {issue.id: issue.item_id for issue in ctx.existing if issue.open}
    assert len(closed_at) == len(on_board_at_the_start) == 11
    for issue_id, item_id in on_board_at_the_start.items():
        assert closed_at[issue_id] < first_removed_at[item_id]  # 先關閉、再移出看板


def test_clear_is_idempotent():
    report, fake = Report(), FakeGh()

    clear(fake, make_ctx(existing=all_old(open=False, on_board=False)), DEMO, report, False)

    assert fake.mutations == [] and fake.calls == []
    assert report.failed == [] and report.changed == []
    children_first = [sub.title for item in DEMO.items for sub in item.subtasks] + [item.title for item in DEMO.items]
    assert report.kept == [f"範例本來就已經移出看板並關閉：{'、'.join(children_first)}"]  # 14 個一行寫完
    assert report.manual == [NOT_DELETED]  # 提醒永遠都在


def test_read_seed_context_maps_names_to_ids():
    read = {
        "viewer": {"id": "U_1"},
        "repository": {
            "id": "R_1",
            "labels": {"nodes": [{"id": "L_1", "name": "範例"}, {"id": "L_2", "name": "其他"}]},
            "issues": {
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {
                        "id": "I_1",
                        "number": 1,
                        "title": FIRST,
                        "state": "OPEN",
                        "parent": None,
                        "projectItems": {
                            "nodes": [
                                {"id": "PVTI_x", "project": {"id": "PVT_other"}},
                                {"id": "PVTI_1", "project": {"id": PROJECT}},
                            ]
                        },
                    },
                    {
                        "id": "I_2",
                        "number": 2,
                        "title": "【範例】活動頁文案",
                        "state": "CLOSED",
                        "parent": {"id": "I_1"},
                        "projectItems": {"nodes": [{"id": "PVTI_y", "project": {"id": "PVT_other"}}]},
                    },
                ],
            },
        },
        "organization": {
            "issueTypes": {"nodes": [{"id": "T_1", "name": "專案"}, {"id": "T_2", "name": "子任務"}]},
            "issueFields": {
                "nodes": [
                    {
                        "__typename": "IssueFieldSingleSelect",
                        "id": "IF_1",
                        "name": "組別",
                        "options": [{"id": "O_1", "name": "第一組"}, {"id": "O_2", "name": "第二組"}],
                    },
                    {"__typename": "IssueFieldText", "id": "IF_2", "name": "近況"},
                    {"__typename": "IssueFieldDate", "id": "IF_3", "name": "開始日"},
                    {"__typename": "IssueFieldNumber"},  # 這裡用不到的欄位種類：只有 __typename，略過
                ]
            },
        },
    }
    quarters = [{"id": "IT_1", "title": "2026 Q4"}, {"id": "IT_2", "title": "2027 Q1"}]
    iterations = {"node": {"configuration": {"iterations": quarters}}}
    fake = FakeGh(
        graphql_handlers={"viewer": lambda query, variables: read, "node": lambda query, variables: iterations}
    )

    ctx = read_seed_context(fake, CFG, DEMO, make_state())

    assert ctx == SeedContext(
        repo_id="R_1",
        viewer_id="U_1",
        project_id=PROJECT,
        status_field_id=STATUS_FIELD_ID,
        status_options={"待辦事項": "S_1", "進行中": "S_2"},
        quarter_field_id=QUARTER_FIELD_ID,
        iterations={"2026 Q4": "IT_1", "2027 Q1": "IT_2"},
        issue_types={"專案": "T_1", "子任務": "T_2"},
        fields={"組別": "IF_1", "近況": "IF_2", "開始日": "IF_3"},
        field_options={"組別": {"第一組": "O_1", "第二組": "O_2"}},
        labels={"範例": "L_1", "其他": "L_2"},
        existing=(
            ExistingIssue("I_1", 1, FIRST, True, None, "PVTI_1"),  # 只認這個看板上的項目
            ExistingIssue("I_2", 2, "【範例】活動頁文案", False, "I_1", None),  # 只在別的看板上：這個看板上沒有
        ),
        repo_full_name=f"{CFG.org}/{CFG.repo}",
    )
    # 一次讀 viewer／repository／organization，再讀一次季度欄位的選項；只讀不寫
    assert [call[1] for call in fake.calls] == ["viewer", "node"]
    assert fake.calls[0][3] == READ_VARIABLES  # 只讀帶範例標籤的工作項目
    assert "labels: [$label]" in fake.calls[0][2]  # 沒有這個篩選，讀到的就是 repo 裡全部的工作項目，清除會動到不是範例的
    assert "CLOSED" in fake.calls[0][2]  # 已經關閉的範例也要讀到，不然重跑會重建
    assert fake.calls[1][3] == {"id": QUARTER_FIELD_ID}
    assert fake.mutations == []


def test_main_returns_2_when_the_data_file_is_broken(tmp_path):
    bad = tmp_path / "demo-data.json"
    bad.write_text("{ 這不是 JSON", encoding="utf-8")
    fake = FakeGh()  # 沒有任何 handler：讀範例資料檔失敗就不該碰 GitHub

    code, text = run_main(["--data", str(bad)], fake)

    assert code == 2
    assert "範例資料檔" in text and "\n" not in text  # 一行
    assert fake.calls == []


# ================================================================ PR4：認人的規則


def test_an_existing_issue_elsewhere_with_the_same_title_does_not_count():
    # 同名但掛在別的上層底下的子任務，不算最上層的「年終活動頁改版」；
    # 同名但沒有上層的項目，也不算「年終活動頁改版」底下的子任務「活動頁文案」；
    # 同名但掛在別的上層底下，更不算
    elsewhere = (
        ExistingIssue("E_a", 1, FIRST, True, "E_someone", None),
        ExistingIssue("E_b", 2, "【範例】活動頁文案", True, None, None),
        ExistingIssue("E_c", 3, "【範例】手機版 Wireframe", True, "E_someone", None),
    )
    github = Github()

    _, report = run_seed(github, ctx=make_ctx(existing=elsewhere))

    assert [issue["title"] for issue in github.issues.values()] == TITLES  # 14 個都照樣建立
    assert report.kept == []
    assert report.failed == []


# ================================================================ seed：其他情形


def test_a_missing_label_is_created_first_and_its_id_is_used():
    github = Github()

    fake, report = run_seed(github, demo=only(WEEKLY), ctx=make_ctx(labels=without(make_ctx().labels, "範例")))

    label = DEMO.label
    assert github.events[0] == ("label", {"name": label.name, "color": label.color, "description": label.description})
    assert [call[:3] for call in fake.calls if call[0] == "rest"] == [("rest", "POST", LABEL_PATH)]
    assert report.created[0] == "已建立標籤「範例」"
    assert graphql_inputs(fake, "createIssue")[0]["labelIds"] == ["LA_範例", "L_數據／廣告／SEM"]  # 用 POST 回的 node_id
    assert report.failed == []


def test_a_label_that_cannot_be_created_stops_everything():
    def refuse(method, path, body):
        raise GhError("Validation Failed")

    fake, report = FakeGh(rest_handlers={("POST", LABEL_PATH): refuse}), Report()

    seed(fake, make_ctx(labels=without(make_ctx().labels, "範例")), DEMO, report, False, sleep=None)

    assert [call[:3] for call in fake.calls] == [("rest", "POST", LABEL_PATH)]  # 標籤沒建成：其他什麼都沒寫
    assert report.failed == ["標籤「範例」沒建立，範例都沒有放上看板：Validation Failed"]
    assert report.created == [] and report.exit_code() == 1


def test_a_label_response_without_an_id_stops_everything():
    fake, report = FakeGh(rest_handlers={("POST", LABEL_PATH): lambda method, path, body: {"name": "範例"}}), Report()

    seed(fake, make_ctx(labels=without(make_ctx().labels, "範例")), DEMO, report, False, sleep=None)

    assert len(fake.calls) == 1 and len(report.failed) == 1 and "node_id" in report.failed[0]


def test_a_write_that_fails_halfway_is_reported_and_its_subtasks_wait():
    github = Github()
    github.refuse["updateProjectV2ItemFieldValue"] = (
        lambda spec: "rate limited" if spec["itemId"] == "PVTI_I_1" else None
    )

    _, report = run_seed(github)

    assert report.failed == [
        f"範例「{FIRST}」沒做完：rate limited",
        *[f"範例「{title}」沒建立：上層的「{FIRST}」沒做完" for title in FIRST_SUBS],  # 上層已經建出來了，但沒做完
    ]
    assert report.created[0] == f"已建立範例「{FIRST}」（#1）"  # 它建出來了，這一行照實留著
    assert [issue["title"] for issue in github.issues.values()] == [t for t in TITLES if t not in FIRST_SUBS]
    assert not any(event[0] in ("close", "comment") and event[1] == "I_1" for event in github.events)  # 沒做完：後面的步驟跳過
    assert report.exit_code() == 1


def test_an_issue_that_did_not_land_on_the_board_is_added_to_it():
    github = Github(auto_add=False)

    fake, report = run_seed(github, demo=only(WEEKLY))

    assert graphql_inputs(fake, "addProjectV2ItemById") == [{"projectId": PROJECT, "contentId": "I_1"}]
    assert sets(github, STATUS_FIELD_ID) == [("PVTI_I_1", {"singleSelectOptionId": "S_進行中"})]  # 接著用剛加進來的項目
    assert sets(github, QUARTER_FIELD_ID) == [("PVTI_I_1", {"iterationId": "IT_2026 Q4"})]
    assert report.failed == []


def test_a_response_without_the_new_issue_is_reported_instead_of_crashing():
    github = Github()
    fake = github.fake()
    fake.graphql_handlers["createIssue"] = lambda query, variables: {"createIssue": {"issue": None}}
    report = Report()

    seed(fake, make_ctx(), only(FIRST, WEEKLY), report, False, sleep=github.nap)

    assert report.failed[0] == f"範例「{FIRST}」沒做完：GitHub 的回應裡找不到剛建立的工作項目"
    assert report.failed[1:4] == [f"範例「{title}」沒建立：上層的「{FIRST}」沒建立" for title in FIRST_SUBS]  # 什麼都沒建出來
    assert len(report.failed) == 5  # 下一個項目一樣被擋下，沒有因為前一個出錯就整個停掉
    assert report.created == []


def test_a_response_without_the_board_item_is_reported_after_the_issue_was_created():
    github = Github(auto_add=False)
    fake = github.fake()
    fake.graphql_handlers["addProjectV2ItemById"] = lambda query, variables: {"addProjectV2ItemById": {"item": None}}
    report = Report()

    seed(fake, make_ctx(), only(WEEKLY), report, False, sleep=github.nap)

    assert report.created == [f"已建立範例「{WEEKLY}」（#1）"]  # 工作項目建出來了
    assert report.failed == [f"範例「{WEEKLY}」沒做完：GitHub 的回應裡找不到放上看板的項目"]
    assert sets(github, STATUS_FIELD_ID) == []  # 沒有看板項目：後面的設定都跳過


def test_a_status_poll_that_github_refuses_is_reported_like_a_failed_write():
    github = Github()
    fake = github.fake()

    def refuse(query, variables):
        raise GhError("Resource not accessible")

    fake.graphql_handlers["node"] = refuse
    report = Report()

    seed(fake, make_ctx(), only(WEEKLY, TRACKING), report, False, sleep=github.nap)

    assert report.failed == [
        f"範例「{WEEKLY}」沒做完：Resource not accessible",
        f"範例「{TRACKING}」沒做完：Resource not accessible",  # 每個項目各自失敗，後面的照常嘗試
    ]
    assert report.exit_code() == 1


@pytest.mark.parametrize(
    "changes, expected",
    [
        pytest.param(
            lambda ctx: {"issue_types": without(ctx.issue_types, "專案")},
            "組織沒有「專案」這個 Issue type",
            id="issue-type",
        ),
        pytest.param(
            lambda ctx: {"fields": without(ctx.fields, "組別")},
            "組織沒有「組別」這個 Issue field",
            id="single-select-field",
        ),
        pytest.param(
            lambda ctx: {"fields": without(ctx.fields, "近況")},
            "組織沒有「近況」這個 Issue field",
            id="text-field",
        ),
        pytest.param(
            lambda ctx: {"fields": without(ctx.fields, "截止日")},
            "組織沒有「截止日」這個 Issue field",
            id="date-field",
        ),
        pytest.param(
            lambda ctx: {"field_options": without(ctx.field_options, "優先級")},
            "組織沒有 優先級「高」這個選項",
            id="no-options-at-all",
        ),
        pytest.param(
            lambda ctx: {"field_options": {**ctx.field_options, "優先級": without(ctx.field_options["優先級"], "高")}},
            "組織沒有 優先級「高」這個選項",
            id="option",
        ),
        pytest.param(
            lambda ctx: {"labels": without(ctx.labels, "網站／網頁／產品")},
            "repo 裡沒有「網站／網頁／產品」這個標籤",
            id="label",
        ),
        pytest.param(
            lambda ctx: {"status_options": without(ctx.status_options, "進行中")},
            "看板的 Status 沒有「進行中」這個選項",
            id="status",
        ),
    ],
)
def test_every_missing_thing_is_named_before_anything_is_written(changes, expected):
    ctx = make_ctx()
    github = Github()

    _, report = run_seed(github, demo=only(FIRST), ctx=dataclasses.replace(ctx, **changes(ctx)))

    assert report.failed[0] == f"範例「{FIRST}」沒建立：{expected}"
    assert len(report.failed) == 4  # 上層加它的三個子任務
    assert [event for event in github.events if event[0] == "create"] == []  # 缺東西的項目一個字都沒寫
    assert report.exit_code() == 1


def test_everything_that_is_missing_is_listed_in_one_line():
    ctx = make_ctx()
    ctx = dataclasses.replace(ctx, issue_types=without(ctx.issue_types, "專案"), labels=without(ctx.labels, "網站／網頁／產品"))

    _, report = run_seed(Github(), demo=only(FIRST), ctx=ctx)

    assert report.failed[0] == (
        f"範例「{FIRST}」沒建立：組織沒有「專案」這個 Issue type；repo 裡沒有「網站／網頁／產品」這個標籤"
    )


def test_a_dry_run_reports_what_would_fail_without_writing():
    options = make_ctx().field_options
    ctx = make_ctx(field_options={**options, "組別": without(options["組別"], "第一組")})
    fake, report = FakeGh(), Report()

    seed(fake, ctx, DEMO, report, True, sleep=None)

    assert fake.calls == []
    assert len(report.failed) == 5 and len(report.created) == 9  # 跟真跑的結果一樣：5 個擋下、9 個會建立
    assert report.failed[0] == f"範例「{FIRST}」沒建立：組織沒有 組別「第一組」這個選項"


def test_a_dry_run_also_lists_a_missing_quarter_and_keeps_what_exists():
    ctx = make_ctx(iterations={}, existing=(old(FIRST),))
    fake, report = FakeGh(), Report()

    seed(fake, ctx, DEMO, report, True, sleep=None)

    assert fake.calls == []
    assert report.kept == [f"範例本來就有：{FIRST}"]
    assert f"（試跑）會建立範例「{FIRST}」" not in report.created
    assert f"（試跑）會建立範例「{FIRST_SUBS[0]}」" in report.created  # 上層本來就有，子任務要補建
    assert f"看板的季度欄位沒有「2027 Q1」，範例「{KNOWLEDGE}」的季度沒有填" in report.manual
    assert len(report.manual) == 13  # 本來就有的那個不管


def test_an_item_without_a_quarter_field_on_the_board_gets_the_manual_line():
    ctx = make_ctx(quarter_field_id=None, iterations={})
    github = Github()

    _, report = run_seed(github, demo=only(WEEKLY), ctx=ctx)

    assert sets(github, QUARTER_FIELD_ID) == []
    assert report.manual == [f"看板上沒有季度欄位，範例「{WEEKLY}」的季度沒有填"]
    assert report.failed == []


# ================================================================ clear：其他情形


def test_clear_does_children_before_their_parents_and_only_what_is_needed():
    existing = (
        old(FIRST),
        old("【範例】活動頁文案", parent=FIRST, open=False),  # 已經關了、還在看板上：只移出看板
        old("【範例】手機版 Wireframe", parent=FIRST, on_board=False),  # 還開著、不在看板上：只關閉
        old(TEST_AB, open=False, on_board=False),  # 什麼都不用做
    )
    github = Github()
    github.adopt(*existing)
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert github.events == [
        ("remove", "EI_【範例】活動頁文案"),
        ("close", "E_【範例】手機版 Wireframe", "NOT_PLANNED"),
        ("close", f"E_{FIRST}", "NOT_PLANNED"),  # 上層排在子任務之後；同一張先關閉，
        ("remove", f"EI_{FIRST}"),  # 再移出看板
        ("sleep", 5),
    ]
    assert report.changed == [
        "已把範例「【範例】活動頁文案」移出看板",
        "已把範例「【範例】手機版 Wireframe」關閉",
        f"已把範例「{FIRST}」移出看板並關閉",
    ]
    assert report.kept == [f"範例本來就已經移出看板並關閉：{TEST_AB}"]


@pytest.mark.parametrize(
    "comes_back_times, still_on_board",
    [(3, False), (4, True)],
    ids=["comes-back-3-times-and-goes-every-time", "comes-back-4-times-and-the-last-one-stays"],
)
def test_an_item_that_keeps_coming_back_is_removed_three_more_times_then_listed_for_hand_removal(
    comes_back_times, still_on_board
):
    existing = (old(FIRST), old(TEST_AB))
    github = Github()
    github.adopt(*existing)
    github.stubborn[f"E_{FIRST}"] = comes_back_times
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    # 第一次移出之後，最多再移出 3 輪（每輪之前等 5 秒、讀一次）；最後一次移出之後再等再讀一次，才知道有沒有留在看板上
    assert [event for event in github.events if event[0] == "sleep"] == [("sleep", 5)] * 4
    removed = [
        event[1]
        for event in github.events
        if event[0] == "remove" and (event[1] == f"EI_{FIRST}" or event[1].startswith(f"PVTI_E_{FIRST}#"))
    ]
    assert removed == [f"EI_{FIRST}", f"PVTI_E_{FIRST}#1", f"PVTI_E_{FIRST}#2", f"PVTI_E_{FIRST}#3"]
    assert [item["issue"] for item in github.items.values()] == ([f"E_{FIRST}"] if still_on_board else [])
    line = f"範例「{FIRST}」移出看板後又被加回來，請到看板上手動移除"
    assert report.manual == ([line] if still_on_board else []) + [NOT_DELETED]  # 一張一行，是要手動做的步驟
    assert report.failed == [] and report.exit_code() == 0  # 不算失敗
    assert [event for event in github.events if event[0] == "close"] == [
        ("close", f"E_{FIRST}", "NOT_PLANNED"),
        ("close", f"E_{TEST_AB}", "NOT_PLANNED"),
    ]  # 再怎麼加回來都不再關閉


def test_clear_leaves_every_other_issue_with_the_label_alone_and_lists_them():
    mine = (
        old(FIRST),
        old("【範例】活動頁文案", parent=FIRST, open=False),
        old(TEST_AB, on_board=False),
    )
    others = (
        ExistingIssue("E_c1", 31, "同事的工作項目", True, None, "EI_c1"),  # 最上層，標題不是範例資料的標題
        ExistingIssue("E_c2", 32, "同事的子任務", True, "E_c1", "EI_c2"),  # 子任務，上層不是範例
        ExistingIssue("E_c3", 33, "【範例】活動頁文案", True, "E_c1", "EI_c3"),  # 範例子任務的標題，但掛在同事的工作項目底下
        ExistingIssue("E_c4", 34, "【範例】手機版 Wireframe", True, None, "EI_c4"),  # 範例子任務的標題，但沒有上層
        ExistingIssue("E_c5", 35, EDM, True, "E_c1", "EI_c5"),  # 範例工作項目的標題，但它是同事的子任務
        ExistingIssue("E_c6", 36, "【範例】名單分眾", True, f"E_{FIRST}", "EI_c6"),  # 掛在範例底下，但是別的範例的子任務
        ExistingIssue("E_c7", 37, "同事加在範例底下的子任務", True, f"E_{FIRST}", "EI_c7"),  # 掛在範例底下，標題不是範例
        ExistingIssue("E_c8", 38, "【範例】名單分眾", True, "E_c5", "EI_c8"),  # 範例子任務的標題，但掛在上面那張「標題像範例的子任務」底下
    )
    existing = (mine[0], others[0], mine[1], *others[1:], mine[2])  # 混在一起，認不認得跟排在哪裡無關
    github = Github()
    github.adopt(*existing)
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert github.events == [
        ("remove", "EI_【範例】活動頁文案"),
        ("close", f"E_{FIRST}", "NOT_PLANNED"),
        ("remove", f"EI_{FIRST}"),
        ("close", f"E_{TEST_AB}", "NOT_PLANNED"),
        ("sleep", 5),
    ]  # 只動認得的三張
    for issue in others:
        assert github.issues[issue.id]["state"] == "OPEN" and issue.item_id in github.items  # 其他的原封不動
    assert set(github.items) == {issue.item_id for issue in others}  # 認得的三張都不在看板上了，其他的全都還在
    reads = [set(call[3]["ids"]) for call in fake.calls if call[1] == "nodes"]
    assert reads == [{issue.id for issue in mine}]  # 等幾秒之後只確認認得的三張，其他的連看都不看
    listed = f"這些工作項目有「範例」標籤，但不是範例資料，沒有動：{'、'.join(issue.title for issue in others)}"
    assert report.manual == [listed, NOT_DELETED]
    assert len(report.changed) == 3 and report.failed == []

    report, fake = Report(), FakeGh()  # 試跑：一樣只列認得的三張，一樣說明其他的沒有動
    clear(fake, make_ctx(existing=existing), DEMO, report, True)
    assert fake.calls == []
    assert report.changed == [
        "（試跑）會把範例「【範例】活動頁文案」移出看板",
        f"（試跑）會把範例「{FIRST}」移出看板並關閉",
        f"（試跑）會把範例「{TEST_AB}」關閉",
    ]
    assert report.manual == [listed, NOT_DELETED]


def test_clear_does_nothing_when_every_issue_with_the_label_is_someone_elses():
    others = (
        ExistingIssue("E_c1", 31, "同事的工作項目", True, None, "EI_c1"),
        ExistingIssue("E_c2", 32, "【範例】活動頁文案", True, "E_c1", "EI_c2"),
    )
    report, fake = Report(), FakeGh()  # 沒有任何 handler：只要碰到 GitHub 就紅

    clear(fake, make_ctx(existing=others), DEMO, report, False)

    assert fake.calls == []
    assert report.changed == [] and report.failed == []
    assert report.manual == ["這些工作項目有「範例」標籤，但不是範例資料，沒有動：同事的工作項目、【範例】活動頁文案", NOT_DELETED]


def test_clear_names_the_label_from_the_data_file_in_the_line_about_other_issues():
    demo = dataclasses.replace(DEMO, label=dataclasses.replace(DEMO.label, name="示範"))
    other = ExistingIssue("E_c1", 31, "同事的工作項目", True, None, "EI_c1")

    report = Report()
    clear(FakeGh(), make_ctx(existing=(other,)), demo, report, False)

    assert report.manual[0] == "這些工作項目有「示範」標籤，但不是範例資料，沒有動：同事的工作項目"


def test_clear_twice_in_a_row_writes_nothing_the_second_time():
    github = Github()
    run_seed(github)
    github.auto_add_workflow = True
    first = read_seed_context(github.fake(), CFG, DEMO, make_state())
    clear(github.fake(), first, DEMO, Report(), False, sleep=github.nap)
    events_after_the_first_run = list(github.events)
    second = read_seed_context(github.fake(), CFG, DEMO, make_state())  # 再讀一次現況，再清一次
    report, fake = Report(), github.fake()

    clear(fake, second, DEMO, report, False, sleep=github.nap)

    assert fake.calls == [] and github.events == events_after_the_first_run  # 沒有寫、沒有再讀、也沒有等
    assert report.changed == [] and report.failed == []
    children_first = [sub.title for item in DEMO.items for sub in item.subtasks] + [item.title for item in DEMO.items]
    assert report.kept == [f"範例本來就已經移出看板並關閉：{'、'.join(children_first)}"]
    assert report.manual == [NOT_DELETED]


def test_clear_reports_a_failed_removal_and_goes_on_with_the_next_issue():
    github = Github()
    github.refuse["deleteProjectV2Item"] = lambda spec: "boom" if spec["itemId"] == f"EI_{FIRST}" else None
    existing = (old(FIRST), old(TEST_AB))
    github.adopt(*existing)
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert report.failed == [f"範例「{FIRST}」沒清除完：boom"]
    assert github.events == [  # 先關閉的那張已經關了，移出看板被拒絕；下一張照做
        ("close", f"E_{FIRST}", "NOT_PLANNED"),
        ("close", f"E_{TEST_AB}", "NOT_PLANNED"),
        ("remove", f"EI_{TEST_AB}"),
        ("sleep", 5),
    ]
    assert report.changed == [f"已把範例「{TEST_AB}」移出看板並關閉"]
    assert fake.calls[-1][3] == {"ids": [f"E_{TEST_AB}"]}  # 沒清除完的那張交給報告，等幾秒之後只確認做完的
    assert report.exit_code() == 1


def test_clear_skips_the_removal_when_the_close_is_refused():
    github = Github()
    github.refuse["closeIssue"] = lambda spec: "boom" if spec["issueId"] == f"E_{FIRST}" else None
    existing = (old(FIRST), old(TEST_AB))
    github.adopt(*existing)
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert report.failed == [f"範例「{FIRST}」沒清除完：boom"]
    assert github.events == [("close", f"E_{TEST_AB}", "NOT_PLANNED"), ("remove", f"EI_{TEST_AB}"), ("sleep", 5)]
    assert github.issues[f"E_{FIRST}"]["state"] == "OPEN" and f"EI_{FIRST}" in github.items  # 沒關成：後面的步驟跳過
    assert report.changed == [f"已把範例「{TEST_AB}」移出看板並關閉"]
    assert report.exit_code() == 1


def test_a_removal_refused_in_the_check_is_reported_once_and_not_tried_again():
    existing = (old(FIRST),)
    github = Github(auto_add_workflow=True)
    github.adopt(*existing)
    github.refuse["deleteProjectV2Item"] = lambda spec: "boom" if "#" in spec["itemId"] else None  # 只拒絕加回來的新項目
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert report.failed == [f"範例「{FIRST}」沒清除完：boom"]
    assert report.manual == [NOT_DELETED]  # 失敗那一行已經交代了，不再多寫一行「又被加回來」
    assert [event for event in github.events if event[0] == "sleep"] == [("sleep", 5)]  # 沒有別的要確認了：不再等、不再讀
    assert len([call for call in fake.calls if call[1] == "nodes"]) == 1
    assert report.exit_code() == 1


def test_an_issue_that_is_also_on_another_board_is_only_removed_from_this_one():
    existing = (old(FIRST),)
    github = Github(auto_add_workflow=True)
    github.adopt(*existing)
    github.elsewhere[f"E_{FIRST}"] = "PVTI_other_board"  # 同一張也在別的看板上；別的看板的項目不是這支程式要動的
    report, fake = Report(), github.fake()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert [event[1] for event in github.events if event[0] == "remove"] == [f"EI_{FIRST}", f"PVTI_E_{FIRST}#1"]
    assert github.items == {} and report.failed == [] and report.manual == [NOT_DELETED]


def test_clear_reports_it_when_the_check_after_the_pause_cannot_be_read():
    existing = (old(FIRST),)
    github = Github()
    github.adopt(*existing)
    fake = github.fake()

    def refuse(query, variables):
        raise GhError("Resource not accessible")

    fake.graphql_handlers["nodes"] = refuse
    report = Report()

    clear(fake, make_ctx(existing=existing), DEMO, report, False, sleep=github.nap)

    assert report.changed == [f"已把範例「{FIRST}」移出看板並關閉"]  # 前面做完的照實記著
    assert report.failed == ["讀不到範例現在還在不在看板上，沒辦法確認有沒有被加回來：Resource not accessible"]
    assert report.manual == [NOT_DELETED]
    assert report.exit_code() == 1


def test_clear_says_so_when_there_is_nothing_with_the_label():
    report, fake = Report(), FakeGh()

    clear(fake, make_ctx(), DEMO, report, False)

    assert fake.calls == []
    assert report.kept == ["沒有找到帶「範例」標籤的工作項目，沒有東西要清除"]
    assert report.manual == [NOT_DELETED]


# ================================================================ read_seed_context：其他情形


def make_state(*, status=True, quarter=True):
    fields = {}
    if status:
        options = (("S_1", "待辦事項", "GRAY", ""), ("S_2", "進行中", "BLUE", ""))
        fields["Status"] = FieldState(STATUS_FIELD_ID, "Status", "SINGLE_SELECT", options)
    if quarter:
        fields[CFG.quarter_field.name] = FieldState(QUARTER_FIELD_ID, CFG.quarter_field.name, "ITERATION")
    return ProjectState(
        id=PROJECT,
        number=1,
        url=f"https://github.com/orgs/{CFG.org}/projects/1",
        title=CFG.project.title,
        short_description="",
        readme="",
        fields=fields,
        views=(),
        status_counts={},
    )


def test_read_seed_context_from_the_fake_org_matches_a_hand_built_one():
    github = Github()
    run_seed(github, demo=only(WEEKLY))

    ctx = read_seed_context(github.fake(), CFG, DEMO, make_state())

    assert ctx.existing == (ExistingIssue("I_1", 1, WEEKLY, True, None, "PVTI_I_1"),)
    assert ctx.fields == make_ctx().fields and ctx.field_options == make_ctx().field_options
    assert ctx.iterations == make_ctx().iterations and ctx.issue_types == make_ctx().issue_types
    assert ctx.labels["範例"] == "L_範例"


def test_read_seed_context_without_a_quarter_field_does_not_read_one():
    github = Github()
    fake = github.fake()

    ctx = read_seed_context(fake, CFG, DEMO, make_state(quarter=False))

    assert ctx.quarter_field_id is None and ctx.iterations == {}
    assert [call[1] for call in fake.calls] == ["viewer"]


@pytest.mark.parametrize(
    "break_it, expected",
    [
        pytest.param(lambda data: data.update(repository=None), CFG.repo, id="no-repository"),
        pytest.param(lambda data: data.update(organization=None), CFG.org, id="no-organization"),
        pytest.param(lambda data: data.update(viewer=None), "帳號", id="no-viewer"),
        pytest.param(
            lambda data: data["repository"]["issues"]["pageInfo"].update(hasNextPage=True), "100", id="too-many-issues"
        ),
    ],
)
def test_read_seed_context_raises_when_it_cannot_be_trusted(break_it, expected):
    github = Github()
    read = github.fake().graphql_handlers["viewer"]

    def broken(query, variables):
        data = read(query, variables)
        break_it(data)
        return data

    fake = FakeGh(graphql_handlers={"viewer": broken})

    with pytest.raises(GhError) as info:
        read_seed_context(fake, CFG, DEMO, make_state())

    assert expected in str(info.value) and "\n" not in str(info.value)


def test_read_seed_context_raises_when_the_board_has_no_status_field():
    fake = FakeGh()

    with pytest.raises(GhError) as info:
        read_seed_context(fake, CFG, DEMO, make_state(status=False))

    assert "Status" in str(info.value)
    assert fake.calls == []


def test_read_seed_context_raises_when_github_refuses_the_read():
    def refuse(query, variables):
        raise GhError("Resource not accessible by personal access token")

    with pytest.raises(GhError, match="Resource not accessible"):
        read_seed_context(FakeGh(graphql_handlers={"viewer": refuse}), CFG, DEMO, make_state())


# ================================================================ seed_demo.main


def test_main_dry_run_prints_the_notice_first_and_writes_nothing():
    github = Github(demo_label=False)
    fake = github.fake()

    code, text = run_main(["--dry-run"], fake)

    assert code == 0
    assert text.splitlines()[0] == DRY_RUN_NOTICE
    assert fake.mutations == []
    assert "（試跑）會建立標籤「範例」" in text
    assert all(f"（試跑）會建立範例「{title}」" in text for title in TITLES)


def test_main_seeds_reruns_without_duplicates_and_clears_idempotently():
    github = Github(demo_label=False)
    other_issue, other_item = github.add_unrelated_issue()  # repo 裡本來就有的一張，沒有範例標籤
    fake = github.fake()

    code, text = run_main([], fake)
    assert code == 0, text
    assert [issue["title"] for issue in github.issues.values()][1:] == TITLES
    assert "已建立標籤「範例」" in text
    assert any(event[0] == "comment" and "進度更新 11/29" in event[2] for event in github.events)  # today 有帶進去
    writes = len(fake.mutations)

    code, text = run_main([], fake)  # 再跑一次：全部本來就有，什麼都不寫
    assert code == 0 and len(fake.mutations) == writes
    assert f"範例本來就有：{'、'.join(TITLES)}" in text
    assert len(github.issues) == 15

    code, text = run_main(["--clear", "--dry-run"], fake)  # 試跑清除：只列出會做什麼
    assert code == 0 and len(fake.mutations) == writes
    assert text.splitlines()[0] == DRY_RUN_NOTICE
    assert f"（試跑）會把範例「{FIRST}」移出看板並關閉" in text
    assert github.items and all(issue["state"] == "OPEN" for issue in github.issues.values() if issue["title"] == FIRST)

    code, text = run_main(["--clear"], fake)  # 清除：全部移出看板，還開著的關閉
    assert code == 0, text
    assert list(github.items) == [other_item]  # 範例全部移出看板，別人的那一張還在
    assert [issue["state"] for issue in github.issues.values()] == ["OPEN"] + ["CLOSED"] * 14
    assert len(github.issues) == 15  # 沒有刪除任何一張
    assert github.issues[other_issue]["state"] == "OPEN"
    assert NOT_DELETED in text
    writes = len(fake.mutations)

    code, text = run_main(["--clear"], fake)  # 再清一次：什麼都不做
    assert code == 0 and len(fake.mutations) == writes
    assert "範例本來就已經移出看板並關閉" in text

    touched = {event[1] for event in github.events if event[0] in ("remove", "close")}
    assert other_issue not in touched and other_item not in touched  # 沒有範例標籤的那一張，從頭到尾沒被動過
    removed_at = {event[1]: index for index, event in enumerate(github.events) if event[0] == "remove"}
    cleared = [
        (index, event) for index, event in enumerate(github.events) if event[0] == "close" and event[2] == "NOT_PLANNED"
    ]
    assert len(cleared) == 11 and len(removed_at) == 14  # 14 個移出看板；其中還開著的 11 個也關閉（另外 3 個本來就完成了）
    for index, event in cleared:
        assert index < removed_at[f"PVTI_{event[1]}"]  # 先關閉、再移出看板


def test_main_clear_leaves_nothing_on_the_board_even_when_the_board_adds_closed_issues_back(monkeypatch):
    github = Github(demo_label=False)
    fake = github.fake()
    code, text = run_main([], fake)
    assert code == 0, text
    github.auto_add_workflow = True
    # main 不收 sleep：把 clear 預設的等法換成假組織的 nap，等幾秒之後看板的流程才會把關閉過的加回來
    monkeypatch.setitem(seed_module.clear.__kwdefaults__, "sleep", github.nap)

    code, text = run_main(["--clear"], fake)

    assert code == 0, text
    assert github.items == {}  # 範例全部不在看板上
    assert [issue["state"] for issue in github.issues.values()] == ["CLOSED"] * 14
    assert len([event for event in github.events if event[0] == "auto-add"]) == 11  # 看板的流程加回來過 11 張
    assert [event for event in github.events if event[0] == "sleep"] == [("sleep", 5)] * 2
    assert "又被加回來" not in text and NOT_DELETED in text
    writes = len(fake.mutations)

    code, text = run_main(["--clear"], fake)  # 再清一次：什麼都不寫、不再等
    assert code == 0 and len(fake.mutations) == writes
    assert [event for event in github.events if event[0] == "sleep"] == [("sleep", 5)] * 2


def test_main_clear_leaves_a_colleagues_issue_with_the_label_alone_and_says_so():
    github = Github(demo_label=False)
    fake = github.fake()
    code, text = run_main([], fake)
    assert code == 0, text
    colleague, colleague_item = github.add_unrelated_issue(labelled=True)  # 同事自己貼了「範例」標籤的一張

    code, text = run_main(["--clear"], fake)

    assert code == 0, text
    assert github.issues[colleague]["state"] == "OPEN" and list(github.items) == [colleague_item]  # 它還開著、還在看板上
    assert "這些工作項目有「範例」標籤，但不是範例資料，沒有動：別人的工作項目" in text
    touched = {event[1] for event in github.events if event[0] in ("close", "remove")}
    assert colleague not in touched and colleague_item not in touched


def test_main_counts_the_days_from_the_given_today():
    github = Github()
    fake = github.fake()

    code, _ = run_main([], fake, today=date(2027, 1, 2))  # 不是電腦今天的日期：每個日期都要照給的這一天算

    assert code == 0
    first = graphql_inputs(fake, "createIssue")[0]["issueFields"]
    assert {"fieldId": "IF_開始日", "dateValue": "2026-12-23"} in first
    assert {"fieldId": "IF_截止日", "dateValue": "2027-01-14"} in first
    assert {"fieldId": "IF_近況", "textValue": "01/02 手機版 Wireframe 進行中／下週給設計確認"} in first
    assert sets(github, QUARTER_FIELD_ID)[0] == ("PVTI_I_1", {"iterationId": "IT_2027 Q1"})  # 截止日換了，季度跟著換


def test_main_returns_1_when_something_could_not_be_done():
    github = Github()
    github.refuse["createIssue"] = lambda spec: "boom" if spec["title"] == TEST_AB else None

    code, text = run_main([], github.fake())

    assert code == 1
    assert f"範例「{TEST_AB}」沒做完：boom" in text


def test_main_returns_2_when_the_config_is_broken(tmp_path):
    bad = tmp_path / "board-config.json"
    bad.write_text("{ 這不是 JSON", encoding="utf-8")
    fake = FakeGh()

    code, text = run_main(["--config", str(bad)], fake)

    assert code == 2 and "設定檔" in text and "\n" not in text
    assert fake.calls == []


def test_main_returns_2_when_the_board_is_missing():
    no_boards = {"organization": {"projectsV2": {"nodes": []}}}
    fake = FakeGh(graphql_handlers={"organization": lambda query, variables: no_boards})

    code, text = run_main([], fake)

    assert code == 2 and CFG.project.title in text and "\n" not in text
    assert fake.mutations == []


def test_main_returns_2_when_github_cannot_be_read():
    def refuse(query, variables):
        raise GhError("Resource not accessible")

    fake = FakeGh(graphql_handlers={"organization": refuse})
    code, text = run_main([], fake)
    assert code == 2 and "Resource not accessible" in text and "\n" not in text and fake.mutations == []

    github = Github()
    fake = github.fake()
    fake.graphql_handlers["viewer"] = refuse  # 看板讀得到，放範例要用的資料讀不到
    code, text = run_main([], fake)
    assert code == 2 and "Resource not accessible" in text and "\n" not in text and fake.mutations == []


def test_script_help_exits_zero_without_touching_github(monkeypatch, capsys):
    """直接執行這支程式（__main__）：--help 印用法就結束，結束碼 0；不會呼叫 gh（測試裡呼叫 gh 會直接紅）。"""
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", "--help"])

    with pytest.raises(SystemExit) as info:
        runpy.run_path(str(ROOT / "seed_demo.py"), run_name="__main__")

    assert info.value.code == 0
    out = capsys.readouterr().out
    assert all(option in out for option in ("--dry-run", "--clear", "--config", "--data"))
