"""kanban.gh 與 tests/fake_gh.py 的測試。

全程不呼叫真的 gh：GhCli 的測試把 subprocess.run 換成假的，FakeGh 本身不連網路。
"""
import json
import os
import subprocess

import pytest

from kanban.gh import GhCli, GhError, build_graphql_body
from tests.fake_gh import FakeGh, parse_operation


def completed(stdout="", stderr="", returncode=0):
    """做一個假的 subprocess.run 回傳值（輸出是 bytes，跟真的一樣）。"""
    return subprocess.CompletedProcess(
        args=[],
        returncode=returncode,
        stdout=stdout.encode("utf-8"),
        stderr=stderr.encode("utf-8"),
    )


class RunLog:
    """假的 subprocess.run：照順序回傳排好的結果（是例外就丟出去），並記下每次收到的指令與參數。"""

    def __init__(self, results):
        self.results = list(results)
        self.calls = []  # [(指令清單, 其他參數), ...]

    def __call__(self, args, **kwargs):
        self.calls.append((list(args), kwargs))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def run_with(monkeypatch):
    """用法：log = run_with(completed(...))；之後 GhCli 呼叫 subprocess.run 都由 log 接手。"""

    def install(*results):
        log = RunLog(results)
        monkeypatch.setattr(subprocess, "run", log)
        return log

    return install


# ---------------------------------------------------------------- 計畫指定的三個測試


def test_graphql_body_is_utf8():
    body = build_graphql_body("query{x}", {"n": "組別"})
    parsed = json.loads(body.decode("utf-8"))  # 用 UTF-8 解得開
    assert parsed["variables"]["n"] == "組別"
    assert parsed["query"] == "query{x}"


def test_graphql_errors_raise(run_with, tmp_path):
    run_with(completed(json.dumps({"errors": [{"message": "Field x\ndoesn't exist"}]})))
    with pytest.raises(GhError) as info:
        GhCli(tmp_path).graphql("query{x}")
    message = str(info.value)
    assert "\n" not in message
    assert "Field x" in message
    assert "doesn't exist" in message


def test_env_has_config_dir(run_with, tmp_path):
    log = run_with(completed(json.dumps({"data": {}})))
    GhCli(tmp_path).graphql("query{x}")
    env = log.calls[0][1]["env"]
    assert env["GH_CONFIG_DIR"] == str(tmp_path)
    assert env.get("PATH") == os.environ.get("PATH")  # 其餘環境變數照舊帶著


# ---------------------------------------------------------------- GhCli：指令、stdin、回傳值


def test_graphql_returns_data_and_sends_utf8_json_on_stdin(run_with, tmp_path):
    log = run_with(completed(json.dumps({"data": {"organization": {"id": "O_1"}}})))
    query = "query($n:String!){ organization(login:$n){ id } }"
    data = GhCli(tmp_path).graphql(query, {"n": "組別"})
    assert data == {"organization": {"id": "O_1"}}
    command, kwargs = log.calls[0]
    assert command == ["gh", "api", "graphql", "--input", "-"]
    assert json.loads(kwargs["input"].decode("utf-8")) == {"query": query, "variables": {"n": "組別"}}


def test_rest_without_body_sends_nothing_on_stdin(run_with, tmp_path):
    log = run_with(completed(json.dumps([{"name": "bug"}])))
    result = GhCli(tmp_path).rest("GET", "/repos/o/r/labels?per_page=100")
    assert result == [{"name": "bug"}]
    command, kwargs = log.calls[0]
    assert command == ["gh", "api", "-X", "GET", "/repos/o/r/labels?per_page=100"]
    assert "input" not in kwargs


def test_rest_with_body_sends_utf8_json_on_stdin(run_with, tmp_path):
    log = run_with(completed(json.dumps({"content": {"sha": "abc"}})))
    body = {"message": "看板建置：新增 README.md", "content": "5Lit5paH"}
    result = GhCli(tmp_path).rest("PUT", "/repos/o/r/contents/README.md", body)
    assert result == {"content": {"sha": "abc"}}
    command, kwargs = log.calls[0]
    assert command == ["gh", "api", "-X", "PUT", "/repos/o/r/contents/README.md", "--input", "-"]
    assert json.loads(kwargs["input"].decode("utf-8")) == body


def test_rest_204_returns_none(run_with, tmp_path):
    run_with(completed(""))
    assert GhCli(tmp_path).rest("DELETE", "/repos/o/r/labels/bug") is None


# ---------------------------------------------------------------- GhCli：錯誤都變成一行白話的 GhError


@pytest.mark.parametrize(
    "stdout, stderr, returncode, expected",
    [
        # GraphQL 出錯時 gh 結束碼是 1：JSON 在 stdout、摘要在 stderr，取 errors[0].message
        (
            json.dumps({"data": None, "errors": [{"message": "Could not resolve to an Organization"}]}),
            "gh: Could not resolve to an Organization\n",
            1,
            "Could not resolve to an Organization",
        ),
        # REST 的 404：本文最上層有 message
        (
            json.dumps({"message": "Not Found", "status": "404"}),
            "gh: Not Found (HTTP 404)\n",
            1,
            "Not Found",
        ),
        # errors 裡的項目沒有 message（REST 的 422 常見）：退回最上層的 message
        (
            json.dumps({"message": "Validation Failed", "errors": [{"resource": "Label", "code": "already_exists"}]}),
            "gh: Validation Failed (HTTP 422)\n",
            1,
            "Validation Failed",
        ),
        # 兩邊都有 message：errors[0].message 說得比較具體，優先用它
        (
            json.dumps(
                {
                    "message": "Repository creation failed.",
                    "errors": [{"resource": "Repository", "code": "custom", "message": "name already exists"}],
                }
            ),
            "gh: Repository creation failed. (HTTP 422)\n",
            1,
            "name already exists",
        ),
        # 本文不是 JSON：用 stderr，多行折成一行
        ("", "gh: Not Found (HTTP 404)\nTry again\n", 1, "gh: Not Found (HTTP 404) Try again"),
        # 什麼都沒說：給白話的預設訊息
        ("", "", 1, "gh 呼叫失敗（結束碼 1），GitHub 沒有說明原因"),
    ],
)
def test_error_message_comes_from_github_first(run_with, tmp_path, stdout, stderr, returncode, expected):
    run_with(completed(stdout, stderr, returncode))
    with pytest.raises(GhError) as info:
        GhCli(tmp_path).rest("GET", "/repos/o/missing")
    assert str(info.value) == expected


def test_missing_gh_command_is_reported_in_plain_words(run_with, tmp_path):
    run_with(FileNotFoundError("gh"))
    with pytest.raises(GhError) as info:
        GhCli(tmp_path).rest("GET", "/user")
    assert "gh" in str(info.value)
    assert "\n" not in str(info.value)


def test_non_json_success_is_reported(run_with, tmp_path):
    run_with(completed("<html>oops</html>"))
    with pytest.raises(GhError):
        GhCli(tmp_path).rest("GET", "/user")


# ---------------------------------------------------------------- GhCli：gh 卡住或根本啟動不了

CALLS = [
    pytest.param(lambda cli: cli.graphql("query{x}"), id="graphql"),
    pytest.param(lambda cli: cli.rest("GET", "/user"), id="rest"),
]


@pytest.mark.parametrize("call", CALLS)
def test_every_gh_call_has_a_timeout(run_with, tmp_path, call):
    """網路斷掉時 gh 可能永遠不回來：每次呼叫都帶 120 秒的期限。"""
    log = run_with(completed(json.dumps({"data": {}})))
    call(GhCli(tmp_path))
    assert log.calls[0][1]["timeout"] == 120


@pytest.mark.parametrize("call", CALLS)
def test_gh_that_does_not_answer_in_time_is_reported_in_plain_words(run_with, tmp_path, call):
    run_with(subprocess.TimeoutExpired(["gh", "api"], 120))
    with pytest.raises(GhError) as info:
        call(GhCli(tmp_path))
    assert str(info.value) == "gh 超過 120 秒沒有回應，請檢查網路後再跑一次"


def test_other_os_errors_are_reported_in_one_plain_line(run_with, tmp_path):
    """gh 找不到以外的啟動失敗（例如沒有執行權限）：一樣變成白話的 GhError，不讓例外直接噴出來。"""
    run_with(PermissionError(13, "Access is denied.\r\n(第二行)"))
    with pytest.raises(GhError) as info:
        GhCli(tmp_path).rest("GET", "/user")
    message = str(info.value)
    assert message.startswith("沒辦法執行 gh 指令")
    assert "Access is denied." in message
    assert "\n" not in message and "\r" not in message


def test_graphql_response_without_data_is_reported(run_with, tmp_path):
    run_with(completed(json.dumps({"foo": 1})))
    with pytest.raises(GhError):
        GhCli(tmp_path).graphql("query{x}")


# ---------------------------------------------------------------- GhCli：專屬登入不能被 token 環境變數蓋過

TOKEN_VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")


def test_token_environment_variables_never_reach_gh(run_with, monkeypatch, tmp_path):
    """gh 會優先用這幾個環境變數裡的 token，蓋過 GH_CONFIG_DIR 裡存的登入，所以一個都不能帶進子行程。"""
    for name in TOKEN_VARIABLES:
        monkeypatch.setenv(name, "fake-token-for-test")
    log = run_with(completed(json.dumps({"data": {}})))
    GhCli(tmp_path).graphql("query{x}")
    env = log.calls[0][1]["env"]
    # 只比對變數名稱：失敗時 pytest 不會把整份環境變數（可能有真的機密）印出來。
    assert [name for name in TOKEN_VARIABLES if name in env] == []
    assert env["GH_CONFIG_DIR"] == str(tmp_path)
    # 只是子行程拿不到；這支程式自己的環境變數沒被動過。
    assert [name for name in TOKEN_VARIABLES if name not in os.environ] == []


# ---------------------------------------------------------------- 測試環境：真的 gh 一律被擋下


def test_real_gh_is_blocked_in_tests():
    with pytest.raises(AssertionError):
        subprocess.run(["gh", "--version"])


# ---------------------------------------------------------------- FakeGh：後面幾個 Task 的測試都靠它


@pytest.mark.parametrize(
    "query, expected",
    [
        ("query($org:String!){ organization(login:$org){ id } }", ("query", "organization")),
        (
            "mutation($i:CreateProjectV2ViewInput!){ createProjectV2View(input:$i){ projectV2View{ id } } }",
            ("mutation", "createProjectV2View"),
        ),
        ('query { organization(login: "x") { id } }', ("query", "organization")),
        ("{ viewer { login } }", ("query", "viewer")),
        (
            "query ReadOrg($org: String!, $n: Int = 10) {\n  # 註解裡的 { 不算\n  organization(login: $org) { id } }",
            ("query", "organization"),
        ),
        # 變數宣告（括號裡）有物件預設值：括號裡的 { 不是操作的開頭
        ("query Q($f: In = {a: 1}) { organization { id } }", ("query", "organization")),
        ('mutation { renamed: addStar(input: {starrableId: "x"}) { clientMutationId } }', ("mutation", "addStar")),
        ('{ search(query: "x", type: REPOSITORY, first: 1) { repositoryCount } }', ("query", "search")),
    ],
)
def test_parse_operation_finds_kind_and_first_field(query, expected):
    assert parse_operation(query) == expected


def test_fake_gh_routes_graphql_by_field_name_and_records_calls():
    seen = []

    def organization(query, variables):
        seen.append((query, variables))
        return {"organization": {"id": "O_1"}}

    fake = FakeGh(graphql_handlers={"organization": organization})
    query = "query($org:String!){ organization(login:$org){ id } }"
    data = fake.graphql(query, {"org": "your-org"})
    assert data == {"organization": {"id": "O_1"}}
    assert seen == [(query, {"org": "your-org"})]
    assert fake.calls == [("graphql", "organization", query, {"org": "your-org"})]
    assert fake.mutations == []


def test_fake_gh_without_variables_passes_an_empty_dict():
    seen = []
    fake = FakeGh(graphql_handlers={"viewer": lambda query, variables: seen.append(variables) or {}})
    fake.graphql("{ viewer { login } }")
    assert seen == [{}]


def test_fake_gh_rest_exact_key_then_longest_prefix():
    fake = FakeGh(
        rest_handlers={
            ("GET", "/repos/o/r"): lambda method, path, body: "short",
            ("GET", "/repos/o/r/contents"): lambda method, path, body: "long",
            ("GET", "/repos/o/r/contents/README.md"): lambda method, path, body: "exact",
        }
    )
    assert fake.rest("GET", "/repos/o/r/contents/README.md") == "exact"
    assert fake.rest("GET", "/repos/o/r/contents/.github/ISSUE_TEMPLATE/config.yml") == "long"
    assert fake.rest("GET", "/repos/o/r/labels?per_page=100") == "short"


def test_fake_gh_rest_handler_gets_method_path_and_body_and_method_must_match():
    seen = []
    fake = FakeGh(rest_handlers={("POST", "/orgs/o/repos"): lambda method, path, body: seen.append((method, path, body))})
    fake.rest("post", "/orgs/o/repos", {"name": "tasks"})
    assert seen == [("POST", "/orgs/o/repos", {"name": "tasks"})]
    with pytest.raises(AssertionError):
        fake.rest("GET", "/orgs/o/repos")  # 路徑對、方法不對：不算有 handler


def test_fake_gh_mutations_are_graphql_mutations_and_non_get_rest():
    noop = lambda *args: {}  # noqa: E731
    fake = FakeGh(
        graphql_handlers={"organization": noop, "createProjectV2": noop},
        rest_handlers={("GET", "/a"): noop, ("POST", "/b"): noop, ("DELETE", "/c"): noop},
    )
    fake.graphql("query{ organization { id } }")
    fake.graphql("mutation($i:X!){ createProjectV2(input:$i){ projectV2{ id } } }", {"i": {}})
    fake.rest("GET", "/a")
    fake.rest("POST", "/b", {"x": 1})
    fake.rest("DELETE", "/c")
    assert [(call[0], call[1]) for call in fake.mutations] == [
        ("graphql", "createProjectV2"),
        ("rest", "POST"),
        ("rest", "DELETE"),
    ]
    assert len(fake.calls) == 5


def test_fake_gh_records_a_snapshot_of_what_was_sent():
    fake = FakeGh(rest_handlers={("POST", "/b"): lambda method, path, body: None})
    body = {"options": ["a"]}
    fake.rest("POST", "/b", body)
    body["options"].append("b")  # 呼叫完才改，真的 GhCli 早就把內容送出去了
    assert fake.calls[0][3] == {"options": ["a"]}


def test_fake_gh_missing_handler_raises_assertion_error_and_still_records_the_call():
    fake = FakeGh()
    with pytest.raises(AssertionError, match="organization"):
        fake.graphql("query{ organization { id } }")
    with pytest.raises(AssertionError, match="/nope"):
        fake.rest("GET", "/nope")
    assert [call[0] for call in fake.calls] == ["graphql", "rest"]


def test_fake_gh_handler_can_raise_gh_error():
    def not_found(method, path, body):
        raise GhError("Not Found")

    fake = FakeGh(rest_handlers={("GET", "/repos/o/x"): not_found})
    with pytest.raises(GhError, match="Not Found"):
        fake.rest("GET", "/repos/o/x")
