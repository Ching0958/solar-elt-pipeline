"""
generate_sample_data.py - 太陽能案場 ELT 管線去識別化合成測試資料生成器
產出 sample_data/ 下的合成 Excel 檔案與 sample_mapping.json，
完整涵蓋民國年日期、合併儲存格模擬、同格多組逆變器、特登工廠規則及 7 大稽核表邊界測試。
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd

SAMPLE_DIR = Path("02_process")


def build_sample_mapping() -> None:
    """產出公開版去識別化對照檔 sample_mapping.json。"""
    mapping_data = {
        "_schema_note": "公開展示用合成對照表，真實環境請使用受 .gitignore 保護之 local_mapping.json",
        "case_name_mapping": {
            "晨光五廠": "晨光精密",
            "晨光五廠(一期)": "晨光精密一期",
            "海風科技舊廠": "海風綠能科技",
        },
        "self_company_mapping": {
            "範例": "範例能源有限公司",
            "範例能源": "範例能源有限公司",
        },
        "unmatched_city_mapping": {
            "未建檔東區廠": "臺中市",
        },
        "display_cols": {
            "Case_Name": "案場名稱",
            "Official_Name": "原始申請名稱",
            "City": "縣市",
            "District": "行政區",
            "Address": "標準化地址",
            "Address_Note": "地址備註",
            "Case_Type": "案場類型",
            "Case_Type_Cases": "案場類型（主表）",
            "Case_Type_Power": "案場類型（發電表）",
            "Set_Up_Date": "掛錶日期",
            "PV_Num": "PV編號",
            "Apply_Num": "受理編號",
            "Contract_Company": "簽約公司",
            "Owner_Name": "業主名稱",
            "MO_Responsibility": "維運負責",
            "Capacity": "裝置容量 (kWp)",
            "Capacity_Cases": "容量（主表）",
            "Capacity_Power": "容量（發電表）",
            "FIT": "躉購費率",
            "Year_Month": "年月",
            "Region":"地區",
            "Cap_Diff(Cases-Power)": "容量差",
            "Contact_Name": "聯絡人",
            "Raw_Phone": "原始號碼",
            "Contact_Phone": "聯絡電話",
            "Contact_Note": "聯絡備註",
            "Module_Brand": "模組品牌",
            "Module_Model": "模組型號",
            "Module_Qty": "模組數量",
            "Module_Note": "模組備註",
            "Inverter_Brand": "逆變器品牌",
            "Inverter_Model": "逆變器型號",
            "Inverter_Qty": "逆變器數量",
            "Invalid_Segment": "異常處",
            "Invalid_Reason": "異常原因",
            "Monthly_Production": "月發電量 (kWh)",
            "Daily_Per_kWp": "每kWp日發電效率",
            "Daily_Per_kWp_Revenue": "每kWp日收益",
            "Monthly_Avg_Production": "案場月均發電",
            "Annually_Production": "年度累計發電",
            "Sunshine_Achieve_Pct": "日照達成率 (%)"
        }
    }
    with open("sample_mapping.json", "w", encoding="utf-8") as f:
        json.dump(mapping_data, f, ensure_ascii=False, indent=2)
    print("✅ 已產出 sample_mapping.json")


def build_sample_case_excel() -> None:
    """產出 sample_data/sample_cases.xlsx（模擬《案件進度追蹤.xlsx》）。"""
    header_banner = ["案件進度追蹤表（合成去識別化測試資料）"] + [""] * 15
    cols = [
        "簽約公司", "業主姓名", "案場名稱", "聯絡人", "聯絡電話",
        "總容量(KW)", "施工住址", "場址類別", "pv編號受理號碼",
        "Module_Brand", "Module_Model", "Module_Qty",
        "Inverter_Brand", "Inverter_Model", "Inverter_Qty", "躉購費率",
    ]

    rows_113 = [
        # 1. 正常案場 + 分機號碼 + 兩列模組（第二列主檔留空模擬垂直合併）
        [
            "範例能源有限公司", "林大明", "晨光五廠(一期)", "林大明 / 陳小姐",
            "0912-345-678\n04-23456789#102", 499.21, "臺中市西屯區工業區一路100號",
            "工廠", "113001PV0001", "友達 AUO", "PM060MW3-320W", 1000,
            "台達 Delta", "M70A", 7, 4.52,
        ],
        [
            None, None, None, None, None, None, None, None, None,
            "友達 AUO", "PM060MW3-330W", 543, None, None, None, None,
        ],
        # 獨立附註碎列（測試向上折回 Module_Note）
        [
            None, None, None, None, None, None, None, None, None,
            None, "(有VPC)", None, None, None, None, None,
        ],
        # 2. 特登 工廠（含空白）+ 同格多組逆變器型號/數量（換行分隔）+ 電話備註拆解
        [
            "永晝光電股份有限公司", "王小華", "星河精密(特登)", "王小華、王大炯",
            "0922333444(主要聯絡人:王大炯)", 298.5, "彰化縣鹿港鎮彰濱東五路88號", "特登 工廠",
            "113002PV0015", "元晶 TSEC", "TS60-6M3-380H", 785,
            "LK", "SUN2000-100KTL\nSUN2000-50KTL", "2\n1", 4.68,
        ],
        # 3. 跨表容量不符 + 無效電話（超過10碼黏在一起）
        [
            "協作EPC夥伴A", "張志豪", "南科物流倉儲", "張志豪",
            "09335556660988777888", 150.0, "臺南市新市區南科三路12號",
            "倉儲", "113003PV0088 113123456", "新日光 NSP", "D6M370B3A", 405,
            "SMA", "STP-50-40", 3, 4.41,
        ],
    ]

    rows_114 = [
        # 4. 2025 年掛錶案場（主表 FIT 留空，測試從發電表補齊 FIT）
        [
            "範例能源有限公司", "李美玲", "海風科技舊廠", "李美玲",
            "03-5551234 轉 205", 350.0, "新竹縣竹北市台元街26號", "廠房",
            "114001PV0009", "聯合再生 URE", "D7K400H8A", 875,
            "台達 Delta", "M100A", 3, None,
        ],
        # 5. 僅在主表有、發電表尚無之未併網案場（測試孤兒對照）
        [
            "範例能源有限公司", "趙建國", "北屯新建置案場", "趙建國",
            "0955-111-222", 199.8, "臺中市北屯區松竹路三段50號", "工廠",
            "114005PV0099", "元晶 TSEC", "TS60-400W", 500,
            "台達 Delta", "M70A", 3, 4.35,
        ],
    ]

    out_path = SAMPLE_DIR / "案件進度追蹤.xlsx"
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        for sheet, data in [("113年", rows_113), ("114年", rows_114)]:
            df_sheet = pd.DataFrame([header_banner, cols] + data)
            df_sheet.to_excel(writer, sheet_name=sheet, index=False, header=False)
    print(f"✅ 已產出 {out_path}")


def build_sample_power_excel() -> None:
    """產出 02_process/115年發電量監控_20261008.xlsx（模擬《發電量監控.xlsx》，含 Year 欄位與 2023~2025 數據）。"""
    cols = [
        "Year", "案場名稱", "案場類型", "自有/維運", "設置容量",
        "掛錶日期(監控裝設)", "躉購費率", "地區",
        "1月發電量(kWh)", "2月發電量(kWh)", "3月發電量(kWh)", "4月發電量(kWh)",
        "5月發電量(kWh)", "6月發電量(kWh)", "7月發電量(kWh)", "8月發電量(kWh)",
        "9月發電量(kWh)", "10月發電量(kWh)", "11月發電量(kWh)", "12月發電量(kWh)",
    ]
    rng = np.random.default_rng(42)

    def gen_months(cap: float, scale: float = 105.0) -> list[float]:
        season = [0.75, 0.80, 0.95, 1.05, 1.15, 1.20, 1.25, 1.18, 1.10, 0.95, 0.82, 0.72]
        return [round(cap * scale * s * rng.uniform(0.92, 1.08), 1) for s in season]

    rows = []

    # 1. 晨光五廠（2023 民國年掛錶，跨 2023、2024、2025 穩定發電；2025 製造一筆屬性衝突與漏填）+ 設置容量差異<設定值
    rows.append([2023, "晨光五廠(一期)", "工廠", "自建", 499.2, "111/11/15", 4.52, "台中西屯", *gen_months(499.2)])
    rows.append([2024, "晨光精密一期", "工廠", "自建", 499.2, "2022-11-15", 4.52, "台中西屯", *gen_months(499.2)])
    m_2025 = gen_months(499.2)
    m_2025[6] = None  # 7 月漏填 -> 觸發 audit_missing_production
    rows.append([2025, "晨光精密一期", "工廠", "宏圖", 499.2, "2022-11-15", 4.52, "台中西屯", *m_2025])

    # 2. 星河精密（發電表寫「工廠」，主表寫「特登 工廠」-> 測試自動等價放行並統一為「特登工廠」）
    rows.append([
        2024, "星河精密", "工廠", "自建", 298.5, "2024-02-10", 4.68, "彰化鹿港",
        0, 0, *gen_months(298.5)[2:],
    ])
    m_star_2025 = gen_months(298.5)
    m_star_2025[3] = 0.0  # 4 月營運中突然 0 發電 -> 觸發 audit_zero_production 嚴重警報 + 自有/維運符號轉成公司定義
    rows.append([2025, "星河精密", "工廠", "-", 298.5, "2024-02-10", 4.68, "彰化鹿港", *m_star_2025])

    # 3. 南科物流倉儲（發電表寫 155.4 kWp vs 主表 150.0 kWp -> 觸發 audit_cross_mismatch）
    rows.append([2024, "南科物流倉儲", "倉儲", "宏圖", 155.4, "2023-06-01", 4.41, "台南新市", *gen_months(155.4)])

    # 4. 海風綠能科技（2025 年掛錶，提供 FIT 4.38 補齊主表空值）
    rows.append([
        2025, "海風綠能科技", "工廠", "自建", 350.0, "2025-03-01", 4.38, "新竹竹北",
        0, 0, 1200.0, *gen_months(350.0)[3:],
    ])

    # 5. 未建檔東區廠（進度表未建檔 -> 觸發 audit_unmatched_cases，並測試自動併入 cases 與補齊 City）
    rows.append([2025, "未建檔東區廠", "工廠", "自建", 120.0, "2024-08-15", 4.50, "亂填地區", *gen_months(120.0)])

    # 6. 掛錶日期悖論測試案場（2023 年已有發電量，掛錶日卻誤填 2025-05-01 -> 觸發 audit_date_paradox）
    rows.append([2023, "時光逆流光電廠", "工廠", "自建", 200.0, "2025-05-01", 4.80, "雲林斗六", *gen_months(200.0)])

    out_path = SAMPLE_DIR / "115年發電量監控_20261008.xlsx"
    df_power = pd.DataFrame(rows, columns=cols)
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        df_power.to_excel(writer, sheet_name="2021", index=False)
    print(f"✅ 已產出 {out_path}")


def build_sample_info_excel() -> None:
    """產出 02_process/sample_info.xlsx（模擬中途停用僅進 staging 備查之《進度表.xlsx》）。"""
    header_banner = ["自用進度表（合成去識別化測試資料 - 僅供 staging 備查）"] + [""] * 13
    cols = [
        "簽約公司", "業主名稱", "聯絡人", "聯絡電話", "總容量",
        "施工住址", "受理編號", "PV編號",
        "Module_Brand", "Module_Model", "Module_Qty",
        "Inverter_Brand", "Inverter_Model", "Inverter_Qty",
    ]

    rows_114 = [
        [
            "範例能源有限公司", "林大明", "林大明", "0912345678", 499.2,
            "臺中市西屯區工業區一路100號(C8)", "113-A-001", "113001PV0001",
            "友達 AUO", "PM060MW3-320W", 1000, "台達 Delta", "M70A", 7,
        ],
    ]

    # 113年分頁模擬原本第13欄（索引12）為 "型號*量" 合併格式，測試 run_info_input 的特殊拆欄邏輯
    cols_113 = cols[:12] + ["Inverter_Model_Qty"]
    rows_113 = [
        [
            "永晝光電股份有限公司", "王小華", "王小華", "0922333444", 298.5,
            "彰化縣鹿港鎮彰濱東五路88號", "113-B-015", "113002PV0015",
            "元晶 TSEC", "TS60-6M3-380H", 785, "LK", "SUN2000-100KTL*3",
        ],
    ]

    out_path = SAMPLE_DIR / "進度表.xlsx"
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        pd.DataFrame([header_banner, cols] + rows_114).to_excel(
            writer, sheet_name="114年", index=False, header=False
        )
        pd.DataFrame([header_banner[:13], cols_113] + rows_113).to_excel(
            writer, sheet_name="113年", index=False, header=False
        )
    print(f"✅ 已產出 {out_path}")



if __name__ == "__main__":
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    build_sample_mapping()
    build_sample_case_excel()
    build_sample_power_excel()
    build_sample_info_excel()
    print("\n🎉 所有去識別化合成測試資料已生成完畢！")
