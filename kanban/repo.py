"""repo 與檔案：額外的 repo、標籤、範本代入，以及把範本、原樣上傳的檔案寫進 repo 的檔案。

每個 ensure_ 函式先讀現況、只補缺的，不刪使用者資料。dry=True 時只讀不寫：把「會做什麼」記進報告，訊息開頭是
「（試跑）」，放在真跑時會落入的那一類（created 或 changed），一個寫入都不送。讀不到現況、寫入被 GitHub 拒絕時
記成 failed，不中斷後面的項目，也不丟例外（跟 project.py 一樣）。
這裡會刪東西的只有一處：設定檔 default_labels_to_remove 列的 GitHub 預設標籤，而且要確定它沒掛在任何工作項目上。
標籤只讀 repo 的前 LABELS_READ 個。
repo 裡已經有的檔案可能被大家手改過：內容跟範本（或來源檔）不同時預設不蓋，只在報告裡提醒，明講要更新
（update_existing）才蓋。
檔案有兩種：範本（template）是文字，讀進來代入 {{鍵}} 再寫上去，用文字跟 repo 裡的比；原樣上傳的檔案（source，
例：PDF）一個位元組都不改，也不下載來比（GitHub 一般的讀法讀不到超過 1 MB 的檔案內容），改成列出它所在的資料夾，
用清單上每個檔案附的 sha（git 的 blob SHA-1）跟本機算的比。
寫檔案的 commit 一律用目前登入帳號的 GitHub noreply 位址當作者，個人信箱不會出現在組織成員看得到的紀錄裡。
"""
from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from urllib.parse import quote

from .config import BoardConfig, ConfigError, RepoSpec
from .gh import Gh, GhError
from .project import ProjectState, same_text
from .report import Report

LABELS_READ = 100

# GitHub 說「沒有這個東西」的訊息（HTTP 404）：一般是 Not Found；空的 repo 讀任何檔案都是 404 加上第二句。
NOT_FOUND = "Not Found"
EMPTY_REPO = "This repository is empty"

# 範本裡分頁網址的鍵是 view:<分頁名稱>；試跑時分頁還沒建，網址先填 PENDING（見 build_context）。
VIEW_KEY = "view:"
PENDING = "（建立後產生）"

# ---------------------------------------------------------------- GraphQL（值一律用變數傳）

# 標籤掛在幾張 Issue 與 PR 上（含已經關閉的）。
LABEL_USAGE_QUERY = """
query($org: String!, $repo: String!, $label: String!) {
  repository(owner: $org, name: $repo) {
    label(name: $label) { issues { totalCount } pullRequests { totalCount } }
  }
}
"""

# ---------------------------------------------------------------- 寫入：REST


def _write(gh: Gh, report: Report, dry: bool, kind: str, method: str, path: str, body: dict | None, what: str) -> None:
    """送出一次 REST 寫入，what 是這一步做的事（例：「建立標籤「X」」）。

    語意跟 project.py 的 _write 一樣：試跑只記下「會做什麼」、不送；GitHub 拒絕時記成沒做成，不中斷後面的步驟。
    """
    if dry:
        report.add(kind, f"（試跑）會{what}")
        return
    try:
        gh.rest(method, path, body)
    except GhError as exc:
        report.add("failed", f"{what}沒做成：{exc}")
        return
    report.add(kind, f"已{what}")


# ---------------------------------------------------------------- 確保：repo 與標籤


def ensure_repo(gh: Gh, org: str, spec: RepoSpec, report: Report, dry: bool) -> None:
    """repo 已經有就留著；GitHub 說沒有（404）才建立。查不到的原因不是「沒有」（例如沒權限）就不建，記成沒做成。"""
    full_name = f"{org}/{spec.name}"
    try:
        gh.rest("GET", f"/repos/{full_name}")
    except GhError as exc:
        if NOT_FOUND not in str(exc):
            report.add("failed", f"讀不到 repo「{full_name}」，沒辦法確認要不要建立：{exc}")
            return
        body = {"name": spec.name, "description": spec.description, "private": spec.private}
        kind = "私人" if spec.private else "公開"
        _write(gh, report, dry, "created", "POST", f"/orgs/{org}/repos", body, f"建立{kind} repo「{full_name}」")
        return
    report.add("kept", f"repo「{full_name}」本來就有")


def _usage(gh: Gh, org: str, repo: str, name: str) -> int:
    """標籤掛在幾張工作項目（Issue 加 PR）上；GitHub 說沒有這個標籤時丟 GhError。"""
    data = gh.graphql(LABEL_USAGE_QUERY, {"org": org, "repo": repo, "label": name})
    label = (data.get("repository") or {}).get("label")
    if not label:
        raise GhError("GitHub 查不到這個標籤")
    return label["issues"]["totalCount"] + label["pullRequests"]["totalCount"]


def _remove_unused_default(gh: Gh, org: str, repo: str, name: str, report: Report, dry: bool) -> None:
    """GitHub 預設標籤只在確定沒掛在任何工作項目上時才刪；掛著東西的留著，把原因寫進報告。"""
    try:
        used = _usage(gh, org, repo, name)
    except GhError as exc:
        report.add("failed", f"讀不到預設標籤「{name}」掛在幾張工作項目上，所以沒有刪：{exc}")
        return
    if used:
        report.add("kept", f"預設標籤「{name}」掛在 {used} 張工作項目上，所以沒有刪")
        return
    path = f"/repos/{org}/{repo}/labels/{quote(name, safe='')}"
    _write(gh, report, dry, "changed", "DELETE", path, None, f"在 {repo} 刪除沒有在用的預設標籤「{name}」")


def ensure_labels(gh: Gh, org: str, repo: str, cfg: BoardConfig, report: Report, dry: bool) -> None:
    """設定檔的標籤缺的就建；已經有的不動（顏色、說明被人改過也一樣）。

    GitHub 預設標籤（default_labels_to_remove）存在、而且沒掛在任何工作項目上，才刪。
    """
    base = f"/repos/{org}/{repo}/labels"
    try:
        listing = gh.rest("GET", f"{base}?per_page={LABELS_READ}")
    except GhError as exc:
        report.add("failed", f"讀不到 repo「{org}/{repo}」的標籤，沒辦法建立或整理標籤：{exc}")
        return
    existing = {label["name"] for label in listing or []}

    for spec in cfg.labels:
        if spec.name not in existing:
            body = {"name": spec.name, "color": spec.color, "description": spec.description}
            _write(gh, report, dry, "created", "POST", base, body, f"在 {repo} 建立標籤「{spec.name}」")
    present = [spec.name for spec in cfg.labels if spec.name in existing]
    if present:
        report.add("kept", f"{repo} 的標籤本來就有：{'、'.join(present)}")

    for name in cfg.default_labels_to_remove:
        if name in existing:
            _remove_unused_default(gh, org, repo, name, report, dry)


# ---------------------------------------------------------------- 範本代入

_PLACEHOLDER = re.compile(r"\{\{([^{}]*)\}\}")


def render(text: str, context: dict[str, str]) -> str:
    """把 {{鍵}} 換成 context 的值；有找不到值的鍵就丟 ConfigError，訊息列出每個鍵（重複的只列一次）。

    鍵要一字不差（{{ org }} 這種多了空格的不算 org），寧可報錯，也不讓沒替換的 {{...}} 寫上 GitHub。
    只換一輪：換進去的值裡面如果有 {{...}}，不會再被展開。
    """
    unknown: list[str] = []

    def fill(match: re.Match) -> str:
        key = match.group(1)
        if key in context:
            return context[key]
        if key not in unknown:
            unknown.append(key)
        return match.group(0)

    result = _PLACEHOLDER.sub(fill, text)
    if unknown:
        raise ConfigError("有找不到值的鍵：" + "、".join("{{" + key + "}}" for key in unknown))
    return result


def render_template(base_dir: Path, template: str, context: dict[str, str]) -> str:
    """讀範本檔（路徑相對於 base_dir）再代入；讀不到或有沒替換的鍵丟 ConfigError，訊息指出是哪個範本。

    讀檔時不指定換行字元，所以範本在 Windows 上存成 CRLF 也會統一成 LF：寫上 GitHub 的內容在每台電腦都一樣。
    用 utf-8-sig 讀：範本被存成「附 BOM」的 UTF-8 時，BOM 不會跑進寫上 GitHub 的檔案。
    """
    try:
        text = (base_dir / template).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"範本 {template} 讀不到（檔案要存在，而且是 UTF-8 編碼）") from exc
    try:
        return render(text, context)
    except ConfigError as exc:
        raise ConfigError(f"範本 {template} 裡{exc}") from exc


def build_context(cfg: BoardConfig, state: ProjectState, *, preview_new_views: bool = False) -> dict[str, str]:
    """範本裡 {{鍵}} 可以用的值：org、repo、project_title、project_number、project_url，以及每個分頁的網址 view:<名稱>。

    分頁網址用看板上讀到的編號；同名的分頁有好幾個時用編號最小的（跟 views.py 一樣）。
    preview_new_views 只給試跑用：設定檔列的分頁在看板上還沒有時，網址先填 PENDING，檔案的預演才不會整批因為缺鍵失敗。
    真跑不能用：那時缺了分頁就是真的失敗，要讓代入報錯，不能把佔位字寫上 GitHub。
    """
    context = {
        "org": cfg.org,
        "repo": cfg.repo,
        "project_title": state.title,
        "project_number": str(state.number),
        "project_url": state.url,
    }
    for view in sorted(state.views, key=lambda item: item.number):
        context.setdefault(f"{VIEW_KEY}{view.name}", f"{state.url}/views/{view.number}")
    if preview_new_views:
        for spec in cfg.views:
            context.setdefault(f"{VIEW_KEY}{spec.name}", f"{state.url}/views/{PENDING}")
    return context


# ---------------------------------------------------------------- 確保：說明檔（範本與原樣上傳的檔案）


def _base64(data: bytes) -> str:
    """檔案內容送給 GitHub：位元組的 base64（沒有換行）。"""
    return base64.b64encode(data).decode("ascii")


def _encode(text: str) -> str:
    """文字檔送給 GitHub：UTF-8 位元組的 base64。"""
    return _base64(text.encode("utf-8"))


def _blob_sha(data: bytes) -> str:
    """git 替檔案內容算的指紋（blob SHA-1）：sha1(b"blob " + 位元組數 + b"\\0" + 內容)。

    GitHub 列資料夾時，每個檔案都附這個 sha；內容一個位元組不差，它就一樣，所以不用下載檔案就能比。
    """
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def _decode(data: object) -> tuple[str, str]:
    """GitHub 回的檔案：(sha, 內容文字)。不是一般的文字檔（資料夾、太大、不是 UTF-8）丟 ValueError。

    GitHub 的 base64 每隔幾十個字就夾一個換行，b64decode 會自己略過。
    """
    if not isinstance(data, dict) or data.get("encoding") != "base64" or not data.get("sha"):
        raise ValueError("不是 base64 編碼的檔案")
    return data["sha"], base64.b64decode(data.get("content") or "").decode("utf-8")


def _is_missing(exc: GhError) -> bool:
    """GitHub 的回答是不是「沒有這個檔案」：一般的 Not Found，或空的 repo 的 This repository is empty。"""
    message = str(exc)
    return NOT_FOUND in message or EMPTY_REPO in message


class _Author:
    """寫檔案時掛名的作者：目前登入帳號的 GitHub noreply 位址（<id>+<login>@users.noreply.github.com）。

    不指定作者時，GitHub 可能把帳號的個人信箱記進 commit，組織成員都看得到。第一次要寫檔案時才讀 /user，只讀一次
    （全部檔案都不用寫就不讀）。讀不到就在報告記成沒做成，之後也不再試，這一輪一個檔案都不寫；讀檔與比對照常做。
    """

    def __init__(self, gh: Gh, report: Report) -> None:
        self._gh = gh
        self._report = report
        self._tried = False
        self._who: dict[str, str] | None = None

    def get(self) -> dict[str, str] | None:
        """要掛的作者（name、email）；讀不到帳號時回 None。"""
        if not self._tried:
            self._tried = True
            try:
                self._who = self._read()
            except GhError as exc:
                self._report.add(
                    "failed",
                    f"讀不到目前登入的 GitHub 帳號，所以沒有寫入檔案（作者要用帳號的 noreply 信箱，"
                    f"才不會讓個人信箱出現在 commit 紀錄裡）：{exc}",
                )
        return self._who

    def _read(self) -> dict[str, str]:
        user = self._gh.rest("GET", "/user")
        login = user.get("login") if isinstance(user, dict) else None
        number = user.get("id") if isinstance(user, dict) else None
        if not isinstance(login, str) or not login or isinstance(number, bool) or not isinstance(number, int):
            raise GhError("GitHub 回的帳號資料裡找不到 login 或 id")
        return {"name": login, "email": f"{number}+{login}@users.noreply.github.com"}


def _put_file(
    gh: Gh, report: Report, dry: bool, author: _Author, kind: str, url: str, body: dict, what: str
) -> None:
    """寫一個檔案（新增或更新）：author 與 committer 都掛目前登入帳號的 noreply 位址；讀不到帳號就不寫。"""
    who = author.get()
    if who is None:  # 原因已經記在報告裡
        return
    _write(gh, report, dry, kind, "PUT", url, {**body, "author": dict(who), "committer": dict(who)}, what)


def _sync_file(
    gh: Gh,
    org: str,
    repo: str,
    path: str,
    text: str,
    author: _Author,
    report: Report,
    dry: bool,
    update_existing: bool,
) -> bool:
    """讓 repo 裡的檔案內容跟 text 一樣（預設分支）；回傳它是不是本來就一樣。

    沒有就新增。內容不同時預設不動它（可能是大家手改的），只在報告記一行提醒；update_existing 才帶舊檔的 sha 蓋成
    text。比內容時忽略換行字元與結尾空白的差別（見 same_text），寫上去的仍是原樣的 text。
    讀不到的原因不是「沒有」時不動它，記成沒做成。
    """
    target = f"{repo}/{path}"
    url = f"/repos/{org}/{repo}/contents/{quote(path, safe='/')}"
    try:
        old = gh.rest("GET", url)
    except GhError as exc:
        if not _is_missing(exc):
            report.add("failed", f"檔案 {target} 讀不到，沒有更動它：{exc}")
            return False
        body = {"message": f"看板建置：新增 {path}", "content": _encode(text)}
        _put_file(gh, report, dry, author, "created", url, body, f"建立檔案 {target}")
        return False
    try:
        sha, current = _decode(old)
    except ValueError:
        report.add("failed", f"檔案 {target} 在 GitHub 上讀不懂（是資料夾、太大，或不是 UTF-8 文字檔），沒有更動它")
        return False
    if same_text(current, text):
        return True
    if not update_existing:
        report.add("manual", f"GitHub 上的 {target} 跟範本不同，沒有覆蓋；要用範本蓋過去，請加 --update-files 再跑一次")
        return False
    body = {"message": f"看板建置：更新 {path}", "content": _encode(text), "sha": sha}
    _put_file(gh, report, dry, author, "changed", url, body, f"更新檔案 {target}")
    return False


def _sync_raw_file(
    gh: Gh,
    org: str,
    repo: str,
    path: str,
    data: bytes,
    author: _Author,
    report: Report,
    dry: bool,
    update_existing: bool,
) -> bool:
    """讓 repo 裡的檔案內容跟 data（位元組）一模一樣（預設分支）；回傳它是不是本來就一樣。

    不下載檔案：列出它所在的資料夾（在 repo 最上層就列最上層），找路徑對得上的那一筆，用清單上的 sha 跟本機算的
    blob SHA 比。資料夾或 repo 還沒有東西（GitHub 說沒有）就是檔案還沒有，新增。內容不同時預設不動它（可能是有人
    換過），只在報告記一行提醒；update_existing 才帶清單上的舊 sha 蓋成 data。
    列不出來（原因不是「沒有」）、所在的位置不是資料夾、同名的東西不是一般的檔案（例：資料夾）時不動它，記成沒做成。
    GitHub 的資料夾清單最多 1,000 筆；放這種檔案的資料夾（例：docs/）不會那麼大。
    """
    target = f"{repo}/{path}"
    parent = path.rpartition("/")[0]
    base = f"/repos/{org}/{repo}/contents"
    try:
        listing = gh.rest("GET", f"{base}/{quote(parent, safe='/')}" if parent else base)
    except GhError as exc:
        if not _is_missing(exc):
            report.add("failed", f"檔案 {target} 讀不到，沒有更動它：{exc}")
            return False
        listing = []  # 資料夾（或空的 repo）還沒有東西：這個檔案就是還沒有
    if not isinstance(listing, list):
        report.add("failed", f"檔案 {target} 要放的位置在 GitHub 上不是資料夾，沒有更動它")
        return False
    entry = next((item for item in listing if isinstance(item, dict) and item.get("path") == path), None)
    url = f"{base}/{quote(path, safe='/')}"
    if entry is None:
        body = {"message": f"看板建置：新增 {path}", "content": _base64(data)}
        _put_file(gh, report, dry, author, "created", url, body, f"建立檔案 {target}")
        return False
    if entry.get("type") != "file" or not entry.get("sha"):
        report.add("failed", f"GitHub 上的 {target} 不是一般的檔案（例：資料夾），沒有更動它")
        return False
    if entry["sha"] == _blob_sha(data):
        return True
    if not update_existing:
        report.add("manual", f"GitHub 上的 {target} 跟來源檔不同，沒有覆蓋；要用來源檔蓋過去，請加 --update-files 再跑一次")
        return False
    body = {"message": f"看板建置：更新 {path}", "content": _base64(data), "sha": entry["sha"]}
    _put_file(gh, report, dry, author, "changed", url, body, f"更新檔案 {target}")
    return False


def ensure_files(
    gh: Gh,
    cfg: BoardConfig,
    context: dict[str, str],
    base_dir: Path,
    report: Report,
    dry: bool,
    update_existing: bool = False,
) -> None:
    """設定檔的每個檔案寫進 repo：沒有就建、相同就留著。

    範本（template）：讀進來、代入 context，跟 repo 裡的文字比。原樣上傳的檔案（source）：讀成位元組，不解碼、不改
    換行字元，用 sha 跟 repo 裡的比（見 _sync_raw_file）。兩種路徑都相對於 base_dir。
    內容不同的預設不動（可能是大家手改過的），報告裡提醒怎麼蓋；update_existing 才更新。
    範本讀不到、有找不到值的鍵、或來源檔讀不到時，那個檔案不寫，記成沒做成（指出哪個檔），其他檔案照做。
    寫入的作者一律是目前登入帳號的 noreply 位址（見 _Author），文字檔與原樣上傳的檔案共用同一個。
    """
    author = _Author(gh, report)
    up_to_date = []
    for spec in cfg.files:
        target = f"{spec.repo}/{spec.path}"
        if spec.source:
            try:
                data = (base_dir / spec.source).read_bytes()
            except OSError:
                report.add("failed", f"檔案 {target} 沒有寫上 GitHub：來源檔 {spec.source} 讀不到")
                continue
            current = _sync_raw_file(gh, cfg.org, spec.repo, spec.path, data, author, report, dry, update_existing)
        else:
            try:
                text = render_template(base_dir, spec.template, context)
            except ConfigError as exc:
                report.add("failed", f"檔案 {target} 沒有寫上 GitHub：{exc}")
                continue
            current = _sync_file(gh, cfg.org, spec.repo, spec.path, text, author, report, dry, update_existing)
        if current:
            up_to_date.append(target)
    if up_to_date:
        report.add("kept", f"檔案本來就是最新的：{'、'.join(up_to_date)}")
