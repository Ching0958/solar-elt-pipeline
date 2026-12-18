import pandas as pd
import sqlite3
import logging
import re
import json
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

logger = logging.getLogger("EnergyPipeline")


def load_mapping(key:str) -> dict[str,str]:
    path = ROOT_DIR / "local_mapping.json"
    if not path.exists():
        path = ROOT_DIR / "sample_mapping.json"
    with path.open(encoding = "utf-8") as f:
        return json.load(f).get(key,{})

def clean_column_names(df: pd.DataFrame) -> pd.DataFrame:
    """【Excel Helper】清除 DataFrame 欄位名稱中的換行符號與前後空白
    
    Parameters:
    -----------
    df : pd.DataFrame
        輸入的原始資料表
        
    Returns:
    --------
    pd.DataFrame
        欄位名稱已清理乾淨的資料表
    """
    df.columns = (
        df.columns
        .astype(str)
        .str.replace("\n", "", regex=True)
        .str.strip()
    )
    return df


def clean_text_columns(
    df: pd.DataFrame,
    cols: list[str],
    extra_dirty_tokens: set[str] | None = None,
) -> pd.DataFrame:
    """去除換行與前後空白，剔除 dirty_tokens 中的正規表達式片段，並將無效字面值轉為 None。
        
    參數說明:
        df: 欲清洗的 DataFrame
        cols: 欲清洗的欄位名稱清單
        extra_dirty_tokens: 額外要剔除或視為無效的規則集合（會自動與內建基本無效字合併）
    """

    # 預設的無效字面值（整格為這些值時轉為 None）
    base_dirty_tokens = {"", "--", "nan", "none", "null", "n/a"}

    # 若外部有傳入額外規則，自動與基本無效字合併；若無則直接用基本無效字
    dirty_tokens = base_dirty_tokens | extra_dirty_tokens if extra_dirty_tokens else base_dirty_tokens

    result = df.copy()
    
    # 分離出「需要局部剔除的規則（含反斜線或括號的 Regex）」與「整格比對的無效字面值」
    # 注意：排除空字串 "" 避免 regex 匹配到每個字元之間
    regex_tokens = [t for t in dirty_tokens if t] if extra_dirty_tokens else []
    exact_tokens = {t.lower() for t in dirty_tokens} | {""}

    strip_pattern = "|".join(regex_tokens) if regex_tokens else None

    for col in cols:
        if col not in result.columns:
            continue

        is_na_mask = result[col].isna()
        col_series = result[col].astype(str).str.replace(r"[\n\r]", " ", regex=True)

        # 1. 若有傳入局部正規表達式規則（如 (原5135.24KW)、(自建)），先從字串中剔除
        if strip_pattern:
            col_series = col_series.str.replace(strip_pattern, "", regex=True)

        # 2. 去除前後空白
        col_series = col_series.str.strip()

        # 3. 整格比對：若原本為 NaN 或清理後符合無效字面值（含空字串），轉為 None
        invalid_mask = is_na_mask | col_series.str.lower().isin(exact_tokens)
        result[col] = col_series.where(~invalid_mask, other=None)
    
    # 2. 後置防呆（Post-condition）：確保清洗前後的總筆數一致，沒有意外漏掉資料列
    if len(result) != len(df):
        raise ValueError(f"資料清洗後筆數異常：原本 {len(df)} 筆，清洗後變成 {len(result)} 筆")
    
    return result


# 匹配 0 開頭的 9~10 碼電話（例如 06XXXXXXX 共 9 碼、09XXXXXXXX 共 10 碼）
PHONE_PATTERN = re.compile(r"0\d{8,9}")


def split_phone_and_text(raw_val: object) -> tuple[list[str], str]:
    """將混合電話與文字的字串拆成：(電話清單[保留前導0], 剩餘文字)。"""
    if raw_val is None or pd.isna(raw_val):
        return [], ""

    # 1. 轉字串、換行轉空白、移除 '-'
    text = str(raw_val).replace("\r", " ").replace("\n", " ").replace("-", "")

    # 若原本就是空字串或純空白，直接回傳
    if not text.strip():
        return [], ""
    
    # 2. 抓出所有符合 9~10 碼的電話（字串型別，前導 0 不會被吃掉）
    phones = PHONE_PATTERN.findall(text)

    # 3. 將電話從字串中移除，整理剩餘文字
    remnant = PHONE_PATTERN.sub(" ", text)
    remnant = re.sub(r"\(\s*\)|（\s*）", " ", remnant)  # 清掉變成空括號的 () / （）
    remnant = re.sub(r"\s+", " ", remnant).strip(" ，、;；:：")

    return phones, remnant


def fix_legacy_equipment_columns(df: pd.DataFrame, sheet_name: str, target_sheets: list) -> pd.DataFrame:
    """【Excel Helper】針對特定的歷史共業分頁，手動對齊硬體欄位索引
    
    Parameters:
    -----------
    df : pd.DataFrame
        輸入的資料表
    sheet_name : str
        目前正在處理的分頁名稱
    target_sheets : list
        需要進行硬體索引修正的目標分頁名稱清單
        
    Returns:
    --------
    pd.DataFrame
        處理完硬體欄位對齊的資料表
    """
    if sheet_name in target_sheets:
        cols = list(df.columns)
        # 確保欄位長度足夠才進行切片修改，避免 IndexError
        if len(cols) >= 15:
            cols[9:15] = [
                "Module_Brand", "Module_Model", "Module_Qty", 
                "Inverter_Brand", "Inverter_Model", "Inverter_Qty"
            ]
            df.columns = cols
    return df


def filter_out_setup_month(df, date_col='Year_Month', setup_col='Set_Up_Date'):
    """
    共用 Helper：排除發電資料中的「掛錶當月」，
    避免新案場剛掛錶時的零星或未滿月發電量干擾異常檢測與效能分析。
    """
    # 確保是 datetime 格式
    d_series = pd.to_datetime(df[date_col])
    s_series = pd.to_datetime(df[setup_col])
    
    # 判斷是否為掛錶當月
    is_setup_month = (d_series.dt.to_period('M') == s_series.dt.to_period('M'))
    
    # 回傳「不是掛錶當月」的乾淨資料
    return df[~is_setup_month].copy()


def safe_load_table(table_name: str, db_path="03_output/staging.db"):
    """
    從資料庫讀取資料表
    """
    # 【防禦性檢查】確保 table_name 只包含英數字和底線，防止惡意 SQL 注入(SQL Injection)
    if not re.match(r'^[a-zA-Z0-9_]+$', table_name):
        logger.error(f"❌不合法的資料表名稱:{table_name}")
        return pd.DataFrame()

    #防禦性初始化
    df = pd.DataFrame()

    try:
        with sqlite3.connect(db_path) as conn:
            query = f"SELECT * FROM {table_name}" 
            df = pd.read_sql(query, conn)
    except sqlite3.OperationalError as e:
        logger.error(f"❌ 資料庫操作失敗，請確認 {table_name} 資料表是否存在: {e}")
        return pd.DataFrame()
    except Exception as e:
        logger.error(f"❌ 讀取資料庫時發生未預期錯誤: {e}")
        return pd.DataFrame()

    if df.empty:
        logger.warning(f"⚠️警告: {table_name} 資料表為空!")
        return pd.DataFrame()

    return df

def safe_to_numeric(
    df: pd.DataFrame,
    cols: list[str],
    as_int: bool = False,
    decimals: int | None = None,
) -> pd.DataFrame:
    """安全轉為數值；支援可空整數 Int64 或小數位數四捨五入，不因 NaN 崩潰。"""
    result = df.copy()
    for col in cols:
        if col not in result.columns:
            continue
        series = pd.to_numeric(result[col], errors="coerce")
        if as_int:
            result[col] = series.round(0).astype("Int64")
        else:
            if decimals is not None:
                series = series.round(decimals)
            result[col] = series
    return result


def coalesce_duplicate_columns(df: pd.DataFrame) -> pd.DataFrame:
    """若存在同名欄位，先橫向 bfill 合併非空值，再移除多餘的重複欄名。"""
    result = df.copy()
    if not result.columns.has_duplicates:
        return result

    seen: set[str] = set()
    keep_columns: list[pd.Series] = []
    keep_names: list[str] = []

    for col_name in result.columns:
        if col_name in seen:
            continue
        seen.add(col_name)

        matched = result.loc[:, result.columns == col_name]
        if isinstance(matched, pd.DataFrame) and matched.shape[1] > 1:
            merged_series = matched.bfill(axis=1).iloc[:, 0]
        else:
            merged_series = matched.iloc[:, 0] if isinstance(matched, pd.DataFrame) else matched

        keep_columns.append(merged_series)
        keep_names.append(col_name)

    out = pd.concat(keep_columns, axis=1)
    out.columns = keep_names
    return out


def _join_apply_parts(*parts) -> str | object:
    """將多個可能的 Apply_Num 片段去空、去重後以 '、' 合成一格；全空則回傳 pd.NA。"""
    cleaned_items = []
    for part in parts:
        if pd.isna(part):
            continue
        text = str(part).strip()
        if not text:
            continue
        tokens = [
            t.strip()
            for t in re.split(r"[\s\r\n\-_/,;+、]+", text)
            if t.strip()
        ]
        for token in tokens:
            if token not in cleaned_items:
                cleaned_items.append(token)
    return "、".join(cleaned_items) if cleaned_items else pd.NA


def parse_PV_Num(df: pd.DataFrame) -> pd.DataFrame:
    """
    拆解 PV_Num 欄位（標準格式為 12 碼：前 6 碼數字 + PV + 後 4 碼數字）：
    - 支援含換行字元（\n）的儲存格內容
    - 擷取 6碼數字 + PV + 4碼數字 至 PV_Num
    - 將切出的前後多餘附碼與既有 Apply_Num 合併，以 '、' 合成一格
    """
    result = df.copy()

    if "PV_Num" not in result.columns:
        logger.warning("⚠️ 警告: 欄位 'PV_Num' 不存在於資料表中，無法進行切割。")
        return result

    existing_apply = (
        result["Apply_Num"]
        if "Apply_Num" in result.columns
        else pd.Series(pd.NA, index=result.index, dtype="object")
    )

    raw_series = result["PV_Num"].where(
        result["PV_Num"].isna(),
        result["PV_Num"].astype(str).str.strip(),
    )

    # 加上 re.DOTALL，讓 . 也能匹配 \n 換行字元
    pattern = re.compile(r"^(?P<prefix>.*?)(?P<pv_core>\d{6}PV\d{4})(?P<suffix>.*)$", re.DOTALL)
    extracted = raw_series.str.extract(pattern)
    matched = extracted["pv_core"].notna()

    new_pv_num = raw_series.where(~matched, extracted["pv_core"])

    new_apply_num = pd.Series(
        [
            _join_apply_parts(
                prev_val,
                pre_val if is_ok else pd.NA,
                suf_val if is_ok else pd.NA,
            )
            for prev_val, pre_val, suf_val, is_ok in zip(
                existing_apply,
                extracted["prefix"],
                extracted["suffix"],
                matched,
            )
        ],
        index=result.index,
        dtype="object",
    )

    result["PV_Num"] = new_pv_num
    result["Apply_Num"] = new_apply_num

    non_standard_count = (~matched & raw_series.notna()).sum()
    if non_standard_count > 0:
        logger.info(
            "ℹ️ 共有 %s 筆 PV_Num 未符合 '6碼數字+PV+4碼數字' 格式，已保留原值待查。",
            non_standard_count,
        )

    return result


def parse_tw_date(series: pd.Series) -> pd.Series:
    """兼容西元年（2021-05-03）與民國年（110/05/03、110.5.3、1100503）的日期解析。"""
    s = series.astype(str).str.strip()

    def _convert(val: str) -> str:
        if not val or val.lower() in ("nan", "none", "nat", "-"):
            return ""
        # 1. 處理帶分隔符的民國年：110/05/03、110-5-3、110.05.03
        m = re.match(r"^(\d{2,3})[/\-\.](\d{1,2})[/\-\.](\d{1,2})", val)
        if m:
            yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if yr < 1911:  # 確認為民國年
                return f"{yr + 1911:04d}-{mo:02d}-{dy:02d}"
        # 2. 處理純 7 碼數字民國年：1100503
        m7 = re.match(r"^(\d{3})(\d{2})(\d{2})$", val)
        if m7:
            yr, mo, dy = int(m7.group(1)), int(m7.group(2)), int(m7.group(3))
            if yr < 1911:
                return f"{yr + 1911:04d}-{mo:02d}-{dy:02d}"
        return val

    converted = s.map(_convert)
    return pd.to_datetime(converted, errors="coerce")


def split_paired_inverter_cells(df_inv: pd.DataFrame) -> pd.DataFrame:
    """當同一儲存格內以空白或換行塞入多組 Inverter_Model 與 Inverter_Qty，且兩邊個數一致時，逐一配對拆列。"""
    if df_inv.empty or "Inverter_Model" not in df_inv.columns or "Inverter_Qty" not in df_inv.columns:
        return df_inv

    expanded_rows = []
    for _, row in df_inv.iterrows():
        raw_model = str(row.get("Inverter_Model", "")).strip()
        raw_qty = str(row.get("Inverter_Qty", "")).strip()

        if not raw_model or raw_model.lower() in ("nan", "none") or not raw_qty or raw_qty.lower() in ("nan", "none"):
            expanded_rows.append(row.to_dict())
            continue

        models = [m for m in re.split(r"[\s\u3000]+", raw_model) if m]
        qtys = [q for q in re.split(r"[\s\u3000]+", raw_qty) if q]

        if len(models) > 1 and len(models) == len(qtys):
            for m, q in zip(models, qtys):
                new_row = row.to_dict()
                new_row["Inverter_Model"] = m
                try:
                    new_row["Inverter_Qty"] = float(q) if "." in q else int(q)
                except ValueError:
                    new_row["Inverter_Qty"] = q
                expanded_rows.append(new_row)
        else:
            expanded_rows.append(row.to_dict())

    res_df = pd.DataFrame(expanded_rows)
    if "Inverter_Qty" in res_df.columns:
        res_df["Inverter_Qty"] = pd.to_numeric(res_df["Inverter_Qty"], errors="coerce").astype("Int64")
    return res_df

