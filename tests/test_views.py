"""kanban.views 的測試：看板分頁（檢視）的建立與更新、網頁步驟清單。

全程用 FakeGh（假的 GitHub），不呼叫真的 gh；看板現況直接排成 ProjectState，不經過 GraphQL 的讀取。
"""
from dataclasses import replace
from pathlib import Path

import pytest

from kanban.config import load_config
from kanban.gh import GhError
from kanban.project import FieldState, ProjectState, ViewState
from kanban.report import Report
from kanban.views import _differences, ensure_views, manual_steps
from tests.fake_gh import FakeGh

CFG = load_config(Path(__file__).resolve().parent.parent / "board-config.json")
SPECS = {spec.name: spec for spec in CFG.views}
LIST = SPECS["部門｜列表"]
LAYOUT = {"BOARD": "BOARD_LAYOUT", "TABLE": "TABLE_LAYOUT", "ROADMAP": "ROADMAP_LAYOUT"}
LAST_STEP = "每個分頁設好後按「Save changes」存成大家的預設。"
FIRST_STEP = "以下只能在網頁上設定，程式檢查不到；已經做過的不用再做。"


# ---------------------------------------------------------------- 假的 GitHub：排好看板現況

# 看板上現有的欄位（內建欄位加上已經連好的 Issue field）；內建的 Updated、Closed 讀得到（真看板實測），沒有 Type。
FIELD_NAMES = [
    "Title",
    "Assignees",
    "Status",
    "優先級",
    "截止日",
    "近況",
    "Sub-issues progress",
    "Labels",
    "Updated",
    "Closed",
    "開始日",
    "組別",
]
FIELDS = {name: FieldState(f"F_{number}", name, "FIELD") for number, name in enumerate(FIELD_NAMES)}

# 新看板一開始就有的那個分頁。
DEFAULT_VIEW = ViewState("V_1", 1, "View 1", "TABLE_LAYOUT", None, ("Title", "Assignees", "Status"))


def ids_of(names):
    return [FIELDS[name].id for name in names]


def board_view(number, spec, **different):
    """看板上跟設定檔一模一樣的分頁；different 指定哪裡不一樣（name、layout、filter、field_names）。"""
    same = {
        "id": f"V_{number}",
        "number": number,
        "name": spec.name,
        "layout": LAYOUT[spec.layout],
        "filter": spec.filter,
        "field_names": spec.fields,
    }
    return ViewState(**{**same, **different})


def make_state(views=(DEFAULT_VIEW,), fields=FIELDS):
    return ProjectState(
        id="P_1",
        number=1,
        url="https://github.com/orgs/your-org/projects/1",
        title=CFG.project.title,
        short_description="",
        readme="",
        fields=dict(fields),
        views=tuple(views),
        status_counts={},
    )


def make_fake(**handlers):
    """假的 GitHub：建立分頁回一個新的 id（記在 fake.new_view_ids：分頁名稱 → id），更新分頁回它的 id。"""
    new_ids = {}

    def create(query, variables):
        name = variables["input"]["name"]
        new_ids[name] = f"V_NEW_{len(new_ids) + 1}"
        view = {"id": new_ids[name], "number": 100 + len(new_ids), "name": name}
        return {"createProjectV2View": {"projectV2View": view}}

    def update(query, variables):
        return {"updateProjectV2View": {"projectV2View": {"id": variables["input"]["viewId"]}}}

    fake = FakeGh(graphql_handlers={"createProjectV2View": create, "updateProjectV2View": update, **handlers})
    fake.new_view_ids = new_ids
    return fake


def run(cfg=CFG, views=(DEFAULT_VIEW,), *, dry=False, update_existing=False, fake=None, board=FIELDS):
    """跑一次 ensure_views，回傳 (fake, report)；board 是看板上現有的欄位（名稱 → FieldState）。"""
    fake = fake or make_fake()
    report = Report()
    ensure_views(fake, cfg, make_state(views, board), report, dry, update_existing=update_existing)
    return fake, report


def sent(fake, field_name):
    """送給 GitHub 的某一種 GraphQL，每一次的變數（照送出順序）。"""
    return [call[3] for call in fake.calls if call[0] == "graphql" and call[1] == field_name]


def created_names(fake):
    return [variables["input"]["name"] for variables in sent(fake, "createProjectV2View")]


def update_inputs(fake, view_id):
    """送給某個分頁的所有 updateProjectV2View（只取 input）。"""
    return [v["input"] for v in sent(fake, "updateProjectV2View") if v["input"]["viewId"] == view_id]


def refuse(query, variables):
    raise GhError("Resource not accessible")


def differences(view, spec, board=FIELDS):
    """看板上的分頁 view 跟設定檔的 spec 差在哪（跟 ensure_views 一樣：設定檔的欄位名稱換成看板上找得到的欄位）。"""
    return _differences(view, spec, [board[name] for name in spec.fields if name in board], board)


# ---------------------------------------------------------------- 第一次跑：設定檔的分頁看板上都還沒有


def test_first_view_reuses_view_1():
    fake, report = run()

    first = CFG.views[0]
    # 第一個動作：看板上本來就有的 View 1 改成第一個分頁（改名、版型、篩選、欄位一次送），不另外新建它
    assert fake.mutations[0][1] == "updateProjectV2View"
    assert sent(fake, "updateProjectV2View")[0] == {
        "input": {
            "viewId": "V_1",
            "name": first.name,
            "layout": "BOARD_LAYOUT",
            "filter": first.filter,
            "configuration": {"visibleFieldIds": ids_of(first.fields)},
        }
    }
    assert first.name not in created_names(fake)
    assert len(report.changed) == 1
    assert "View 1" in report.changed[0] and first.name in report.changed[0]
    assert report.failed == []


def test_creates_remaining_views_with_filter_and_fields():
    fake, report = run()

    creates = sent(fake, "createProjectV2View")
    assert len(creates) == len(CFG.views) - 1  # View 1 改名成第一個分頁，其餘都新建
    assert created_names(fake) == [spec.name for spec in CFG.views[1:]]
    assert all(v["input"]["projectId"] == "P_1" for v in creates)
    assert all("filter" not in v["input"] for v in creates)  # GitHub 建立分頁時不收篩選
    assert [v["input"]["layout"] for v in creates] == [LAYOUT[spec.layout] for spec in CFG.views[1:]]

    due = next(v["input"] for v in creates if v["input"]["name"] == "部門｜兩週內到期")
    assert due["configuration"]["visibleFieldIds"] == ids_of(
        ["Title", "組別", "Assignees", "Status", "優先級", "截止日", "近況"]
    )

    # 工作紀錄分頁用到 Updated、Closed 兩個內建的日期欄位：看板上讀得到，兩個 id 都送，不用叫人去網頁上加
    work_log = next(v["input"] for v in creates if v["input"]["name"] == "部門｜工作紀錄")
    assert work_log["configuration"]["visibleFieldIds"] == ids_of(
        ["Title", "組別", "Assignees", "Status", "近況", "Updated", "Closed"]
    )
    assert not any("Closed" in line for line in report.manual)

    # 每個新分頁建好之後，用它新拿到的 id 再補一次篩選；新分頁加上改名的 View 1，每個分頁各更新一次
    assert len(sent(fake, "updateProjectV2View")) == len(CFG.views)
    due_id = fake.new_view_ids["部門｜兩週內到期"]
    assert update_inputs(fake, due_id) == [{"viewId": due_id, "filter": "截止日:<=@today+14d -status:已完成,已取消,待確認"}]
    for spec in CFG.views[1:]:
        view_id = fake.new_view_ids[spec.name]
        assert update_inputs(fake, view_id) == [{"viewId": view_id, "filter": spec.filter}]
    assert len(report.created) == len(CFG.views) - 1
    assert report.failed == []


def test_view_1_goes_to_the_first_missing_view():
    """設定檔的第一個分頁已經有了：View 1 給第一個「缺的」，也就是第二個。"""
    fake, report = run(views=[DEFAULT_VIEW, board_view(2, CFG.views[0])])

    assert [v["name"] for v in update_inputs(fake, "V_1")] == [CFG.views[1].name]
    assert created_names(fake) == [spec.name for spec in CFG.views[2:]]
    assert report.failed == []


def test_config_view_named_like_the_default_view_is_not_reused():
    """設定檔自己有一個分頁叫 View 1：看板上的 View 1 就是它，不能被拿去當別的分頁。"""
    first, second = CFG.views[:2]
    cfg = replace(CFG, views=(replace(first, name="View 1"), second))
    existing = ViewState("V_1", 1, "View 1", LAYOUT[first.layout], first.filter, first.fields)

    fake, report = run(cfg, views=[existing])

    assert update_inputs(fake, "V_1") == []
    assert created_names(fake) == [second.name]
    assert report.failed == []


def test_unknown_field_goes_to_manual():
    first = CFG.views[0]
    cfg = replace(CFG, views=(replace(first, fields=(*first.fields, "Type")), *CFG.views[1:]))

    fake, report = run(cfg)

    # 看板上沒有 Type 這個欄位：不放進 visibleFieldIds，改請人在網頁上加
    assert update_inputs(fake, "V_1")[0]["configuration"]["visibleFieldIds"] == ids_of(first.fields)
    (line,) = [line for line in report.manual if "Type" in line]
    assert first.name in line and "在網頁上把欄位 Type 加進來" in line
    assert report.failed == []


def test_unknown_fields_of_one_view_are_listed_in_one_line():
    spec = replace(CFG.views[0], fields=("Nope", "Title", "Gone"))

    fake, report = run(replace(CFG, views=(spec,)), views=[])

    assert report.manual == [f"分頁「{spec.name}」：在網頁上把欄位 Nope、Gone 加進來"]
    assert sent(fake, "createProjectV2View")[0]["input"]["configuration"] == {"visibleFieldIds": ids_of(["Title"])}


def test_view_without_any_known_field_leaves_the_visible_fields_alone():
    """沒有任何欄位可以設時不帶 configuration：不然會把分頁原本顯示的欄位清空。"""
    spec = replace(CFG.views[0], fields=("Nope",))

    fake, report = run(replace(CFG, views=(spec,)), views=[])

    assert "configuration" not in sent(fake, "createProjectV2View")[0]["input"]
    assert len(report.manual) == 1 and "Nope" in report.manual[0]


def test_empty_filter_in_the_config_skips_the_filter_update():
    spec = replace(CFG.views[0], filter="")

    fake, report = run(replace(CFG, views=(spec,)), views=[])

    assert len(sent(fake, "createProjectV2View")) == 1
    assert sent(fake, "updateProjectV2View") == []


# ---------------------------------------------------------------- 重跑：分頁已經在看板上


def test_rerun_with_everything_in_place_changes_nothing():
    views = [DEFAULT_VIEW] + [board_view(number, spec) for number, spec in enumerate(CFG.views, start=2)]

    fake, report = run(views=views, update_existing=True)  # 旗標開著也一樣：一模一樣就什麼都不送

    assert fake.mutations == []
    assert report.created == [] and report.changed == [] and report.failed == [] and report.manual == []
    assert len(report.kept) == 1
    assert all(spec.name in report.kept[0] for spec in CFG.views)


def test_existing_view_untouched_without_flag():
    existing = board_view(2, LIST, filter="assignee:@me")  # 只有篩選跟設定不同

    fake, report = run(views=[DEFAULT_VIEW, existing])

    # 這個分頁人在網頁上可能設過東西：完全不送任何 mutation 給它，也不另外建同名的
    assert update_inputs(fake, "V_2") == []
    assert LIST.name not in created_names(fake)
    assert len(sent(fake, "createProjectV2View")) == len(CFG.views) - 2  # View 1 改名一個、已經有一個，其餘都新建
    # 差在哪寫進網頁步驟：網頁上的篩選與設定的篩選都要列出來
    (line,) = [line for line in report.manual if LIST.name in line]
    assert "篩選跟設定不同" in line and "assignee:@me" in line and LIST.filter in line


def test_existing_view_updated_with_flag():
    existing = board_view(2, LIST, filter="assignee:@me")

    fake, report = run(views=[DEFAULT_VIEW, existing], update_existing=True)

    # 對它送一次更新，而且只送跟設定不同的部分（篩選），其他的不碰
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "filter": LIST.filter}]
    assert LIST.name not in created_names(fake)
    assert len(report.changed) == 2  # View 1 改名，加上這個分頁
    assert any(LIST.name in line and "篩選" in line for line in report.changed)
    assert not any("跟設定不同" in line for line in report.manual)


@pytest.mark.parametrize(
    "different, label, web, wanted, update",
    [
        ({"layout": "BOARD_LAYOUT"}, "版型", "BOARD", "TABLE", {"layout": "TABLE_LAYOUT"}),
        (
            {"field_names": ("Title", "Status")},
            "欄位",
            "Title、Status",
            "、".join(LIST.fields),
            {"configuration": {"visibleFieldIds": ids_of(LIST.fields)}},
        ),
    ],
    ids=["layout", "fields"],
)
def test_existing_view_other_differences(different, label, web, wanted, update):
    views = [DEFAULT_VIEW, board_view(2, LIST, **different)]

    fake, report = run(views=views)  # 沒有旗標：不動，只寫出差在哪
    assert update_inputs(fake, "V_2") == []
    (line,) = [line for line in report.manual if LIST.name in line]
    assert f"{label}跟設定不同" in line and web in line and wanted in line

    fake, report = run(views=views, update_existing=True)  # 有旗標：只送有差的那一部分
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", **update}]


def test_difference_line_puts_no_space_before_a_full_width_parenthesis():
    """「（沒有篩選）」是全形括號，自己就有留白，前面不另外加空白；英文的篩選語法前面照常留一個空白。"""
    # 網頁上沒有篩選、設定有
    _, report = run(views=[DEFAULT_VIEW, board_view(2, LIST, filter=None)])
    assert f"分頁「{LIST.name}」的篩選跟設定不同：網頁上是（沒有篩選），設定是 {LIST.filter}" in report.manual

    # 設定沒有篩選、網頁上有
    spec = replace(LIST, filter="")
    _, report = run(replace(CFG, views=(spec,)), views=[board_view(2, spec, filter="assignee:@me")])
    assert report.manual == [f"分頁「{spec.name}」的篩選跟設定不同：網頁上是 assignee:@me，設定是（沒有篩選）"]

    # 網頁上一個欄位都沒有
    _, report = run(views=[DEFAULT_VIEW, board_view(2, LIST, field_names=())])
    wanted = "、".join(LIST.fields)
    assert f"分頁「{LIST.name}」的欄位跟設定不同：網頁上是（沒有欄位），設定是 {wanted}" in report.manual


def test_a_view_without_filter_matches_an_empty_filter_setting():
    spec = replace(CFG.views[0], filter="")

    fake, report = run(replace(CFG, views=(spec,)), views=[board_view(2, spec, filter=None)])

    assert fake.mutations == []
    assert len(report.kept) == 1 and report.manual == []


def test_unknown_field_on_an_existing_view_is_a_reminder_not_a_difference():
    """欄位要求的 Type 看板上本來就沒有，分頁當然顯示不出來：只提醒去加，不算分頁跟設定不同。"""
    spec = CFG.views[0]
    cfg = replace(CFG, views=(replace(spec, fields=(*spec.fields, "Type")),))

    fake, report = run(cfg, views=[board_view(2, spec)], update_existing=True)

    assert fake.mutations == []
    assert len(report.kept) == 1
    (line,) = report.manual
    assert "Type" in line and "跟設定不同" not in line


# ---------------------------------------------------------------- 欄位只比「有哪些」，不比順序

BOARD_SPEC = SPECS["部門｜看板"]  # 欄位：Title、Assignees、優先級、截止日、近況、Sub-issues progress
# 第一次真跑實測：照 BOARD_SPEC.fields 的順序送出去，GitHub 讀回來是這個順序（內建欄位在前，自訂欄位照建立先後）。
READ_BACK = ("Title", "Assignees", "Sub-issues progress", "優先級", "截止日", "近況")


@pytest.mark.parametrize(
    "shown",
    [BOARD_SPEC.fields, READ_BACK, tuple(reversed(BOARD_SPEC.fields))],
    ids=["same-order", "github-order", "reversed"],
)
def test_the_same_fields_in_a_different_order_are_not_a_difference(shown):
    assert set(shown) == set(BOARD_SPEC.fields)
    assert differences(board_view(2, BOARD_SPEC, field_names=shown), BOARD_SPEC) == []


def test_rerun_with_the_fields_read_back_in_githubs_order_changes_nothing():
    """GitHub 讀回來的欄位順序不是送出去的順序：欄位都對就不能報不同，--update-views 也不能因此去改。"""
    views = [board_view(2, BOARD_SPEC, field_names=READ_BACK)]

    for update_existing in (False, True):
        fake, report = run(replace(CFG, views=(BOARD_SPEC,)), views=views, update_existing=update_existing)

        assert fake.mutations == []
        assert report.manual == [] and report.changed == [] and len(report.kept) == 1


@pytest.mark.parametrize(
    "shown",
    [
        pytest.param(READ_BACK[:-1], id="missing"),
        pytest.param((*READ_BACK, "Milestone"), id="extra"),
        pytest.param(("Milestone", *READ_BACK[1:]), id="swapped"),
    ],
)
def test_a_real_difference_in_which_fields_are_shown_is_still_reported(shown):
    (item,) = differences(board_view(2, BOARD_SPEC, field_names=shown), BOARD_SPEC)

    assert item.label == "欄位"
    assert item.web == "、".join(shown) and item.wanted == "、".join(BOARD_SPEC.fields)
    assert item.fix == {"configuration": {"visibleFieldIds": ids_of(BOARD_SPEC.fields)}}


def test_a_view_whose_spec_lists_no_fields_is_not_compared_on_fields():
    """設定檔沒列欄位（甘特圖）：分頁上顯示什麼都不算不同，也沒有欄位設定可以送。"""
    spec = SPECS["部門｜甘特圖"]
    assert spec.fields == ()
    view = board_view(2, spec, field_names=("Title", "Assignees"))

    assert differences(view, spec) == []
    fake, report = run(replace(CFG, views=(spec,)), views=[view], update_existing=True)
    assert fake.mutations == [] and report.manual == [] and len(report.kept) == 1


# ---------------------------------------------------------------- 人在網頁上自己加的欄位（manual 的 add_fields）

# 網頁步驟叫人把 Type 加進分頁（設定檔 manual 的 add_fields）；加完之後 GitHub 會把 Type 列在分頁的欄位裡。
TYPE = FieldState("F_TYPE", "Type", "FIELD")
WITH_TYPE = {**FIELDS, "Type": TYPE}  # 看板的欄位清單裡有 Type（有 id 可以送）
TYPE_CFG = replace(CFG, views=(BOARD_SPEC,))  # 只有「部門｜看板」一個分頁，它的 add_fields 是 ["Type"]


def with_type(names, position=None):
    """分頁顯示的欄位 names 加上人在網頁上加的 Type（放在 position，沒給就放最後）。"""
    shown = list(names)
    shown.insert(len(shown) if position is None else position, "Type")
    return tuple(shown)


@pytest.mark.parametrize("position", [0, 3, None], ids=["first", "middle", "last"])
@pytest.mark.parametrize("board", [WITH_TYPE, FIELDS], ids=["type-on-board", "type-not-on-board"])
def test_a_column_added_by_hand_is_not_a_difference(position, board):
    """人照網頁步驟把 Type 加進分頁後，重跑不能報「欄位跟設定不同」，旗標開著也不能去動它。"""
    assert BOARD_SPEC.manual["add_fields"] == ["Type"]
    views = [board_view(2, BOARD_SPEC, field_names=with_type(READ_BACK, position))]

    for update_existing in (False, True):
        fake, report = run(TYPE_CFG, views=views, update_existing=update_existing, board=board)

        assert fake.mutations == []
        assert report.manual == [] and report.changed == [] and len(report.kept) == 1


def test_a_real_difference_is_still_reported_next_to_a_column_added_by_hand():
    views = [board_view(2, BOARD_SPEC, field_names=with_type(READ_BACK[:-1], 2))]  # 少了近況，Type 還在

    fake, report = run(TYPE_CFG, views=views, board=WITH_TYPE)

    assert fake.mutations == []
    (line,) = report.manual
    assert line.startswith(f"分頁「{BOARD_SPEC.name}」的欄位跟設定不同：")
    assert "Type" not in line  # Type 兩邊都不比，報告也不列它，免得被當成差異


def test_differences_ignore_a_column_added_by_hand_on_both_sides():
    shown = with_type(READ_BACK, 2)

    assert differences(board_view(2, BOARD_SPEC, field_names=shown), BOARD_SPEC, WITH_TYPE) == []


def test_differences_name_only_the_real_difference_and_keep_the_hand_added_column_in_the_fix():
    shown = with_type(READ_BACK[:-1], 2)  # 少了近況，Type 還在

    (item,) = differences(board_view(2, BOARD_SPEC, field_names=shown), BOARD_SPEC, WITH_TYPE)

    assert item.label == "欄位"
    assert item.web == "、".join(READ_BACK[:-1]) and item.wanted == "、".join(BOARD_SPEC.fields)  # 兩邊都沒有 Type
    assert item.fix == {"configuration": {"visibleFieldIds": [*ids_of(BOARD_SPEC.fields), TYPE.id]}}


def test_update_views_keeps_a_column_added_by_hand_that_the_view_shows():
    views = [board_view(2, BOARD_SPEC, field_names=with_type(READ_BACK[:-1]))]  # 少了近況，Type 還在

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=WITH_TYPE)

    wanted = [*ids_of(BOARD_SPEC.fields), TYPE.id]  # 設定檔的欄位，加上分頁上本來就有的 Type
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]
    assert report.failed == []


def test_update_views_does_not_add_a_hand_added_column_the_view_does_not_show():
    """add_fields 是人在網頁上自己加的：程式不替人拿掉，也不替人加。"""
    views = [board_view(2, BOARD_SPEC, field_names=READ_BACK[:-1])]  # 少了近況，本來就沒有 Type

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=WITH_TYPE)

    wanted = ids_of(BOARD_SPEC.fields)
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]


def test_a_hand_added_column_that_is_not_a_field_on_the_board_has_no_id_to_keep():
    """看板的欄位清單裡沒有 Type（沒有 id 可以送）：不算不同；別的欄位真的要更新時，只能送設定檔的欄位。"""
    views = [board_view(2, BOARD_SPEC, field_names=with_type(READ_BACK[:-1]))]  # 少了近況，Type 還在

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=FIELDS)

    wanted = ids_of(BOARD_SPEC.fields)
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]


def test_a_column_not_listed_in_add_fields_is_still_a_difference():
    """只有 add_fields 列出的欄位才不比：別的欄位分頁上多出來，還是要報。"""
    spec = SPECS["部門｜本季專案"]
    assert "add_fields" not in spec.manual
    views = [board_view(2, spec, field_names=with_type(spec.fields))]

    fake, report = run(replace(CFG, views=(spec,)), views=views, board=WITH_TYPE)

    (line,) = report.manual
    assert "欄位跟設定不同" in line and "Type" in line


def test_a_name_listed_in_both_fields_and_add_fields_is_not_compared_and_is_sent_only_once():
    spec = replace(BOARD_SPEC, fields=(*BOARD_SPEC.fields, "Type"))
    cfg = replace(CFG, views=(spec,))

    same = [board_view(2, spec, field_names=with_type(READ_BACK))]
    fake, report = run(cfg, views=same, update_existing=True, board=WITH_TYPE)
    assert fake.mutations == [] and report.manual == []  # 設定檔的欄位裡有 Type，也當成人加的，不比

    views = [board_view(2, spec, field_names=with_type(READ_BACK[:-1]))]  # 少了近況，Type 還在
    fake, report = run(cfg, views=views, update_existing=True, board=WITH_TYPE)
    (update,) = update_inputs(fake, "V_2")
    assert update["configuration"]["visibleFieldIds"].count(TYPE.id) == 1


def test_add_fields_may_be_one_name_instead_of_a_list():
    spec = replace(BOARD_SPEC, manual={**BOARD_SPEC.manual, "add_fields": "Type"})
    views = [board_view(2, spec, field_names=with_type(READ_BACK))]

    fake, report = run(replace(CFG, views=(spec,)), views=views, update_existing=True, board=WITH_TYPE)

    assert fake.mutations == [] and report.manual == []


# ---------------------------------------------------------------- 更新欄位時，看板上沒有 id 的手加欄位留不住：提醒人去確認

# 真的 GitHub 在人把 Type 加進分頁之後，分頁與看板的欄位清單都讀不到 Type（2026-11-29 實測）：程式看不到它、也沒有 id 可以送，
# --update-views 一改分頁的欄位，人加的 Type 多半就被拿掉了，所以報告要請人到網頁上確認它還在。
MILESTONE = FieldState("F_MILESTONE", "Milestone", "FIELD")
WITH_MILESTONE = {**FIELDS, "Milestone": MILESTONE}  # 看板有 Milestone 的 id，沒有 Type


def reminder_line(view_name, columns, *, dry=False):
    """欄位照設定檔更新、而程式留不住的手加欄位 columns：寫進「要在網頁上做的步驟」的那一行提醒。

    試跑什麼都還沒更新：說「會更新」，請人更新之後再確認，不能說成已經更新了。
    """
    if dry:
        return f"分頁「{view_name}」的欄位會照設定檔更新；程式讀不到手動加的欄位 {columns}，更新後請到網頁上確認它還在，不在就再加一次"
    return f"分頁「{view_name}」的欄位已照設定檔更新；程式讀不到手動加的欄位 {columns}，請到網頁上確認它還在，不在就再加一次"


def board_spec_adding(*names):
    """「部門｜看板」的設定，manual 的 add_fields 換成 names。"""
    return replace(BOARD_SPEC, manual={**BOARD_SPEC.manual, "add_fields": list(names)})


@pytest.mark.parametrize(
    "shown",
    [
        pytest.param(READ_BACK[:-1], id="the-api-cannot-see-type"),
        pytest.param(with_type(READ_BACK[:-1]), id="the-view-lists-type-without-an-id"),
    ],
)
def test_update_views_reminds_to_check_a_hand_added_column_the_board_has_no_id_for(shown):
    views = [board_view(2, BOARD_SPEC, field_names=shown)]  # 少了近況；Type 是人在網頁上加的，看板上沒有它的 id

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=FIELDS)

    # 照樣更新欄位：只送設定檔的欄位（Type 沒有 id，送不出去），而且只送這一次
    wanted = ids_of(BOARD_SPEC.fields)
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]
    assert len(fake.mutations) == 1
    assert len(report.changed) == 1 and report.failed == []
    assert report.manual == [reminder_line(BOARD_SPEC.name, "Type")]  # 恰好一行，寫出分頁名稱與欄位名稱


def test_dry_run_of_update_views_previews_the_reminder_without_claiming_an_update_was_done():
    views = [board_view(2, BOARD_SPEC, field_names=READ_BACK[:-1])]

    fake, report = run(TYPE_CFG, views=views, dry=True, update_existing=True, board=FIELDS)

    assert fake.mutations == [] and report.failed == []
    (changed,) = report.changed
    assert changed.startswith("（試跑）") and BOARD_SPEC.name in changed
    # 預覽也要提醒；欄位還沒更新，所以說「會更新」、請人更新之後再確認；這一行不加「（試跑）」
    assert report.manual == [reminder_line(BOARD_SPEC.name, "Type", dry=True)]
    assert "已照設定檔更新" not in report.manual[0]


@pytest.mark.parametrize(
    "shown",
    [
        pytest.param(BOARD_SPEC.fields, id="same-order"),
        pytest.param(READ_BACK, id="github-order"),
        pytest.param(with_type(READ_BACK), id="type-shown"),
    ],
)
@pytest.mark.parametrize("board", [FIELDS, WITH_TYPE], ids=["type-not-on-board", "type-on-board"])
def test_no_reminder_when_the_shown_fields_already_match(shown, board):
    """沒有真的欄位差異（只差順序、只差人加的 Type 有沒有顯示）：不更新，也不提醒。"""
    views = [board_view(2, BOARD_SPEC, field_names=shown)]

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=board)

    assert fake.mutations == []
    assert report.manual == [] and report.changed == [] and len(report.kept) == 1


@pytest.mark.parametrize(
    "different, update",
    [
        pytest.param({"filter": "assignee:@me"}, {"filter": BOARD_SPEC.filter}, id="filter"),
        pytest.param({"layout": "TABLE_LAYOUT"}, {"layout": "BOARD_LAYOUT"}, id="layout"),
    ],
)
def test_no_reminder_when_the_update_does_not_touch_the_visible_fields(different, update):
    """只改篩選或版型時，送出去的更新沒有 visibleFieldIds，人加的欄位不會被動到，不用提醒。"""
    views = [board_view(2, BOARD_SPEC, **different)]

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=FIELDS)

    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", **update}]
    assert len(report.changed) == 1 and report.manual == []


def test_one_reminder_even_when_several_differences_are_fixed_in_one_update():
    views = [board_view(2, BOARD_SPEC, filter="assignee:@me", field_names=READ_BACK[:-1])]

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=FIELDS)

    (update,) = update_inputs(fake, "V_2")
    assert update["filter"] == BOARD_SPEC.filter and "configuration" in update  # 篩選與欄位一起改
    assert report.manual == [reminder_line(BOARD_SPEC.name, "Type")]


def test_no_reminder_when_every_hand_added_column_has_an_id_on_the_board():
    """add_fields 的 Milestone 看板上有 id：分頁有顯示就連同它的 id 一起送、留得住，所以不用提醒。"""
    spec = board_spec_adding("Milestone")
    views = [board_view(2, spec, field_names=(*READ_BACK[:-1], "Milestone"))]  # 少了近況；Milestone 是人加的

    fake, report = run(replace(CFG, views=(spec,)), views=views, update_existing=True, board=WITH_MILESTONE)

    wanted = [*ids_of(spec.fields), MILESTONE.id]  # 設定檔的欄位，加上分頁上本來就有的 Milestone
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]
    assert report.manual == [] and report.failed == [] and len(report.changed) == 1


def test_no_reminder_for_a_hand_added_column_with_an_id_that_the_view_does_not_show():
    """看板上有 Milestone 的 id、分頁沒顯示它：人沒加，程式也不替人加，沒有東西會被拿掉，不用提醒。"""
    spec = board_spec_adding("Milestone")
    views = [board_view(2, spec, field_names=READ_BACK[:-1])]  # 少了近況，也沒有 Milestone

    fake, report = run(replace(CFG, views=(spec,)), views=views, update_existing=True, board=WITH_MILESTONE)

    wanted = ids_of(spec.fields)
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]
    assert report.manual == []


def test_the_reminder_names_only_the_columns_the_board_has_no_id_for():
    spec = board_spec_adding("Type", "Milestone")
    views = [board_view(2, spec, field_names=(*READ_BACK[:-1], "Milestone"))]  # 少了近況；Milestone 讀得到，Type 讀不到

    fake, report = run(replace(CFG, views=(spec,)), views=views, update_existing=True, board=WITH_MILESTONE)

    wanted = [*ids_of(spec.fields), MILESTONE.id]  # Milestone 照樣留住
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]
    assert report.manual == [reminder_line(spec.name, "Type")]  # 只點名留不住的 Type


def test_each_rewritten_view_gets_its_own_one_line_reminder_naming_all_its_columns():
    first = board_spec_adding("Type", "Parent issue")  # 看板上兩個都沒有 id：同一行寫兩個名稱
    second = LIST  # add_fields 是 Type
    views = [board_view(2, first, field_names=READ_BACK[:-1]), board_view(3, second, field_names=("Title", "Status"))]

    fake, report = run(replace(CFG, views=(first, second)), views=views, update_existing=True, board=FIELDS)

    assert len(fake.mutations) == 2
    assert report.manual == [reminder_line(first.name, "Type、Parent issue"), reminder_line(second.name, "Type")]


def test_no_reminder_when_the_view_has_no_hand_added_columns():
    spec = SPECS["部門｜本季專案"]
    assert "add_fields" not in spec.manual
    views = [board_view(2, spec, field_names=spec.fields[:-1])]  # 少了近況

    fake, report = run(replace(CFG, views=(spec,)), views=views, update_existing=True, board=FIELDS)

    wanted = ids_of(spec.fields)
    assert update_inputs(fake, "V_2") == [{"viewId": "V_2", "configuration": {"visibleFieldIds": wanted}}]
    assert report.manual == []


def test_no_reminder_without_the_flag():
    """沒有 --update-views 什麼都不改，Type 不會被拿掉：只寫出欄位跟設定不同，不另外提醒。"""
    views = [board_view(2, BOARD_SPEC, field_names=READ_BACK[:-1])]

    fake, report = run(TYPE_CFG, views=views, board=FIELDS)

    assert fake.mutations == []
    (line,) = report.manual
    assert "欄位跟設定不同" in line and "程式讀不到" not in line


def test_no_reminder_when_the_update_is_refused():
    """欄位沒有更新成，人加的欄位也就沒被動到：失敗那一行就夠了，不再叫人確認 Type。"""
    views = [board_view(2, BOARD_SPEC, field_names=READ_BACK[:-1])]
    fake = make_fake(updateProjectV2View=refuse)

    fake, report = run(TYPE_CFG, views=views, update_existing=True, board=FIELDS, fake=fake)

    assert len(sent(fake, "updateProjectV2View")) == 1  # 送了，被 GitHub 拒絕
    (line,) = report.failed
    assert "更新分頁" in line and BOARD_SPEC.name in line and "Resource not accessible" in line
    assert report.changed == [] and report.manual == []


def test_duplicate_view_names_use_first():
    spec = SPECS["我的｜看板"]
    first = board_view(3, spec)
    other = board_view(7, spec, filter="別的篩選", field_names=("Title",))

    # 故意把 7 號排在前面：認的是編號最小的，不是排在前面的
    fake, report = run(views=[DEFAULT_VIEW, other, first])

    assert spec.name not in created_names(fake)  # 不另外建
    assert update_inputs(fake, "V_7") == [] and update_inputs(fake, "V_3") == []
    (reminder,) = [line for line in report.manual if "同名分頁" in line]
    assert "2 個同名分頁：我的｜看板" in reminder
    assert not any("跟設定不同" in line for line in report.manual)  # 跟 3 號比，3 號跟設定一樣


def test_duplicate_view_with_flag_updates_only_the_first():
    spec = SPECS["我的｜看板"]
    first = board_view(3, spec, filter="別的篩選")
    other = board_view(7, spec, filter="更別的篩選")

    fake, report = run(views=[DEFAULT_VIEW, other, first], update_existing=True)

    assert update_inputs(fake, "V_3") == [{"viewId": "V_3", "filter": spec.filter}]
    assert update_inputs(fake, "V_7") == []
    assert report.failed == []


# ---------------------------------------------------------------- 試跑與寫入被拒絕


def test_dry_run_makes_no_mutations():
    existing = board_view(2, LIST, filter="assignee:@me")

    fake, report = run(views=[DEFAULT_VIEW, existing], dry=True, update_existing=True)

    assert fake.mutations == []
    assert report.failed == []
    # 真跑會落在哪一類，試跑就記在哪一類：新分頁是新建；View 1 改名與更新既有分頁是更新
    assert len(report.created) == len(CFG.views) - 2 and len(report.changed) == 2
    assert all(line.startswith("（試跑）") for line in report.created + report.changed)


@pytest.mark.parametrize(
    "mutation, created, changed, failed",
    [
        ("createProjectV2View", 0, 1, len(CFG.views) - 1),  # 新分頁都建不成；View 1 照常改名
        ("updateProjectV2View", len(CFG.views) - 1, 0, len(CFG.views)),  # 改名失敗，加上每個新分頁的篩選都補不上
    ],
)
def test_rejected_write_is_reported_as_failed_and_the_rest_continue(mutation, created, changed, failed):
    fake, report = run(fake=make_fake(**{mutation: refuse}))

    assert (len(report.created), len(report.changed), len(report.failed)) == (created, changed, failed)
    assert all("Resource not accessible" in line for line in report.failed)
    assert len(sent(fake, "createProjectV2View")) == len(CFG.views) - 1  # 有一個被拒絕，後面的照樣送


def test_filter_failure_after_create_keeps_the_view():
    spec = CFG.views[0]

    fake, report = run(replace(CFG, views=(spec,)), views=[], fake=make_fake(updateProjectV2View=refuse))

    assert len(report.created) == 1 and spec.name in report.created[0]  # 分頁已經建好，留著
    (line,) = report.failed
    assert spec.name in line and "篩選" in line and "Resource not accessible" in line


def test_create_response_without_a_view_id_is_reported():
    spec = CFG.views[0]
    fake = make_fake(createProjectV2View=lambda query, variables: {"createProjectV2View": {"projectV2View": None}})

    fake, report = run(replace(CFG, views=(spec,)), views=[], fake=fake)

    (line,) = report.failed
    assert spec.name in line and "篩選" in line
    assert sent(fake, "updateProjectV2View") == []


# ---------------------------------------------------------------- manual_steps


def test_manual_steps_text():
    steps = manual_steps(CFG, "https://github.com/orgs/your-org/projects/1")

    assert steps[0] == FIRST_STEP  # 重跑時一眼看出：這些程式檢查不到，做過的不用再做
    assert steps[1 : 1 + len(CFG.ui_steps)] == list(CFG.ui_steps)
    assert steps[-1] == LAST_STEP
    # 每一項照設定檔 manual 的鍵順序寫
    assert "分頁「部門｜甘特圖」：甘特圖日期：開始日 → 截止日、刻度：Quarter、橫列分組依 組別、排序依 開始日" in steps
    assert "分頁「部門｜專案時間軸」：甘特圖日期：開始日 → 截止日、刻度：Month、橫列分組依 Parent issue、排序依 開始日、標記：Milestones" in steps
    assert "分頁「部門｜看板」：欄位依 Status、橫列分組依 組別、左側切片依 Assignees、排序依 優先級、截止日、另外加欄位 Type" in steps
    assert "分頁「部門｜列表」：橫列分組依 組別、排序依 優先級、截止日、打開 Show hierarchy、另外加欄位 Type" in steps
    assert "分頁「部門｜本季專案」：橫列分組依 組別、排序依 優先級、截止日、打開 Show hierarchy" in steps
    assert "分頁「部門｜兩週內到期」：橫列分組依 組別、排序依 截止日、優先級、關掉 Show hierarchy、另外加欄位 Type" in steps
    assert "分頁「部門｜等待中」：橫列分組依 Assignees、排序依 Updated（舊到新）、關掉 Show hierarchy、另外加欄位 Type" in steps
    assert "分頁「部門｜工作紀錄」：橫列分組依 Assignees、排序依 Updated（新到舊）、關掉 Show hierarchy、另外加欄位 Type" in steps
    # 每個分頁各一行，照設定檔的順序
    view_lines = steps[1 + len(CFG.ui_steps) : -1]
    assert [line.split("：")[0] for line in view_lines] == [f"分頁「{spec.name}」" for spec in CFG.views]


def test_manual_steps_skip_unset_and_unknown_items():
    base = CFG.views[0]
    views = (
        replace(
            base,
            name="甲",
            manual={
                "show_hierarchy": False,
                "group_by": "",
                "slice_by": [],
                "zoom": None,
                "mystery": "x",
                "add_fields": ["Type", "Parent issue"],
            },
        ),
        replace(base, name="乙", manual={}),
        replace(base, name="丙", manual={"mystery": 1}),
    )

    steps = manual_steps(replace(CFG, views=views), "https://github.com/orgs/your-org/projects/1")

    # 沒設的（空字串、空清單、None）、程式不認得的項目不寫；整個分頁沒有可寫的就不出現那一行。
    # show_hierarchy 是例外：false 是請人去關掉（新建的表格分頁預設是打開的），所以照寫
    assert steps == [
        FIRST_STEP,
        *CFG.ui_steps,
        "分頁「甲」：關掉 Show hierarchy、另外加欄位 Type、Parent issue",
        LAST_STEP,
    ]


def test_manual_steps_say_to_turn_show_hierarchy_on_or_off_and_say_nothing_without_the_key():
    """GitHub 新建的表格分頁預設是打開 Show hierarchy：設定檔寫 true 與 false 各有一句（false 是請人去關掉）；沒寫這個鍵就都不提。"""
    base = CFG.views[0]
    views = (
        replace(base, name="甲", manual={"show_hierarchy": True}),
        replace(base, name="乙", manual={"show_hierarchy": False}),
        replace(base, name="丙", manual={"sort_by": "截止日"}),
    )

    steps = manual_steps(replace(CFG, views=views), "https://github.com/orgs/your-org/projects/1")

    assert steps == [
        FIRST_STEP,
        *CFG.ui_steps,
        "分頁「甲」：打開 Show hierarchy",
        "分頁「乙」：關掉 Show hierarchy",
        "分頁「丙」：排序依 截止日",
        LAST_STEP,
    ]


def test_manual_steps_of_the_real_config_say_show_hierarchy_for_every_table_view_and_only_for_them():
    """每個表格分頁的那一行都寫明 Show hierarchy 要打開還是關掉，而且只寫其中一句；看板與甘特圖沒有這個設定，不提。"""
    steps = manual_steps(CFG, "https://github.com/orgs/your-org/projects/1")
    lines = {line.split("：")[0]: line for line in steps[1 + len(CFG.ui_steps) : -1]}
    on, off = "打開 Show hierarchy", "關掉 Show hierarchy"
    wanted = {
        "部門｜列表": on,
        "部門｜本季專案": on,
        "部門｜兩週內到期": off,
        "部門｜等待中": off,
        "部門｜工作紀錄": off,
        "我的｜列表": on,
    }

    assert {spec.name for spec in CFG.views if spec.layout == "TABLE"} == set(wanted)  # 表格分頁一個不漏、不多
    for spec in CFG.views:
        said = [phrase for phrase in (on, off) if phrase in lines[f"分頁「{spec.name}」"]]
        assert said == ([wanted[spec.name]] if spec.name in wanted else []), spec.name


@pytest.mark.parametrize(
    "key, phrase",
    [
        ("column_by", "欄位依 "),
        ("group_by", "橫列分組依 "),
        ("slice_by", "左側切片依 "),
        ("sort_by", "排序依 "),
        ("zoom", "刻度："),
        ("markers", "標記："),
    ],
)
def test_manual_steps_name_every_item_when_a_value_is_a_list(key, phrase):
    """設定檔的值可以是一串名稱（例：排序依兩個欄位）：每個名稱都要寫出來，不能印成 Python 的 ['…', '…']。"""
    view = replace(CFG.views[0], name="甲", manual={key: ["優先級", "截止日"]})

    steps = manual_steps(replace(CFG, views=(view,)), "https://github.com/orgs/your-org/projects/1")

    assert f"分頁「甲」：{phrase}優先級、截止日" in steps
    assert not any("[" in line or "'" in line for line in steps if "甲" in line)


def test_manual_steps_a_single_name_reads_the_same_as_before():
    view = replace(CFG.views[0], name="甲", manual={"sort_by": "優先級", "zoom": "Quarter"})
    steps = manual_steps(replace(CFG, views=(view,)), "https://github.com/orgs/your-org/projects/1")
    assert "分頁「甲」：排序依 優先級、刻度：Quarter" in steps
