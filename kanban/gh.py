"""呼叫 GitHub：把 gh 指令包成 Gh 介面。

其他模組只認 Gh 介面，不自己碰 subprocess；測試用 tests/fake_gh.py 的 FakeGh 取代 GhCli，
所以測試永遠不會連到真的 GitHub。
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Protocol


class GhError(Exception):
    """GitHub 呼叫失敗；訊息是白話一行。"""


class Gh(Protocol):
    """跟 GitHub 講話的介面：GhCli 是真的，tests/fake_gh.py 的 FakeGh 是測試用的假的。"""

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        """送一次 GraphQL，回傳回應裡的 data。"""
        ...

    def rest(self, method: str, path: str, body: dict | None = None) -> dict | list | None:
        """送一次 REST，回傳解析後的 JSON；GitHub 沒有回內容（HTTP 204）時回 None。"""
        ...


def _json_bytes(payload: object) -> bytes:
    """中文直接寫成 UTF-8，不靠系統預設編碼（Windows 預設不是 UTF-8）。"""
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def build_graphql_body(query: str, variables: dict | None = None) -> bytes:
    """GraphQL 的請求本體：UTF-8 的 JSON。"""
    return _json_bytes({"query": query, "variables": variables or {}})


def _text(raw: bytes | str | None) -> str:
    """subprocess 的輸出（bytes）轉成文字；一律照 UTF-8 解，解不開的字元換成 ?。"""
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


def _one_line(text: str) -> str:
    """把換行與連續空白折成單一空格，訊息才會是一行。"""
    return " ".join(text.split())


def _first_message(payload: object) -> str | None:
    """取 GitHub 回的第一則 message：先看 errors[0].message，沒有就看最上層的 message。"""
    if not isinstance(payload, dict):
        return None
    errors = payload.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict) and errors[0].get("message"):
        return str(errors[0]["message"])
    message = payload.get("message")
    return str(message) if message else None


# gh 會優先用這幾個環境變數裡的 token，蓋過 GH_CONFIG_DIR 裡存的專屬登入，所以子行程一律不帶它們。
_TOKEN_VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")

# 每次呼叫 gh 最多等這麼久；網路斷掉時 gh 可能永遠不回來，等不到就當作這一次呼叫失敗。
GH_TIMEOUT_SECONDS = 120


class GhCli:
    """用 gh 指令實作 Gh。

    每次呼叫都帶 GH_CONFIG_DIR，並且不帶 GH_TOKEN 這類 token 環境變數，
    讓這支程式只用專屬的 gh 登入，不碰電腦上預設的 gh 帳號。
    """

    def __init__(self, config_dir: Path) -> None:
        self._config_dir = config_dir

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        payload = self._call(["gh", "api", "graphql", "--input", "-"], build_graphql_body(query, variables))
        data = payload.get("data") if isinstance(payload, dict) else None
        if data is None:
            raise GhError("GitHub 的回應裡沒有 data，沒辦法讀")
        return data

    def rest(self, method: str, path: str, body: dict | None = None) -> dict | list | None:
        args = ["gh", "api", "-X", method, path]
        stdin = None
        if body is not None:
            args += ["--input", "-"]
            stdin = _json_bytes(body)
        return self._call(args, stdin)

    def _call(self, args: list[str], stdin: bytes | None) -> object:
        """執行一次 gh，回傳解析後的 JSON（沒有內容回 None）；失敗一律丟 GhError。"""
        env = dict(os.environ)  # 複製一份給子行程用，不動這支程式自己的環境變數
        for name in _TOKEN_VARIABLES:
            env.pop(name, None)
        env["GH_CONFIG_DIR"] = str(self._config_dir)
        feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
        try:
            done = subprocess.run(args, capture_output=True, env=env, check=False, timeout=GH_TIMEOUT_SECONDS, **feed)
        except FileNotFoundError as exc:
            raise GhError("找不到 gh 指令：請先安裝 GitHub CLI（gh），並確認在終端機打 gh 找得到") from exc
        except subprocess.TimeoutExpired as exc:
            raise GhError(f"gh 超過 {GH_TIMEOUT_SECONDS} 秒沒有回應，請檢查網路後再跑一次") from exc
        except OSError as exc:  # 找不到以外的啟動失敗，例如沒有執行權限
            raise GhError(f"沒辦法執行 gh 指令：{_one_line(str(exc)) or type(exc).__name__}") from exc

        out = _text(done.stdout).strip()
        payload, readable = None, True
        if out:
            try:
                payload = json.loads(out)
            except ValueError:
                readable = False

        has_errors = isinstance(payload, dict) and bool(payload.get("errors"))
        if done.returncode != 0 or has_errors:
            message = _one_line(_first_message(payload) or _text(done.stderr))
            raise GhError(message or f"gh 呼叫失敗（結束碼 {done.returncode}），GitHub 沒有說明原因")
        if not readable:
            raise GhError("GitHub 回傳的內容不是 JSON，沒辦法讀")
        return payload
