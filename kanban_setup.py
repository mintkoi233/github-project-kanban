"""看板建置程式：照 board-config.json，把 GitHub 組織裡的專案看板、repo 標籤與說明檔建好。可以重跑。

用法（在這個資料夾裡，Windows 要加 -X utf8，中文才不會變亂碼）：
    python -X utf8 kanban_setup.py --dry-run         先試跑：只讀取，列出會做什麼，不改任何東西
    python -X utf8 kanban_setup.py                   真的做
    python -X utf8 kanban_setup.py --update-views    已經在看板上的分頁，也改回設定檔的樣子
    python -X utf8 kanban_setup.py --update-files    已經有的說明檔（含原樣上傳的檔案）與看板說明，也蓋回範本或來源檔的樣子

照順序做：先確認組織的 Issue type（只檢查）→ 額外的 repo → 主 repo 的標籤 → 看板 → 狀態選項 → 季度欄位 →
Issue field → 分頁 → 說明檔 → 看板說明。
說明檔有兩種：範本（代入設定檔的名稱與網址再寫上去），和原樣上傳的檔案（例：說明書 PDF，一個位元組都不改）。
已經有的不重建，也不刪使用者的資料：分頁、說明檔、看板說明跟設定檔、範本或來源檔不同時，預設不動，只在報告提醒；
要蓋回去才加 --update-views、--update-files。最後印一份報告：新建、更新、本來就有、沒做成、要在網頁上做的步驟。
結束碼：0 全部完成；1 有幾件沒做成；2 讀不到設定檔、組織或看板，沒辦法繼續。

gh 一律用專屬登入：環境變數 KANBAN_GH_CONFIG_DIR 指到登入資料夾，沒設就用 ~/.config/gh-your-org；
這支程式只把路徑交給 gh，不讀那個資料夾裡的任何檔案。
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from kanban.config import BoardConfig, ConfigError, load_config
from kanban.gh import Gh, GhCli, GhError
from kanban.project import (
    FieldState,
    ProjectState,
    ensure_issue_fields,
    ensure_issue_types,
    ensure_project,
    ensure_project_meta,
    ensure_quarters,
    ensure_status,
    org_id,
    read_project,
)
from kanban.repo import PENDING, build_context, ensure_files, ensure_labels, ensure_repo, render_template
from kanban.report import Report
from kanban.views import ensure_views, manual_steps

DEFAULT_CONFIG = Path(__file__).resolve().parent / "board-config.json"

DRY_RUN_NOTICE = "（試跑）只讀取 GitHub，不會改任何東西；下面列的是真跑時會做的事。"
MISSING_BOARD_STEP = "看板建好後再跑一次，其餘步驟才會做"


def gh_config_dir(environ: Mapping[str, str]) -> Path:
    """gh 專屬登入的資料夾：環境變數 KANBAN_GH_CONFIG_DIR，沒設（或是空的）就用 ~/.config/gh-your-org。

    只算出路徑，不讀裡面的任何檔案。
    """
    value = environ.get("KANBAN_GH_CONFIG_DIR")
    return Path(value) if value else Path.home() / ".config" / "gh-your-org"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kanban_setup.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "照 board-config.json，在 GitHub 組織裡把專案看板（狀態、季度、欄位、分頁）、repo 的標籤與說明檔建好。\n"
            "可以重跑：已經有的不重建，也不刪使用者的資料。最後印一份報告，包含只能在網頁上做的步驟。"
        ),
        epilog=(
            "結束碼：0 全部完成；1 有幾件沒做成（看報告的「沒做成」）；2 讀不到設定檔、組織或看板，沒辦法繼續。\n"
            "gh 用專屬登入：環境變數 KANBAN_GH_CONFIG_DIR 指到登入資料夾，沒設就用 ~/.config/gh-your-org。\n"
            "在 Windows 上請用 python -X utf8 執行，中文才不會變亂碼。"
        ),
    )
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG, help="設定檔的路徑（預設：這支程式旁邊的 board-config.json）"
    )
    parser.add_argument("--dry-run", action="store_true", help="試跑：只讀取 GitHub、列出會做什麼，不改任何東西")
    parser.add_argument(
        "--update-views",
        action="store_true",
        help="已經在看板上的分頁，跟設定檔不同的地方也改回設定檔的樣子（預設不動，免得蓋掉大家在網頁上設的分組與排序）",
    )
    parser.add_argument(
        "--update-files",
        action="store_true",
        help=(
            "已經在 GitHub 上的說明檔（包括原樣上傳的檔案，例：說明書 PDF）、看板的簡短說明與 README，"
            "跟設定檔、範本或來源檔不同的地方，也蓋回範本或來源檔的樣子（預設不動，免得蓋掉大家手動改的內容）"
        ),
    )
    return parser


def _read_board(gh: Gh, cfg: BoardConfig) -> ProjectState:
    """重新讀一次看板（真跑時，前面的步驟剛改過它）；讀不到就丟 GhError，主程式會停下來。"""
    state = read_project(gh, cfg.org, cfg.project.title)
    if state is None:
        raise GhError(f"看板「{cfg.project.title}」剛才還在，重新讀的時候找不到它了")
    return state


def _with_pending_fields(cfg: BoardConfig, state: ProjectState) -> ProjectState:
    """試跑用：真跑時會先建好的欄位（季度）與接上的 Issue field，在看板上還沒有，先算成已經有。

    試跑不寫任何東西，所以不重讀看板；少了這一步，分頁的預演會把這些欄位當成「看板上找不到」，
    叫人去網頁上加，跟真跑的結果對不起來。欄位的 id 用不到（試跑不送任何寫入），填 PENDING。
    唯一的樂觀假設：組織裡根本沒有的 Issue field，真跑時接不上，這裡也算成已經有；
    那件事 ensure_issue_fields 已經記在「沒做成」裡了，報告不會漏。
    """
    fields = dict(state.fields)
    for name in (cfg.quarter_field.name, *cfg.issue_fields):
        fields.setdefault(name, FieldState(PENDING, name, ""))
    return replace(state, fields=fields)


def _run(gh: Gh, cfg: BoardConfig, args: argparse.Namespace, report: Report) -> None:
    """照順序做完每一步，結果記進 report。讀不到看板（GhError）時往外丟，由 main 停下來。"""
    dry = args.dry_run
    base_dir = args.config.parent  # 設定檔裡的範本與來源檔路徑，相對於設定檔所在的資料夾

    for spec in cfg.extra_repos:
        ensure_repo(gh, cfg.org, spec, report, dry)
    ensure_labels(gh, cfg.org, cfg.repo, cfg, report, dry)

    state = ensure_project(gh, cfg, report, dry)
    if state is None:  # 試跑，而且看板還不存在：後面每一步都要有看板才做得了
        report.add("manual", MISSING_BOARD_STEP)
        return

    ensure_status(gh, cfg, state, report, dry)
    ensure_quarters(gh, cfg, state, report, dry)
    ensure_issue_fields(gh, cfg, state, report, dry)

    # 季度欄位與 Issue field 剛建好、接上：真跑要重讀看板，分頁才拿得到它們的欄位 id。
    # 試跑什麼都沒改，不重讀，改成把這些欄位先算成已經有。
    board = _with_pending_fields(cfg, state) if dry else _read_board(gh, cfg)
    ensure_views(gh, cfg, board, report, dry, update_existing=args.update_views)
    if not dry:
        state = _read_board(gh, cfg)  # 分頁剛建好：檔案裡的分頁網址要用它們真正的編號

    context = build_context(cfg, state, preview_new_views=dry)
    ensure_files(gh, cfg, context, base_dir, report, dry, update_existing=args.update_files)
    try:
        readme = render_template(base_dir, cfg.project.readme_template, context)
    except ConfigError as exc:
        report.add("failed", f"看板的說明（README）沒有更新：{exc}")
    else:
        ensure_project_meta(
            gh, state, cfg.project.short_description, readme, report, dry, update_existing=args.update_files
        )

    for step in manual_steps(cfg, state.url):
        report.add("manual", step)


def main(argv: list[str], gh: Gh, out: Callable[[str], None] = print) -> int:
    """執行一次建置，把報告交給 out 印出來，回傳結束碼（0 全部完成、1 有沒做成的、2 沒辦法開始或繼續）。"""
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        out(f"設定檔沒辦法用，沒有做任何事：{exc}")
        return 2
    if args.dry_run:
        out(DRY_RUN_NOTICE)
    try:
        org_id(gh, cfg.org)  # 先確認讀得到組織；讀不到就什麼都不做
    except GhError as exc:
        out(f"讀不到組織「{cfg.org}」，沒有做任何事：{exc}")
        return 2

    report = Report()
    ensure_issue_types(gh, cfg, report)  # 只讀不寫，試跑也檢查；組織的 Issue type 要先在網頁上建好、啟用
    try:
        _run(gh, cfg, args, report)
    except GhError as exc:
        out(report.render())
        out(f"沒辦法繼續，已經停在這裡：{exc}（上面是停下來之前做完的部分，原因排除後可以直接重跑）")
        return 2
    out(report.render())
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], GhCli(gh_config_dir(os.environ))))
