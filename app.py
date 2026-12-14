import base64
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

DB_PATH = Path("03_output/staging.db")
BG_IMAGE_PATH = Path("assets/潔能.jpeg")

AUDIT_TABLES = {
    "未建檔案場 (audit_unmatched_cases)": "audit_unmatched_cases",
    "非首月零發電 (audit_zero_production)": "audit_zero_production",
    "漏填發電量 (audit_missing_production)": "audit_missing_production",
    "跨表容量/類型差異 (audit_cross_mismatch)": "audit_cross_mismatch",
    "跨月屬性衝突 (audit_attr_conflict)": "audit_attr_conflict",
    "無效電話格式 (audit_invalid_phones)": "audit_invalid_phones",
}

DISPLAY_COLS = {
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
    "Sunshine_Achieve_Pct": "日照達成率 (%)",
}


st.set_page_config(page_title="太陽能案場戰情室", layout="wide")


def apply_faded_background(img_path: Path) -> None:
    if not img_path.exists():
        return
    mime = "image/png" if img_path.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(img_path.read_bytes()).decode()
    st.markdown(
        f"""
        <style>
        .stApp {{
            background-image:
                linear-gradient(rgba(250, 250, 247, 0.85), rgba(250, 250, 247, 0.85)),
                url("data:{mime};base64,{b64}");
            background-size: cover;
            background-position: center;
            background-attachment: fixed;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )

apply_faded_background(BG_IMAGE_PATH)
st.title("太陽能案場發電與稽核戰情室")

@st.cache_data(ttl=60)
def load_table(name: str) -> pd.DataFrame:
    with sqlite3.connect(DB_PATH) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = ? AND type IN ('table', 'view')",
            (name,),
        ).fetchone()
        if not exists:
            return pd.DataFrame()
        return pd.read_sql(f'SELECT * FROM "{name}"', conn)

def highlight_sunshine(val):
    if pd.isna(val):
        return ""
    if val < 80:
        return "background-color: #FEE2E2; color: #991B1B;"
    if val < 95:
        return "background-color: #FEF3C7; color: #92400E;"
    return "background-color: #DCFCE7; color: #166534;"

def style_report_table(df: pd.DataFrame, is_metrics: bool = False):
    display_df = df.drop(columns=["Case_ID", "Contact_ID"], errors="ignore").copy()

    if "Set_Up_Date" in display_df.columns:
        display_df["Set_Up_Date"] = (
            pd.to_datetime(display_df["Set_Up_Date"], errors="coerce")
            .dt.strftime("%Y-%m-%d")
        )

    display_df = display_df.rename(columns=DISPLAY_COLS)

    styler = display_df.style.format(precision=2, na_rep="—").set_table_styles(
        [
            {
                "selector": "th",
                "props": [
                    ("background-color", "#96B6E9"),
                    ("color", "#175188"),
                    ("font-weight", "600"),
                ],
            }
        ]
    )

    if "案場名稱" in display_df.columns:
        styler = styler.map(
            lambda _: "background-color: #FEF3C7; color: #78350F; font-weight: 600;",
            subset=["案場名稱"],
        )
    if is_metrics and "日照達成率 (%)" in display_df.columns:
        styler = styler.map(highlight_sunshine, subset=["日照達成率 (%)"])
    return styler

if not DB_PATH.exists():
    st.error("找不到 03_output/staging.db。請先執行管線建立資料庫。")
    st.stop()

df_cases = load_table("cases")
df_metrics = load_table("power_metrics")

if df_metrics.empty:
    st.warning("power_metrics 沒有資料，請確認 Transform_pipeline.py 已建立 VIEW。")
    st.stop()

# ==========================================
# 左側篩選器（年度、縣市、案場）
# ==========================================
st.sidebar.header("篩選")

years = sorted(df_metrics["Year_Month"].dropna().str[:4].unique().tolist(), reverse=True)
selected_year = st.sidebar.selectbox("年度", ["全部"] + years)

cities = sorted(df_metrics["City"].dropna().unique().tolist())
selected_cities = st.sidebar.multiselect("縣市", cities)

site_pool = df_metrics.copy()
if selected_year != "全部":
    site_pool = site_pool[site_pool["Year_Month"].str.startswith(selected_year, na=False)]
if selected_cities:
    site_pool = site_pool[site_pool["City"].isin(selected_cities)]

# 聯集主表與發電表案名，確保僅在主表建檔的案場也能在 Tab 2 查到
all_site_names = sorted(
    set(site_pool["Case_Name"].dropna()).union(
        set(df_cases["Case_Name"].dropna()) if selected_year == "全部" and not selected_cities else set()
    )
)
selected_site = st.sidebar.selectbox("案場", ["全部"] + all_site_names)

view = site_pool.copy()
if selected_site != "全部":
    view = view[view["Case_Name"] == selected_site]

# ==========================================
# 雙分頁架構
# ==========================================
tab_monitor, tab_master = st.tabs(["發電戰情與稽核", "案場基本資料與設備清冊"])

with tab_monitor:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("主檔案場數", len(df_cases))
    c2.metric("篩選區間總發電 (kWh)", f"{view['Monthly_Production'].sum():,.0f}")
    c3.metric("平均日等效時數", f"{view['Daily_Per_kWp'].mean():.2f}" if view["Daily_Per_kWp"].notna().any() else "—")
    c4.metric(
        "平均日照達成率",
        f"{view['Sunshine_Achieve_Pct'].mean():.1f}%" if view["Sunshine_Achieve_Pct"].notna().any() else "—",
    )

    st.subheader("月發電量趨勢")
    monthly = (
        view.groupby("Year_Month", as_index=False)["Monthly_Production"]
        .sum()
        .sort_values("Year_Month")
    )
    st.line_chart(monthly, x="Year_Month", y="Monthly_Production", color="#D97706")

    st.subheader("案場指標明細")
    sorted_site = view.sort_values(["Case_Name", "Year_Month"])
    st.table(style_report_table(sorted_site, is_metrics=True))

    st.subheader("管線稽核清單")
    audit_counts = {label: len(load_table(tbl)) for label, tbl in AUDIT_TABLES.items()}
    picked_audit = st.selectbox(
        "稽核表",
        list(AUDIT_TABLES.keys()),
        format_func=lambda k: f"{k} — {audit_counts[k]} 筆",
    )
    audit_df = load_table(AUDIT_TABLES[picked_audit])
    if audit_df.empty:
        st.success("目前 0 筆。")
    else:
        if AUDIT_TABLES[picked_audit] == "audit_zero_production":
            st.error(f"共 {len(audit_df)} 筆疑似停機，優先排查。")
        else:
            st.warning(f"共 {len(audit_df)} 筆待核對。")
        st.table(style_report_table(audit_df, is_metrics=False))

with tab_master:
    df_addr = load_table("case_address")
    df_contacts = load_table("contacts")
    df_mod = load_table("case_module")
    df_inv = load_table("case_inverter")

    if selected_site == "全部":
        st.info("在左側選單選擇單一「案場」，可展開聯絡窗口、模組與逆變器明細。")
        st.subheader("案場主檔總覽")
        master_overview = df_cases.copy()
        if not df_addr.empty and "Case_ID" in df_addr.columns:
            addr_subset = df_addr[["Case_ID", "City", "District", "Address"]].drop_duplicates(subset=["Case_ID"])
            master_overview = pd.merge(master_overview, addr_subset, on="Case_ID", how="left")
        if selected_cities and "City" in master_overview.columns:
            master_overview = master_overview[master_overview["City"].isin(selected_cities)]
        st.table(style_report_table(master_overview, is_metrics=False))
    else:
        st.subheader(f"案場基本資料：{selected_site}")
        site_case = df_cases[df_cases["Case_Name"] == selected_site]
        if site_case.empty:
            st.warning("此案場僅出現在發電量表，尚未建立主檔資料。")
        else:
            site_id = site_case["Case_ID"].iloc[0]
            if not df_addr.empty and pd.notna(site_id):
                site_addr = df_addr[df_addr["Case_ID"] == site_id][["City", "District", "Address", "Address_Note"]]
                site_profile = pd.merge(
                    site_case,
                    df_addr[df_addr["Case_ID"] == site_id][["Case_ID", "City", "District", "Address", "Address_Note"]],
                    on="Case_ID",
                    how="left",
                )
            else:
                site_profile = site_case
            st.table(style_report_table(site_profile, is_metrics=False))

            st.subheader("聯絡窗口清冊")
            site_contacts = df_contacts[df_contacts["Case_Name"] == selected_site] if not df_contacts.empty else pd.DataFrame()
            if site_contacts.empty:
                st.caption("無聯絡人紀錄。")
            else:
                st.table(style_report_table(site_contacts, is_metrics=False))

            col_mod, col_inv = st.columns(2)
            with col_mod:
                st.subheader("模組規格明細")
                site_mod = df_mod[df_mod["Case_Name"] == selected_site] if not df_mod.empty else pd.DataFrame()
                if site_mod.empty:
                    st.caption("無模組紀錄。")
                else:
                    st.table(style_report_table(site_mod, is_metrics=False))

            with col_inv:
                st.subheader("逆變器規格明細")
                site_inv = df_inv[df_inv["Case_Name"] == selected_site] if not df_inv.empty else pd.DataFrame()
                if site_inv.empty:
                    st.caption("無逆變器紀錄。")
                else:
                    st.table(style_report_table(site_inv, is_metrics=False))
