"""範例資料程式：把 demo-data.json 的範例工作項目放上看板，或整批清掉。可以重跑。

用法（在這個資料夾裡，Windows 要加 -X utf8，中文才不會變亂碼）：
    python -X utf8 seed_demo.py --dry-run    先試跑：只讀取，列出會做什麼，不改任何東西
    python -X utf8 seed_demo.py              把範例放上看板
    python -X utf8 seed_demo.py --clear      把範例移出看板並關閉（不會刪除任何工作項目）

放上看板：範例專用的標籤沒有就建；每個工作項目（上層，接著是它的子任務）本來就有就留著，沒有才建，所以重跑不會重複。
建好後設定看板的狀態與季度，已完成的關閉、有進度留言的留言。
清除：只動認得的範例（標題與上下層都對得上範例資料檔），把它們移出看板並關閉；其他帶範例標籤的工作項目不動，報告裡會點名。
看板的自動加入流程若又把它們加回來，等幾秒後再移出一次，最多三輪；還是移不乾淨的，報告會請你到看板上手動移除。
清掉的範例還帶著範例標籤，之後再放上看板不會重建它們；要重新放一份，得先到 GitHub 上把它們刪掉。
最後印一份報告：新建、更新、本來就有、沒做成、要在網頁上做的步驟。
結束碼：0 全部完成；1 有幾件沒做成；2 讀不到設定檔、範例資料檔、看板或 GitHub 的資料，沒辦法開始。

gh 一律用專屬登入：環境變數 KANBAN_GH_CONFIG_DIR 指到登入資料夾，沒設就用 ~/.config/gh-your-org（跟 kanban_setup.py 一樣）。
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

from kanban.config import ConfigError, load_config
from kanban.demo import DemoError, load_demo
from kanban.gh import Gh, GhCli, GhError
from kanban.project import read_project
from kanban.report import Report
from kanban.seed import clear, read_seed_context, seed
from kanban_setup import DEFAULT_CONFIG, DRY_RUN_NOTICE, gh_config_dir

DEFAULT_DATA = Path(__file__).resolve().parent / "demo-data.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seed_demo.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "把 demo-data.json 的範例工作項目放上 GitHub 專案看板（類型、組別、優先級、日期、近況、標籤、子任務、狀態、季度、進度留言），\n"
            "或用 --clear 整批移出看板並關閉。可以重跑：已經有的不重建。最後印一份報告。"
        ),
        epilog=(
            "結束碼：0 全部完成；1 有幾件沒做成（看報告的「沒做成」）；2 讀不到設定檔、範例資料檔、看板或 GitHub 的資料，沒辦法開始。\n"
            "gh 用專屬登入：環境變數 KANBAN_GH_CONFIG_DIR 指到登入資料夾，沒設就用 ~/.config/gh-your-org。\n"
            "在 Windows 上請用 python -X utf8 執行，中文才不會變亂碼。"
        ),
    )
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG, help="設定檔的路徑（預設：這支程式旁邊的 board-config.json）"
    )
    parser.add_argument(
        "--data", type=Path, default=DEFAULT_DATA, help="範例資料檔的路徑（預設：這支程式旁邊的 demo-data.json）"
    )
    parser.add_argument("--dry-run", action="store_true", help="試跑：只讀取 GitHub、列出會做什麼，不改任何東西")
    parser.add_argument(
        "--clear",
        action="store_true",
        help="清除範例：把認得的範例（標題與上下層都對得上範例資料檔）移出看板並關閉；"
        "其他帶範例標籤的工作項目不動；不會刪除任何工作項目、標籤或欄位",
    )
    return parser


def main(argv: list[str], gh: Gh, out: Callable[[str], None] = print, today: date | None = None) -> int:
    """放上或清除範例，把報告交給 out 印出來，回傳結束碼（0 全部完成、1 有沒做成的、2 沒辦法開始）。

    today 是範例資料裡「離今天幾天」的今天，沒給就用電腦的今天（測試才會給）。
    """
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        out(f"設定檔沒辦法用，沒有做任何事：{exc}")
        return 2
    try:
        demo = load_demo(args.data, cfg, today or date.today())
    except DemoError as exc:
        out(f"範例資料檔沒辦法用，沒有做任何事：{exc}")
        return 2
    if args.dry_run:
        out(DRY_RUN_NOTICE)

    title = cfg.project.title
    try:
        state = read_project(gh, cfg.org, title)
    except GhError as exc:
        out(f"讀不到看板「{title}」，沒有做任何事：{exc}")
        return 2
    if state is None:
        out(f"找不到看板「{title}」，沒有做任何事：請先用 kanban_setup.py 把看板建好")
        return 2
    try:
        ctx = read_seed_context(gh, cfg, demo, state)
    except GhError as exc:
        out(f"讀不到放範例要用的 GitHub 資料，沒有做任何事：{exc}")
        return 2

    report = Report()
    if args.clear:
        clear(gh, ctx, demo, report, args.dry_run)
    else:
        seed(gh, ctx, demo, report, args.dry_run)
    out(report.render())
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], GhCli(gh_config_dir(os.environ))))
