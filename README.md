# 長庚體系門診即時查詢系統 (CGMHSchedule v2)

透過 GitHub Actions 每天定時抓取長庚醫療財團法人網路掛號系統（北區 5 院區 × 風免科、皮膚科，共 10 個科別頁面），自動更新 `data/schedule.json` 並即時呈現於 GitHub Pages。

## 功能特色
- **雙分頁切換**：
  - **依日期查診**：開啟即定位從今天開始，支援「今天／明天／未來 7 天／全部」快選、院區／時段篩選、關鍵字搜尋，以及一鍵隱藏停診開關。
  - **依醫師查診**：點選任一醫師姓名即可查看該醫師未來一個月跨所有院區的開診、停診與代診完整清單。
- **保留停診與代診標記**：區分正常開診（含額滿）、紅色停診、橘色代診（含代診醫師姓名）。
- **每日兩次自動更新**：GitHub Actions 於台灣時間每天 **06:30** 與 **12:30** 自動抓取最新資料，亦支援手動觸發。

## 覆蓋至既有 GitHub Repo 步驟
1. 將本壓縮檔內所有檔案解壓縮，覆蓋至你的 `CGMHSchedule` repository 根目錄（請確認 `.github/workflows/update_schedule.yml` 路徑完整保留）。
2. Commit 並 Push 到 `main`（或你的 GitHub Pages 發布分支）。
3. 前往 GitHub 專案頁面的 **Settings → Actions → General → Workflow permissions**，確認已勾選 **Read and write permissions**（讓 Actions 可以自動 commit 更新後的 `data/schedule.json`）。
4. 前往 **Actions → Update CGMH Schedule**，點擊右側 **Run workflow** 立即執行第一次抓取；約 30 秒後重新整理 `https://louis81903.github.io/CGMHSchedule/` 即可看到當天最新門診資料。
