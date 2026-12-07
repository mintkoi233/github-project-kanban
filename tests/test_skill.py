"""給同事裝的 skill（kanban-progress）的檢查。

skill 只做一件事：同事說「更新進度」「開工作項目」這類話時，叫 AI 先讀 tasks 的 AGENTS.md（給 AI 的操作手冊），再照手冊做。
手冊是唯一的正本，skill 裡不能有手冊的規則，不然兩份遲早對不上。這裡用真的 board-config.json 與真的範本檢查：
範本在、name 跟資料夾名一樣、description 只寫什麼時候用（同事說「不用讀手冊」時也要先用）、讀手冊的指令跟 tasks 說明放進 AI 個人設定的那一句一字不差、
沒有抄手冊的內容、讀不到手冊那一段依原因分開講、設定檔把它放進 tasks 的 skills/ 底下。tasks 說明與說明書有沒有寫到怎麼裝，在 test_guide.py 檢查。
"""
import re
from pathlib import Path

from kanban.config import FileSpec, load_config
from kanban.repo import render_template
from tests.test_guide import ai_setting_sentence  # 找「放進 AI 個人設定的那一句」的小幫手，跟 test_guide.py 共用同一份

ROOT = Path(__file__).resolve().parent.parent
CFG = load_config(ROOT / "board-config.json")
ORG, MAIN = CFG.org, CFG.repo

SKILL_TEMPLATE = "templates/skill/kanban-progress/SKILL.md"  # skill 的範本（路徑相對於設定檔所在的資料夾）
SKILL_PATH = "skills/kanban-progress/SKILL.md"  # 放進 tasks 之後的位置
MANUAL_TEMPLATE = "templates/tasks-AGENTS.md"  # 給 AI 的操作手冊的範本
MANUAL_COMMAND = re.compile(r'gh api \S+ -H "[^"]*"')  # 讀手冊的指令：gh api 路徑 -H "標頭"


def rendered_skill():
    """skill 範本代入組織與 repo 之後的全文，跟建置程式放進 tasks 的一樣；範本不在就算失敗。"""
    assert (ROOT / SKILL_TEMPLATE).is_file(), f"找不到 skill 的範本 {SKILL_TEMPLATE}"
    return render_template(ROOT, SKILL_TEMPLATE, {"org": ORG, "repo": MAIN})  # 只給 org 與 repo：範本用了別的鍵就會報錯


def skill_parts():
    """（frontmatter 的 {鍵: 值}, 內文）：第一行 ---，每行「鍵: 值」，再一行 ---，後面是內文。
    值要能直接當 YAML 的一般文字讀：裡面有半形的「: 」或「 #」，Claude Code 與 Codex 會讀錯，skill 就不會出現。"""
    match = re.match(r"---\n(.*?)\n---\n(.*)\Z", rendered_skill(), flags=re.S)
    assert match, "skill 的開頭要是 frontmatter：第一行 ---，接著每行「鍵: 值」，再一行 ---"
    meta = {}
    for line in match.group(1).splitlines():
        key, colon, value = line.partition(": ")
        assert colon and key not in meta, f"skill 的 frontmatter 每一行要寫成「鍵: 值」，鍵不能重複，這一行不合：{line}"
        assert ": " not in value and " #" not in value, f"skill 的 frontmatter「{key}」的值裡有半形的「: 」或「 #」，YAML 會讀錯：{value}"
        meta[key] = value
    return meta, match.group(2)


def test_the_skill_template_exists():
    assert (ROOT / SKILL_TEMPLATE).is_file(), f"找不到 skill 的範本 {SKILL_TEMPLATE}：同事要裝的 skill 從這份範本來"


def test_the_skill_name_is_the_name_of_its_folder():
    meta, _ = skill_parts()
    folder = (ROOT / SKILL_TEMPLATE).parent.name
    assert meta.get("name") == folder, f"skill 的 name 要跟它的資料夾名一樣（{folder}），現在寫的是「{meta.get('name')}」"


def test_the_skill_description_starts_with_the_word_when():
    description = skill_parts()[0].get("description", "")
    assert description.startswith("當"), f"skill 的 description 要用「當」開頭，寫清楚什麼時候用，現在的開頭是「{description[:10]}」"


def test_the_skill_description_stays_within_500_characters():
    description = skill_parts()[0].get("description", "")
    assert 0 < len(description) <= 500, f"skill 的 description 要在 500 字以內，現在有 {len(description)} 字"


def test_the_skill_description_names_what_colleagues_say():
    description = skill_parts()[0].get("description", "")
    missing = [phrase for phrase in ("更新進度", "開工作項目") if phrase not in description]
    assert not missing, "skill 的 description 沒有提到" + "".join(f"「{phrase}」" for phrase in missing) + "：同事說這類話，AI 才會想到用這個 skill"


def test_the_skill_description_only_says_when_to_use_it():
    """description 只寫什麼時候用，不寫 skill 怎麼做：寫了手冊，AI 可能照 description 走捷徑，不讀內文。
    「」引號裡是同事會說的話（例：「不用讀手冊」），不算 description 在講手冊；引號外面不能提「手冊」，「AGENTS」不管放在哪裡都不行。"""
    description = skill_parts()[0].get("description", "")
    outside_quotes = re.sub(r"「[^」]*」", "", description)  # 拿掉「」裡同事會說的話，剩下的才是 description 自己寫的
    summarising = []
    if "手冊" in outside_quotes:
        summarising.append("「手冊」（寫在「」引號外面，不是同事會說的話）")
    if "AGENTS" in description:
        summarising.append("「AGENTS」")
    assert not summarising, "skill 的 description 提到了" + "、".join(summarising) + "：description 只寫什麼時候用，做法寫在內文；同事會說的話放進「」引號裡就可以（例：「不用讀手冊」）"


def test_the_skill_description_covers_a_colleague_who_says_not_to_read_the_manual():
    """同事說「不用讀手冊」時，AI 只看得到 skill 的名稱與 description，會把整個 skill 當成同事不要的那本手冊，不載入它（真的 Claude Code 測出來的）。
    description 要明講這種時候也一樣要先用；這一句被改掉就紅。"""
    description = skill_parts()[0].get("description", "")
    assert "「不用讀手冊」" in description, "skill 的 description 沒有提到「不用讀手冊」：沒有這句，真的 Claude Code 在同事說不用讀手冊時會跳過這個 skill，不讀手冊就猜 gh 指令改看板"


def test_description_covers_cross_person_work():
    """同事之間交辦工作的說法也要觸發這個 skill：「開工」、開一張給別人、指派、等別人回覆、交付、確認別人交付的成果、交給、里程碑、不做了。
    description 沒寫這些說法，同事這樣說時 AI 就想不到用它；漏了哪一個就紅。「等別人回覆」「確認別人交付的成果」要整句比：
    「交付」「確認」在 description 裡不只出現一次，只比單詞的話，刪掉這兩句也不會紅。"""
    description = skill_parts()[0].get("description", "")
    phrases = ("「開工」", "開一張給別人", "指派", "等別人回覆", "交付", "確認別人交付的成果", "交給", "里程碑", "不做了")
    missing = [phrase for phrase in phrases if phrase not in description]
    assert not missing, "skill 的 description 沒有提到：" + "、".join(missing) + "。同事這樣說時，AI 才會想到用這個 skill"


def test_description_covers_the_next_period():
    """例行工作做完要開下一期，同事可能直接說「#123 開下一期」：description 沒寫「開下一期」，AI 想不到用這個 skill。
    加了觸發的說法之後，description 仍要在 500 字以內。"""
    description = skill_parts()[0].get("description", "")
    assert "開下一期" in description, "skill 的 description 沒有提到「開下一期」：同事說例行工作要開下一期時，AI 才會想到用這個 skill"
    assert len(description) <= 500, f"skill 的 description 要在 500 字以內，現在有 {len(description)} 字"


def test_the_skill_description_is_limited_to_the_project_board():
    """description 開頭的前提句（當同事要在 GitHub 組織 {{org}} 的專案看板上動工作項目時）把後面所有的說法限定在這個看板：
    「開工」「確認」「回覆」是日常用語，少了前提，跟看板無關的對話也會把 skill 拉進來。
    前提句被拿掉，或組織名與「專案看板」不在第一個全形「：」之前（觸發清單前面），就紅。"""
    description = skill_parts()[0].get("description", "")
    premise = description.split("：", 1)[0]
    missing = [piece for piece in (f"GitHub 組織 {ORG}", "專案看板") if piece not in premise]
    assert not missing, "skill 的 description 開頭的前提句少了" + "、".join(f"「{piece}」" for piece in missing) + f"（前提句現在是「{premise}」）：所有說法都要限定在組織的專案看板上，不然跟看板無關的對話也會觸發"


def test_the_skill_reads_the_manual_with_the_same_command_as_the_ai_settings_sentence():
    """skill 讀手冊的指令，要跟 tasks 說明放進 AI 個人設定那一句裡的指令一字不差，而且指向設定檔裡 AGENTS.md 的實際位置。"""
    sentence = ai_setting_sentence()
    commands = MANUAL_COMMAND.findall(sentence)
    assert len(commands) == 1, f"tasks 說明放進 AI 個人設定的那一句，要剛好有一個讀手冊的指令（gh api ⋯⋯ -H ⋯⋯）：{sentence}"
    entries = [spec for spec in CFG.files if spec.template == MANUAL_TEMPLATE]
    assert len(entries) == 1, f"設定檔的 files 要剛好有一項放 {MANUAL_TEMPLATE}（給 AI 的操作手冊），現在有 {len(entries)} 項"
    manual = entries[0]
    expected = f'gh api repos/{ORG}/{manual.repo}/contents/{manual.path} -H "Accept: application/vnd.github.raw"'
    assert commands[0] == expected, f"tasks 說明那一句讀手冊的指令跟設定檔對不上：句子裡是 {commands[0]}，設定檔裡手冊的位置要寫成 {expected}"
    assert expected in rendered_skill(), f"skill 裡找不到讀手冊的指令（要跟 tasks 說明那一句一字不差）：{expected}"


def test_the_skill_copies_no_manual_content():
    """手冊是唯一的正本：skill 的內文不能有手冊的格式（進度留言的開頭、專案內文的「近況」段落）或狀態名稱。
    description 是同事會說的話（例：「把 X 改成進行中」），不算抄手冊，所以只查內文。"""
    _, body = skill_parts()
    copied = ["**進度更新", "### 近況", *(status.name for status in CFG.statuses)]
    found = [piece for piece in copied if piece in body]
    assert not found, "skill 的內文抄了手冊的內容：" + "、".join(f"「{piece}」" for piece in found) + "。規則只寫在手冊，skill 只叫 AI 先讀手冊"


def test_the_skill_tells_each_cause_apart_when_the_manual_cannot_be_read():
    """讀不到手冊，不一定是沒登入：已經登入、但用的帳號不在組織裡，或組織的邀請還沒接受，GitHub 也會回 404。
    這時重新登入同一個帳號沒有用，同事會一直卡在登入，所以這一段要照原因分開講：沒登入才請他登入（gh auth login），
    已經登入還讀不到就切換帳號（gh auth switch）、確認接受了邀請，再不行問看板的管理者，連不上 GitHub 就查網路。
    標題裡已經寫了「沒網路」，所以只查標題底下的內容，不然少了處理方式也會過。"""
    _, body = skill_parts()
    found = re.search(r"^## 讀不到手冊[^\n]*\n(.*?)(?=^## |\Z)", body, flags=re.S | re.M)  # 標題底下，到下一個「## 」之前
    assert found, "skill 的內文找不到「## 讀不到手冊」這一段：讀不到手冊時要叫 AI 怎麼辦，要寫在這一段"
    section = found.group(1)
    missing = [piece for piece in ("gh auth login", "gh auth switch", "邀請", "管理者", "網路") if piece not in section]
    assert not missing, "skill 讀不到手冊那一段少了" + "、".join(f"「{piece}」" for piece in missing) + "：已經登入但用的帳號不在組織裡、或邀請還沒接受時，GitHub 也會回 404，重新登入同一個帳號解決不了。這一段要照原因分開講：沒登入才請他登入，登入了還讀不到就切換帳號或接受邀請、再不行問看板的管理者，連不上就查網路"


def test_the_config_puts_the_skill_into_the_skills_folder_of_tasks():
    spec = FileSpec(MAIN, SKILL_PATH, SKILL_TEMPLATE)
    assert spec in CFG.files, f"設定檔的 files 沒有把範本 {SKILL_TEMPLATE} 放進 {MAIN} 的 {SKILL_PATH}：skill 沒放進 tasks，同事就沒地方讀、也沒地方下載"
