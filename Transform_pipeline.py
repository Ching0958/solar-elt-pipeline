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

        # 2. 統一欄位名稱為英文（與全資料庫命名風格一致）
        df_contacts = df_contacts.rename(columns={
            "聯絡人": "Contact_Name",
            "電話": "Contact_Phone",
            "聯絡人備註": "Contact_Note",
        })
        contact_cols = [c for c in ["Case_ID", "Contact_Name", "Contact_Phone", "Contact_Note"] if c in df_contacts.columns]
        tables["contacts"] = df_contacts[contact_cols]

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
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    with sqlite3.connect(db_path) as conn:
        df_power = pd.read_sql(f"SELECT * FROM {power_table}", conn)
        df_cases = pd.read_sql(f"SELECT * FROM {cases_table}", conn)

        df_power["Case_Name"] = df_power["Case_Name"].replace(case_name_mapping)
        df_cases["Case_Name"] = df_cases["Case_Name"].replace(case_name_mapping)

        # =================================================================
        # 步驟 0：雙表對照 Capacity 與 Case_Type，挖出不一致案件（含特登工廠規則）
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

            cap_diff_mask = pd.Series(False, index=check_merged.index)
            if "Capacity" in check_cols:
                both_na_cap = check_merged["Capacity_Cases"].isna() & check_merged["Capacity_Power"].isna()
                close_cap = np.isclose(
                    check_merged["Capacity_Cases"], check_merged["Capacity_Power"], atol=0.1, equal_nan=False
                )
                cap_diff_mask = ~(both_na_cap | close_cap)

            type_diff_mask = pd.Series(False, index=check_merged.index)
            if "Case_Type" in check_cols:
                t_cases = check_merged["Case_Type_Cases"].astype("string").str.replace(r"\s+", "", regex=True)
                t_power = check_merged["Case_Type_Power"].astype("string").str.replace(r"\s+", "", regex=True)

                both_na_type = t_cases.isna() & t_power.isna()
                same_type = (t_cases == t_power).fillna(False)

                te_deng_match = (
                    ((t_cases == "特登工廠") & (t_power == "工廠"))
                    | ((t_power == "特登工廠") & (t_cases == "工廠"))
                ).fillna(False)

                type_diff_mask = ~(both_na_type | same_type | te_deng_match)

            mismatch_df = check_merged[cap_diff_mask | type_diff_mask].copy()
            if len(mismatch_df) > 0:
                if "Capacity" in check_cols:
                    mismatch_df["Cap_Diff(Cases-Power)"] = (
                        mismatch_df["Capacity_Cases"] - mismatch_df["Capacity_Power"]
                    ).round(2)
                if verbose:
                    print(f"⚠️ 異常偵測：發現 {len(mismatch_df)} 筆案件在兩表中的 Capacity 或 Case_Type 不一致！")

        # =================================================================
        # 步驟 1：先抓出未建檔孤兒案場（unmatched_cases），再統一併入 cases 主表並重編 CS_001
        # =================================================================
        unmatched_mask = ~df_power["Case_Name"].isin(df_cases["Case_Name"])
        unmatched_df = (
            df_power[unmatched_mask][["Case_Name", "Year_Month", "Monthly_Production", "Capacity"]]
            .drop_duplicates(subset=["Case_Name"])
            .reset_index(drop=True)
        )
        if "Year_Month" in unmatched_df.columns:
            unmatched_df["Year_Month"] = pd.to_datetime(unmatched_df["Year_Month"], errors="coerce").dt.strftime("%Y-%m")

        if len(unmatched_df) > 0:
            if verbose:
                print(f"⚠️ 警告：共有 {len(unmatched_df)} 個案場在 cases 主表中未建檔，將記錄於稽核表並自動併入 cases。")

            sort_cols = ["Year_Month"] if "Year_Month" in df_power.columns else []
            latest_unmatched = (
                df_power[unmatched_mask]
                .sort_values(sort_cols)
                .groupby("Case_Name", as_index=False)
                .last()
            )
            sync_cols = [
                c for c in ["Case_Name", "Capacity", "Case_Type", "Set_Up_Date", "MO_Responsibility"]
                if c in latest_unmatched.columns
            ]
            new_cases = latest_unmatched[sync_cols].copy()
            new_cases["Source_Sheet"] = "發電量表自動補建"
            df_cases = pd.concat([df_cases, new_cases], ignore_index=True)

        # 統一重編全主表 Case_ID 為 CS_001, CS_002...（確保補建案場也有正式編號）
        if len(unmatched_df) > 0:
            if verbose:
                print(f"⚠️ 警告：共有 {len(unmatched_df)} 個案場在 cases 主表中未建檔，將記錄於稽核表並自動併入 cases。")

            sort_cols = ["Year_Month"] if "Year_Month" in df_power.columns else []
            latest_unmatched = (
                df_power[unmatched_mask]
                .sort_values(sort_cols)
                .groupby("Case_Name", as_index=False)
                .last()
            )
            sync_cols = [
                c for c in ["Case_Name", "Capacity", "Case_Type", "Set_Up_Date", "MO_Responsibility"]
                if c in latest_unmatched.columns
            ]
            new_cases = latest_unmatched[sync_cols].copy()
            new_cases["Source_Sheet"] = "發電量表自動補建"

            # 接續現有 cases 筆數往下編 CS_xxx，不改動原本已配發好的 CS_001~CS_045！
            start_idx = len(df_cases) + 1
            new_cases.insert(0, "Case_ID", [f"CS_{i:03d}" for i in range(start_idx, start_idx + len(new_cases))])

            df_cases = pd.concat([df_cases, new_cases], ignore_index=True)
        df_cases = df_cases.drop_duplicates(subset=["Case_Name"], keep="first").reset_index(drop=True)

        # 只針對「新併入且 Case_ID 為空值」的孤兒案場往下接續編號，不動原本已綁定子表的編號！
        missing_id_mask = df_cases["Case_ID"].isna()
        if missing_id_mask.any():
            existing_nums = (
                df_cases.loc[~missing_id_mask, "Case_ID"]
                .astype(str)
                .str.extract(r"CS_(\d+)")[0]
                .dropna()
                .astype(int)
            )
            start_idx = (existing_nums.max() + 1) if not existing_nums.empty else 1
            n_missing = int(missing_id_mask.sum())
            df_cases.loc[missing_id_mask, "Case_ID"] = [
                f"CS_{i:03d}" for i in range(start_idx, start_idx + n_missing)
            ]

            unmatched_city_map = load_mapping("unmatched_city_mapping") or {}
        if len(unmatched_df) > 0 and unmatched_city_map:
            mapped_addr = df_cases[df_cases["Case_Name"].isin(unmatched_df["Case_Name"])][["Case_ID", "Case_Name"]].copy()
            mapped_addr["City"] = mapped_addr["Case_Name"].map(unmatched_city_map)
            valid_new_addr = mapped_addr.dropna(subset=["City"])[["Case_ID", "City"]].copy()

            if not valid_new_addr.empty:
                df_addr_existing = pd.read_sql("SELECT * FROM case_address", conn)
                for col in df_addr_existing.columns:
                    if col not in valid_new_addr.columns:
                        valid_new_addr[col] = None
                valid_new_addr = valid_new_addr[df_addr_existing.columns]
                df_addr_updated = pd.concat([df_addr_existing, valid_new_addr], ignore_index=True).drop_duplicates(subset=["Case_ID", "City", "Address"])
                df_addr_updated.to_sql("case_address", conn, if_exists="replace", index=False)

        # =================================================================
        # 步驟 2：從發電量表切出屬性，更新/補齊 cases 主表
        # =================================================================
        extract_cols = [c for c in ["MO_Responsibility", "Set_Up_Date", "FIT"] if c in df_power.columns]
        conflict_attrs = pd.DataFrame()

        if extract_cols:
            # 1. 檢查維運單位與掛表日是否有跨月衝突（FIT 視需求決定是否列入，這裡維持原本兩欄）
            check_conflict_cols = [c for c in ["MO_Responsibility", "Set_Up_Date"] if c in df_power.columns]
            if check_conflict_cols:
                distinct_attrs = df_power[["Case_Name"] + check_conflict_cols].drop_duplicates()
                conflict_attrs = (
                    distinct_attrs[distinct_attrs.duplicated(subset=["Case_Name"], keep=False)]
                    .sort_values("Case_Name")
                )

            # 2. 依年月排序，取每個案場最新一筆非空值
            sort_cols = ["Year_Month"] if "Year_Month" in df_power.columns else []
            df_site_attrs = (
                df_power.sort_values(sort_cols)
                .groupby("Case_Name", as_index=False)[extract_cols]
                .last()
            )

            # 3. MO_Responsibility 與 Set_Up_Date 直接以發電表為準；FIT 則保留「主表優先、空值才補」
            overwrite_cols = [c for c in ["MO_Responsibility", "Set_Up_Date"] if c in df_site_attrs.columns]
            df_cases = df_cases.drop(columns=overwrite_cols, errors="ignore")

            df_cases = pd.merge(
                df_cases,
                df_site_attrs,
                on="Case_Name",
                how="left",
                suffixes=("", "_power"),
            )

            # 若 cases 原本的 FIT 是空的，用發電表的 FIT_power 補上
            if "FIT_power" in df_cases.columns:
                if "FIT" in df_cases.columns:
                    df_cases["FIT"] = df_cases["FIT"].combine_first(df_cases["FIT_power"])
                else:
                    df_cases["FIT"] = df_cases["FIT_power"]
                df_cases = df_cases.drop(columns=["FIT_power"])

            # 4. 格式化掛表日期並寫回資料庫
            if "Set_Up_Date" in df_cases.columns:
                df_cases["Set_Up_Date"] = pd.to_datetime(
                    df_cases["Set_Up_Date"], errors="coerce"
                ).dt.strftime("%Y-%m-%d")

            # 5. 先清掉 df_cases 原本 Case_Type 裡的空白（例如 "特登 工廠" -> "特登工廠"）
            if "Case_Type" in df_cases.columns:
                df_cases["Case_Type"] = df_cases["Case_Type"].astype("string").str.replace(r"\s+", "", regex=True)

            # 找出發電量表裡標記為「特登工廠」（含「特登 工廠」）的案場名單
            if "Case_Type" in df_power.columns:
                power_type_clean = df_power["Case_Type"].astype("string").str.replace(r"\s+", "", regex=True)
                te_deng_in_power = set(df_power.loc[power_type_clean == "特登工廠", "Case_Name"].dropna())

                # 若主表目前寫「工廠」或空值，且發電表寫「特登工廠」，統一升級為「特登工廠」
                upgrade_mask = (
                    df_cases["Case_Name"].isin(te_deng_in_power)
                    & (df_cases["Case_Type"].isin(["工廠"]) | df_cases["Case_Type"].isna())
                )
                df_cases.loc[upgrade_mask, "Case_Type"] = "特登工廠"


            df_cases = df_cases[[c for c in cases_col_order if c in df_cases.columns]]
            df_cases.to_sql(cases_table, conn, if_exists="replace", index=False)

        # =================================================================
        # 步驟 3：LEFT JOIN 串接 Case_ID、Capacity 與 Set_Up_Date，寫入 power_records
        # =================================================================
        redundant_cols = ["Case_Type", "MO_Responsibility", "Set_Up_Date", "Year"]
        df_power_clean = df_power.drop(columns=redundant_cols, errors="ignore")

        df_merged = pd.merge(
            df_power_clean,
            df_cases[["Case_ID", "Case_Name", "Capacity", "Set_Up_Date"]],
            on="Case_Name",
            how="left",
            suffixes=("_power", "_cases"),
        )

        if "Capacity_power" in df_merged.columns:
            df_merged["Capacity"] = df_merged["Capacity_cases"].combine_first(df_merged["Capacity_power"])
            df_merged = df_merged.drop(columns=["Capacity_power", "Capacity_cases"])

        # 從 case_address 串接 City（Case_ID 保持字串，不轉數字！）
        df_addr = pd.read_sql("SELECT DISTINCT Case_ID, City FROM case_address", conn)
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

        df_merged["Year_Month"] = pd.to_datetime(df_merged["Year_Month"], format="mixed").dt.strftime("%Y-%m")

        # 調整欄位順序，納入 Set_Up_Date
        power_order = [
            "Case_ID", "Case_Name", "City", "Set_Up_Date", "Hour",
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
                    p.Set_Up_Date,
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
                Set_Up_Date,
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
