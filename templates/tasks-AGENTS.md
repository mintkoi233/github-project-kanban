# 部門工作項目庫：給 AI 的操作手冊

> 這份寫給部門每位同事的 AI。要在這裡開工作項目、更新進度、改狀態時，照這份做；全部門的 AI 都照同一份，看板上的格式才會一致。同事本人手動更新時也照這份。
> 遇到不知道怎麼處理的情況，先翻第 13 節「常見問題」。
> 給人看的圖文使用說明在 [docs/kanban-guide.pdf](https://github.com/{{org}}/{{repo}}/blob/main/docs/kanban-guide.pdf)：同事問怎麼用看板時，請他先看這份。

## 目錄

1. 開工前確認
2. 這裡有什麼：類型、欄位、分頁
3. 狀態
4. 每次更新做三件事
5. 指令怎麼送
6. 查代號（每次開工先跑一次）
7. 查工作項目
8. 開工作項目、開子任務
9. 改欄位：組別、優先級、日期、近況、工作量
10. 改狀態、季度
11. 留言、改內文
12. 關閉、取消、重新打開
13. 常見問題
14. 不要做的事

## 1. 開工前確認

1. **身分**：跑 `gh auth status`，確認登入的是同事本人的 GitHub 帳號。沒登入就請同事跑 `gh auth login`。權限要有 `repo`、`project`、`read:org`；少了 `project` 就跑 `gh auth refresh -s project`。不借用別人的登入：看板上看得出是誰改的。
2. **位置**：組織 `{{org}}`，工作項目庫 `{{org}}/{{repo}}`，看板「{{project_title}}」（專案 #{{project_number}}：{{project_url}}）。
3. **範圍**：只改同事自己負責的工作項目（負責人是他）。別人的工作項目，同事明確交代才動。
4. **日期**：一律用台灣時間（UTC+8）的今天。
5. **這份手冊的最新版**：你不在這個工作項目庫的資料夾裡工作時，用這一行讀：

   ```
   gh api repos/{{org}}/{{repo}}/contents/AGENTS.md -H "Accept: application/vnd.github.raw"
   ```

## 2. 這裡有什麼：類型、欄位、分頁

### 工作項目的類型（Issue type）

| 類型 | 用在 |
|---|---|
| 專案 | 跨週、有好幾個步驟的主線工作；底下開子任務 |
| 任務 | 一次做得完的單件工作 |
| 例行 | 週期性重複的工作（每週、每月） |
| 子任務 | 專案或任務底下的一個步驟，有自己的負責人與日期 |

- 組織裡的「Bug」類型已停用，不用。
- 一張工作項目只有一位負責人；多人一起做就拆子任務，每張子任務一位負責人。

### 欄位

| 欄位 | 存在哪裡 | 怎麼寫 | 格式與選項 | 必填 |
|---|---|---|---|---|
| 標題 | 工作項目 | 開的時候寫 | 做什麼＋對象，例：年終活動頁改版 | 是 |
| 類型 | 工作項目（Issue type） | 開的時候帶 | 專案／任務／例行／子任務 | 是 |
| 負責人 | 工作項目（Assignees） | 開的時候帶 | 一位 | 是 |
| 組別 | 工作項目欄位（Issue field） | 第 9 節 | 部門共同／第一組／第二組／第三組；子任務跟上層一樣 | 是 |
| 優先級 | 工作項目欄位 | 第 9 節 | 緊急／高／中／低 | 是 |
| 開始日 | 工作項目欄位 | 第 9 節 | `YYYY-MM-DD` | 專案、任務、子任務 |
| 截止日 | 工作項目欄位 | 第 9 節 | `YYYY-MM-DD`；例行工作填這一期的 | 是 |
| 近況 | 工作項目欄位 | 第 9 節 | 一句話 `MM/DD 做了什麼／接下來`，50 字內 | 開始以後 |
| 工作量 | 工作項目欄位 | 第 9 節 | 大／中／小 | 選填 |
| 狀態 | 看板欄位（Status） | 第 10 節 | 第 3 節的六種 | 是 |
| 季度 | 看板欄位（疊代） | 第 10 節 | 截止日所在的季，例：2026 Q4 | 是 |
| 工作類別 | 標籤（Labels） | 開的時候帶 | 網站／網頁／產品、數據／廣告／SEM、活動／企劃／社群、其他 | 選填 |
| 內文段落 | 工作項目內文 | 第 8、11 節 | 段落標題用 `### 段落名稱`，段落見下表 | 見下表 |
| 進度紀錄 | 留言 | 第 11 節 | 第 4 節的格式 | 開始以後 |

- 「工作項目欄位」存在工作項目本身：打開工作項目的右側就看得到，任何看板讀到的都是同一個值。
- 「看板欄位」只存在看板上，要用工作項目在看板上的項目代號來改（第 10 節）。
- 欄位有的（日期、優先級、組別）不要再寫進內文，同一件事只寫一個地方。

內文的段落（跟 `.github/ISSUE_TEMPLATE/` 的表單一樣）：

| 類型 | 段落 |
|---|---|
| 專案 | `### 背景目的`（必填）、`### 範圍與交付物`、`### 近況`（開始以後必填，最新的一行在最上面）、`### 附件` |
| 任務 | `### 背景目的`、`### 範圍與交付物`、`### 附件` |
| 例行 | `### 背景目的`、`### 週期`（必填，例：每週一）、`### 附件` |
| 子任務 | `### 背景目的`、`### 範圍與交付物` |

附件一行一個，寫成「【分類】名稱：連結」，分類例：資料彙整、廠商提供、設計稿。檔案也可以直接拖進內文或留言。

### 看板的分頁

同事問「去哪裡看」時用這張表。分頁的設定（篩選、分組、排序、欄位）不要改。

| 想看 | 分頁 |
|---|---|
| 全部門現在在做什麼 | [部門｜看板]({{view:部門｜看板}}) |
| 全部門的清單與時程 | [部門｜列表]({{view:部門｜列表}})、[部門｜甘特圖]({{view:部門｜甘特圖}}) |
| 這一季的專案 | [部門｜本季專案]({{view:部門｜本季專案}}) |
| 兩週內要交、還沒完成的 | [部門｜兩週內到期]({{view:部門｜兩週內到期}}) |
| 每個人最近更新了什麼 | [部門｜工作紀錄]({{view:部門｜工作紀錄}}) |
| 某一組 | [部門共同]({{view:部門共同｜看板}})、[第一組]({{view:第一組｜看板}})、[第二組]({{view:第二組｜看板}})、[第三組]({{view:第三組｜看板}}) |
| 自己的 | [我的｜看板]({{view:我的｜看板}})、[我的｜列表]({{view:我的｜列表}})、[我的｜甘特圖]({{view:我的｜甘特圖}}) |

「我的」三個分頁只顯示目前登入的人負責的工作項目，每個人打開看到的都是自己的。

## 3. 狀態

| 狀態 | 什麼時候用 | 自動發生的事 |
|---|---|---|
| 待辦事項 | 排好了，還沒開始 | 工作項目放上看板時，看板自動設成待辦事項 |
| 進行中 | 開始動手了 | 關閉的工作項目重新打開時，自動變成進行中 |
| 等待中 | 卡住了，在等別人回覆、審核或資料；近況寫明在等誰、等什麼 | |
| 已完成 | 做完並交付 | 狀態改成已完成，工作項目會自動關閉；直接關閉工作項目，狀態也會自動變成已完成 |
| 已暫停 | 先停下，之後可能再做；近況寫原因 | |
| 已取消 | 不做了 | 要兩步，見第 12 節 |

## 4. 每次更新做三件事

同事說「幫我更新 X 的進度」時，三件事一次做完：

1. **留一則進度留言**（格式在下面），留下歷程。
2. **改「近況」欄位**：一句話，例：`11/29 手機版 Wireframe 完成一半／下週給設計確認`。
3. **狀態有變就改狀態**；沒變就不動。

類型是「專案」的，另外更新內文的 `### 近況` 段落：新的一行寫在段落最上面，開頭寫日期，舊的往下留著。

進度留言的格式：

```
**進度更新 MM/DD**
- 做了：（這次完成了什麼，具體到看得出成果）
- 接下來：（下一步與預計時間）
- 需要協助：無
```

- 「需要協助」有就寫「要誰、幫什麼、什麼時候前」；沒有就寫「無」。
- 一則留言只寫一次更新，不把好幾天的進度擠在同一則。

## 5. 指令怎麼送

- 一律用 GitHub CLI `gh`。讀寫看板用 GraphQL：把查詢與變數寫成一個 JSON 檔，再用 `gh api graphql --input 檔名.json` 送出。這個寫法在 bash、PowerShell、命令提示字元都一樣，不用處理引號。
- JSON 檔存成 UTF-8（不要 BOM），中文才不會變亂碼。
- 範例裡的 `<…>` 換成第 6、7 節查到的代號。
- 回應裡有 `errors` 就是沒做成：照錯誤訊息查第 13 節。
- 寫入之後，用第 7 節的查詢讀回一次，確認真的改到了。
- Windows 的 Git Bash 裡，`gh api` 的路徑開頭不要加 `/`（例：`gh api repos/{{org}}/{{repo}}`）。

## 6. 查代號（每次開工先跑一次）

寫入時要用代號（ID），名稱不能直接送。存成 `lookup.json`：

```json
{
  "query": "query($org: String!, $repo: String!, $number: Int!) { viewer { login id } repository(owner: $org, name: $repo) { id labels(first: 50) { nodes { id name } } } organization(login: $org) { issueTypes(first: 25) { nodes { id name isEnabled } } issueFields(first: 50) { nodes { __typename ... on IssueFieldSingleSelect { id name options { id name } } ... on IssueFieldText { id name } ... on IssueFieldDate { id name } } } projectV2(number: $number) { id status: field(name: \"Status\") { ... on ProjectV2SingleSelectField { id options { id name } } } quarter: field(name: \"季度\") { ... on ProjectV2IterationField { id configuration { iterations { id title startDate duration } } } } } } }",
  "variables": { "org": "{{org}}", "repo": "{{repo}}", "number": {{project_number}} }
}
```

```
gh api graphql --input lookup.json
```

回應裡要記下的：

| 回應的位置 | 是什麼 | 用在 |
|---|---|---|
| `viewer.id` | 登入的人（同事本人） | 開工作項目時的負責人 |
| `repository.id` | 工作項目庫 | 開工作項目 |
| `repository.labels` | 每個標籤的代號 | 工作類別 |
| `organization.issueTypes` | 每個類型的代號 | 開工作項目 |
| `organization.issueFields` | 組別、優先級、開始日、截止日、近況、工作量的代號，單選欄位連同每個選項的代號 | 第 8、9 節 |
| `organization.projectV2.id` | 看板 | 開工作項目、第 10 節 |
| `organization.projectV2.status` | 狀態欄位與六個選項的代號 | 第 10 節 |
| `organization.projectV2.quarter` | 季度欄位與每一季的代號 | 第 10 節 |

代號不常變，同一段對話裡查一次就夠。寫入時出現「找不到」的錯誤，就重查一次。

## 7. 查工作項目

列出同事自己負責、還開著的工作項目：

```
gh issue list -R {{org}}/{{repo}} --assignee "@me" --state open --limit 100
```

看一張工作項目的完整現況（代號、看板上的項目代號、狀態、季度、欄位值、子任務）。存成 `issue.json`，`number` 換成工作項目的編號：

```json
{
  "query": "query($org: String!, $repo: String!, $number: Int!) { repository(owner: $org, name: $repo) { issue(number: $number) { id number title state stateReason url body issueType { name } assignees(first: 5) { nodes { login } } labels(first: 10) { nodes { name } } parent { number title } subIssues(first: 50) { nodes { number title state } } issueFieldValues(first: 20) { nodes { __typename ... on IssueFieldSingleSelectValue { name field { ... on IssueFieldSingleSelect { name } } } ... on IssueFieldTextValue { value field { ... on IssueFieldText { name } } } ... on IssueFieldDateValue { value field { ... on IssueFieldDate { name } } } } } projectItems(first: 10) { nodes { id project { number } status: fieldValueByName(name: \"Status\") { ... on ProjectV2ItemFieldSingleSelectValue { name } } quarter: fieldValueByName(name: \"季度\") { ... on ProjectV2ItemFieldIterationValue { title } } } } } } }",
  "variables": { "org": "{{org}}", "repo": "{{repo}}", "number": 2 }
}
```

```
gh api graphql --input issue.json
```

- `issue.id`：工作項目的代號（第 9、11、12 節用）。
- `projectItems` 裡 `project.number` 是 {{project_number}} 的那一筆：`id` 是它在看板上的項目代號（第 10 節用），`status`、`quarter` 是現在的狀態與季度。

## 8. 開工作項目、開子任務

一次把類型、負責人、標籤、欄位值都帶上，並直接放上看板。存成 `create.json`：

```json
{
  "query": "mutation($input: CreateIssueInput!) { createIssue(input: $input) { issue { id number url projectItems(first: 5) { nodes { id } } } } }",
  "variables": {
    "input": {
      "repositoryId": "<repository.id>",
      "title": "年終活動頁改版",
      "body": "### 背景目的\n\n為什麼做、要達成什麼\n\n### 範圍與交付物\n\n要交出什麼\n\n### 近況\n\n12/01 開工，先整理需求\n\n### 附件\n\n【資料彙整】需求文件：https://example.com",
      "assigneeIds": ["<viewer.id>"],
      "issueTypeId": "<專案的代號>",
      "labelIds": ["<網站／網頁／產品的代號>"],
      "projectV2Ids": ["<projectV2.id>"],
      "issueFields": [
        { "fieldId": "<組別的代號>", "singleSelectOptionId": "<第一組的代號>" },
        { "fieldId": "<優先級的代號>", "singleSelectOptionId": "<高的代號>" },
        { "fieldId": "<開始日的代號>", "dateValue": "2026-12-01" },
        { "fieldId": "<截止日的代號>", "dateValue": "2026-12-20" },
        { "fieldId": "<近況的代號>", "textValue": "12/01 開工，先整理需求／下週交初稿" }
      ]
    }
  }
}
```

```
gh api graphql --input create.json
```

還沒開始的專案，內文的 `### 近況` 段落先留標題、內容空著，「近況」欄位先不填（上面的例子是當天就開工的專案）；開始以後照第 4 節補上。

開好之後：

1. 回應裡的 `projectItems` 就是它在看板上的項目代號。
2. 看板會在幾秒內自動把狀態設成「待辦事項」。用第 7 節讀到狀態是「待辦事項」之後，才改狀態；太早改會被看板蓋回待辦事項。
3. 填季度（第 10 節）：截止日所在的季。
4. 已經開始做的，把狀態改成「進行中」。
5. 讀回一次確認。

開子任務：同一個寫法，`issueTypeId` 用子任務的代號，加上 `"parentIssueId": "<上層工作項目的 issue.id>"`，組別填得跟上層一樣，內文只寫 `### 背景目的` 與 `### 範圍與交付物`。

## 9. 改欄位：組別、優先級、日期、近況、工作量

存成 `set-field.json`，一次可以改好幾個欄位，沒列的欄位不會動：

```json
{
  "query": "mutation($input: SetIssueFieldValueInput!) { setIssueFieldValue(input: $input) { issue { number } } }",
  "variables": {
    "input": {
      "issueId": "<issue.id>",
      "issueFields": [
        { "fieldId": "<近況的代號>", "textValue": "11/29 手機版 Wireframe 完成一半／下週給設計確認" },
        { "fieldId": "<截止日的代號>", "dateValue": "2026-12-11" }
      ]
    }
  }
}
```

```
gh api graphql --input set-field.json
```

- 文字欄位（近況）用 `textValue`，日期欄位（開始日、截止日）用 `dateValue`，單選欄位（組別、優先級、工作量）用 `singleSelectOptionId`，值是第 6 節查到的選項代號。
- 截止日改到別的季，季度也要跟著改（第 10 節）。

## 10. 改狀態、季度

狀態與季度是看板欄位，用看板上的項目代號（第 7 節的 `projectItems.id`）改。存成 `set-status.json`：

```json
{
  "query": "mutation($input: UpdateProjectV2ItemFieldValueInput!) { updateProjectV2ItemFieldValue(input: $input) { projectV2Item { id } } }",
  "variables": {
    "input": {
      "projectId": "<projectV2.id>",
      "itemId": "<projectItems.id>",
      "fieldId": "<status 的 id>",
      "value": { "singleSelectOptionId": "<進行中的代號>" }
    }
  }
}
```

```
gh api graphql --input set-status.json
```

改季度：`fieldId` 換成 `quarter` 的 id，`value` 寫成 `{ "iterationId": "<那一季的代號>" }`。

## 11. 留言、改內文

留進度留言：把第 4 節的格式寫進 `留言.md`，再送：

```
gh issue comment <編號> -R {{org}}/{{repo}} --body-file 留言.md
```

改內文（例：專案的 `### 近況` 段落）：

1. 讀現在的內文：`gh issue view <編號> -R {{org}}/{{repo}} --json body --jq .body`
2. 把輸出用你的寫檔工具存成 `內文.md`（UTF-8）。不要用 PowerShell 的 `>` 存：它會存成別的編碼，中文會壞掉。
3. 只改要改的段落；`### 近況` 的新一行加在段落最上面，其他段落一字不動。段落裡只有 `_No response_`（網頁表單沒填的格子，GitHub 會自動寫這句）時，用新的那一行換掉它。
4. 送回：`gh issue edit <編號> -R {{org}}/{{repo}} --body-file 內文.md`
5. 讀回確認。

加工作類別標籤：`gh issue edit <編號> -R {{org}}/{{repo}} --add-label "數據／廣告／SEM"`

`留言.md`、`內文.md` 一樣存成 UTF-8。

## 12. 關閉、取消、重新打開

**做完了**：把狀態改成「已完成」（第 10 節）。工作項目會在幾秒內自動關閉；讀回確認 `state` 是 `CLOSED`、`stateReason` 是 `COMPLETED`。

**不做了**（兩步，順序不能反）：

1. 以「不做了」關閉：`gh issue close <編號> -R {{org}}/{{repo}} --reason "not planned"`
2. 看板會在幾秒內自動把狀態改成「已完成」。用第 7 節讀到「已完成」之後，再把狀態改成「已取消」（第 10 節）。太早改，會被看板蓋回已完成。
3. 讀回確認：`state` 是 `CLOSED`、`stateReason` 是 `NOT_PLANNED`，狀態是「已取消」。

**重新打開**：`gh issue reopen <編號> -R {{org}}/{{repo}}`。狀態會在幾秒內自動變成「進行中」；要別的狀態，讀到進行中之後再改。

**開錯了**：不要刪，照「不做了」關閉並改成已取消。

## 13. 常見問題

| 遇到 | 怎麼辦 |
|---|---|
| 狀態改了，又變回「待辦事項」 | 工作項目剛放上看板時，看板會在幾秒內把狀態設成待辦事項，蓋掉更早改的值。讀到待辦事項之後再改一次。 |
| 改成「已取消」，又變回「已完成」 | 關閉之後，看板會在幾秒內把狀態改成已完成。讀到已完成之後再改一次已取消。 |
| 重新打開了，看板上還是找不到 | 重新打開不會把移出看板的工作項目放回去：用下面的指令放上看板，再補狀態與季度。 |
| `Could not resolve to a node`、`NOT_FOUND` | 代號抄錯或過期：重跑第 6 節，再送一次。 |
| `INSUFFICIENT_SCOPES`，或提示少了 `project` 權限 | 跑 `gh auth refresh -s project`，再送一次。 |
| `Resource not accessible`，或沒有寫入權限 | 同事還沒加進組織 `{{org}}`，或組織還沒開寫入權限：請同事找看板管理者。 |
| 工作項目不在看板上（第 7 節的 `projectItems` 是空的） | 用下面的指令放上看板，再補狀態與季度。 |
| 季度裡沒有截止日所在的季 | 看板還沒建那一季：先不填季度，請同事找看板管理者加。 |
| 中文變成亂碼 | JSON 檔要存成 UTF-8（不要 BOM）。 |
| 不知道某個單選欄位有哪些選項 | 第 6 節的回應會列出每個選項。 |
| 同事想看自己的工作 | 看板的「我的｜看板」「我的｜列表」「我的｜甘特圖」，打開就是他自己的。 |

把工作項目放上看板（存成 `add-item.json`）：

```json
{
  "query": "mutation($input: AddProjectV2ItemByIdInput!) { addProjectV2ItemById(input: $input) { item { id } } }",
  "variables": { "input": { "projectId": "<projectV2.id>", "contentId": "<issue.id>" } }
}
```

```
gh api graphql --input add-item.json
```

## 14. 不要做的事

- 不刪工作項目與留言；不改看板的設定與分頁（篩選、分組、排序、欄位）。
- 同事在網頁上看「我的」分頁時，可以臨時調整排法，但不要按「Save view」：分頁的排法是大家共用的，存了會改到每個人的。
- 同一件事不寫兩個地方：欄位有的不要再寫進內文。
- 不替同事編造進度：同事沒說的不寫；不確定就先問同事。
- 不用別人的 GitHub 登入。
