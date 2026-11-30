"""kanban.demo 的測試：讀範例資料檔、把日期換成實際日期、對照設定檔檢查。"""
import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest

from kanban.config import LabelSpec, Quarter, load_config
from kanban.demo import DemoData, DemoError, DemoItem, load_demo, quarter_of

ROOT = Path(__file__).resolve().parent.parent
REAL_CONFIG = ROOT / "board-config.json"
REAL_DEMO = ROOT / "demo-data.json"
TODAY = date(2026, 11, 29)

FIRST_TITLE = "【範例】年終活動頁改版"


def load_real(today=TODAY):
    return load_demo(REAL_DEMO, load_config(REAL_CONFIG), today)


def load_modified(tmp_path, change, today=TODAY):
    """讀真的範例資料檔，用 change 改一改，存到暫存資料夾再載入。"""
    raw = json.loads(REAL_DEMO.read_text(encoding="utf-8"))
    change(raw)
    path = tmp_path / "demo-data.json"
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_demo(path, load_config(REAL_CONFIG), today)


# ---------------------------------------------------------------- 計畫指定的三個測試


def test_load_real_demo_file():
    data = load_real()
    assert len(data.items) == 8
    assert sum(len(item.subtasks) for item in data.items) == 6

    first = data.items[0]
    assert first.title == "【範例】年終活動頁改版"
    assert first.start == "2026-11-19"
    assert first.due == "2026-12-11"
    assert first.quarter == "2026 Q4"
    assert first.recent == "11/29 手機版 Wireframe 進行中／下週給設計確認"
    assert first.body.startswith("### 背景目的\n\n年底檔期")
    assert "\n\n### 範圍與交付物\n\n" in first.body

    sub = first.subtasks[0]
    assert sub.type == "子任務"
    assert sub.group == "第一組"
    assert sub.labels == ("網站／網頁／產品",)
    assert sub.status == "已完成"
    assert sub.effort is None
    assert sub.comment == ""

    knowledge = next(item for item in data.items if item.title == "【範例】部門知識庫整理")
    assert knowledge.due == "2027-01-08"
    assert knowledge.quarter == "2027 Q1"

    assert data.label.name == "範例"
    assert data.field_names["recent"] == "近況"
    assert data.closed_status == "已完成"


@pytest.mark.parametrize(
    "day, expected",
    [
        (date(2026, 10, 1), "2026 Q4"),
        (date(2026, 12, 31), "2026 Q4"),
        (date(2027, 1, 1), "2027 Q1"),
        (date(2025, 12, 31), None),
        (date(2028, 1, 1), None),
        # 每一季最後一天算這一季、隔天算下一季：結束日不含在內的算法 start + days
        (date(2027, 3, 31), "2027 Q1"),
        (date(2027, 4, 1), "2027 Q2"),
        (date(2027, 12, 31), "2027 Q4"),
    ],
)
def test_quarter_of(day, expected):
    assert quarter_of(day, load_config(REAL_CONFIG).quarter_field.quarters) == expected


def change_first(**changes):
    """改法：把第一個工作項目的幾個鍵換掉。"""
    return lambda raw: raw["items"][0].update(changes)


def change_subtask(item, index, **changes):
    """改法：把第 item 個工作項目的第 index 個子任務的幾個鍵換掉。"""
    return lambda raw: raw["items"][item]["subtasks"][index].update(changes)


# (改法, 訊息裡要有的字)：項目的問題一定要點名項目的標題，再加上哪個鍵或哪個值有問題
INVALID_CASES = [
    pytest.param(change_first(type="大專案"), (FIRST_TITLE, "type", "大專案"), id="unknown-type"),
    pytest.param(change_first(status="進行ing"), (FIRST_TITLE, "status", "進行ing"), id="unknown-status"),
    pytest.param(change_first(labels=["不存在的標籤"]), (FIRST_TITLE, "labels", "不存在的標籤"), id="unknown-label"),
    pytest.param(change_first(start=5, due=4), (FIRST_TITLE, "due", "start"), id="due-before-start"),
    pytest.param(change_first(recent="字" * 51), (FIRST_TITLE, "recent", "51"), id="recent-51-characters"),
    pytest.param(change_first(start="-10"), (FIRST_TITLE, "start", "整數"), id="start-as-string"),
    pytest.param(change_first(due=2.5), (FIRST_TITLE, "due", "整數"), id="due-as-float"),
    pytest.param(change_first(start=True), (FIRST_TITLE, "start", "整數"), id="start-as-bool"),
    pytest.param(change_first(due=3_000_000), (FIRST_TITLE, "due", "範圍"), id="due-beyond-the-calendar"),
    # 子任務出的錯，點名的是子任務自己的標題
    pytest.param(
        change_subtask(0, 1, status="亂寫"), ("【範例】手機版 Wireframe", "status", "亂寫"), id="subtask-unknown-status"
    ),
    pytest.param(
        change_subtask(0, 1, start=9, due=2), ("【範例】手機版 Wireframe", "due", "start"), id="subtask-due-before-start"
    ),
    pytest.param(
        change_subtask(2, 0, recent="字" * 51), ("【範例】名單分眾", "recent", "51"), id="subtask-recent-51-characters"
    ),
    # 標題重複：放上 GitHub 的那一步靠標題認出已經建過的項目，同名的兩個分不出來（訊息點名重複的標題；子任務還點名它的專案）
    pytest.param(
        lambda raw: raw["items"][3].update(title=raw["items"][0]["title"]),
        (FIRST_TITLE, "同名", "工作項目"),
        id="duplicate-top-level-title",
    ),
    pytest.param(
        change_subtask(0, 2, title="活動頁文案"),
        ("【範例】活動頁文案", "同名", "子任務", FIRST_TITLE),
        id="duplicate-sub-task-title-under-one-parent",
    ),
    # 最上層的設定沒有工作項目可以點名，點名是哪一個鍵
    pytest.param(lambda raw: raw.update(closed_status="已結案"), ("closed_status", "已結案"), id="unknown-closed-status"),
    pytest.param(lambda raw: raw.update(subtask_type="巨任務"), ("subtask_type", "巨任務"), id="unknown-subtask-type"),
]


@pytest.mark.parametrize("change, expected", INVALID_CASES)
def test_invalid_demo_data_is_rejected(tmp_path, change, expected):
    with pytest.raises(DemoError) as info:
        load_modified(tmp_path, change)
    message = str(info.value)
    for part in expected:
        assert part in message
    assert "\n" not in message  # 白話一行


# ---------------------------------------------------------------- 必填的鍵與選填的鍵


@pytest.mark.parametrize(
    "path, key",
    [
        ((), "title_prefix"),
        ((), "label"),
        ((), "subtask_type"),
        ((), "closed_status"),
        ((), "field_names"),
        ((), "items"),
        (("label",), "name"),
        (("label",), "color"),
        (("label",), "description"),
        (("field_names",), "group"),
        (("field_names",), "recent"),
        (("items", 0), "title"),
        (("items", 0), "type"),
        (("items", 0), "group"),
        (("items", 0), "priority"),
        (("items", 0), "status"),
        (("items", 0), "start"),
        (("items", 0), "due"),
        (("items", 0), "labels"),
        (("items", 0), "recent"),
        (("items", 0), "body"),
        (("items", 0, "subtasks", 0), "title"),
        (("items", 0, "subtasks", 0), "priority"),
        (("items", 0, "subtasks", 0), "status"),
        (("items", 0, "subtasks", 0), "start"),
        (("items", 0, "subtasks", 0), "due"),
        (("items", 0, "subtasks", 0), "recent"),
        (("items", 0, "subtasks", 0), "body"),
    ],
)
def test_missing_key_is_rejected(tmp_path, path, key):
    def change(raw):
        node = raw
        for step in path:
            node = node[step]
        del node[key]

    with pytest.raises(DemoError) as info:
        load_modified(tmp_path, change)
    assert key in str(info.value)


def test_missing_title_is_reported_by_position(tmp_path):
    """標題都沒有的項目沒有名字可以點，改說「第幾個」，子任務還要說是哪個專案底下的。"""
    with pytest.raises(DemoError) as info:
        load_modified(tmp_path, lambda raw: raw["items"][3].pop("title"))
    assert "第 4 個工作項目" in str(info.value)
    with pytest.raises(DemoError) as info:
        load_modified(tmp_path, lambda raw: raw["items"][2]["subtasks"][1].pop("title"))
    assert FIRST_TITLE not in str(info.value)
    assert "【範例】會員回購 EDM 系列" in str(info.value)
    assert "第 2 個子任務" in str(info.value)


def test_start_and_due_on_the_same_day_is_accepted(tmp_path):
    item = load_modified(tmp_path, lambda raw: raw["items"][0].update(start=3, due=3)).items[0]
    assert item.start == item.due == "2026-12-02"


def test_effort_comment_and_subtasks_may_be_left_out(tmp_path):
    def change(raw):
        for key in ("effort", "comment", "subtasks"):
            del raw["items"][0][key]
        raw["items"][1]["effort"] = None  # null 也當作沒寫

    data = load_modified(tmp_path, change)
    assert data.items[0].effort is None
    assert data.items[0].comment == ""
    assert data.items[0].subtasks == ()
    assert data.items[1].effort is None


def test_sub_task_effort_and_comment_are_used_when_given(tmp_path):
    def change(raw):
        raw["items"][0]["subtasks"][0].update(effort="小", comment="**進度更新 {today}**\n- 做了：定稿")

    sub = load_modified(tmp_path, change).items[0].subtasks[0]
    assert sub.effort == "小"
    assert sub.comment == "**進度更新 11/29**\n- 做了：定稿"


# ---------------------------------------------------------------- 讀進來的樣子


def test_sub_tasks_take_type_group_and_labels_from_the_parent():
    data = load_real()
    parents = [item for item in data.items if item.subtasks]
    assert [parent.title for parent in parents] == ["【範例】年終活動頁改版", "【範例】會員回購 EDM 系列"]
    for parent in parents:
        for sub in parent.subtasks:
            assert sub.title.startswith("【範例】")
            assert sub.type == data.subtask_type == "子任務"
            assert sub.group == parent.group
            assert sub.labels == parent.labels
            assert sub.subtasks == ()
            assert sub.quarter == "2026 Q4"
    assert [sub.title for sub in parents[1].subtasks] == ["【範例】名單分眾", "【範例】第一封 EDM", "【範例】成效追蹤表"]


def test_sub_task_own_type_group_labels_and_subtasks_are_not_used(tmp_path):
    """子任務的類型、組別、標籤一律照規則給，自己底下也不能再有子任務：檔案裡寫了也不採用。"""

    smaller = {"title": "更小的子任務", "status": "進行中", "priority": "低", "start": 0, "due": 1, "recent": "", "body": {}}
    change = change_subtask(0, 0, type="專案", group="第二組", labels=["其他"], subtasks=[smaller])

    parent = load_modified(tmp_path, change).items[0]
    sub = parent.subtasks[0]
    assert (sub.type, sub.group, sub.labels, sub.subtasks) == ("子任務", "第一組", ("網站／網頁／產品",), ())
    assert len(parent.subtasks) == 3


def test_the_same_sub_task_title_under_different_parents_is_accepted(tmp_path):
    """標題要唯一的範圍是：最上層的工作項目之間、同一個專案底下的子任務之間；不同專案底下的子任務可以同名。"""
    data = load_modified(tmp_path, change_subtask(2, 0, title="活動頁文案"))
    assert data.items[0].subtasks[0].title == data.items[2].subtasks[0].title == "【範例】活動頁文案"


def test_body_and_comment_are_rendered_as_the_file_says():
    data = load_real()
    weekly = next(item for item in data.items if item.title == "【範例】每週會員數據週報")
    assert weekly.body == (
        "### 背景目的\n\n每週整理會員數、回購率與活躍度，給部門週會使用。\n\n"
        "### 週期\n\n每週一次，週一中午前交。"
    )  # 照檔案裡的順序、每節「### 標題」空一行接內文、節與節之間空一行、最後沒有多餘的換行
    assert weekly.comment == ""
    assert weekly.type == "例行"
    assert weekly.effort == "小"
    campaign = data.items[0]
    assert campaign.comment == (
        "**進度更新 11/29**\n- 做了：活動頁文案定稿，手機版 Wireframe 完成一半\n- 接下來：下週給設計確認版型\n- 需要協助：無"
    )
    assert "### 近況\n\n11/29 活動頁文案定稿" in campaign.body
    assert campaign.subtasks[2].recent == ""


def test_label_and_field_names_come_from_the_file():
    data = load_real()
    assert data.label == LabelSpec("範例", "fbca04", "示範用的範例資料，可以整批清除")
    assert data.subtask_type == "子任務"
    assert data.field_names == {
        "group": "組別",
        "priority": "優先級",
        "effort": "工作量",
        "start": "開始日",
        "due": "截止日",
        "recent": "近況",
    }


def test_dates_and_today_placeholders_follow_the_given_today():
    data = load_real(date(2027, 1, 5))
    first = data.items[0]
    assert first.start == "2026-12-26"
    assert first.due == "2027-01-17"
    assert first.quarter == "2027 Q1"  # 季度看截止日，今天在哪一季不影響
    assert first.recent.startswith("01/05 ")  # 月、日補零
    assert "**進度更新 01/05**" in first.comment
    for parent in data.items:
        for item in (parent, *parent.subtasks):
            assert "{today}" not in item.recent + item.body + item.comment


@pytest.mark.parametrize(
    "recent, accepted",
    [
        ("字" * 50, True),
        ("{today} " + "字" * 44, True),  # 檔案裡 51 個字，換成「11/29 」之後剛好 50 個字：算換好以後的長度
        ("{today} " + "字" * 45, False),  # 換好以後 51 個字
    ],
    ids=["50-characters", "50-after-rendering", "51-after-rendering"],
)
def test_recent_limit_counts_the_rendered_text(tmp_path, recent, accepted):
    def change(raw):
        raw["items"][0].update(recent=recent)

    if accepted:
        assert len(load_modified(tmp_path, change).items[0].recent) == 50
    else:
        with pytest.raises(DemoError, match="recent"):
            load_modified(tmp_path, change)


def test_loaded_demo_is_frozen_and_lists_are_tuples():
    data = load_real()
    first = data.items[0]
    for items in (data.items, first.labels, first.subtasks, first.subtasks[0].labels):
        assert isinstance(items, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        data.closed_status = "已取消"
    with pytest.raises(dataclasses.FrozenInstanceError):
        first.title = "其他"


def test_the_fields_match_the_interface_that_the_seed_step_relies_on():
    item_fields = "title type group priority effort status start due quarter labels recent body comment subtasks"
    assert [field.name for field in dataclasses.fields(DemoItem)] == item_fields.split()
    data_fields = "label subtask_type closed_status field_names items"
    assert [field.name for field in dataclasses.fields(DemoData)] == data_fields.split()


def test_quarter_of_ignores_dates_between_quarters():
    quarters = (Quarter("甲", "2027-01-01", 10), Quarter("乙", "2027-02-01", 10))
    assert quarter_of(date(2027, 1, 10), quarters) == "甲"
    assert quarter_of(date(2027, 1, 11), quarters) is None  # 甲只有 10 天：01-01 到 01-10
    assert quarter_of(date(2027, 2, 1), quarters) == "乙"


# ---------------------------------------------------------------- 檔案本身讀不進來


def test_broken_or_unreadable_file_is_a_demo_error(tmp_path):
    with pytest.raises(DemoError, match="讀不到"):
        load_demo(tmp_path / "nope.json", load_config(REAL_CONFIG), TODAY)
    for content, expected in [
        (b'{"title_prefix": ', "格式有誤"),  # JSON 語法錯誤
        (b"\xff\xfe\x00", "讀不到"),  # 不是 UTF-8
        (b"[]", "最外層"),  # 最外層不是一組「名稱：值」
    ]:
        path = tmp_path / "broken.json"
        path.write_bytes(content)
        with pytest.raises(DemoError, match=expected) as info:
            load_demo(path, load_config(REAL_CONFIG), TODAY)
        assert "\n" not in str(info.value)


def test_items_that_are_not_a_list_of_objects_are_rejected(tmp_path):
    with pytest.raises(DemoError, match="items"):
        load_modified(tmp_path, lambda raw: raw.update(items="年終活動頁改版"))
    with pytest.raises(DemoError, match="subtasks"):
        load_modified(tmp_path, lambda raw: raw["items"][0].update(subtasks=["活動頁文案"]))


def test_file_saved_with_a_byte_order_mark_still_loads(tmp_path):
    """記事本之類的程式會把 UTF-8 檔存成「附 BOM」：那三個位元組不是內容，要略過。"""
    path = tmp_path / "demo-data.json"
    path.write_bytes(b"\xef\xbb\xbf" + REAL_DEMO.read_bytes())
    assert load_demo(path, load_config(REAL_CONFIG), TODAY) == load_real()
