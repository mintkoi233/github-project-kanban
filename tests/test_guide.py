"""說明書（給人看的圖文使用說明）跟看板設定對得上的檢查。

用真的 board-config.json、真的範本與真的說明書 HTML：看板的分頁、給 AI 的那一句、skill 的裝法、欄位表、網址改了，說明書沒跟著改，
這裡就會紅。說明書的 PDF 是從同名的 HTML 轉出來的，所以檢查的是那份 HTML。
"""
import html
import re
from pathlib import Path, PurePosixPath

import pytest

from kanban.config import load_config
from kanban.repo import render

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "board-config.json"
CFG = load_config(CONFIG)
ORG, MAIN = CFG.org, CFG.repo

# 說明書裡的 GitHub 網址：只收 ASCII 的網址字元，句尾的全形標點不會被算進網址
GITHUB_URL = re.compile(r"https://github\.com[A-Za-z0-9\-._~:/?#@!$&*+,;=%]*")
OF_THE_ORG = re.compile(rf"^https://github\.com/(orgs/)?{re.escape(ORG)}(/|$)")
SIGNUP = "https://github.com/signup"  # 唯一可以連到組織以外的網址：教還沒有 GitHub 帳號的人去註冊


def guide_entries():
    """設定檔裡每一份要上傳的 PDF 說明書（files 裡 source 是 .pdf 的項目）；一份都沒有就跳過這個檢查。"""
    entries = [spec for spec in CFG.files if spec.source.lower().endswith(".pdf")]
    if not entries:
        pytest.skip("設定檔的 files 裡沒有 PDF 說明書（source 是 .pdf 的項目），沒有說明書可以檢查")
    return entries


def html_source_of(spec):
    """PDF 是從哪份 HTML 轉出來的：跟 PDF 同一個資料夾、同一個檔名，.pdf 換成 .html（路徑照設定檔的寫法）。"""
    return str(PurePosixPath(spec.source).with_suffix(".html"))


def read_guide_html(spec):
    """(說明書的檔名, 內容)；內容已經把 &amp; 這類 HTML 寫法還原成原本的字。找不到 HTML 就算失敗。"""
    page = CONFIG.parent / html_source_of(spec)
    if not page.is_file():
        pytest.fail(f"說明書 PDF 旁邊找不到同名的 HTML：{html_source_of(spec)}；PDF 要從那份 HTML 轉出來")
    return page.name, html.unescape(page.read_text(encoding="utf-8-sig"))


def readme_ai_section():
    """tasks 的 README 範本「## 交給 AI」那一段（怎麼讓 AI 讀到手冊：裝 skill、放一句話進個人設定）：從標題下一行到下一個「## 」標題為止。"""
    template = (ROOT / "templates" / "tasks-README.md").read_text(encoding="utf-8-sig")
    section = re.search(r"^## 交給 AI[^\n]*\n(.*?)(?=^## |\Z)", template, flags=re.M | re.S)
    assert section, "範本 tasks-README.md 找不到「## 交給 AI」這一段"
    return section.group(1)


def ai_setting_sentence():
    """tasks 的 README 範本「交給 AI」那一段，緊接在提到「個人設定」那一行後面的程式碼區塊，裡面唯一的一行：放進 AI 個人設定的那一句（代入組織與 repo 之後）。
    這一段還有叫 AI 裝 skill 的那一句，它也在程式碼區塊裡，但上面那一行沒有提到個人設定，所以不會被當成這一句。"""
    block = re.search(r"^[^\n]*個人設定[^\n]*\n+```[^\n]*\n(.*?)^```", readme_ai_section(), flags=re.M | re.S)
    assert block, "範本 tasks-README.md 的「交給 AI」那一段，找不到緊接在提到「個人設定」那一行後面的程式碼區塊（放進 AI 個人設定的那一句）"
    lines = [line for line in block.group(1).splitlines() if line.strip()]
    assert len(lines) == 1, f"範本 tasks-README.md 的「交給 AI」那一段，放進個人設定的程式碼區塊要剛好一行，現在有 {len(lines)} 行"
    return render(lines[0], {"org": ORG, "repo": MAIN})


def ai_install_sentence():
    """tasks 的 README 範本「交給 AI」那一段，緊接在提到「方法一」那一行後面的程式碼區塊，裡面唯一的一行：請 AI 把 skill 裝起來的那一句（代入組織與 repo 之後）。"""
    block = re.search(r"^[^\n]*方法一[^\n]*\n+```[^\n]*\n(.*?)^```", readme_ai_section(), flags=re.M | re.S)
    assert block, "範本 tasks-README.md 的「交給 AI」那一段，找不到緊接在提到「方法一」那一行後面的程式碼區塊（請 AI 裝 skill 的那一句）"
    lines = [line for line in block.group(1).splitlines() if line.strip()]
    assert len(lines) == 1, f"範本 tasks-README.md 的「交給 AI」那一段，請 AI 裝 skill 的程式碼區塊要剛好一行，現在有 {len(lines)} 行"
    return render(lines[0], {"org": ORG, "repo": MAIN})


def plain_cell(cell):
    """表格的一格：裡面的標籤（<span class="nw"> 之類）去掉，只留字。"""
    return re.sub(r"<[^>]+>", "", cell).strip()


def readme_field_table():
    """tasks 的 README 範本「## 欄位」那一張表：{欄位名稱: 必填欄的值}，表頭與分隔線不算。"""
    template = (ROOT / "templates" / "tasks-README.md").read_text(encoding="utf-8-sig")
    section = re.search(r"^## 欄位[^\n]*\n(.*?)(?=^## |\Z)", template, flags=re.M | re.S)
    assert section, "範本 tasks-README.md 找不到「## 欄位」這一段"
    table = {}
    for line in [line for line in section.group(1).splitlines() if line.startswith("|")][2:]:  # 前兩行是表頭與分隔線
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 3, f"範本 tasks-README.md 的欄位表，這一列不是「欄位｜填什麼｜必填」三格：{line}"
        table[cells[0]] = cells[2]
    assert table, "範本 tasks-README.md 的「## 欄位」這一段沒有表格"
    return table


def readme_add_section():
    """tasks 的 README 範本「## 新增工作項目」那一段（新增工作項目的步驟）：從標題下一行到下一個「## 」標題為止。"""
    template = (ROOT / "templates" / "tasks-README.md").read_text(encoding="utf-8-sig")
    section = re.search(r"^## 新增工作項目[^\n]*\n(.*?)(?=^## |\Z)", template, flags=re.M | re.S)
    assert section, "範本 tasks-README.md 找不到「## 新增工作項目」這一段"
    return section.group(1)


def guide_field_table(text):
    """說明書的欄位表：{欄位名稱: 必填欄的值}。欄位表每一列的最後一格是 <td data-label="必填">，別的表沒有這種格子。"""
    table = {}
    for row in re.findall(r"<tr>(.*?)</tr>", text, flags=re.S):
        required = re.search(r'<td data-label="必填">(.*?)</td>', row, flags=re.S)
        if required:
            key = re.search(r'<td class="c-key">(.*?)</td>', row, flags=re.S)
            assert key, f"說明書的欄位表有一列找不到名稱那一格（class 是 c-key）：{row.strip()}"
            table[plain_cell(key.group(1))] = plain_cell(required.group(1))
    return table


def test_each_guide_pdf_has_the_same_named_html_beside_it():
    for spec in guide_entries():
        read_guide_html(spec)


def test_the_guide_mentions_every_view_of_the_board():
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        missing = [view.name for view in CFG.views if view.name not in text]
        assert not missing, (
            f"說明書 {name} 沒有提到分頁" + "".join(f"「{view}」" for view in missing) + "：看板的分頁改了，說明書也要跟著改，再重轉 PDF"
        )


def test_the_guide_links_to_the_ai_manual():
    url = f"https://github.com/{ORG}/{MAIN}/blob/main/AGENTS.md"
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        assert url in text, f"說明書 {name} 沒有連到給 AI 的操作手冊：{url}"


def test_the_guide_has_the_sentence_for_the_ai_settings_word_for_word():
    sentence = ai_setting_sentence()
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        assert sentence in text, f"說明書 {name} 裡找不到要放進 AI 個人設定的那一句（要跟 tasks 的 README 範本一字不差）：{sentence}"


def test_the_guide_has_the_install_sentence_word_for_word():
    sentence = ai_install_sentence()
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        assert sentence in text, f"說明書 {name} 裡找不到請 AI 裝 skill 的那一句（要跟 tasks 的 README 範本一字不差）：{sentence}"


def test_the_guide_field_table_matches_the_tasks_readme():
    """tasks 說明的欄位表跟說明書的欄位表，列的名稱與必填要一樣。
    必填的值比到第一個全形「（」為止：說明書可以在後面補一句（例：「是（例行填這一期的）」），tasks 的說明只寫「是」。"""
    readme = readme_field_table()
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        guide = guide_field_table(text)
        assert guide, f"說明書 {name} 找不到欄位表（欄位表每一列的最後一格是 data-label 為「必填」的格子）：說明書的寫法改了，這個檢查要跟著改"
        problems = []
        missing = [row for row in readme if row not in guide]
        extra = [row for row in guide if row not in readme]
        if missing:
            problems.append("說明書少了 tasks 的說明有的列：" + "、".join(missing))
        if extra:
            problems.append("說明書多了 tasks 的說明沒有的列：" + "、".join(extra))
        for row in readme:
            if row in guide and readme[row].split("（")[0] != guide[row].split("（")[0]:
                problems.append(f"「{row}」的必填，tasks 的說明寫「{readme[row]}」、說明書寫「{guide[row]}」")
        assert not problems, f"說明書 {name} 的欄位表跟 tasks 的說明對不上：" + "；".join(problems) + "。tasks 的說明跟說明書要一起改，再重轉 PDF"


def test_the_add_steps_say_how_to_fill_the_quarter_and_attach_sub_tasks():
    """tasks 說明的新增步驟跟說明書，都要講到例行工作不用填開始日、季度在哪裡填、已經開好的子任務怎麼掛上層。"""
    needed = ("例行工作不用填開始日", "Show more project fields", "Add existing issue")
    documents = [("範本 tasks-README.md 的「新增工作項目」沒有提到", readme_add_section())]
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        documents.append((f"說明書 {name} 沒有提到", text))
    problems = []
    for label, text in documents:
        lacking = [phrase for phrase in needed if phrase not in text]
        if lacking:
            problems.append(label + "".join(f"「{phrase}」" for phrase in lacking))
    assert not problems, "；".join(problems) + "。tasks 的說明跟說明書的新增步驟要一起改，再重轉 PDF"


def test_the_install_steps_say_where_the_skill_goes():
    """tasks 說明「交給 AI」那一段跟說明書，都要講到 skill 放在 tasks 的哪裡，以及 Claude Code 與 Codex 各要裝到哪個位置。
    tasks 的位置看只有它才有的兩個寫法：方法一叫 AI 讀的 gh api 路徑、方法二的下載連結（家目錄的路徑也含 skills/kanban-progress/SKILL.md，不能當證明）。"""
    needed = (
        "contents/skills/kanban-progress/SKILL.md",  # 方法一：叫 AI 讀 skill 的 gh api 路徑
        "blob/main/skills/kanban-progress/SKILL.md",  # 方法二：下載連結
        "~/.claude/skills/kanban-progress/SKILL.md",  # Claude Code 裝到哪裡
        "~/.codex/skills/kanban-progress/SKILL.md",  # Codex 裝到哪裡
    )
    documents = [("範本 tasks-README.md 的「交給 AI」沒有提到", readme_ai_section())]
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        documents.append((f"說明書 {name} 沒有提到", text))
    problems = []
    for label, text in documents:
        lacking = [phrase for phrase in needed if phrase not in text]
        if lacking:
            problems.append(label + "".join(f"「{phrase}」" for phrase in lacking))
    assert not problems, "；".join(problems) + "。skill 的位置或裝法改了，tasks 的說明跟說明書要一起改，再重轉 PDF"


def test_every_github_link_in_the_guide_belongs_to_the_org():
    for spec in guide_entries():
        name, text = read_guide_html(spec)
        strays = [url for url in GITHUB_URL.findall(text) if not OF_THE_ORG.match(url) and url != SIGNUP]
        assert not strays, f"說明書 {name} 有不是 {ORG} 組織的 GitHub 網址：{'、'.join(dict.fromkeys(strays))}"
