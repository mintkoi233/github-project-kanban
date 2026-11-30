"""kanban.repo 的測試：額外 repo、標籤、範本代入、檔案寫入。

全程用 FakeGh（假的 GitHub），不呼叫真的 gh。
"""
import base64
import hashlib
import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote

import pytest

from kanban.config import ConfigError, FileSpec, load_config
from kanban.gh import GhError
from kanban.project import ProjectState, ViewState
from kanban.repo import (
    PENDING,
    build_context,
    ensure_files,
    ensure_labels,
    ensure_repo,
    render,
    render_template,
)
from kanban.report import Report
from tests.fake_gh import FakeGh

ROOT = Path(__file__).resolve().parent.parent
CFG = load_config(ROOT / "board-config.json")
ORG, MAIN = CFG.org, CFG.repo
EXTRA = CFG.extra_repos[0]  # .github-private
PROJECT_URL = f"https://github.com/orgs/{ORG}/projects/1"


def refuse(*args):
    """GitHub 拒絕（REST 與 GraphQL 的 handler 都能用）。"""
    raise GhError("Resource not accessible")


def not_found(*args):
    raise GhError("Not Found")


def make_state(views=()):
    return ProjectState(
        id="P_1",
        number=1,
        url=PROJECT_URL,
        title=CFG.project.title,
        short_description="",
        readme="",
        fields={},
        views=tuple(views),
        status_counts={},
    )


def board_view(number, name):
    return ViewState(f"V_{number}", number, name, "TABLE_LAYOUT", None, ())


# ---------------------------------------------------------------- render：{{鍵}} 代入


def test_render_replaces_every_key():
    context = {"org": "your-org", "view:部門｜看板": "https://x/views/1"}
    text = "[{{org}}]({{view:部門｜看板}}) 再一次 {{org}}"
    assert render(text, context) == "[your-org](https://x/views/1) 再一次 your-org"


def test_render_unknown_key_fails():
    with pytest.raises(ConfigError) as info:
        render("a {{x}}", {})
    assert "x" in str(info.value)


def test_render_lists_every_unknown_key_once():
    with pytest.raises(ConfigError) as info:
        render("{{a}} {{b}} {{a}} {{org}}", {"org": "o"})
    message = str(info.value)
    assert "{{a}}" in message and "{{b}}" in message
    assert message.count("{{a}}") == 1
    assert "{{org}}" not in message  # 有值的鍵不用提


def test_render_whitespace_inside_braces_is_part_of_the_key():
    """{{ org }} 不會被當成 org：寧可報錯，也不能讓沒替換的 {{...}} 寫上 GitHub。"""
    with pytest.raises(ConfigError):
        render("{{ org }}", {"org": "o"})


def test_render_leaves_single_braces_and_dollar_variables_alone():
    text = '{"a": 1} ${HOME} {x}'
    assert render(text, {}) == text


# ---------------------------------------------------------------- render_template：讀範本檔再代入


def test_render_template_reads_a_utf8_file(tmp_path):
    (tmp_path / "t.md").write_text("# {{project_title}}\n中文｜全形\n", encoding="utf-8")
    assert render_template(tmp_path, "t.md", {"project_title": "看板"}) == "# 看板\n中文｜全形\n"


def test_render_template_line_endings_become_lf(tmp_path):
    """範本在 Windows 上被存成 CRLF 也一樣：寫上 GitHub 的內容在每台電腦都相同。"""
    (tmp_path / "t.md").write_bytes("第一行\r\n第二行\r\n".encode("utf-8"))
    assert render_template(tmp_path, "t.md", {}) == "第一行\n第二行\n"


def test_render_template_ignores_a_byte_order_mark(tmp_path):
    """範本被存成「UTF-8 附 BOM」：BOM 不是內容，不能被寫上 GitHub 變成檔案開頭的怪字元。"""
    (tmp_path / "t.md").write_bytes(b"\xef\xbb\xbf" + "# {{project_title}}\n".encode("utf-8"))
    text = render_template(tmp_path, "t.md", {"project_title": "看板"})
    assert text == "# 看板\n"
    assert "﻿" not in text


@pytest.mark.parametrize("content", [None, b"\xff\xfe\x00"], ids=["missing", "not-utf8"])
def test_render_template_unreadable_names_the_template(tmp_path, content):
    if content is not None:
        (tmp_path / "t.md").write_bytes(content)
    with pytest.raises(ConfigError, match="t.md"):
        render_template(tmp_path, "t.md", {})


def test_render_template_unknown_key_names_the_template_and_the_key(tmp_path):
    (tmp_path / "t.md").write_text("連結：{{view:沒有這個分頁}}", encoding="utf-8")
    with pytest.raises(ConfigError) as info:
        render_template(tmp_path, "t.md", {})
    assert "t.md" in str(info.value) and "{{view:沒有這個分頁}}" in str(info.value)


def test_every_real_template_renders_with_the_real_context():
    """設定檔列的範本、跟範本裡用到的鍵要對得上：每個鍵都找得到值，沒有任何 {{...}} 留下來。"""
    views = [board_view(number, spec.name) for number, spec in enumerate(CFG.views, start=1)]
    context = build_context(CFG, make_state(views))
    texts = [render_template(ROOT, spec.template, context) for spec in CFG.files if spec.template]  # source 的檔案不經範本
    texts.append(render_template(ROOT, CFG.project.readme_template, context))
    assert all("{{" not in text and "}}" not in text for text in texts)
    tasks_readme = render_template(ROOT, "templates/tasks-README.md", context)
    assert f"{PROJECT_URL}/views/1" in tasks_readme  # 部門｜看板 是第 1 號


# ---------------------------------------------------------------- 真的範本的內容


def test_no_real_template_has_an_unquoted_at_word_in_a_code_block():
    """PowerShell 把沒加引號的 `@名字` 當成展開變數，參數會不見；範本程式碼區塊裡 @ 開頭的字要加引號。"""
    found = []
    for path in sorted((ROOT / "templates").glob("*.md")):
        name = path.relative_to(ROOT).as_posix()
        in_block = False
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.lstrip().startswith("```"):  # 圍欄那一行（```json 也是）：進出程式碼區塊
                in_block = not in_block
            elif in_block:
                found += [f"{name} 第 {number} 行：{word}" for word in line.split() if word.startswith("@")]
    assert not found, "範本的程式碼區塊裡有沒加引號的 @ 開頭字（PowerShell 會把它吃掉，要加引號）：" + "；".join(found)


def test_tasks_readme_add_section_tells_people_to_fill_the_quarter():
    """「部門｜本季專案」靠季度篩選，網頁上新增時沒填季度，專案就不會出現在那一頁。"""
    text = (ROOT / "templates" / "tasks-README.md").read_text(encoding="utf-8")
    assert "\n## 新增工作項目\n" in text, "tasks-README.md 少了「## 新增工作項目」這一節"
    section = text.split("\n## 新增工作項目\n", 1)[1].split("\n## ", 1)[0]  # 這一節：到下一個「## 」標題為止
    assert "季度" in section, "tasks-README.md 的「新增工作項目」沒有提到季度"


def test_tasks_agents_sends_every_json_it_tells_the_ai_to_save():
    """手冊叫 AI 存成 JSON 的查詢，都要有送出它的 `gh api graphql --input` 指令，不然照著做會停在半路。"""
    text = (ROOT / "templates" / "tasks-AGENTS.md").read_text(encoding="utf-8")
    saved = sorted(set(re.findall(r"存成 `([A-Za-z0-9-]+\.json)`", text)))
    assert saved, "tasks-AGENTS.md 裡找不到「存成 `檔名.json`」這種句子：手冊的寫法改了，這個檢查要跟著改"
    never_sent = [name for name in saved if f"--input {name}" not in text]
    assert not never_sent, "tasks-AGENTS.md 叫 AI 存成這些 JSON 檔，卻沒有一行用 --input 送出它們：" + "、".join(never_sent)


def markdown_rows(text, cells):
    """一段文字裡的 Markdown 表格列（以 | 開頭的行）：每列是去掉前後空白的格子清單，一定是 cells 格；表頭與分隔線也在裡面，用的人自己跳過。"""
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    wrong = [row for row in rows if len(row) != cells]
    assert not wrong, f"表格的每一列要剛好 {cells} 格，這幾列不是：{wrong}"
    return rows


def test_tasks_agents_body_sections_required_match_the_readme():
    """手冊的內文段落哪些必填、什麼時候必填，要跟 tasks 說明的欄位表一樣。"""
    agents = (ROOT / "templates" / "tasks-AGENTS.md").read_text(encoding="utf-8")
    readme = (ROOT / "templates" / "tasks-README.md").read_text(encoding="utf-8")
    # 手冊「| 類型 | 段落 |」那張表：每個內文段落在哪些類型標了「必填」（連同標註的整句）；沒標必填的段落也記下來，tasks 的說明那邊要寫選填
    table = re.search(r"^\| 類型 \| 段落 \|\n((?:\|[^\n]*\n)+)", agents, flags=re.M)
    assert table, "tasks-AGENTS.md 找不到表頭是「| 類型 | 段落 |」的表：手冊的寫法改了，這個檢查要跟著改"
    required_in = {}  # 段落名稱 → [(類型, 標註)]，只收標了「必填」的
    for kind, cell in markdown_rows(table.group(1), 2)[1:]:  # 第一列是分隔線
        for section, note in re.findall(r"`### ([^`]+)`(?:（([^）]*)）)?", cell):
            required = required_in.setdefault(section, [])
            if "必填" in note:
                required.append((kind, note))
    assert required_in, "tasks-AGENTS.md 的「| 類型 | 段落 |」表裡找不到 `### 段落名稱`：手冊的寫法改了，這個檢查要跟著改"
    fields = re.search(r"^## 欄位[^\n]*\n(.*?)(?=^## |\Z)", readme, flags=re.M | re.S)
    assert fields, "tasks-README.md 找不到「## 欄位」這一段"
    rows = {name: (fill, need) for name, fill, need in markdown_rows(fields.group(1), 3)[2:]}  # 前兩列是表頭與分隔線
    problems = []
    for section, required in required_in.items():
        name = f"{section}（詳細）" if f"{section}（詳細）" in rows else section  # 「近況」是欄位，它的內文段落那一列叫「近況（詳細）」
        fill, need = rows.get(name, ("", ""))
        if "內文" not in fill:  # 內文段落的那一列，「填什麼」都標了（內文）；找到的若是同名的欄位，就不是這一列
            problems.append(f"tasks 的說明的欄位表找不到內文段落「{section}」那一列")
            continue
        if need == "選填":
            readme_types, when = [], ""
        else:
            types, _, when = need.partition("，")  # 「專案，開始以後」：逗號前是哪些類型必填，逗號後是什麼時候
            readme_types = types.split("、")
        wrong_when = [kind for kind, note in required if ("開始以後" in note) != ("開始以後" in when)]
        if {kind for kind, _ in required} != set(readme_types) or wrong_when:
            handbook = "、".join(f"{kind}（{note}）" for kind, note in required) or "沒有任何類型必填"
            problems.append(f"內文段落「{section}」：給 AI 的手冊寫「{handbook}」，tasks 的說明（「{name}」那一列）寫「{need}」")
    assert not problems, "；".join(problems) + "。給 AI 的手冊跟 tasks 的說明要一起改"


# ---------------------------------------------------------------- build_context


def test_build_context_view_urls():
    state = make_state([board_view(1, "部門｜看板"), board_view(5, "我的｜列表")])

    context = build_context(CFG, state)

    # 分頁網址用看板上讀到的編號
    assert context["view:部門｜看板"] == "https://github.com/orgs/your-org/projects/1/views/1"
    assert context["view:我的｜列表"] == f"{PROJECT_URL}/views/5"
    assert context["org"] == ORG
    assert context["repo"] == MAIN
    assert context["project_title"] == CFG.project.title
    assert context["project_number"] == "1"
    assert context["project_url"] == PROJECT_URL
    assert "view:部門｜列表" not in context  # 看板上沒有的分頁就是沒有：真跑時缺了要讓範本代入失敗


def test_build_context_duplicate_view_names_use_the_smallest_number():
    state = make_state([board_view(7, "我的｜看板"), board_view(3, "我的｜看板")])
    assert build_context(CFG, state)["view:我的｜看板"] == f"{PROJECT_URL}/views/3"


def test_build_context_preview_only_fills_the_views_that_are_not_on_the_board_yet():
    state = make_state([board_view(1, "部門｜看板")])

    context = build_context(CFG, state, preview_new_views=True)

    assert context["view:部門｜看板"] == f"{PROJECT_URL}/views/1"  # 已經有的用真的編號
    for spec in CFG.views[1:]:
        assert context[f"view:{spec.name}"] == f"{PROJECT_URL}/views/{PENDING}"
    assert PENDING == "（建立後產生）"


# ---------------------------------------------------------------- ensure_repo


def repo_fake(exists, overrides=None):
    handlers = {
        ("GET", f"/repos/{ORG}/{EXTRA.name}"): (lambda m, p, b: {"name": EXTRA.name}) if exists else not_found,
        ("POST", f"/orgs/{ORG}/repos"): lambda m, p, b: {"name": b["name"]},
    }
    handlers.update(overrides or {})
    return FakeGh(rest_handlers=handlers)


def test_extra_repo_created_when_missing():
    fake = repo_fake(exists=False)
    report = Report()

    ensure_repo(fake, ORG, EXTRA, report, False)

    body = {"name": ".github-private", "description": EXTRA.description, "private": True}
    assert fake.mutations == [("rest", "POST", f"/orgs/{ORG}/repos", body)]
    assert len(report.created) == 1 and EXTRA.name in report.created[0] and "私人" in report.created[0]
    assert report.failed == []


@pytest.mark.parametrize("dry", [False, True])
def test_extra_repo_kept_when_present(dry):
    fake = repo_fake(exists=True)
    report = Report()
    ensure_repo(fake, ORG, EXTRA, report, dry)
    assert fake.mutations == []
    assert len(report.kept) == 1 and EXTRA.name in report.kept[0]
    assert report.created == []


def test_extra_repo_dry_run_only_says_what_it_would_do():
    fake = repo_fake(exists=False)
    report = Report()
    ensure_repo(fake, ORG, EXTRA, report, True)
    assert fake.mutations == []
    assert len(report.created) == 1 and report.created[0].startswith("（試跑）會建立")


def test_extra_repo_lookup_failure_other_than_not_found_does_not_create_it():
    """查不到 repo 的原因不是「沒有」（例如沒權限）：不能當成沒有就去建。"""
    fake = repo_fake(exists=True, overrides={("GET", f"/repos/{ORG}/{EXTRA.name}"): refuse})
    report = Report()
    ensure_repo(fake, ORG, EXTRA, report, False)
    assert fake.mutations == []
    assert len(report.failed) == 1 and "Resource not accessible" in report.failed[0]


def test_extra_repo_rejected_create_is_failed_and_does_not_raise():
    fake = repo_fake(exists=False, overrides={("POST", f"/orgs/{ORG}/repos"): refuse})
    report = Report()
    ensure_repo(fake, ORG, EXTRA, report, False)
    assert report.created == []
    assert len(report.failed) == 1
    assert EXTRA.name in report.failed[0] and "Resource not accessible" in report.failed[0]


# ---------------------------------------------------------------- ensure_labels


def labels_fake(existing=(), usage=None):
    """假的 GitHub 標籤：existing 是 repo 上現有的標籤名稱，usage 是 {名稱: (Issue 張數, PR 張數)}，沒列的是 0。"""
    usage = usage or {}

    def label_usage(query, variables):
        issues, pull_requests = usage.get(variables["label"], (0, 0))
        label = {"issues": {"totalCount": issues}, "pullRequests": {"totalCount": pull_requests}}
        return {"repository": {"label": label}}

    base = f"/repos/{ORG}/{MAIN}/labels"
    return FakeGh(
        graphql_handlers={"repository": label_usage},
        rest_handlers={
            ("GET", base): lambda m, p, b: [{"name": n, "color": "ededed", "description": None} for n in existing],
            ("POST", base): lambda m, p, b: {"name": b["name"]},
            ("DELETE", f"{base}/"): lambda m, p, b: None,
        },
    )


def rest_calls(fake, method):
    return [call for call in fake.calls if call[0] == "rest" and call[1] == method]


def test_labels_added_and_unused_defaults_removed():
    fake = labels_fake(existing=["bug", "question"], usage={"question": (1, 0)})
    report = Report()

    ensure_labels(fake, ORG, MAIN, CFG, report, False)

    base = f"/repos/{ORG}/{MAIN}/labels"
    # 設定檔的標籤缺的都建：名稱、顏色、說明照設定檔，順序也照設定檔
    assert [call[2:] for call in rest_calls(fake, "POST")] == [
        (base, {"name": spec.name, "color": spec.color, "description": spec.description}) for spec in CFG.labels
    ]
    assert len(rest_calls(fake, "POST")) == 4
    # 沒人用的預設標籤刪掉；掛在 1 張工作項目上的不動
    assert [call[2] for call in rest_calls(fake, "DELETE")] == [f"{base}/bug"]
    assert len(report.created) == 4 and all(spec.name in line for spec, line in zip(CFG.labels, report.created))
    assert len(report.changed) == 1 and "bug" in report.changed[0]
    (kept,) = [line for line in report.kept if "question" in line]
    assert "掛在 1 張工作項目上" in kept
    assert report.failed == []
    # 只查「存在、而且在要移除名單裡」的標籤有沒有人在用
    assert [call[3] for call in fake.calls if call[0] == "graphql"] == [
        {"org": ORG, "repo": MAIN, "label": "bug"},
        {"org": ORG, "repo": MAIN, "label": "question"},
    ]


def test_label_usage_counts_issues_and_pull_requests():
    fake = labels_fake(existing=["bug", "wontfix"], usage={"bug": (0, 2), "wontfix": (1, 1)})
    report = Report()
    ensure_labels(fake, ORG, MAIN, CFG, report, False)
    assert rest_calls(fake, "DELETE") == []
    assert any("「bug」掛在 2 張工作項目上" in line for line in report.kept)
    assert any("「wontfix」掛在 2 張工作項目上" in line for line in report.kept)


def test_label_usage_query_asks_for_issue_and_pull_request_counts():
    fake = labels_fake(existing=["bug"])
    ensure_labels(fake, ORG, MAIN, CFG, Report(), False)
    (query,) = [call[2] for call in fake.calls if call[0] == "graphql"]
    assert "label(name: $label)" in query and "issues" in query and "pullRequests" in query and "totalCount" in query


def test_label_names_are_url_encoded_in_the_delete_path():
    fake = labels_fake(existing=["good first issue"])
    ensure_labels(fake, ORG, MAIN, CFG, Report(), False)
    assert [call[2] for call in rest_calls(fake, "DELETE")] == [f"/repos/{ORG}/{MAIN}/labels/good%20first%20issue"]


def test_labels_already_there_are_kept_and_not_recreated():
    fake = labels_fake(existing=[spec.name for spec in CFG.labels])
    report = Report()
    ensure_labels(fake, ORG, MAIN, CFG, report, False)
    assert fake.mutations == []
    assert len(report.kept) == 1  # 本來就有的標籤合成一條
    assert all(spec.name in report.kept[0] for spec in CFG.labels)
    assert report.created == [] and report.changed == [] and report.failed == []


def test_labels_only_missing_ones_are_created():
    present, *missing = CFG.labels
    fake = labels_fake(existing=[present.name])
    ensure_labels(fake, ORG, MAIN, CFG, Report(), False)
    assert [call[3]["name"] for call in rest_calls(fake, "POST")] == [spec.name for spec in missing]


def test_labels_existing_ones_are_never_modified():
    """已經有的標籤（顏色、說明被人改過也一樣）不送任何更新。"""
    fake = labels_fake(existing=[spec.name for spec in CFG.labels])
    ensure_labels(fake, ORG, MAIN, CFG, Report(), False)
    assert [call for call in fake.calls if call[0] == "rest" and call[1] != "GET"] == []


def test_labels_dry_run_sends_no_writes():
    fake = labels_fake(existing=["bug", "question"], usage={"question": (1, 0)})
    report = Report()

    ensure_labels(fake, ORG, MAIN, CFG, report, True)

    assert fake.mutations == []
    assert len(report.created) == 4 and all(line.startswith("（試跑）會") for line in report.created)
    assert len(report.changed) == 1 and report.changed[0].startswith("（試跑）會") and "bug" in report.changed[0]
    assert any("掛在 1 張工作項目上" in line for line in report.kept)


def test_labels_usage_unreadable_means_the_default_label_is_not_deleted():
    def broken(query, variables):
        raise GhError("Resource not accessible")

    fake = labels_fake(existing=["bug"])
    fake.graphql_handlers["repository"] = broken
    report = Report()
    ensure_labels(fake, ORG, MAIN, CFG, report, False)
    assert rest_calls(fake, "DELETE") == []
    assert len(report.failed) == 1 and "bug" in report.failed[0] and "Resource not accessible" in report.failed[0]
    assert len(rest_calls(fake, "POST")) == 4  # 別的照做


def test_label_that_github_cannot_find_in_the_usage_query_is_not_deleted():
    fake = labels_fake(existing=["bug"])
    fake.graphql_handlers["repository"] = lambda query, variables: {"repository": {"label": None}}
    report = Report()
    ensure_labels(fake, ORG, MAIN, CFG, report, False)
    assert rest_calls(fake, "DELETE") == []
    assert len(report.failed) == 1 and "bug" in report.failed[0]


def test_labels_unreadable_list_is_failed_and_nothing_else_is_tried():
    fake = labels_fake()
    fake.rest_handlers[("GET", f"/repos/{ORG}/{MAIN}/labels")] = refuse
    report = Report()
    ensure_labels(fake, ORG, MAIN, CFG, report, False)
    assert fake.mutations == []
    assert len(report.failed) == 1 and "Resource not accessible" in report.failed[0]


def test_rejected_label_writes_are_failed_and_the_rest_continue():
    fake = labels_fake(existing=["bug"])
    fake.rest_handlers[("POST", f"/repos/{ORG}/{MAIN}/labels")] = refuse
    fake.rest_handlers[("DELETE", f"/repos/{ORG}/{MAIN}/labels/")] = refuse
    report = Report()

    ensure_labels(fake, ORG, MAIN, CFG, report, False)

    assert report.created == [] and report.changed == []
    assert len(report.failed) == 5  # 4 個建立、1 個刪除都被拒絕
    assert len(rest_calls(fake, "POST")) == 4  # 第一個被拒絕，後面的照樣送
    assert all("Resource not accessible" in line for line in report.failed)


# ---------------------------------------------------------------- ensure_files


def raw_of(content):
    """假的 GitHub 存的內容的位元組：文字用 UTF-8，位元組原樣。"""
    return content.encode("utf-8") if isinstance(content, str) else content


def sha_of(content):
    """GitHub 給每個檔案的指紋，也就是 git 的 blob SHA-1：sha1(b"blob " + 位元組數 + b"\\0" + 內容)。

    content 是位元組，或文字（用它的 UTF-8 位元組算）。
    """
    data = raw_of(content)
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


USER = {"login": "some-user", "id": 4242}  # 假的登入帳號
NOREPLY = {"name": "some-user", "email": "4242+some-user@users.noreply.github.com"}
ONE_MB = 1_000_000  # GitHub 一般的讀法（回 base64 內容）讀不了更大的檔案，只有 raw 讀法才行


def folder_listing(stored, repo, folder):
    """資料夾的內容（folder 是空字串就是 repo 的最上層）：直接放在裡面的檔案各一筆，更深的檔案算成子資料夾一筆。"""
    prefix = f"{folder}/" if folder else ""
    entries = {}
    for (key_repo, key_path), content in stored.items():
        if key_repo != repo or not key_path.startswith(prefix):
            continue
        name, slash, _ = key_path[len(prefix) :].partition("/")
        path = prefix + name
        if slash:  # 子資料夾：它的 sha 是那棵樹的，這裡用不到，隨便給一個
            entries[name] = {"name": name, "path": path, "sha": sha_of(f"tree {path}"), "size": 0, "type": "dir"}
        else:
            data = raw_of(content)
            entries[name] = {"name": name, "path": path, "sha": sha_of(data), "size": len(data), "type": "file"}
    return [entries[name] for name in sorted(entries)]


def contents_fake(files=None, missing="Not Found", user=USER):
    """假的 GitHub 檔案：files 是 {(repo, 路徑): 內容}，內容是文字（存成 UTF-8）或位元組（二進位檔）。

    跟真的 GitHub 一樣：
    - 讀檔案路徑回 sha（git 的 blob SHA-1）與 base64 內容（含換行）；超過 1 MB 的檔案，一般讀法拿不到內容，丟錯。
    - 讀資料夾路徑（repo 的最上層是 .../contents）回一份清單：直接放在裡面的每個檔案與子資料夾各一筆
      （name、path、sha、size、type 是 file 或 dir），不管檔案多大。
    - 兩者都不是就丟 missing（空的 repo 是 This repository is empty.）。

    GET /user（目前登入的帳號）回 user；user 是例外物件就丟出那個例外，其他東西原樣回傳。
    """
    stored = dict(files or {})

    def read(method, path, body):
        repo, _, rest = path.removeprefix(f"/repos/{ORG}/").partition("/contents")
        file_path = unquote(rest.removeprefix("/"))
        content = stored.get((repo, file_path))
        if content is not None:
            data = raw_of(content)
            if len(data) > ONE_MB:
                raise GhError("This API returns blobs up to 1 MB in size.")
            encoded = base64.encodebytes(data).decode("ascii")
            return {
                "type": "file",
                "path": file_path,
                "size": len(data),
                "sha": sha_of(data),
                "encoding": "base64",
                "content": encoded,
            }
        entries = folder_listing(stored, repo, file_path)
        if not entries:
            raise GhError(missing)
        return entries

    def write(method, path, body):
        return {"content": {"path": path}}

    def whoami(method, path, body):
        if isinstance(user, Exception):
            raise user
        return dict(user) if isinstance(user, dict) else user

    return FakeGh(
        rest_handlers={("GET", "/user"): whoami, ("GET", f"/repos/{ORG}/"): read, ("PUT", f"/repos/{ORG}/"): write}
    )


def user_reads(fake):
    """讀了幾次「目前登入的帳號」（GET /user）。"""
    return [call for call in fake.calls if call[:3] == ("rest", "GET", "/user")]


def files_cfg(*specs):
    return replace(CFG, files=tuple(specs))


TEMPLATE = "# {{project_title}}\n看板入口：{{project_url}}｜中文、全形標點、「引號」與罕用字 𠮷 都要原樣寫回去。\n"
CONTEXT = {"project_title": "部門專案看板", "project_url": PROJECT_URL}


def readme_setup(tmp_path):
    (tmp_path / "t.md").write_text(TEMPLATE, encoding="utf-8")
    return files_cfg(FileSpec(MAIN, "README.md", "t.md")), render(TEMPLATE, CONTEXT)


def test_file_roundtrip_chinese(tmp_path):
    cfg, expected = readme_setup(tmp_path)
    url = f"/repos/{ORG}/{MAIN}/contents/README.md"

    # GitHub 上已經是這個內容（base64 的 UTF-8 中文）：本來就有，一個寫入都不送
    fake = contents_fake({(MAIN, "README.md"): expected})
    report = Report()
    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False)
    assert fake.mutations == []
    assert len(report.kept) == 1 and "README.md" in report.kept[0]
    assert report.created == [] and report.changed == [] and report.failed == []

    # 內容不同、而且明講要更新：一次 PUT，帶舊檔的 sha，內容解回來就是 render 的結果
    fake = contents_fake({(MAIN, "README.md"): "舊的內容\n"})
    report = Report()
    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False, update_existing=True)
    (call,) = fake.mutations
    assert call[:3] == ("rest", "PUT", url)
    body = call[3]
    assert body["sha"] == sha_of("舊的內容\n")
    assert body["message"] == "看板建置：更新 README.md"
    assert base64.b64decode(body["content"]).decode("utf-8") == expected
    assert set(body) == {"message", "content", "sha", "author", "committer"}
    assert len(report.changed) == 1 and "README.md" in report.changed[0]


def test_a_file_that_differs_is_left_alone_and_reported_unless_the_flag_is_given(tmp_path):
    """GitHub 上的檔案跟範本不同（可能是大家手改過的）：預設一個字都不蓋，只提醒怎麼蓋。"""
    cfg, _ = readme_setup(tmp_path)
    fake = contents_fake({(MAIN, "README.md"): "有人手改過的內容\n"})
    report = Report()

    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False)

    assert fake.mutations == []  # 沒有 PUT
    assert report.manual == [
        f"GitHub 上的 {MAIN}/README.md 跟範本不同，沒有覆蓋；要用範本蓋過去，請加 --update-files 再跑一次"
    ]
    assert report.created == [] and report.changed == [] and report.failed == []
    assert report.kept == []  # 它不是最新的，不能算在「本來就是最新的」裡
    assert user_reads(fake) == []  # 不寫檔案，就不用知道要掛誰的名字


def test_update_existing_puts_the_template_over_a_differing_file_with_its_sha(tmp_path):
    cfg, expected = readme_setup(tmp_path)
    fake = contents_fake({(MAIN, "README.md"): "有人手改過的內容\n"})
    report = Report()

    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False, update_existing=True)

    (call,) = fake.mutations
    assert call[:3] == ("rest", "PUT", f"/repos/{ORG}/{MAIN}/contents/README.md")
    assert call[3]["sha"] == sha_of("有人手改過的內容\n")
    assert base64.b64decode(call[3]["content"]).decode("utf-8") == expected  # 送的是代入後的範本，一個字沒動
    assert len(report.changed) == 1 and "README.md" in report.changed[0]
    assert report.manual == [] and report.failed == []


@pytest.mark.parametrize(
    "on_github",
    [
        pytest.param(lambda text: text.replace("\n", "\r\n"), id="crlf"),
        pytest.param(lambda text: text.rstrip("\n"), id="no-final-newline"),
        pytest.param(lambda text: text + "\n\n", id="extra-blank-lines"),
        pytest.param(lambda text: text.rstrip("\n") + "  \r\n", id="trailing-spaces-and-crlf"),
    ],
)
@pytest.mark.parametrize("update_existing", [False, True], ids=["default", "update-files"])
def test_line_ending_and_trailing_whitespace_differences_do_not_count(tmp_path, on_github, update_existing):
    """只差換行字元（CRLF）或結尾的空白、空行：算一樣，不提醒、也不為了這個去蓋檔案。"""
    cfg, expected = readme_setup(tmp_path)
    fake = contents_fake({(MAIN, "README.md"): on_github(expected)})
    report = Report()

    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False, update_existing=update_existing)

    assert fake.mutations == []
    assert report.manual == [] and report.changed == [] and report.failed == []
    assert len(report.kept) == 1 and "README.md" in report.kept[0]


def test_whitespace_inside_the_text_is_a_real_difference(tmp_path):
    cfg, expected = readme_setup(tmp_path)
    fake = contents_fake({(MAIN, "README.md"): expected.replace("看板入口：", "看板入口： ")})
    report = Report()

    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False)

    assert fake.mutations == [] and len(report.manual) == 1 and report.kept == []


@pytest.mark.parametrize("missing", ["Not Found", "This repository is empty."], ids=["no-file", "empty-repo"])
def test_file_created_when_missing(tmp_path, missing):
    """沒有這個檔案：一般 repo 回 Not Found；空的 repo 讀任何檔案都回 This repository is empty.，一樣是「沒有」。"""
    cfg, expected = readme_setup(tmp_path)
    fake = contents_fake(missing=missing)
    report = Report()

    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False)

    (call,) = fake.mutations
    assert call[:3] == ("rest", "PUT", f"/repos/{ORG}/{MAIN}/contents/README.md")
    body = call[3]
    assert "sha" not in body  # 新增不帶 sha
    assert body["message"] == "看板建置：新增 README.md"
    assert base64.b64decode(body["content"]).decode("utf-8") == expected
    assert body["author"] == NOREPLY and body["committer"] == NOREPLY
    assert len(report.created) == 1 and "README.md" in report.created[0]
    assert report.failed == []


def test_file_in_a_subfolder_uses_the_full_path_and_the_path_in_the_message(tmp_path):
    (tmp_path / "f.yml").write_text("name: {{org}}\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(".github-private", "profile/README.md", "f.yml"))
    fake = contents_fake()

    ensure_files(fake, cfg, {"org": ORG}, tmp_path, Report(), False)

    (call,) = fake.mutations
    assert call[2] == f"/repos/{ORG}/.github-private/contents/profile/README.md"
    assert call[3]["message"] == "看板建置：新增 profile/README.md"


def test_unrendered_key_is_failed_names_the_file_and_the_key_and_is_not_written(tmp_path):
    (tmp_path / "bad.md").write_text("連結：{{view:不存在的分頁}}\n", encoding="utf-8")
    (tmp_path / "good.md").write_text("好的 {{org}}\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "bad.md", "bad.md"), FileSpec(MAIN, "good.md", "good.md"))
    fake = contents_fake()
    report = Report()

    ensure_files(fake, cfg, {"org": ORG}, tmp_path, report, False)

    (line,) = report.failed
    assert f"{MAIN}/bad.md" in line and "{{view:不存在的分頁}}" in line
    # 壞的那個檔案連讀都不讀、更不會寫；好的照寫
    assert not any("bad.md" in call[2] for call in fake.calls)
    assert [call[2] for call in fake.mutations] == [f"/repos/{ORG}/{MAIN}/contents/good.md"]
    assert len(report.created) == 1


def test_missing_template_file_is_failed_and_the_rest_continue(tmp_path):
    (tmp_path / "good.md").write_text("好的\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "x.md", "nope.md"), FileSpec(MAIN, "good.md", "good.md"))
    fake = contents_fake()
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    (line,) = report.failed
    assert f"{MAIN}/x.md" in line and "nope.md" in line
    assert [call[2] for call in fake.mutations] == [f"/repos/{ORG}/{MAIN}/contents/good.md"]


def test_unreadable_file_on_github_is_failed_and_the_rest_continue(tmp_path):
    (tmp_path / "t.md").write_text("內容\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "a.md", "t.md"), FileSpec(MAIN, "b.md", "t.md"))
    fake = contents_fake()

    def read(method, path, body):
        if path.endswith("a.md"):
            raise GhError("Resource not accessible")
        raise GhError("Not Found")

    fake.rest_handlers[("GET", f"/repos/{ORG}/")] = read
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    # 讀 a.md 失敗的原因不是「沒有」：不能當沒有去蓋它；b.md 照常新增
    (line,) = report.failed
    assert "a.md" in line and "Resource not accessible" in line
    assert [call[2] for call in fake.mutations] == [f"/repos/{ORG}/{MAIN}/contents/b.md"]


def test_a_folder_in_place_of_the_file_is_failed_and_not_overwritten(tmp_path):
    (tmp_path / "t.md").write_text("內容\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "docs", "t.md"))
    fake = contents_fake()
    fake.rest_handlers[("GET", f"/repos/{ORG}/")] = lambda m, p, b: [{"name": "a.md", "type": "file"}]
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert fake.mutations == []
    assert len(report.failed) == 1 and f"{MAIN}/docs" in report.failed[0]


def test_rejected_file_write_is_failed_and_does_not_raise(tmp_path):
    cfg, _ = readme_setup(tmp_path)
    fake = contents_fake()
    fake.rest_handlers[("PUT", f"/repos/{ORG}/")] = refuse
    report = Report()

    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False)

    assert report.created == [] and report.changed == []
    assert len(report.failed) == 1 and "Resource not accessible" in report.failed[0]


def test_files_dry_run_sends_no_writes(tmp_path):
    (tmp_path / "t.md").write_text("新內容\n", encoding="utf-8")
    cfg = files_cfg(*(FileSpec(MAIN, name, "t.md") for name in ("new.md", "old.md", "same.md")))
    fake = contents_fake({(MAIN, "old.md"): "舊內容\n", (MAIN, "same.md"): "新內容\n"})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, True, update_existing=True)

    assert fake.mutations == []
    # 真跑會落在哪一類，試跑就記在哪一類
    assert len(report.created) == 1 and report.created[0].startswith("（試跑）會建立") and "new.md" in report.created[0]
    assert len(report.changed) == 1 and report.changed[0].startswith("（試跑）會更新") and "old.md" in report.changed[0]
    assert len(report.kept) == 1 and "same.md" in report.kept[0]
    assert report.failed == []


def test_files_dry_run_without_the_flag_reports_a_differing_file_like_a_real_run_would(tmp_path):
    (tmp_path / "t.md").write_text("新內容\n", encoding="utf-8")
    cfg = files_cfg(*(FileSpec(MAIN, name, "t.md") for name in ("new.md", "old.md")))
    fake = contents_fake({(MAIN, "old.md"): "舊內容\n"})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, True)

    assert fake.mutations == []
    assert len(report.created) == 1 and "new.md" in report.created[0]
    assert report.changed == []  # 真跑不會更新它，試跑也不能說會更新
    assert report.manual == [
        f"GitHub 上的 {MAIN}/old.md 跟範本不同，沒有覆蓋；要用範本蓋過去，請加 --update-files 再跑一次"
    ]


def test_files_already_up_to_date_are_kept_in_one_line(tmp_path):
    (tmp_path / "t.md").write_text("內容\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "a.md", "t.md"), FileSpec(MAIN, "b.md", "t.md"))
    fake = contents_fake({(MAIN, "a.md"): "內容\n", (MAIN, "b.md"): "內容\n"})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert fake.mutations == []
    assert len(report.kept) == 1 and f"{MAIN}/a.md" in report.kept[0] and f"{MAIN}/b.md" in report.kept[0]


# ---------------------------------------------------------------- 檔案的作者：GitHub 的 noreply 位址，個人信箱不進 commit 紀錄


def test_every_file_write_is_signed_with_the_noreply_address_of_the_signed_in_account(tmp_path):
    (tmp_path / "t.md").write_text("新內容\n", encoding="utf-8")
    cfg = files_cfg(*(FileSpec(MAIN, name, "t.md") for name in ("new.md", "old.md")))
    fake = contents_fake({(MAIN, "old.md"): "舊內容\n"})

    ensure_files(fake, cfg, {}, tmp_path, Report(), False, update_existing=True)

    bodies = [call[3] for call in fake.mutations]
    assert len(bodies) == 2  # 一個新增、一個更新
    for body in bodies:
        assert body["author"] == NOREPLY and body["committer"] == NOREPLY
    assert NOREPLY["email"] == "4242+some-user@users.noreply.github.com"  # <id>+<login>@users.noreply.github.com
    assert user_reads(fake) == [("rest", "GET", "/user", None)]  # 兩個檔案，帳號只讀一次


def test_the_account_is_not_read_when_nothing_has_to_be_written(tmp_path):
    cfg, expected = readme_setup(tmp_path)
    fake = contents_fake({(MAIN, "README.md"): expected})

    ensure_files(fake, cfg, CONTEXT, tmp_path, Report(), False)

    assert fake.mutations == [] and user_reads(fake) == []


def test_unreadable_account_means_no_file_is_written_but_the_comparison_still_runs(tmp_path):
    (tmp_path / "t.md").write_text("新內容\n", encoding="utf-8")
    cfg = files_cfg(*(FileSpec(MAIN, name, "t.md") for name in ("new.md", "old.md", "same.md")))
    files = {(MAIN, "old.md"): "舊內容\n", (MAIN, "same.md"): "新內容\n"}
    fake = contents_fake(files, user=GhError("Resource not accessible"))
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False, update_existing=True)

    assert fake.mutations == []  # 一個檔案都不寫：寧可不寫，也不讓個人信箱進 commit 紀錄
    (line,) = report.failed  # 整輪不寫，一行說清楚就夠
    assert "登入的 GitHub 帳號" in line and "個人信箱" in line and "Resource not accessible" in line
    assert "\n" not in line
    assert report.created == [] and report.changed == []
    assert len(report.kept) == 1 and "same.md" in report.kept[0]  # 讀檔、比對照常做
    assert len(user_reads(fake)) == 1  # 讀不到也只試一次
    assert [call[2] for call in fake.calls if "/contents/" in call[2]] == [
        f"/repos/{ORG}/{MAIN}/contents/{name}" for name in ("new.md", "old.md", "same.md")
    ]


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"login": "some-user"},
        {"id": 4242},
        {"login": "", "id": 4242},
        {"login": "some-user", "id": "4242"},
        [],
        None,
    ],
    ids=["empty", "no-id", "no-login", "blank-login", "text-id", "list", "null"],
)
def test_an_account_answer_without_a_login_and_an_id_counts_as_unreadable(tmp_path, answer):
    cfg, _ = readme_setup(tmp_path)
    fake = contents_fake(user=answer)
    report = Report()

    ensure_files(fake, cfg, CONTEXT, tmp_path, report, False)

    assert fake.mutations == []
    assert len(report.failed) == 1 and "登入的 GitHub 帳號" in report.failed[0]


def test_dry_run_reads_the_account_too_but_still_sends_nothing(tmp_path):
    cfg, _ = readme_setup(tmp_path)

    fake = contents_fake()
    report = Report()
    ensure_files(fake, cfg, CONTEXT, tmp_path, report, True)
    assert fake.mutations == [] and len(user_reads(fake)) == 1
    assert len(report.created) == 1 and report.created[0].startswith("（試跑）會建立") and report.failed == []

    # 真跑會因為讀不到帳號而不寫檔案：試跑也要把這件事列出來，不能報成「會建立」
    fake = contents_fake(user=GhError("Resource not accessible"))
    report = Report()
    ensure_files(fake, cfg, CONTEXT, tmp_path, report, True)
    assert fake.mutations == []
    assert report.created == [] and len(report.failed) == 1


# ---------------------------------------------------------------- 原樣上傳的檔案（source）：不下載，用資料夾清單裡的 sha 比

# 二進位檔的樣子：有 \x00、\r\n、不是 UTF-8 的位元組。寫上 GitHub 的必須一個位元組都不能變。
BLOB = b"%PDF-1.4\r\n%\xe2\xe3\xcf\xd3\x00\r\nstream\r\n\xff\xfe\x00\x80\r\nendstream\r\n"
OLD_BLOB = BLOB + b"%%EOF\x00\r\n"
BIG = bytes(range(256)) * 5_000  # 128 萬位元組：比 GitHub 一般讀法的 1 MB 上限大（說明書 PDF 約 1.8 MB）
GUIDE_URL = f"/repos/{ORG}/{MAIN}/contents/docs/guide.pdf"
DOCS_URL = f"/repos/{ORG}/{MAIN}/contents/docs"
DIFFERS = f"GitHub 上的 {MAIN}/docs/guide.pdf 跟來源檔不同，沒有覆蓋；要用來源檔蓋過去，請加 --update-files 再跑一次"


def raw_cfg(tmp_path, data=BLOB, path="docs/guide.pdf"):
    """設定檔只有一個 source 的檔案：tmp_path/src/guide.pdf 的內容原樣放到 repo 的 path。"""
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "guide.pdf").write_bytes(data)
    return files_cfg(FileSpec(MAIN, path, source="src/guide.pdf"))


def reads(fake):
    """讀了哪些路徑（GET；不含「目前登入的帳號」）。"""
    return [call[2] for call in fake.calls if call[1] == "GET" and call[2] != "/user"]


def test_the_test_blob_has_every_trap_a_text_path_would_trip_on():
    assert b"\x00" in BLOB and b"\r\n" in BLOB
    with pytest.raises(UnicodeDecodeError):
        BLOB.decode("utf-8")
    assert len(BIG) > ONE_MB


def test_the_fakes_file_fingerprint_is_the_git_blob_sha():
    """假的 GitHub 給的 sha 要跟真的一樣，是 git 的 blob SHA-1：拿 git 自己算的結果對一次。"""
    git = shutil.which("git")
    if git is None:
        pytest.skip("這台電腦找不到 git，沒辦法拿 git 自己算的 blob SHA 來對")
    text = "中文\r\n內容\n"
    for data in (BLOB, b"", text.encode("utf-8")):
        done = subprocess.run([git, "hash-object", "--stdin"], input=data, capture_output=True, check=True)
        assert done.stdout.decode("ascii").strip() == sha_of(data)
    assert sha_of(text) == sha_of(text.encode("utf-8"))  # 文字用它的 UTF-8 位元組算


def test_the_fake_lists_a_folder_and_hides_nothing_but_a_big_files_content():
    fake = contents_fake({(MAIN, "docs/a.bin"): BLOB, (MAIN, "docs/sub/b.md"): "文字\n", (MAIN, "big.bin"): BIG})

    listing = fake.rest("GET", f"/repos/{ORG}/{MAIN}/contents/docs")
    assert [(item["name"], item["path"], item["type"]) for item in listing] == [
        ("a.bin", "docs/a.bin", "file"),
        ("sub", "docs/sub", "dir"),
    ]
    assert listing[0]["sha"] == sha_of(BLOB) and listing[0]["size"] == len(BLOB)
    top = fake.rest("GET", f"/repos/{ORG}/{MAIN}/contents")  # repo 的最上層沒有資料夾名
    assert [(item["name"], item["type"]) for item in top] == [("big.bin", "file"), ("docs", "dir")]
    assert top[0]["size"] == len(BIG)  # 清單照樣列出大檔案
    with pytest.raises(GhError, match="1 MB"):  # 真的 GitHub 一般的讀法讀不了超過 1 MB 的檔案
        fake.rest("GET", f"/repos/{ORG}/{MAIN}/contents/big.bin")
    with pytest.raises(GhError, match="Not Found"):
        fake.rest("GET", f"/repos/{ORG}/{MAIN}/contents/nope")


@pytest.mark.parametrize(
    "make_fake",
    [
        pytest.param(lambda: contents_fake(), id="no-folder"),
        pytest.param(lambda: contents_fake({(MAIN, "docs/other.md"): "別的檔案\n"}), id="folder-without-the-file"),
        pytest.param(lambda: contents_fake(missing="This repository is empty."), id="empty-repo"),
    ],
)
def test_a_missing_source_file_is_created_with_exactly_the_source_bytes(tmp_path, make_fake):
    cfg = raw_cfg(tmp_path)
    fake = make_fake()
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    (call,) = fake.mutations
    assert call[:3] == ("rest", "PUT", GUIDE_URL)
    body = call[3]
    assert base64.b64decode(body["content"]) == BLOB  # 沒解碼、沒統一換行字元、沒加 BOM：一個位元組都沒變
    assert "sha" not in body  # 新增不帶 sha
    assert body["message"] == "看板建置：新增 docs/guide.pdf"
    assert body["author"] == NOREPLY and body["committer"] == NOREPLY
    assert set(body) == {"message", "content", "author", "committer"}
    assert report.created == [f"已建立檔案 {MAIN}/docs/guide.pdf"]
    assert report.changed == [] and report.kept == [] and report.manual == [] and report.failed == []
    assert reads(fake) == [DOCS_URL]  # 只列資料夾，不去讀檔案本身


@pytest.mark.parametrize("data", [BLOB, BIG], ids=["small", "over-1-MB"])
@pytest.mark.parametrize("update_existing", [False, True], ids=["default", "update-files"])
def test_a_source_file_with_the_same_sha_is_kept_without_a_write_or_an_account_read(tmp_path, data, update_existing):
    cfg = raw_cfg(tmp_path, data)
    fake = contents_fake({(MAIN, "docs/guide.pdf"): data})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False, update_existing=update_existing)

    assert fake.mutations == []
    assert user_reads(fake) == []  # 不用寫，就不用知道要掛誰的名字
    assert reads(fake) == [DOCS_URL]  # 檔案本身沒被讀：GitHub 一般的讀法讀不了超過 1 MB 的檔案（假的也一樣會丟錯）
    assert report.kept == [f"檔案本來就是最新的：{MAIN}/docs/guide.pdf"]
    assert report.created == [] and report.changed == [] and report.manual == [] and report.failed == []


def test_text_and_source_files_that_are_up_to_date_share_the_one_kept_line(tmp_path):
    (tmp_path / "t.md").write_text("內容\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "a.md", "t.md"), *raw_cfg(tmp_path).files)
    fake = contents_fake({(MAIN, "a.md"): "內容\n", (MAIN, "docs/guide.pdf"): BLOB})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert fake.mutations == []
    assert report.kept == [f"檔案本來就是最新的：{MAIN}/a.md、{MAIN}/docs/guide.pdf"]


def test_a_source_file_that_differs_is_left_alone_and_reported_unless_the_flag_is_given(tmp_path):
    """GitHub 上的檔案跟來源檔不同（可能是有人換過）：預設一個位元組都不蓋，只提醒怎麼蓋。"""
    cfg = raw_cfg(tmp_path)
    fake = contents_fake({(MAIN, "docs/guide.pdf"): OLD_BLOB})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert fake.mutations == []
    assert report.manual == [DIFFERS]
    assert report.created == [] and report.changed == [] and report.failed == []
    assert report.kept == []  # 它不是最新的，不能算在「本來就是最新的」裡
    assert user_reads(fake) == []


@pytest.mark.parametrize("data", [BLOB, BIG], ids=["small", "over-1-MB"])
def test_update_existing_puts_the_source_bytes_over_a_differing_file_with_the_listings_sha(tmp_path, data):
    cfg = raw_cfg(tmp_path, data)
    old = data + b"%%EOF\x00\r\n"
    fake = contents_fake({(MAIN, "docs/guide.pdf"): old})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False, update_existing=True)

    (call,) = fake.mutations
    assert call[:3] == ("rest", "PUT", GUIDE_URL)
    body = call[3]
    assert body["sha"] == sha_of(old)  # 帶的是 GitHub 資料夾清單上那個舊檔的 sha
    assert body["sha"] != sha_of(data)
    assert body["message"] == "看板建置：更新 docs/guide.pdf"
    assert base64.b64decode(body["content"]) == data
    assert body["author"] == NOREPLY and body["committer"] == NOREPLY
    assert set(body) == {"message", "content", "sha", "author", "committer"}
    assert report.changed == [f"已更新檔案 {MAIN}/docs/guide.pdf"]
    assert report.created == [] and report.manual == [] and report.failed == []
    assert reads(fake) == [DOCS_URL]


def test_source_files_dry_run_sends_no_writes_and_lands_in_the_same_buckets_as_a_real_run(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "guide.pdf").write_bytes(BLOB)
    cfg = files_cfg(*(FileSpec(MAIN, f"docs/{name}.pdf", source="src/guide.pdf") for name in ("new", "old", "same")))
    stored = {(MAIN, "docs/old.pdf"): OLD_BLOB, (MAIN, "docs/same.pdf"): BLOB}
    dry_fake, real_fake = contents_fake(stored), contents_fake(stored)
    dry, real = Report(), Report()

    ensure_files(dry_fake, cfg, {}, tmp_path, dry, True, update_existing=True)
    ensure_files(real_fake, cfg, {}, tmp_path, real, False, update_existing=True)

    assert dry_fake.mutations == []
    assert [call[2] for call in real_fake.mutations] == [f"{DOCS_URL}/new.pdf", f"{DOCS_URL}/old.pdf"]
    assert dry.created == [f"（試跑）會建立檔案 {MAIN}/docs/new.pdf"]
    assert dry.changed == [f"（試跑）會更新檔案 {MAIN}/docs/old.pdf"]
    assert dry.kept == [f"檔案本來就是最新的：{MAIN}/docs/same.pdf"]
    assert dry.failed == [] and dry.manual == []
    # 真跑落在同一類，只是說「已」不說「會」
    assert real.created == [f"已建立檔案 {MAIN}/docs/new.pdf"]
    assert real.changed == [f"已更新檔案 {MAIN}/docs/old.pdf"]
    assert real.kept == dry.kept and real.failed == [] and real.manual == []


def test_source_files_dry_run_without_the_flag_reports_a_differing_file_like_a_real_run_would(tmp_path):
    cfg = raw_cfg(tmp_path)
    fake = contents_fake({(MAIN, "docs/guide.pdf"): OLD_BLOB})
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, True)

    assert fake.mutations == []
    assert report.changed == []  # 真跑不會更新它，試跑也不能說會更新
    assert report.manual == [DIFFERS]


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param({"type": "dir", "sha": "a" * 40}, id="folder"),
        pytest.param({"type": "symlink", "sha": "a" * 40}, id="symlink"),
        pytest.param({"type": "submodule", "sha": "a" * 40}, id="submodule"),
        pytest.param({"type": "file"}, id="file-without-sha"),
    ],
)
def test_an_entry_that_is_not_a_plain_file_is_failed_and_not_overwritten_even_with_the_flag(tmp_path, entry):
    cfg = raw_cfg(tmp_path)
    fake = contents_fake()
    listing = [{"name": "guide.pdf", "path": "docs/guide.pdf", "size": 1, **entry}]
    fake.rest_handlers[("GET", f"/repos/{ORG}/")] = lambda method, path, body: listing
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False, update_existing=True)

    assert fake.mutations == []
    assert report.failed == [f"GitHub 上的 {MAIN}/docs/guide.pdf 不是一般的檔案（例：資料夾），沒有更動它"]
    assert report.created == [] and report.changed == [] and report.kept == [] and report.manual == []


def test_a_real_folder_where_the_file_should_be_is_failed_and_not_written(tmp_path):
    cfg = raw_cfg(tmp_path)
    fake = contents_fake({(MAIN, "docs/guide.pdf/inner.txt"): "資料夾裡面的檔案\n"})  # docs/guide.pdf 在 GitHub 上是資料夾
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False, update_existing=True)

    assert fake.mutations == []
    assert report.failed == [f"GitHub 上的 {MAIN}/docs/guide.pdf 不是一般的檔案（例：資料夾），沒有更動它"]


def test_a_listing_error_other_than_missing_is_failed_and_the_file_is_not_written(tmp_path):
    cfg = raw_cfg(tmp_path)
    fake = contents_fake()
    fake.rest_handlers[("GET", f"/repos/{ORG}/")] = refuse
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False, update_existing=True)

    assert fake.mutations == [] and user_reads(fake) == []
    (line,) = report.failed
    assert f"{MAIN}/docs/guide.pdf" in line and "Resource not accessible" in line
    assert "\n" not in line


def test_a_parent_that_is_a_file_instead_of_a_folder_is_failed_and_not_written(tmp_path):
    cfg = raw_cfg(tmp_path)
    fake = contents_fake({(MAIN, "docs"): "我是檔案，不是資料夾\n"})  # 讀 docs 回的是一個檔案，不是清單
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False, update_existing=True)

    assert fake.mutations == []
    (line,) = report.failed
    assert f"{MAIN}/docs/guide.pdf" in line and "不是資料夾" in line


@pytest.mark.parametrize("source", ["nope.pdf", "src"], ids=["missing", "a-folder"])
def test_an_unreadable_source_file_is_failed_and_the_rest_continue(tmp_path, source):
    (tmp_path / "src").mkdir()
    (tmp_path / "good.md").write_text("好的\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "docs/a.pdf", source=source), FileSpec(MAIN, "good.md", "good.md"))
    fake = contents_fake()
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert report.failed == [f"檔案 {MAIN}/docs/a.pdf 沒有寫上 GitHub：來源檔 {source} 讀不到"]
    assert reads(fake) == [f"/repos/{ORG}/{MAIN}/contents/good.md"]  # 讀不到來源檔，就連 GitHub 都不問
    assert [call[2] for call in fake.mutations] == [f"/repos/{ORG}/{MAIN}/contents/good.md"]  # 好的照寫


@pytest.mark.parametrize("on_github", [None, BLOB], ids=["absent", "same"])
def test_a_source_file_at_the_top_of_the_repo_lists_the_repo_contents(tmp_path, on_github):
    cfg = raw_cfg(tmp_path, path="guide.pdf")
    files = {(MAIN, "README.md"): "別的檔案\n"}
    if on_github is not None:
        files[(MAIN, "guide.pdf")] = on_github
    fake = contents_fake(files)
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert reads(fake) == [f"/repos/{ORG}/{MAIN}/contents"]  # 最上層沒有資料夾名，路徑最後也不帶斜線
    if on_github is None:
        (call,) = fake.mutations
        assert call[:3] == ("rest", "PUT", f"/repos/{ORG}/{MAIN}/contents/guide.pdf")
        assert call[3]["message"] == "看板建置：新增 guide.pdf"
    else:
        assert fake.mutations == [] and report.kept == [f"檔案本來就是最新的：{MAIN}/guide.pdf"]


def test_source_file_paths_are_url_encoded_in_the_listing_and_in_the_write(tmp_path):
    cfg = raw_cfg(tmp_path, path="docs/中文 folder/guide.pdf")
    folder = f"/repos/{ORG}/{MAIN}/contents/docs/%E4%B8%AD%E6%96%87%20folder"

    fake = contents_fake()
    ensure_files(fake, cfg, {}, tmp_path, Report(), False)
    assert reads(fake) == [folder]
    (call,) = fake.mutations
    assert call[2] == f"{folder}/guide.pdf"
    assert call[3]["message"] == "看板建置：新增 docs/中文 folder/guide.pdf"

    # 已經在那個資料夾裡：清單上的 path 是解碼後的樣子，要對得上
    fake = contents_fake({(MAIN, "docs/中文 folder/guide.pdf"): BLOB})
    report = Report()
    ensure_files(fake, cfg, {}, tmp_path, report, False)
    assert fake.mutations == []
    assert report.kept == [f"檔案本來就是最新的：{MAIN}/docs/中文 folder/guide.pdf"]


def test_text_and_source_files_share_one_account_read_and_are_signed_alike(tmp_path):
    (tmp_path / "t.md").write_text("新內容\n", encoding="utf-8")
    cfg = files_cfg(FileSpec(MAIN, "a.md", "t.md"), *raw_cfg(tmp_path).files)
    fake = contents_fake()

    ensure_files(fake, cfg, {}, tmp_path, Report(), False)

    assert [call[2] for call in fake.mutations] == [f"/repos/{ORG}/{MAIN}/contents/a.md", GUIDE_URL]
    for call in fake.mutations:
        assert call[3]["author"] == NOREPLY and call[3]["committer"] == NOREPLY
    assert user_reads(fake) == [("rest", "GET", "/user", None)]  # 兩個檔案，帳號只讀一次


def test_an_unreadable_account_stops_source_file_writes_too_but_the_comparison_still_runs(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "guide.pdf").write_bytes(BLOB)
    cfg = files_cfg(*(FileSpec(MAIN, f"docs/{name}.pdf", source="src/guide.pdf") for name in ("new", "same")))
    fake = contents_fake({(MAIN, "docs/same.pdf"): BLOB}, user=GhError("Resource not accessible"))
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert fake.mutations == []
    (line,) = report.failed
    assert "登入的 GitHub 帳號" in line and "個人信箱" in line
    assert report.created == [] and report.kept == [f"檔案本來就是最新的：{MAIN}/docs/same.pdf"]
    assert len(user_reads(fake)) == 1


def test_a_rejected_source_file_write_is_failed_and_does_not_raise(tmp_path):
    cfg = raw_cfg(tmp_path)
    fake = contents_fake()
    fake.rest_handlers[("PUT", f"/repos/{ORG}/")] = refuse
    report = Report()

    ensure_files(fake, cfg, {}, tmp_path, report, False)

    assert report.created == [] and report.changed == []
    (line,) = report.failed
    assert f"{MAIN}/docs/guide.pdf" in line and "Resource not accessible" in line
