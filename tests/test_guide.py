"""說明書（給人看的圖文使用說明）跟看板設定對得上的檢查。

用真的 board-config.json、真的範本與真的說明書 HTML：看板的分頁、給 AI 的那一句、skill 的裝法、欄位表、網址改了，說明書沒跟著改，
這裡就會紅。說明書的 PDF 是從同名的 HTML 轉出來的，所以檢查的是那份 HTML。
另外兩類：負責人、開始日、截止日、季度的必填，在給 AI 的手冊、tasks 說明、說明書三處一字不差（有規格文件 PRD.md 時，連它的第 2.4 節也比）；
給 AI 的手冊裡幾條跨人協作的安全規則（交付確認的預查、做完了先預查、提出的人先確認已交付、件數與里程碑清單不截斷、里程碑日期用中午）被改掉就紅。
狀態（設定檔列的每一個）在手冊、tasks 說明、說明書裡的清單要一樣；等待留言的固定開頭、交付後改成待確認，也在手冊的每一處說得一致；
同事直接要把狀態改成待確認或等待中時，手冊改狀態的三個入口（第 10 節開頭、第 4 節第 3 步、常用說法「更新 #123 的進度」）也要指到「交付確認」「等別人」。
開工摘要的四段（我負責的、在等我的、別人 @ 我、沒有負責人）：「在等我的」怎麼判斷、@ 整組也查得到、待確認的單不列在「我負責的」、起算日往前推 6 天、
「別人 @ 我」搜到的單逐張核對 @ 的作者與時間，被改掉就紅；
手冊裡每個 JSON 查詢都要是合法的 JSON、GraphQL 的括號成對；例行工作做完開下一期（照這一期起草、問同事、同意才開），常用說法與兩個改成已完成的地方都要指到。
改狀態的規則清單（第 10 節開頭）也要說清楚：等待中只有在等同事或某一組才走「等別人」，在等組織外的人或資料時直接改、不 @ 人；
其他小節指到改狀態的指令時寫「第 10 節的 `set-status.json`」，不寫「第 10 節開頭」；更新進度順帶改成待確認或等待中時，近況只寫一次；
狀態表「等待中」那一列（手冊、tasks 說明、說明書）都說在等同事或某一組時要留言 @ 對方。
"""
import html
import json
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


MANUAL = ROOT / "templates" / "tasks-AGENTS.md"  # 給 AI 的操作手冊的範本
README = ROOT / "templates" / "tasks-README.md"  # tasks 的說明（README）的範本
MANUAL_FIELD_HEADER = "| 欄位 | 存在哪裡 | 怎麼寫 | 格式與選項 | 必填 |"  # 給 AI 的手冊「### 欄位」那張表的表頭
PRD = ROOT.parent / "01-需求與規格" / "PRD.md"  # 選用的規格文件：有這份文件才一起比對；01-需求與規格/ 不在就跳過這一份
PRD_FIELD_HEADER = "| 欄位 | 存放（GitHub 原名） | 型別 | 選項或格式 | 必填 |"  # 規格第 2.4 節欄位表的表頭
OWNER_REQUIRED = "是（開給別人的單沒指定人時先空著，由小組長指派）"  # 負責人的必填：手冊、tasks 說明、說明書一字不差
DATE_REQUIRED = {  # 開始日、截止日、季度的必填：開給別人的單，提出的人沒說的日期先空著；三處一字不差
    "開始日": "專案、任務、子任務（開給別人的單，提出的人沒說就先空著，由負責人補上）",
    "截止日": "是（例行工作填這一期的；開給別人的單，提出的人沒說就先空著，由負責人補上）",
    "季度": "是（跟著截止日；沒有截止日就先空著）",
}


def five_column_required(path, header, label):
    """一份 Markdown 文件裡、表頭是 header 的那一張五格欄位表：{欄位名稱: 必填欄（第 5 格）的值}，表頭與分隔線不算。
    用表頭那一行找表，不靠它在第幾行：章節增減、表格搬位置都不影響。label 是失敗訊息裡這份文件的名字。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    headers = [number for number, line in enumerate(lines) if line.strip() == header]
    assert len(headers) == 1, f"{label}要剛好有一張表頭是「{header}」的欄位表，現在有 {len(headers)} 張：寫法改了，這個檢查要跟著改"
    table = {}
    for line in lines[headers[0] + 2 :]:  # 表頭下一行是分隔線
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 5, f"{label}的欄位表，這一列不是五格：{line}"
        table[cells[0]] = cells[4]
    assert table, f"{label}的欄位表沒有任何一列"
    return table


def manual_field_table():
    """給 AI 的手冊範本「### 欄位」那一張表：{欄位名稱: 必填欄（第 5 格）的值}。"""
    return five_column_required(MANUAL, MANUAL_FIELD_HEADER, "範本 tasks-AGENTS.md ")


def prd_file():
    """規格文件 PRD.md 的路徑。沒有這份文件（01-需求與規格/ 這個資料夾不在）時回 None，比的人跳過這一份；
    資料夾在、PRD.md 卻不見了就算失敗，免得規格換了位置，這一份就悄悄沒人比。"""
    if not PRD.parent.is_dir():
        return None
    assert PRD.is_file(), f"找不到規格 {PRD.parent.name}/{PRD.name}：規格換了位置或檔名，這個檢查的路徑要跟著改"
    return PRD


def prd_field_table():
    """規格（PRD）第 2.4 節的欄位表：{欄位名稱: 必填欄（第 5 格）的值}；沒有規格文件時回 None。"""
    prd = prd_file()
    if prd is None:
        return None
    return five_column_required(prd, PRD_FIELD_HEADER, "規格 PRD.md ")


def required_everywhere(row):
    """一個欄位的必填在每一份文件裡寫成什麼：[(文件, 值)]，找不到那一列時值是 None。
    比的是給 AI 的手冊、tasks 說明、說明書（設定檔有 PDF 說明書才比；不用 guide_entries()，它沒有說明書時會把整個測試跳過，
    手冊那份就沒人比了）與規格第 2.4 節（有這份文件時才比，沒有就跳過）。"""
    found = [
        ("給 AI 的手冊（tasks-AGENTS.md）", manual_field_table().get(row)),
        ("tasks 說明（tasks-README.md）", readme_field_table().get(row)),
    ]
    for spec in [spec for spec in CFG.files if spec.source.lower().endswith(".pdf")]:
        name, text = read_guide_html(spec)
        found.append((f"說明書（{name}）", guide_field_table(text).get(row)))
    prd = prd_field_table()
    if prd is not None:
        found.append(("規格 PRD 第 2.4 節", prd.get(row)))
    return found


def manual_subsection(title):
    """給 AI 的手冊裡「### title」那一小節：從標題下一行到下一個「## 」或「### 」標題為止。"""
    found = re.search(rf"^### {re.escape(title)}[^\n]*\n(.*?)(?=^##|\Z)", MANUAL.read_text(encoding="utf-8-sig"), flags=re.M | re.S)
    assert found, f"範本 tasks-AGENTS.md 找不到「### {title}」這一小節：手冊的寫法改了，這個檢查要跟著改"
    return found.group(1)


def manual_section(number):
    """給 AI 的手冊裡「## number. ……」那一節（含底下的小節）：從標題下一行到下一個「## 」標題為止。"""
    found = re.search(rf"^## {number}\. [^\n]*\n(.*?)(?=^## |\Z)", MANUAL.read_text(encoding="utf-8-sig"), flags=re.M | re.S)
    assert found, f"範本 tasks-AGENTS.md 找不到「## {number}. 」這一節：手冊的寫法改了，這個檢查要跟著改"
    return found.group(1)


def bold_lead_block(text, lead):
    """一段文字裡、以「**lead**」開頭的那一段：從那一行到下一個同樣頂格、以「**」開頭的段落為止（中間的清單、程式碼都算在裡面）。"""
    found = re.search(rf"^\*\*{re.escape(lead)}\*\*(.*?)(?=^\*\*|\Z)", text, flags=re.M | re.S)
    assert found, f"範本 tasks-AGENTS.md 找不到以「**{lead}**」開頭的那一段：手冊的寫法改了，這個檢查要跟著改"
    return found.group(1)


def manual_command_lines(fragment):
    """給 AI 的手冊裡，含有 fragment 的每一行指令（去掉前後空白）；一行都沒有就算失敗。"""
    lines = [line.strip() for line in MANUAL.read_text(encoding="utf-8-sig").splitlines() if fragment in line]
    assert lines, f"範本 tasks-AGENTS.md 找不到含「{fragment}」的指令：手冊的寫法改了，這個檢查要跟著改"
    return lines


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


SEPARATOR_ROW = re.compile(r"^\|(\s*:?-+:?\s*\|)+\s*$")  # Markdown 表格表頭下面那一行：|---|---|


def markdown_cells(line):
    """Markdown 表格的一列：去掉前後空白的每一格。"""
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def markdown_status_names(path, label):
    """一份 Markdown 文件裡、表頭第一格是「狀態」的那一張表：第一欄的狀態名，由上往下。
    用表頭找表（表頭下一行是 |---|），不靠它在第幾行，也不會把欄位表裡「狀態」那一列當成表頭；找不到或不只一張都算失敗。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    headers = [
        number
        for number, line in enumerate(lines[:-1])
        if line.startswith("|") and markdown_cells(line)[0] == "狀態" and SEPARATOR_ROW.match(lines[number + 1])
    ]
    assert len(headers) == 1, f"{label}要剛好有一張表頭第一格是「狀態」的狀態表，現在有 {len(headers)} 張：寫法改了，這個檢查要跟著改"
    names = []
    for line in lines[headers[0] + 2 :]:  # 表頭下一行是分隔線
        if not line.startswith("|"):
            break
        names.append(markdown_cells(line)[0])
    return names


def guide_status_names(text):
    """說明書 5.3 的狀態表：表頭第一格是「狀態」的那一張表，每一列第一格（class 是 c-key）的狀態名，由上往下。"""
    tables = []
    for table in re.findall(r"<table\b.*?</table>", text, flags=re.S):
        first_head = re.search(r"<th>(.*?)</th>", table, flags=re.S)
        if first_head and plain_cell(first_head.group(1)) == "狀態":
            tables.append(table)
    assert len(tables) == 1, f"說明書要剛好有一張表頭第一格是「狀態」的狀態表，現在有 {len(tables)} 張：說明書的寫法改了，這個檢查要跟著改"
    return [plain_cell(cell) for cell in re.findall(r'<td class="c-key">(.*?)</td>', tables[0], flags=re.S)]


def guide_pdf_specs():
    """設定檔裡每一份 PDF 說明書（files 裡 source 是 .pdf 的項目）。不用 guide_entries()：它沒有說明書時會把整個測試跳過，手冊與 tasks 說明就沒人比了。"""
    return [spec for spec in CFG.files if spec.source.lower().endswith(".pdf")]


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


def test_every_document_lists_the_same_statuses_as_the_config():
    """狀態表（每個狀態一列）在給 AI 的手冊第 3 節、tasks 說明、說明書 5.3 與規格第 2.4 節（有這份文件時才比，沒有就跳過）裡，狀態名與順序都要跟設定檔一樣。
    看板的欄照設定檔排；文件少了某個狀態、或順序不同，同事照說明改狀態時，會找不到看板上有的那一欄。"""
    expected = [status.name for status in CFG.statuses]
    found = [
        ("給 AI 的手冊（tasks-AGENTS.md）第 3 節的狀態表", markdown_status_names(MANUAL, "範本 tasks-AGENTS.md ")),
        ("tasks 說明（tasks-README.md）的狀態表", markdown_status_names(README, "範本 tasks-README.md ")),
    ]
    for spec in guide_pdf_specs():
        name, text = read_guide_html(spec)
        found.append((f"說明書（{name}）5.3 的狀態表", guide_status_names(text)))
    prd = prd_file()
    if prd is not None:
        found.append(("規格 PRD 第 2.4 節的狀態表", markdown_status_names(prd, "規格 PRD.md ")))
    problems = [f"{where}寫「{'／'.join(names)}」" for where, names in found if names != expected]
    assert not problems, f"狀態表要跟設定檔一樣（{'／'.join(expected)}）：" + "；".join(problems) + "。手冊、tasks 說明、說明書的狀態表要一起改，說明書再重轉 PDF"


def test_every_status_list_outside_the_status_tables_matches_the_config():
    """欄位表「狀態」那一列、手冊第 6 節說的選項個數，也要跟設定檔一樣：欄位表列出每個狀態（tasks 說明、說明書），手冊寫個數（第 3 節的七種、七個選項）。
    只有狀態表改了、這幾處沒改，同事會在欄位表看到少一個的清單。"""
    names = "／".join(status.name for status in CFG.statuses)
    count = "零一二三四五六七八九十"[len(CFG.statuses)]
    problems = []

    def row_starting_with(lines, start, where):
        rows = [line for line in lines if line.startswith(start)]
        assert len(rows) == 1, f"{where}要剛好有一列以「{start}」開頭，現在有 {len(rows)} 列：寫法改了，這個檢查要跟著改"
        return rows[0]

    manual_lines = MANUAL.read_text(encoding="utf-8-sig").splitlines()
    row = row_starting_with(manual_lines, "| 狀態 | 看板欄位（Status）", "範本 tasks-AGENTS.md 的欄位表")
    if f"第 3 節的{count}種" not in row:
        problems.append(f"給 AI 的手冊欄位表的狀態那一列要寫「第 3 節的{count}種」：{row}")
    row = row_starting_with(manual_lines, "| `organization.projectV2.status`", "範本 tasks-AGENTS.md 第 6 節的表")
    if f"{count}個選項" not in row:
        problems.append(f"給 AI 的手冊第 6 節的狀態那一列要寫「{count}個選項」：{row}")
    fields = re.search(r"^## 欄位[^\n]*\n(.*?)(?=^## |\Z)", README.read_text(encoding="utf-8-sig"), flags=re.M | re.S)  # 「## 狀態」那一節的表頭也以「| 狀態 |」開頭，所以只看「## 欄位」那一節
    assert fields, "範本 tasks-README.md 找不到「## 欄位」這一段"
    row = row_starting_with(fields.group(1).splitlines(), "| 狀態 |", "範本 tasks-README.md 的欄位表")
    if names not in row:
        problems.append(f"tasks 說明的欄位表狀態那一列要列出「{names}」：{row}")
    for spec in guide_pdf_specs():
        name, text = read_guide_html(spec)
        row = row_starting_with(re.findall(r"<tr>.*?</tr>", text, flags=re.S), '<tr><td class="c-key">狀態</td>', f"說明書 {name} 的欄位表")
        if names not in plain_cell(row):
            problems.append(f"說明書 {name} 的欄位表狀態那一列要列出「{names}」：{plain_cell(row)}")
    prd = prd_file()
    if prd is not None:
        row = row_starting_with(prd.read_text(encoding="utf-8-sig").splitlines(), "| 狀態 | Project field", "規格 PRD 第 2.4 節的欄位表")
        if names not in row:
            problems.append(f"規格的欄位表狀態那一列要列出「{names}」：{row}")
    assert not problems, "；".join(problems) + "。狀態改了，這幾處要一起改"


def required_problems(row, expected):
    """required_everywhere(row) 裡跟 expected 不一樣的每一份，寫成一句給人看的說明。"""
    return [
        f"{where}找不到「{row}」那一列" if value is None else f"{where}寫「{value}」"
        for where, value in required_everywhere(row)
        if value != expected
    ]


def test_ai_manual_owner_required_matches_readme():
    """負責人的必填：給 AI 的手冊、tasks 說明、說明書一字不差，而且就是規定的那一句（開給別人的單沒指定人時先空著）。
    手冊的欄位表有 5 格、tasks 說明只有 3 格，現有的欄位表檢查只比 tasks 說明與說明書、又只比到第一個「（」為止，
    手冊那一份沒有人比，括號裡那句話也可能悄悄被改成別的說法。"""
    problems = required_problems("負責人", OWNER_REQUIRED)
    assert not problems, f"負責人的必填要寫成「{OWNER_REQUIRED}」：" + "；".join(problems) + "。手冊、tasks 說明、說明書的欄位表要一起改，說明書再重轉 PDF"


@pytest.mark.parametrize("row", list(DATE_REQUIRED))
def test_date_and_quarter_required_are_word_for_word_the_same_in_every_document(row):
    """開始日、截止日、季度的必填：開給別人的單，提出的人沒說的日期先空著、由負責人補上，沒有截止日就不填季度。
    手冊照這個做、給人看的說明卻寫「是」，人會以為是 AI 漏填；三處一字不差，而且就是規定的那一句。"""
    expected = DATE_REQUIRED[row]
    problems = required_problems(row, expected)
    assert not problems, f"「{row}」的必填要寫成「{expected}」：" + "；".join(problems) + "。手冊、tasks 說明、說明書的欄位表要一起改，說明書再重轉 PDF"


def test_ai_manual_delivery_check_reads_the_colleagues_own_account_first():
    """交付確認的預查：先用 gh api user 取得同事自己的帳號，再拿這張的提出的人（author）與負責人（assignees）跟它比。
    少了同事自己的帳號，AI 分不出同事是負責人還是提出的人，別人開給同事的單會被當成自己的，直接改成已完成。"""
    section = manual_subsection("交付確認")
    commands = [line.strip() for line in section.splitlines()]
    missing = [command for command in ("gh api user --jq .login",) if command not in commands]
    if not any("--json author,assignees" in line for line in commands):
        missing.append("gh issue view <編號> … --json author,assignees")
    assert not missing, "給 AI 的手冊「交付確認」的預查少了這些指令：" + "、".join(missing) + "。要先知道同事自己的帳號，再跟提出的人與負責人比"


def test_ai_manual_waiting_comment_starts_with_the_fixed_lead():
    """等別人時的留言，開頭固定寫「**等待 MM/DD**」再 @ 對方：比照交付留言的「**交付 MM/DD**」，之後讀這張的 AI（對方的開工摘要）才認得出哪一則是在等人。
    舊寫法「開頭 @ 他的 GitHub 帳號」不能留在手冊裡：兩種寫法並存，AI 會隨機挑一種，沒照固定開頭寫的單，開工摘要就找不到。"""
    section = manual_subsection("等別人")
    assert "**等待 MM/DD**" in section, "給 AI 的手冊「等別人」沒有寫等待留言的固定開頭「**等待 MM/DD**」：開工摘要認不出這則留言是在等人"
    assert "開頭 @ 他的 GitHub 帳號" not in section, "給 AI 的手冊「等別人」還留著舊寫法「開頭 @ 他的 GitHub 帳號」：留言開頭要改成固定的「**等待 MM/DD**」"


def test_ai_manual_delivery_sets_pending_confirmation():
    """負責人做完交付之後，狀態改成待確認，不是等待中：看板上才分得出「卡住在等別人」和「做完了、等提出的人確認」兩種單。"""
    block = bold_lead_block(manual_subsection("交付確認"), "負責人做完時")
    assert "待確認" in block, "給 AI 的手冊「負責人做完時」沒有把狀態改成待確認"
    assert "狀態改成「等待中」" not in block, "給 AI 的手冊「負責人做完時」還寫著把狀態改成「等待中」：交付之後要改成「待確認」"


def manual_table_row(start):
    """給 AI 的手冊裡以 start 開頭的那一列表格（去掉前後空白）；要剛好一列，找不到或不只一列都算失敗。"""
    rows = [line.strip() for line in MANUAL.read_text(encoding="utf-8-sig").splitlines() if line.startswith(start)]
    assert len(rows) == 1, f"範本 tasks-AGENTS.md 要剛好有一列以「{start}」開頭的表格，現在有 {len(rows)} 列：手冊的寫法改了，這個檢查要跟著改"
    return rows[0]


def markdown_table_row(path, start, label):
    """一份 Markdown 文件裡以 start 開頭的那一列表格（去掉前後空白）；要剛好一列，找不到或不只一列都算失敗。label 是失敗訊息裡這份文件的名字。"""
    rows = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.startswith(start)]
    assert len(rows) == 1, f"{label}要剛好有一列以「{start}」開頭的表格，現在有 {len(rows)} 列：寫法改了，這個檢查要跟著改"
    return rows[0]


def test_ai_manual_delivery_rows_outside_the_check_also_say_pending_confirmation():
    """「做完了」之後的狀態，手冊在常用說法與第 13 節又各說了一次：這幾處也要寫待確認，不能還留著「狀態改成等待中」。
    只改了「交付確認」那一節，AI 讀到常用說法那一列就照舊把交付的單改成等待中。"""
    for start in ("| 「#123 做完了」", "| 別人開給我的工作做完了"):
        row = manual_table_row(start)
        assert "待確認" in row, f"給 AI 的手冊這一列沒有把交付後的狀態寫成待確認：{row}"
        assert "改成等待中" not in row, f"給 AI 的手冊這一列還寫著把交付的單改成等待中：{row}"
    row = manual_table_row("| 「#123 沒問題」")
    assert "待確認" in row, f"給 AI 的手冊「#123 沒問題」那一列沒有寫「這張在等他確認」是待確認的單：{row}"


def test_ai_manual_direct_status_changes_go_through_delivery_or_waiting():
    """同事不說「做完了」「在等某某」，直接要把狀態改成待確認或等待中（說「把 #123 改成待確認」，或在「更新 #123 的進度」裡帶到）時，
    手冊改狀態的三個入口都要把待確認指到「交付確認」（先預查，留交付留言 @ 提出的人）、把等待中指到「等別人」（留「等待 MM/DD」留言 @ 對方）：
    第 10 節開頭（改狀態的指令前面）、第 4 節第 3 步（每次更新的狀態那一步）、常用說法「更新 #123 的進度」那一列。
    只替已完成、已取消設了關卡，照字面做的 AI 會直接改狀態、只留一則進度留言：提出的人收不到 @，他的「在等我的」也認不出這張。"""
    steps = [line for line in manual_section(4).splitlines() if line.startswith("3. ")]
    assert len(steps) == 1, f"範本 tasks-AGENTS.md 第 4 節要剛好有一行以「3. 」開頭的步驟，現在有 {len(steps)} 行：手冊的寫法改了，這個檢查要跟著改"
    entrances = [
        ("第 10 節開頭（改狀態的指令前面）", manual_section(10).split("```", 1)[0]),
        ("第 4 節第 3 步", steps[0]),
        ("常用說法「更新 #123 的進度」那一列", manual_table_row("| 「更新 #123 的進度」")),
    ]
    problems = []
    for where, text in entrances:
        for status, target in (("待確認", "交付確認"), ("等待中", "等別人")):
            named = [line for line in text.splitlines() if status in line]
            if not named:
                problems.append(f"{where}沒有提到「{status}」")
            elif any(target not in line for line in named):
                problems.append(f"{where}提到「{status}」的那一行沒有指到「{target}」")
    assert not problems, "給 AI 的手冊直接改狀態的入口，沒有把待確認指到「交付確認」、等待中指到「等別人」：" + "；".join(problems)


def test_ai_manual_waiting_on_someone_outside_the_org_is_set_directly_without_a_ping():
    """第 10 節開頭的規則清單，「等待中」只有「在等同事或某一組」才走「等別人」（留「等待 MM/DD」的留言 @ 對方）；
    在等組織外的人或資料（例：廠商、外部報價）時，直接改成等待中，近況寫等誰、等什麼，不留等待留言、不 @ 人。
    清單前面的引言若寫成「下面四種狀態不直接改」，照字面做的 AI 會以為等待中永遠不能直接改：同事說在等廠商回覆，
    它就硬找一個人 @，或乾脆不改狀態，看板上看不出這張卡住了。"""
    opening = manual_section(10).split("```", 1)[0]
    assert "四種狀態不直接改" not in opening, "給 AI 的手冊第 10 節開頭還寫著「下面四種狀態不直接改」：等待中在等組織外的人或資料時可以直接改，引言要改成「改成下面這幾種狀態時，先照指定的地方做」"
    bullets = [line for line in opening.splitlines() if line.startswith("- 「等待中」")]
    assert len(bullets) == 1, f"給 AI 的手冊第 10 節開頭的規則清單要剛好有一條以「- 「等待中」」開頭，現在有 {len(bullets)} 條：手冊的寫法改了，這個檢查要跟著改"
    missing = [piece for piece in ("組織外", "直接改成「等待中」", "近況", "不 @") if piece not in bullets[0]]
    assert not missing, "給 AI 的手冊第 10 節開頭「等待中」那一條，少了「在等組織外的人或資料時，直接改成等待中、近況寫等誰等什麼、不留等待留言也不 @ 人」的例外，缺：" + "、".join(f"「{piece}」" for piece in missing)


def test_ai_manual_points_at_the_status_command_by_its_file_name():
    """第 10 節開頭現在是一份規則清單（哪幾種狀態要先照指定的地方做），改狀態的指令在後面的 `set-status.json`。
    別的小節寫「（第 10 節開頭的指令）」或只寫「（第 10 節）」，AI 會讀成那份規則清單，或不知道指的是哪一段；
    要寫成「第 10 節的 `set-status.json`」。五個地方：等別人、負責人做完時、提出的人確認時（要改）、第 12 節的做完了與不做了。"""
    assert "第 10 節開頭" not in MANUAL.read_text(encoding="utf-8-sig"), "給 AI 的手冊還有「第 10 節開頭」：第 10 節開頭是規則清單，指改狀態的指令要寫「第 10 節的 `set-status.json`」"
    pointer = "第 10 節的 `set-status.json`"
    places = [
        ("「等別人」", manual_subsection("等別人")),
        ("「負責人做完時」", bold_lead_block(manual_subsection("交付確認"), "負責人做完時")),
        ("「提出的人確認時」", bold_lead_block(manual_subsection("交付確認"), "提出的人確認時")),
        ("第 12 節「做完了」", bold_lead_block(manual_section(12), "做完了")),
        ("第 12 節「不做了」", bold_lead_block(manual_section(12), "不做了")),
    ]
    missing = [name for name, block in places if pointer not in block]
    assert not missing, f"給 AI 的手冊這幾處改狀態，沒有寫成「{pointer}」：" + "、".join(missing)


def test_ai_manual_progress_update_with_a_status_change_writes_the_note_once():
    """更新進度時順帶改成待確認或等待中，「近況」會被寫兩次：第 4 節第 2 步一次，交付或等待那一步又一次。
    第 3 步要寫明以交付或等待那一步寫的為準、不用寫兩次，不然 AI 先寫進度的近況、再被交付的近況蓋掉（或反過來），同事看到的是哪一句不一定。"""
    steps = [line for line in manual_section(4).splitlines() if line.startswith("3. ")]
    assert len(steps) == 1, f"範本 tasks-AGENTS.md 第 4 節要剛好有一行以「3. 」開頭的步驟，現在有 {len(steps)} 行：手冊的寫法改了，這個檢查要跟著改"
    missing = [piece for piece in ("近況", "為準", "兩次") if piece not in steps[0]]
    assert not missing, "給 AI 的手冊第 4 節第 3 步沒有寫明：順帶改成待確認或等待中時，「近況」以交付或等待那一步寫的為準、不用寫兩次，缺：" + "、".join(f"「{piece}」" for piece in missing)


def test_waiting_row_of_every_status_table_says_to_ping_a_colleague_or_group():
    """狀態表「等待中」那一列，在給 AI 的手冊第 3 節、tasks 說明、說明書 5.3 與規格第 2.4 節（有這份文件時才比，沒有就跳過）裡，都要說：
    在等同事或某一組時，留言 @ 對方（手冊第 10 節「等別人」）。只有手冊寫、給人看的說明沒寫，同事會以為改成等待中、寫好近況就夠了，
    對方收不到通知；只有給人看的寫、手冊沒寫，AI 又不會留言。幾份文件的意思要一致。"""
    rows = [
        ("給 AI 的手冊（tasks-AGENTS.md）第 3 節", manual_table_row("| 等待中 |")),
        ("tasks 說明（tasks-README.md）", markdown_table_row(README, "| 等待中 |", "範本 tasks-README.md ")),
    ]
    for spec in guide_pdf_specs():
        name, text = read_guide_html(spec)
        found = [row for row in re.findall(r"<tr>.*?</tr>", text, flags=re.S) if '<td class="c-key">等待中</td>' in row]
        assert len(found) == 1, f"說明書 {name} 的狀態表要剛好有一列「等待中」，現在有 {len(found)} 列：說明書的寫法改了，這個檢查要跟著改"
        rows.append((f"說明書（{name}）5.3", plain_cell(found[0])))
    prd = prd_file()
    if prd is not None:
        rows.append(("規格 PRD 第 2.4 節", markdown_table_row(prd, "| 等待中 |", "規格 PRD.md 的狀態表")))
    problems = [f"{where}：{row}" for where, row in rows if not all(piece in row for piece in ("同事或某一組", "@ 對方"))]
    assert not problems, "狀態表「等待中」那一列要寫明「在等同事或某一組時，留言 @ 對方」：" + "；".join(problems) + "。手冊、tasks 說明、說明書要一起改，說明書再重轉 PDF"


def test_ai_manual_done_goes_through_the_delivery_check_first():
    """第 12 節「做完了」要先照第 10 節「交付確認」的預查判斷：別人開給同事的單，不直接改成已完成。"""
    done = bold_lead_block(manual_section(12), "做完了")
    assert "「交付確認」的預查" in done, "給 AI 的手冊第 12 節「做完了」沒有先指向第 10 節「交付確認」的預查：別人開給同事的單會被直接改成已完成"


def test_ai_manual_requester_confirms_only_after_the_work_was_delivered():
    """提出的人說「沒問題」「要改」之前，AI 先確認這張真的在等他確認：狀態是待確認；或是等待中（負責人交付後狀態沒有改成待確認的單：漏改，或交付時看板還沒有這個狀態），
    而且留言裡最新的「交付 MM/DD」之後，他還沒回過確認或要改（讀留言用 --comments）。
    隨口一句「#123 沒問題」常只是「好、可以」，沒先確認就會把負責人還沒做完的單關掉；只認待確認，狀態停在等待中的已交付的單又會永遠確認不了。這個確認要排在「確認 MM/DD」的留言之前。
    手冊每位同事的 AI 都會讀，不寫「改版前」這類露出自己改版歷史的字眼。"""
    block = bold_lead_block(manual_subsection("交付確認"), "提出的人確認時")
    missing = [piece for piece in ("待確認", "等待中", "最新", "交付 MM/DD", "--comments") if piece not in block]
    assert not missing, "給 AI 的手冊「提出的人確認時」少了先確認已交付的步驟：" + "、".join(f"「{piece}」" for piece in missing)
    assert "改版前" not in block, "給 AI 的手冊「提出的人確認時」寫了「改版前」：手冊不露出改版的痕跡，改寫成「負責人交付後狀態沒有改成待確認的單」"
    assert "確認 MM/DD" in block, "給 AI 的手冊「提出的人確認時」找不到「確認 MM/DD」的留言格式：手冊的寫法改了，這個檢查要跟著改"
    assert block.index("--comments") < block.index("確認 MM/DD"), "給 AI 的手冊「提出的人確認時」要先讀留言確認已交付，再留「確認 MM/DD」：現在的順序反了"


def start_of_day_group(mark):
    """給 AI 的手冊「開工摘要」裡以「**{mark} 」開頭的那一段（mark 是 ①②③④）：從那一行到下一個頂格的「**」為止。"""
    found = re.search(rf"^\*\*{mark} .*?(?=^\*\*|\Z)", manual_subsection("開工摘要"), flags=re.M | re.S)
    assert found, f"範本 tasks-AGENTS.md 的「開工摘要」找不到以「**{mark} 」開頭的那一段：手冊的寫法改了，這個檢查要跟著改"
    return found.group(0)


def test_ai_manual_start_of_day_has_waiting_for_me():
    """開工摘要多一組「在等我的」：別人在等我回覆或確認的單，不限天數。要有的東西：這一組的名字、查「我沒負責、@ 了我」的搜尋條件、
    查自己在哪幾組（@ 整組也算）、認等待與交付留言的開頭、只讀最後 20 則留言、每張一行寫「N 天沒更新」。少一樣，這一組就查不出來或列得不對。"""
    section = manual_subsection("開工摘要")
    needed = ("在等我的", "-assignee:@me mentions:@me", "user/teams", "等待 MM/DD", "交付 MM/DD", "comments(last: 20)", "天沒更新")
    missing = [piece for piece in needed if piece not in section]
    assert not missing, "給 AI 的手冊「開工摘要」少了「在等我的」要用的：" + "、".join(f"「{piece}」" for piece in missing)


def test_ai_manual_start_of_day_lists_groups_in_order():
    """整理給同事看的順序：已逾期 → 7 天內到期 → 還沒有截止日 → 在等我的 → 別人 @ 我 → 沒有負責人（擁有者才有）。
    手冊寫在「整理成……」那一句；順序不同，每個人的 AI 排出來的開工摘要就不一樣。"""
    sentence = re.search(r"^整理成[^\n]*", manual_subsection("開工摘要"), flags=re.M)
    assert sentence, "給 AI 的手冊「開工摘要」找不到「整理成……」那一句：手冊的寫法改了，這個檢查要跟著改"
    names = ("已逾期", "7 天內到期", "還沒有截止日", "在等我的", "別人 @ 我", "沒有負責人")
    positions = [sentence.group(0).find(name) for name in names]
    missing = [name for name, position in zip(names, positions) if position < 0]
    assert not missing, "給 AI 的手冊「開工摘要」整理的那一句，少了這幾組：" + "、".join(f"「{name}」" for name in missing)
    assert positions == sorted(positions), "給 AI 的手冊「開工摘要」整理的順序要是：" + " → ".join(names) + f"；現在是：{sentence.group(0)}"


def test_ai_manual_waiting_for_me_reads_only_the_latest_wait_or_delivery_comment():
    """「在等我的」只看最新的那一則等待或交付留言：它 @ 的是別人，較舊的才 @ 我，就不列；我在那則之後回過了，照列、標「你 MM/DD 回過了」（日期用台灣時間）。
    列在這一組的單，不在「別人 @ 我」重複列。沒寫只看最新那一則，AI 會拿較舊的 @ 把已經轉給別人的單也列進來，大家就不看這一組了。
    「最新」在這一段的引言就有，單靠它釘不住「較舊的不算」：還要有「從最後一則往前找，第一則……」的「第一則」，
    與「較舊的留言 @ 同事也不算」的「較舊」，刪掉其中一句，這個測試就紅。「回過了」的日期是 UTC 的 createdAt，沒寫台灣時間，凌晨 0～8 點的回覆會差一天。"""
    block = start_of_day_group("②")
    needed = ("最新", "第一則", "較舊", "回過了", "台灣時間", "不再列在「別人 @ 我」")
    missing = [piece for piece in needed if piece not in block]
    assert not missing, "給 AI 的手冊「開工摘要」的「在等我的」那一段少了：" + "、".join(f"「{piece}」" for piece in missing)


def test_ai_manual_my_own_groups_skip_pending_confirmation():
    """「我負責的」那三組（已逾期、7 天內到期、還沒有截止日）不列待確認的單：已經交付了，它們在「部門｜等待中」。
    所以 today.json 要一併查回每張單在看板上的狀態，而且手冊寫明比對看板 {{project_number}} 的那一筆、待確認就跳過。"""
    block = start_of_day_group("①")
    needed = (r'fieldValueByName(name: \"Status\")', "{{project_number}}", "待確認", "跳過")
    missing = [piece for piece in needed if piece not in block]
    assert not missing, "給 AI 的手冊「開工摘要」的「我負責的」那一段少了：" + "、".join(f"「{piece}」" for piece in missing)


def test_ai_manual_mentions_of_my_team_are_searched_in_both_groups():
    """被 @ 的是一個組時，GitHub 搜尋的 mentions:@me 查不到，要用 team:{{org}}/<組的代號> 再查一次。
    「在等我的」與「別人 @ 我」兩組都要補；只補一組，另一組就漏掉整組被 @ 的單。
    自己的與每個組的結果還要合併、依編號去重：一張單可以同時被兩種搜尋查到（內文 @ 組、留言 @ 個人，很常見），
    手冊只寫「每個組再查一次」、沒寫去重，照字面做的 AI 會逐個結果集各比對一次，同一張單列兩次。"""
    problems = []
    for mark in ("②", "③"):
        block = start_of_day_group(mark)
        if "team:{{org}}/" not in block:
            problems.append(f"{mark} 沒有寫 team:{{{{org}}}}/<組的代號>（被 @ 的是整個組時查不到）")
        missing = [piece for piece in ("合併", "去重") if piece not in block]
        if missing:
            problems.append(f"{mark} 沒有寫" + "、".join(f"「{piece}」" for piece in missing) + "（自己的與每個組的結果要合併、依編號去重，不然同一張單會列兩次）")
    assert not problems, "給 AI 的手冊「開工摘要」" + "；".join(problems)


def test_ai_manual_mentions_of_the_last_seven_days_check_the_time_and_the_author_of_each_at():
    """「別人 @ 我」（③）的搜尋（mentions:@me updated:>=起算日）只保證兩件事：單裡 @ 過同事，而且最近 7 天內有過任何更新；
    那一次 @ 是誰寫的、什麼時候寫的，它不管。一張一個月前 @ 過他、今天只是被改了別的欄位的單，照樣搜得到。
    所以搜到的每一張都只是候選：合併去重之後，要逐張讀內文與留言（gh issue view <編號> --json body,author,createdAt,comments），
    核對 @ 的作者（不是同事自己）、@ 的是同事或他所在的組、時間（台灣時間的日期是起算日或更晚；內文的 @ 以內文建立的時間算），
    符合的有好幾則，看最新那一則。少了這一步，AI 照字面做會把早就過了的 @ 也列成「最近 7 天別人 @ 我」，同事每天開工都看到一堆舊單。"""
    block = start_of_day_group("③")
    search = block.find("--search")
    assert search >= 0, "給 AI 的手冊「開工摘要」的「別人 @ 我」那一段找不到搜尋的指令（--search）：手冊的寫法改了，這個檢查要跟著改"
    view = re.search(r"^gh issue view <編號> -R \{\{org\}\}/\{\{repo\}\} --json (\S+)", block, flags=re.M)
    assert view, (
        "給 AI 的手冊「開工摘要」的「別人 @ 我」那一段，搜尋之後沒有叫 AI 逐張讀內文與留言（gh issue view <編號> -R {{org}}/{{repo}} --json …）："
        "搜尋只保證單裡 @ 過同事、最近 7 天內有過更新，一個月前 @ 過他的單也會被列成「最近 7 天別人 @ 我」"
    )
    assert view.start() > search, "給 AI 的手冊「開工摘要」的「別人 @ 我」那一段，逐張讀內文與留言（gh issue view）要排在搜尋（--search）之後：先搜出候選，再核對"
    lacking = [field for field in ("body", "author", "createdAt", "comments") if field not in view.group(1).split(",")]
    assert not lacking, "給 AI 的手冊「開工摘要」的「別人 @ 我」那一段，gh issue view 的 --json 少了：" + "、".join(lacking) + "（核對 @ 要看內文與每一則留言的作者、內容與時間）"
    assert search < block.find("去重") < view.start(), "給 AI 的手冊「開工摘要」的「別人 @ 我」那一段，要先把自己的與每個組的結果合併、依編號去重，再逐張讀：同一張單只讀一次、只列一次"
    before, after = block[: view.start()], block[view.start() :]
    assert "候選" in before, "給 AI 的手冊「開工摘要」的「別人 @ 我」那一段，讀內文與留言之前要先講明：搜到的單都只是候選（搜尋不管那一次 @ 是誰、什麼時候寫的）"
    needed = {
        "不是同事自己": "@ 的作者不能是同事自己",
        "@{{org}}/<組的代號>": "他所在的組被 @ 也算",
        "台灣時間": "@ 的時間要換成台灣時間的日期再比",
        "UTC": "createdAt 是 UTC",
        "不能直接取": "台灣凌晨 0 點到 8 點的 @，UTC 的日期會差一天，不能直接拿來比",
        "內文建立的時間": "內文的 @ 以內文建立的時間算",
        "最新": "符合的有好幾則，看最新那一則",
        "起算日": "日期要在起算日當天或更晚才列",
    }
    missing = [f"「{piece}」（{meaning}）" for piece, meaning in needed.items() if piece not in after]
    assert not missing, "給 AI 的手冊「開工摘要」的「別人 @ 我」那一段，讀完內文與留言之後少了核對的規則：" + "、".join(missing)


def test_ai_manual_start_of_day_date_placeholder_says_six_days_back():
    """「最近 7 天」的起算日：今天（台灣時間）往前推 6 天，連今天共 7 天。佔位字寫成 <起算日> 並講明怎麼算；
    舊寫法 <7 天前的日期> 會讓 AI 往前推 7 天，多算一天。"""
    section = manual_subsection("開工摘要")
    assert "<起算日>" in section and "往前推 6 天" in section, "給 AI 的手冊「開工摘要」要把日期佔位字寫成 <起算日>，並講明是今天往前推 6 天（連今天共 7 天）"
    assert "<7 天前的日期>" not in section, "給 AI 的手冊「開工摘要」還留著舊的佔位字 <7 天前的日期>：改成 <起算日>"


def test_ai_manual_next_period_drafts_from_the_cycle_and_asks_first():
    """例行工作做完要開下一期：先問同事；要的話照這一期起草，截止日照內文「### 週期」往後推、季度跟著、開始日有填就一起推、子任務不開，
    週期看不懂就問同事，給同事看、同意才開。少了「問同事」與「同意」，AI 會自己猜日期、直接開單，錯的日期就進了大家的看板。
    常用說法也要有「#123 開下一期」那一列：在網頁上直接關掉的例行工作，同事也叫得出來。"""
    section = manual_subsection("開下一期")
    missing = [piece for piece in ("### 週期", "季度", "開始日", "子任務", "問同事", "同意") if piece not in section]
    assert not missing, "給 AI 的手冊「開下一期」少了：" + "、".join(f"「{piece}」" for piece in missing)
    row = manual_table_row("| 「#123 開下一期」")
    assert "第 8 節" in row and "開下一期" in row, f"給 AI 的手冊常用說法「#123 開下一期」那一列沒有指到第 8 節「開下一期」：{row}"


def test_ai_manual_done_offers_the_next_period_for_routines():
    """把例行工作改成已完成的兩個地方，都要接著問同事要不要開下一期：第 12 節「做完了」（自己開給自己的），
    與第 10 節「提出的人確認時」說沒問題（別人交付、同事確認的）。只寫一處，另一條路做完就沒有下一期的單。"""
    places = [
        ("第 12 節「做完了」", bold_lead_block(manual_section(12), "做完了")),
        ("第 10 節「提出的人確認時」", bold_lead_block(manual_subsection("交付確認"), "提出的人確認時")),
    ]
    missing = [name for name, block in places if "開下一期" not in block]
    assert not missing, "給 AI 的手冊這幾處改成已完成之後，沒有接著問同事要不要「開下一期」：" + "、".join(missing)


def test_ai_manual_json_blocks_parse_and_their_graphql_braces_balance():
    """手冊每一個 ```json 區塊，代入組織、repo 與看板編號之後都要是合法的 JSON；裡面的 GraphQL 查詢，大括號與小括號要成對。
    開工摘要的查詢又長又多層，少一個括號、引號沒跳脫，AI 照著送出去就是整段回 errors。"""
    context = {"org": ORG, "repo": MAIN, "project_number": "1", "project_title": "看板", "project_url": "https://example.com/projects/1"}
    text = MANUAL.read_text(encoding="utf-8-sig")
    blocks = list(re.finditer(r"^```json\n(.*?)^```", text, flags=re.M | re.S))
    assert blocks, "範本 tasks-AGENTS.md 找不到任何 ```json 區塊：手冊的寫法改了，這個檢查要跟著改"
    problems = []
    for number, found in enumerate(blocks, start=1):
        saved_as = re.findall(r"存成 `([A-Za-z0-9-]+\.json)`", text[: found.start()])  # 區塊前面最近的一句「存成 `檔名.json`」：同一份手冊的區塊開頭都差不多，靠檔名才認得出是哪一個
        where = f"手冊的第 {number} 個 JSON 區塊（{saved_as[-1] if saved_as else '前面沒有「存成 `檔名.json`」'}）"
        try:
            body = json.loads(render(found.group(1), context))
        except ValueError as error:
            problems.append(f"{where}不是合法的 JSON（{error}）")
            continue
        query = body.get("query", "")
        for opening, closing in ("{}", "()"):
            if query.count(opening) != query.count(closing):
                problems.append(f"{where}的查詢，{opening}{closing} 不成對（{query.count(opening)} 個 {opening}、{query.count(closing)} 個 {closing}）")
    assert not problems, "給 AI 的手冊有 JSON 區塊壞了：" + "；".join(problems)


def test_ai_manual_counts_and_milestone_lists_are_not_cut_short():
    """每人未完成的件數要 --limit 200（gh 預設只回 30 筆，超過會悄悄少算）；里程碑清單要 --paginate（同名的里程碑可能在第二頁）。"""
    problems = [f"件數查詢沒有 --limit 200：{line}" for line in manual_command_lines("--json number --jq length") if "--limit 200" not in line]
    problems += [f"里程碑清單沒有 --paginate：{line}" for line in manual_command_lines("milestones?state=all") if "--paginate" not in line]
    assert not problems, "給 AI 的手冊的查詢會被截掉：" + "；".join(problems)


def test_ai_manual_creates_milestones_at_noon_utc():
    """建里程碑的日期寫成當天中午 UTC（T12:00:00Z）：GitHub 不管照原時間存、還是換成美國太平洋時間的日期，都落在同一天；
    寫午夜（T00:00:00Z）可能顯示成前一天。"""
    wrong = [line for line in manual_command_lines("-f due_on=") if "T12:00:00Z" not in line]
    assert not wrong, "給 AI 的手冊建里程碑的日期沒有寫成中午 T12:00:00Z（寫午夜可能顯示成前一天）：" + "；".join(wrong)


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
