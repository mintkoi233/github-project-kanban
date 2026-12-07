"""kanban.config 與 kanban.report 的測試（報告的測試照計畫放在這個檔案）。"""
import dataclasses
import json
from pathlib import Path

import pytest

from kanban.config import ConfigError, FileSpec, Quarter, load_config
from kanban.report import Report

REAL_CONFIG = Path(__file__).resolve().parent.parent / "board-config.json"

TOP_LEVEL_KEYS = [
    "org",
    "repo",
    "project",
    "statuses",
    "quarter_field",
    "issue_fields",
    "issue_types",
    "labels",
    "default_labels_to_remove",
    "views",
    "extra_repos",
    "files",
    "ui_steps",
]


def load_modified(tmp_path, change):
    """讀真的設定檔，用 change 改一改，存到暫存資料夾再載入。"""
    raw = json.loads(REAL_CONFIG.read_text(encoding="utf-8"))
    change(raw)
    path = tmp_path / "board-config.json"
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_config(path)


# ---------------------------------------------------------------- 計畫指定的五個測試


def test_load_real_config():
    cfg = load_config(REAL_CONFIG)
    assert cfg.org == "your-org"
    assert len(cfg.views) == 15
    assert cfg.views[0].name == "部門｜看板"
    assert cfg.statuses[2].name == "等待中"
    assert cfg.statuses[3].name == "待確認"
    assert cfg.quarter_field.quarters[1] == Quarter("2027 Q1", "2027-01-01", 90)
    # 甘特圖分頁不列欄位（GitHub 不讓甘特圖指定顯示欄位），其他版型的分頁都有欄位
    assert [view.name for view in cfg.views if view.layout == "ROADMAP"] == ["部門｜甘特圖", "部門｜專案時間軸", "我的｜甘特圖"]
    assert all(view.fields == () for view in cfg.views if view.layout == "ROADMAP")
    assert all(view.fields for view in cfg.views if view.layout != "ROADMAP")


def test_bad_layout_rejected(tmp_path):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, lambda raw: raw["views"][0].update(layout="GRID"))
    assert "部門｜看板" in str(info.value)
    assert "GRID" in str(info.value)


def test_missing_key_rejected(tmp_path):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, lambda raw: raw.pop("org"))
    assert "org" in str(info.value)


def test_duplicate_view_name_rejected(tmp_path):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, lambda raw: raw["views"][1].update(name=raw["views"][0]["name"]))
    assert "部門｜看板" in str(info.value)


def test_report_render_and_exit_code():
    report = Report()
    report.add("created", "標籤「其他」")
    assert report.exit_code() == 0
    report.add("failed", "組織還沒有 Issue field：組別")
    assert report.exit_code() == 1
    text = report.render()
    assert "沒做成" in text
    assert "組織還沒有 Issue field：組別" in text


# ---------------------------------------------------------------- 必填鍵


@pytest.mark.parametrize("key", TOP_LEVEL_KEYS)
def test_every_top_level_key_is_required(tmp_path, key):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, lambda raw: raw.pop(key))
    assert key in str(info.value)


@pytest.mark.parametrize(
    "path, key",
    [
        (("project",), "title"),
        (("project",), "short_description"),
        (("project",), "readme_template"),
        (("statuses", 0), "color"),
        (("quarter_field",), "name"),
        (("quarter_field", "quarters", 0), "days"),
        (("labels", 0), "color"),
        (("views", 0), "filter"),
        (("views", 0), "fields"),
        (("views", 0), "manual"),
        (("extra_repos", 0), "private"),
        (("files", 0), "template"),
    ],
)
def test_nested_keys_are_required(tmp_path, path, key):
    def change(raw):
        node = raw
        for step in path:
            node = node[step]
        del node[key]

    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, change)
    assert key in str(info.value)


# ---------------------------------------------------------------- 值的檢查


def test_bad_status_color_rejected(tmp_path):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, lambda raw: raw["statuses"][1].update(color="TEAL"))
    assert "進行中" in str(info.value)
    assert "TEAL" in str(info.value)


def test_label_color_is_loaded_as_is(tmp_path):
    """標籤顏色是不含 # 的 6 位十六進位，原樣讀進來，不套用看板狀態的顏色表。"""
    cfg = load_modified(tmp_path, lambda raw: raw["labels"][0].update(color="ff00aa"))
    assert cfg.labels[0].color == "ff00aa"


@pytest.mark.parametrize("start", ["2027/01/01", "2027-1-1", "2027-13-45", "20270101", ""])
def test_bad_quarter_start_rejected(tmp_path, start):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, lambda raw: raw["quarter_field"]["quarters"][1].update(start=start))
    assert "2027 Q1" in str(info.value)


@pytest.mark.parametrize("fields", [["Title"], ["Title", "Status"]], ids=["one-field", "two-fields"])
@pytest.mark.parametrize("name", ["部門｜甘特圖", "我的｜甘特圖"])
def test_roadmap_view_with_visible_fields_is_rejected(tmp_path, name, fields):
    """GitHub 不讓甘特圖分頁指定顯示欄位（建立時帶了會被拒絕）：設定檔先擋下來，不要等到真跑才失敗。"""

    def change(raw):
        view = next(view for view in raw["views"] if view["name"] == name)
        assert view["layout"] == "ROADMAP"
        view["fields"] = fields

    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, change)
    message = str(info.value)
    assert name in message and "ROADMAP" in message and "fields" in message  # 指出哪個分頁、哪個鍵
    assert "\n" not in message  # 白話一行


def test_wrong_type_rejected_instead_of_split_into_characters(tmp_path):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, lambda raw: raw["views"][0].update(fields="Title"))
    assert "部門｜看板" in str(info.value)


@pytest.mark.parametrize("view_name", ["部門｜工作紀錄", "部門｜看板"], ids=["table-view", "board-view"])
@pytest.mark.parametrize("value", ["false", "true", 0, 1, None, [], ""], ids=repr)
def test_show_hierarchy_must_be_a_json_boolean(tmp_path, view_name, value):
    """網頁步驟只認真正的 true、false：別的值（例：文字 "false"）會被悄悄略過，請人去關掉的那一句就不見了，所以設定檔先擋下來。"""

    def change(raw):
        view = next(view for view in raw["views"] if view["name"] == view_name)
        view["manual"]["show_hierarchy"] = value

    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, change)
    message = str(info.value)
    assert view_name in message and "show_hierarchy" in message  # 指出哪個分頁、哪個鍵
    assert "true 或 false" in message
    assert "\n" not in message  # 白話一行


def test_empty_statuses_and_quarters_rejected(tmp_path):
    with pytest.raises(ConfigError, match="statuses"):
        load_modified(tmp_path, lambda raw: raw.update(statuses=[]))
    with pytest.raises(ConfigError, match="quarters"):
        load_modified(tmp_path, lambda raw: raw["quarter_field"].update(quarters=[]))


def test_config_saved_with_a_byte_order_mark_still_loads(tmp_path):
    """記事本之類的程式會把 UTF-8 檔存成「附 BOM」：那三個位元組不是設定內容，要略過。"""
    path = tmp_path / "board-config.json"
    path.write_bytes(b"\xef\xbb\xbf" + REAL_CONFIG.read_bytes())
    assert load_config(path) == load_config(REAL_CONFIG)


def test_unreadable_file_and_broken_json_are_config_errors(tmp_path):
    with pytest.raises(ConfigError, match="讀不到"):
        load_config(tmp_path / "nope.json")
    broken = tmp_path / "broken.json"
    broken.write_text('{"org": ', encoding="utf-8")
    with pytest.raises(ConfigError, match="格式有誤"):
        load_config(broken)


# ---------------------------------------------------------------- 讀進來的樣子


def test_loaded_config_is_frozen_and_lists_are_tuples():
    cfg = load_config(REAL_CONFIG)
    for items in (
        cfg.statuses,
        cfg.issue_fields,
        cfg.issue_types,
        cfg.labels,
        cfg.default_labels_to_remove,
        cfg.views,
        cfg.extra_repos,
        cfg.files,
        cfg.ui_steps,
        cfg.quarter_field.quarters,
        cfg.views[0].fields,
    ):
        assert isinstance(items, tuple)
    assert cfg.extra_repos[0].private is True
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.org = "other"
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.views[0].name = "other"


def test_manual_keeps_the_key_order_of_the_config_file(tmp_path):
    """Task 3 照這個順序產生網頁步驟，所以 manual 不能被重新排序。"""
    manual = {"sort_by": "優先級", "column_by": "Status", "add_fields": ["Type"]}
    cfg = load_modified(tmp_path, lambda raw: raw["views"][0].update(manual=manual))
    assert list(cfg.views[0].manual) == ["sort_by", "column_by", "add_fields"]


# ---------------------------------------------------------------- 真的設定檔的分頁

# 設定檔的分頁順序，也是新建分頁的順序、新看板上分頁標籤的順序：部門共同排在各組前面（跟網頁上的分頁、組別選項的順序一致），
# 等待中接在兩週內到期後面，工作紀錄再接在等待中後面。
REAL_VIEW_NAMES = [
    "部門｜看板",
    "部門｜列表",
    "部門｜甘特圖",
    "部門｜專案時間軸",
    "部門｜本季專案",
    "部門｜兩週內到期",
    "部門｜等待中",
    "部門｜工作紀錄",
    "部門共同｜看板",
    "第一組｜看板",
    "第二組｜看板",
    "第三組｜看板",
    "我的｜看板",
    "我的｜列表",
    "我的｜甘特圖",
]


def test_real_config_view_order_and_the_work_log_view():
    """設定檔的分頁名稱與順序，加上新增的「部門｜工作紀錄」的每一項設定，都逐字釘住。"""
    views = load_config(REAL_CONFIG).views

    assert [view.name for view in views] == REAL_VIEW_NAMES

    work_log = next(view for view in views if view.name == "部門｜工作紀錄")
    assert work_log.layout == "TABLE"
    assert work_log.filter == "-status:已取消"
    assert work_log.fields == ("Title", "組別", "Assignees", "Status", "近況", "Updated", "Closed")
    # manual 只寫進網頁步驟、不送給 GitHub，值是寫給人看的文字（排序那一項連方向都寫在裡面）；
    # 網頁步驟照鍵的順序寫，所以連順序一起釘；show_hierarchy 是 JSON 的 false（不是 0 或文字）：分頁建好要請人去關掉
    assert list(work_log.manual.items()) == [
        ("group_by", "Assignees"),
        ("sort_by", "Updated（新到舊）"),
        ("show_hierarchy", False),
        ("add_fields", ["Type"]),
    ]
    assert work_log.manual["show_hierarchy"] is False


def test_real_config_project_timeline_is_a_roadmap_without_the_projects_themselves_but_with_their_sub_tasks():
    """專案時間軸：篩掉專案本身與已取消，留下專案底下的任務、例行與子任務（整串篩選逐字釘住，所以它不排除子任務）；
    部門甘特圖則排除子任務。甘特圖不列欄位，在 test_load_real_config 檢查。"""
    views = {view.name: view for view in load_config(REAL_CONFIG).views}
    timeline, department = views["部門｜專案時間軸"], views["部門｜甘特圖"]

    assert timeline.layout == "ROADMAP"
    assert timeline.filter == "-status:已取消 -type:專案"
    assert "type:子任務" in department.filter


def test_real_config_statuses_put_pending_confirmation_between_waiting_and_done():
    """狀態選項的順序就是看板上每一欄的順序：待確認（負責人做完交付了，等提出的人確認）排在等待中與已完成之間，綠色。"""
    statuses = load_config(REAL_CONFIG).statuses

    assert [status.name for status in statuses] == ["待辦事項", "進行中", "等待中", "待確認", "已完成", "已暫停", "已取消"]
    pending = statuses[3]
    assert pending.color == "GREEN"
    assert pending.description == "做完交付了，等提出的人確認"


def test_real_config_waiting_view_lists_waiting_and_pending_confirmation():
    """部門｜等待中：兩種狀態（卡住在等別人、做完等提出的人確認）的單放在同一個列表，一張一張看，最久沒更新的在最上面；
    兩週內到期不再列待確認的單（已經交付了，不算還要趕的）。manual 的鍵順序就是網頁步驟的順序，連順序一起釘。"""
    views = {view.name: view for view in load_config(REAL_CONFIG).views}
    waiting = views["部門｜等待中"]

    assert waiting.layout == "TABLE"
    assert waiting.filter == "status:等待中,待確認"
    assert waiting.fields == ("Title", "組別", "Assignees", "Status", "近況", "Updated")  # 要有狀態欄：同一個人底下分得出兩種
    assert list(waiting.manual.items()) == [
        ("group_by", "Assignees"),
        ("sort_by", "Updated（舊到新）"),
        ("show_hierarchy", False),
        ("add_fields", ["Type"]),
    ]
    assert views["部門｜兩週內到期"].filter == "截止日:<=@today+14d -status:已完成,已取消,待確認"


# 每個表格分頁都寫明 Show hierarchy 要打開還是關掉：GitHub 新建的表格分頁是打開的（子任務收在上層底下），
# 兩週內到期、等待中、工作紀錄這種要一眼看到每一個子任務的列表要關掉；API 讀不到這個設定，只能寫在網頁步驟裡請人去設。
SHOW_HIERARCHY = {
    "部門｜列表": True,
    "部門｜本季專案": True,
    "部門｜兩週內到期": False,
    "部門｜等待中": False,
    "部門｜工作紀錄": False,
    "我的｜列表": True,
}


def test_real_config_states_show_hierarchy_for_every_table_view_and_only_for_them():
    views = {view.name: view for view in load_config(REAL_CONFIG).views}

    assert {name for name, view in views.items() if view.layout == "TABLE"} == set(SHOW_HIERARCHY)  # 一個不漏、不多
    assert {name for name, view in views.items() if "show_hierarchy" in view.manual} == set(SHOW_HIERARCHY)
    for name, wanted in SHOW_HIERARCHY.items():
        assert views[name].manual["show_hierarchy"] is wanted, name  # 要是 JSON 的 true 或 false，不是 1、0 或文字


def test_real_config_quarter_projects_and_due_soon_group_by_team_and_split_sorting_and_hierarchy():
    """定：本季專案與兩週內到期都依組別分區；本季專案先排優先級、子任務收在上層底下，兩週內到期先排截止日、子任務一張張攤開。
    manual 的鍵順序就是網頁步驟的順序，連排序寫成清單也一起釘。"""
    views = {view.name: view for view in load_config(REAL_CONFIG).views}

    assert list(views["部門｜本季專案"].manual.items()) == [
        ("group_by", "組別"),
        ("sort_by", ["優先級", "截止日"]),
        ("show_hierarchy", True),
    ]
    assert list(views["部門｜兩週內到期"].manual.items()) == [
        ("group_by", "組別"),
        ("sort_by", ["截止日", "優先級"]),
        ("show_hierarchy", False),
        ("add_fields", ["Type"]),
    ]


# ---------------------------------------------------------------- 檔案：範本（template）或原樣上傳的檔案（source），擇一

BOTH_OR_NEITHER = (
    "設定檔的檔案「docs/x.pdf」：template（範本，代入後寫上去）和 source（原樣上傳的檔案）要寫其中一個，不能都寫也不能都不寫"
)


def add_file(entry):
    """在設定檔的 files 最後加一個檔案項目（repo 與 path 固定，其餘照 entry）。"""

    def change(raw):
        raw["files"].append({"repo": "tasks", "path": "docs/x.pdf", **entry})

    return change


def test_a_file_can_be_a_source_uploaded_as_is_and_then_has_no_template(tmp_path):
    spec = load_modified(tmp_path, add_file({"source": "../docs/x.pdf"})).files[-1]

    assert spec == FileSpec("tasks", "docs/x.pdf", source="../docs/x.pdf")
    assert spec.source == "../docs/x.pdf" and spec.template == ""


def test_a_file_that_is_a_template_has_no_source():
    spec = load_config(REAL_CONFIG).files[0]
    assert spec.template and spec.source == ""


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param({"template": "t.md", "source": "x.pdf"}, id="both"),
        pytest.param({"template": "", "source": "x.pdf"}, id="both-template-empty"),
        pytest.param({"template": "t.md", "source": ""}, id="both-source-empty"),
        pytest.param({}, id="neither"),
    ],
)
def test_a_file_needs_exactly_one_of_template_and_source(tmp_path, entry):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, add_file(entry))
    assert str(info.value) == BOTH_OR_NEITHER  # 白話一行，指出是哪個檔案


@pytest.mark.parametrize("key", ["template", "source"])
def test_an_empty_template_or_source_is_written_but_invalid(tmp_path, key):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, add_file({key: ""}))
    message = str(info.value)
    assert "docs/x.pdf" in message and f"{key} 不能是空的" in message
    assert "\n" not in message


@pytest.mark.parametrize("key, value", [("source", 5), ("source", None), ("template", ["t.md"])])
def test_a_template_or_source_that_is_not_text_is_rejected(tmp_path, key, value):
    with pytest.raises(ConfigError) as info:
        load_modified(tmp_path, add_file({key: value}))
    message = str(info.value)
    assert "docs/x.pdf" in message and f"{key} 要寫成文字" in message


# ---------------------------------------------------------------- 真的設定檔的檔案


def test_real_config_puts_the_ai_manual_files_right_after_the_tasks_readme():
    files = load_config(REAL_CONFIG).files

    index = files.index(FileSpec("tasks", "README.md", "templates/tasks-README.md"))
    assert files[index + 1 : index + 3] == (
        FileSpec("tasks", "AGENTS.md", "templates/tasks-AGENTS.md"),
        FileSpec("tasks", "CLAUDE.md", "templates/tasks-CLAUDE.md"),
    )


def test_real_config_puts_the_skill_and_then_the_guide_pdf_right_after_the_tasks_claude_md():
    """skill 範本放進 tasks 的 skills/，說明書 PDF 原樣放進 tasks 的 docs/（不經範本代入）：依序接在 tasks 的 CLAUDE.md 後面、組織首頁前面。"""
    files = load_config(REAL_CONFIG).files

    index = files.index(FileSpec("tasks", "CLAUDE.md", "templates/tasks-CLAUDE.md"))
    skill, guide, after = files[index + 1 : index + 4]
    assert skill == FileSpec("tasks", "skills/kanban-progress/SKILL.md", "templates/skill/kanban-progress/SKILL.md")
    assert (guide.repo, guide.path, guide.template) == ("tasks", "docs/kanban-guide.pdf", "")
    assert guide.source.endswith(".pdf") and (REAL_CONFIG.parent / guide.source).is_file()  # 來源檔真的在
    assert after == FileSpec(".github-private", "profile/README.md", "templates/org-profile-README.md")


# ---------------------------------------------------------------- 真的設定檔的網頁步驟

# 看板要設好的 GitHub 內建 workflow：建置報告的網頁步驟每一個都要提到，
# 漏一個，照報告做的人就不會去設（例：沒提到 Auto-close issue，狀態改成已完成就不會自動關閉工作項目）。
BUILTIN_WORKFLOWS = [
    "Auto-add to project",
    "Auto-add sub-issues to project",
    "Item added to project",
    "Item closed",
    "Item reopened",
    "Auto-archive items",
    "Auto-close issue",
]


def test_real_config_ui_steps_mention_every_builtin_workflow():
    steps = load_config(REAL_CONFIG).ui_steps
    missing = [name for name in BUILTIN_WORKFLOWS if not any(name in step for step in steps)]
    assert not missing, "網頁步驟沒有提到這些內建 workflow：" + "、".join(missing)


# ---------------------------------------------------------------- 報告


def test_report_render_lists_five_sections_in_order_and_marks_empty_ones():
    report = Report()
    report.add("kept", "標籤「其他」")
    text = report.render()
    headings = ["新建", "更新", "本來就有", "沒做成", "要在網頁上做的步驟"]
    positions = [text.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert text.count("（無）") == 4
    assert "標籤「其他」" in text


def test_report_add_rejects_unknown_kind():
    with pytest.raises(ValueError):
        Report().add("oops", "x")
