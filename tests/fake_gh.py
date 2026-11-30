"""測試用的假 Gh：不連 GitHub，只回測試事先排好的答案，並記下每一次呼叫。

用法：
    fake = FakeGh(
        graphql_handlers={"organization": lambda query, variables: {"organization": {"id": "O_1"}}},
        rest_handlers={("GET", "/repos/o/r"): lambda method, path, body: {"name": "r"}},
    )

- graphql 的鍵是 query 裡第一個 query 或 mutation 後面、操作裡的第一個欄位名
  （例：createProjectV2View、organization）；handler(query, variables) 回傳 data 的內容。
- rest 的鍵是 (METHOD, path)：先找完全相同的鍵，沒有就找「路徑是被呼叫路徑開頭」的鍵，路徑最長的贏；
  handler(method, path, body) 回傳解析後的 JSON（或 None）。
- handler 可以丟 GhError 來模擬失敗（例：GhError("Not Found") 當成 404）。
- 沒有 handler 的呼叫丟 AssertionError，測試寫漏就會紅。
"""
from __future__ import annotations

import copy
import re
from typing import Callable

_COMMENT = re.compile(r"#[^\n]*")
_OPERATION_KEYWORD = re.compile(r"\s*(query|mutation|subscription)\b")
# 操作的 { 後面第一個欄位；有別名（alias: field）時取真正的欄位名。
_FIRST_FIELD = re.compile(r"[\s,]*(?:[_A-Za-z][_0-9A-Za-z]*\s*:\s*)?([_A-Za-z][_0-9A-Za-z]*)")


def parse_operation(query: str) -> tuple[str, str]:
    """回傳 (種類, 第一個欄位名)；種類是 "query"、"mutation" 或 "subscription"。

    開頭沒有關鍵字（直接 { ... }）算 query。操作名稱、變數宣告（括號裡）、指令都會跳過。
    """
    text = _COMMENT.sub("", query)
    head = _OPERATION_KEYWORD.match(text)
    kind = head.group(1) if head else "query"
    depth = 0
    for index in range(head.end() if head else 0, len(text)):
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "{" and depth == 0:
            field = _FIRST_FIELD.match(text, index + 1)
            if field:
                return kind, field.group(1)
            break
    raise AssertionError(f"FakeGh 看不懂這個 GraphQL，找不到操作的第一個欄位：{query!r}")


def _is_mutation(call: tuple) -> bool:
    if call[0] == "graphql":
        return parse_operation(call[2])[0] == "mutation"
    return call[1] != "GET"


class FakeGh:
    def __init__(
        self,
        graphql_handlers: dict[str, Callable] | None = None,
        rest_handlers: dict[tuple[str, str], Callable] | None = None,
    ) -> None:
        self.graphql_handlers = dict(graphql_handlers or {})
        self.rest_handlers = dict(rest_handlers or {})
        # 每次呼叫記一筆：("graphql", 欄位名, query, variables) 或 ("rest", METHOD, path, body)。
        self.calls: list[tuple] = []

    @property
    def mutations(self) -> list[tuple]:
        """所有會改東西的呼叫：GraphQL 的 mutation，加上不是 GET 的 REST。"""
        return [call for call in self.calls if _is_mutation(call)]

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        variables = copy.deepcopy(variables) if variables else {}
        _, key = parse_operation(query)
        self.calls.append(("graphql", key, query, variables))
        handler = self.graphql_handlers.get(key)
        if handler is None:
            raise AssertionError(f"FakeGh 沒有處理 graphql「{key}」的 handler，已有：{sorted(self.graphql_handlers)}")
        return handler(query, variables)

    def rest(self, method: str, path: str, body: dict | None = None):
        method = method.upper()
        body = copy.deepcopy(body)  # 記下呼叫當下送出的內容，跟真的 GhCli 一樣
        self.calls.append(("rest", method, path, body))
        handler = self._find_rest_handler(method, path)
        if handler is None:
            raise AssertionError(f"FakeGh 沒有處理 {method} {path} 的 handler，已有：{sorted(self.rest_handlers)}")
        return handler(method, path, body)

    def _find_rest_handler(self, method: str, path: str) -> Callable | None:
        # 完全相同的鍵一定也是最長的開頭，所以「先找完全相同、再找最長開頭」等於「找最長開頭」。
        best_path, best_handler = None, None
        for (key_method, key_path), handler in self.rest_handlers.items():
            if key_method.upper() != method or not path.startswith(key_path):
                continue
            if best_path is None or len(key_path) > len(best_path):
                best_path, best_handler = key_path, handler
        return best_handler
