import sqlite3
import pandas as pd
import numpy as np
from utils.excel_helper import load_mapping


case_name_mapping = load_mapping("case_name_mapping")


def normalize_case_data(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """將案場寬表正規化拆分為 4 張表：cases、contacts、case_module、case_inverter。"""
    valid_df = df.dropna(subset=["Case_Name"]).copy()

    valid_df["Official_Name"] = valid_df["Case_Name"]
    valid_df["Case_Name"] = valid_df["Case_Name"].replace(case_name_mapping)

        # 將主表的 "廠房" 統一標準化為 "工廠"（保留 "特登工廠" 不變）
    if "Case_Type" in valid_df.columns:
        valid_df["Case_Type"] = valid_df["Case_Type"].replace({"廠房": "工廠"})

    # 1. 建立獨立聯絡人主檔 contacts (PK: Contact_ID)
    #contact_cols = ["Contact_Name", "Contact_Phone"]
    #df_contacts = (
    #    valid_df[contact_cols]
    #    .dropna(subset=contact_cols, how="all")
    #    .drop_duplicates(subset=contact_cols)
    #    .reset_index(drop=True)
    #)
    #df_contacts.insert(0, "Contact_ID", range(1, len(df_contacts) + 1))

    # 2. 建立案場主表 cases (PK: Case_ID, FK: Contact_ID，含 Official_Name)
    case_base_cols = [
        "Case_Name", "Official_Name", "PV_Num", "Apply_Num", "Case_Type",
        "Contract_Company", "Owner_Name", "Capacity", "FIT", "Source_Sheet"
    ]

    df_cases = (
        valid_df[case_base_cols]
        .drop_duplicates(subset=["Case_Name"])
        .reset_index(drop=True)
    )
    df_cases.insert(0, "Case_ID", range(1, len(df_cases) + 1))

    case_id_map = df_cases.set_index("Case_Name")["Case_ID"]

    #df_cases_temp = (
    #    valid_df[case_base_cols + contact_cols]
    #    .drop_duplicates(subset=["Case_Name"])
    #    .merge(df_contacts, on=contact_cols, how="left")
    #)
    #df_cases_temp["Contact_ID"] = df_cases_temp["Contact_ID"].astype("Int64")
    #df_cases = df_cases_temp[case_base_cols + ["Contact_ID"]].reset_index(drop=True)
    #df_cases.insert(0, "Case_ID", range(1, len(df_cases) + 1))

    #case_id_map = df_cases.set_index("Case_Name")["Case_ID"]

    # 3. 拆分模組明細子表 case_module
    module_cols = ["Module_Brand", "Module_Model", "Module_Qty"]
    df_module = (
        valid_df[["Case_Name"] + module_cols]
    )

    vpc_pattern = r"[（(]?\s*有\s*[Vv][Pp][Cc]\s*[）)]?"
    model_str = df_module["Module_Model"].fillna("").astype(str)
    has_vpc = model_str.str.contains(vpc_pattern, regex=True)

    df_module["Module_Note"] = None
    df_module.loc[has_vpc, "Module_Note"] = "有VPC"

    df_module = df_module.dropna(subset=["Module_Model", "Module_Qty", "Module_Note"], how="all").copy()

    model_df = df_module["Module_Model"].fillna("").astype(str)
    cleaned_model = (
        model_str.str.replace(vpc_pattern, "", regex=True)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip(" ，、;；/\\-")
    )
    df_module["Module_Model"] = cleaned_model.where(
        df_module["Module_Model"].notna() & (cleaned_model != ""),
        other=None,
    )

    df_module = df_module.reset_index(drop = True)
    
    # 把「只剩 Module_Note、品牌/型號/數量全空」的附註碎列折回同案場上一列
    is_note_only = (
        df_module["Module_Model"].isna()
        & df_module["Module_Qty"].isna()
        & df_module["Module_Note"].notna()
    )
    prev_same_case = df_module["Case_Name"].eq(df_module["Case_Name"].shift(1))
    prev_is_real = ~is_note_only.shift(1, fill_value=False)
    fold_up = is_note_only & prev_same_case & prev_is_real

    target_idx = df_module.index[fold_up.shift(-1, fill_value=False)]
    source_notes = df_module.loc[fold_up, "Module_Note"].to_numpy()
    df_module.loc[target_idx, "Module_Note"] = [
        f"{old}；{new}" if pd.notna(old) and old != new else new
        for old, new in zip(df_module.loc[target_idx, "Module_Note"], source_notes)
    ]
    df_module = df_module[~fold_up]

    df_module = df_module.drop_duplicates()
    df_module.insert(0, "Case_ID", df_module["Case_Name"].map(case_id_map))
    df_module["Case_ID"] = df_module["Case_ID"].astype("Int64")
    df_module["Module_Qty"] = df_module["Module_Qty"]. astype("Int64")
    df_module = df_module.reset_index(drop=True)


    # 4. 拆分逆變器明細子表 case_inverter
    inverter_cols = ["Inverter_Brand", "Inverter_Model", "Inverter_Qty"]
    df_inverter = (
        valid_df[["Case_Name"] + inverter_cols]
        .dropna(subset = ["Inverter_Model", "Inverter_Qty"], how="all")
        .drop_duplicates()
        .copy()
    )
    df_inverter.insert(0, "Case_ID", df_inverter["Case_Name"].map(case_id_map))
    df_inverter = df_inverter.reset_index(drop=True)
    df_inverter["Case_ID"] = df_inverter["Case_ID"].astype("Int64")
    df_inverter["Inverter_Qty"] = df_inverter["Inverter_Qty"]. astype("Int64")

    # 5. 拆分地址明細子表
    address_cols = ["Address", "City", "District", "Address_Note"]
    df_address = (
        valid_df[["Case_Name"] + address_cols]
        .dropna(subset=address_cols, how="all")
        .drop_duplicates()
        .copy()
    )
    df_address.insert(0, "Case_ID", df_address["Case_Name"].map(case_id_map))
    df_address = df_address.reset_index(drop=True)
    df_address["Case_ID"] = df_address["Case_ID"].astype("Int64")

    return {
        "cases": df_cases,
        #"contacts": df_contacts,
        "case_module": df_module,
        "case_inverter": df_inverter,
        "case_address": df_address
    }
