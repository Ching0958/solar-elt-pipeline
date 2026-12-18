English

       ☀️ Solar Energy Operations & Generation ELT Pipeline

       An end-to-end Python ELT Data Engineering Pipeline and Read-Only Executive Dashboard designed for solar power plant operations, asset tracking, and generation analytics.
       This project transforms fragmented, multi-year operational spreadsheets into a reliable Single Source of Truth (SSOT). It systematically resolves real-world messy data challenges—including vertically merged Excel cells, multi-value equipment cells, mixed ROC (Taiwanese calendar) and Gregorian dates, inconsistent factory classifications (特登工廠), and multi-contact phone strings with extensions—through modular data cleaning, Third Normal Form (3NF) schema design, 7 automated data quality audit tables, SQL Window Functions, and a two-tab Streamlit dashboard.

       🏗️ System Architecture & Data Flow

       text
       [01_raw / 02_process: Heterogeneous Excel Sources]
       ├── Project Tracking Sheet (vertically merged cells, multi-contacts, paired inverter model/qty cells)
       └── Multi-Year Generation Monitoring Sheet (wide monthly kWh table, mixed ROC/AD dates, tariffs)
              │
              ▼  [Stage 1: Input_pipeline.py] ── Extract & Load
       [SQLite Staging: clean_case / clean_monthly_production]
              │
              ▼  [Stage 2: Clean_and_Validate_pipeline.py] ── Standardization & Single-Table Audit
       ├── Taiwan city/district extraction, regex contact/phone/extension parsing, ROC-to-AD date conversion
       ├── Defensive timeline filtering (drops pre-commissioning zeros; catches "generation before meter setup" paradoxes)
       └── Outputs validated tables (final_*) & single-table audits (audit_invalid_phones, audit_date_paradox, audit_missing_production, audit_zero_production)
              │
              ▼  [Stage 3: Transform_pipeline.py] ── 3NF Normalization, Cross-Table Audit & Analytics View
       ├── Pure 3NF entity tables (cases assigned sequential CS_001 keys; child tables store foreign key Case_ID only)
       ├── Cross-table capacity & type reconciliation (with business-rule equivalence for special-registration factories)
       └── SQL VIEW (power_metrics): computes daily equivalent hours, revenue per kWp, and sunshine achievement % via Window Functions
              │
              ▼  [Presentation & Reporting]
       ├── app.py: Read-only two-tab Streamlit Dashboard (Portfolio Monitoring + Site Master & Equipment Inventory)
       └── main.ipynb: One-click pipeline runner, tiered logging, and multi-sheet Excel audit/snapshot exporter

       ✨ Key Engineering Highlights

       1. Resilient Parsing of Unstructured Spreadsheets:
              • Uses group-aware forward filling (ffill) and upward note folding (e.g., folding standalone "有VPC" annotation rows back into their parent module records) to faithfully reconstruct merged Excel layouts.
              • Safely splits multi-value Inverter_Model and Inverter_Qty cells separated by whitespace or newlines—splitting into distinct rows only when token counts match (len(models) == len(qtys)), preventing false splits on model names containing spaces.
       2. Strict Third Normal Form (3NF) Relational Schema:
              • Separates the master entity table (cases, standardized with CS_001 primary keys) from one-to-many child tables (contacts, case_address, case_module, case_inverter). Child tables retain only the Case_ID foreign key, eliminating name redundancy and preventing fan-out duplication during aggregation.
              • Sites present only in generation logs are first flagged in audit_unmatched_cases, then automatically appended to cases with sequential IDs and enriched with city benchmarks via unmatched_city_mapping.
       3. 7 Automated Data Quality Audit Tables (audit_*):
              • Automatically isolates malformed phone numbers, meter-setup date paradoxes (audit_date_paradox), missing monthly readings, post-commissioning zero-generation anomalies, cross-table capacity/type discrepancies, cross-month attribute conflicts, and unregistered sites.
       4. SQL Window Functions Analytics Layer:
              • Implements CREATE VIEW power_metrics to dynamically calculate daily equivalent sunshine hours (Daily_Per_kWp), daily revenue per kWp, all-time monthly averages, year-to-date cumulative production (PARTITION BY Case_Name, Year), and regional benchmark achievement percentages.
       5. Privacy-by-Design & Portfolio Readiness:
              • Enforces strict isolation of proprietary company spreadsheets, SQLite databases, and local alias mappings (local_mapping.json) via .gitignore, while providing fully anonymized synthetic datasets (sample_data/) and sample_mapping.json for out-of-the-box execution.

       📁 Repository Structure

       Show Code
       Download diagram SVG

       🚀 Quick Start


       1. Install Dependencies

       bash
       pip install -r requirements.txt

       2. Run the Full ELT Pipeline

       Open main.ipynb and execute all cells sequentially (automatically falls back to sample_data/ and sample_mapping.json when local proprietary files are absent):
       • Generates normalized SQLite database: 03_output/staging.db
       • Writes tiered execution log: 03_output/pipeline_YYYYMMDD.log
       • Exports multi-sheet audit reports and database snapshots to Excel

       3. Launch the Streamlit Dashboard

       bash
       streamlit run app.py
       Use code with caution.
       • Tab 1 (Generation & Revenue Monitoring): Interactive filtering by year, city, and site; displays summary KPIs, monthly generation trends, conditional color-coded benchmark achievement, and all 7 live audit tables.
       • Tab 2 (Site Master & Equipment Inventory): Detailed single-site profile with normalized contact directory, module specifications, and inverter inventory.


Chinese

       ☀️ 太陽能案場營運與發電量 ELT 自動化管線 (Solar Energy ELT Pipeline)

       這是一個專為太陽能電廠維運與專案追蹤設計的 端到端（End-to-End）Python ELT 資料工程管線與唯讀戰情室。
       專案旨在解決跨年度、多部門人工維護 Excel 造成的資料孤島與髒資料痛點——包含跨列合併儲存格、混寫的設備型號與數量、民國／西元混雜日期、特登工廠分類不一致，以及多組聯絡人與分機混雜等問題——透過模組化清洗、第三正規化（3NF）資料庫拆表、自動化例外稽核（Audit Tables）、SQL 視窗函式（Window Functions） 與 Streamlit 互動式戰情室，建立可靠的單一事實來源（SSOT）。

       🏗️ 系統架構與資料流（ELT Architecture）

       text
       [01_raw / 02_process: 異質 Excel 來源]
       ├── 案件進度追蹤表 (含垂直合併儲存格、多聯絡人、同格多組逆變器型號/數量)
       └── 跨年度發電量監控表 (寬表月發電量、民國/西元年混合日期、縣市與費率)
              │
              ▼  [Stage 1: Input_pipeline.py] ── 原始資料落地 (Extract & Load)
       [SQLite: clean_case / clean_monthly_production]
              │
              ▼  [Stage 2: Clean_and_Validate_pipeline.py] ── 單表清洗與異常攔截
       ├── 台灣行政區解析、聯絡人/電話/分機正規表達式拆解、民國年轉西元年
       ├── 掛錶時間防禦性過濾（排除未併網零值，攔截「早於掛錶日卻有發電量」之悖論）
       └── 寫入黃金暫存表 (final_*) 與單表稽核表 (audit_invalid_phones, audit_date_paradox, audit_missing_production, audit_zero_production)
              │
              ▼  [Stage 3: Transform_pipeline.py] ── 3NF 正規化拆表、跨表稽核與指標 VIEW
       ├── 純 3NF 實體資料表（主表統一配發 CS_001 主鍵，明細子表僅保留外鍵 Case_ID）
       ├── 雙表交叉比對與特登工廠規則對齊，產出跨表稽核表 (audit_cross_mismatch, audit_attr_conflict, audit_unmatched_cases)
       └── 建立 SQL VIEW (power_metrics)：運用 Window Functions 計算日均等效時數、每 kWp 收益與日照達成率
              │
              ▼  [Presentation & Export]
       ├── app.py：Streamlit 雙分頁唯讀營運戰情室（總體趨勢監控 ＋ 單一案場全貌與設備清冊）
       └── main.ipynb：一鍵全管線執行、分級 Log 記錄與多分頁異常稽核 Excel 快照匯出

       ✨ 核心工程亮點

       1. 高容錯非結構化 Excel 解析：
              • 透過群組向下填補（Group-aware ffill）與附註碎列向上折回（例如將獨立列出的 有VPC 折回所屬模組明細），精準還原合併儲存格結構。
              • 支援同一儲存格內以空白或換行塞入多組 Inverter_Model 與 Inverter_Qty 的安全配對拆列（僅在兩邊元素個數一致時拆列，防止型號內含空白誤切）。
       2. 嚴謹的第三正規化（3NF）資料庫設計：
              • 將案場主檔（cases，統一配發 CS_001 格式主鍵）與一對多明細子表（contacts、case_address、case_module、case_inverter）徹底分離；明細子表僅保留純外鍵 Case_ID，消除名稱冗餘並確保跨表聚合計算不重複。
              • 針對僅存在於發電監控表的案場，先記錄於 audit_unmatched_cases 稽核表後，自動接續編號併入 cases 主表並透過 unmatched_city_mapping 補齊縣市基準。
       3. 7 張自動化資料品質稽核表（audit_*）：
              • 涵蓋電話格式異常、掛錶日期悖論（audit_date_paradox）、漏填發電度數、非首月異常零發電、跨表容量／類型不一致（支援「特登工廠」與「工廠」業務等價對齊）、跨月屬性衝突與未建檔孤兒案場。
       4. 純 SQL 視窗函式（Window Functions）分析層：
              • 以 CREATE VIEW power_metrics 動態運算每 kWp 日均發電時數、每 kWp 日均收益、全期月均發電量、跨年度累計發電量（PARTITION BY Case_Name, Year）與地區日照基準達成率。
       5. 去識別化與機密隔離設計：
              • 透過 .gitignore 嚴格隔離公司真實 Excel、SQLite 資料庫與本機別名設定檔（local_mapping.json），並提供完整去識別化合成測試資料（sample_data/）與 sample_mapping.json，確保開箱即跑。

       📁 專案目錄結構

       Show Code
       Download diagram SVG

       🚀 快速開始（Quick Start）


       1. 安裝相依套件

       bash
       pip install -r requirements.txt


       2. 執行完整 ELT 管線

       開啟 main.ipynb 並依序執行所有 Cell（管線會自動偵測若無本機真實資料，則退回讀取 sample_data/ 與 sample_mapping.json）：
       • 產出正規化 SQLite 資料庫：03_output/staging.db
       • 產出分級執行日誌：03_output/pipeline_YYYYMMDD.log
       • 產出多分頁異常稽核報告與資料庫快照 Excel

       3. 啟動 Streamlit 營運戰情室

       bash
       streamlit run app.py
       Use code with caution.
       • 分頁 1（發電與收益指標監控）：支援年度、縣市與案場多維度篩選，檢視 KPI 摘要、月度發電趨勢圖、各案場明細（含日照達成率紅綠燈標示）及 7 張即時稽核清單。
       • 分頁 2（案場基本資料與設備清冊）：檢視單一案場完整主檔、聯絡窗口、模組與逆變器規格明細。