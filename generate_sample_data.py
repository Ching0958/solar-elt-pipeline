from pathlib import Path
from openpyxl import Workbook

OUT_DIR = Path("02_process")


def _write_sheet(wb: Workbook, title: str, rows: list[list], first: bool = False) -> None:
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    for row in rows:
        ws.append(row)


def build_power_excel(path: Path) -> None:
    wb = Workbook()
    headers = [
        "案場名稱", "地區", "案場類型", "自有/維運", "設置容量", "掛錶日期(監控裝設)", "躉購費率",
        *[f"{m}月發電量(kWh)" for m in range(1, 13)],
    ]

    # 故意設計：
    # - 晨光五廠：對照 case_name_mapping（假設公開版 mapping 已去識別化）或同案名
    # - 濱海倉儲：非掛錶首月 0 發電 -> 觸發 audit_zero_production (ERROR)
    # - 南港冷鏈：已營運月份漏填 -> 觸發 audit_missing_production
    # - 孤兒牧場：cases 沒建檔，靠「地區」補 City -> 觸發 audit_unmatched_cases
    rows_2025 = [
        headers,
        ["晨光五場", "台中梧棲", "工廠", "王大明", 100.25, "2024-06-15", 4.5,
         8215.42, 7903.18, 9512.64, 10208.35, 11044.12, 11419.87,
         11806.54, 11211.09, 10104.76, 9408.21, 8112.45, 7805.33],
        ["濱海倉儲", "彰化鹿港", "廠房", "-", 49.95, "2024-08-01", 4.8,
         4102.15, 3908.60, 0.00, 4811.42, 5204.88, 5412.30,
         5608.75, 5314.20, 4906.18, 4410.55, 3902.40, 3709.12],
        ["南港冷鏈", "桃園蘆竹", "工廠", "林小華", 80.50, "2024-10-10", 4.6,
         6104.28, 5912.74, 7208.16, None, 8514.92, 8903.41,
         9112.08, 8805.63, 7911.27, 7304.89, 6409.15, 6002.44],
        ["清水牧場", "台中清水", "畜牧舍", "王大明", 59.85, "2025-01-20", 4.9,
         1804.32, 4612.75, 5508.40, 6014.18, 6509.62, 6811.25,
         7004.80, 6712.15, 6108.90, 5603.45, 4911.70, 4506.28],
    ]
    rows_2024 = [
        headers,
        ["晨光精密", "台中梧棲", "工廠", "王大明", 100.25, "2024-06-15", 4.5,
         None, None, None, None, None, 4208.16,
         11512.40, 11004.85, 9908.12, 9203.67, 8011.24, 7705.91],
    ]
    rows_2026 = [
        headers,
        ["晨光精密", "台中梧棲", "工廠", "林小華", 100.25, "2024-06-15", 4.5,
         8306.14, 8012.58, 9604.92, 10311.37, 11108.65, 11502.49,
         11914.22, 11307.81, None, None, None, None],
    ]

    _write_sheet(wb, "2024", rows_2024, first=True)
    _write_sheet(wb, "2025", rows_2025)
    _write_sheet(wb, "2026", rows_2026)
    wb.save(path)


def build_case_tracking_excel(path: Path) -> None:
    wb = Workbook()
    # run_case_input(header=1) 從第 2 列讀表頭，且固定用 cols[9..14] 抓模組與逆變器
    note_row = ["範例去識別化資料（第 1 列為群組標題佔位）"]
    headers = [
        "簽約公司", "業主姓名", "案場名稱", "聯絡人", "聯絡電話",
        "總容量(KW)", "施工住址", "場址類別", "受理號碼",
        "模組品牌", "模組型號", "模組數量",
        "逆變器品牌", "逆變器型號", "逆變器數量",
        "躉購費率",
    ]

    # 故意設計：
    # - 晨光精密：第 2 列只有「有VPC」碎列；電話含分機 -> 進 Contact_Note
    # - 濱海倉儲：容量故意寫 55.0（發電表 50.0）-> 觸發 audit_cross_mismatch
    # - 南港冷鏈：含 (原用:...) 與等4筆；電話含 8 碼短號 -> 觸發 audit_invalid_phones
    rows_114 = [
        note_row,
        headers,
        ["範例", "陳志明", "晨光精密(自建)", "陳志明(主要聯絡人:陳志明)", "04-26220001#123",
         100.25, "台中市梧棲區示範街10巷\n59號(F3)", "工廠", "100114PV0001\n14070101",
         "SAMPLE-MOD", "SM-495-B", 120, "SAMPLE-INV", "SI-50K", 2, 4.5],
        [None, None, None, None, None,
         None, None, None, None,
         None, "有VPC", None, None, None, None, None],
        [None, None, None, None, None,
         None, None, None, None,
         None, "SM-500-B", 82, None, "SI-30K", 1, None],
        ["範例綠能有限公司", "林美玲", "濱海倉儲", "林美玲", "0912-000-002",
         55.0, "彰化縣鹿港鎮示範路88號", "廠房", "100114PV0002 14070102",
         "SAMPLE-MOD", "SM-450", 122, "SAMPLE-INV", "SI-50K", 1, 4.8],
    ]
    rows_113 = [
        note_row,
        headers,
        ["範例能源", "張建國", "南港冷鏈", "張建國、吳會計", "0912000003 / 04123456",
         80.50, "桃園市蘆竹區示範里中正街12號等4筆\n(原用:桃園市蘆竹區示範段100地號)", "工廠", "100113PV0009",
         "SAMPLE-MOD", "SM-450(有VPC)", 178, "SAMPLE-INV", "SI-40K", 2, 4.6],
    ]


    _write_sheet(wb, "114年", rows_114, first=True)
    _write_sheet(wb, "113年", rows_113)

    ws_114 = wb["114年"]
    ws_114.merge_cells("J3:J5")
    ws_114.merge_cells("M3:M5")

    wb.save(path)


def build_info_excel(path: Path) -> None:
    wb = Workbook()
    note_row = ["範例去識別化資料（第 1 列佔位）"]
    # run_info_input(header=1) 依 cols[8..13] 抓設備
    headers = [
        "簽約公司", "業主名稱", "聯絡人", "聯絡電話",
        "總容量", "施工住址", "受理編號", "PV編號",
        "模組品牌", "模組型號", "模組數量",
        "逆變器品牌", "逆變器型號", "逆變器數量",
    ]
    sample_row = [
        "範例能源有限公司", "陳志明", "陳志明", "0912000001",
        100.0, "臺中市梧棲區示範街10巷59號", "14070101", "100114PV0001",
        "SAMPLE-MOD", "SM-495-B", 202, "SAMPLE-INV", "SI-50K", 2,
    ]
    sample_row_113 = [
        "範例能源有限公司", "張建國", "張建國", "0912000003",
        80.0, "桃園市蘆竹區示範里中正街12號", "13070209", "100113PV0009",
        "SAMPLE-MOD", "SM-450", 178, "SAMPLE-INV", "SI-40K*2",
    ]


    _write_sheet(wb, "115年", [note_row, headers, sample_row], first=True)
    _write_sheet(wb, "114年", [note_row, headers, sample_row])
    _write_sheet(wb, "113年", [note_row, headers[:12] + ["逆變器型號數量"], sample_row_113])
    _write_sheet(wb, "微笑歐洲進度表", [note_row, headers, sample_row])
    wb.save(path)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    build_power_excel(OUT_DIR / "115年發電量監控_20261008.xlsx")
    build_case_tracking_excel(OUT_DIR / "案件進度追蹤.xlsx")
    build_info_excel(OUT_DIR / "進度表.xlsx")
    print(f"已產生 3 份去識別化範例 Excel 至 {OUT_DIR}/")


if __name__ == "__main__":
    main()
