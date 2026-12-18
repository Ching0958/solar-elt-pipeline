"""
Input_pipeline.py - 太陽能案場 ELT 管線：第一階段（原始資料落地 Extract & Load）

【資料來源取得與專案開發時程紀要】
- 專案初期：僅取得《發電量監控表》，先行建立寬表轉長表與基礎資料庫架構。
- 2026-10-19：取得《自用進度表》，完成資料清洗與落地匯入（clean_info），重新設計ER Model。
- 2026-10-28：取得欄位更完整之《案件進度追蹤表》（clean_case）；經評估後將主流程切換以此表為準，
  原 clean_info 保留於 staging 層備查而不重複接往下游，避免維護冗餘清洗邏輯。
- 2026-11 期間（約 3 週）：配合公司需求抽調支援跨年度、多資料夾且格式不一之歷史財務報表整併
  （含案場名稱正規化、去重與自行建置測試驗證資料），並同步熟悉公司行政文書作業流程。
- 2026-12-15（扣除支援與會議，實際核心開發約 4 週）：
  完成三段式 ELT 管線、3NF 資料庫正規化、跨表異常稽核（audit_*）及唯讀戰情室整合，
  並開始納入 113 年以前(老闆一開始要求的時間區間為113 年以後的資料)歷史發電資料（含民國年相容解析）進行回溯驗證。
"""

import sqlite3
import pandas as pd
import warnings
import logging
from utils.excel_helper import parse_tw_date

logger = logging.getLogger("EnergyPipeline.Input")

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

# ==========================================
# 第一區：各種 Mapping 字典
# ==========================================

# 1. 發電量 Mapping
power_production_mapping = {
    "年": "Year",
    "案場名稱": "Case_Name",
    "案場類型": "Case_Type",
    "自有/維運": "MO_Responsibility",
    "設置容量": "Capacity",
    "掛錶日期(監控裝設)": "Set_Up_Date",
    "躉購費率": "FIT",
    "地區": "Region",
    "1月發電量(kWh)": "m1", "2月發電量(kWh)": "m2", "3月發電量(kWh)": "m3", "4月發電量(kWh)": "m4",
    "5月發電量(kWh)": "m5", "6月發電量(kWh)": "m6", "7月發電量(kWh)": "m7", "8月發電量(kWh)": "m8",
    "9月發電量(kWh)": "m9", "10月發電量(kWh)": "m10", "11月發電量(kWh)": "m11", "12月發電量(kWh)": "m12"
}
power_sheets = ["2021"] #,"2024", "2025", "2026"]


# 2. 基本資料 1 (自用進度表) Mapping
infos_mapping = {
    "簽約公司": "Contract_Company",
    "業主名稱":"Owner_Name",      
    "聯絡人": "Contact_Name",
    "聯絡電話": "Contact_Phone",
    "總容量": "Capacity",      
    "施工住址": "Address",
    "受理編號":"Apply_Num",
    "PV編號":"PV_Num", 

    #模組、逆變器的合併表格
    "Module_Brand": "Module_Brand",
    "Module_Model": "Module_Model",
    "Module_Qty": "Module_Qty",
    "Inverter_Brand":"Inverter_Brand",
    "Inverter_Model":"Inverter_Model",
    "Inverter_Qty":"Inverter_Qty",      
}

infos_sheets = ["115年", "114年", "113年", "微笑歐洲進度表"]


# 3. 基本資料 2 (案件進度追蹤) Mapping
case_info_mapping = {
    "簽約公司": "Contract_Company",
    "業主姓名": "Owner_Name",
    "業主姓名(設置者)": "Owner_Name",
    "案場名稱": "Case_Name",
    "聯絡人": "Contact_Name",
    "聯絡電話": "Contact_Phone",
    "總容量(KW)": "Capacity", 

    #模組、逆變器的合併表格
    "Module_Brand": "Module_Brand",
    "Module_Model": "Module_Model",
    "Module_Qty": "Module_Qty",
    "Inverter_Brand": "Inverter_Brand",
    "Inverter_Model": "Inverter_Model",
    "Inverter_Qty": "Inverter_Qty",

    "施工住址": "Address",
    "場址類別": "Case_Type",

    #PV編號、受理編號的合併表格
    "受理號碼": "PV_Num",
    "pv編號受理號碼": "PV_Num",

    "躉購費率": "FIT"
}
case_info_sheets = ["114年", "113年"]
excel_case_path = "02_process/案件進度追蹤.xlsx"

# ==========================================
# 第二區：核心萬能模組 1：發電量 Pipeline
# ==========================================
def run_power_input(
    excel_path="02_process/115年發電量監控_20261008.xlsx", 
    db_path="03_output/staging.db",
    verbose: bool = False
):
    if verbose:
        print("🔄 正在讀取 [發電量] Excel 檔案...")
    all_sheets = pd.read_excel(excel_path, sheet_name=None)
    
    dfs_to_concat = []
    for sheet_name in power_sheets:
        if sheet_name in all_sheets:
            df = all_sheets[sheet_name]
            df.columns = df.columns.astype(str).str.replace("\n", "", regex=True).str.strip()
            df = df.rename(columns=power_production_mapping)
            df["Source_Year"] = sheet_name
            dfs_to_concat.append(df)

    if not dfs_to_concat:
        if verbose:
            print("❌ 沒有找到發電量分頁")
        return

    big_df = pd.concat(dfs_to_concat, ignore_index=True)
    months_cols = [f"m{i}" for i in range(1, 13)]

    if "Year" not in big_df.columns:
        big_df["Year"] = big_df["Source_Year"]

    # 自動兼容民國年（如 110 -> 2021）與西元年（2021 -> 2021）
    yr_num = pd.to_numeric(big_df["Year"].astype(str).str.replace("年", "", regex=False).str.strip(), errors="coerce")
    yr_ad = yr_num.where(yr_num >= 1911, yr_num + 1911)
    big_df["Year"] = yr_ad.astype("Int64").astype(str)
    
    long_df = pd.melt(
        big_df,
        id_vars=["Case_Name", "Case_Type", "MO_Responsibility", "Capacity", "Set_Up_Date", "FIT", "Region", "Year"],
        value_vars=months_cols,
        var_name="Raw_Month",
        value_name="Monthly_Production"
    )

    long_df["Month_Num"] = long_df["Raw_Month"].str.replace("m", "", regex=False).str.zfill(2)
    long_df["Year_Month"] = long_df["Year"].astype(str) + "-" + long_df["Month_Num"]
    clean_production_df = long_df.drop(columns=["Raw_Month", "Month_Num"])

    # 設定所有資料初始值為字串，並清洗
    dirty_na = {"", "nan", "none", "null", "<na>"}
    for col in clean_production_df.columns:
        s = clean_production_df[col]
        cleaned = s.astype(object).where(s.isna(), s.astype(str).str.strip())
        is_dirty = cleaned.notna() & cleaned.str.lower().isin(dirty_na)
        clean_production_df[col] = cleaned.where(~is_dirty, other=None)
    
    clean_production_df["Capacity"] = pd.to_numeric(clean_production_df["Capacity"], errors="coerce")
    clean_production_df["Monthly_Production"] = pd.to_numeric(clean_production_df["Monthly_Production"], errors="coerce")
    clean_production_df["FIT"] = pd.to_numeric(clean_production_df["FIT"], errors="coerce")

    if "Set_Up_Date" in clean_production_df.columns:
        clean_production_df["Set_Up_Date"] = parse_tw_date(clean_production_df["Set_Up_Date"])

    # ==========================================
    # Audit (例外稽核)
    # ==========================================
    if verbose:
        print("🕵️‍♂️ 正在進行資料品質稽核...")
        
    # 寫入 SQLite
    with sqlite3.connect(db_path) as conn:
        clean_production_df.to_sql("clean_monthly_production", conn, if_exists="replace", index=False)
    if verbose:
        print("🎉 【發電量】 資料已成功寫入 SQLite！")

    return clean_production_df

# ==========================================
# 第三區：核心萬能模組 2：基本資料 1 (自用進度表) Pipeline
# ==========================================
def run_info_input(
    excel_path="02_process/進度表.xlsx",
    db_path="03_output/staging.db",
    verbose: bool = False
):

    if verbose:
        print("🔄 正在讀取 [進度表] Excel 檔案...")

    all_sheets = pd.read_excel(excel_path, sheet_name=None, header=1)

    dfs_to_concat = []

    for sheet_name in infos_sheets:
        if sheet_name in all_sheets:
            df = all_sheets[sheet_name]
            # 1. 清洗欄位名稱
            df.columns = df.columns.astype(str).str.replace("\n", "", regex=True).str.strip()
            cols = list(df.columns)

           # 2. 依照不同分頁的規則動態處理設備欄位
            try:
                if sheet_name in ["114年", "微笑歐洲進度表"] and len(cols) >= 14:
                    cols[8] = "Module_Brand"
                    cols[9] = "Module_Model"
                    cols[10] = "Module_Qty"
                    cols[11] = "Inverter_Brand"
                    cols[12] = "Inverter_Model"
                    cols[13] = "Inverter_Qty"
                    df.columns = cols

                elif sheet_name == "113年" and len(cols) >= 13:
                    cols[8] = "Module_Brand"
                    cols[9] = "Module_Model"
                    cols[10] = "Module_Qty"
                    cols[11] = "Inverter_Brand"
                    cols[12] = "Inverter_Model_Qty"  # 暫存欄位

                    df.columns = cols

                    # 自動將 "型號*量" 拆成 "Inverter_Model" 與 "Inverter_Qty"
                    split_cols = df["Inverter_Model_Qty"].astype(str).str.split(r"[*xX\s]+", expand=True)
                    df["Inverter_Model"] = split_cols[0] if split_cols.shape[1] > 0 else None
                    df["Inverter_Qty"] = split_cols[1] if split_cols.shape[1] > 1 else None

                    df.drop(columns=["Inverter_Model_Qty"], inplace=True, errors="ignore")

                else:
                    df["Module_Brand"] = None
                    df["Module_Model"] = None
                    df["Module_Qty"] = None
                    df["Inverter_Brand"] = None
                    df["Inverter_Model"] = None
                    df["Inverter_Qty"] = None

            except Exception as e:
                print(f"⚠️ 分頁 {sheet_name} 略過設備欄位處理 ({e})")
                df["Module_Brand"] = None
                df["Module_Model"] = None
                df["Module_Qty"] = None
                df["Inverter_Brand"] = None
                df["Inverter_Model"] = None
                df["Inverter_Qty"] = None

            # 3. 套用聯絡人與基本資料對應字典
            df = df.rename(columns=infos_mapping)
            df["Source_Sheet"] = sheet_name
            dfs_to_concat.append(df)

    if not dfs_to_concat:
        if verbose:
            print("❌ 沒有找到基本資料的分頁")
        return

    if verbose:
        print("🔄 [步驟 2] 正在合併所有分頁...")
    long_df = pd.concat(dfs_to_concat, ignore_index=True)

    if verbose:
        print("🔄 [步驟 3] 正在篩選有效欄位...")
    valid_cols = list(infos_mapping.values()) + ["Source_Sheet"]
    existing_cols = [col for col in valid_cols if col in long_df.columns]
    clean_info_df = long_df[existing_cols].copy()

    if verbose:
        print("🔄 [步驟 4] 正在進行字串清洗...")

    # 設定所有資料初始值為字串
    dirty_na = {"", "nan", "none", "null", "<na>"}
    for col in clean_info_df.columns:
        s = clean_info_df[col]
        cleaned = s.astype(object).where(s.isna(), s.astype(str).str.strip())
        is_dirty = cleaned.notna() & cleaned.str.lower().isin(dirty_na)
        clean_info_df[col] = cleaned.where(~is_dirty, other=None)

    clean_info_df["Module_Qty"] = pd.to_numeric(clean_info_df["Module_Qty"], errors = 'coerce')
    clean_info_df["Inverter_Qty"] = pd.to_numeric(clean_info_df["Inverter_Qty"], errors = 'coerce')

    if verbose:
        print(f"🔄 [步驟 5] 正在寫入 SQLite 資料庫 ({db_path})...")
    with sqlite3.connect(db_path) as conn:
        clean_info_df.to_sql("clean_info", conn, if_exists="replace", index=False)

    if verbose:
        print("🎉 【進度表】 欄位對應與資料已成功寫入 SQLite (`clean_info`)！")

    return clean_info_df

# ==========================================
# 第四區：核心萬能模組 3：基本資料 2 (案件進度追蹤) Pipeline
# ==========================================
def run_case_input(
    excel_path="02_process/案件進度追蹤.xlsx", 
    sheet_names=case_info_sheets, 
    mapping=case_info_mapping, 
    db_path="03_output/staging.db",
    verbose: bool = False
):
    """【Extract 階段】讀取多個分頁並初步整合成 Raw DataFrame
        從第二列開始讀取"""
    
    if verbose:
        print("🔄 正在讀取 [案件進度追蹤] Excel 檔案...")
    all_sheets = pd.read_excel(excel_path, sheet_names, header = 1)
    dfs_to_concat= []

    for sheet_name, df in  all_sheets.items():
        if not df.empty:
            df.columns = df.columns.astype(str).str.replace(r"[\n\r]", "", regex = True).str.strip()
            cols = list(df.columns)

            try:
                if sheet_name in sheet_names:
                    cols[9] = "Module_Brand"
                    cols[10] = "Module_Model"
                    cols[11] = "Module_Qty"
                    cols[12] = "Inverter_Brand"
                    cols[13] = "Inverter_Model"
                    cols[14] = "Inverter_Qty"
                    df.columns = cols

                else:
                    df["Module_Brand"] = None
                    df["Module_Model"] = None
                    df["Module_Qty"] = None
                    df["Inverter_Brand"] = None
                    df["Inverter_Model"] = None
                    df["Inverter_Qty"] = None

            except Exception as e:
                print(f"⚠️ 分頁 {sheet_name} 略過設備欄位處理 ({e})")

            df = df.rename(columns=mapping)
            df["Source_Sheet"] = sheet_name
            dfs_to_concat.append(df)

    if not dfs_to_concat:
        raise ValueError("❌ 沒有找到任何有效的分頁資料")

    raw_df = pd.concat(dfs_to_concat, ignore_index = True)

    #篩選有效欄位
    valid_cols = list(mapping.values()) + ["Source_Sheet"]
    existing_cols = [col for col in valid_cols if col in raw_df.columns]
    clean_case_df = raw_df[existing_cols].copy()

    # 進行資料合併
    if "Owner_Name" in clean_case_df.columns:
        if isinstance(clean_case_df["Owner_Name"], pd.DataFrame):
            clean_case_df["Owner_Name"] = clean_case_df["Owner_Name"].bfill(axis=1).iloc[:, 0]
            clean_case_df = clean_case_df.loc[:, ~clean_case_df.columns.duplicated()]

    # 向右填滿被合併的 Case_Name
    target_cols = [c for c in ["Case_Name", "Owner_Name"] if c in clean_case_df.columns]

    if len(target_cols) == 2:
        missing_case = clean_case_df["Case_Name"].isna()
        clean_case_df.loc[missing_case, "Case_Name"] = (
            clean_case_df.loc[missing_case, target_cols]
            .bfill(axis=1)["Case_Name"]
        )

    if "Case_Name" in clean_case_df.columns and "Source_Sheet" in clean_case_df.columns:
        # 1. 產生每個案件獨立的群組 ID
        clean_case_df["Case_Group"] = clean_case_df.groupby("Source_Sheet")["Case_Name"].transform(lambda x: x.notnull().cumsum())
        
        # 2. 定義「只有這些主檔欄位」才需要向下填補
        parent_cols_to_fill = ["Owner_Name", "Case_Name", "Address", "Owner_Company", "Module_Brand", "Inverter_Brand"]
        
        # 3. 透過 transform 或指定欄位進行 ffill
        for col in parent_cols_to_fill:
            if col in clean_case_df.columns:
                clean_case_df[col] = clean_case_df.groupby(["Source_Sheet", "Case_Group"])[col].transform(lambda x: x.ffill())
        
        # 4. 移除暫時的 Case_Group 欄位
        if "Case_Group" in clean_case_df.columns:
            clean_case_df = clean_case_df.drop(columns=["Case_Group"])

    #設定所有資料初始值為字串
    dirty_na = {"", "nan", "none", "null", "<na>"}
    for col in clean_case_df.columns:
        s = clean_case_df[col]
        cleaned = s.astype(object).where(s.isna(), s.astype(str).str.strip())
        is_dirty = cleaned.notna() & cleaned.str.lower().isin(dirty_na)
        clean_case_df[col] = cleaned.where(~is_dirty, other=None)

    clean_case_df["Capacity"] = pd.to_numeric(clean_case_df["Capacity"], errors = 'coerce')
    #clean_case_df["Module_Qty"] = pd.to_numeric(clean_case_df["Module_Qty"], errors = 'coerce')
    #clean_case_df["Inverter_Qty"] = pd.to_numeric(clean_case_df["Inverter_Qty"], errors = 'coerce')
    clean_case_df["FIT"] = pd.to_numeric(clean_case_df["FIT"], errors = 'coerce')

    if verbose:
        print(f"🔄 正在將案件進度追蹤寫入 SQLite ({db_path})...")
    with sqlite3.connect(db_path) as conn:
        clean_case_df.to_sql("clean_case", conn, if_exists="replace", index=False)
    if verbose:
        print("🎉 【案件進度追蹤】 資料已成功寫入 SQLite！")

    return clean_case_df

def run_all_input(db_path: str = "03_output/staging.db") -> None:
    """【階段一總入口】一鍵匯入所有原始 Excel 至 staging.db（Extract & Load）。"""
    run_power_input(db_path=db_path)
    run_info_input(db_path=db_path)
    run_case_input(db_path=db_path)
