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
    trans_table = str.maketrans(
        "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
        "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ（）－：",
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "abcdefghijklmnopqrstuvwxyz()-:",
    )
    return text.translate(trans_table)


def _extract_address_diff(clean_addr: object, raw_note: object) -> str | None:
    """
    比對標準化後的 Address 與原始 Address_Note，
    去除與 Address 完全相同的地址主體，只保留相異的補充資訊（如棟別、原用地號、等X筆、郵遞區號等）。
    """
    if pd.isna(raw_note) or not str(raw_note).strip():
        return None
    if pd.isna(clean_addr) or not str(clean_addr).strip():
        return str(raw_note).strip()

    addr_s = str(clean_addr).strip()

    # 對原始備註做基礎對齊（全半形統一、台->臺、去除多餘空白），方便與 clean_addr 精準比對
    norm_note = _normalize_fullwidth(str(raw_note))
    norm_note = re.sub(r"^(\d{3,6}\s*)?台([北中南東])", r"\1臺\2", norm_note)
    norm_note = re.sub(r"(雲林縣)台西鄉", r"\1臺西鄉", norm_note)
    norm_note = re.sub(r"\s+", "", norm_note).strip()

    # 1. 若正規化後兩者完全一模一樣，代表沒有任何額外資訊，備註直接設為 None
    if norm_note == addr_s:
        return None

    # 2. 若 norm_note 完整包含 clean_addr（例如 "435臺中市西屯區...100號(F3)等4筆" 包含 "臺中市西屯區...100號"）
    # 直接把 clean_addr 主體替換掉，留下前後相異的補充片段！
    if addr_s in norm_note:
        diff = norm_note.replace(addr_s, " ").strip()
        # 清理頭尾多餘的括號或標點（例如 "(F3)" -> "F3"，但保留 "原用:..." 完整語意）
        diff = re.sub(r"\s+", " ", diff).strip(" ，、;；-—")
        if diff.startswith("(") and diff.endswith(")") and diff.count("(") == 1:
            diff = diff[1:-1].strip()
        return diff if diff else None

    # 3. 若因中間穿插括號導致無法整段包含（例如 "臺中市西屯區(C8)工業區一路100號"）
    # 將 norm_note 依括號拆段，剔除已經出現在 clean_addr 中的相同片段
    parts = [p.strip("() ，、;；") for p in re.split(r"[()]+", norm_note) if p.strip("() ，、;；")]
    unique_parts = [p for p in parts if p not in addr_s]

    res = "；".join(unique_parts).strip()
    return res if res else None


def clean_address_column(
    df: pd.DataFrame,
    col: str = "Address",
) -> pd.DataFrame:
    """
    清洗地址欄位並萃取行政區維度：
    1. 基礎淨化：清除無效字面值、換行符號與前後空白
    2. 萃取純淨標準地址至 Address（移除開頭郵遞區號、全形轉半形、統一「台->臺」、剝除 (原用:...)、棟別括號與「等X筆」）
    3. 比對 Address 與原始字串，僅將相異的補充片段存入 Address_Note（完全相同者為 None）
    4. 從標準地址開頭萃取 City（縣市）與 District（鄉鎮市區）
    """
    if col not in df.columns:
        return df.copy()

    result = df.copy()
    dirty_tokens = {"", "-", "--", "nan", "none", "null", "n/a", "無"}

    # 1. 基礎淨化（暫存原始內容供後續差集比對）
    is_na_mask = result[col].isna()
    raw_series = (
        result[col]
        .astype(str)
        .str.replace(r"[\n\r]+", " ", regex=True)
        .str.strip()
    )
    invalid_mask = is_na_mask | raw_series.str.lower().isin(dirty_tokens)
    raw_series = raw_series.where(~invalid_mask, other=None)

    # 2. 製作純淨版標準地址 (Address)
    cleaned = raw_series.dropna().map(_normalize_fullwidth)

    # 2-1. 移除開頭 3~6 碼郵遞區號（例如 "435 台中市" -> "台中市"）
    cleaned = cleaned.str.replace(r"^\d{3,6}\s*", "", regex=True)

    # 2-2. 剝除 "(原用:...)" 或 "(原:...)" 及其後方的歷史地號補充說明
    cleaned = cleaned.str.replace(r"\s*\(原用?:.*$", "", regex=True)

    # 2-3. 去掉括號棟別標記（如 "(F3)"）與「等X筆」註記（如 "等4筆"）
    cleaned = (
        cleaned
        .str.replace(r"\([^)]*\)", "", regex=True)
        .str.replace(r"等\s*\d+\s*筆", "", regex=True)
    )

    # 2-4. 統一台灣常見「台」字縣市與臺西鄉為「臺」
    cleaned = (
        cleaned
        .str.replace(r"^台([北中南東])", r"臺\1", regex=True)
        .str.replace(r"(雲林縣)台西鄉", r"\1臺西鄉", regex=True)
    )

    # 2-5. 清除門牌文字間多餘的空格
    cleaned = cleaned.str.replace(r"\s+", "", regex=True).str.strip()

    # 寫回 Address 欄位（原本無效的維持 None）
    result[col] = cleaned.reindex(result.index)
    result[col] = result[col].where(result[col].notna() & (result[col] != ""), other=None)

    # 3. 差集比對：Address_Note 只留下與 Address 相異的補充片段
    result["Address_Note"] = [
        _extract_address_diff(clean_a, raw_n)
        for clean_a, raw_n in zip(result[col], raw_series)
    ]

    # 4. 從標準化後的 Address 最開頭萃取 City 與 District
    pattern = rf"^(?P<City>{TW_CITIES})(?P<District>[^縣市鄉鎮區]+?[鄉鎮市區])?"
    extracted = result[col].str.extract(pattern)

    result["City"] = extracted["City"].where(extracted["City"].notna(), other=None)
    result["District"] = extracted["District"].where(extracted["District"].notna(), other=None)

    return result
