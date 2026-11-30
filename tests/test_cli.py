"""kanban_setup（主程式）的測試：整條流程、結束碼、輸出。

全程用 FakeGh（假的 GitHub），不呼叫真的 gh。World 是一個會記住寫入的假組織：寫進去的東西下次讀得到，
所以可以測「真跑一次、再跑一次什麼都不用做」，也可以測「欄位剛建好，分頁要用得到它的 id」。
"""
import base64
import hashlib
import json
import runpy
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

from kanban.config import load_config
from kanban.gh import GhError
from kanban.project import read_project
from kanban.views import CREATE_VIEW_MUTATION, UPDATE_VIEW_MUTATION
from kanban_setup import gh_config_dir, main
from tests.fake_gh import FakeGh

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "board-config.json"
CFG = load_config(CONFIG)
ORG, MAIN, EXTRA = CFG.org, CFG.repo, CFG.extra_repos[0].name
SAVE_STEP = "每個分頁設好後按「Save changes」存成大家的預設。"
WEB_ONLY_NOTE = "以下只能在網頁上設定，程式檢查不到；已經做過的不用再做。"
# 假的登入帳號，以及它的 GitHub noreply 位址：寫進 repo 的每個檔案都要用這個當作者與提交者。
NOREPLY = {"name": "some-user", "email": "4242+some-user@users.noreply.github.com"}
ONE_MB = 1_000_000  # GitHub 一般的讀法（回 base64 內容）讀不了更大的檔案，只有 raw 讀法才行
GUIDE_PATH = "docs/kanban-guide.pdf"


def blob_sha(data):
    """GitHub 給每個檔案的指紋，也就是 git 的 blob SHA-1：sha1(b"blob " + 位元組數 + b"\\0" + 內容)。"""
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


class World:
    """假的 GitHub 組織：repo、標籤、檔案、看板都記在這裡。

    預設是建置前的樣子：兩個 repo 都在（都還是空的）、tasks 有 GitHub 的預設標籤與一個使用者自己建的標籤、
    看板在、只有 View 1，看板上只接了優先級、開始日、截止日三個 Issue field（組織裡六個都有）。
    組織的 Issue type：設定檔要的四個都啟用，另外有一個沒啟用的 Bug。登入的帳號是 some-user（id 4242）。
    寫檔案要掛 noreply 作者：沒有掛上的 PUT 直接讓測試紅；每次寫入記在 commits。

    檔案的行為照真 GitHub：sha 是內容的 git blob SHA-1；讀資料夾路徑回一份清單（每個直接放在裡面的檔案與子資料夾
    一筆）；讀超過 1 MB 的檔案內容丟錯（只有清單看得到它的 sha）。檔案內容是 UTF-8 就存成文字，不是（例：PDF）
    就存成位元組；要拿位元組用 World.bytes_of。

    分頁的行為照真 GitHub（2026-11-29 第一次真跑實測）：
    - 甘特圖（ROADMAP_LAYOUT）分頁不收 visibleFieldIds：建立或更新帶了就被拒絕。
    - 分頁的欄位只記「有哪些」（view["fields"] 是名稱的集合）；讀回來一律是看板的欄位順序
      （內建欄位在前、自訂欄位照建立先後），跟送出的順序無關。
    """

    DEFAULT_LABELS = (
        "accessibility",
        "bug",
        "documentation",
        "duplicate",
        "enhancement",
        "good first issue",
        "help wanted",
        "invalid",
        "question",
        "wontfix",
    )
    ORG_ISSUE_FIELDS = {
        "IF_GROUP": "組別",
        "IF_PRIORITY": "優先級",
        "IF_START": "開始日",
        "IF_DUE": "截止日",
        "IF_NOTE": "近況",
        "IF_EFFORT": "工作量",
    }

    ISSUE_TYPES = ("任務", "專案", "例行", "子任務")

    def __init__(self, *, board=True, repos=(MAIN, EXTRA), org_issue_fields=None, issue_types=None):
        self.repos = set(repos)
        self.issue_types = (
            [{"name": name, "isEnabled": True} for name in self.ISSUE_TYPES] + [{"name": "Bug", "isEnabled": False}]
            if issue_types is None
            else list(issue_types)
        )
        self.commits = []  # 每次寫檔案：(repo, 路徑, author, committer)
        self.labels = {MAIN: {name: self._label(name) for name in (*self.DEFAULT_LABELS, "我的自訂標籤")}}
        self.label_usage = {}  # 標籤名稱 → 掛在幾張工作項目上，沒列的是 0
        self.files = {}  # (repo, 路徑) → 內容：文字，或不是 UTF-8 的位元組
        self.org_issue_fields = dict(self.ORG_ISSUE_FIELDS if org_issue_fields is None else org_issue_fields)
        self.counter = 0
        self.board = self._new_board() if board else None

    # ---- 排好的資料

    @staticmethod
    def _label(name):
        return {"name": name, "color": "ededed", "description": ""}

    @staticmethod
    def bytes_of(content):
        """存在 files 裡的內容的位元組：文字用 UTF-8，位元組原樣。"""
        return content.encode("utf-8") if isinstance(content, str) else content

    def _next(self, prefix):
        self.counter += 1
        return f"{prefix}_{self.counter}"

    def _field(self, name, data_type, options=None):
        field = {"id": self._next("F"), "name": name, "dataType": data_type}
        if options is not None:
            field["options"] = options
        return field

    def _new_board(self):
        status = [
            {"id": self._next("O"), "name": name, "color": "GRAY", "description": ""}
            for name in ("Todo", "In Progress", "Done")
        ]
        view = {"id": "V_1", "number": 1, "name": "View 1", "layout": "TABLE_LAYOUT", "filter": None}
        view["fields"] = {"Title", "Assignees", "Status"}
        return {
            "id": "P_1",
            "number": 1,
            "title": CFG.project.title,
            "short": None,
            "readme": None,
            "fields": [
                self._field("Title", "TITLE"),
                self._field("Assignees", "ASSIGNEES"),
                self._field("Status", "SINGLE_SELECT", status),
                self._field("Labels", "LABELS"),
                self._field("Sub-issues progress", "SUB_ISSUES_PROGRESS"),
                self._field("Updated", "UPDATED"),
                self._field("Closed", "CLOSED"),  # 內建的日期欄位，真看板讀得到（2026-11-29 實測）
                self._field("優先級", "SINGLE_SELECT", []),
                self._field("開始日", "DATE"),
                self._field("截止日", "DATE"),
            ],
            "views": [view],
        }

    def field_ids(self):
        """看板上現有欄位：名稱 → id。"""
        return {field["name"]: field["id"] for field in self.board["fields"]}

    def _names_of(self, field_ids):
        by_id = {field["id"]: field["name"] for field in self.board["fields"]}
        return {by_id[field_id] for field_id in field_ids}  # 送了看板上沒有的欄位 id 就 KeyError，測試會紅

    @staticmethod
    def _refuse_roadmap_fields(layout, data):
        """GitHub 的規定：甘特圖分頁不能指定顯示欄位，建立或更新時帶了 visibleFieldIds 都被拒絕，整個寫入不套用。"""
        if layout == "ROADMAP_LAYOUT" and "visibleFieldIds" in data.get("configuration", {}):
            raise GhError("Roadmap views do not support visible fields.")

    def _board_node(self):
        board = self.board
        views = [
            {
                "id": view["id"],
                "number": view["number"],
                "name": view["name"],
                "layout": view["layout"],
                "filter": view["filter"],
                # 讀回來是看板自己的欄位順序，不是送出去的順序
                "fields": {
                    "nodes": [{"name": field["name"]} for field in board["fields"] if field["name"] in view["fields"]]
                },
            }
            for view in board["views"]
        ]
        return {
            "id": board["id"],
            "number": board["number"],
            "url": f"https://github.com/orgs/{ORG}/projects/{board['number']}",
            "title": board["title"],
            "shortDescription": board["short"],
            "readme": board["readme"],
            "fields": {"nodes": [dict(field) for field in board["fields"]]},
            "views": {"nodes": views},
            "items": {"pageInfo": {"hasNextPage": False}, "nodes": []},
        }

    # ---- GraphQL 讀

    def _organization(self, query, variables):
        if "projectsV2" in query:
            return {"organization": {"projectsV2": {"nodes": [self._board_node()] if self.board else []}}}
        if "issueFields" in query:
            nodes = [{"id": field_id, "name": name} for field_id, name in self.org_issue_fields.items()]
            return {"organization": {"issueFields": {"nodes": nodes}}}
        if "issueTypes" in query:
            return {"organization": {"issueTypes": {"nodes": [dict(item) for item in self.issue_types]}}}
        return {"organization": {"id": "O_1"}}

    def _repository(self, query, variables):
        if "label" in variables:
            used = self.label_usage.get(variables["label"], 0)
            label = {"issues": {"totalCount": used}, "pullRequests": {"totalCount": 0}}
            return {"repository": {"label": label}}
        return {"repository": {"id": "R_1"} if variables["repo"] in self.repos else None}

    # ---- GraphQL 寫

    def _create_project(self, query, variables):
        self.board = self._new_board()
        self.board["title"] = variables["input"]["title"]
        return {"createProjectV2": {"projectV2": {"id": "P_1"}}}

    def _update_status(self, query, variables):
        data = variables["input"]
        field = next(field for field in self.board["fields"] if field["id"] == data["fieldId"])
        field["options"] = [
            {
                "id": option.get("id") or self._next("O"),
                "name": option["name"],
                "color": option["color"],
                "description": option["description"],
            }
            for option in data["singleSelectOptions"]
        ]
        return {"updateProjectV2Field": {"projectV2Field": {"id": field["id"]}}}

    def _create_field(self, query, variables):
        data = variables["input"]
        field = self._field(data["name"], data["dataType"])
        self.board["fields"].append(field)
        return {"createProjectV2Field": {"projectV2Field": {"id": field["id"], "name": field["name"]}}}

    def _link_issue_field(self, query, variables):
        self.board["fields"].append(self._field(self.org_issue_fields[variables["issueFieldId"]], "TEXT"))
        return {"createProjectV2IssueField": {"clientMutationId": None}}

    def _create_view(self, query, variables):
        data = variables["input"]
        self._refuse_roadmap_fields(data["layout"], data)
        view = {
            "id": self._next("V"),
            "number": max(view["number"] for view in self.board["views"]) + 1,
            "name": data["name"],
            "layout": data["layout"],
            "filter": None,  # GitHub 建立分頁時不收篩選
            "fields": self._names_of(data.get("configuration", {}).get("visibleFieldIds", [])),
        }
        self.board["views"].append(view)
        created = {"id": view["id"], "number": view["number"], "name": view["name"]}
        return {"createProjectV2View": {"projectV2View": created}}

    def _update_view(self, query, variables):
        data = variables["input"]
        view = next(view for view in self.board["views"] if view["id"] == data["viewId"])
        self._refuse_roadmap_fields(data.get("layout", view["layout"]), data)  # 改完之後的版型才算
        for key in ("name", "layout", "filter"):
            if key in data:
                view[key] = data[key]
        if "configuration" in data:
            view["fields"] = self._names_of(data["configuration"]["visibleFieldIds"])
        return {"updateProjectV2View": {"projectV2View": {"id": view["id"]}}}

    def _update_project(self, query, variables):
        data = variables["input"]
        for key, attribute in (("shortDescription", "short"), ("readme", "readme")):
            if key in data:  # 只送了其中一項時，沒送的那項維持原樣
                self.board[attribute] = data[key]
        return {"updateProjectV2": {"projectV2": {"id": self.board["id"]}}}

    # ---- REST

    def _user(self, method, path, body):
        return {"login": "some-user", "id": 4242}

    def _get(self, method, path, body):
        repo, _, rest = path.removeprefix(f"/repos/{ORG}/").partition("/")
        if repo not in self.repos:
            raise GhError("Not Found")
        if not rest:
            return {"name": repo}
        if rest.startswith("labels"):
            return [dict(label) for label in self.labels.get(repo, {}).values()]
        file_path = unquote(rest.removeprefix("contents").removeprefix("/"))  # repo 的最上層是 contents，沒有斜線
        content = self.files.get((repo, file_path))
        if content is not None:
            data = self.bytes_of(content)
            if len(data) > ONE_MB:
                raise GhError("This API returns blobs up to 1 MB in size.")
            encoded = base64.encodebytes(data).decode("ascii")
            return {
                "type": "file",
                "path": file_path,
                "size": len(data),
                "sha": blob_sha(data),
                "encoding": "base64",
                "content": encoded,
            }
        entries = self._folder(repo, file_path)
        if not entries:
            # 跟真的 GitHub 一樣：空的 repo 讀任何路徑都回這句，有檔案的 repo 才回 Not Found
            raise GhError("Not Found" if any(key[0] == repo for key in self.files) else "This repository is empty.")
        return entries

    def _folder(self, repo, folder):
        """資料夾的內容（folder 是空字串就是 repo 的最上層）：直接放在裡面的檔案各一筆，更深的檔案算成子資料夾一筆。"""
        prefix = f"{folder}/" if folder else ""
        entries = {}
        for (key_repo, key_path), content in self.files.items():
            if key_repo != repo or not key_path.startswith(prefix):
                continue
            name, slash, _ = key_path[len(prefix) :].partition("/")
            path = prefix + name
            if slash:  # 子資料夾：它的 sha 是那棵樹的，這裡用不到，隨便給一個
                tree = blob_sha(f"tree {path}".encode("utf-8"))
                entries[name] = {"name": name, "path": path, "sha": tree, "size": 0, "type": "dir"}
            else:
                data = self.bytes_of(content)
                entries[name] = {"name": name, "path": path, "sha": blob_sha(data), "size": len(data), "type": "file"}
        return [entries[name] for name in sorted(entries)]

    def _post(self, method, path, body):
        if path == f"/orgs/{ORG}/repos":
            self.repos.add(body["name"])
            return {"name": body["name"]}
        repo = path.removeprefix(f"/repos/{ORG}/").removesuffix("/labels")
        labels = self.labels.setdefault(repo, {})
        if body["name"] in labels:
            raise GhError("Validation Failed: already_exists")
        labels[body["name"]] = dict(body)
        return dict(body)

    def _delete(self, method, path, body):
        repo, _, name = path.removeprefix(f"/repos/{ORG}/").partition("/labels/")
        if unquote(name) not in self.labels.get(repo, {}):
            raise GhError("Not Found")
        del self.labels[repo][unquote(name)]
        return None  # HTTP 204

    def _put(self, method, path, body):
        repo, _, file_path = path.removeprefix(f"/repos/{ORG}/").partition("/contents/")
        key = (repo, unquote(file_path))
        old = self.files.get(key)
        # 更新舊檔要帶它現在的 sha；新增不能帶
        assert (old is None) == ("sha" not in body), f"{key} 的 sha 帶得不對"
        if old is not None:
            assert body["sha"] == blob_sha(self.bytes_of(old)), f"{key} 帶的 sha 不是它現在的內容的 sha"
        # 作者與提交者要是登入帳號的 noreply 位址，個人信箱才不會進 commit 紀錄
        assert body.get("author") == NOREPLY and body.get("committer") == NOREPLY, f"{key} 沒有掛上 noreply 作者"
        self.commits.append((*key, body["author"], body["committer"]))
        data = base64.b64decode(body["content"])
        try:
            self.files[key] = data.decode("utf-8")  # 文字檔存成文字（UTF-8 解了再編回去，一個位元組都不會變）
        except UnicodeDecodeError:
            self.files[key] = data  # 不是 UTF-8 的（例：PDF）存成位元組
        return {"content": {"path": key[1]}}

    def gh(self):
        """一個新的 FakeGh，接在這個組織上（每次呼叫都是乾淨的呼叫紀錄）。"""
        return FakeGh(
            graphql_handlers={
                "organization": self._organization,
                "repository": self._repository,
                "createProjectV2": self._create_project,
                "updateProjectV2Field": self._update_status,
                "createProjectV2Field": self._create_field,
                "createProjectV2IssueField": self._link_issue_field,
                "createProjectV2View": self._create_view,
                "updateProjectV2View": self._update_view,
                "updateProjectV2": self._update_project,
            },
            rest_handlers={
                ("GET", "/user"): self._user,
                ("GET", f"/repos/{ORG}/"): self._get,
                ("POST", f"/orgs/{ORG}/repos"): self._post,
                ("POST", f"/repos/{ORG}/"): self._post,
                ("DELETE", f"/repos/{ORG}/"): self._delete,
                ("PUT", f"/repos/{ORG}/"): self._put,
            },
        )


def run(args, fake):
    """跑一次 main：回傳 (結束碼, 印出來的全部文字)。"""
    lines = []
    code = main(args, fake, out=lines.append)
    return code, "\n".join(lines)


def refuse(*args):
    raise GhError("Resource not accessible")


def graphql_inputs(fake, field_name):
    """送給 GitHub 的某一種 GraphQL，每一次的 input（照送出順序）。"""
    return [call[3]["input"] for call in fake.calls if call[0] == "graphql" and call[1] == field_name]


# ---------------------------------------------------------------- 假的 GitHub 要跟真的一樣（不然整合測試擋不住真跑才會出的錯）


def create_view(fake, name, layout, **more):
    """直接對假的 GitHub 建一個分頁（不經過主程式）。"""
    fake.graphql(CREATE_VIEW_MUTATION, {"input": {"projectId": "P_1", "name": name, "layout": layout, **more}})


def test_the_fake_refuses_visible_fields_on_a_roadmap_view_like_github_does():
    """真的 GitHub 的回答是 Roadmap views do not support visible fields.（2026-11-29 實測）：建立或更新都一樣。"""
    world = World()
    fake = world.gh()
    visible = {"configuration": {"visibleFieldIds": [world.field_ids()["Title"]]}}
    refused = r"^Roadmap views do not support visible fields\.$"

    with pytest.raises(GhError, match=refused):
        create_view(fake, "甘特", "ROADMAP_LAYOUT", **visible)
    assert [view["name"] for view in world.board["views"]] == ["View 1"]  # 被拒絕的建立沒有留下分頁

    create_view(fake, "甘特", "ROADMAP_LAYOUT")  # 不帶欄位就收
    create_view(fake, "表格", "TABLE_LAYOUT", **visible)  # 別的版型帶欄位也收
    roadmap, table = world.board["views"][1:]

    with pytest.raises(GhError, match=refused):  # 更新甘特圖的欄位
        fake.graphql(UPDATE_VIEW_MUTATION, {"input": {"viewId": roadmap["id"], "name": "改名", **visible}})
    with pytest.raises(GhError, match=refused):  # 表格改成甘特圖，同時帶欄位：改完之後的版型才算
        fake.graphql(UPDATE_VIEW_MUTATION, {"input": {"viewId": table["id"], "layout": "ROADMAP_LAYOUT", **visible}})
    assert roadmap["name"] == "甘特" and table["layout"] == "TABLE_LAYOUT"  # 被拒絕的更新什麼都沒套用

    fake.graphql(UPDATE_VIEW_MUTATION, {"input": {"viewId": roadmap["id"], "filter": "assignee:@me"}})  # 只改篩選就收
    assert roadmap["filter"] == "assignee:@me"


def test_the_fake_reads_a_views_fields_in_the_boards_order_not_the_order_they_were_sent():
    """真的 GitHub 把分頁的欄位讀回來是它自己的順序：內建欄位在前，自訂欄位照建立先後，跟送出的順序無關（實測）。"""
    world = World()
    fake = world.gh()
    ids = world.field_ids()
    sent = ["截止日", "Status", "優先級", "Title", "Sub-issues progress"]
    create_view(fake, "亂序", "TABLE_LAYOUT", configuration={"visibleFieldIds": [ids[name] for name in sent]})

    views = {view.name: view for view in read_project(fake, ORG, CFG.project.title).views}

    assert views["亂序"].field_names == ("Title", "Status", "Sub-issues progress", "優先級", "截止日")
    assert views["View 1"].field_names == ("Title", "Assignees", "Status")


# ---------------------------------------------------------------- 試跑


def test_dry_run_full_flow_no_mutations():
    world = World()  # 已經有 repo、看板，看板上只有 View 1
    fake = world.gh()

    code, text = run(["--dry-run"], fake)

    assert code in (0, 1)
    assert fake.mutations == []
    assert "要在網頁上做的步驟" in text
    # 這個組織什麼都沒壞：真跑會做的事都列出來了，沒有任何一件沒做成
    assert code == 0 and "【沒做成】\n（無）" in text
    assert f"（試跑）會在 {MAIN} 建立標籤" in text and "（試跑）會建立檔案" in text


def test_dry_run_previews_the_files_even_though_the_views_do_not_exist_yet():
    """分頁還沒建，檔案裡的分頁網址先用「（建立後產生）」頂著，預演才不會整批檔案都因為缺鍵失敗。"""
    world = World()
    code, text = run(["--dry-run"], world.gh())
    assert "找不到值的鍵" not in text
    assert text.count("（試跑）會建立檔案") == len(CFG.files)
    assert world.files == {}


def test_dry_run_preview_of_the_views_counts_the_fields_that_would_be_linked():
    """季度與還沒接的 Issue field 真跑時會先建好、接上；試跑不能叫人去網頁上加它們。"""
    code, text = run(["--dry-run"], World().gh())
    assert "在網頁上把欄位" not in text


def test_dry_run_without_a_board_stops_after_saying_it_would_create_it():
    world = World(board=False)
    fake = world.gh()

    code, text = run(["--dry-run"], fake)

    assert code == 0
    assert fake.mutations == []
    assert f"（試跑）會建立看板「{CFG.project.title}」" in text
    # 看板還沒有，跟看板有關的步驟全部略過；網頁步驟只剩一行
    assert text.split("【要在網頁上做的步驟】")[1].strip() == "1. 看板建好後再跑一次，其餘步驟才會做"
    assert "狀態選項" not in text and "分頁" not in text and "檔案" not in text
    assert f"（試跑）會在 {MAIN} 建立標籤" in text  # 看板以外的步驟照做


# ---------------------------------------------------------------- 真跑與重跑


def test_real_run_builds_everything_and_a_rerun_changes_nothing():
    world = World()

    first = world.gh()
    code, text = run([], first)

    assert code == 0, text
    assert first.mutations
    assert set(world.labels[MAIN]) == {spec.name for spec in CFG.labels} | {"我的自訂標籤"}  # 使用者自己的標籤不動
    assert [view["name"] for view in world.board["views"]] == [spec.name for spec in CFG.views]
    status = next(field for field in world.board["fields"] if field["name"] == "Status")
    assert [option["name"] for option in status["options"]] == [spec.name for spec in CFG.statuses]
    assert {CFG.quarter_field.name, *CFG.issue_fields} <= set(world.field_ids())
    assert set(world.files) == {(spec.repo, spec.path) for spec in CFG.files}
    assert world.board["short"] == CFG.project.short_description
    assert f"https://github.com/{ORG}/{MAIN}#readme" in world.board["readme"]
    assert EXTRA in world.repos
    # 檔案裡的分頁網址是分頁建好之後的真編號：tasks 的 README、組織首頁、給 AI 的操作手冊（AGENTS.md）都連到每一個分頁。
    # 比的是 Markdown 連結的目標「(網址)」：只比網址的字串，/views/1 會被 /views/10 到 /views/13 混過去
    linking = {
        f"{MAIN}/README.md": world.files[(MAIN, "README.md")],
        f"{EXTRA}/profile/README.md": world.files[(EXTRA, "profile/README.md")],
        f"{MAIN}/AGENTS.md": world.files[(MAIN, "AGENTS.md")],
    }
    for where, body in linking.items():
        for view in world.board["views"]:
            url = f"https://github.com/orgs/{ORG}/projects/1/views/{view['number']}"
            assert f"({url})" in body, f"{where} 沒有連到「{view['name']}」"
        assert "{{" not in body, where
    assert "@AGENTS.md" in world.files[(MAIN, "CLAUDE.md")]  # Claude Code 讀 CLAUDE.md，靠這一行把 AGENTS.md 讀進來

    # 再跑一次：全部都是「本來就有」，一個寫入都不送
    second = world.gh()
    code, text = run([], second)
    assert code == 0, text
    assert second.mutations == []
    assert "【新建】\n（無）" in text and "【更新】\n（無）" in text and "【沒做成】\n（無）" in text
    assert "跟設定不同" not in text  # 欄位、版型、篩選都沒有差：GitHub 讀回來的欄位順序不一樣也不算


def test_from_the_start_state_of_the_real_org_a_dry_run_writes_nothing_and_two_real_runs_settle_it():
    """現在真組織的樣子：只有 tasks 這個 repo、而且是空的；沒有 .github-private；看板只有 View 1、0 張卡。"""
    world = World(repos=(MAIN,))
    del world.labels[MAIN]["我的自訂標籤"]  # 真的 tasks 只有 GitHub 的 10 個預設標籤
    # 起點要對得上真組織
    assert world.repos == {MAIN} and world.files == {}
    assert [field["name"] for field in world.board["fields"]] == [
        "Title",
        "Assignees",
        "Status",
        "Labels",
        "Sub-issues progress",
        "Updated",
        "Closed",
        "優先級",
        "開始日",
        "截止日",
    ]
    status = next(field for field in world.board["fields"] if field["name"] == "Status")
    assert [option["name"] for option in status["options"]] == ["Todo", "In Progress", "Done"]
    assert [view["name"] for view in world.board["views"]] == ["View 1"]
    assert sorted(world.org_issue_fields.values()) == sorted(["優先級", "開始日", "截止日", "工作量", "組別", "近況"])
    assert all(item["isEnabled"] for item in world.issue_types if item["name"] in CFG.issue_types)
    with pytest.raises(GhError, match="This repository is empty"):  # 空的 repo 讀任何檔案都回這句，不是 Not Found
        world.gh().rest("GET", f"/repos/{ORG}/{MAIN}/contents/README.md")

    # 試跑：零寫入，什麼都沒壞，組織裡也沒有多出任何東西
    dry = world.gh()
    code, text = run(["--dry-run"], dry)
    assert code == 0, text
    assert dry.mutations == []
    assert "【沒做成】\n（無）" in text
    assert f"（試跑）會建立私人 repo「{ORG}/{EXTRA}」" in text
    assert world.repos == {MAIN} and world.files == {} and [v["name"] for v in world.board["views"]] == ["View 1"]

    # 第一次真跑：沒有任何一件沒做成
    first = world.gh()
    code, text = run([], first)
    assert code == 0, text
    assert "【沒做成】\n（無）" in text
    assert EXTRA in world.repos
    assert set(world.files) == {(spec.repo, spec.path) for spec in CFG.files}
    assert [view["name"] for view in world.board["views"]] == [spec.name for spec in CFG.views]
    assert len(world.commits) == len(CFG.files)  # 每個檔案一次寫入，都掛 noreply 作者（World 的 PUT 會檢查）
    assert all(author == NOREPLY and committer == NOREPLY for *_, author, committer in world.commits)
    # 看板的簡短說明與 README 本來是空的：第一次就設上去，不用 --update-files
    assert world.board["short"] == CFG.project.short_description and world.board["readme"]
    assert "--update-files" not in text  # 沒有任何東西因為「跟範本不同」被留著

    # 第二次真跑：什麼都不用做；分頁的欄位是 GitHub 讀回來的順序，只要欄位對就不能報「欄位跟設定不同」
    second = world.gh()
    code, text = run([], second)
    assert code == 0, text
    assert second.mutations == []
    assert "【新建】\n（無）" in text and "【更新】\n（無）" in text and "【沒做成】\n（無）" in text
    assert "欄位跟設定不同" not in text and "跟設定不同" not in text
    assert "--update-files" not in text


def test_real_run_creates_the_board_when_it_is_missing_then_carries_on_and_a_rerun_changes_nothing():
    world = World(board=False)

    first = world.gh()
    code, text = run([], first)

    assert code == 0, text
    kinds = [call[1] for call in first.mutations]  # GraphQL 是欄位名，REST 是 POST、PUT、DELETE
    assert kinds.index("POST") < kinds.index("createProjectV2")  # 標籤先建，再建看板
    assert len(graphql_inputs(first, "createProjectV2")) == 1
    assert world.board is not None and world.board["title"] == CFG.project.title
    assert [view["name"] for view in world.board["views"]] == [spec.name for spec in CFG.views]
    assert set(world.files) == {(spec.repo, spec.path) for spec in CFG.files}
    assert f"已建立看板「{CFG.project.title}」" in text

    second = world.gh()
    code, text = run([], second)
    assert code == 0, text
    assert second.mutations == []


def test_views_are_built_with_the_fields_that_were_just_created_and_linked():
    """看板一開始沒有季度、組別、近況、工作量：它們建好、接上之後要重讀看板，分頁才拿得到它們的欄位 id。"""
    world = World()
    assert not {"季度", "組別", "近況", "工作量"} & set(world.field_ids())
    fake = world.gh()

    code, text = run([], fake)

    assert code == 0, text
    ids = world.field_ids()
    creates = graphql_inputs(fake, "createProjectV2View")
    assert len(creates) == len(CFG.views) - 1  # View 1 改名成第一個分頁，其餘新建
    visible = {}  # 分頁名稱 → 送出的 visibleFieldIds；沒帶欄位設定的是 None
    for data in [*creates, *graphql_inputs(fake, "updateProjectV2View")]:
        if "name" in data:  # 新建的分頁，加上 View 1 改名那一次（補篩選的更新沒有名稱）
            visible[data["name"]] = data.get("configuration", {}).get("visibleFieldIds")
    assert set(visible) == {spec.name for spec in CFG.views}
    for spec in CFG.views:
        if spec.fields:
            assert visible[spec.name] == [ids[name] for name in spec.fields], spec.name
        else:  # 設定檔沒列欄位的分頁（甘特圖）：GitHub 不收，連 configuration 都不帶
            assert spec.layout == "ROADMAP" and visible[spec.name] is None, spec.name
        if "近況" in spec.fields:
            assert ids["近況"] in visible[spec.name], spec.name
    assert any(spec.layout == "ROADMAP" for spec in CFG.views)  # 確定上面的 else 真的走過


def test_real_run_never_fills_in_placeholders_a_missing_view_is_a_real_failure():
    world = World()
    fake = world.gh()
    fake.graphql_handlers["createProjectV2View"] = refuse  # 除了 View 1 改名的那個，其他分頁都建不起來

    code, text = run([], fake)

    assert code == 1
    assert "找不到值的鍵" in text and "{{view:部門｜列表}}" in text
    # 要寫分頁網址、但分頁不存在的檔案沒有寫；沒用到分頁網址的照寫；任何檔案都沒有帶著「（建立後產生）」
    assert (MAIN, "README.md") not in world.files
    assert (EXTRA, "profile/README.md") not in world.files
    assert (MAIN, ".github/ISSUE_TEMPLATE/02-new-task.yml") in world.files
    placeholder = "（建立後產生）".encode("utf-8")  # 檔案有文字也有位元組（PDF）：都用位元組比
    assert all(placeholder not in World.bytes_of(content) for content in world.files.values())


def test_missing_org_issue_field_fails_that_item_only_and_the_rest_continue():
    fields = {i: name for i, name in World.ORG_ISSUE_FIELDS.items() if name != "組別"}
    world = World(org_issue_fields=fields)

    code, text = run([], world.gh())

    assert code == 1
    assert "組織還沒有 Issue field：組別" in text
    assert [view["name"] for view in world.board["views"]] == [spec.name for spec in CFG.views]  # 分頁照樣建好
    assert set(world.files) == {(spec.repo, spec.path) for spec in CFG.files}  # 檔案照樣寫好
    assert "在網頁上把欄位 組別 加進來" in text  # 組別接不上，分頁上就請人到網頁上加


def test_unreadable_signed_in_account_writes_no_file_but_every_other_step_continues():
    """讀不到登入的帳號，就不知道要掛哪個 noreply 位址：寧可一個檔案都不寫，也不讓個人信箱進 commit 紀錄。"""
    world = World()
    fake = world.gh()
    fake.rest_handlers[("GET", "/user")] = refuse

    code, text = run([], fake)

    assert code == 1
    assert "讀不到目前登入的 GitHub 帳號" in text and "個人信箱" in text and "Resource not accessible" in text
    assert world.files == {} and world.commits == []
    assert [call for call in fake.mutations if call[:2] == ("rest", "PUT")] == []
    # 檔案以外的步驟照做：標籤、分頁、看板說明
    assert [view["name"] for view in world.board["views"]] == [spec.name for spec in CFG.views]
    assert world.board["short"] == CFG.project.short_description and world.board["readme"]
    assert set(world.labels[MAIN]) >= {spec.name for spec in CFG.labels}


# ---------------------------------------------------------------- 輸出與網頁步驟


@pytest.mark.parametrize("args", [[], ["--dry-run"]], ids=["real", "dry-run"])
def test_manual_steps_are_printed_once_in_one_list_ending_with_the_fixed_line(args):
    code, text = run(args, World().gh())

    assert text.count("要在網頁上做的步驟") == 1
    assert text.rstrip().endswith(SAVE_STEP)
    for step in CFG.ui_steps:
        assert step in text
    assert text.count(WEB_ONLY_NOTE) == 1 and text.index(WEB_ONLY_NOTE) < text.index(CFG.ui_steps[0])
    manual = text.split("【要在網頁上做的步驟】")[1]
    assert [line.split(". ", 1)[0] for line in manual.strip().splitlines()] == [
        str(number) for number in range(1, len(manual.strip().splitlines()) + 1)
    ]  # 編號從 1 連續排下去，是同一份清單


def test_update_views_flag_decides_whether_an_existing_view_is_touched():
    world = World()
    run([], world.gh())  # 先真跑一次，設定檔的分頁都在了
    spec = CFG.views[1]
    view = next(view for view in world.board["views"] if view["name"] == spec.name)
    view["filter"] = "有人在網頁上改過"

    # 沒有旗標：完全不動，只把差在哪寫進網頁步驟（在固定的網頁步驟之前）
    plain = world.gh()
    code, text = run([], plain)
    assert code == 0, text
    assert plain.mutations == []
    assert "篩選跟設定不同" in text and "有人在網頁上改過" in text
    assert text.index("篩選跟設定不同") < text.index(CFG.ui_steps[0])

    # 有旗標：只送一次更新，只改有差的篩選
    flagged = world.gh()
    code, text = run(["--update-views"], flagged)
    assert code == 0, text
    assert graphql_inputs(flagged, "updateProjectV2View") == [{"viewId": view["id"], "filter": spec.filter}]
    assert len(flagged.mutations) == 1
    assert view["filter"] == spec.filter


def test_a_column_people_add_by_hand_is_neither_reported_nor_dropped_by_a_rerun():
    """網頁步驟叫人把 Type 加進分頁；加完之後 GitHub 會把 Type 列在分頁的欄位裡。
    重跑不能因此報「欄位跟設定不同」；--update-views 在別的欄位真的不同時，也不能把 Type 拿掉。"""
    world = World()
    run([], world.gh())  # 設定檔的分頁都建好了
    world.board["fields"].append(world._field("Type", "ISSUE_TYPE"))  # 看板的欄位清單裡有 Type
    with_type = [spec for spec in CFG.views if "Type" in spec.manual.get("add_fields", [])]
    assert with_type
    for spec in with_type:  # 人在網頁上照步驟，把 Type 加進這些分頁
        next(view for view in world.board["views"] if view["name"] == spec.name)["fields"].add("Type")

    plain = world.gh()
    code, text = run([], plain)
    assert code == 0, text
    assert plain.mutations == []
    assert "跟設定不同" not in text

    # 其中一個分頁真的少了一個欄位：--update-views 只補這個分頁，而且 Type 還在
    spec = next(spec for spec in with_type if "近況" in spec.fields)
    view = next(view for view in world.board["views"] if view["name"] == spec.name)
    view["fields"].discard("近況")
    flagged = world.gh()
    code, text = run(["--update-views"], flagged)
    assert code == 0, text
    ids = world.field_ids()
    wanted = [*(ids[name] for name in spec.fields), ids["Type"]]  # 設定檔的欄位，加上分頁上本來就有的 Type
    assert graphql_inputs(flagged, "updateProjectV2View") == [
        {"viewId": view["id"], "configuration": {"visibleFieldIds": wanted}}
    ]
    assert len(flagged.mutations) == 1
    assert view["fields"] == {*spec.fields, "Type"}
    assert "程式讀不到" not in text  # 看板有 Type 的 id，送得出去、留得住，不用提醒


def test_update_views_reminds_to_check_a_hand_added_column_that_github_cannot_read_back():
    """真的 GitHub 在人把 Type 加進分頁之後，分頁與看板的欄位清單都讀不到 Type（2026-11-29 實測），程式送不出它的 id：
    --update-views 一改分頁的欄位，Type 多半就被拿掉了，所以報告要請人到網頁上確認。World 的看板本來就沒有 Type。"""
    world = World()
    run([], world.gh())  # 設定檔的分頁都建好了
    spec = next(spec for spec in CFG.views if "Type" in spec.manual.get("add_fields", []) and "近況" in spec.fields)
    view = next(view for view in world.board["views"] if view["name"] == spec.name)
    view["fields"].add("Type")  # 人在網頁上把 Type 加進分頁；看板沒有這個欄位，所以讀不回來
    view["fields"].discard("近況")  # 分頁真的少了一個欄位
    reminder_line = f"分頁「{spec.name}」的欄位已照設定檔更新；程式讀不到手動加的欄位 Type，請到網頁上確認它還在，不在就再加一次"
    preview_line = f"分頁「{spec.name}」的欄位會照設定檔更新；程式讀不到手動加的欄位 Type，更新後請到網頁上確認它還在，不在就再加一次"

    # 沒有 --update-views：不動，只寫出差在哪，沒有這一行提醒
    plain = world.gh()
    code, text = run([], plain)
    assert code == 0, text
    assert plain.mutations == []
    assert "欄位跟設定不同" in text and "程式讀不到" not in text

    # 試跑加 --update-views：不送任何寫入，預覽也要提醒；還沒更新，所以說「會更新」、不說「已更新」
    preview = world.gh()
    code, text = run(["--dry-run", "--update-views"], preview)
    assert code == 0, text
    assert preview.mutations == []
    assert text.count(preview_line) == 1 and text.index(preview_line) < text.index(WEB_ONLY_NOTE)  # 在固定的網頁步驟之前
    assert reminder_line not in text

    # 真跑加 --update-views：只更新這一個分頁、提醒一行；Type 真的被拿掉了，這行提醒的就是這件事
    flagged = world.gh()
    code, text = run(["--update-views"], flagged)
    assert code == 0, text
    ids = world.field_ids()
    wanted = [ids[name] for name in spec.fields]
    assert graphql_inputs(flagged, "updateProjectV2View") == [
        {"viewId": view["id"], "configuration": {"visibleFieldIds": wanted}}
    ]
    assert len(flagged.mutations) == 1
    assert text.count(reminder_line) == 1 and text.index(reminder_line) < text.index(WEB_ONLY_NOTE)
    assert preview_line not in text  # 真跑已經更新了，說「已更新」
    assert view["fields"] == set(spec.fields)

    # 欄位已經照設定檔，再跑一次：沒有東西要更新，也沒有提醒
    again = world.gh()
    code, text = run(["--update-views"], again)
    assert code == 0, text
    assert again.mutations == []
    assert "程式讀不到" not in text


def test_a_rerun_keeps_what_people_edited_by_hand_unless_update_files_is_given():
    """大家手改過的範本檔案與看板說明，重跑時不能被蓋掉；明講 --update-files 才蓋回範本。"""
    world = World()
    run([], world.gh())  # 先真跑一次，全部都照範本
    readme = (MAIN, "README.md")
    from_template = world.files[readme]
    board_readme, short = world.board["readme"], world.board["short"]
    world.files[readme] = "有人在 GitHub 上手改過的 README\n"
    world.board["readme"] = "有人在網頁上改過看板的 README"
    world.board["short"] = "有人改過簡短說明"

    # 沒有旗標（連 --update-views 也一樣）：一個寫入都不送，手改的內容還在，差在哪寫進網頁步驟
    for args in ([], ["--update-views"]):
        plain = world.gh()
        code, text = run(args, plain)
        assert code == 0, text
        assert plain.mutations == []
        assert world.files[readme] == "有人在 GitHub 上手改過的 README\n"
        assert world.board["readme"] == "有人在網頁上改過看板的 README"
        assert world.board["short"] == "有人改過簡短說明"
        assert f"GitHub 上的 {MAIN}/README.md 跟範本不同，沒有覆蓋；要用範本蓋過去，請加 --update-files 再跑一次" in text
        assert "看板的簡短說明跟設定檔不同，沒有覆蓋" in text and "看板的 README 跟範本不同，沒有覆蓋" in text
        assert text.count("--update-files") == 3
        assert text.index("--update-files") < text.index(WEB_ONLY_NOTE)  # 差異在固定的網頁步驟之前
        assert "【更新】\n（無）" in text

    # 有旗標：檔案帶舊檔的 sha 蓋回範本，看板說明一次送出；別的都不動
    flagged = world.gh()
    code, text = run(["--update-files"], flagged)
    assert code == 0, text
    assert world.files[readme] == from_template
    assert world.board["readme"] == board_readme and world.board["short"] == short
    puts = [call for call in flagged.mutations if call[:2] == ("rest", "PUT")]
    assert len(puts) == 1 and puts[0][3]["sha"]
    assert len(graphql_inputs(flagged, "updateProjectV2")) == 1
    assert len(flagged.mutations) == 2
    assert "--update-files" not in text

    # 蓋回去之後再跑一次：又什麼都不用做
    again = world.gh()
    code, text = run([], again)
    assert code == 0, text
    assert again.mutations == []


def test_update_files_in_a_dry_run_previews_the_overwrite_without_sending_it():
    world = World()
    run([], world.gh())
    world.files[(MAIN, "README.md")] = "手改過\n"
    world.board["readme"] = "手改過的看板說明"
    guide = (MAIN, GUIDE_PATH)
    replaced = b"%PDF-1.4\n" + "別人換上去的另一份說明書".encode("utf-8") + b"\x00\xff"
    world.files[guide] = replaced  # 原樣上傳的 PDF 也被換過

    fake = world.gh()
    code, text = run(["--dry-run", "--update-files"], fake)

    assert code == 0, text
    assert fake.mutations == []
    assert f"（試跑）會更新檔案 {MAIN}/README.md" in text and "（試跑）會更新看板說明（README）" in text
    assert f"（試跑）會更新檔案 {MAIN}/{GUIDE_PATH}" in text  # PDF 的內容不同：預覽會用來源檔蓋過去
    assert world.files[(MAIN, "README.md")] == "手改過\n"
    assert world.files[guide] == replaced


# ---------------------------------------------------------------- 說明書 PDF：原樣放進 tasks 的 docs/，說明與 AI 手冊連到它


def guide_source():
    """設定檔裡說明書 PDF 的來源檔（真的那一份）的位元組。"""
    spec = next(spec for spec in CFG.files if spec.path == GUIDE_PATH)
    return (CONFIG.parent / spec.source).read_bytes()


def test_the_guide_pdf_is_uploaded_byte_for_byte_and_linked_from_the_readmes_and_the_ai_manual():
    source = guide_source()
    # 這份 PDF 有 \x00、\r\n 與不是 UTF-8 的位元組：當成文字讀、統一換行字元或加 BOM 都會讓它壞掉，所以要原樣上傳
    assert b"\x00" in source and b"\r\n" in source
    with pytest.raises(UnicodeDecodeError):
        source.decode("utf-8")
    world = World()
    key = (MAIN, GUIDE_PATH)

    # 試跑：預覽會建立 PDF，什麼都沒寫
    dry = world.gh()
    code, text = run(["--dry-run"], dry)
    assert code == 0, text
    assert dry.mutations == [] and world.files == {}
    assert f"（試跑）會建立檔案 {MAIN}/{GUIDE_PATH}" in text

    # 真跑：PDF 一個位元組都沒變，掛 noreply 作者
    first = world.gh()
    code, text = run([], first)
    assert code == 0, text
    assert World.bytes_of(world.files[key]) == source
    assert (*key, NOREPLY, NOREPLY) in world.commits
    assert f"已建立檔案 {MAIN}/{GUIDE_PATH}" in text

    # 說明與 AI 手冊連到它：tasks 的 README 用相對連結，其他地方（組織首頁、AGENTS.md、看板的 README）用完整網址
    assert "(docs/kanban-guide.pdf)" in world.files[(MAIN, "README.md")]
    blob_url = f"https://github.com/{ORG}/{MAIN}/blob/main/docs/kanban-guide.pdf"
    linking = {
        f"{EXTRA}/profile/README.md": world.files[(EXTRA, "profile/README.md")],
        f"{MAIN}/AGENTS.md": world.files[(MAIN, "AGENTS.md")],
        "看板的 README": world.board["readme"],
    }
    for where, body in linking.items():
        assert f"({blob_url})" in body, where

    # 再跑一次：一個寫入都不送。PDF 比 1 MB 大，GitHub 一般的讀法讀不到它的內容（World 也一樣會丟錯），
    # 所以只能列 docs 資料夾、用清單裡的 sha 比，不能去下載它
    second = world.gh()
    code, text = run([], second)
    assert code == 0, text
    assert second.mutations == []
    assert not any(call[2].endswith(f"/contents/{GUIDE_PATH}") for call in second.calls)
    assert "【新建】\n（無）" in text and "【更新】\n（無）" in text and "【沒做成】\n（無）" in text


def test_a_different_guide_pdf_on_github_is_kept_unless_update_files_is_given():
    world = World()
    run([], world.gh())
    key = (MAIN, GUIDE_PATH)
    source = World.bytes_of(world.files[key])
    other = b"%PDF-1.4\n" + "別人換上去的另一份說明書".encode("utf-8") + b"\x00\r\n\xff"
    world.files[key] = other
    differs = f"GitHub 上的 {MAIN}/{GUIDE_PATH} 跟來源檔不同，沒有覆蓋；要用來源檔蓋過去，請加 --update-files 再跑一次"

    # 沒有旗標：一個寫入都不送，換上去的那份還在，差在哪寫進網頁步驟（在固定的網頁步驟之前）
    plain = world.gh()
    code, text = run([], plain)
    assert code == 0, text
    assert plain.mutations == []
    assert world.files[key] == other
    assert text.count(differs) == 1 and text.index(differs) < text.index(WEB_ONLY_NOTE)

    # 有旗標：PDF 帶舊檔的 sha，用來源檔的位元組蓋回去；別的都不動
    flagged = world.gh()
    code, text = run(["--update-files"], flagged)
    assert code == 0, text
    (put,) = flagged.mutations
    assert put[:3] == ("rest", "PUT", f"/repos/{ORG}/{MAIN}/contents/{GUIDE_PATH}")
    assert put[3]["sha"] == blob_sha(other)
    assert World.bytes_of(world.files[key]) == source
    assert differs not in text and "【更新】\n- 已更新檔案" in text

    # 蓋回去之後再跑一次：又什麼都不用做
    again = world.gh()
    code, text = run([], again)
    assert code == 0, text
    assert again.mutations == []


def test_issue_types_are_checked_first_and_the_check_also_runs_in_a_dry_run():
    fake = World().gh()
    code, text = run(["--dry-run"], fake)
    assert code == 0, text
    assert "issueTypes" in fake.calls[1][2]  # 第一個呼叫是確認組織讀得到，緊接著就查 Issue type
    assert f"組織的 Issue type 都已經啟用：{'、'.join(CFG.issue_types)}" in text


@pytest.mark.parametrize("args", [[], ["--dry-run"]], ids=["real", "dry-run"])
def test_missing_or_disabled_issue_types_fail_that_item_only_and_the_rest_continue(args):
    types = [{"name": name, "isEnabled": name != "例行"} for name in World.ISSUE_TYPES if name != "專案"]
    world = World(issue_types=types)
    fake = world.gh()

    code, text = run(args, fake)

    assert code == 1
    (line,) = [line for line in text.splitlines() if "Issue type" in line and "請先到" in line]
    assert "專案" in line and "例行" in line  # 一個沒建、一個沒啟用
    assert "請先到組織設定 → Planning → Issue types 建立或啟用" in line
    if args:
        assert fake.mutations == []  # 試跑只讀不寫
    else:
        assert set(world.files) == {(spec.repo, spec.path) for spec in CFG.files}  # 其他步驟照做


def test_config_option_reads_the_templates_next_to_the_config_file(tmp_path):
    raw = json.loads(CONFIG.read_text(encoding="utf-8"))
    raw["files"] = [{"repo": MAIN, "path": "docs/x.md", "template": "my-template.md"}]
    raw["project"]["readme_template"] = "my-readme.md"
    config = tmp_path / "my-config.json"
    config.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "my-template.md").write_text("標記 {{org}}／{{project_title}}\n", encoding="utf-8")
    (tmp_path / "my-readme.md").write_text("說明 {{repo}}\n", encoding="utf-8")
    world = World()

    code, text = run(["--config", str(config)], world.gh())

    assert code == 0, text
    assert world.files == {(MAIN, "docs/x.md"): f"標記 {ORG}／{CFG.project.title}\n"}
    assert world.board["readme"] == f"說明 {MAIN}\n"


# ---------------------------------------------------------------- 結束碼 2：沒辦法開始或繼續


def test_exit_code_2_when_org_unreadable():
    reason = "Could not resolve to an Organization with the login of 'your-org'."

    def organization(query, variables):
        raise GhError(reason)

    fake = FakeGh(graphql_handlers={"organization": organization})

    code, text = run([], fake)

    assert code == 2
    assert ORG in text and reason in text  # 白話一行：哪個組織、為什麼
    assert "\n" not in text
    assert len(fake.calls) == 1 and fake.mutations == []  # 讀不到組織就什麼都不做


def test_exit_code_2_when_the_config_cannot_be_used(tmp_path):
    bad = tmp_path / "board-config.json"
    bad.write_text("{ 這不是 JSON", encoding="utf-8")
    fake = World().gh()

    code, text = run(["--config", str(bad)], fake)
    assert code == 2 and "設定檔" in text and "\n" not in text
    assert fake.calls == []

    code, text = run(["--config", str(tmp_path / "不存在.json")], fake)
    assert code == 2 and "設定檔" in text and "\n" not in text
    assert fake.calls == []


def test_exit_code_2_when_the_board_cannot_be_read_and_the_finished_part_is_still_reported():
    world = World()
    fake = world.gh()
    organization = fake.graphql_handlers["organization"]

    def board_unreadable(query, variables):
        if "projectsV2" in query:
            raise GhError("Resource not accessible by personal access token")
        return organization(query, variables)

    fake.graphql_handlers["organization"] = board_unreadable

    code, text = run([], fake)

    assert code == 2
    assert "Resource not accessible by personal access token" in text
    assert "建立標籤" in text  # 看板之前已經做完的事照實印出來，不會憑空消失
    assert set(world.labels[MAIN]) >= {spec.name for spec in CFG.labels}


def test_exit_code_2_when_the_board_disappears_before_the_re_read():
    world = World()
    fake = world.gh()
    calls = {"projects": 0}
    organization = fake.graphql_handlers["organization"]

    def board_vanishes(query, variables):
        if "projectsV2" in query:
            calls["projects"] += 1
            if calls["projects"] > 1:  # 第一次（找看板）在，重讀時不見了
                return {"organization": {"projectsV2": {"nodes": []}}}
        return organization(query, variables)

    fake.graphql_handlers["organization"] = board_vanishes

    code, text = run([], fake)

    assert code == 2
    assert CFG.project.title in text


# ---------------------------------------------------------------- gh 的專屬登入資料夾


def test_gh_config_dir_comes_from_the_environment():
    assert gh_config_dir({"KANBAN_GH_CONFIG_DIR": "D:/some/where/gh"}) == Path("D:/some/where/gh")


@pytest.mark.parametrize("environ", [{}, {"KANBAN_GH_CONFIG_DIR": ""}], ids=["unset", "empty"])
def test_gh_config_dir_default(environ):
    assert gh_config_dir(environ) == Path.home() / ".config" / "gh-your-org"


def test_script_help_exits_zero_without_touching_github(monkeypatch, capsys):
    """直接執行這支程式（__main__）：--help 印用法就結束，結束碼 0；不會呼叫 gh（測試裡呼叫 gh 會直接紅）。"""
    monkeypatch.setattr(sys, "argv", ["kanban_setup.py", "--help"])

    with pytest.raises(SystemExit) as info:
        runpy.run_path(str(ROOT / "kanban_setup.py"), run_name="__main__")

    assert info.value.code == 0
    out = capsys.readouterr().out
    assert "--dry-run" in out and "--update-views" in out and "--update-files" in out and "--config" in out
