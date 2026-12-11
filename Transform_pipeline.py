import sqlite3
import pandas as pd
import numpy as np
from utils.normalization import normalize_case_data
from utils.excel_helper import load_mapping
import logging

logger = logging.getLogger("EnergyPipeline.Transform")

case_name_mapping = load_mapping("case_name_mapping") 

cases_col_order = [
    "Case_ID", "Case_Name", "Case_Type", "Set_Up_Date",
    "PV_Num", "Apply_Num", "Contract_Company", "Owner_Name",
    "MO_Responsibility", "Capacity", "FIT", "Official_Name", "Source_Sheet",
]

sunshine_hour_rows = [
    ("臺北市", 2.5), ("新北市", 2.5), ("基隆市", 2.5), ("宜蘭縣", 2.5),
    ("桃園市", 3.0), ("花蓮縣", 3.0), ("新竹市", 3.0), ("新竹縣", 3.0),
    ("苗栗縣", 3.5), ("臺中市", 3.5), ("彰化縣", 3.5), ("南投縣", 3.5),
    ("雲林縣", 3.5), ("臺東縣", 3.5), ("金門縣", 3.5),
    ("嘉義市", 4.0), ("嘉義縣", 4.0), ("臺南市", 4.0), ("高雄市", 4.0), ("澎湖縣", 4.0),
    ("屏東縣", 4.5),
]

region_prefix_to_city = {
    "台北": "臺北市", "臺北": "臺北市", "新北": "新北市", "桃園": "桃園市",
    "台中": "臺中市", "臺中": "臺中市", "台南": "臺南市", "臺南": "臺南市",
    "高雄": "高雄市", "基隆": "基隆市", "苗栗": "苗栗縣", "彰化": "彰化縣",
    "南投": "南投縣", "雲林": "雲林縣", "屏東": "屏東縣", "宜蘭": "宜蘭縣",
    "花蓮": "花蓮縣", "台東": "臺東縣", "臺東": "臺東縣", "澎湖": "澎湖縣",
    "金門": "金門縣", "連江": "連江縣",
}


def build_sunshine_table(
    db_path: str = "03_output/staging.db",
    table_name: str = "sunshine_hour",
) -> pd.DataFrame:
    df_sunshine = pd.DataFrame(sunshine_hour_rows, columns=["City", "Hour"])
    with sqlite3.connect(db_path) as conn:
        df_sunshine.to_sql(table_name, conn, if_exists="replace", index=False)
    return df_sunshine

def run_case_transform(
    db_path: str = "03_output/staging.db",
    source_table: str = "final_case",
    verbose: bool = False
    ) -> dict[str, pd.DataFrame]:
    """讀取 final_case -> 套用名稱對照並保留 Official_Name -> 正規化拆表 -> 寫回資料庫。"""

    with sqlite3.connect(db_path) as conn:
        df = pd.read_sql(f"SELECT * FROM {source_table}", conn)

        df["Case_Name"] = df["Case_Name"].replace(case_name_mapping)

        tables = normalize_case_data(df)

        tables["cases"] = tables["cases"][[c for c in cases_col_order if c in tables["cases"].columns]]

        # 讀取 final_case_contacts 並串接真正的 Case_ID
        df_contacts = pd.read_sql("SELECT * FROM final_case_contacts", conn)
        df_contacts["Case_Name"] = df_contacts["Case_Name"].replace(case_name_mapping)

        # 1. 丟掉原本 Excel 的暫存編號欄（若存在），串接 cases 主表真正的 Case_ID
        df_contacts = df_contacts.drop(columns=["Contact_ID", "第幾行"], errors="ignore")
        df_contacts = pd.merge(tables["cases"][["Case_ID", "Case_Name"]], df_contacts, on="Case_Name", how="right")
        df_contacts["Case_ID"] = pd.to_numeric(df_contacts["Case_ID"], errors="coerce").astype("Int64")

        # 2. 統一欄位名稱為英文（與全資料庫命名風格一致）
        df_contacts = df_contacts.rename(columns={
            "聯絡人": "Contact_Name",
            "電話": "Contact_Phone",
            "聯絡人備註": "Contact_Note",
        })

        tables["contacts"] = df_contacts

        if verbose:
            print(f"主表 (cases) 筆數: {len(tables['cases'])}")
            print(f"聯絡人表 (contacts) 筆數: {len(tables['contacts'])}")
            print(f"模組表 (case_module) 筆數: {len(tables['case_module'])}")
            print(f"逆變器表 (case_inverter) 筆數: {len(tables['case_inverter'])}")
            print(f"地址表 (case_address) 筆數: {len(tables['case_address'])}")

        for table_name, table_df in tables.items():
            table_df.to_sql(table_name, conn, if_exists="replace", index=False)

        if verbose:
            print(f"✅ 正規化拆表完成（5 張表），已全數寫入 {db_path}！")

    return tables

def run_power_transform(
    db_path: str = "03_output/staging.db",
    power_table: str = "final_monthly_production",
    cases_table: str = "cases",
    output_table: str = "power_records",
    verbose: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    1. 讀取發電量表並套用名稱對照
    2. 雙表對照 Capacity 與 Case_Type，挖出不一致案件
    3. 將 MO_Responsibility 與 Set_Up_Date 從發電表切出，併入 cases 主表並寫回資料庫
    4. 與 cases 主表 JOIN 補上 Case_ID、計算發電效率，並卸除冗餘欄位後寫入 power_records
    """
    with sqlite3.connect(db_path) as conn:
        df_power = pd.read_sql(f"SELECT * FROM {power_table}", conn)
        df_cases = pd.read_sql(f"SELECT * FROM {cases_table}", conn)

        # 同步套用名稱對照，確保兩邊案名 100% 一致
        df_power["Case_Name"] = df_power["Case_Name"].replace(case_name_mapping)

        # =================================================================
        # 步驟 0：雙表對照 Capacity 與 Case_Type，挖出不一致案件
        # =================================================================
        check_cols = ["Case_Name"]
        if "Capacity" in df_power.columns:
            check_cols.append("Capacity")
        if "Case_Type" in df_power.columns:
            check_cols.append("Case_Type")

        mismatch_df = pd.DataFrame()
        if len(check_cols) > 1:
            power_distinct = df_power[check_cols].drop_duplicates()
            cases_subset = df_cases[["Case_ID"] + check_cols]

            check_merged = pd.merge(
                cases_subset,
                power_distinct,
                on="Case_Name",
                how="inner",
                suffixes=("_Cases", "_Power"),
            )

            # 檢查 Capacity 是否一致
            cap_diff_mask = pd.Series(False, index=check_merged.index)
            if "Capacity" in check_cols:
                both_na_cap = check_merged["Capacity_Cases"].isna() & check_merged["Capacity_Power"].isna()
                close_cap = np.isclose(
                    check_merged["Capacity_Cases"], check_merged["Capacity_Power"], atol=0.1, equal_nan=False
                )
                cap_diff_mask = ~(both_na_cap | close_cap)

            # 檢查 Case_Type 是否一致
            type_diff_mask = pd.Series(False, index=check_merged.index)
            if "Case_Type" in check_cols:
                both_na_type = check_merged["Case_Type_Cases"].isna() & check_merged["Case_Type_Power"].isna()
                same_type = check_merged["Case_Type_Cases"] == check_merged["Case_Type_Power"]
                type_diff_mask = ~(both_na_type | same_type)

            mismatch_df = check_merged[cap_diff_mask | type_diff_mask].copy()
            if len(mismatch_df) > 0: 
                if "Capacity" in check_cols:
                    mismatch_df["Cap_Diff(Cases-Power)"] = (
                        mismatch_df["Capacity_Cases"] - mismatch_df["Capacity_Power"]
                    ).round(2)
                if verbose:
                    print(f"⚠️ 異常偵測：發現 {len(mismatch_df)} 筆案件在兩表中的 Capacity 或 Case_Type 不一致！")

        # =================================================================
        # 步驟 1：從發電量表切出 MO_Responsibility 與 Set_Up_Date，併入 cases 主表
        # =================================================================
        extract_cols = [c for c in ["MO_Responsibility", "Set_Up_Date"] if c in df_power.columns]
        conflict_attrs = pd.DataFrame()
        
        if extract_cols:
            # 先檢查是否有同一案場的 MO_Responsibility 或 Set_Up_Date 不一致的情況
            distinct_attrs = df_power[["Case_Name"] + extract_cols].drop_duplicates()
            conflict_attrs = (
                distinct_attrs[distinct_attrs.duplicated(subset=["Case_Name"], keep=False)]
                .sort_values("Case_Name")
            )
            if not conflict_attrs.empty:
                if verbose:
                    print(f"警告：發現 {conflict_attrs['Case_Name'].nunique()} 個案場的維運單位或掛表日不一致！")

            # 依 Year_Month 排序，取每個案場最新一筆紀錄的屬性值
            sort_cols = ["Year_Month"] if "Year_Month" in df_power.columns else []
            df_site_attrs = (
                df_power.sort_values(sort_cols)
                .groupby("Case_Name", as_index=False)[extract_cols]
                .last()
            )

            # 先移除 cases 主表可能已存在的同名欄位，再透過 LEFT JOIN 併入最新值並寫回資料庫
            df_cases = df_cases.drop(columns=extract_cols, errors="ignore")
            df_cases = pd.merge(df_cases, df_site_attrs, on="Case_Name", how="left")

            df_cases = df_cases[[c for c in cases_col_order if c in df_cases.columns]]

            df_cases["Set_Up_Date"] = pd.to_datetime(
                df_cases["Set_Up_Date"], errors = "coerce"
                ).dt.strftime("%Y-%m-%d")

            df_cases.to_sql(cases_table, conn, if_exists="replace", index=False)
            if verbose:
                print(f"ℹ️ 已將 {extract_cols} 切出並更新寫入 {cases_table} 主表！")

        # =================================================================
        # 步驟 2：LEFT JOIN 串接 Case_ID 與主表 Capacity，並卸除 power_records 冗餘欄位
        # =================================================================
        redundant_cols = ["Case_Type", "MO_Responsibility", "Set_Up_Date", "Source_Year"]
        df_power_clean = df_power.drop(columns=redundant_cols, errors="ignore")

        df_merged = pd.merge(
            df_power_clean,
            df_cases[["Case_ID", "Case_Name", "Capacity"]],
            on="Case_Name",
            how="left",
            suffixes=("_power", "_cases"),
        )

        # 容量互補：優先用 cases 主表容量，若主表找不到則用發電表原容量救援！
        if "Capacity_power" in df_merged.columns:
            df_merged["Capacity"] = df_merged["Capacity_cases"].combine_first(df_merged["Capacity_power"])
            df_merged = df_merged.drop(columns=["Capacity_power", "Capacity_cases"])

        df_merged["Case_ID"] = pd.to_numeric(df_merged["Case_ID"], errors="coerce").astype("Int64")

        # 從 case_address 串接 City 進 power_records
        df_addr = pd.read_sql("SELECT DISTINCT Case_ID, City FROM case_address", conn)
        df_addr["Case_ID"] = pd.to_numeric(df_addr["Case_ID"], errors="coerce").astype("Int64")
        df_merged = pd.merge(df_merged, df_addr, on="Case_ID", how="left")

        if "Region" in df_merged.columns:
            fallback_city = (
                df_merged["Region"]
                .astype("string")
                .str.strip()
                .str[:2]
                .map(region_prefix_to_city)
            )
            df_merged["City"] = df_merged["City"].fillna(fallback_city)
            df_merged = df_merged.drop(columns=["Region"], errors="ignore")

        df_sun = pd.read_sql("SELECT City, Hour FROM sunshine_hour", conn)
        df_merged = pd.merge(df_merged, df_sun, on="City", how="left")


         # 調整 Year_Month 格式，只顯示「年-月」
        df_merged["Year_Month"] = pd.to_datetime(df_merged["Year_Month"], format="mixed").dt.strftime("%Y-%m")

        # 檢查是否有孤兒資料
        unmatched_df = (
            df_merged[df_merged["Case_ID"].isna()][["Case_Name", "Year_Month", "Monthly_Production", "Capacity"]]
            .drop_duplicates(subset=["Case_Name"])
            .reset_index(drop=True)
        )
        if len(unmatched_df) > 0:
            if verbose:
                print(f"⚠️ 警告：共有 {len(unmatched_df)} 個案場名稱在 cases 主表中找不到對應：{list(unmatched_df['Case_Name'])}")

        # 調整欄位順序，讓識別與維度欄位排在前面
        power_order = [
            "Case_ID", "Case_Name", "City", "Hour",
            "Capacity", "FIT", "Year_Month", "Monthly_Production",
        ]
        df_merged = df_merged[[c for c in power_order if c in df_merged.columns]]


        df_merged.to_sql(output_table, conn, if_exists="replace", index=False)
        if verbose:
            print(f"✅ 發電量關聯完成，共 {len(df_merged)} 筆，已寫入 {output_table}！")


    return df_merged, mismatch_df, conflict_attrs, unmatched_df

def run_metrics_view(
    db_path: str = "03_output/staging.db",
    power_table: str = "power_records",
    sunshine_table: str = "sunshine_hour",
    view_name: str = "power_metrics",
) -> pd.DataFrame:
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT type FROM sqlite_master WHERE name = ? AND type IN ('table', 'view')",
            (view_name,),
        ).fetchone()
        if row:
            drop_kind = "VIEW" if row[0] == "view" else "TABLE"
            conn.execute(f'DROP {drop_kind} "{view_name}";')

        conn.execute(f"""
            CREATE VIEW {view_name} AS
            WITH base AS (
                SELECT
                    p.Case_ID,
                    p.Case_Name,
                    p.City,
                    p.Capacity,
                    p.FIT,
                    p.Year_Month,
                    p.Monthly_Production,
                    COALESCE(p.Hour, s.Hour) AS Hour,
                    CAST(
                        strftime('%d', date(p.Year_Month || '-01', '+1 month', '-1 day'))
                        AS REAL
                    ) AS days_in_month
                FROM {power_table} p
                LEFT JOIN {sunshine_table} s ON p.City = s.City
            ),
            calc AS (
                SELECT
                    *,
                    CASE
                        WHEN Capacity > 0 AND days_in_month > 0
                        THEN Monthly_Production / (Capacity * days_in_month)
                    END AS daily_per_kwp
                FROM base
            )
            SELECT
                Case_ID,
                Case_Name,
                City,
                Capacity,
                FIT,
                Year_Month,
                Monthly_Production,
                ROUND(daily_per_kwp, 2) AS Daily_Per_kWp,
                ROUND(daily_per_kwp * FIT, 2) AS Daily_Per_kWp_Revenue,
                ROUND(AVG(Monthly_Production) OVER (PARTITION BY Case_Name), 2) AS Monthly_Avg_Production,
                ROUND(SUM(Monthly_Production) OVER (PARTITION BY Case_Name, substr(Year_Month, 1, 4)), 2) AS Annually_Production,
                ROUND((daily_per_kwp / NULLIF(Hour, 0)) * 100, 1) AS Sunshine_Achieve_Pct
            FROM calc;
        """)
        df_metrics = pd.read_sql(f"SELECT * FROM {view_name}", conn)

    return df_metrics

def run_all_transform(
    db_path: str = "03_output/staging.db",
    verbose: bool = False,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame]]:
    """【階段三總入口】一鍵完成正規化拆表、屬性歸位、指標計算，並回傳轉換層異常字典。"""
    df_sunshine = build_sunshine_table(db_path=db_path)
    
    tables = run_case_transform(db_path=db_path, verbose=verbose)
    df_power_records, mismatch_df, conflict_attrs, unmatched_df = run_power_transform(
        db_path=db_path, verbose=verbose
    )

    df_metrics = run_metrics_view(db_path=db_path)

    with sqlite3.connect(db_path) as conn:
        tables["cases"] = pd.read_sql("SELECT * FROM cases", conn)

        # 將轉換層抓出的 3 張異常表統一以 audit_ 前綴寫入資料庫
        mismatch_df.to_sql("audit_cross_mismatch", conn, if_exists="replace", index=False)
        conflict_attrs.to_sql("audit_attr_conflict", conn, if_exists="replace", index=False)
        unmatched_df.to_sql("audit_unmatched_cases", conn, if_exists="replace", index=False)
        
    transform_issues = {
        "3_跨表容量與類型異常": mismatch_df,
        "4_跨月屬性衝突": conflict_attrs,
        "5_未建檔孤兒案場": unmatched_df,
    }

    return df_sunshine, tables, df_power_records, transform_issues, df_metrics
