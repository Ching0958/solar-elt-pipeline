import re
import pandas as pd

# 台灣 22 個合法縣市清單（統一使用「臺」字頭）
TW_CITIES = (
    "臺北市|新北市|桃園市|臺中市|臺南市|高雄市|"
    "基隆市|新竹市|嘉義市|"
    "新竹縣|苗栗縣|彰化縣|南投縣|雲林縣|嘉義縣|屏東縣|"
    "宜蘭縣|花蓮縣|臺東縣|澎湖縣|金門縣|連江縣"
)

def _normalize_fullwidth(text: str) -> str:
    """將全形數字、英文字母、括號與橫槓轉為半形。"""
    if not isinstance(text, str):
        return text
    # 全形 ASCII 字元 (FF01~FF5E) 轉半形 (0021~007E)
    trans_table = str.maketrans(
        "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
        "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ（）－：",
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "abcdefghijklmnopqrstuvwxyz()-:",
    )
    return text.translate(trans_table)

def clean_address_column(
    df: pd.DataFrame,
    col: str = "Address",
) -> pd.DataFrame:
    """
    清洗地址欄位並萃取行政區維度：
    1. 基礎淨化：清除無效字面值、換行符號與前後空白
    2. 備份完整原始資訊至 Address_Note（保留歷史地號等完整細節）
    3. 萃取純淨標準地址至 Address（移除開頭郵遞區號、全形轉半形、統一「台->臺」、剝除 (原用:...) 等歷史地號）
    4. 從標準地址開頭萃取 City（縣市）與 District（鄉鎮市區）
    """
    if col not in df.columns:
        return df.copy()

    result = df.copy()
    dirty_tokens = {"", "-", "--", "nan", "none", "null", "n/a", "無"}

    # 1. 基礎淨化（保留原始內容供 Address_Note 備份）
    is_na_mask = result[col].isna()
    raw_series = (
        result[col]
        .astype(str)
        .str.replace(r"[\n\r]+", " ", regex=True)  # 將換行轉為單一空格，避免文字黏在一起
        .str.strip()
    )
    invalid_mask = is_na_mask | raw_series.str.lower().isin(dirty_tokens)
    raw_series = raw_series.where(~invalid_mask, other=None)

    # 2. 備份完整原文至 Address_Note
    result["Address_Note"] = raw_series

# 3. 製作純淨版標準地址 (Address)
    cleaned = raw_series.dropna().map(_normalize_fullwidth)

    # 3-1. 移除開頭 3~6 碼郵遞區號（例如 "435 台中市" -> "台中市"）
    cleaned = cleaned.str.replace(r"^\d{3,6}\s*", "", regex=True)

    # 3-2. 剝除 "(原用:...)" 或 "(原:...)" 及其後方的歷史地號補充說明
    cleaned = cleaned.str.replace(r"\s*\(原用?:.*$", "", regex=True)

    # 3-3. 【新增】去掉括號棟別標記（如 "(F3)"）與「等X筆」註記（如 "等4筆"）
    cleaned = (
        cleaned
        .str.replace(r"\([^)]*\)", "", regex=True)      # 去掉 "(F3)" 等成對括號內容
        .str.replace(r"等\s*\d+\s*筆", "", regex=True)  # 去掉 "等4筆"、"等12筆"
    )

    # 3-4. 統一台灣常見「台」字縣市與臺西鄉為「臺」
    cleaned = (
        cleaned
        .str.replace(r"^台([北中南東])", r"臺\1", regex=True)
        .str.replace(r"(雲林縣)台西鄉", r"\1臺西鄉", regex=True)
    )

    # 3-5. 清除門牌文字間多餘的空格
    cleaned = cleaned.str.replace(r"\s+", "", regex=True).str.strip()

    # 寫回 Address 欄位（原本無效的維持 None）
    result[col] = cleaned.reindex(result.index)
    result[col] = result[col].where(result[col].notna() & (result[col] != ""), other=None)

    # 4. 從標準化後的 Address 最開頭萃取 City 與 District
    # 規則：匹配合法 22 縣市作為 City，緊接著抓取至第一個「鄉/鎮/市/區」作為 District
    pattern = rf"^(?P<City>{TW_CITIES})(?P<District>[^縣市鄉鎮區]+?[鄉鎮市區])?"
    extracted = result[col].str.extract(pattern)

    result["City"] = extracted["City"].where(extracted["City"].notna(), other=None)
    result["District"] = extracted["District"].where(extracted["District"].notna(), other=None)

    return result
