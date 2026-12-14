Solar ELT Pipeline

English

A three-stage ELT pipeline that consolidates inconsistent, multi-year solar site spreadsheets (monthly generation logs and project tracking sheets) into SQLite, producing audit tables and a SQL VIEW for generation metrics.

Architecture

text
02_process/*.xlsx
   │
   ▼  Input_pipeline.py                Land raw sheets (unpivot wide tables, expand merged cells)
staging.db (clean_monthly_production, clean_case, clean_info)
   │
   ▼  Clean_and_Validate_pipeline.py   Clean & validate (exclude future months and setup month)
staging.db (final_*, audit_missing_production, audit_zero_production, audit_invalid_phones)
   │
   ▼  Transform_pipeline.py            3NF split, attribute sync, metrics VIEW
staging.db (cases, contacts, case_*, sunshine_hour, power_records, power_metrics [VIEW], audit_*)
   │
   ▼  main.ipynb                       Export multi-sheet audit workbook + tiered logs
03_output/ (staging.db, 全管線異常稽核報告_YYYYMMDD.xlsx, pipeline.log, critical_alerts.log)
   │
   ▼  app.py                           Read-only Streamlit dashboard (KPIs, audit tables & site specs)

Use code with caution.

Quickstart (De-identified Sample Data)

Chinese
將跨年度、格式不統一的太陽能案場 Excel（發電量監控、案件進度追蹤）整理進 SQLite 的三段式 ELT 管線，並產出異常稽核表與發電指標 VIEW。

架構流程

text
02_process/*.xlsx
   │
   ▼  Input_pipeline.py                原樣落地（寬表轉長表、展開合併儲存格）
staging.db (clean_monthly_production, clean_case, clean_info)
   │
   ▼  Clean_and_Validate_pipeline.py   清洗與規則驗證（排除未來月份與掛表當月）
staging.db (final_*, audit_missing_production, audit_zero_production, audit_invalid_phones)
   │
   ▼  Transform_pipeline.py            3NF 拆表、屬性歸位、建立指標 VIEW
staging.db (cases, contacts, case_*, sunshine_hour, power_records, power_metrics [VIEW], audit_*)
   │
   ▼  main.ipynb                       匯出多分頁稽核 Excel + 分級 log
03_output/ (staging.db, 全管線異常稽核報告_YYYYMMDD.xlsx, pipeline.log, critical_alerts.log)
   │
   ▼  app.py                           Streamlit 雙分頁唯讀戰情室（發電趨勢、稽核與設備明細）
Use code with caution.

快速重現（使用去識別化假資料）

powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python generate_sample_data.py
Use code with caution.
接著用 VS Code 打開 main.ipynb，右上角選 .venv 核心，依序執行 Cell 1、Cell 2。
generate_sample_data.py 會故意塞入常見髒資料與異常（有VPC 附註碎列、分機、短碼電話、跨表容量差異、非首月零發電、未建檔案場），方便直接驗證稽核輸出。

資料表概覽


資料表	類型	主鍵（邏輯）	說明
cases
	實體表	Case_ID	案場主檔；MO_Responsibility、Set_Up_Date 由發電表取最新值併入
contacts
	實體表	—	依有效電話拆列；分機抽進 Contact_Note
case_address
	實體表	—	台灣地址正規化，保留 City 對應日照基準
case_module
	實體表	—	模組明細；有VPC 折回上一列寫入 Module_Note
case_inverter
	實體表	—	逆變器明細；擋掉僅殘留 ffill 品牌的空列
sunshine_hour
	參考表	City	台灣各縣市年均日等效發電時數基準
power_records
	事實表	(Case_ID, Year_Month)	月發電明細；地址缺漏時改用發電表「地區」前兩字補 City
power_metrics
	VIEW	—	即時計算 Daily_Per_kWp、Daily_Per_kWp_Revenue、月均、年度累計與日照達成率


稽核輸出（audit_*）

• audit_missing_production：已營運月份漏填發電量
• audit_zero_production：非掛表首月出現 0 發電（寫入 ERROR 與 critical_alerts.log）
• audit_invalid_phones：非 0 開頭、少於 9 碼或超過 10 碼的電話片段
• audit_cross_mismatch：cases 與發電表的 Capacity 或 Case_Type 不一致
• audit_attr_conflict：同一案場跨月出現不同的維運單位或掛表日
• audit_unmatched_cases：發電表有紀錄但主表未建檔的案場

設計取捨與已知限制

• 為什麼先 ELT：原始 Excel 先落地保留現場證據，清洗、拆表與跨表比對都在入庫後做。
• 3NF 與適度反正規化並存：cases 管單一事實來源；子表保留 Case_Name，power_records 保留 Capacity、FIT、City、Hour 以減少日常查詢 JOIN，代價靠 audit_cross_mismatch 看守。
• power_metrics 用 VIEW：改容量、費率或補發電量後查詢即時更新，不用記著重跑指標表；視窗函式改以 Case_Name 分組，避免未建檔案場的 NULL Case_ID 混算。
• 合併儲存格不一律 ffill：Inverter_Brand 與 Module_Brand 往下填，但數量欄不填，避免片數翻倍；模組附註碎列（如 有VPC）改折回上一列。橫向合併（品牌與型號併在同一格）故意不猜分隔符。
• clean_info 停在 staging：專案初期先匯入 進度表.xlsx；後來取得欄位更完整的 案件進度追蹤.xlsx，主流程改以它為準，clean_info 不再往下游接，避免維護兩套重複清洗。
• SQLite 的邊界：pandas.to_sql(..., if_exists="replace") 不會建立 PRIMARY KEY、FOREIGN KEY 與 DATE 約束；單機作品集優先求零設定可重跑，若改多人寫入或定時排程，會換成 PostgreSQL 由資料庫守約束。

敏感資料隔離

真實案場與公司別名放在本機私有設定（已進 .gitignore），公開版退回 sample_mapping.json。若本機檔名與 load_mapping() 預設不同，請對齊後再執行。

檔案說明

text
.
├── Input_pipeline.py               # 匯入 Excel -> clean_*
├── Clean_and_Validate_pipeline.py  # 清洗與異常偵測 -> final_*, audit_*
├── Transform_pipeline.py           # 拆表、關聯與 power_metrics VIEW
├── main.ipynb                      # 執行入口與多分頁稽核 Excel 匯出
├── generate_sample_data.py         # 產生去識別化範例 Excel
├── sample_mapping.json             # 公開版對照範例
├── requirements.txt
└── utils/                          # 地址、案名、電話、拆表共用函式
├── app.py                          # Streamlit 雙分頁戰情室（唯讀展示）
├── .streamlit/config.toml          # 戰情室介面主題配色

Use code with caution.