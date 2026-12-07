"""kanban.project 的測試：讀看板現況、狀態、季度、Issue field 連結、看板說明。

全程用 FakeGh（假的 GitHub），不呼叫真的 gh。
"""
from pathlib import Path

import pytest

from kanban.config import load_config
from kanban.gh import GhError
from kanban.project import (
    FieldState,
    ViewState,
    ensure_issue_fields,
    ensure_issue_types,
    ensure_project,
    ensure_project_meta,
    ensure_quarters,
    ensure_status,
    org_id,
    read_project,
    repo_id,
)
from kanban.report import Report
from tests.fake_gh import FakeGh

CFG = load_config(Path(__file__).resolve().parent.parent / "board-config.json")
ORG = CFG.org
TITLE = CFG.project.title


# ---------------------------------------------------------------- 假的 GitHub：照 GitHub 真正回的樣子排好看板


def option(option_id, name, color="GRAY", description=""):
    return {"id": option_id, "name": name, "color": color, "description": description}


def field_node(field_id, name, data_type, options=None):
    node = {"id": field_id, "name": name, "dataType": data_type}
    if options is not None:
        node["options"] = options
    return node


# 現在真看板的樣子：Status 是 GitHub 預設的三個選項。
DEFAULT_STATUS = [
    option("S_TODO", "Todo", "GREEN"),
    option("S_PROG", "In Progress", "YELLOW"),
    option("S_DONE", "Done", "PURPLE"),
]
# 跟設定檔一模一樣的六個狀態選項（建置跑完之後的樣子）。
CONFIG_STATUS = [option(f"S{n}", spec.name, spec.color, spec.description) for n, spec in enumerate(CFG.statuses)]


def board_fields(status_options=None, extra=()):
    """真看板現有的欄位：內建欄位，加上已經連好的三個 Issue field（優先級、開始日、截止日）。"""
    return [
        field_node("F_TITLE", "Title", "TITLE"),
        field_node("F_ASSIGNEES", "Assignees", "ASSIGNEES"),
        field_node("F_STATUS", "Status", "SINGLE_SELECT", DEFAULT_STATUS if status_options is None else status_options),
        field_node("F_LABELS", "Labels", "LABELS"),
        field_node("F_SUBS", "Sub-issues progress", "SUB_ISSUES_PROGRESS"),
        field_node("F_UPDATED", "Updated", "UPDATED"),
        field_node("F_PRIORITY", "優先級", "SINGLE_SELECT", [option("PR_1", "緊急", "RED"), option("PR_2", "高", "ORANGE")]),
        field_node("F_START", "開始日", "DATE"),
        field_node("F_DUE", "截止日", "DATE"),
        *extra,
    ]


def view_node(view_id, number, name, layout, filter_text, field_names):
    return {
        "id": view_id,
        "number": number,
        "name": name,
        "layout": layout,
        "filter": filter_text,
        "fields": {"nodes": [{"name": field_name} for field_name in field_names]},
    }


def board(
    number=1, title=TITLE, fields=None, views=None, cards=(), more_cards=False, short_description=None, readme=None
):
    """GitHub 回的一個看板。cards 是每張卡片的狀態名稱（None 代表那張卡片還沒有狀態）。"""
    default_views = [view_node("V_1", 1, "View 1", "TABLE_LAYOUT", None, ["Title", "Assignees", "Status"])]
    return {
        "id": f"P_{number}",
        "number": number,
        "url": f"https://github.com/orgs/{ORG}/projects/{number}",
        "title": title,
        "shortDescription": short_description,
        "readme": readme,
        "fields": {"nodes": board_fields() if fields is None else fields},
        "views": {"nodes": default_views if views is None else views},
        "items": {
            "pageInfo": {"hasNextPage": more_cards},
            "nodes": [{"fieldValueByName": {"name": status} if status else None} for status in cards],
        },
    }


# 組織裡已經建好的六個 Issue field。
ORG_ISSUE_FIELDS = [
    {"id": "IF_GROUP", "name": "組別"},
    {"id": "IF_PRIORITY", "name": "優先級"},
    {"id": "IF_START", "name": "開始日"},
    {"id": "IF_DUE", "name": "截止日"},
    {"id": "IF_NOTE", "name": "近況"},
    {"id": "IF_EFFORT", "name": "工作量"},
]


# 組織裡現在的 Issue type：設定檔要的四個都啟用，另外有一個沒啟用、設定檔沒列的 Bug。
ORG_ISSUE_TYPES = [
    {"name": "任務", "isEnabled": True},
    {"name": "專案", "isEnabled": True},
    {"name": "例行", "isEnabled": True},
    {"name": "子任務", "isEnabled": True},
    {"name": "Bug", "isEnabled": False},
]


def make_fake(boards=None, org_issue_fields=None, issue_types=None, **handlers):
    """假的 GitHub：一個組織、幾個看板、組織的 Issue field 與 Issue type；每個 mutation 回一個看起來真的回應。

    要換掉哪個回答，用關鍵字參數傳 handler（例：updateProjectV2Field=...）。
    org_issue_fields、issue_types 給一個例外物件，就是查那一項時丟那個例外。
    """
    boards = [board()] if boards is None else boards
    issue_fields = ORG_ISSUE_FIELDS if org_issue_fields is None else org_issue_fields
    org_types = ORG_ISSUE_TYPES if issue_types is None else issue_types

    def organization(query, variables):
        # organization 底下有四種查詢（看板、Issue field、Issue type、組織 id），照查詢內容分開回答。
        if "projectsV2" in query:
            return {"organization": {"projectsV2": {"nodes": boards}}}
        if "issueTypes" in query:
            if isinstance(org_types, Exception):
                raise org_types
            return {"organization": {"issueTypes": {"nodes": org_types}}}
        if "issueFields" in query:
            if isinstance(issue_fields, Exception):
                raise issue_fields
            return {"organization": {"issueFields": {"nodes": issue_fields}}}
        return {"organization": {"id": "O_1"}}

    base = {
        "organization": organization,
        "repository": lambda query, variables: {"repository": {"id": "R_1"}},
        "createProjectV2": lambda query, variables: {"createProjectV2": {"projectV2": {"id": "P_1"}}},
        "updateProjectV2Field": lambda query, variables: {
            "updateProjectV2Field": {"projectV2Field": {"id": "F_STATUS"}}
        },
        "createProjectV2Field": lambda query, variables: {
            "createProjectV2Field": {"projectV2Field": {"id": "F_NEW", "name": "季度"}}
        },
        "createProjectV2IssueField": lambda query, variables: {"createProjectV2IssueField": {"clientMutationId": None}},
        "updateProjectV2": lambda query, variables: {"updateProjectV2": {"projectV2": {"id": "P_1"}}},
    }
    return FakeGh(graphql_handlers={**base, **handlers})


def sent(fake, field_name):
    """送給 GitHub 的某一種 GraphQL，每一次的變數（照送出順序）。"""
    return [call[3] for call in fake.calls if call[0] == "graphql" and call[1] == field_name]


def read(fake):
    """讀回假看板的現況（看板一定要在）。"""
    state = read_project(fake, ORG, TITLE)
    assert state is not None
    return state


def refuse(query, variables):
    raise GhError("Resource not accessible")


# ---------------------------------------------------------------- 讀現況：read_project、org_id、repo_id


def test_read_project_parses_the_board():
    raw = board(
        cards=["Todo", None, "Todo", "In Progress"],
        short_description="一句話說明",
        readme="# 看板說明",
    )
    raw["items"]["nodes"].append(None)  # GitHub 偶爾回空節點：略過，不當掉
    raw["views"]["nodes"][0]["fields"]["nodes"].append({})
    fake = make_fake([raw])

    state = read_project(fake, ORG, TITLE)

    assert state is not None
    assert (state.id, state.number, state.title) == ("P_1", 1, TITLE)
    assert state.url == f"https://github.com/orgs/{ORG}/projects/1"
    assert (state.short_description, state.readme) == ("一句話說明", "# 看板說明")
    assert list(state.fields) == [
        "Title",
        "Assignees",
        "Status",
        "Labels",
        "Sub-issues progress",
        "Updated",
        "優先級",
        "開始日",
        "截止日",
    ]
    assert state.fields["Title"] == FieldState("F_TITLE", "Title", "TITLE", ())
    # 單選欄位把選項的 id、名稱、顏色、說明一起讀進來，比對現況時才分得出顏色與說明有沒有一樣
    assert state.fields["Status"] == FieldState(
        "F_STATUS",
        "Status",
        "SINGLE_SELECT",
        (("S_TODO", "Todo", "GREEN", ""), ("S_PROG", "In Progress", "YELLOW", ""), ("S_DONE", "Done", "PURPLE", "")),
    )
    # 分頁：layout 照 GitHub 回的值，沒有篩選是 None，欄位名照 GitHub 的順序
    assert state.views == (ViewState("V_1", 1, "View 1", "TABLE_LAYOUT", None, ("Title", "Assignees", "Status")),)
    # 只算有狀態的卡片；沒有狀態的那張略過
    assert state.status_counts == {"Todo": 2, "In Progress": 1}
    assert state.items_truncated is False
    assert sent(fake, "organization")[0]["org"] == ORG


def test_read_project_null_description_and_readme_become_empty_strings():
    state = read(make_fake([board(short_description=None, readme=None)]))
    assert state.short_description == ""
    assert state.readme == ""


def test_read_project_returns_none_when_no_board_has_the_title():
    assert read_project(make_fake([board(title="別的看板")]), ORG, TITLE) is None
    assert read_project(make_fake([]), ORG, TITLE) is None


def test_read_project_finds_by_title_and_takes_the_smallest_number_among_duplicates():
    boards = [board(number=7), board(number=2, title="別的看板"), board(number=3)]
    assert read(make_fake(boards)).number == 3


def test_read_project_flags_when_there_are_more_cards_than_it_read():
    assert read(make_fake([board(cards=["Todo"], more_cards=True)])).items_truncated is True


def test_unknown_org_is_a_plain_gh_error():
    fake = make_fake(organization=lambda query, variables: {"organization": None})
    with pytest.raises(GhError, match=ORG):
        read_project(fake, ORG, TITLE)
    with pytest.raises(GhError, match=ORG):
        org_id(fake, ORG)


def test_org_id_and_repo_id():
    fake = make_fake()
    assert org_id(fake, ORG) == "O_1"
    assert repo_id(fake, ORG, CFG.repo) == "R_1"
    assert sent(fake, "repository") == [{"org": ORG, "repo": CFG.repo}]


def test_unknown_repo_is_a_plain_gh_error():
    fake = make_fake(repository=lambda query, variables: {"repository": None})
    with pytest.raises(GhError, match=CFG.repo):
        repo_id(fake, ORG, CFG.repo)


# ---------------------------------------------------------------- ensure_project


@pytest.mark.parametrize("dry", [False, True])
def test_ensure_project_keeps_an_existing_board(dry):
    fake = make_fake()
    report = Report()
    state = ensure_project(fake, CFG, report, dry)
    assert state is not None and state.number == 1
    assert fake.mutations == []
    assert len(report.kept) == 1 and TITLE in report.kept[0]


def test_ensure_project_creates_the_board_when_missing_and_reads_it_back():
    boards = []

    def create(query, variables):
        boards.append(board())
        return {"createProjectV2": {"projectV2": {"id": "P_1"}}}

    fake = make_fake(boards, createProjectV2=create)
    report = Report()
    state = ensure_project(fake, CFG, report, False)
    assert state is not None and (state.id, state.title) == ("P_1", TITLE)
    assert sent(fake, "createProjectV2") == [{"input": {"ownerId": "O_1", "title": TITLE, "repositoryId": "R_1"}}]
    assert [call[1] for call in fake.mutations] == ["createProjectV2"]
    assert len(report.created) == 1 and TITLE in report.created[0]


def test_ensure_project_dry_run_when_missing_returns_none():
    fake = make_fake([])
    report = Report()
    assert ensure_project(fake, CFG, report, True) is None
    assert fake.mutations == []
    assert report.created == [f"（試跑）會建立看板「{TITLE}」"]


def test_ensure_project_lets_a_github_refusal_through():
    """沒有看板後面的步驟都沒法做，所以建立被拒絕時 GhError 照丟，由主程式決定怎麼收尾。"""
    fake = make_fake([], createProjectV2=refuse)
    with pytest.raises(GhError, match="Resource not accessible"):
        ensure_project(fake, CFG, Report(), False)


def test_ensure_project_raises_when_the_new_board_cannot_be_read_back():
    fake = make_fake([])  # createProjectV2 回成功，但看板列表裡還是沒有它
    with pytest.raises(GhError, match=TITLE):
        ensure_project(fake, CFG, Report(), False)


# ---------------------------------------------------------------- ensure_status


def test_status_replaced_when_unused():
    fake = make_fake([board(cards=[None, None])])  # 兩張卡片都還沒有狀態，Todo／In Progress／Done 都沒人用
    report = Report()
    ensure_status(fake, CFG, read(fake), report, False)

    (variables,) = sent(fake, "updateProjectV2Field")
    assert variables["input"]["fieldId"] == "F_STATUS"
    options = variables["input"]["singleSelectOptions"]
    assert [o["name"] for o in options] == [spec.name for spec in CFG.statuses]
    assert len(options) == 7
    assert [o["color"] for o in options] == [spec.color for spec in CFG.statuses]
    assert [o["description"] for o in options] == [spec.description for spec in CFG.statuses]
    assert all("id" not in o for o in options)  # 舊的三個名字都不在新名單裡，沒有 id 可以帶
    assert len(report.changed) == 1 and report.failed == []


def test_status_keeps_ids_for_same_names():
    old = [
        option("A", "待辦事項", "GREEN", "舊說明"),
        option("S_PROG", "In Progress", "YELLOW"),
        option("D", "已完成", "PURPLE"),
    ]
    fake = make_fake([board(fields=board_fields(status_options=old))])
    ensure_status(fake, CFG, read(fake), Report(), False)

    (variables,) = sent(fake, "updateProjectV2Field")
    options = variables["input"]["singleSelectOptions"]
    first = CFG.statuses[0]
    # 同名的舊選項原地更新（帶原本的 id）：卡片上已經選的狀態不會掉
    assert options[0] == {"id": "A", "name": first.name, "color": first.color, "description": first.description}
    assert [o.get("id") for o in options] == ["A", None, None, None, "D", None, None]


def test_status_adds_pending_confirmation_and_keeps_every_old_id():
    """看板上已經是舊的六個選項（各有 id，每個狀態上都有卡片）：加「待確認」時，六個舊選項都帶原本的 id，卡片上選的狀態一張都不會掉；
    只有「待確認」是新的、沒有 id；沒有任何選項被拿掉，所以不會被擋下來。"""
    old = [
        option("S_TODO", "待辦事項", "GRAY", "排好了，還沒開始"),
        option("S_PROG", "進行中", "BLUE", "正在做"),
        option("S_WAIT", "等待中", "ORANGE", "卡住了，在等別人回覆、審核或資料"),
        option("S_DONE", "已完成", "PURPLE", "做完並交付"),
        option("S_HOLD", "已暫停", "YELLOW", "先停下，之後可能再做"),
        option("S_DROP", "已取消", "RED", "不做了"),
    ]
    cards = ["待辦事項", "進行中", "等待中", "已完成", "已暫停", "已取消"]
    fake = make_fake([board(fields=board_fields(status_options=old), cards=cards)])
    report = Report()
    ensure_status(fake, CFG, read(fake), report, False)

    (variables,) = sent(fake, "updateProjectV2Field")
    options = variables["input"]["singleSelectOptions"]
    assert [o["name"] for o in options] == ["待辦事項", "進行中", "等待中", "待確認", "已完成", "已暫停", "已取消"]  # 照設定檔七個的順序
    assert {o["name"]: o.get("id") for o in options} == {
        "待辦事項": "S_TODO",
        "進行中": "S_PROG",
        "等待中": "S_WAIT",
        "待確認": None,
        "已完成": "S_DONE",
        "已暫停": "S_HOLD",
        "已取消": "S_DROP",
    }
    pending = options[3]
    assert (pending["color"], pending["description"]) == ("GREEN", "做完交付了，等提出的人確認")
    assert len(report.changed) == 1 and report.failed == []  # 沒有被擋


@pytest.mark.parametrize("dry", [False, True])
def test_status_refuses_when_removed_option_in_use(dry):
    fake = make_fake([board(cards=["Todo", "Todo", None])])
    state = read(fake)
    assert state.status_counts == {"Todo": 2}
    report = Report()
    ensure_status(fake, CFG, state, report, dry)

    assert sent(fake, "updateProjectV2Field") == []
    assert fake.mutations == []
    assert report.changed == []
    assert len(report.failed) == 1
    assert "「Todo」有 2 張卡片" in report.failed[0]  # 寫出哪個選項有幾張卡片


def test_status_refuses_and_lists_every_option_still_in_use():
    fake = make_fake([board(cards=["Todo", "Done", "Done", "Done"])])
    report = Report()
    ensure_status(fake, CFG, read(fake), report, False)
    assert fake.mutations == []
    assert len(report.failed) == 1
    assert "「Todo」有 1 張卡片" in report.failed[0]
    assert "「Done」有 3 張卡片" in report.failed[0]
    assert "In Progress" not in report.failed[0]  # 沒人用的不用提


def test_status_removal_refused_when_the_card_list_is_cut_off():
    """卡片比一次讀得到的多：沒辦法確定要拿掉的選項有沒有人用，寧可不動。"""
    fake = make_fake([board(cards=[None], more_cards=True)])
    report = Report()
    ensure_status(fake, CFG, read(fake), report, False)
    assert fake.mutations == []
    assert len(report.failed) == 1 and "Todo" in report.failed[0]


def test_status_update_still_allowed_when_cut_off_but_nothing_is_removed():
    options = [dict(o) for o in CONFIG_STATUS]
    options[0]["color"] = "RED"  # 只有顏色不同，沒有任何選項會被拿掉
    fake = make_fake([board(fields=board_fields(status_options=options), cards=["待辦事項"], more_cards=True)])
    ensure_status(fake, CFG, read(fake), Report(), False)
    assert len(sent(fake, "updateProjectV2Field")) == 1


def test_status_kept_when_identical():
    fake = make_fake([board(fields=board_fields(status_options=CONFIG_STATUS))])
    report = Report()
    ensure_status(fake, CFG, read(fake), report, False)
    assert fake.mutations == []
    assert len(report.kept) == 1
    assert report.changed == [] and report.failed == []


@pytest.mark.parametrize("change", ["order", "color", "description"])
def test_status_updated_when_only_order_color_or_description_differs(change):
    options = [dict(o) for o in CONFIG_STATUS]
    if change == "order":
        options.reverse()
    elif change == "color":
        options[1]["color"] = "RED"
    else:
        options[2]["description"] = "舊說明"
    fake = make_fake([board(fields=board_fields(status_options=options))])
    report = Report()
    ensure_status(fake, CFG, read(fake), report, False)

    (variables,) = sent(fake, "updateProjectV2Field")
    sent_options = variables["input"]["singleSelectOptions"]
    ids = {o["name"]: o["id"] for o in CONFIG_STATUS}
    assert [o["name"] for o in sent_options] == [spec.name for spec in CFG.statuses]
    assert [o["id"] for o in sent_options] == [ids[spec.name] for spec in CFG.statuses]  # 名字都在：每個都帶原本的 id
    assert [o["color"] for o in sent_options] == [spec.color for spec in CFG.statuses]
    assert [o["description"] for o in sent_options] == [spec.description for spec in CFG.statuses]
    assert report.kept == [] and len(report.changed) == 1


def test_status_field_missing_is_reported():
    fields = [node for node in board_fields() if node["name"] != "Status"]
    fake = make_fake([board(fields=fields)])
    report = Report()
    ensure_status(fake, CFG, read(fake), report, False)
    assert fake.mutations == []
    assert len(report.failed) == 1 and "Status" in report.failed[0]


# ---------------------------------------------------------------- ensure_quarters


def test_quarters_created_with_exact_iterations():
    fake = make_fake()
    report = Report()
    ensure_quarters(fake, CFG, read(fake), report, False)

    (variables,) = sent(fake, "createProjectV2Field")
    payload = variables["input"]
    assert (payload["projectId"], payload["dataType"], payload["name"]) == ("P_1", "ITERATION", "季度")
    config = payload["iterationConfiguration"]
    assert config["startDate"] == "2026-10-01"
    assert config["duration"] == 92
    assert [(it["title"], it["startDate"], it["duration"]) for it in config["iterations"]] == [
        ("2026 Q4", "2026-10-01", 92),
        ("2027 Q1", "2027-01-01", 90),
        ("2027 Q2", "2027-04-01", 91),
        ("2027 Q3", "2027-07-01", 92),
        ("2027 Q4", "2027-10-01", 92),
    ]
    assert len(report.created) == 1 and "季度" in report.created[0]


def test_quarters_kept_when_present():
    quarter = field_node("F_QUARTER", "季度", "ITERATION")
    fake = make_fake([board(fields=board_fields(extra=[quarter]))])
    report = Report()
    ensure_quarters(fake, CFG, read(fake), report, False)
    assert fake.mutations == []
    assert len(report.kept) == 1 and "季度" in report.kept[0]
    assert report.created == []


# ---------------------------------------------------------------- ensure_issue_fields


def test_issue_fields_linked_only_missing():
    fake = make_fake()  # 看板已經有 優先級、開始日、截止日；組織有六個
    report = Report()
    ensure_issue_fields(fake, CFG, read(fake), report, False)

    # 只接缺的三個，照設定檔的順序，各帶對的 Issue field id
    assert sent(fake, "createProjectV2IssueField") == [
        {"projectId": "P_1", "issueFieldId": "IF_GROUP"},
        {"projectId": "P_1", "issueFieldId": "IF_NOTE"},
        {"projectId": "P_1", "issueFieldId": "IF_EFFORT"},
    ]
    assert len(fake.mutations) == 3
    assert len(report.created) == 3
    assert all(name in line for name, line in zip(["組別", "近況", "工作量"], report.created))
    assert report.failed == []
    assert len(report.kept) == 1  # 本來就在的三個，合成一條
    assert all(name in report.kept[0] for name in ("優先級", "開始日", "截止日"))


def test_missing_org_issue_field_reported():
    fields = [item for item in ORG_ISSUE_FIELDS if item["name"] != "組別"]
    fake = make_fake(org_issue_fields=fields)
    report = Report()
    ensure_issue_fields(fake, CFG, read(fake), report, False)

    # 組織沒有的「組別」記成沒做成並提示去哪裡建，其他缺的照接
    assert len(report.failed) == 1
    assert "組別" in report.failed[0]
    assert "組織還沒有 Issue field" in report.failed[0]
    assert "Planning" in report.failed[0]
    assert [v["issueFieldId"] for v in sent(fake, "createProjectV2IssueField")] == ["IF_NOTE", "IF_EFFORT"]


def test_missing_org_issue_fields_are_listed_together_in_one_line():
    fields = [item for item in ORG_ISSUE_FIELDS if item["name"] not in ("組別", "近況")]
    fake = make_fake(org_issue_fields=fields)
    report = Report()
    ensure_issue_fields(fake, CFG, read(fake), report, False)
    assert len(report.failed) == 1
    assert "組別、近況" in report.failed[0]


def test_issue_fields_org_not_queried_when_everything_is_already_on_the_board():
    extra = [field_node(f"X{n}", name, "TEXT") for n, name in enumerate(["組別", "近況", "工作量"])]
    fake = make_fake([board(fields=board_fields(extra=extra))])
    report = Report()
    ensure_issue_fields(fake, CFG, read(fake), report, False)
    assert fake.mutations == []
    assert not any("issueFields" in call[2] for call in fake.calls if call[0] == "graphql")
    assert len(report.kept) == 1 and report.created == [] and report.failed == []


def test_issue_field_lookup_failure_is_reported_and_does_not_raise():
    fake = make_fake(org_issue_fields=GhError("Resource not accessible"))
    report = Report()
    ensure_issue_fields(fake, CFG, read(fake), report, False)
    assert fake.mutations == []
    assert len(report.failed) == 1
    assert "Resource not accessible" in report.failed[0]
    assert "組別" in report.failed[0]


# ---------------------------------------------------------------- ensure_issue_types


def issue_types_of(fake):
    """送給 GitHub 的 Issue type 查詢：回傳 (變數, 查詢文字)。"""
    (call,) = [call for call in fake.calls if call[0] == "graphql" and "issueTypes" in call[2]]
    return call[3], call[2]


def test_issue_types_all_enabled_is_one_kept_line():
    fake = make_fake()  # 組織有設定檔列的四個，而且都啟用；另外有一個沒啟用的 Bug，設定檔沒列，不用管
    report = Report()

    ensure_issue_types(fake, CFG, report)

    assert fake.mutations == []
    assert len(report.kept) == 1 and all(name in report.kept[0] for name in CFG.issue_types)
    assert report.failed == [] and report.created == [] and report.changed == [] and report.manual == []
    variables, query = issue_types_of(fake)
    assert variables == {"org": ORG}
    assert "issueTypes" in query and "name" in query and "isEnabled" in query


def test_issue_types_missing_ones_are_failed_with_where_to_create_them():
    types = [item for item in ORG_ISSUE_TYPES if item["name"] not in ("專案", "例行")]
    fake = make_fake(issue_types=types)
    report = Report()

    ensure_issue_types(fake, CFG, report)

    assert fake.mutations == []
    (line,) = report.failed  # 缺的合成一行
    assert "專案、例行" in line and "還沒有" in line
    assert "請先到組織設定 → Planning → Issue types 建立或啟用" in line
    assert "任務" not in line and "子任務" not in line  # 沒問題的不用提
    assert report.kept == []


def test_issue_types_disabled_ones_are_failed_too():
    types = [dict(item, isEnabled=False) if item["name"] == "子任務" else item for item in ORG_ISSUE_TYPES]
    fake = make_fake(issue_types=types)
    report = Report()

    ensure_issue_types(fake, CFG, report)

    (line,) = report.failed
    assert "子任務" in line and "沒啟用" in line
    assert "請先到組織設定 → Planning → Issue types 建立或啟用" in line
    assert "專案" not in line
    assert report.kept == []


def test_issue_types_missing_and_disabled_are_reported_in_one_line():
    types = [dict(item, isEnabled=False) if item["name"] == "任務" else item for item in ORG_ISSUE_TYPES]
    types = [item for item in types if item["name"] != "例行"]
    fake = make_fake(issue_types=types)
    report = Report()

    ensure_issue_types(fake, CFG, report)

    (line,) = report.failed
    assert "例行" in line and "任務" in line and line.count("請先到組織設定") == 1


def test_issue_types_lookup_failure_is_failed_and_does_not_raise():
    fake = make_fake(issue_types=GhError("Resource not accessible"))
    report = Report()

    ensure_issue_types(fake, CFG, report)

    assert fake.mutations == []
    (line,) = report.failed
    assert "Resource not accessible" in line and "Issue type" in line
    assert report.kept == []


def test_issue_types_unknown_org_is_failed_and_does_not_raise():
    fake = make_fake(organization=lambda query, variables: {"organization": None})
    report = Report()
    ensure_issue_types(fake, CFG, report)
    assert len(report.failed) == 1 and ORG in report.failed[0]


# ---------------------------------------------------------------- ensure_project_meta


def test_project_meta_empty_values_are_set_even_without_the_flag():
    """看板剛建好，簡短說明與 README 都還是空的：第一次跑就設上去，一次送出。"""
    fake = make_fake([board(short_description=None, readme=None)])
    report = Report()
    ensure_project_meta(fake, read(fake), "新說明", "# 新", report, False)
    assert sent(fake, "updateProjectV2") == [
        {"input": {"projectId": "P_1", "shortDescription": "新說明", "readme": "# 新"}}
    ]
    assert len(fake.mutations) == 1
    assert len(report.changed) == 1 and "簡短說明" in report.changed[0] and "README" in report.changed[0]
    assert report.manual == [] and report.failed == []


def test_project_meta_whitespace_only_counts_as_empty():
    fake = make_fake([board(short_description="  ", readme="\n\n")])
    report = Report()
    ensure_project_meta(fake, read(fake), "新說明", "# 新", report, False)
    assert len(sent(fake, "updateProjectV2")) == 1 and report.manual == []


def test_project_meta_differing_values_are_left_alone_without_the_flag():
    """大家在網頁上改過看板的說明：預設一個字都不蓋，只提醒怎麼蓋。"""
    fake = make_fake([board(short_description="舊說明", readme="# 舊")])
    report = Report()

    ensure_project_meta(fake, read(fake), "新說明", "# 新", report, False)

    assert fake.mutations == []
    assert report.manual == [
        "看板的簡短說明跟設定檔不同，沒有覆蓋；要用設定檔蓋過去，請加 --update-files 再跑一次",
        "看板的 README 跟範本不同，沒有覆蓋；要用範本蓋過去，請加 --update-files 再跑一次",
    ]
    assert report.changed == [] and report.kept == [] and report.failed == []


def test_project_meta_differing_values_are_updated_in_one_call_with_the_flag():
    fake = make_fake([board(short_description="舊說明", readme="# 舊")])
    report = Report()

    ensure_project_meta(fake, read(fake), "新說明", "# 新", report, False, update_existing=True)

    assert sent(fake, "updateProjectV2") == [
        {"input": {"projectId": "P_1", "shortDescription": "新說明", "readme": "# 新"}}
    ]
    assert len(fake.mutations) == 1
    assert len(report.changed) == 1 and report.manual == []


def test_project_meta_only_the_attributes_that_need_setting_are_sent():
    # 簡短說明已經有別的內容、README 還是空的：沒旗標時只設 README，簡短說明提醒
    fake = make_fake([board(short_description="舊說明", readme=None)])
    report = Report()
    ensure_project_meta(fake, read(fake), "新說明", "# 新", report, False)
    assert sent(fake, "updateProjectV2") == [{"input": {"projectId": "P_1", "readme": "# 新"}}]
    assert len(report.changed) == 1 and "README" in report.changed[0] and "簡短說明" not in report.changed[0]
    assert len(report.manual) == 1 and "簡短說明" in report.manual[0] and "--update-files" in report.manual[0]

    # 簡短說明一樣、README 不一樣：加了旗標也只送 README
    fake = make_fake([board(short_description="新說明", readme="# 舊")])
    report = Report()
    ensure_project_meta(fake, read(fake), "新說明", "# 新", report, False, update_existing=True)
    assert sent(fake, "updateProjectV2") == [{"input": {"projectId": "P_1", "readme": "# 新"}}]
    assert len(report.kept) == 1 and "簡短說明" in report.kept[0] and "README" not in report.kept[0]


def test_project_meta_kept_when_same():
    fake = make_fake([board(short_description="說明", readme="# README")])
    report = Report()
    ensure_project_meta(fake, read(fake), "說明", "# README", report, False)
    assert fake.mutations == []
    assert len(report.kept) == 1 and "簡短說明" in report.kept[0] and "README" in report.kept[0]
    assert report.changed == [] and report.manual == []


@pytest.mark.parametrize("update_existing", [False, True], ids=["default", "update-files"])
def test_project_meta_line_ending_and_trailing_whitespace_differences_do_not_count(update_existing):
    """GitHub 存回來的 README 可能是 CRLF、結尾多一個換行：只差這些就是一樣，不提醒也不去蓋。"""
    fake = make_fake([board(short_description="說明  ", readme="# 標題\r\n內容\r\n\r\n")])
    report = Report()
    ensure_project_meta(fake, read(fake), "說明", "# 標題\n內容", report, False, update_existing=update_existing)
    assert fake.mutations == []
    assert len(report.kept) == 1 and report.manual == [] and report.changed == []


def test_project_meta_null_on_github_counts_as_empty_text():
    fake = make_fake([board(short_description=None, readme=None)])
    report = Report()
    ensure_project_meta(fake, read(fake), "", "", report, False)
    assert fake.mutations == []
    assert len(report.kept) == 1


# ---------------------------------------------------------------- 試跑與寫入被拒絕


def test_dry_run_makes_no_mutations():
    fake = make_fake([board(short_description="舊說明")])
    state = read(fake)
    report = Report()
    ensure_status(fake, CFG, state, report, True)
    ensure_quarters(fake, CFG, state, report, True)
    ensure_issue_fields(fake, CFG, state, report, True)
    ensure_project_meta(fake, state, CFG.project.short_description, "# README", report, True)

    assert fake.mutations == []
    assert report.failed == []
    # 真跑會落在哪一類，試跑就記在哪一類；訊息開頭一律是（試跑）
    assert len(report.created) == 4  # 季度欄位，加上還沒接的組別、近況、工作量
    assert len(report.changed) == 2  # 狀態選項、看板說明（README 還是空的，真跑會設）
    assert all(line.startswith("（試跑）") for line in report.created + report.changed)
    assert "README" in report.changed[1] and "簡短說明" not in report.changed[1]
    # 簡短說明已經有別的內容，真跑不會蓋它，試跑也只提醒
    assert len(report.manual) == 1 and "簡短說明" in report.manual[0]


def test_dry_run_with_the_flag_previews_overwriting_the_description_too():
    fake = make_fake([board(short_description="舊說明", readme="# 舊")])
    report = Report()
    ensure_project_meta(fake, read(fake), "新說明", "# 新", report, True, update_existing=True)
    assert fake.mutations == []
    assert len(report.changed) == 1 and report.changed[0].startswith("（試跑）會更新看板說明")
    assert report.manual == []


WRITES = [
    ("updateProjectV2Field", lambda fake, state, report: ensure_status(fake, CFG, state, report, False)),
    ("createProjectV2Field", lambda fake, state, report: ensure_quarters(fake, CFG, state, report, False)),
    ("createProjectV2IssueField", lambda fake, state, report: ensure_issue_fields(fake, CFG, state, report, False)),
    ("updateProjectV2", lambda fake, state, report: ensure_project_meta(fake, state, "新說明", "# 新", report, False)),
]


@pytest.mark.parametrize("mutation, run", WRITES, ids=[name for name, _ in WRITES])
def test_rejected_write_is_reported_as_failed_and_does_not_raise(mutation, run):
    fake = make_fake(**{mutation: refuse})
    report = Report()
    run(fake, read(fake), report)
    assert report.created == [] and report.changed == []
    assert report.failed and "Resource not accessible" in report.failed[0]
