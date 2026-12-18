"""
main.py - 太陽能案場 ELT 資料管線主執行檔
一鍵執行三段式 ELT 流程、分級警報日誌記錄，並匯出異常稽核報告與正規化資料庫總表 Excel。
"""
import io
import logging
import sqlite3
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
import pandas as pd
from Input_pipeline import run_all_input
from Clean_and_Validate_pipeline import run_all_clean
from Transform_pipeline import run_all_transform

DB_PATH = "03_output/staging.db"

AUDIT_TABLES = {
    "audit_zero_production": "1_真實發電停機異常",
    "audit_missing_production": "2_已營運漏填發電量",
    "audit_cross_mismatch": "3_跨表容量與類型異常",
    "audit_attr_conflict": "4_跨月屬性衝突",
    "audit_unmatched_cases": "5_未建檔孤兒案場",
    "audit_invalid_phones": "6_無效電話格式異常",
    "audit_date_paradox": "7_掛錶日期悖論",
}

CRITICAL_TABLES = {"audit_zero_production"}

EXPORT_SHEETS = [
    ("cases", "1_案場主檔"),
    ("power_metrics", "2_發電與收益指標"),
    ("power_records", "3_月發電明細"),
    ("contacts", "4_聯絡窗口清冊"),
    ("case_address", "5_標準化地址"),
    ("case_module", "6_模組規格明細"),
    ("case_inverter", "7_逆變器規格明細"),
    ("sunshine_hour", "8_各縣市日照基準"),
]

def setup_logging() -> logging.Logger:
    """初始化分流日誌（終端機 + 一般紀錄檔 + 嚴重警報檔）。"""
    Path("03_output").mkdir(parents=True, exist_ok=True)
    
    log_formatter = logging.Formatter(
        fmt="%(asctime)s - [%(name)s] - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(log_formatter)
    
    file_handler = logging.FileHandler("03_output/pipeline.log", encoding="utf-8")
    file_handler.setFormatter(log_formatter)
    
    critical_handler = logging.FileHandler("03_output/critical_alerts.log", encoding="utf-8")
    critical_handler.setLevel(logging.ERROR)
    critical_handler.setFormatter(log_formatter)
    
    logging.basicConfig(
        level=logging.INFO,
        handlers=[stream_handler, file_handler, critical_handler],
        force=True,
    )

    return logging.getLogger("EnergyPipeline")

def export_audit_report(db_path: str, today_str: str, logger: logging.Logger) -> None:
    """讀取所有 audit_* 異常表並匯出多分頁稽核報告。"""
    report_path = f"03_output/全管線異常稽核報告_{today_str}.xlsx"
    has_any_issue = False
    
    with sqlite3.connect(db_path) as conn, pd.ExcelWriter(report_path, engine="openpyxl") as writer:
        existing_tables = pd.read_sql(
            "SELECT name FROM sqlite_master WHERE type='table';", conn
        )["name"].tolist()
        for table_name, sheet_name in AUDIT_TABLES.items():
            issue_df = (
                pd.read_sql(f'SELECT * FROM "{table_name}"', conn)
                if table_name in existing_tables
                else pd.DataFrame()
            )

            if len(issue_df) > 0:
                has_any_issue = True
                if table_name in CRITICAL_TABLES:
                    logger.error(
                        "🚨 【嚴重異常 - %s】偵測到 %d 筆疑似設備停機斷線！已寫入 critical_alerts.log",
                        sheet_name,
                        len(issue_df),
                    )
                else:
                    logger.warning("⚠️ 【資料異常 - %s】偵測到 %d 筆待確認資料", sheet_name, len(issue_df))

                issue_df.to_excel(writer, sheet_name=sheet_name, index=False)
                ws = writer.sheets[sheet_name]
                for idx, col in enumerate(issue_df.columns, 1):
                    col_max = issue_df[col].astype(object).fillna("").astype(str).map(len).max()
                    max_len = max(int(col_max) if pd.notna(col_max) else 0, len(str(col)))
                    col_letter = ws.cell(row=1, column=idx).column_letter
                    ws.column_dimensions[col_letter].width = min(max_len * 1.8 + 4, 50)
            else:
                logger.info("✅ 【%s】檢核通過（0 筆異常）", sheet_name)
                pd.DataFrame({"檢核結果": ["✅ 全數通過，無異常資料"]}).to_excel(
                    writer, sheet_name=sheet_name, index=False
                )

    if has_any_issue:
        logger.info("📁 已將所有異常明細分頁匯出至：%s", report_path)
    else:
        logger.info("✅ 全數檢核通過，無任何異常資料！")

def export_normalized_snapshot(db_path: str, today_str: str, logger: logging.Logger) -> None:
    """匯出正規化後的 8 張核心資料表與 VIEW 至 Excel 總表。"""
    output_excel = f"03_output/正規化資料庫總表_{today_str}.xlsx"
    with sqlite3.connect(db_path) as conn, pd.ExcelWriter(output_excel, engine="openpyxl") as writer:
        for table_name, sheet_name in EXPORT_SHEETS:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = ? AND type IN ('table', 'view')",
                (table_name,),
            ).fetchone()
            if not exists:
                logger.warning("⚠️ 找不到資料表或 VIEW：%s，已跳過", table_name)
                continue

            df = pd.read_sql(f'SELECT * FROM "{table_name}"', conn)

            if "Set_Up_Date" in df.columns:
                df["Set_Up_Date"] = pd.to_datetime(df["Set_Up_Date"], errors="coerce").dt.strftime("%Y-%m-%d")

            df.to_excel(writer, sheet_name=sheet_name, index=False)

            ws = writer.sheets[sheet_name]
            for idx, col in enumerate(df.columns, 1):
                col_max = df[col].astype(object).fillna("").astype(str).map(len).max()
                max_len = max(int(col_max) if pd.notna(col_max) else 0, len(str(col)))
                col_letter = ws.cell(row=1, column=idx).column_letter
                ws.column_dimensions[col_letter].width = min(max_len * 1.4 + 4, 50)

    # 👇 退出 for 與 with 縮排，全部 8 張分頁寫完後只印這一行
    logger.info("📊 全部正規化資料表已匯出至：%s", output_excel)


def run_pipeline(db_path: str = DB_PATH) -> None:
    """執行完整 ELT 管線並產出所有報表。"""
    logger = setup_logging()
    logger.info("========== 開始執行太陽能案場 ELT 資料管線 ==========")

    try:
        with redirect_stdout(io.StringIO()):
            logger.info("[1/3] 執行 Input_pipeline (Extract & Load)...")
            run_all_input(db_path=db_path)

            logger.info("[2/3] 執行 Clean_and_Validate_pipeline (Clean & Single-Table Audit)...")
            run_all_clean(db_path=db_path)

            logger.info("[3/3] 執行 Transform_pipeline (3NF Normalization & Metrics)...")
            run_all_transform(db_path=db_path, verbose=False)

        logger.info("🎉 全管線執行成功！所有乾淨表與 audit_* 異常表皆已寫入 %s", db_path)

        today_str = datetime.now().strftime("%Y%m%d")

        export_audit_report(db_path=db_path, today_str=today_str, logger=logger)
        export_normalized_snapshot(db_path=db_path, today_str=today_str, logger=logger)

    except Exception as e:
        logger.exception("❌ 管線執行過程中發生未預期致命錯誤：%s", e)
        raise  # 👈 必須縮排在 except 裡面


# 👇 必須靠最左側（0 縮排），且 name 與 main 前後各有兩個底線
if __name__ == "__main__":
    run_pipeline()
