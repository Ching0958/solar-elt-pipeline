import re
import pandas as pd
from utils.excel_helper import load_mapping

# 1. 手動例外對照字典（可放完整名稱或子字串替換規則）
case_name_mapping = load_mapping("case_name_mapping")

def clean_case_name_and_type(df: pd.DataFrame) -> pd.DataFrame:
    """
    清洗 Case_Name 並同步更新特登案場的 Case_Type：
    1. 套用手動 mapping
    2. 偵測 (特登) / (特登工廠)，將 Case_Type 設為「特登工廠」，Case_Name 只保留前段名稱
    3. 將 (一期)、(二期) 等括號移除，保留括號內文字
    """
    df = df.copy()

    # 若尚無 Case_Type 欄位則建立空值欄
    if "Case_Type" not in df.columns:
        df["Case_Type"] = pd.NA

    def _process_row(row):
        name = row.get("Case_Name")
        case_type = row.get("Case_Type")

        if pd.isna(name):
            return pd.Series([name, case_type])

        text = str(name).strip()

        # 統一全形括號為半形，避免全半形不一致漏抓
        text = text.replace("（", "(").replace("）", ")")

        # 規則 1：優先套用手動 mapping
        if text in case_name_mapping:
            text = case_name_mapping[text]

        # 規則 2（先做特登分流）：匹配結尾或包含 (特登) 或 (特登工廠)
        # 例如：「名稱1(特登)」或「名稱1(特登工廠)」-> Case_Type = 特登工廠，Case_Name = 名稱1
        te_deng_pattern = re.compile(r"\(特登(?:工廠)?\)\s*$")
        if te_deng_pattern.search(text):
            case_type = "特登工廠"
            text = te_deng_pattern.sub("", text).strip()

        # 規則 3：(一期)、(二期) 去除括號，保留文字（如「案場(一期)」->「案場一期」，「(一期)」->「一期」）
        text = re.sub(r"\(([^()]*期)\)", r"\1", text)
        text = re.sub(r"\s+", " ", text).strip()

        # 規則 1b：剝除標籤與括號後，再比對一次 mapping（例如「晨光五廠」->「晨光精密」）
        if text in case_name_mapping:
            text = case_name_mapping[text]

        # 清理多餘空白
        text = re.sub(r"\s+", " ", text).strip()

        return pd.Series([text, case_type])

    df[["Case_Name", "Case_Type"]] = df.apply(_process_row, axis=1)
    return df