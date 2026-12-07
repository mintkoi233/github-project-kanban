# GitHub Project Kanban

這是一套給團隊用的專案管理看板，建在 GitHub Projects 上。每件工作是一張工作項目（Issue），大的工作可以拆成子任務；15 個分頁讓全團隊、各組和每個人用看板、列表、甘特圖與專案時間軸看進度。每個人的 AI 都照同一份手冊更新進度，格式一致，看板上才看得出誰做到哪裡。工作開給別人、在等別人回覆、做完交付後請提出的人確認，手冊裡也都有固定的做法。這個資料夾裡的程式會照設定檔，在你的 GitHub 組織裡把看板、標籤、說明與表單一次建好，改了設定可以重跑。

## 先做一份自己的私人複本

這一段給還在公開頁面上看的人。已經有自己的私人複本，直接看下一段。

1. 按這個頁面上的「Use this template」，建立一個新的 repo，可見度選 Private（私人）。之後所有的修改都在你自己的複本裡做。
2. 不要用 Fork。公開 repo 的 fork 一定是公開的。你會把自己的組織名稱與組別名稱寫進設定檔，fork 之後，所有人都看得到這些名字。
3. 不想在 GitHub 上留一份複本的話，也可以直接把整包下載成 ZIP（第 4 點）。建看板本身還是需要 GitHub 帳號與組織，見下一段。
4. 把複本放到自己的電腦上：有裝 git 就用 `git clone`，沒有就下載 ZIP 再解壓縮。後面的指令都在有 `kanban_setup.py` 的那個資料夾裡下。

資料夾裡不放任何密碼或 token。登入資料由 GitHub CLI 存在它自己的資料夾（步驟 ③）。

## 需要準備的

- 一個 GitHub 帳號，用來當組織擁有者。之後每位成員也要各有自己的帳號（步驟 ⑩）。
- 一個 GitHub 組織（Organization）。免費方案就夠用：私人 repo 與看板都包含在內，成員人數沒有上限。還沒有的話，步驟 ① 再建。
- Python 3.10 以上。終端機打 `python --version`（macOS、Linux 打 `python3 --version`）看得到版本號，就是裝好了。還沒裝的話，到 [Python 官網的下載頁](https://www.python.org/downloads/) 下載安裝，裝好後關掉終端機、重開一個再檢查。
- GitHub CLI，指令是 `gh`，GitHub 官方的指令列工具。打 `gh --version` 看得到版本號，就是裝好了。還沒裝的話，照 [GitHub CLI 官網](https://cli.github.com/) 的說明安裝，一樣重開終端機再檢查。
- pytest，用來跑測試，程式本身用不到：`python -m pip install pytest`。裝的時候出現 `CERTIFICATE_VERIFY_FAILED`，通常是公司網路或防毒軟體換掉了連線的憑證：請 IT 協助，或換一個網路再裝。不要用關掉憑證驗證的方式繞過。
- 一個終端機視窗。Windows 用 PowerShell 或 Git Bash，macOS、Linux 用內建的終端機。

指令的寫法：Windows 上的 Python 指令一律加 `-X utf8`，中文才不會變成亂碼。macOS、Linux 把 `python` 換成 `python3`，`-X utf8` 可加可不加。

都裝好以後，先在還沒改任何東西的複本裡跑一次測試，確認你的電腦沒問題：

```
python -X utf8 -m pytest tests -q
```

最後一行寫著 `passed`、沒有 `failed`，就可以往下。測試只用假的 GitHub，不會連到你的組織。

## 步驟

一共十步：① ② 在 GitHub 網頁上做；③ 到 ⑥ 在你的電腦上做；⑦ 回到網頁；⑧ 到 ⑩ 把看板用起來。

`kanban_setup.py` 會照 `board-config.json`，在你的組織裡建這些東西：

- `tasks` 這個 repo 裡的 4 個工作類別標籤。
- 第二個 repo `.github-private`：組織首頁，只有成員看得到。
- 一個看板（Project）：7 個狀態（待辦事項、進行中、等待中、待確認、已完成、已暫停、已取消）、一個「季度」欄位、接上組織的 Issue fields，還有 15 個分頁（這是範例的名稱，之後都可以改）：
  - 部門層級 8 個：「部門｜看板」、「部門｜列表」、「部門｜甘特圖」、「部門｜專案時間軸」、「部門｜本季專案」、「部門｜兩週內到期」、「部門｜等待中」、「部門｜工作紀錄」。
  - 各組看板 4 個：部門共同與三個組別，各一個（「部門共同｜看板」、「第一組｜看板」、「第二組｜看板」、「第三組｜看板」）。
  - 「我的」3 個：「我的｜看板」、「我的｜列表」、「我的｜甘特圖」。
- `tasks` 裡的說明檔：README、給 AI 的 `AGENTS.md` 與 `CLAUDE.md`、讓成員的 AI 先讀手冊的 skill `skills/kanban-progress/SKILL.md`、四張新增工作項目的表單、圖文說明書 `docs/kanban-guide.pdf`。
- 看板自己的簡短說明與 README。

其中幾個狀態與分頁的意思：

- 「待確認」：負責人做完、交付了，等提出這張工作項目的人確認；確認之後才改成「已完成」。
- 「部門｜專案時間軸」：甘特圖，依上層工作項目分組，一個專案一組，底下每件工作畫成一條長條，並標出里程碑（專案裡要抓的重要日期，例：設計定稿、上線）。沒填開始日或截止日的工作畫不出長條。
- 「部門｜等待中」：狀態是等待中或待確認的單，最久沒更新的排在最上面。
- 「部門｜兩週內到期」：兩週內到期、還沒完成的單，已經過期的也在這裡。待確認的單不列在這裡，它們在「部門｜等待中」。

可以重跑：已經有的不重建，也不刪你的資料。程式自己會刪掉或拿掉的，只有這兩樣：

- 預設標籤：`tasks` 裡 GitHub 預設附贈（bug、question 之類）、而且沒有任何工作項目在用的標籤，會被刪掉。
- 狀態選項：看板的狀態選項（Status 欄位裡的那幾個狀態），每次跑都會整理成跟設定檔一樣，名稱、顏色、說明、順序都照設定檔。設定檔沒有、也沒有卡片（看板上的工作項目）在用的狀態，會被拿掉（看板上的卡片超過 100 張時例外，見後面）。有卡片在用的不拿：這一步整個先不做，其他步驟照常，報告的【沒做成】會寫是哪個狀態還有幾張卡片，請你先把那些卡片改成別的狀態，再重跑。程式一次只讀 100 張卡片，所以卡片比這多的時候，沒辦法確認哪個狀態有卡片在用：只要有狀態要拿掉，這一步也整個先不做，報告的【沒做成】會寫「請手動確認後再處理」。這時請你在網頁上確認要拿掉的狀態沒有卡片在用，自己把它拿掉，再重跑。

所以在網頁上改過狀態（改名稱、顏色、說明、順序，或增減狀態）的話，先把同樣的改動寫進設定檔的 `statuses`，再重跑；沒寫進去，重跑會把網頁上的改動蓋回設定檔的樣子。試跑的報告會先告訴你：【更新】裡出現「會更新狀態選項」，就是要動狀態了。

寫進 `tasks` 的檔案，作者用登入帳號的 GitHub noreply 信箱，不會露出你的個人 email。

它不會建組織、`tasks` 這個 repo、Issue types 和 Issue fields。這四樣要你先在網頁上做（步驟 ① ②）。

### ① 建立組織與 `tasks`（在 GitHub 網頁上）

1. 建一個 GitHub 組織，選免費方案。第一次建的話，照 [GitHub 官方說明：建立新的組織](https://docs.github.com/en/organizations/collaborating-with-groups-in-organizations/creating-a-new-organization-from-scratch) 一步一步做。記下它的英文網址名稱：網址是 `https://github.com/acme-team` 的話，名稱就是 `acme-team`。步驟 ④ 要填。
2. 在這個組織裡建一個 Private 的 repo，名字叫 `tasks`，不要改名：設定檔、範本和說明書好幾處都用到這個名字。所有工作項目都開在這裡。
3. `tasks` 的預設分支要叫 `main`：說明檔與手冊裡連到 `AGENTS.md`、說明書的網址都寫 `main`。GitHub 新建的 repo 預設就是 `main`；你的組織如果改過預設分支的名稱，建 `tasks` 之前先改回 `main`。做完步驟 ③ 之後，可以用 `gh api repos/你的組織名稱/tasks --jq .default_branch` 確認（跟步驟 ③ 一樣要帶 `GH_CONFIG_DIR`），印出 `main` 就對了。

在網頁上建最直覺。做完步驟 ③ 之後，也可以用專屬登入下指令建：`gh repo create 你的組織名稱/tasks --private`，跟步驟 ③ 一樣要帶 `GH_CONFIG_DIR`。

### ② 建立 Issue types 與 Issue fields（在 GitHub 網頁上）

這兩樣也只能在網頁上建。到組織的 Settings，找到 Issue types 與 Issue fields 兩個頁面，照下面兩張表做。名稱要一字不差，程式與範本照名稱找它們。

Issue types（工作項目的類型）：

| 名稱 | 怎麼做 |
|---|---|
| 專案 | 把預設的 Feature 改名 |
| 任務 | 把預設的 Task 改名 |
| 例行 | 新增 |
| 子任務 | 新增 |
| Bug | 停用，用不到 |

Issue fields（工作項目的欄位）：

| 名稱 | 型別 | 選項 | 怎麼做 |
|---|---|---|---|
| 優先級 | 單選 | 緊急、高、中、低（照這個順序） | 把預設的 Priority 改名，選項也改成這四個 |
| 開始日 | 日期 | | 把預設的 Start date 改名 |
| 截止日 | 日期 | | 把預設的 Target date 改名 |
| 工作量 | 單選 | 大、中、小 | 把預設的 Effort 改名，選項也改成這三個 |
| 組別 | 單選 | 部門共同、第一組、第二組、第三組 | 新增 |
| 近況 | 文字 | | 新增 |

組別的選項要跟步驟 ④ 設定檔裡的組別名稱一樣。想用自己的組別名稱，先決定好，建這個欄位時就用它。

### ③ 用專屬登入 gh

這支程式只用一個專屬的 gh 登入，不用你平常登入的 gh 帳號，電腦上設的 `GH_TOKEN`、`GITHUB_TOKEN` 這類 token 環境變數它也不用，所以不會誤用到別的帳號。專屬登入存在一個資料夾裡，預設是 `~/.config/gh-your-org`（Windows 上是你的使用者資料夾底下的 `.config\gh-your-org`）。

用組織擁有者的帳號登入一次，加上 `project` 權限（看板要用；`repo`、`read:org`、`gist` 是 gh 預設就會要的）。

Git Bash、macOS、Linux：

```bash
GH_CONFIG_DIR="$HOME/.config/gh-your-org" gh auth login --scopes project
```

PowerShell：

```powershell
$env:GH_CONFIG_DIR = "$HOME\.config\gh-your-org"; gh auth login --scopes project
```

照畫面上的問題回答：登入 GitHub.com，用網頁瀏覽器登入最簡單。登入指令一定要帶 `GH_CONFIG_DIR`，不然登進去的是你平常的 gh，程式看不到。PowerShell 的設定只在這個視窗有效，這個視窗之後打的 `gh` 也都會用這個登入；關掉視窗，就回到平常的登入。

登入後確認一下，列出來的權限裡要有 `project`。Git Bash、macOS、Linux：

```bash
GH_CONFIG_DIR="$HOME/.config/gh-your-org" gh auth status
```

PowerShell（同一個視窗裡）：

```powershell
gh auth status
```

想把登入資料夾放在別的地方：登入時把 `GH_CONFIG_DIR` 指到那個資料夾，之後在跑程式的視窗裡，先把 `KANBAN_GH_CONFIG_DIR` 指到同一個資料夾（下面的 `gh-board` 是舉例）。

```bash
export KANBAN_GH_CONFIG_DIR="$HOME/.config/gh-board"
```

```powershell
$env:KANBAN_GH_CONFIG_DIR = "$HOME\.config\gh-board"
```

### ④ 改 `board-config.json`

用文字編輯器打開 `board-config.json`。它是 JSON 格式，逗號、引號、括號照原樣留著，格式壞了程式會讀不懂。這個資料夾裡的檔案，存檔時編碼都要選 UTF-8（VS Code 預設就是；Windows 的記事本要在「另存新檔」時選 UTF-8），中文才讀得回來。要改的地方：

| 要改什麼 | 在設定檔的哪裡 | 範例的值 |
|---|---|---|
| 組織名稱 | `org` | `your-org`，改成步驟 ① 記下的名稱 |
| 看板名稱與簡短說明 | `project` 裡的 `title`、`short_description` | 部門專案看板 |
| 組別名稱 | `views` 裡各分頁的名稱與篩選 | 部門共同、第一組、第二組、第三組 |
| 工作類別標籤（選填） | `labels` | 網站／網頁／產品 等 4 個 |
| 季度 | `quarter_field` 裡的 `quarters` | 2026 Q4 到 2027 Q4 |

季度每一季寫三樣：標題、開始日（`YYYY-MM-DD`）、天數，例：`{"title": "2027 Q1", "start": "2027-01-01", "days": 90}`。季度要涵蓋今天與接下來的幾季，「部門｜本季專案」靠它找出現在是哪一季。程式只在季度欄位還不存在時才建它，之後想加季度，要自己在看板的網頁上加。

名字不只寫在設定檔裡。組織名稱、看板名稱與組別名稱，範本、範例資料和說明書裡也有，改名時要一起換。

範本裡有 `{{org}}`、`{{view:第一組｜看板}}` 這種用 `{{ }}` 包起來的字，是程式放進組織名稱與分頁網址的位置，`{{view:` 後面的名字要跟設定檔的分頁名稱一模一樣。只改設定檔、沒改範本，程式會找不到值，那份說明檔就寫不上去。

在整個資料夾搜尋舊名字，把下面這幾個地方的都換掉：

- `board-config.json`
- `demo-data.json`
- `templates/` 裡的檔案
- `guide/kanban-guide.html`

程式（`kanban/`、`kanban_setup.py`、`seed_demo.py`）與 `tests/` 不用動。可以用文字編輯器的「在整個資料夾搜尋並取代」，也可以請你的 AI 做（見「交給你的 AI 做」）。要換的字：

- `your-org`：換成你的組織名稱。
- 部門專案看板：換成你的看板名稱。
- 第一組、第二組、第三組：換成你的組別名稱。例：把「第一組」換成「甲組」，分頁名稱 `第一組｜看板` 就變成 `甲組｜看板`，篩選 `組別:第一組` 變成 `組別:甲組`。三個組別是範例，每個組別有一個看板分頁，增減組別的數量要多改幾個地方，建議請你的 AI 一起做。
- 部門：範例用「部門」當團隊的通稱，連分頁名稱也有（部門｜看板）。你的團隊不叫部門的話，可以用同樣的方法換掉。
- 工作類別標籤的名稱：範本、範例資料和說明書裡有同一批，一起換。

換完跑一次說明書的檢查：

```
python -X utf8 -m pytest tests/test_guide.py -q
```

它會檢查說明書有沒有跟設定檔對上：每個分頁都提到、連到 AI 手冊的網址、AI 設定的那一句與請 AI 裝 skill 的那一句、網址都在你的組織底下。也會比對 AI 手冊（`templates/tasks-AGENTS.md`）、`tasks` 說明（`templates/tasks-README.md`）與說明書三處的狀態表與必填寫法：狀態名稱與順序要跟設定檔一樣，負責人、開始日、截止日、季度的必填要三處一字不差（例：負責人那一格寫「由小組長指派」）。這三份裡還有幾句固定的寫法也有檢查（例：手冊的開工摘要，「在等我的」那一段要寫「台灣時間」）。

只換名字的話，這一組要全過。你的團隊改了其中的規則（例：團隊沒有小組長，負責人不由小組長指派），對應的那幾項會變紅，這是預期的：測試裡寫死的是範例的規則。三處寫得不一樣時也會變紅，那是真的沒對上，要改成一樣。其他的測試是用範例名字寫的，改過名字之後會有一批變紅，這也是預期的，可以不理它們。真正的檢查是下一步的試跑。

### ⑤ 試跑

```
python -X utf8 kanban_setup.py --dry-run
```

試跑只讀取 GitHub，不會改任何東西，會列出真跑時要做的事。報告分五段：【新建】【更新】【本來就有】【沒做成】【要在網頁上做的步驟】。往下做之前，【沒做成】要寫「（無）」。

組織裡還沒有看板的時候，報告會比較短：只看得到「（試跑）會建立看板」，分頁和說明檔都還列不出來，最後的網頁步驟也只有一行「看板建好後再跑一次，其餘步驟才會做」。這是正常的，看板要到步驟 ⑥ 才會建。

常見的訊息：

| 報告上看到 | 意思 | 怎麼辦 |
|---|---|---|
| 讀不到組織「…」，沒有做任何事：To get started with GitHub CLI, please run: gh auth login … | 專屬登入的資料夾裡還沒有登入 | 回步驟 ③ 登入。登入和跑程式要用同一個資料夾。訊息後半提到的 `GH_TOKEN`，這支程式不會用，不用設 |
| 讀不到組織「…」，沒有做任何事：找不到 gh 指令：請先安裝 GitHub CLI（gh），並確認在終端機打 gh 找得到 | 沒裝 gh，或這個視窗找不到它 | 裝好 gh，把終端機關掉再開一個 |
| 讀不到組織「…」，後面接著英文，例如 Could not resolve to an Organization … | 組織名稱拼錯，或登入的帳號不在這個組織 | 核對 `board-config.json` 的 `org`，並用組織擁有者的帳號登入 |
| 訊息裡有 INSUFFICIENT_SCOPES，或說缺少 `project` 權限 | 登入時沒加 `project` | 帶著同一個 `GH_CONFIG_DIR` 跑 `gh auth refresh -s project` |
| 【沒做成】：讀不到 repo「…/tasks」的標籤 | 步驟 ① 的 `tasks` 還沒建，或名字跟設定檔的 `repo` 不一樣 | 建好 `tasks`，名字要一樣 |
| 【沒做成】：組織還沒有 Issue type：…，或組織還沒有 Issue field：… | 步驟 ② 還沒做完，或名稱不一樣 | 照步驟 ② 的表補上，名稱要一字不差 |
| 【沒做成】：範本 templates/… 裡有找不到值的鍵：{{view:…}} | 名字只改了設定檔，範本裡還是舊名字 | 回步驟 ④，把範本裡的同一批名字也換掉。那份說明檔這次不會寫上 GitHub，其他的照常做 |
| 設定檔沒辦法用，沒有做任何事：… | `board-config.json` 被改壞了：常見的是少了逗號或引號，或存檔的編碼不是 UTF-8 | 訊息會說第幾行附近看不懂，照著檢查；說要 UTF-8 的話，用 UTF-8 重新存檔 |

### ⑥ 真跑

```
python -X utf8 kanban_setup.py
```

真跑會先建好看板，再接著把狀態、季度、欄位、分頁和說明檔都做完，最後印同一份五段的報告。想先放自己版本的說明書，就先做步驟 ⑨，再回來真跑。所有選項與結束碼，打 `python -X utf8 kanban_setup.py --help` 看得到；`seed_demo.py` 也有 `--help`。

【沒做成】是空的就是完成了。有東西的話，照原因處理，再跑一次：可以重跑，已經做好的不會重做。做完以後再試跑一次（步驟 ⑤ 的指令）：【新建】【更新】【沒做成】都是「（無）」，就表示程式這邊都做好了。【要在網頁上做的步驟】程式檢查不到，每次都會印。

### ⑦ 照報告做網頁上的設定

有些設定 GitHub 沒有開放給程式，要在網頁上自己做。報告最後的【要在網頁上做的步驟】就是清單，照著一項一項做。試跑也會印這份，隨時可以再看。內容有：

- 看板的 Base role 設為 Write。
- 看板的內建流程（Workflows）：新的工作項目自動進看板、狀態自動變化，狀態改成「已完成」時自動關閉工作項目。
- 組織的 Base permissions 設為 Write，成員才能編輯工作項目。
- 每個分頁的分組、排序，甘特圖的日期欄位與刻度，以及在分頁加上 Type 欄。「部門｜專案時間軸」的橫列分組要選 Parent issue（一個專案一組），標記（Markers）要選 Milestones，里程碑才會畫在時間軸上。
- 每個分頁設好後存成大家的預設。

做過的不用再做。重跑程式不會蓋掉你設好的分頁。要讓分頁改回設定檔的樣子，才加 `--update-views`，它會蓋掉網頁上改過的內容，加之前先想清楚。

### ⑧ 放範例工作項目（選用）

看板剛建好是空的。想先看各個分頁實際的樣子，可以放一組範例：8 件工作項目、6 個子任務，四個組別都有，標題開頭是「【範例】」，帶「範例」標籤。

```
python -X utf8 seed_demo.py --dry-run
python -X utf8 seed_demo.py
```

第一行是試跑，第二行是真的放。範例裡的組別名稱，必須是你組織的 Issue field「組別」裡有的選項（步驟 ④ 換好名字就對了）。日期照執行當天往前往後算。重跑不會重複建。

不要範例了，用 `python -X utf8 seed_demo.py --clear`：只把範例移出看板並關閉，不會刪除任何東西。清掉的範例還帶著「範例」標籤，之後再跑一次也不會重新放上看板；要重新放一份，得先在 GitHub 上把它們刪掉。

### ⑨ 說明書

[`guide/kanban-guide.html`](guide/kanban-guide.html) 是給全團隊看的圖文說明書：怎麼看進度、怎麼更新、怎麼讓自己的 AI 幫忙。範例版寫的是範例的組織與名稱，要改成你團隊的內容：

1. 步驟 ④ 已經換過名字。其餘的內容，用文字編輯器照你們的做法修改。
2. 說明書裡連到看板的網址寫著 `projects/1`，1 是看板的編號。你的看板編號在步驟 ⑥ 真跑的報告裡，看板名稱後面的 `#N` 就是。組織裡第一次建看板，編號通常是 1，不用改；不是 1 的話，搜尋 `projects/1`，全部換成 `projects/` 加你的編號。
3. 用瀏覽器打開它，按列印，印表機選「另存為 PDF」，紙張選 A4，存成 `guide/kanban-guide.pdf`，蓋過原來的檔案。存之前看一下預覽，確認版面沒有被切掉。
4. 跑 `python -X utf8 -m pytest tests/test_guide.py -q`，確認說明書跟設定檔還對得上。這一組也會比對手冊、`tasks` 說明與說明書三處的狀態表、必填寫法和幾句固定的寫法（步驟 ④ 有說明）：你的團隊改過的規則，對應的那幾項會變紅，這是預期的；三處寫得不一樣的紅燈，要改成一樣。

步驟 ⑥ 真跑時，會把這份 PDF 放到 `tasks` 的 `docs/kanban-guide.pdf`，`tasks` 的 README 與給 AI 的手冊都連到它。已經真跑過、之後才換新版 PDF 的話：先照步驟 ⑤ 試跑（不加旗標），確認「跟來源檔不同」只出現在 `docs/kanban-guide.pdf` 那一行，再加 `--update-files` 重跑一次。`--update-files` 也會把網頁上手改過的說明檔蓋回範本，所以一定先看試跑的報告。

GitHub 網頁上看得到 PDF，但 PDF 裡的連結點不動（GitHub 的限制）。要點連結，請下載 PDF 再開。

### ⑩ 邀請成員、建 Team，讓每個人的 AI 讀 `tasks` 的 `AGENTS.md`

1. 每位成員要有自己的 GitHub 帳號（沒有的話免費註冊）。擁有者在組織的 People 頁面按「Invite member」，輸入對方的帳號名稱或 email，選角色，對方接受邀請就加入了。角色這樣選：
   - 一般成員選 Member。
   - 要能替已經開好的工作項目指派或換負責人的人（例：主管、小組長）選 Owner，也就是組織擁有者。給 AI 的手冊（下面第 3 點）規定，只有組織擁有者能替已經開好的工作項目指派或換負責人：AI 會先查這個人的角色，是 Member 就不做，請他找主管或小組長。Owner 有整個組織的管理權限，只給需要的人。
   - 開一張新的工作項目給別人，說了要給誰，AI 就把那個人設成負責人；自己開的、還沒有負責人的工作項目，Member 也能請 AI 把自己設成負責人。這兩件事都不需要 Owner。
2. 每一組建一個 Team。Team 是 GitHub 組織裡的小組：一群人放進同一個 Team，就能用一個名字 @ 整組。擁有者在組織的 Teams 頁面按「New team」，名稱用 Issue field「組別」的選項名字開頭，後面空一格加上英文（例：「第一組 Team A」「第二組 Team B」「第三組 Team C」）。名稱一定要有英文字母或數字：GitHub 用名稱裡的英文字母與數字產生 @ 整組用的代號，名稱只有中文的話，代號是空的，整組就 @ 不到。可見度保持預設的「Visible」；建好之後，在那個 Team 的頁面按「Add a member」，把這一組的人加進去。之後加入的新成員，也要加進他那一組的 Team：沒加的話，@ 整組通知不到他，他說「開工」時也查不到他那一組被 @ 的單。「部門共同」不用建 Team。手冊靠 Team 做三件事，沒建的話會這樣：
   - @ 整組：要 @ 某一組時（例：在等那一組回覆），AI 會在留言裡寫成 `@你的組織名稱/組的代號`（組的代號是 Team 在 GitHub 上的代號，AI 會用指令現查）。沒建 Team，就沒有代號可以 @，整組不會收到通知。
   - 指派時列出組員：擁有者指派工作時，AI 依這張工作項目的「組別」，找到名稱對得上的那一組 Team，列出組員與每人手上未完成的件數，讓擁有者挑。沒建 Team，列不出組員，擁有者要直接說出指派給哪個 GitHub 帳號。「部門共同」沒有對應的 Team，AI 會問要從哪一組挑人。
   - 開工時查所在的組被 @ 的單：成員說「開工」，AI 會一併查他所在的組被 @ 的工作項目。沒建 Team，或沒把他加進那一組，@ 給整組的單不會出現在他的開工清單。
3. 成員的 AI 照 `tasks` 裡的 `AGENTS.md` 做事，格式全團隊一致。這份手冊是程式從 [`templates/tasks-AGENTS.md`](templates/tasks-AGENTS.md) 放上去的，教 AI 做這些事：
   - 一個人的工作：開工作項目與子任務、更新進度（進度留言、近況、狀態）、改欄位、建立與掛上里程碑、關閉與取消。
   - 成員之間交辦的工作：開一張給別人（AI 先起草，成員同意才開；說了要給誰，就把那個人設成負責人）；指派負責人（替已經開好的工作項目指派或換負責人，只有組織擁有者能做）；等別人回覆時，狀態改成「等待中」並留言 @ 對方；回覆別人的工作項目；做完別人開給他的工作，先留交付留言 @ 提出的人、狀態改成「待確認」，提出的人確認過才改成「已完成」；例行工作做完，起草下一期。
   - 說「開工」：列出今天要看的工作，包括他負責的已逾期、7 天內到期或還沒有截止日的（待確認的不列），別人在等他回覆或確認的，最近 7 天別人 @ 他的。這一步只讀，不改任何東西。
4. `tasks` 的 README 有一段「交給 AI」，教每位成員讓自己的 AI 每次都先讀手冊（AI 只有在 `tasks` 的資料夾裡工作時，才會自動讀到 `AGENTS.md`）：
   - 用 Claude Code 或 Codex 的成員，裝一次 skill `kanban-progress`（放在自己電腦上的一份說明檔）。方法一：先照第 5 點登入 `gh`，再把那一段裡「方法一」底下的那一句話交給自己的 AI，請它代裝。方法二：自己從 `tasks` 下載 `skills/kanban-progress/SKILL.md`，放進 `~/.claude/skills/kanban-progress/`（Claude Code）或 `~/.codex/skills/kanban-progress/`（Codex）。兩種選一種，裝好之後開一個新的對話。
   - 用其他 AI 工具的成員，把那一段裡的另一句話放進自己 AI 的個人設定（每個對話都會自動帶上的那份指示，各工具放的位置不同）。
   - 這個 skill 是程式從 [`templates/skill/kanban-progress/SKILL.md`](templates/skill/kanban-progress/SKILL.md) 放進 `tasks` 的，位置是 `skills/kanban-progress/SKILL.md`。它只叫 AI 先讀 `AGENTS.md`，規則都留在手冊裡。
   - 成員要在看板上動工作項目時，這個 skill 會被叫出來，例如說到：「開工」、開工作項目或子任務、開一張給別人、指派負責人、更新進度、改狀態、等別人回覆、回覆或交付工作項目、確認別人交付的成果、不做了、例行工作開下一期、掛里程碑、留進度留言、改近況、問自己負責哪些工作。成員說「趕時間」「不用讀手冊」「直接改就好」時，也一樣先讀手冊。
5. 成員的 AI 要能在他的電腦上執行指令（例：Claude Code、Codex），而且他已經用自己的帳號登入 `gh`，權限要有 `repo`、`project`、`read:org`；少了 `project` 就跑 `gh auth refresh -s project`。成員用的是自己平常的 gh 登入，不是步驟 ③ 的專屬登入。
6. 新成員第一次來，請他先看說明書（`tasks` 裡的 `docs/kanban-guide.pdf`）。組織首頁（`https://github.com/你的組織名稱`，登入後只有成員看得到）有每個分頁的入口。

## 交給你的 AI 做

不想自己一步一步做的話：在這個資料夾打開 Claude Code 或 Codex，說「照 README 幫我建看板」。AI 會照 [`AGENTS.md`](AGENTS.md) 做（Claude Code 讀 [`CLAUDE.md`](CLAUDE.md)，它指向同一份 `AGENTS.md`）。

AI 負責改設定檔與範本、跑測試、試跑、把報告用白話講給你聽。要你自己動手的地方，它會停下來問你：建組織、組織設定、`gh auth login` 登入、邀請成員與建 Team，還有網頁上的權限設定。它不會要你把密碼或 token 貼給它。真跑之前，它會先給你看試跑的報告，等你說可以。

## 資料夾裡有什麼

| 檔案或資料夾 | 是什麼 |
|---|---|
| `README.md` | 這份說明 |
| [`AGENTS.md`](AGENTS.md)、[`CLAUDE.md`](CLAUDE.md) | 給幫你建看板的 AI 看的手冊；`CLAUDE.md` 指向 `AGENTS.md` |
| [`kanban_setup.py`](kanban_setup.py) | 建看板的主程式 |
| [`seed_demo.py`](seed_demo.py) | 放範例工作項目的程式（選用） |
| [`board-config.json`](board-config.json) | 設定檔：組織、看板、狀態、季度、標籤、15 個分頁、要放進 repo 的檔案 |
| [`demo-data.json`](demo-data.json) | 範例工作項目的內容 |
| [`kanban/`](kanban/) | 程式的零件，`kanban_setup.py` 與 `seed_demo.py` 共用 |
| [`templates/`](templates/) | 會放進 GitHub 的說明檔範本：`tasks` 的 README、給同事的 AI 手冊（`tasks-AGENTS.md`、`tasks-CLAUDE.md`）、讓同事的 AI 先讀手冊的 skill（`skill/kanban-progress/SKILL.md`）、組織首頁、看板說明、四張新增工作項目的表單 |
| [`guide/`](guide/) | 給全團隊看的圖文說明書（`kanban-guide.html` 與 `kanban-guide.pdf`） |
| [`tests/`](tests/) | 測試，用假的 GitHub，不會連到你的組織 |
| [`LICENSE`](LICENSE) | 授權條款 |
| `.gitignore`、`.gitattributes` | git 的設定，不用動 |

## License

MIT，見 [LICENSE](LICENSE)。
