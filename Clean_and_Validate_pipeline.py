import sqlite3
import pandas as pd
import logging
from utils.excel_helper import load_mapping, safe_load_table, filter_out_setup_month
from utils.excel_helper import clean_text_columns, parse_PV_Num, split_paired_inverter_cells
from utils.contact_cleaner import build_contact_tables
from utils.case_name_cleaner import clean_case_name_and_type
from utils.address_cleaner import clean_address_column


logger = logging.getLogger("EnergyPipeline.Clean_and_Validate")

self_company_mapping = load_mapping("self_company_mapping")
case_name_mapping = load_mapping("case_name_mapping")

SAFE_SNAPSHOT_DEADLINE = '2026-08-31'

#==========================================
#發電量 Pipeline
#==========================================
def run_power_clean(
    db_path="03_output/staging.db", 
    safe_deadline=SAFE_SNAPSHOT_DEADLINE,
    verbose: bool = False
):
    """
    從資料庫讀取、執行防禦性過濾（排除掛錶前、未來式、掛錶當月）、
    清洗維運責任欄位，並將乾淨的黃金總表與真實設備異常存回 SQLite。
    """
    df = safe_load_table(table_name = "clean_monthly_production",db_path = db_path)

    # 1. 時間與數值格式轉換
    df['Year_Month'] = pd.to_datetime(df['Year_Month'])
    df['Set_Up_Date'] = pd.to_datetime(df['Set_Up_Date'])
    df['Monthly_Production'] = pd.to_numeric(df['Monthly_Production'], errors='coerce').round(2)
    df['Capacity'] = pd.to_numeric(df['Capacity'], errors = 'coerce').round(2)
    df['FIT'] = pd.to_numeric(df['FIT'], errors = 'coerce').round(2)

    # 2. 💡 MO_Responsibility 維運責任欄位清洗（統一將無意義符號轉為「不固定」）
    dirty_patterns = ['-', '—', 'nan', 'none', 'n/a', 'na', '', ' ']
    
    def clean_mo_responsibility(val):
        if pd.isnull(val):
            return '不固定'
        val_str = str(val).strip()
        if val_str.lower() in dirty_patterns or val_str in ['-', '—']:
            return '不固定'
        return val_str

    if 'MO_Responsibility' in df.columns:
        df['MO_Responsibility'] = df['MO_Responsibility'].apply(clean_mo_responsibility)
        if verbose:
            print("✅ 欄位清洗：已將未指定的橫槓（MO_Responsibility）統一對齊為『不固定』。")

    # 3. 文字清洗
    for col in ["Case_Name", "Case_Type"]:
        s = df[col]
        df[col] = s.where(
            s.isna(),
            s.astype(str).str.replace(r"[\n\r]", "", regex=True).str.strip(),
        )

    df["Case_Name"] = df["Case_Name"].replace(case_name_mapping)

    # 4. 檢查負數發電量
    negative_production = df[df['Monthly_Production'] < 0]
    if len(negative_production) == 0:
        if verbose:
            print("✅ 驗證通過：沒有發現負數發電量。")
    else:
        if verbose:
            print(f"❌ 警告：發現 {len(negative_production)} 筆負數發電量資料！")

    # 5. 時間防禦性篩選（只留「正式掛錶營運後」且「小於等於安全截止日」的資料）
    deadline = pd.Timestamp(safe_deadline)

    # 抓出「明明已經有正數發電量，但年月卻早於掛表日期」的矛盾紀錄
    # 直接用原始欄位轉成當月第一天（Timestamp）比對，不依賴暫存欄位名
    ym_dt = pd.to_datetime(df["Year_Month"], errors="coerce")
    setup_month_dt = pd.to_datetime(df["Set_Up_Date"], errors="coerce").dt.to_period("M").dt.to_timestamp()

    date_paradox_mask = (ym_dt < setup_month_dt) & (df["Monthly_Production"] > 0)
    audit_date_paradox_df = df[date_paradox_mask].copy()

    #12/18 經討論，老闆說部分資料遺失，因此掛錶後發電量為 0 ，可略過錯誤
    valid_mask = (
        (df['Year_Month'] >= df['Set_Up_Date'].dt.to_period('M').dt.to_timestamp()) & 
        (df['Year_Month'] <= deadline) &
        (df['Monthly_Production'].isna() | (df['Monthly_Production'] > 0))
    )
    valid_df = df[valid_mask].copy()

    if verbose:
        print(f"--- 發電量資料共{len(valid_df)}筆")

    # 6. 找出已營運期間內的異常：
    # (A) 漏填發電度數 (Monthly_Production 為空值)
    missing_prod_df = valid_df[valid_df['Monthly_Production'].isna()].copy()

    # (B) 發電量為 0 且排除掛錶當月 (真實停機斷線)
    zero_prod = valid_df[valid_df['Monthly_Production'] == 0]
    zero_prod_df = filter_out_setup_month(zero_prod, date_col='Year_Month', setup_col='Set_Up_Date').copy()

    for audit_df in (audit_date_paradox_df, missing_prod_df, zero_prod_df):
        if "Year_Month" in audit_df.columns:
            audit_df["Year_Month"] = pd.to_datetime(
                audit_df["Year_Month"], errors="coerce"
            ).dt.strftime("%Y-%m")
        if "Set_Up_Date" in audit_df.columns:
            audit_df["Set_Up_Date"] = pd.to_datetime(
                audit_df["Set_Up_Date"], errors="coerce"
            ).dt.strftime("%Y-%m-%d")

    # 7. 寫回 SQLite 資料庫（異常表統一使用 audit_ 前綴）
    with sqlite3.connect(db_path) as conn:
        valid_df.to_sql("final_monthly_production", conn, if_exists="replace", index=False)
        audit_date_paradox_df.to_sql("audit_date_paradox", conn, if_exists="replace", index=False)
        missing_prod_df.to_sql("audit_missing_production", conn, if_exists="replace", index=False)
        zero_prod_df.to_sql("audit_zero_production", conn, if_exists="replace", index=False)


    if verbose:
        print("💾 合法範圍總表已存入: final_monthly_production")
        print("💾 掛錶悖論名單已存入: audit_date_paradox")
        print("💾 異常斷線名單已存入: audit_missing_production")
        print("💾 異常停機名單已存入: audit_zero_production")


#==========================================
# 基本資料1 自用進度表 Pipeline
# 案件進度追蹤以補齊大部分所需資訊
#==========================================
def run_info_clean(db_path = "03_output/staging.db"):
    with sqlite3.connect(db_path) as conn:
        df = pd.read_sql("SELECT * FROM clean_info", conn)

#==========================================
# 基本資料2 案件進度追縱 Pipeline
#==========================================
def run_case_clean(
    db_path = "03_output/staging.db",
    verbose: bool = False
):

    df = safe_load_table(table_name = "clean_case", db_path = db_path)

    # 數值格式轉換
    df["Module_Qty"] = pd.to_numeric(df["Module_Qty"], errors = 'coerce').astype('Int64')
    df["FIT"] = pd.to_numeric(df["FIT"], errors = 'coerce').round(2)
    df["Capacity"] = pd.to_numeric(df["Capacity"], errors = 'coerce').round(2)

    # 文字欄位清洗
    df = clean_text_columns(
        df, 
        cols = ["Contract_Company", "Owner_Name", "Case_Name", "Case_Type", "Module_Brand", "Module_Model", "Inverter_Brand", "Inverter_Model", "Address"], 
        extra_dirty_tokens = {
        r"\(自建\)",
        r"\(原\s*\d+(?:\.\d+)?\s*[Kk][Ww]\)"
    })

    df = split_paired_inverter_cells(df)

    # 2. 保留清洗後、套用 case_name_mapping 前的案名
    if "Official_Name" not in df.columns:
        df["Official_Name"] = df["Case_Name"]

    df = clean_case_name_and_type(df)

    df["Official_Name"] = [
        raw if (pd.notna(raw) and raw != "" and raw != clean) else None
        for raw, clean in zip(df["Official_Name"], df["Case_Name"])
    ]

    if verbose:
        print("欄位清單：", df.columns.tolist())
        print("PV_Num 抽樣（前 15 筆）：")
        print(df["PV_Num"].dropna().astype(str).tolist()[:15])

    df = parse_PV_Num(df)

    df["Contract_Company"] = df["Contract_Company"].replace(self_company_mapping)

    # 清洗Address
    # 套用地址清洗與行政區萃取（新增 City, District, Address_Note）
    df = clean_address_column(df, col="Address")

    # 清洗聯絡人和電話欄位
    df = df.copy()
    contact_detail_df, invalid_phone_df = build_contact_tables(df)

    # 寫回 SQLite 資料庫（覆蓋為最乾淨的黃金資料表）
    with sqlite3.connect(db_path) as conn:
        df.to_sql("final_case", conn, if_exists="replace", index=False)
        contact_detail_df.to_sql("final_case_contacts", conn, if_exists="replace", index=False)
        invalid_phone_df.to_sql("audit_invalid_phones", conn, if_exists="replace", index=False)

    return df, contact_detail_df, invalid_phone_df

def run_all_clean(db_path: str = "03_output/staging.db") -> None:
    """【階段二總入口】一鍵執行單表格式清洗與驗證，將乾淨表與 audit_* 寫入資料庫。"""
    run_power_clean(db_path=db_path)
    run_case_clean(db_path=db_path)

