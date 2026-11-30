# GitHub Project Kanban: setup guide for AI

這份寫給幫人建看板的 AI（Claude Code、Codex 等）。使用者會說「照 README 幫我建看板」，你就照這份做。使用者多半不是工程師：用白話的繁體中文跟他說話，提到指令或專有名詞，第一次出現時用一句話說它是什麼。他用別的語言，你就換成他的語言。

這份只管把看板建起來。建好之後，同事的 AI 每天怎麼更新進度，看最後一節。

## 先讀

1. `README.md`：十個步驟，使用者看的也是這份。你照它的順序帶他做。
2. `board-config.json`：程式會建什麼（組織、看板、狀態、季度、標籤、13 個分頁、要放進 repo 的檔案）。
3. `templates/` 與 `guide/`：會放進 GitHub 的說明檔與說明書。
4. `python -X utf8 kanban_setup.py --help`、`python -X utf8 seed_demo.py --help`：選項與結束碼。

## 分工

使用者本人做的事。你先把要做什麼說清楚，再等他說做好了。不要自己用瀏覽器或指令代做：

- 建 GitHub 組織（README 步驟 ①）。
- 在組織設定裡建 Issue types 與 Issue fields（步驟 ②）。
- `gh auth login`，要在瀏覽器裡按同意，你代不了（步驟 ③）。
- 網頁上的設定，尤其是權限：看板的 Base role、組織的 Base permissions（步驟 ⑦）。
- 把說明書用瀏覽器列印成 PDF（步驟 ⑨）。
- 邀請成員（步驟 ⑩）。

你可以自己做的事：

- 查環境：Python 與 `gh` 的版本、裝 pytest、跑測試。
- 改 `board-config.json`、`templates/`、`demo-data.json`、`guide/kanban-guide.html`，名稱要先問過使用者。
- 試跑（`--dry-run`），讀報告，用白話講給使用者聽。
- 使用者說可以之後，真跑。
- 範例資料（步驟 ⑧）：試跑可以直接做，真的放上去之前先問。
- 建 `tasks` 這個 repo（步驟 ①）：使用者同意，而且步驟 ③ 的登入做完之後，可以用專屬登入跑 `gh repo create 組織名稱/tasks --private`。他想自己在網頁上建也行。

## 一定要守的規則

1. 一定先試跑。把報告用白話講給使用者聽，等他說可以，才真跑。
2. `--update-views` 與 `--update-files` 會把網頁上有人改過的分頁、說明檔，蓋回設定檔與範本的樣子。沒問過使用者，不要加。要加之前，先不帶旗標試跑一次，把報告裡「跟設定不同」「跟範本不同」「跟來源檔不同」那幾行念給他聽，說明加了會蓋掉什麼，他同意才加。
3. 只用專屬登入。不碰使用者平常的 gh 登入，也不設 `GH_TOKEN`、`GITHUB_TOKEN`（程式不會用它們）。你自己下 `gh` 指令的時候，也要帶 `GH_CONFIG_DIR` 指到專屬登入的資料夾，不要用 `gh auth switch` 或 `gh auth logout`。
4. GitHub 上的東西，只透過 `kanban_setup.py` 與 `seed_demo.py` 建立或修改。你自己下的 `gh` 指令只用來讀取與確認登入；唯一的例外，是使用者同意之後建 `tasks` 這個 repo。
5. 不要求、不讀、不印出密碼與 token，也不讀登入資料夾裡的檔案。使用者想貼給你，請他不要貼。
6. 不刪 GitHub 上的東西：repo、標籤、工作項目、看板、分頁都不刪。程式自己做的唯一一件刪除，是 `tasks` 裡沒有在用的 GitHub 預設標籤（bug、question 之類）。試跑報告的【更新】會列出來，先讓使用者知道。
7. 不改 `kanban/`、`kanban_setup.py`、`seed_demo.py` 與 `tests/` 的內容來讓錯誤消失。程式看起來有問題的時候，停下來，把訊息原文告訴使用者。
8. 使用者沒開口，不 `git commit`、不 `git push`。
9. 不確定的網頁畫面名稱，照程式報告的原話念，不要自己編選單路徑。
10. 做完一步，用一句話說結果和下一步。要使用者決定的事，說清楚每個選項會發生什麼，再給你的建議。

## 開工前先問使用者

一次問完，每題附預設值，使用者只要回「照預設」就好。回答之前，不要改任何檔案。

1. GitHub 組織建好了嗎？英文網址名稱是什麼？他是組織擁有者嗎？
2. 看板的名字（預設「部門專案看板」）。
3. 組別：預設是部門共同、第一組、第二組、第三組。要叫什麼？要幾個？
4. 工作類別標籤（預設 4 個）要不要換？
5. 季度清單涵蓋今天嗎？預設是 2026 Q4 到 2027 Q4。
6. 他用 Windows PowerShell、Git Bash，還是 macOS、Linux 的終端機？Python 3.10 以上與 `gh` 裝了沒有？
7. 團隊要不要把「部門」換成別的說法？
8. 要不要放範例工作項目？可以等看板建好再問。

## 做事的順序

### 0. 確認環境

- Python 版本：`python --version`（macOS、Linux 用 `python3`）。要 3.10 以上。
- GitHub CLI：`gh --version`。
- 兩個有一個沒裝：請使用者照 README「需要準備的」那兩行的官網連結自己安裝，裝好後重開終端機再檢查。
- 裝 pytest：`python -X utf8 -m pip install pytest`。出現 `CERTIFICATE_VERIFY_FAILED` 時，告訴使用者這通常是公司網路或防毒軟體換掉了連線的憑證，請他找 IT 協助或換一個網路。不要用 `--trusted-host` 或其他關掉憑證驗證的方式繞過。
- 還沒改任何檔案之前，先跑一次 `python -X utf8 -m pytest tests -q`，全部通過再往下。沒過，把失敗訊息原文告訴使用者。

### 1. 步驟 ① ②：請使用者在網頁上做

請他建好組織，並照 README 步驟 ② 的兩張表建好 Issue types 與 Issue fields，做完回「做好了」。`tasks` 這個 repo 他在網頁上建，或等步驟 ③ 的登入做完，由你代建（見「分工」）。你看不到他的網頁，真正的檢查是後面的試跑：缺什麼，報告的【沒做成】會點名。

### 2. 步驟 ③：登入

照他的終端機，把 README 步驟 ③ 那一條指令給他，請他自己在終端機裡跑。他做完之後，用同一個資料夾跑 `gh auth status`，確認登入的帳號名稱就是他說的那個、權限裡有 `project`。這個帳號是不是組織擁有者，你看不出來，問他：

- Git Bash、macOS、Linux：`GH_CONFIG_DIR="$HOME/.config/gh-your-org" gh auth status`
- PowerShell：`$env:GH_CONFIG_DIR = "$HOME\.config\gh-your-org"; gh auth status`

他把登入資料夾放在別處的話，把路徑換成他的。

`tasks` 建好之後，用同一個資料夾跑 `gh api repos/組織名稱/tasks --jq .default_branch`，確認印出 `main`：說明檔與手冊裡的網址都寫 `main`，預設分支是別的名字，這些連結會失效。不是 `main` 的話，請使用者先改回 `main`，再往下做。

### 3. 步驟 ④：改設定

1. 把使用者的答案寫進 `board-config.json`：`org`、`project`、`labels`、`quarter_field`，組別名稱在 `views` 裡各分頁的名稱與篩選。
2. 名稱不只在設定檔裡。在整個資料夾搜尋舊名字，只把下面四類地方的換掉：`board-config.json`、`demo-data.json`、`templates/` 裡的檔案、`guide/kanban-guide.html`。換完再搜尋一次，確認這四類地方沒有漏。範本裡 `{{ }}` 包起來的字（例：`{{org}}`、`{{view:第一組｜看板}}`）是程式代入的位置，只換冒號後面的分頁名稱，要跟設定檔的分頁名稱一模一樣，`{{org}}` 這種鍵名不動。
3. 要換的舊名字：`your-org`、`部門專案看板`、`第一組`、`第二組`、`第三組`，以及使用者決定要換的「部門」和標籤名稱。`gh-your-org` 是預設登入資料夾的名字，寫在程式裡，不要換。
4. `tests/` 與程式不要動。測試是用範例名字寫的，改名之後有一批會變紅，這是預期的，不要為了讓它們變綠去改測試。換完跑 `python -X utf8 -m pytest tests/test_guide.py -q`：這一組檢查說明書跟設定檔對得上，要通過。
5. 季度：`quarter_field.quarters` 要涵蓋今天與接下來的幾季，每一季有標題、開始日（`YYYY-MM-DD`）、天數。改了季度，`tests/` 裡釘著範例季度的測試也會變紅，一樣是預期的。
6. 組別的數量要增減時：每個組別有一個看板分頁，要在 `views` 裡增減那一格，同步改範本裡的組別列舉與分頁表、`demo-data.json` 的 `group`、說明書裡的組別與分頁數量（搜尋「13」）。動手前先跟使用者說清楚影響範圍。
7. `tasks` 這個名字（設定檔的 `repo`）建議維持原樣：`files` 裡每一項的 `repo`、`ui_steps`、範本和說明書好幾處都用到。要改，全部一起改，並先問使用者。`.github-private` 是 GitHub 規定的組織首頁 repo 名稱，不要改。
8. 組織的 Issue field「組別」的選項，要跟換好的組別名稱一模一樣，請使用者核對。

### 4. 步驟 ⑤：試跑

```
python -X utf8 kanban_setup.py --dry-run
```

- 讀報告五段：【新建】【更新】【本來就有】【沒做成】【要在網頁上做的步驟】。【沒做成】要是「（無）」才往下。
- 組織裡還沒有看板時，報告會比較短：只看得到「（試跑）會建立看板」，網頁步驟只有「看板建好後再跑一次，其餘步驟才會做」，這是正常的。
- 出現訊息時，先查 README 步驟 ⑤ 的「常見的訊息」表。一次只改一個地方，改完重新試跑。
- 結束碼 0：全部完成。1：有幾件沒做成（看【沒做成】）。2：讀不到設定檔、組織或看板，沒辦法繼續。

### 5. 步驟 ⑥：真跑

使用者看過試跑報告、說可以之後：

```
python -X utf8 kanban_setup.py
```

可以重跑，已經做好的不會重做。真跑完再試跑一次，【新建】【更新】【沒做成】都是「（無）」才算程式這邊做完；【要在網頁上做的步驟】程式檢查不到，每次都會印。報告的【新建】或【本來就有】裡有一行寫著看板的名稱與編號 `#N`，看板的網址就是 `https://github.com/orgs/你的組織名稱/projects/N`，把它交給使用者。

### 6. 步驟 ⑦：帶使用者做網頁設定

報告最後的【要在網頁上做的步驟】逐項帶他做。一次帶幾項，每一項說清楚做什麼、為什麼要做，請他做完回覆：

1. 看板的 Base role 設為 Write，讓組織成員能編輯看板。
2. 看板的內建流程（Workflows）：新的工作項目自動進看板，狀態自動變成待辦事項、已完成、進行中；狀態改成已完成時，工作項目自動關閉（Auto-close issue）。
3. 組織的 Base permissions 設為 Write，成員才能編輯 `tasks` 的工作項目。
4. 每個分頁的分組、排序、甘特圖日期、Type 欄。分頁有 13 個，一次帶一兩個。
5. 每個分頁設好後存成大家的預設。

這些設定你檢查不到。使用者說做好了，就說「依你說的記下了」，不要說「已確認」。

### 7. 步驟 ⑧：範例資料（使用者要的話）

先 `python -X utf8 seed_demo.py --dry-run`，把報告講給他聽，他說可以再 `python -X utf8 seed_demo.py`。清除用 `python -X utf8 seed_demo.py --clear`，只把範例移出看板並關閉，不會刪除。清除之前先問他，也告訴他：清掉的範例之後再跑也不會放回看板；要重放一份，得由他自己先在 GitHub 上把它們刪掉（你不刪，見規則 6）。

### 8. 步驟 ⑨：說明書

HTML 的內容照使用者的團隊修改。說明書裡連到看板的網址寫著 `projects/1`：真跑之後，照報告裡看板的編號 `#N`，把所有的 `projects/1` 換成 `projects/N`（N 是 1 就不用改）。請他用瀏覽器列印成 `guide/kanban-guide.pdf`，你再跑 `python -X utf8 -m pytest tests/test_guide.py -q`。已經真跑過、才換新版 PDF 的話：先不帶旗標試跑，確認「跟來源檔不同」只出現在 `docs/kanban-guide.pdf` 那一行，照規則 2 問過使用者，才加 `--update-files`。

### 9. 步驟 ⑩：讓成員用起來

照最後一節向使用者說明。

## 指令與環境

- 所有程式都在有 `kanban_setup.py` 的這一層資料夾裡跑。
- Windows 的 Python 指令一律加 `-X utf8`。macOS、Linux 用 `python3`，`-X utf8` 可加可不加。
- 登入資料夾預設是 `~/.config/gh-your-org`。使用者放在別處的話，你跑程式的視窗裡要設 `KANBAN_GH_CONFIG_DIR` 指到那個資料夾。環境變數不會從使用者的視窗帶到你的視窗，要在你自己的視窗設：
  - Git Bash、macOS、Linux：`KANBAN_GH_CONFIG_DIR="$HOME/.config/gh-board" python -X utf8 kanban_setup.py --dry-run`
  - PowerShell：`$env:KANBAN_GH_CONFIG_DIR = "$HOME\.config\gh-board"; python -X utf8 kanban_setup.py --dry-run`
- 在 Git Bash 裡自己下 `gh api`，路徑開頭不要加 `/`（例：`gh api repos/你的組織名稱/tasks`），不然 Git Bash 會把它當成檔案路徑改掉。程式自己呼叫 gh，不受影響。
- 把輸出存成檔案時，PowerShell 的 `>` 會存成別的編碼，中文會壞掉。要存檔就用你的寫檔工具。
- 寫進 `tasks` 的檔案，作者用登入帳號的 GitHub noreply 信箱，個人 email 不會出現在 commit 紀錄裡。

## 建好之後：同事的 AI 怎麼用 `tasks` 的 `AGENTS.md`

這個資料夾的 `AGENTS.md`（你正在讀的這份）只管建置，程式不會把它放進 `tasks`。同事每天用的是另一份：

- 程式會把 `templates/tasks-AGENTS.md` 與 `templates/tasks-CLAUDE.md` 填入組織名稱等設定之後，放進 `tasks` 這個 repo 的最上層，變成 `tasks/AGENTS.md` 與 `tasks/CLAUDE.md`。這份手冊寫了怎麼開工作項目、更新進度、改狀態、關閉與取消，每一段附 `gh` 指令。程式也會把 `templates/skill/kanban-progress/SKILL.md` 放進 `tasks/skills/kanban-progress/SKILL.md`：這是同事要裝的 skill（放在同事電腦上的一份說明檔），只叫 AI 先讀這份手冊。
- 同事的 AI 在 `tasks` 的資料夾裡工作時，會自動讀到它。不在那個資料夾時，靠 `tasks` 的 README「交給 AI」那一段，分兩種：
  - 用 Claude Code 或 Codex 的同事，裝一次 skill `kanban-progress`，裝好之後開一個新的對話，AI 就會先讀手冊再動手。裝法有兩種，那一段都寫好了：方法一，先登入 `gh`（見下一點），再把那一段裡「方法一」底下的那一句話交給自己的 AI，請它代裝；方法二，自己從 `tasks` 下載 `skills/kanban-progress/SKILL.md`，放進 `~/.claude/skills/kanban-progress/`（Claude Code）或 `~/.codex/skills/kanban-progress/`（Codex）。
  - 用其他 AI 工具的同事，把那一段的另一句話放進自己 AI 的個人設定（每個對話都會自動帶上的那份指示，各工具放的位置不同），AI 就會先用 `gh api repos/你的組織名稱/tasks/contents/AGENTS.md -H "Accept: application/vnd.github.raw"` 讀手冊，再動手。
- 每位同事用自己的 GitHub 帳號登入 `gh`，權限要有 `repo`、`project`、`read:org`；少了 `project` 就跑 `gh auth refresh -s project`。不借用別人的登入，看板上才看得出是誰改的。這是同事自己平常的 gh 登入，跟建置用的專屬登入是兩回事。
- 收尾時，把上面幾點跟使用者說明，請他把「交給 AI」那一段（Claude Code、Codex 裝 skill 的方法，和其他 AI 工具用的那一句話）與說明書（`tasks` 裡的 `docs/kanban-guide.pdf`）轉給每位成員。
- 想改手冊的規則（欄位、狀態、格式），改 `templates/tasks-AGENTS.md`，再用 `--update-files` 重跑，照規則 2 先試跑、先問使用者。手冊、`templates/tasks-README.md` 與說明書三處的說法要一致，`tests/test_guide.py` 會檢查其中一部分。skill 不要加自己的規則：它只叫 AI 先讀手冊，手冊是唯一的正本，`tests/test_skill.py` 會檢查 skill 的內文有沒有出現手冊的進度留言開頭、`### 近況` 標題與狀態名稱。
