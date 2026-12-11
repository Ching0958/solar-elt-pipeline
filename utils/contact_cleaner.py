import re
import pandas as pd

VALID_PHONE_PATTERN = re.compile(r"^0\d{8,9}$")
PHONE_SEARCH_PATTERN = re.compile(r"(?<!\d)0\d{8,9}(?!\d)")
DIGIT_CHUNK_PATTERN = re.compile(r"\d+")
PRIMARY_HINT_PATTERN = re.compile(r"(?:主要聯絡人|主聯絡人)[:：]?\s*([^\s)）]+)")
PAREN_PATTERN = re.compile(r"[（(]([^）)]*)[）)]")
EXT_PATTERN = re.compile(r"(?:#|分機|轉|ext\.?)\s*(\d{1,6})", re.IGNORECASE)



def _clean_text(val: object) -> str:
    if val is None or pd.isna(val):
        return ""
    text = str(val).strip()
    return "" if text.lower() in {"nan", "none"} else text


def _normalize_phone_raw(raw_phone: str) -> str:
    no_hint = PRIMARY_HINT_PATTERN.sub(" ", raw_phone)
    return no_hint.replace("\r", " ").replace("\n", " ").replace("-", "")


def _extract_valid_phones(raw_phone: str) -> list[str]:
    if not raw_phone:
        return []
    normalized = _normalize_phone_raw(raw_phone)
    return PHONE_SEARCH_PATTERN.findall(normalized)


def _split_names_and_notes(raw_name: str, raw_phone: str) -> tuple[list[str], list[str]]:
    notes: list[str] = []

    for src in (raw_phone, raw_name):
        for m in PRIMARY_HINT_PATTERN.findall(src):
            hint = m.strip()
            if hint:
                note = f"主要聯絡人：{hint}"
                if note not in notes:
                    notes.append(note)

    for src in (raw_name, raw_phone):
        for m in PAREN_PATTERN.findall(src):
            content = m.strip()
            if content and "主要聯絡人" not in content and "主聯絡人" not in content:
                if content not in notes:
                    notes.append(content)

    name_stripped = PRIMARY_HINT_PATTERN.sub(" ", raw_name)
    name_stripped = PAREN_PATTERN.sub(" ", name_stripped)
    parts = [
        re.sub(r"\s+", " ", p).strip(" ，、/；;:")
        for p in re.split(r"[\r\n]+|/|、|，|,|與|及|和", name_stripped)
    ]
    names = [p for p in parts if p and p.lower() not in {"nan", "none", "-"}]

    phone_no_hint = PRIMARY_HINT_PATTERN.sub(" ", raw_phone)
    phone_no_paren = PAREN_PATTERN.sub(" ", phone_no_hint)
    phone_no_num = PHONE_SEARCH_PATTERN.sub(" ", _normalize_phone_raw(phone_no_paren))
    
    for m in EXT_PATTERN.findall(raw_phone):
        ext_note = f"分機：{m}"
        if ext_note not in notes:
            notes.append(ext_note)

    phone_no_hint = PRIMARY_HINT_PATTERN.sub(" ", raw_phone)
    phone_no_paren = PAREN_PATTERN.sub(" ", phone_no_hint)
    phone_no_ext = EXT_PATTERN.sub(" ", phone_no_paren)
    phone_no_num = PHONE_SEARCH_PATTERN.sub(" ", _normalize_phone_raw(phone_no_ext))
    
    extra_phone_text = re.sub(r"\s+", " ", phone_no_num).strip(" ，、;；:：") 
    if extra_phone_text and extra_phone_text not in notes:
        notes.append(extra_phone_text)

    return names, notes


def _collect_invalid_phone_rows(
    row_num: object,
    case_val: str,
    contact_label: str | None,
    raw_phone: str,
    valid_phones: list[str],
    row_num_col: str = "Contact_ID",
    case_col: str = "Case_Name",
) -> list[dict[str, object]]:
    """找出不合規的數字片段，或有填電話欄卻抓不到有效電話的紀錄。"""
    invalid_rows: list[dict[str, object]] = []
    if not raw_phone:
        return invalid_rows

    normalized = _normalize_phone_raw(EXT_PATTERN.sub(" ", raw_phone))
    remnant_after_valid = PHONE_SEARCH_PATTERN.sub(" ", normalized)
    leftover_digits = DIGIT_CHUNK_PATTERN.findall(remnant_after_valid)


    for chunk in leftover_digits:
        if not VALID_PHONE_PATTERN.match(chunk):
            if len(chunk) > 10:
                reason = "超過10碼(可能多組號碼黏在一起)"
            elif len(chunk) < 9:
                reason = "少於9碼"
            else:
                reason = "非0開頭(9-10碼)"

            invalid_rows.append(
                {
                    row_num_col: row_num,
                    case_col: case_val or None,
                    "Contact_Name": contact_label,
                    "Raw_Phone": raw_phone,
                    "Invalid_Segment": chunk,
                    "Invalid_Reason": reason,
                }
            )

    if not valid_phones and not leftover_digits:
        invalid_rows.append(
            {
                row_num_col: row_num,
                case_col: case_val or None,
                "Contact_Name": contact_label,
                "Raw_Phone": raw_phone,
                "Invalid_Segment": raw_phone,
                "Invalid_Reason": "無符合9-10碼0開頭之電話號碼",
            }
        )

    return invalid_rows


def build_contact_tables(
    df: pd.DataFrame,
    case_col: str = "Case_Name",
    name_col: str = "Contact_Name",
    phone_col: str = "Contact_Phone",
    row_num_col: str = "Contact_ID",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    回傳 (contact_detail_df, invalid_phone_df)。
    拆列規則：多組聯絡人視為一體；若有多組有效電話則依電話拆成多列。
    """
    detail_records: list[dict[str, object]] = []
    invalid_records: list[dict[str, object]] = []

    for idx, row in df.iterrows():
        case_val = _clean_text(row.get(case_col))
        raw_name = _clean_text(row.get(name_col))
        raw_phone = _clean_text(row.get(phone_col))
        row_num = (
            row[row_num_col]
            if row_num_col in df.columns and pd.notna(row[row_num_col])
            else int(idx) + 1
        )

        names, notes = _split_names_and_notes(raw_name, raw_phone)
        phones = _extract_valid_phones(raw_phone)
        note_str = "；".join(notes) if notes else None
        contact_unified = "、".join(names) if names else (raw_name or None)

        invalid_records.extend(
            _collect_invalid_phone_rows(
                row_num=row_num,
                case_val=case_val,
                contact_label=contact_unified,
                raw_phone=raw_phone,
                valid_phones=phones,
                row_num_col=row_num_col,
                case_col=case_col,
            )
        )

        if len(phones) >= 1:
            for ph in phones:
                detail_records.append(
                    {
                        row_num_col: row_num,
                        case_col: case_val or None,
                        "Contact_Name": contact_unified,
                        "Contact_Phone": ph,
                        "Contact_Note": note_str,
                    }
                )
        elif raw_name or raw_phone:
            detail_records.append(
                {
                    row_num_col: row_num,
                    case_col: case_val or None,
                    "Contact_Name": contact_unified,
                    "Contact_Phone": raw_phone or None,
                    "Contact_Note": note_str,
                }
            )

    detail_cols = [row_num_col, case_col, "Contact_Name", "Contact_Phone", "Contact_Note"]
    detail_df = pd.DataFrame(detail_records, columns=detail_cols)
    for col in [case_col, "Contact_Name", "Contact_Phone", "Contact_Note"]:
        if col in detail_df.columns:
            detail_df[col] = detail_df[col].astype("string")

    invalid_cols = [
        row_num_col,
        case_col,
        "Contact_Name",
        "Raw_Phone",
        "Invalid_Segment",
        "Invalid_Reason",
    ]
    invalid_df = pd.DataFrame(invalid_records, columns=invalid_cols)
    for col in [case_col, "Contact_Name", "Raw_Phone", "Invalid_Segment", "Invalid_Reason"]:
        if col in invalid_df.columns:
            invalid_df[col] = invalid_df[col].astype("string")

    return detail_df, invalid_df
