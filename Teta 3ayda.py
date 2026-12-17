import html
import json
import uuid
import textwrap
from datetime import date, datetime, timedelta

import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials

st.set_page_config(
    page_title="نظام إدارة توزيع ومبيعات المخللات",
    page_icon="🫙",
    layout="wide",
    initial_sidebar_state="expanded",
)

# =========================================================
# 0. الثوابت وإعدادات Google Sheets والصلاحيات
# =========================================================
SHEETS_SCHEMA = {
    "items": ["id", "name", "unit", "cost", "price", "stock", "min_stock"],
    "supply_vouchers": ["id", "date", "product_id", "qty", "unit_price", "total", "notes"],
    "couriers": ["id", "name", "phone", "active", "rate_type", "rate_val", "default_client_fee"],
    "customers": ["id", "name", "phone", "area", "address"],
    "invoices": [
        "id",
        "invoice_no",
        "customer_id",
        "customer_name",
        "customer_phone",
        "courier_id",
        "courier_name",
        "created_date",
        "delivery_date",
        "status",
        "payment_type",
        "discount",
        "customer_delivery",
        "courier_fee",
        "items_json",
        "notes",
    ],
    "settlements": [
        "id",
        "type",
        "party_id",
        "party_name",
        "amount",
        "date",
        "method",
        "status",
        "notes",
    ],
    "users": ["username", "password", "name", "role", "courier_id", "dashboard_kpis"],
    "settings": ["key", "value"],
}

DEFAULT_SETTINGS = {
    "project_name": "البركة للمخللات",
    "project_phone": "01098765432",
    "project_address": "القاهرة - مدينة نصر - مخزن التوزيع",
    "partner_name": "الحاج سيد (شريك البضاعة)",
}

ROLE_LABELS = {
    "admin": "الإدارة (صلاحية كاملة)",
    "partner": "الشريك (بضاعة المخزن ومستحقاته)",
    "staff": "مسؤول الفواتير والمخزن",
    "courier": "مندوب التوصيل",
}

LEGACY_KEYS = [
    "pickles_erp_v3",
    "albaraka_pickles_erp_v3",
    "pickles_erp_v2",
    "pickles_erp_v1",
    "pickles_erp_data",
    "albaraka_pickles_erp_v2",
    "albaraka_pickles_erp_v1",
]

UNIT_OPTIONS = [
    "جردل 5 كيلو",
    "جردل 10 كيلو",
    "جردل 15 كيلو",
    "برطمان",
    "كرتونة",
    "كيلو",
]

PAYMENT_METHODS = [
    "نقدي (كاش)",
    "انستاباي / تحويل بنكي",
    "فودافون كاش",
]


def esc(val) -> str:
    return html.escape("" if val is None else str(val))


def to_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        if isinstance(val, (int, float)):
            return int(round(float(val)))
        cleaned = str(val).replace(",", "").replace("ج.م", "").strip()
        if not cleaned:
            return default
        return int(round(float(cleaned)))
    except Exception:
        return default


def fmt_money(num) -> str:
    return f"{to_int(num, 0):,} ج.م"


def today_iso() -> str:
    return date.today().isoformat()


def parse_iso_date(val) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if not val:
        return date.today()
    s = str(val).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            pass
    return date.today()


def fmt_date_ddmmyyyy(iso_str: str) -> str:
    if not iso_str:
        return "-"
    s = str(iso_str).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).strftime("%d/%m/%Y")
        except Exception:
            pass
    return s


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:7].upper()}"


def normalize_order_status(raw_status) -> str:
    s = str(raw_status or "").strip().lower()
    if s in ("under_prep", "preparing", "prep", "pending", "تحت التحضير", "تحت التجهيز", "معلق"):
        return "under_prep"
    return "delivered"


def normalize_payment_type(raw_pay) -> str:
    s = str(raw_pay or "").strip().lower()
    if s in ("credit", "deferred", "آجل", "اجل", "ذمم"):
        return "credit"
    return "cash"


def _prepare_cart_items(raw_items: list) -> list:
    prepared = []
    for item in raw_items or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row["line_id"] = str(row.get("line_id") or uid("LINE"))
        row["qty"] = max(1, to_int(row.get("qty"), 1))
        row["sellPrice"] = max(0, to_int(row.get("sellPrice"), 0))
        prepared.append(row)
    return prepared


def flash_toast(msg: str, icon: str = "✅"):
    st.session_state["flash_toast"] = (icon, msg)


# =========================================================
# 1. التصميم والستايل (طبق الأصل لنسخة HTML)
# =========================================================
def inject_custom_css():
    st.markdown(
        """
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;500;600;700;800&display=swap" rel="stylesheet">
        <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
        <style>
            html, body, .stApp, [class*="css"] {
                direction: rtl;
                text-align: right;
                font-family: 'Cairo', sans-serif !important;
            }
            .stApp {
                background-color: #f6f8f5;
                color: #1f2937;
            }
            .main .block-container {
                padding-top: 1.1rem;
                padding-bottom: 2.5rem;
                max-width: 1380px;
            }
            header[data-testid="stHeader"] {
                background: transparent;
            }

            /* الشريط الجانبي (Olive 900) */
            [data-testid="stSidebar"] {
                background-color: #293722 !important;
                color: #ffffff !important;
                border-left: 1px solid #314228;
            }
            [data-testid="stSidebar"] * {
                font-family: 'Cairo', sans-serif !important;
            }
            [data-testid="stSidebar"] .stMarkdown,
            [data-testid="stSidebar"] p,
            [data-testid="stSidebar"] span,
            [data-testid="stSidebar"] label {
                color: #e5ece0;
            }
            [data-testid="stSidebar"] .stButton button {
                background-color: transparent !important;
                color: #e5ece0 !important;
                border: 1px solid transparent !important;
                border-radius: 12px !important;
                font-weight: 700 !important;
                font-size: 13px !important;
                justify-content: flex-start !important;
                text-align: right !important;
                padding: 0.6rem 0.9rem !important;
                transition: all 0.2s ease !important;
            }
            [data-testid="stSidebar"] .stButton button:hover {
                background-color: #314228 !important;
                color: #ffffff !important;
            }
            [data-testid="stSidebar"] .stButton button[kind="primary"] {
                background-color: #3a512f !important;
                color: #ffffff !important;
                border-right: 4px solid #e2b056 !important;
                border-top: 1px solid #49663a !important;
                border-bottom: 1px solid #49663a !important;
                border-left: 1px solid #49663a !important;
            }
            [data-testid="stSidebar"] .stDownloadButton button {
                background-color: #314228 !important;
                color: #ffffff !important;
                border: 1px solid #49663a !important;
                border-radius: 10px !important;
                font-size: 12px !important;
                font-weight: 700 !important;
            }
            [data-testid="stSidebar"] .stDownloadButton button:hover {
                background-color: #3a512f !important;
                border-color: #e2b056 !important;
            }

            /* أزرار المحتوى الرئيسي */
            .stButton button[kind="primary"],
            .stFormSubmitButton button {
                background-color: #3a512f !important;
                color: #ffffff !important;
                border: 1px solid #3a512f !important;
                border-radius: 12px !important;
                font-weight: 700 !important;
                transition: all 0.15s ease !important;
            }
            .stButton button[kind="primary"]:hover,
            .stFormSubmitButton button:hover {
                background-color: #314228 !important;
                border-color: #314228 !important;
            }
            .stButton button[kind="secondary"] {
                border-radius: 12px !important;
                font-weight: 700 !important;
                border: 1px solid #d1d5db !important;
                background-color: #ffffff !important;
                color: #1f2937 !important;
            }
            .stButton button[kind="secondary"]:hover {
                background-color: #f3f4f6 !important;
                border-color: #9ca3af !important;
            }
            .stDownloadButton button {
                border-radius: 12px !important;
                font-weight: 700 !important;
            }

            /* تحسين شكل الإدخالات والبطاقات */
            [data-testid="stVerticalBlockBorderWrapper"] {
                background-color: #ffffff !important;
                border-radius: 16px !important;
                border: 1px solid #f1f5f9 !important;
                box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06) !important;
            }
            div[data-testid="stTextInput"] input,
            div[data-testid="stNumberInput"] input,
            div[data-testid="stDateInput"] input,
            div[data-baseweb="select"] > div {
                border-radius: 10px !important;
                font-family: 'Cairo', sans-serif !important;
            }

            /* الشريط العلوي الأبيض مطابق للـ HTML */
            .erp-topbar {
                background: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 16px;
                padding: 14px 20px;
                box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
                margin-bottom: 4px;
            }
            .erp-topbar-title {
                font-size: 20px;
                font-weight: 800;
                color: #293722;
                margin: 0;
            }
            .erp-topbar-sub {
                font-size: 12px;
                color: #6b7280;
                margin: 3px 0 0 0;
            }

            /* بطاقات المؤشرات KPI */
            .kpi-grid-4 {
                display: grid;
                grid-template-columns: repeat(4, minmax(0, 1fr));
                gap: 14px;
                margin: 10px 0 16px 0;
            }
            .kpi-grid-5 {
                display: grid;
                grid-template-columns: repeat(5, minmax(0, 1fr));
                gap: 12px;
                margin: 10px 0 16px 0;
            }
            @media (max-width: 1100px) {
                .kpi-grid-4, .kpi-grid-5 {
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                }
            }
            @media (max-width: 640px) {
                .kpi-grid-4, .kpi-grid-5 {
                    grid-template-columns: 1fr;
                }
            }
            .kpi-card {
                background: #ffffff;
                border-radius: 16px;
                padding: 18px;
                border: 1px solid #f1f5f9;
                box-shadow: 0 1px 3px rgba(0,0,0,0.05);
                transition: box-shadow 0.2s ease;
            }
            .kpi-card:hover {
                box-shadow: 0 4px 12px rgba(0,0,0,0.08);
            }
            .kpi-amber { border-right: 4px solid #f59e0b; }
            .kpi-blue { border-right: 4px solid #3b82f6; }
            .kpi-emerald { border-right: 4px solid #059669; }
            .kpi-top {
                display: flex;
                align-items: center;
                justify-content: space-between;
                margin-bottom: 10px;
            }
            .kpi-label {
                font-size: 12px;
                font-weight: 700;
                color: #6b7280;
            }
            .kpi-icon {
                width: 36px;
                height: 36px;
                border-radius: 12px;
                display: flex;
                align-items: center;
                justify-content: center;
                font-size: 15px;
            }
            .kpi-val {
                font-size: 24px;
                font-weight: 800;
                font-variant-numeric: tabular-nums;
                line-height: 1.2;
            }
            .kpi-sub {
                font-size: 11px;
                color: #6b7280;
                margin-top: 6px;
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 6px;
            }

            /* شريط الفصل المالي */
            .finance-banner {
                background: linear-gradient(270deg, #293722 0%, #314228 100%);
                color: #ffffff;
                padding: 18px 22px;
                border-radius: 16px;
                margin: 4px 0 18px 0;
                box-shadow: 0 4px 12px rgba(41, 55, 34, 0.16);
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                justify-content: space-between;
                gap: 16px;
            }
            .finance-banner-boxes {
                display: grid;
                grid-template-columns: repeat(3, minmax(120px, 1fr));
                gap: 10px;
                text-align: center;
            }
            .finance-mini-box {
                background: rgba(255, 255, 255, 0.10);
                padding: 9px 14px;
                border-radius: 12px;
            }

            /* بطاقات وأقسام مخصصة */
            .section-card {
                background: #ffffff;
                border-radius: 16px;
                padding: 18px 20px;
                border: 1px solid #f1f5f9;
                box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
                margin-bottom: 14px;
            }
            .section-head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 10px;
                margin-bottom: 12px;
            }
            .pill {
                display: inline-block;
                padding: 2px 10px;
                border-radius: 9999px;
                font-size: 11px;
                font-weight: 700;
                white-space: nowrap;
            }
            .pill-olive { background: #e5ece0; color: #293722; }
            .pill-amber { background: #fef3c7; color: #78350f; border: 1px solid #fcd34d; }
            .pill-emerald { background: #d1fae5; color: #065f46; }
            .pill-blue { background: #dbeafe; color: #1e3a8a; }
            .pill-red { background: #fee2e2; color: #991b1b; }
            .pill-red-solid { background: #dc2626; color: #ffffff; }

            /* جدول HTML أنيق للعرض */
            .erp-table-wrap {
                overflow-x: auto;
                border: 1px solid #e5e7eb;
                border-radius: 12px;
                background: #ffffff;
            }
            table.erp-table {
                width: 100%;
                border-collapse: collapse;
                font-size: 13px;
                text-align: right;
                direction: rtl;
            }
            table.erp-table thead tr {
                background: #f8fafc;
                color: #4b5563;
                font-size: 12px;
                border-bottom: 1px solid #e5e7eb;
            }
            table.erp-table th, table.erp-table td {
                padding: 10px 12px;
                text-align: right !important;
                border-bottom: 1px solid #f1f5f9;
                vertical-align: middle;
            }
            table.erp-table tbody tr:hover {
                background: #f9fafb;
            }

            /* رأس صفوف الجداول التفاعلية */
            .tbl-head-row {
                background: #f8fafc;
                color: #4b5563;
                font-size: 12px;
                font-weight: 700;
                padding: 9px 10px;
                border-radius: 10px;
                border: 1px solid #e5e7eb;
                margin-bottom: 4px;
            }
            .row-divider {
                border-bottom: 1px solid #f1f5f9;
                margin: 2px 0 6px 0;
            }

            /* صناديق POS الملونة */
            .pos-box-rose {
                background: rgba(255, 241, 242, 0.75);
                border: 1px solid #fecdd3;
                border-radius: 12px;
                padding: 10px 12px;
                margin-bottom: 10px;
            }
            .pos-box-blue {
                background: rgba(239, 246, 255, 0.75);
                border: 1px solid #bfdbfe;
                border-radius: 12px;
                padding: 10px 12px;
                margin-bottom: 10px;
            }
            .pos-box-amber {
                background: rgba(255, 251, 235, 0.9);
                border: 1px solid #fde68a;
                border-radius: 12px;
                padding: 12px 14px;
                margin-top: 10px;
                font-size: 12px;
            }
            .pos-box-olive {
                background: #f4f7f2;
                border: 1px solid #ccd9c3;
                border-radius: 12px;
                padding: 10px 12px;
                margin-top: 8px;
            }

            /* مستند الطباعة */
            .printable-sheet {
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 14px;
                padding: 20px;
                color: #111827;
            }


            .kpi-grid-dynamic {
                display: grid;
                gap: 14px;
                margin: 10px 0 16px 0;
            }
            .kpi-grid-dynamic .kpi-card {
                min-width: 0;
                overflow-wrap: anywhere;
            }
            .erp-table-wrap {
                max-width: 100%;
                -webkit-overflow-scrolling: touch;
                overscroll-behavior-x: contain;
            }
            table.erp-table {
                min-width: 620px;
            }
            @media (max-width: 900px) {
                .main .block-container {
                    padding-left: 1rem !important;
                    padding-right: 1rem !important;
                }
                .kpi-grid-dynamic {
                    grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
                }
                .finance-banner {
                    align-items: stretch;
                    flex-direction: column;
                }
                .finance-banner-boxes {
                    grid-template-columns: repeat(3, minmax(0, 1fr));
                    width: 100%;
                }
            }
            @media (max-width: 640px) {
                .main .block-container {
                    padding-top: 0.65rem !important;
                    padding-left: 0.65rem !important;
                    padding-right: 0.65rem !important;
                    padding-bottom: 1.5rem !important;
                }
                .erp-topbar {
                    padding: 12px !important;
                    border-radius: 12px !important;
                }
                .erp-topbar-title {
                    font-size: 17px !important;
                    line-height: 1.5 !important;
                }
                .erp-topbar-sub {
                    font-size: 11px !important;
                    line-height: 1.8 !important;
                }
                .kpi-grid-4, .kpi-grid-5, .kpi-grid-dynamic {
                    grid-template-columns: 1fr !important;
                    gap: 9px !important;
                }
                .kpi-card {
                    padding: 13px !important;
                    border-radius: 13px !important;
                }
                .kpi-val {
                    font-size: 21px !important;
                }
                .kpi-sub {
                    flex-wrap: wrap;
                    justify-content: flex-start;
                    line-height: 1.8;
                }
                .finance-banner {
                    padding: 14px !important;
                    gap: 12px !important;
                }
                .finance-banner-boxes {
                    grid-template-columns: 1fr !important;
                }
                .finance-mini-box {
                    padding: 10px !important;
                }
                .section-card {
                    padding: 13px !important;
                }
                [data-testid="stHorizontalBlock"] {
                    flex-wrap: wrap !important;
                    gap: 0.6rem !important;
                }
                [data-testid="stHorizontalBlock"] > [data-testid="column"] {
                    min-width: min(100%, 220px) !important;
                    flex: 1 1 100% !important;
                }
                [data-testid="stDataFrame"], [data-testid="stTable"] {
                    max-width: 100% !important;
                    overflow-x: auto !important;
                }
                .stButton button, .stDownloadButton button,
                .stFormSubmitButton button {
                    min-height: 42px !important;
                    white-space: normal !important;
                }
                input, textarea {
                    font-size: 16px !important;
                }
            }

            @media print {
                [data-testid="stSidebar"],
                header[data-testid="stHeader"],
                .stButton,
                .stDownloadButton,
                .no-print {
                    display: none !important;
                }
                .main .block-container {
                    padding: 0 !important;
                    max-width: 100% !important;
                }
                .printable-sheet {
                    border: none !important;
                    box-shadow: none !important;
                    padding: 8px !important;
                }
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


# =========================================================
# 2. الاتصال بـ Google Sheets وإدارة الجداول
# =========================================================
@st.cache_resource
def get_gspread_client():
    if "gcp_service_account" not in st.secrets:
        return None
    sa_dict = dict(st.secrets["gcp_service_account"])
    if "private_key" in sa_dict and isinstance(sa_dict["private_key"], str):
        sa_dict["private_key"] = sa_dict["private_key"].replace("\\n", "\n")
    creds = Credentials.from_service_account_info(
        sa_dict,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ],
    )
    return gspread.authorize(creds)


def open_spreadsheet():
    client = get_gspread_client()
    sheet_id = str(st.secrets.get("sheet_id", "") or "").strip()
    if not client or not sheet_id:
        st.error("يرجى ضبط `sheet_id` و `[gcp_service_account]` داخل إعدادات Secrets في Streamlit Cloud.")
        st.stop()
    return client.open_by_key(sheet_id)


def ensure_users_seeded(ws):
    rows = ws.get_all_records()
    if not rows:
        default_users = [
            ["admin", "1234", "المدير العام", "admin", ""],
            ["partner", "1234", "الشريك", "partner", ""],
            ["staff", "1234", "مسؤول الفواتير والمخزن", "staff", ""],
        ]
        ws.append_rows(default_users, value_input_option="USER_ENTERED")


def ensure_settings_seeded(ws):
    rows = ws.get_all_records()
    existing_keys = {str(r.get("key", "")).strip() for r in rows if r.get("key")}
    missing = [[k, v] for k, v in DEFAULT_SETTINGS.items() if k not in existing_keys]
    if missing:
        ws.append_rows(missing, value_input_option="USER_ENTERED")


def _rows_to_aligned_df(all_values: list, target_cols: list) -> pd.DataFrame:
    if not all_values:
        return pd.DataFrame(columns=target_cols)

    raw_headers = [str(h or "").strip() for h in all_values[0]]
    body_rows = all_values[1:]
    if not body_rows:
        return pd.DataFrame(columns=target_cols)

    alias_map = {
        "invoiceno": "invoice_no",
        "invoice_number": "invoice_no",
        "customerid": "customer_id",
        "customername": "customer_name",
        "customerphone": "customer_phone",
        "courierid": "courier_id",
        "couriername": "courier_name",
        "createddate": "created_date",
        "deliverydate": "delivery_date",
        "orderstatus": "status",
        "paymenttype": "payment_type",
        "customerdelivery": "customer_delivery",
        "deliveryfee": "customer_delivery",
        "courierfee": "courier_fee",
        "courierwage": "courier_fee",
        "itemsjson": "items_json",
        "items": "items_json",
        "minstock": "min_stock",
        "ratetype": "rate_type",
        "rateval": "rate_val",
        "defaultclientfee": "default_client_fee",
        "partyid": "party_id",
        "partyname": "party_name",
        "productid": "product_id",
        "unitprice": "unit_price",
    }

    normalized_headers = []
    for h in raw_headers:
        key = h.lower().replace(" ", "_")
        normalized_headers.append(alias_map.get(key, key))

    aligned_records = []
    for r in body_rows:
        if not any(str(cell or "").strip() for cell in r):
            continue
        row_dict = {col: "" for col in target_cols}
        for idx_c, h_norm in enumerate(normalized_headers):
            val = r[idx_c] if idx_c < len(r) else ""
            if h_norm in row_dict and (row_dict[h_norm] == "" or str(val).strip() != ""):
                row_dict[h_norm] = val
        aligned_records.append(row_dict)

    return pd.DataFrame(aligned_records, columns=target_cols)


def load_raw_sheets() -> dict:
    sh = open_spreadsheet()
    raw = {}
    for tab, cols in SHEETS_SCHEMA.items():
        try:
            ws = sh.worksheet(tab)
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=tab, rows=500, cols=max(10, len(cols) + 2))
            ws.append_row(cols, value_input_option="USER_ENTERED")

        if tab == "users":
            ensure_users_seeded(ws)
        elif tab == "settings":
            ensure_settings_seeded(ws)

        all_values = ws.get_all_values()
        raw_headers = [str(h or "").strip() for h in all_values[0]] if all_values else []
        df = _rows_to_aligned_df(all_values, cols)

        if raw_headers != cols:
            end_col = gspread.utils.rowcol_to_a1(1, len(cols)).replace("1", "")
            clean_df = df.reindex(columns=cols).fillna("")
            out_rows = [cols] + clean_df.astype(str).values.tolist()
            ws.clear()
            ws.update(f"A1:{end_col}{len(out_rows)}", out_rows, value_input_option="USER_ENTERED")

        raw[tab] = df.astype(object)
    return raw


@st.cache_data(ttl=15)
def cached_load_raw_sheets() -> dict:
    return load_raw_sheets()


def save_table_to_sheets(tab: str, df: pd.DataFrame):
    sh = open_spreadsheet()
    cols = SHEETS_SCHEMA[tab]
    ws = sh.worksheet(tab)
    clean_df = df.reindex(columns=cols).fillna("")
    rows = [cols] + clean_df.astype(str).values.tolist()
    ws.clear()
    ws.update("A1", rows, value_input_option="USER_ENTERED")
    st.cache_data.clear()


# =========================================================
# 3. طبقة التوافق بين Google Sheets وهيكل البيانات الموحد
# =========================================================
def parse_items_json(items_json_str) -> list:
    if items_json_str is None or items_json_str == "":
        return []
    if isinstance(items_json_str, list):
        raw_list = items_json_str
    else:
        try:
            parsed = json.loads(str(items_json_str))
            if isinstance(parsed, dict):
                raw_list = parsed.get("items") or parsed.get("lines") or []
            elif isinstance(parsed, list):
                raw_list = parsed
            else:
                raw_list = []
        except Exception:
            raw_list = []

    res = []
    for line in raw_list:
        if not isinstance(line, dict):
            continue
        pid = str(line.get("productId") or line.get("item_id") or line.get("id") or "").strip()
        name = str(line.get("name") or line.get("item_name") or line.get("title") or "صنف").strip()
        unit = str(line.get("unit") or line.get("package") or "وحدة").strip()
        qty = to_int(line.get("qty") if line.get("qty") is not None else line.get("quantity"), 0)
        sp = to_int(
            line.get("sellPrice")
            if line.get("sellPrice") is not None
            else (line.get("price") if line.get("price") is not None else line.get("unit_price")),
            0,
        )
        res.append({
            "line_id": str(line.get("line_id") or uid("LINE")),
            "productId": pid or name,
            "name": name,
            "unit": unit,
            "qty": qty,
            "sellPrice": sp,
        })
    return res


def sheets_to_app_data(raw: dict) -> dict:
    cfg_map = dict(DEFAULT_SETTINGS)
    s_df = raw.get("settings", pd.DataFrame())
    if not s_df.empty:
        for _, r in s_df.iterrows():
            k = str(r.get("key", "")).strip()
            if k:
                cfg_map[k] = str(r.get("value", "") or "")

    settings = {
        "projectName": cfg_map.get("project_name", "البركة للمخللات"),
        "projectPhone": cfg_map.get("project_phone", "01098765432"),
        "projectAddress": cfg_map.get("project_address", "القاهرة - مدينة نصر - مخزن التوزيع"),
        "partnerName": cfg_map.get("partner_name", "الحاج سيد (شريك البضاعة)"),
    }

    products = []
    items_df = raw.get("items", pd.DataFrame())
    if not items_df.empty:
        for _, r in items_df.iterrows():
            nm = str(r.get("name", "")).strip()
            if not nm:
                continue
            sp = to_int(r.get("price"), 0)
            if sp <= 0:
                sp = to_int(r.get("cost"), 0)
            products.append({
                "id": str(r.get("id") or uid("PRD")).strip(),
                "name": nm,
                "unit": str(r.get("unit") or "جردل 10 كيلو").strip(),
                "sellPrice": sp,
                "minStock": max(0, to_int(r.get("min_stock"), 5)),
                "_legacyStock": to_int(r.get("stock"), 0),
            })

    supply_vouchers = []
    sv_df = raw.get("supply_vouchers", pd.DataFrame())
    if not sv_df.empty:
        for _, r in sv_df.iterrows():
            pid = str(r.get("product_id", "")).strip()
            if not pid:
                continue
            q = to_int(r.get("qty"), 0)
            up = to_int(r.get("unit_price"), 0)
            tot = to_int(r.get("total"), q * up)
            supply_vouchers.append({
                "id": str(r.get("id") or uid("SUP")).strip(),
                "date": str(r.get("date") or today_iso())[:10],
                "productId": pid,
                "qty": q,
                "unitPrice": up,
                "total": tot,
                "notes": str(r.get("notes") or "").strip(),
            })

    if products and not supply_vouchers and any(p.get("_legacyStock", 0) > 0 for p in products):
        for p in products:
            st_q = to_int(p.get("_legacyStock"), 0)
            if st_q > 0:
                supply_vouchers.append({
                    "id": uid("SUP"),
                    "date": today_iso(),
                    "productId": p["id"],
                    "qty": st_q,
                    "unitPrice": to_int(p.get("sellPrice"), 0),
                    "total": st_q * to_int(p.get("sellPrice"), 0),
                    "notes": "رصيد مرحل من شيت الأصناف",
                })
        save_supply_vouchers_only(supply_vouchers)

    couriers = []
    c_df = raw.get("couriers", pd.DataFrame())
    if not c_df.empty:
        for _, r in c_df.iterrows():
            nm = str(r.get("name", "")).strip()
            if not nm:
                continue
            couriers.append({
                "id": str(r.get("id") or uid("COUR")).strip(),
                "name": nm,
                "phone": str(r.get("phone") or "").strip(),
                "active": str(r.get("active") or "yes").strip(),
                "rateType": str(r.get("rate_type") or "fixed").strip(),
                "rateVal": max(0, to_int(r.get("rate_val"), 25)),
                "defaultClientFee": max(0, to_int(r.get("default_client_fee"), 45)),
            })

    customers = []
    cu_df = raw.get("customers", pd.DataFrame())
    if not cu_df.empty:
        for _, r in cu_df.iterrows():
            nm = str(r.get("name", "")).strip()
            if not nm:
                continue
            customers.append({
                "id": str(r.get("id") or uid("CUST")).strip(),
                "name": nm,
                "phone": str(r.get("phone") or "").strip(),
                "area": str(r.get("area") or "").strip(),
                "address": str(r.get("address") or "").strip(),
            })

    prod_price_lookup = {}
    for p in products:
        prod_price_lookup[p["id"]] = p["sellPrice"]
        prod_price_lookup[p["name"]] = p["sellPrice"]

    invoices = []
    inv_df = raw.get("invoices", pd.DataFrame())
    if not inv_df.empty:
        for _, r in inv_df.iterrows():
            inv_id = str(r.get("invoice_no") or r.get("id") or uid("INV")).strip().lstrip("-")
            if inv_id.isdigit():
                inv_id = f"INV-{inv_id}"
            raw_id = str(r.get("id") or inv_id).strip()
            inv_date = str(r.get("created_date") or today_iso())[:10]
            deliv_date = str(r.get("delivery_date") or inv_date)[:10]
            items_list = parse_items_json(r.get("items_json", "[]"))
            for it in items_list:
                if to_int(it.get("sellPrice"), 0) <= 0:
                    it["sellPrice"] = prod_price_lookup.get(it["productId"], prod_price_lookup.get(it["name"], 0))

            g_sub = sum(to_int(x["qty"]) * to_int(x["sellPrice"]) for x in items_list)
            disc = min(g_sub, max(0, to_int(r.get("discount"), 0))) if g_sub > 0 else max(0, to_int(r.get("discount"), 0))
            net_g = max(0, g_sub - disc)
            d_fee = max(0, to_int(r.get("customer_delivery"), 0))
            c_wage = max(0, to_int(r.get("courier_fee"), 0))
            d_prof = d_fee - c_wage
            g_tot = net_g + d_fee

            invoices.append({
                "id": inv_id,
                "_sheetId": raw_id,
                "date": inv_date,
                "deliveryDate": deliv_date,
                "orderStatus": normalize_order_status(r.get("status")),
                "customerId": str(r.get("customer_id") or "").strip(),
                "customerName": str(r.get("customer_name") or "عميل").strip(),
                "customerPhone": str(r.get("customer_phone") or "").strip(),
                "courierId": str(r.get("courier_id") or "").strip(),
                "paymentType": normalize_payment_type(r.get("payment_type")),
                "items": items_list,
                "goodsSubtotal": g_sub,
                "discount": disc,
                "netGoodsTotal": net_g,
                "deliveryFee": d_fee,
                "courierWage": c_wage,
                "deliveryProfit": d_prof,
                "grandTotal": g_tot,
                "notes": str(r.get("notes") or "").strip(),
            })

    partner_settlements = []
    settlements = []
    set_df = raw.get("settlements", pd.DataFrame())
    if not set_df.empty:
        for _, r in set_df.iterrows():
            stype = str(r.get("type") or "courier").strip().lower()
            raw_st = str(r.get("status") or "completed").strip()
            norm_st = "pending" if raw_st in ("pending", "قيد التوريد") else "completed"
            rec = {
                "id": str(r.get("id") or uid("SET")).strip(),
                "date": str(r.get("date") or today_iso())[:10],
                "amount": max(0, to_int(r.get("amount"), 0)),
                "method": str(r.get("method") or "نقدي (كاش)").strip(),
                "status": norm_st,
                "notes": str(r.get("notes") or "").strip(),
            }
            if stype == "partner":
                partner_settlements.append(rec)
            else:
                rec["courierId"] = str(r.get("party_id") or "").strip()
                settlements.append(rec)

    users = []
    u_df = raw.get("users", pd.DataFrame())
    if not u_df.empty:
        for _, r in u_df.iterrows():
            uname = str(r.get("username") or "").strip()
            if uname:
                users.append({
                    "username": uname,
                    "password": str(r.get("password") or "").strip(),
                    "name": str(r.get("name") or uname).strip(),
                    "role": str(r.get("role") or "staff").strip(),
                    "courier_id": str(r.get("courier_id") or "").strip(),
                    "dashboard_kpis": str(r.get("dashboard_kpis") or "").strip(),
                })

    return {
        "settings": settings,
        "products": products,
        "supplyVouchers": supply_vouchers,
        "couriers": couriers,
        "customers": customers,
        "invoices": invoices,
        "partnerSettlements": partner_settlements,
        "settlements": settlements,
        "users": users,
    }


def save_settings_only(settings: dict):
    rows = [
        {"key": "project_name", "value": settings.get("projectName", "البركة للمخللات")},
        {"key": "project_phone", "value": settings.get("projectPhone", "")},
        {"key": "project_address", "value": settings.get("projectAddress", "")},
        {"key": "partner_name", "value": settings.get("partnerName", "الشريك المورد")},
    ]
    save_table_to_sheets("settings", pd.DataFrame(rows, columns=SHEETS_SCHEMA["settings"]))


def save_products_only(products: list, supply_vouchers: list):
    in_by_pid = {}
    for v in supply_vouchers:
        pid = str(v.get("productId") or "")
        in_by_pid[pid] = in_by_pid.get(pid, 0) + to_int(v.get("qty"), 0)

    rows = []
    for p in products:
        pid = p["id"]
        sp = to_int(p.get("sellPrice"), 0)
        rows.append({
            "id": pid,
            "name": p["name"],
            "unit": p.get("unit", "جردل 10 كيلو"),
            "cost": sp,
            "price": sp,
            "stock": in_by_pid.get(pid, 0),
            "min_stock": to_int(p.get("minStock"), 5),
        })
    save_table_to_sheets("items", pd.DataFrame(rows, columns=SHEETS_SCHEMA["items"]))


def save_supply_vouchers_only(supply_vouchers: list):
    rows = []
    for v in supply_vouchers:
        rows.append({
            "id": v["id"],
            "date": str(v.get("date") or today_iso())[:10],
            "product_id": v.get("productId", ""),
            "qty": to_int(v.get("qty"), 0),
            "unit_price": to_int(v.get("unitPrice"), 0),
            "total": to_int(v.get("total"), 0),
            "notes": v.get("notes", ""),
        })
    save_table_to_sheets("supply_vouchers", pd.DataFrame(rows, columns=SHEETS_SCHEMA["supply_vouchers"]))


def save_couriers_only(couriers: list):
    rows = []
    for c in couriers:
        rows.append({
            "id": c["id"],
            "name": c["name"],
            "phone": c.get("phone", ""),
            "active": c.get("active", "yes"),
            "rate_type": c.get("rateType", "fixed"),
            "rate_val": to_int(c.get("rateVal"), 25),
            "default_client_fee": to_int(c.get("defaultClientFee"), 45),
        })
    save_table_to_sheets("couriers", pd.DataFrame(rows, columns=SHEETS_SCHEMA["couriers"]))


def save_customers_only(customers: list):
    rows = []
    for cu in customers:
        rows.append({
            "id": cu["id"],
            "name": cu["name"],
            "phone": cu.get("phone", ""),
            "area": cu.get("area", ""),
            "address": cu.get("address", ""),
        })
    save_table_to_sheets("customers", pd.DataFrame(rows, columns=SHEETS_SCHEMA["customers"]))


def save_invoices_only(invoices: list, couriers: list):
    cmap = {c["id"]: c["name"] for c in couriers}
    rows = []
    for inv in invoices:
        inv_code = str(inv.get("id") or "")
        digits = "".join(ch for ch in inv_code if ch.isdigit())
        inv_no = digits if digits else inv_code
        sheet_items = [
            {
                "line_id": it.get("line_id") or uid("LINE"),
                "item_id": it.get("productId", ""),
                "productId": it.get("productId", ""),
                "name": it.get("name", ""),
                "unit": it.get("unit", ""),
                "qty": to_int(it.get("qty"), 0),
                "price": to_int(it.get("sellPrice"), 0),
                "sellPrice": to_int(it.get("sellPrice"), 0),
                "cost": to_int(it.get("sellPrice"), 0),
            }
            for it in inv.get("items", [])
        ]
        cid = inv.get("courierId", "")
        rows.append({
            "id": inv.get("_sheetId") or inv_code,
            "invoice_no": inv_no,
            "customer_id": inv.get("customerId", ""),
            "customer_name": inv.get("customerName", ""),
            "customer_phone": inv.get("customerPhone", ""),
            "courier_id": cid,
            "courier_name": cmap.get(cid, ""),
            "created_date": str(inv.get("date") or today_iso())[:10],
            "delivery_date": str(inv.get("deliveryDate") or inv.get("date") or today_iso())[:10],
            "status": normalize_order_status(inv.get("orderStatus")),
            "payment_type": normalize_payment_type(inv.get("paymentType")),
            "discount": to_int(inv.get("discount"), 0),
            "customer_delivery": to_int(inv.get("deliveryFee"), 0),
            "courier_fee": to_int(inv.get("courierWage"), 0),
            "items_json": json.dumps(sheet_items, ensure_ascii=False),
            "notes": inv.get("notes", ""),
        })
    save_table_to_sheets("invoices", pd.DataFrame(rows, columns=SHEETS_SCHEMA["invoices"]))


def save_settlements_only(partner_settlements: list, settlements: list, couriers: list, partner_name: str):
    cmap = {c["id"]: c["name"] for c in couriers}
    rows = []
    for p in partner_settlements:
        rows.append({
            "id": p["id"],
            "type": "partner",
            "party_id": "PARTNER",
            "party_name": partner_name or "الشريك المورد",
            "amount": to_int(p.get("amount"), 0),
            "date": str(p.get("date") or today_iso())[:10],
            "method": p.get("method", "نقدي (كاش)"),
            "status": p.get("status", "completed"),
            "notes": p.get("notes", ""),
        })
    for s in settlements:
        cid = s.get("courierId", "")
        rows.append({
            "id": s["id"],
            "type": "courier",
            "party_id": cid,
            "party_name": cmap.get(cid, "مندوب"),
            "amount": to_int(s.get("amount"), 0),
            "date": str(s.get("date") or today_iso())[:10],
            "method": s.get("method", "نقدي (كاش)"),
            "status": s.get("status", "completed"),
            "notes": s.get("notes", ""),
        })
    save_table_to_sheets("settlements", pd.DataFrame(rows, columns=SHEETS_SCHEMA["settlements"]))


def save_users_only(users: list):
    rows = []
    for u in users:
        rows.append({
            "username": u["username"],
            "password": u["password"],
            "name": u["name"],
            "role": u["role"],
            "courier_id": u.get("courier_id", ""),
            "dashboard_kpis": u.get("dashboard_kpis", ""),
        })
    save_table_to_sheets("users", pd.DataFrame(rows, columns=SHEETS_SCHEMA["users"]))


def save_full_app_data(data: dict):
    save_settings_only(data["settings"])
    save_supply_vouchers_only(data["supplyVouchers"])
    save_products_only(data["products"], data["supplyVouchers"])
    save_couriers_only(data["couriers"])
    save_customers_only(data["customers"])
    save_invoices_only(data["invoices"], data["couriers"])
    save_settlements_only(
        data["partnerSettlements"],
        data["settlements"],
        data["couriers"],
        data["settings"].get("partnerName", "الشريك المورد"),
    )


def load_app_data() -> dict:
    raw = cached_load_raw_sheets()
    return sheets_to_app_data(raw)


# =========================================================
# 4. دوال الحسابات والمنطق التجاري (مطابقة للـ HTML)
# =========================================================
def next_invoice_code(invoices: list) -> str:
    max_seq = 1000
    for inv in invoices:
        txt = str(inv.get("id") or "")
        digits = "".join(ch for ch in txt if ch.isdigit())
        if digits:
            max_seq = max(max_seq, int(digits))
    return f"INV-{max_seq + 1}"


def get_product_stock_info(data: dict, product_id: str, exclude_invoice_id: str = None) -> dict:
    prod_obj = next((p for p in data.get("products", []) if p["id"] == product_id), None)
    prod_name = prod_obj["name"] if prod_obj else ""

    total_in = sum(
        to_int(v.get("qty"), 0)
        for v in data.get("supplyVouchers", [])
        if v.get("productId") == product_id
    )
    total_out = 0
    for inv in data.get("invoices", []):
        if exclude_invoice_id and inv.get("id") == exclude_invoice_id:
            continue
        for item in inv.get("items", []):
            if item.get("productId") == product_id or (prod_name and item.get("name") == prod_name):
                total_out += to_int(item.get("qty"), 0)
    return {
        "totalIn": total_in,
        "totalOut": total_out,
        "remaining": total_in - total_out,
    }


def get_courier_stats(data: dict, courier_id: str, date_from: str = "", date_to: str = "") -> dict:
    courier_invoices = []
    for inv in data.get("invoices", []):
        if inv.get("courierId") != courier_id:
            continue
        d_date = inv.get("deliveryDate") or inv.get("date") or ""
        if date_from and d_date < date_from:
            continue
        if date_to and d_date > date_to:
            continue
        courier_invoices.append(inv)

    delivered = [i for i in courier_invoices if normalize_order_status(i.get("orderStatus")) == "delivered"]
    preparing = [i for i in courier_invoices if normalize_order_status(i.get("orderStatus")) == "under_prep"]

    order_count = len(delivered)
    preparing_count = len(preparing)
    cash_collected = sum(to_int(i.get("grandTotal"), 0) for i in delivered if i.get("paymentType") == "cash")
    preparing_total_value = sum(to_int(i.get("grandTotal"), 0) for i in preparing)
    wage_earned = sum(
        to_int(i.get("courierWage") if i.get("courierWage") is not None else i.get("deliveryFee"), 0)
        for i in delivered
    )
    period_net_remit = cash_collected - wage_earned

    all_delivered = [
        i for i in data.get("invoices", [])
        if i.get("courierId") == courier_id and normalize_order_status(i.get("orderStatus")) == "delivered"
    ]
    all_cash = sum(to_int(i.get("grandTotal"), 0) for i in all_delivered if i.get("paymentType") == "cash")
    all_wages = sum(
        to_int(i.get("courierWage") if i.get("courierWage") is not None else i.get("deliveryFee"), 0)
        for i in all_delivered
    )
    remitted = sum(
        to_int(s.get("amount"), 0)
        for s in data.get("settlements", [])
        if s.get("courierId") == courier_id and (s.get("status") or "completed") == "completed"
    )
    remaining_to_remit = all_cash - all_wages - remitted

    return {
        "orderCount": order_count,
        "preparingCount": preparing_count,
        "preparingTotalValue": preparing_total_value,
        "cashCollected": cash_collected,
        "wageEarned": wage_earned,
        "periodNetRemit": period_net_remit,
        "remitted": remitted,
        "remainingToRemit": remaining_to_remit,
    }


def get_financial_summary(data: dict) -> dict:
    gross_goods_sales = 0
    total_discounts = 0
    net_goods_sales = 0
    credit_sales = 0
    total_delivery_rev = 0
    total_courier_wages = 0
    total_owner_delivery_profit = 0

    for inv in data.get("invoices", []):
        g_sub = to_int(inv.get("goodsSubtotal"), 0)
        disc = to_int(inv.get("discount"), 0)
        net_g = to_int(inv.get("netGoodsTotal") if inv.get("netGoodsTotal") is not None else (g_sub - disc), 0)
        d_fee = to_int(inv.get("deliveryFee"), 0)
        c_wage = to_int(inv.get("courierWage") if inv.get("courierWage") is not None else d_fee, 0)
        d_prof = to_int(inv.get("deliveryProfit") if inv.get("deliveryProfit") is not None else (d_fee - c_wage), 0)
        is_delivered = normalize_order_status(inv.get("orderStatus")) == "delivered"

        gross_goods_sales += g_sub
        total_discounts += disc
        net_goods_sales += net_g
        if inv.get("paymentType") == "credit":
            credit_sales += to_int(inv.get("grandTotal"), 0)
        if is_delivered:
            total_delivery_rev += d_fee
            total_courier_wages += c_wage
            total_owner_delivery_profit += d_prof

    inv_sell_value = 0
    for p in data.get("products", []):
        rem = get_product_stock_info(data, p["id"])["remaining"]
        if rem > 0:
            inv_sell_value += rem * to_int(p.get("sellPrice"), 0)

    total_supplied_value = sum(to_int(v.get("total"), 0) for v in data.get("supplyVouchers", []))
    partner_total_earned = net_goods_sales
    total_partner_paid = sum(
        to_int(p.get("amount"), 0)
        for p in data.get("partnerSettlements", [])
        if (p.get("status") or "completed") == "completed"
    )
    partner_remaining_due = partner_total_earned - total_partner_paid

    total_courier_custody_remaining = sum(
        get_courier_stats(data, c["id"])["remainingToRemit"]
        for c in data.get("couriers", [])
    )

    return {
        "grossGoodsSales": gross_goods_sales,
        "totalDiscounts": total_discounts,
        "netGoodsSales": net_goods_sales,
        "creditSales": credit_sales,
        "totalDeliveryRev": total_delivery_rev,
        "totalCourierWages": total_courier_wages,
        "totalOwnerDeliveryProfit": total_owner_delivery_profit,
        "invSellValue": inv_sell_value,
        "totalSuppliedValue": total_supplied_value,
        "partnerTotalEarned": partner_total_earned,
        "totalPartnerPaid": total_partner_paid,
        "partnerRemainingDue": partner_remaining_due,
        "totalCourierCustodyRemaining": total_courier_custody_remaining,
    }


def build_demo_data(base_settings: dict = None) -> dict:
    today = today_iso()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    two_days_ago = (date.today() - timedelta(days=2)).isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    cfg = {
        "projectName": "البركة للمخللات",
        "projectPhone": "01098765432",
        "projectAddress": "القاهرة - مدينة نصر - مخزن التوزيع",
        "partnerName": "الحاج سيد (شريك البضاعة)",
    }
    if base_settings:
        cfg.update({k: v for k, v in base_settings.items() if v})

    return {
        "settings": cfg,
        "products": [
            {"id": "p1", "name": "مخلل مشكل", "unit": "جردل 10 كيلو", "sellPrice": 185, "minStock": 10},
            {"id": "p2", "name": "زيتون كلاماتا", "unit": "جردل 5 كيلو", "sellPrice": 350, "minStock": 5},
            {"id": "p3", "name": "خيار مخلل", "unit": "جردل 10 كيلو", "sellPrice": 210, "minStock": 8},
            {"id": "p4", "name": "ليمون معصفر", "unit": "جردل 5 كيلو", "sellPrice": 240, "minStock": 5},
            {"id": "p5", "name": "هالبينو مخلل", "unit": "برطمان", "sellPrice": 60, "minStock": 12},
            {"id": "p6", "name": "جزر مخلل", "unit": "جردل 10 كيلو", "sellPrice": 150, "minStock": 6},
        ],
        "supplyVouchers": [
            {"id": "SUP-101", "date": two_days_ago, "productId": "p1", "qty": 25, "unitPrice": 185, "total": 4625, "notes": "توريد أولي مخلل مشكل"},
            {"id": "SUP-102", "date": two_days_ago, "productId": "p2", "qty": 18, "unitPrice": 350, "total": 6300, "notes": "توريد زيتون كلاماتا"},
            {"id": "SUP-103", "date": two_days_ago, "productId": "p3", "qty": 24, "unitPrice": 210, "total": 5040, "notes": "توريد خيار مخلل"},
            {"id": "SUP-104", "date": yesterday, "productId": "p4", "qty": 15, "unitPrice": 240, "total": 3600, "notes": "توريد ليمون معصفر"},
            {"id": "SUP-105", "date": yesterday, "productId": "p5", "qty": 12, "unitPrice": 60, "total": 720, "notes": "توريد هالبينو مخلل"},
            {"id": "SUP-106", "date": yesterday, "productId": "p6", "qty": 16, "unitPrice": 150, "total": 2400, "notes": "توريد جزر مخلل"},
        ],
        "couriers": [
            {"id": "c1", "name": "كابتن أحمد حسن", "phone": "01011223344", "active": "yes", "rateType": "fixed", "rateVal": 25, "defaultClientFee": 45},
            {"id": "c2", "name": "كابتن كريم عادل", "phone": "01122334455", "active": "yes", "rateType": "fixed", "rateVal": 30, "defaultClientFee": 50},
            {"id": "c3", "name": "كابتن مصطفى طارق", "phone": "01233445566", "active": "yes", "rateType": "manual", "rateVal": 0, "defaultClientFee": 40},
        ],
        "customers": [
            {"id": "cust1", "name": "مطعم أبو شقرة للمشويات", "phone": "01055566677", "area": "مصر الجديدة", "address": "شارع الميرغني"},
            {"id": "cust2", "name": "سوبر ماركت أولاد رجب", "phone": "01144433322", "area": "مدينة نصر", "address": "الحي العاشر"},
            {"id": "cust3", "name": "مطعم البرنس الشعبي", "phone": "01299988877", "area": "إمبابة", "address": "شارع طلعت حرب"},
        ],
        "invoices": [
            {
                "id": "INV-1001",
                "_sheetId": "INV-1001",
                "date": yesterday,
                "deliveryDate": yesterday,
                "orderStatus": "delivered",
                "customerId": "cust1",
                "customerName": "مطعم أبو شقرة للمشويات",
                "customerPhone": "01055566677",
                "courierId": "c1",
                "paymentType": "cash",
                "items": _prepare_cart_items([
                    {"productId": "p2", "name": "زيتون كلاماتا", "unit": "جردل 5 كيلو", "qty": 6, "sellPrice": 350},
                    {"productId": "p3", "name": "خيار مخلل", "unit": "جردل 10 كيلو", "qty": 8, "sellPrice": 210},
                ]),
                "goodsSubtotal": 3780,
                "discount": 80,
                "netGoodsTotal": 3700,
                "deliveryFee": 45,
                "courierWage": 25,
                "deliveryProfit": 20,
                "grandTotal": 3745,
                "notes": "خصم عميل 80 ج.م",
            },
            {
                "id": "INV-1002",
                "_sheetId": "INV-1002",
                "date": today,
                "deliveryDate": today,
                "orderStatus": "delivered",
                "customerId": "cust2",
                "customerName": "سوبر ماركت أولاد رجب",
                "customerPhone": "01144433322",
                "courierId": "c2",
                "paymentType": "cash",
                "items": _prepare_cart_items([
                    {"productId": "p1", "name": "مخلل مشكل", "unit": "جردل 10 كيلو", "qty": 10, "sellPrice": 185},
                    {"productId": "p4", "name": "ليمون معصفر", "unit": "جردل 5 كيلو", "qty": 11, "sellPrice": 240},
                ]),
                "goodsSubtotal": 4490,
                "discount": 0,
                "netGoodsTotal": 4490,
                "deliveryFee": 50,
                "courierWage": 30,
                "deliveryProfit": 20,
                "grandTotal": 4540,
                "notes": "",
            },
            {
                "id": "INV-1003",
                "_sheetId": "INV-1003",
                "date": today,
                "deliveryDate": tomorrow,
                "orderStatus": "under_prep",
                "customerId": "cust3",
                "customerName": "مطعم البرنس الشعبي",
                "customerPhone": "01299988877",
                "courierId": "c1",
                "paymentType": "cash",
                "items": _prepare_cart_items([
                    {"productId": "p6", "name": "جزر مخلل", "unit": "جردل 10 كيلو", "qty": 11, "sellPrice": 150},
                ]),
                "goodsSubtotal": 1650,
                "discount": 50,
                "netGoodsTotal": 1600,
                "deliveryFee": 45,
                "courierWage": 25,
                "deliveryProfit": 20,
                "grandTotal": 1645,
                "notes": "تجهيز وتسليم غداً صباحاً",
            },
        ],
        "partnerSettlements": [
            {"id": "PS-101", "date": today, "amount": 3000, "method": "انستاباي / تحويل بنكي", "status": "completed", "notes": "توريد دفعة من قيمة البضاعة المباعة"},
        ],
        "settlements": [
            {"id": "CS-101", "courierId": "c1", "date": today, "amount": 2000, "method": "نقدي (كاش)", "status": "completed", "notes": "توريد جزء من عهدة التحصيل"},
        ],
    }


def normalize_imported_data(parsed: dict, base_settings: dict = None) -> dict:
    default_cfg = {
        "projectName": "البركة للمخللات",
        "projectPhone": "01098765432",
        "projectAddress": "القاهرة - مدينة نصر - مخزن التوزيع",
        "partnerName": "الحاج سيد (شريك البضاعة)",
    }
    if base_settings:
        default_cfg.update(base_settings)

    src = parsed
    for k in LEGACY_KEYS:
        if k in parsed and isinstance(parsed[k], dict) and ("products" in parsed[k] or "items" in parsed[k]):
            src = parsed[k]
            break

    settings = {**default_cfg, **(src.get("settings") or {})}
    products = []
    raw_prods = src.get("products") if isinstance(src.get("products"), list) else (src.get("items") or [])
    for p in raw_prods:
        if isinstance(p, dict) and p.get("name"):
            sp = to_int(p.get("sellPrice") if p.get("sellPrice") is not None else p.get("price"), 0)
            if sp <= 0:
                sp = to_int(p.get("costPrice") if p.get("costPrice") is not None else p.get("cost"), 0)
            products.append({
                "id": str(p.get("id") or uid("PRD")),
                "name": str(p.get("name")).strip(),
                "unit": str(p.get("unit") or "جردل 10 كيلو").strip(),
                "sellPrice": max(0, sp),
                "minStock": max(0, to_int(p.get("minStock") if p.get("minStock") is not None else p.get("min_stock"), 5)),
                "_stock": max(0, to_int(p.get("stock"), 0)),
            })

    supply_vouchers = []
    for v in src.get("supplyVouchers") or []:
        if isinstance(v, dict):
            q = to_int(v.get("qty"), 0)
            up = to_int(v.get("unitPrice") if v.get("unitPrice") is not None else v.get("costPrice"), 0)
            tot = to_int(v.get("total"), q * up)
            supply_vouchers.append({
                "id": str(v.get("id") or uid("SUP")),
                "date": str(v.get("date") or today_iso())[:10],
                "productId": str(v.get("productId") or v.get("product_id") or ""),
                "qty": q,
                "unitPrice": up,
                "total": tot,
                "notes": str(v.get("notes") or ""),
            })

    if products and not supply_vouchers:
        for p in products:
            if p.get("_stock", 0) > 0:
                supply_vouchers.append({
                    "id": uid("SUP"),
                    "date": today_iso(),
                    "productId": p["id"],
                    "qty": p["_stock"],
                    "unitPrice": p["sellPrice"],
                    "total": p["_stock"] * p["sellPrice"],
                    "notes": "رصيد مستورد من النسخة الاحتياطية",
                })

    couriers = []
    for c in src.get("couriers") or []:
        if isinstance(c, dict) and c.get("name"):
            couriers.append({
                "id": str(c.get("id") or uid("COUR")),
                "name": str(c.get("name")).strip(),
                "phone": str(c.get("phone") or ""),
                "active": str(c.get("active") or "yes"),
                "rateType": str(c.get("rateType") or c.get("rate_type") or "fixed"),
                "rateVal": max(0, to_int(c.get("rateVal") if c.get("rateVal") is not None else c.get("rate_val"), 25)),
                "defaultClientFee": max(0, to_int(c.get("defaultClientFee") if c.get("defaultClientFee") is not None else c.get("default_client_fee"), 45)),
            })

    customers = []
    for cu in src.get("customers") or []:
        if isinstance(cu, dict) and cu.get("name"):
            customers.append({
                "id": str(cu.get("id") or uid("CUST")),
                "name": str(cu.get("name")).strip(),
                "phone": str(cu.get("phone") or ""),
                "area": str(cu.get("area") or ""),
                "address": str(cu.get("address") or ""),
            })

    invoices = []
    for inv in src.get("invoices") or []:
        if not isinstance(inv, dict):
            continue
        inv_date = str(inv.get("date") or inv.get("createdDate") or today_iso())[:10]
        deliv_date = str(inv.get("deliveryDate") or inv.get("delivery_date") or inv_date)[:10]
        raw_items = inv.get("items") or []
        norm_items = []
        for it in raw_items:
            if isinstance(it, dict):
                norm_items.append({
                    "line_id": str(it.get("line_id") or uid("LINE")),
                    "productId": str(it.get("productId") or it.get("item_id") or ""),
                    "name": str(it.get("name") or "صنف"),
                    "unit": str(it.get("unit") or "وحدة"),
                    "qty": to_int(it.get("qty"), 0),
                    "sellPrice": to_int(it.get("sellPrice") if it.get("sellPrice") is not None else it.get("price"), 0),
                })

        g_sub = to_int(inv.get("goodsSubtotal"), sum(x["qty"] * x["sellPrice"] for x in norm_items))
        disc = min(g_sub, max(0, to_int(inv.get("discount"), 0)))
        net_g = to_int(inv.get("netGoodsTotal"), max(0, g_sub - disc))
        d_fee = max(0, to_int(inv.get("deliveryFee") if inv.get("deliveryFee") is not None else inv.get("customer_delivery"), 0))
        c_wage = max(0, to_int(inv.get("courierWage") if inv.get("courierWage") is not None else inv.get("courier_fee"), d_fee))
        d_prof = to_int(inv.get("deliveryProfit"), d_fee - c_wage)
        g_tot = to_int(inv.get("grandTotal"), net_g + d_fee)

        inv_code = str(inv.get("id") or inv.get("invoiceNo") or uid("INV")).strip().lstrip("-")
        if inv_code.isdigit():
            inv_code = f"INV-{inv_code}"

        invoices.append({
            "id": inv_code,
            "_sheetId": inv_code,
            "date": inv_date,
            "deliveryDate": deliv_date,
            "orderStatus": normalize_order_status(inv.get("orderStatus") or inv.get("status")),
            "customerId": str(inv.get("customerId") or inv.get("customer_id") or ""),
            "customerName": str(inv.get("customerName") or inv.get("customer_name") or "عميل"),
            "customerPhone": str(inv.get("customerPhone") or inv.get("customer_phone") or ""),
            "courierId": str(inv.get("courierId") or inv.get("courier_id") or ""),
            "paymentType": "credit" if str(inv.get("paymentType") or inv.get("payment_type")) == "credit" else "cash",
            "items": norm_items,
            "goodsSubtotal": g_sub,
            "discount": disc,
            "netGoodsTotal": net_g,
            "deliveryFee": d_fee,
            "courierWage": c_wage,
            "deliveryProfit": d_prof,
            "grandTotal": g_tot,
            "notes": str(inv.get("notes") or ""),
        })

    raw_ps = src.get("partnerSettlements") if isinstance(src.get("partnerSettlements"), list) else (src.get("partnerPayments") or [])
    partner_settlements = []
    for p in raw_ps:
        if isinstance(p, dict):
            partner_settlements.append({
                "id": str(p.get("id") or uid("PS")),
                "date": str(p.get("date") or today_iso())[:10],
                "amount": max(0, to_int(p.get("amount"), 0)),
                "method": str(p.get("method") or "نقدي (كاش)"),
                "status": "pending" if p.get("status") == "pending" else "completed",
                "notes": str(p.get("notes") or ""),
            })

    raw_cs = src.get("settlements") if isinstance(src.get("settlements"), list) else (src.get("courierSettlements") or [])
    settlements = []
    for s in raw_cs:
        if isinstance(s, dict):
            if str(s.get("type") or "") == "partner":
                partner_settlements.append({
                    "id": str(s.get("id") or uid("PS")),
                    "date": str(s.get("date") or today_iso())[:10],
                    "amount": max(0, to_int(s.get("amount"), 0)),
                    "method": str(s.get("method") or "نقدي (كاش)"),
                    "status": "pending" if s.get("status") == "pending" else "completed",
                    "notes": str(s.get("notes") or ""),
                })
            else:
                settlements.append({
                    "id": str(s.get("id") or uid("CS")),
                    "courierId": str(s.get("courierId") or s.get("partyId") or ""),
                    "date": str(s.get("date") or today_iso())[:10],
                    "amount": max(0, to_int(s.get("amount"), 0)),
                    "method": str(s.get("method") or "نقدي (كاش)"),
                    "status": "pending" if s.get("status") == "pending" else "completed",
                    "notes": str(s.get("notes") or ""),
                })

    return {
        "settings": settings,
        "products": products,
        "supplyVouchers": supply_vouchers,
        "couriers": couriers,
        "customers": customers,
        "invoices": invoices,
        "partnerSettlements": partner_settlements,
        "settlements": settlements,
    }


def build_export_payload(data: dict) -> dict:
    return {
        "settings": data["settings"],
        "products": [{k: v for k, v in p.items() if not k.startswith("_")} for p in data["products"]],
        "supplyVouchers": data["supplyVouchers"],
        "couriers": data["couriers"],
        "customers": data["customers"],
        "invoices": [
            {
                k: (
                    [{ik: iv for ik, iv in line.items() if ik != "line_id"} for line in v]
                    if k == "items" and isinstance(v, list)
                    else v
                )
                for k, v in inv.items()
                if not k.startswith("_")
            }
            for inv in data["invoices"]
        ],
        "partnerSettlements": data["partnerSettlements"],
        "settlements": data["settlements"],
        "courierSettlements": data["settlements"],
        "partnerPayments": data["partnerSettlements"],
    }


# =========================================================
# 5. قوالب الطباعة (مطابقة 100% لقوالب HTML)
# =========================================================
def render_invoice_html(data: dict, inv: dict) -> str:
    cfg = data["settings"]
    cust = next((c for c in data["customers"] if c["id"] == inv.get("customerId")), None)
    cour = next((c for c in data["couriers"] if c["id"] == inv.get("courierId")), None)

    cust_name = inv.get("customerName") or (cust["name"] if cust else "عميل")
    cust_phone = inv.get("customerPhone") or (cust["phone"] if cust else "-")
    cust_address = (
        f"{cust.get('area', '')} - {cust.get('address', '')}".strip(" -")
        if cust else "-"
    ) or "-"

    g_sub = to_int(inv.get("goodsSubtotal"), sum(to_int(x.get("qty")) * to_int(x.get("sellPrice")) for x in inv.get("items", [])))
    disc = to_int(inv.get("discount"), 0)
    pay_label = "نقدي (كاش)" if inv.get("paymentType") == "cash" else "آجل (ذمم)"
    status_label = "تحت التحضير" if normalize_order_status(inv.get("orderStatus")) == "under_prep" else "تم التسليم"

    rows_html = ""
    for idx, item in enumerate(inv.get("items", []), start=1):
        q = to_int(item.get("qty"), 0)
        sp = to_int(item.get("sellPrice"), 0)
        rows_html += (
            "<tr>"
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;">{idx}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;font-weight:700;">{esc(item.get("name", ""))}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;">{esc(item.get("unit", ""))}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;font-weight:700;">{q:,}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;">{fmt_money(sp)}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:left;font-weight:700;">{fmt_money(q * sp)}</td>'
            "</tr>"
        )

    disc_html = (
        '<div style="display:flex;justify-content:space-between;color:#be123c;margin-bottom:6px;">'
        f"<span>خصم خاص للعميل:</span><strong>-{fmt_money(disc)}</strong></div>"
        if disc > 0 else ""
    )
    notes_html = f"<div>ملاحظات: <strong>{esc(inv.get('notes'))}</strong></div>" if inv.get("notes") else ""

    return "".join([
        '<div class="printable-sheet" dir="rtl">',
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:3px solid #3a512f;padding-bottom:12px;margin-bottom:16px;">',
        "<div>",
        f'<h2 style="margin:0;color:#293722;font-size:22px;font-weight:800;">{esc(cfg.get("projectName", "البركة للمخللات"))}</h2>',
        f'<div style="font-size:12px;color:#4b5563;margin-top:4px;">{esc(cfg.get("projectAddress", ""))}</div>',
        f'<div style="font-size:12px;color:#4b5563;">هاتف: {esc(cfg.get("projectPhone", ""))}</div>',
        "</div>",
        '<div style="text-align:left;font-size:12px;color:#1f2937;">',
        '<span style="background:#e5ece0;color:#293722;padding:4px 10px;border-radius:8px;font-weight:800;display:inline-block;margin-bottom:6px;">فاتورة مبيعات</span>',
        f"<div>رقم الفاتورة: <strong>{esc(inv.get('id'))}</strong></div>",
        f"<div>تاريخ الفاتورة: <strong>{fmt_date_ddmmyyyy(inv.get('date'))}</strong></div>",
        f"<div>تاريخ التسليم: <strong>{fmt_date_ddmmyyyy(inv.get('deliveryDate') or inv.get('date'))}</strong></div>",
        f"<div>الدفع: <strong>{pay_label}</strong></div>",
        "</div>",
        "</div>",
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px;margin-bottom:16px;font-size:12px;">',
        "<div>",
        '<div style="color:#64748b;margin-bottom:3px;">بيانات العميل:</div>',
        f'<div style="font-weight:800;font-size:14px;color:#111827;">{esc(cust_name)}</div>',
        f'<div style="color:#4b5563;">الهاتف: {esc(cust_phone)}</div>',
        f'<div style="color:#4b5563;">العنوان: {esc(cust_address)}</div>',
        "</div>",
        '<div style="border-right:1px solid #e2e8f0;padding-right:12px;">',
        '<div style="color:#64748b;margin-bottom:3px;">بيانات التوصيل:</div>',
        f'<div style="font-weight:800;font-size:14px;color:#111827;">مندوب التوصيل: {esc(cour["name"] if cour else "-")}</div>',
        f'<div style="color:#4b5563;">حالة الأوردر: <strong>{status_label}</strong></div>',
        notes_html,
        "</div>",
        "</div>",
        '<table style="width:100%;border-collapse:collapse;font-size:12px;margin-bottom:16px;">',
        "<thead>",
        '<tr style="background:#3a512f;color:#ffffff;">',
        '<th style="padding:8px;border:1px solid #3a512f;text-align:center;">#</th>',
        '<th style="padding:8px;border:1px solid #3a512f;">الصنف</th>',
        '<th style="padding:8px;border:1px solid #3a512f;text-align:center;">العبوة / الوحدة</th>',
        '<th style="padding:8px;border:1px solid #3a512f;text-align:center;">الكمية</th>',
        '<th style="padding:8px;border:1px solid #3a512f;text-align:center;">سعر الوحدة</th>',
        '<th style="padding:8px;border:1px solid #3a512f;text-align:left;">الإجمالي</th>',
        "</tr>",
        "</thead>",
        f"<tbody>{rows_html}</tbody>",
        "</table>",
        '<div style="display:flex;justify-content:flex-end;">',
        '<div style="width:310px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:12px;font-size:12px;">',
        '<div style="display:flex;justify-content:space-between;margin-bottom:6px;">',
        f"<span>إجمالي البضاعة قبل الخصم:</span><strong>{fmt_money(g_sub)}</strong>",
        "</div>",
        disc_html,
        '<div style="display:flex;justify-content:space-between;border-bottom:1px solid #cbd5e1;padding-bottom:8px;margin-bottom:8px;">',
        f"<span>رسوم التوصيل:</span><strong>{fmt_money(inv.get('deliveryFee', 0))}</strong>",
        "</div>",
        '<div style="display:flex;justify-content:space-between;font-size:15px;font-weight:800;color:#293722;">',
        f"<span>الإجمالي النهائي المطلوب:</span><span>{fmt_money(inv.get('grandTotal', 0))}</span>",
        "</div>",
        "</div>",
        "</div>",
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:32px;padding-top:20px;margin-top:16px;border-top:1px dashed #cbd5e1;text-align:center;font-size:12px;color:#6b7280;">',
        '<div><p style="margin-bottom:24px;">توقيع المستلم (العميل)</p><div style="border-bottom:1px solid #9ca3af;width:130px;margin:0 auto;"></div></div>',
        '<div><p style="margin-bottom:24px;">توقيع مندوب التوصيل</p><div style="border-bottom:1px solid #9ca3af;width:130px;margin:0 auto;"></div></div>',
        "</div>",
        "</div>",
    ])


def render_low_stock_report_html(data: dict) -> str:
    cfg = data["settings"]
    shortage = sorted(
        [
            {**p, **get_product_stock_info(data, p["id"])}
            for p in data["products"]
            if get_product_stock_info(data, p["id"])["remaining"] <= to_int(p.get("minStock"), 5)
        ],
        key=lambda x: x["remaining"],
    )
    if not shortage:
        return ""
    rows_s = ""
    for i, x in enumerate(shortage, start=1):
        is_out = x["remaining"] <= 0
        min_s = to_int(x.get("minStock"), 5)
        suggested = max(min_s * 2 - x["remaining"], 5)
        rem_col = "#b91c1c" if is_out else "#92400e"
        rows_s += (
            "<tr>"
            f"<td style='padding:8px;border:1px solid #cbd5e1;text-align:center;'>{i}</td>"
            f"<td style='padding:8px;border:1px solid #cbd5e1;font-weight:700;'>{esc(x['name'])}</td>"
            f"<td style='padding:8px;border:1px solid #cbd5e1;text-align:center;'>{esc(x['unit'])}</td>"
            f"<td style='padding:8px;border:1px solid #cbd5e1;text-align:center;font-weight:700;'>{x['totalOut']}</td>"
            f"<td style='padding:8px;border:1px solid #cbd5e1;text-align:center;font-weight:800;color:{rem_col};'>{x['remaining']}</td>"
            f"<td style='padding:8px;border:1px solid #cbd5e1;text-align:center;font-weight:700;'>{'منتهي (0)' if is_out else 'ناقص'}</td>"
            f"<td style='padding:8px;border:1px solid #cbd5e1;text-align:center;font-weight:800;color:#293722;'>{suggested}</td>"
            "</tr>"
        )
    return "".join([
        '<div class="printable-sheet" dir="rtl">',
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #b91c1c;padding-bottom:12px;margin-bottom:16px;">',
        "<div>",
        f'<h2 style="margin:0;color:#111827;font-size:22px;font-weight:800;">{esc(cfg.get("projectName"))}</h2>',
        '<div style="font-size:13px;font-weight:700;color:#b91c1c;margin-top:4px;">كشف طلب بضاعة عاجل (النواقص والأصناف المنتهية)</div>',
        f'<div style="font-size:12px;color:#4b5563;margin-top:3px;">موجه إلى: <strong>{esc(cfg.get("partnerName"))}</strong></div>',
        "</div>",
        '<div style="text-align:left;font-size:12px;color:#374151;">',
        f"<div>تاريخ الكشف: <strong>{fmt_date_ddmmyyyy(today_iso())}</strong></div>",
        f"<div>عدد الأصناف المطلوبة: <strong>{len(shortage)} أصناف</strong></div>",
        f"<div>هاتف الإدارة: <strong>{esc(cfg.get('projectPhone'))}</strong></div>",
        "</div>",
        "</div>",
        '<table style="width:100%;border-collapse:collapse;font-size:12px;margin-bottom:14px;">',
        "<thead>",
        '<tr style="background:#1f2937;color:#ffffff;">',
        '<th style="padding:8px;border:1px solid #1f2937;text-align:center;">#</th>',
        '<th style="padding:8px;border:1px solid #1f2937;">اسم الصنف</th>',
        '<th style="padding:8px;border:1px solid #1f2937;text-align:center;">العبوة / الوحدة</th>',
        '<th style="padding:8px;border:1px solid #1f2937;text-align:center;">إجمالي المباع</th>',
        '<th style="padding:8px;border:1px solid #1f2937;text-align:center;">الرصيد المتبقي</th>',
        '<th style="padding:8px;border:1px solid #1f2937;text-align:center;">الحالة</th>',
        '<th style="padding:8px;border:1px solid #1f2937;text-align:center;">الكمية المقترح توريدها</th>',
        "</tr>",
        "</thead>",
        f"<tbody>{rows_s}</tbody>",
        "</table>",
        '<div style="background:#f8fafc;padding:10px 12px;border-radius:10px;border:1px solid #e2e8f0;font-size:12px;color:#374151;">',
        "<strong>ملاحظة:</strong> تم إعداد هذا الكشف آلياً بناءً على رصيد المخزون الحالي وحد التنبيه لتوفير الأصناف الناقصة والمنتهية.",
        "</div>",
        "</div>",
    ])


def render_courier_settlement_report_html(data: dict, courier_id: str, d_from: str, d_to: str) -> str:
    cfg = data["settings"]
    cour_obj = next((c for c in data["couriers"] if c["id"] == courier_id), None)
    cour_name = cour_obj["name"] if cour_obj else "جميع المناديب"
    date_label = (
        f"من {fmt_date_ddmmyyyy(d_from) if d_from else 'البداية'} إلى {fmt_date_ddmmyyyy(d_to) if d_to else 'الآن'}"
        if (d_from or d_to) else "كافة التواريخ"
    )

    delivered_orders = []
    preparing_orders = []
    for inv in data["invoices"]:
        if courier_id and inv.get("courierId") != courier_id:
            continue
        dd = inv.get("deliveryDate") or inv.get("date") or ""
        if d_from and dd < d_from:
            continue
        if d_to and dd > d_to:
            continue
        if normalize_order_status(inv.get("orderStatus")) == "delivered":
            delivered_orders.append(inv)
        else:
            preparing_orders.append(inv)

    total_cash = 0
    total_wages = 0
    total_net_remit = 0
    rows_html = ""
    c_names = {c["id"]: c["name"] for c in data["couriers"]}

    for idx, inv in enumerate(delivered_orders, start=1):
        g_tot = to_int(inv.get("grandTotal"), 0)
        c_wage = to_int(inv.get("courierWage") if inv.get("courierWage") is not None else inv.get("deliveryFee"), 0)
        net_rem = (g_tot - c_wage) if inv.get("paymentType") == "cash" else 0
        if inv.get("paymentType") == "cash":
            total_cash += g_tot
        total_wages += c_wage
        total_net_remit += net_rem
        rows_html += (
            "<tr>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:center;'>{idx}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;font-weight:700;'>{esc(inv.get('id'))}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;'>{fmt_date_ddmmyyyy(inv.get('deliveryDate') or inv.get('date'))}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;'>{esc(c_names.get(inv.get('courierId'), '-'))}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;font-weight:600;'>{esc(inv.get('customerName') or 'عميل')}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:center;'>{'نقدي' if inv.get('paymentType') == 'cash' else 'آجل'}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:center;font-weight:700;'>{fmt_money(g_tot)}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:center;'>{fmt_money(c_wage)}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:left;font-weight:800;'>{fmt_money(net_rem)}</td>"
            "</tr>"
        )

    if not rows_html:
        rows_html = "<tr><td colspan='9' style='padding:18px;text-align:center;color:#6b7280;'>لا توجد أوردرات مُسلمة في هذه الفترة</td></tr>"

    return "".join([
        '<div class="printable-sheet" dir="rtl">',
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #1e40af;padding-bottom:12px;margin-bottom:16px;">',
        "<div>",
        f'<h2 style="margin:0;color:#111827;font-size:22px;font-weight:800;">{esc(cfg.get("projectName"))}</h2>',
        '<div style="font-size:13px;font-weight:700;color:#1e3a8a;margin-top:4px;">كشف حساب وتصفية عهدة مندوب التوزيع</div>',
        f'<div style="font-size:12px;color:#374151;margin-top:3px;">المندوب: <strong>{esc(cour_name)}</strong> | الفترة: <strong>{esc(date_label)}</strong></div>',
        "</div>",
        '<div style="text-align:left;font-size:12px;color:#4b5563;">',
        f"<div>تاريخ الطباعة: <strong>{fmt_date_ddmmyyyy(today_iso())}</strong></div>",
        f"<div>أوردرات مُسلمة: <strong>{len(delivered_orders)}</strong></div>",
        f"<div>أوردرات تحت التحضير (مُستبعدة): <strong>{len(preparing_orders)}</strong></div>",
        "</div>",
        "</div>",
        '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;text-align:center;font-size:12px;margin-bottom:16px;">',
        f'<div style="padding:10px;border:1px solid #cbd5e1;border-radius:10px;"><div style="color:#6b7280;margin-bottom:4px;">إجمالي النقدية المحصلة من العملاء</div><div style="font-weight:800;font-size:14px;">{fmt_money(total_cash)}</div></div>',
        f'<div style="padding:10px;border:1px solid #cbd5e1;border-radius:10px;"><div style="color:#6b7280;margin-bottom:4px;">إجمالي أجرة المندوب المستحقة</div><div style="font-weight:800;font-size:14px;color:#3730a3;">-{fmt_money(total_wages)}</div></div>',
        f'<div style="padding:10px;border:2px solid #1e3a8a;border-radius:10px;background:#eff6ff;"><div style="color:#172554;font-weight:700;margin-bottom:4px;">صافي المبلغ المطلوب توريده للإدارة</div><div style="font-weight:800;font-size:15px;color:#172554;">{fmt_money(total_net_remit)}</div></div>',
        "</div>",
        '<table style="width:100%;border-collapse:collapse;font-size:12px;margin-bottom:16px;">',
        "<thead>",
        '<tr style="background:#1e3a8a;color:#ffffff;">',
        '<th style="padding:8px;text-align:center;">#</th>',
        '<th style="padding:8px;">الفاتورة</th>',
        '<th style="padding:8px;">تاريخ التسليم</th>',
        '<th style="padding:8px;">المندوب</th>',
        '<th style="padding:8px;">العميل</th>',
        '<th style="padding:8px;text-align:center;">الدفع</th>',
        '<th style="padding:8px;text-align:center;">إجمالي الفاتورة</th>',
        '<th style="padding:8px;text-align:center;">أجرة المندوب</th>',
        '<th style="padding:8px;text-align:left;">صافي التوريد</th>',
        "</tr>",
        "</thead>",
        f"<tbody>{rows_html}</tbody>",
        "</table>",
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:32px;padding-top:20px;margin-top:16px;border-top:1px dashed #9ca3af;text-align:center;font-size:12px;color:#4b5563;">',
        f'<div><p style="margin-bottom:24px;">توقيع مندوب التوزيع ({esc(cour_name)})</p><div style="border-bottom:1px solid #9ca3af;width:140px;margin:0 auto;"></div></div>',
        '<div><p style="margin-bottom:24px;">توقيع أمين الخزينة / الإدارة</p><div style="border-bottom:1px solid #9ca3af;width:140px;margin:0 auto;"></div></div>',
        "</div>",
        "</div>",
    ])


def render_full_report_html(data: dict, d_from: str, d_to: str, rep_net_sales: int, rep_deliv_rev: int, rep_cour_wage: int, rep_profit: int, item_rows: list) -> str:
    cfg = data["settings"]
    period_label = (
        f"الفترة: من {fmt_date_ddmmyyyy(d_from) if d_from else 'البداية'} إلى {fmt_date_ddmmyyyy(d_to) if d_to else 'اليوم'}"
        if (d_from or d_to) else "الفترة: كافة الأوقات"
    )
    rows_html = ""
    for r in item_rows:
        rows_html += (
            "<tr>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;font-weight:700;'>{esc(r['الصنف'])}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;'>{esc(r['الوحدة'])}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:center;'>{r['إجمالي الوارد']}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:center;font-weight:700;color:#1d4ed8;'>{r['المباع (الفترة)']}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;text-align:center;font-weight:700;color:#314228;'>{r['المتبقي الحالي']}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;'>{esc(r['سعر الوحدة'])}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;font-weight:700;color:#92400e;'>{esc(r['قيمة المباع (للشريك)'])}</td>"
            f"<td style='padding:7px;border:1px solid #cbd5e1;font-weight:700;'>{esc(r['قيمة المتبقي بالمخزن'])}</td>"
            "</tr>"
        )
    return "".join([
        '<div class="printable-sheet" dir="rtl">',
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #3a512f;padding-bottom:12px;margin-bottom:16px;">',
        "<div>",
        f'<h2 style="margin:0;color:#293722;font-size:22px;font-weight:800;">{esc(cfg.get("projectName"))}</h2>',
        '<div style="font-size:13px;font-weight:700;color:#374151;margin-top:4px;">التقرير الشامل للمبيعات وحركة المخزون والأرباح</div>',
        f'<div style="font-size:12px;color:#6b7280;margin-top:2px;">{esc(period_label)}</div>',
        "</div>",
        '<div style="text-align:left;font-size:12px;color:#4b5563;">',
        f"<div>تاريخ الطباعة: <strong>{fmt_date_ddmmyyyy(today_iso())}</strong></div>",
        f"<div>الشريك المورد: <strong>{esc(cfg.get('partnerName'))}</strong></div>",
        "</div>",
        "</div>",
        '<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px;text-align:center;font-size:12px;margin-bottom:16px;">',
        f'<div style="padding:10px;border:1px solid #cbd5e1;border-radius:10px;"><div style="color:#6b7280;margin-bottom:4px;">صافي البضاعة (للشريك)</div><div style="font-weight:800;font-size:14px;">{fmt_money(rep_net_sales)}</div></div>',
        f'<div style="padding:10px;border:1px solid #cbd5e1;border-radius:10px;"><div style="color:#6b7280;margin-bottom:4px;">توصيل محصل من العملاء</div><div style="font-weight:800;font-size:14px;">{fmt_money(rep_deliv_rev)}</div></div>',
        f'<div style="padding:10px;border:1px solid #cbd5e1;border-radius:10px;"><div style="color:#6b7280;margin-bottom:4px;">أجور المناديب الفعلية</div><div style="font-weight:800;font-size:14px;">{fmt_money(rep_cour_wage)}</div></div>',
        f'<div style="padding:10px;border:1px solid #cbd5e1;border-radius:10px;background:#f8fafc;"><div style="color:#4b5563;margin-bottom:4px;">صافي ربحك (هامش التوصيل)</div><div style="font-weight:800;font-size:14px;">{fmt_money(rep_profit)}</div></div>',
        "</div>",
        '<h4 style="margin:0 0 8px 0;font-size:13px;font-weight:800;">تفصيل حركة الأصناف (الوارد، الصادر المباع، والمتبقي):</h4>',
        '<table style="width:100%;border-collapse:collapse;font-size:12px;">',
        "<thead>",
        '<tr style="background:#f8fafc;color:#374151;">',
        '<th style="padding:8px;border:1px solid #cbd5e1;">الصنف</th>',
        '<th style="padding:8px;border:1px solid #cbd5e1;">الوحدة</th>',
        '<th style="padding:8px;border:1px solid #cbd5e1;text-align:center;">إجمالي الوارد</th>',
        '<th style="padding:8px;border:1px solid #cbd5e1;text-align:center;">المباع (الفترة)</th>',
        '<th style="padding:8px;border:1px solid #cbd5e1;text-align:center;">المتبقي الحالي</th>',
        '<th style="padding:8px;border:1px solid #cbd5e1;">سعر الوحدة</th>',
        '<th style="padding:8px;border:1px solid #cbd5e1;">قيمة المباع (للشريك)</th>',
        '<th style="padding:8px;border:1px solid #cbd5e1;">قيمة المتبقي بالمخزن</th>',
        "</tr>",
        "</thead>",
        f"<tbody>{rows_html}</tbody>",
        "</table>",
        "</div>",
    ])


# =========================================================
# 6. النوافذ المنبثقة (Dialogs) مطابقة لنوافذ HTML
# =========================================================
@st.dialog("معاينة المستند قبل الطباعة", width="large")
def dialog_print_preview(title: str, doc_html: str):
    st.markdown(f"**{title}**")
    st.markdown(doc_html, unsafe_allow_html=True)

    full_standalone_html = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<title>{esc(title)}</title>
<link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&display=swap" rel="stylesheet">
<style>
  body {{ font-family: 'Cairo', sans-serif; direction: rtl; margin: 16px; color: #111827; background: #fff; }}
  .printable-sheet {{ border: none !important; padding: 0 !important; }}
  @media print {{ body {{ margin: 0; }} }}
</style>
</head>
<body>{doc_html}</body>
</html>"""

    pc1, pc2, pc3 = st.columns([1.4, 1.4, 1])
    with pc1:
        payload_js = json.dumps(full_standalone_html)
        st.components.v1.html(
            f"""
            <button onclick='
                var w = window.open("", "_blank", "width=900,height=700");
                if (w) {{
                    w.document.open();
                    w.document.write({payload_js});
                    w.document.close();
                    setTimeout(function(){{ w.focus(); w.print(); }}, 350);
                }} else {{
                    window.parent.print();
                }}
            ' style="background:#3a512f;color:#fff;border:none;padding:10px 16px;border-radius:12px;font-family:Cairo,sans-serif;font-weight:700;font-size:13px;cursor:pointer;width:100%;">
                🖨️ طباعة الآن
            </button>
            """,
            height=48,
        )
    with pc2:
        st.download_button(
            "📄 حفظ المستند (HTML)",
            data=full_standalone_html.encode("utf-8"),
            file_name=f"مستند_{today_iso()}.html",
            mime="text/html",
            use_container_width=True,
        )
    with pc3:
        if st.button("إغلاق", key="dlg_print_close", use_container_width=True):
            st.rerun()


def open_print_modal(title: str, doc_html: str):
    st.session_state["pending_print_modal"] = {"title": title, "html": doc_html}


@st.dialog("إضافة / تعديل صنف")
def dialog_product(data: dict, prod_id: str = None):
    existing = next((p for p in data["products"] if p["id"] == prod_id), None) if prod_id else None
    st.markdown(f"#### {'تعديل بيانات الصنف' if existing else 'إضافة صنف مخلل جديد'}")

    name = st.text_input("اسم الصنف *", value=existing["name"] if existing else "", placeholder="مثال: زيتون كلاماتا فاخر")
    cur_unit = existing.get("unit", "جردل 10 كيلو") if existing else "جردل 10 كيلو"
    units = UNIT_OPTIONS if cur_unit in UNIT_OPTIONS else [cur_unit] + UNIT_OPTIONS

    c1, c2 = st.columns(2)
    unit = c1.selectbox("الوحدة / العبوة *", options=units, index=units.index(cur_unit))
    min_stock = c2.number_input("حد التنبيه للنواقص", min_value=0, value=to_int(existing.get("minStock"), 5) if existing else 5, step=1)
    sell_price = st.number_input(
        "سعر بيع الصنف المعتمد (قيمة بضاعة الشريك) *",
        min_value=0,
        value=to_int(existing.get("sellPrice"), 0) if existing else 0,
        step=1,
    )
    init_qty = 0
    if not existing:
        init_qty = st.number_input("رصيد افتتاحي وارد من الشريك (اختياري)", min_value=0, value=0, step=1)

    b1, b2 = st.columns(2)
    if b1.button("💾 حفظ الصنف", type="primary", use_container_width=True):
        if not name.strip() or to_int(sell_price) <= 0:
            st.error("يرجى إدخال اسم الصنف وسعر البيع المعتمد بشكل صحيح.")
            return
        if existing:
            existing["name"] = name.strip()
            existing["unit"] = unit
            existing["minStock"] = max(0, to_int(min_stock))
            existing["sellPrice"] = to_int(sell_price)
            save_products_only(data["products"], data["supplyVouchers"])
            flash_toast("تم تحديث بيانات الصنف بنجاح")
        else:
            new_pid = uid("PRD")
            data["products"].append({
                "id": new_pid,
                "name": name.strip(),
                "unit": unit,
                "sellPrice": to_int(sell_price),
                "minStock": max(0, to_int(min_stock)),
            })
            if to_int(init_qty) > 0:
                data["supplyVouchers"].append({
                    "id": uid("SUP"),
                    "date": today_iso(),
                    "productId": new_pid,
                    "qty": to_int(init_qty),
                    "unitPrice": to_int(sell_price),
                    "total": to_int(init_qty) * to_int(sell_price),
                    "notes": "رصيد افتتاحي عند إضافة الصنف",
                })
                save_supply_vouchers_only(data["supplyVouchers"])
            save_products_only(data["products"], data["supplyVouchers"])
            flash_toast("تم إضافة الصنف بنجاح")
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        st.rerun()


@st.dialog("تسجيل إذن وارد بضاعة من الشريك")
def dialog_supply_voucher(data: dict):
    if not data["products"]:
        st.warning("يرجى إضافة أصناف أولاً قبل تسجيل إذن وارد.")
        if st.button("إغلاق", use_container_width=True):
            st.rerun()
        return

    pmap = {p["id"]: p for p in data["products"]}
    p_keys = list(pmap.keys())
    if "dlg_sup_pid" not in st.session_state or st.session_state["dlg_sup_pid"] not in pmap:
        st.session_state["dlg_sup_pid"] = p_keys[0]
        st.session_state["dlg_sup_price"] = to_int(pmap[p_keys[0]].get("sellPrice"), 0)

    def _on_sup_prod_change():
        pid = st.session_state["dlg_sup_pid"]
        st.session_state["dlg_sup_price"] = to_int(pmap[pid].get("sellPrice"), 0)

    sel_pid = st.selectbox(
        "اختر الصنف *",
        options=p_keys,
        format_func=lambda k: f"{pmap[k]['name']} ({pmap[k]['unit']})",
        key="dlg_sup_pid",
        on_change=_on_sup_prod_change,
    )
    c1, c2 = st.columns(2)
    qty = c1.number_input("الكمية الواردة *", min_value=1, value=10, step=1, key="dlg_sup_qty")
    unit_price = c2.number_input("سعر الوحدة المعتمد", min_value=0, step=1, key="dlg_sup_price")
    sup_date = st.date_input("تاريخ الاستلام", value=date.today(), key="dlg_sup_date")
    sup_notes = st.text_input("ملاحظات (رقم النقلة / السيارة)", placeholder="مثال: توريد الأسبوع الأول", key="dlg_sup_notes")

    total_val = to_int(qty) * to_int(unit_price)
    st.markdown(
        f'<div class="pos-box-amber" style="display:flex;justify-content:space-between;align-items:center;">'
        f'<strong>إجمالي قيمة الإذن المسجلة:</strong><strong style="font-size:15px;">{fmt_money(total_val)}</strong></div>',
        unsafe_allow_html=True,
    )

    b1, b2 = st.columns(2)
    if b1.button("اعتماد الإذن وإضافة للمخزن", type="primary", use_container_width=True):
        if to_int(qty) <= 0:
            st.error("يرجى إدخال كمية صحيحة.")
            return
        pmap[sel_pid]["sellPrice"] = to_int(unit_price)
        data["supplyVouchers"].append({
            "id": uid("SUP"),
            "date": sup_date.isoformat(),
            "productId": sel_pid,
            "qty": to_int(qty),
            "unitPrice": to_int(unit_price),
            "total": total_val,
            "notes": sup_notes.strip(),
        })
        save_supply_vouchers_only(data["supplyVouchers"])
        save_products_only(data["products"], data["supplyVouchers"])
        for k in ("dlg_sup_pid", "dlg_sup_price", "dlg_sup_qty", "dlg_sup_date", "dlg_sup_notes"):
            st.session_state.pop(k, None)
        flash_toast("تم تسجيل إذن الوارد وإضافة الكمية للمخزون")
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        for k in ("dlg_sup_pid", "dlg_sup_price", "dlg_sup_qty", "dlg_sup_date", "dlg_sup_notes"):
            st.session_state.pop(k, None)
        st.rerun()


@st.dialog("إضافة / تعديل مندوب توزيع")
def dialog_courier(data: dict, courier_id: str = None):
    existing = next((c for c in data["couriers"] if c["id"] == courier_id), None) if courier_id else None
    st.markdown(f"#### {'تعديل بيانات المندوب' if existing else 'إضافة مندوب توزيع'}")

    name = st.text_input("اسم المندوب *", value=existing["name"] if existing else "", placeholder="مثال: أحمد محمود")
    phone = st.text_input("رقم الهاتف", value=existing.get("phone", "") if existing else "", placeholder="010xxxxxxxx")
    rate_opts = ["fixed", "percent", "manual"]
    cur_rt = existing.get("rateType", "fixed") if existing else "fixed"
    if cur_rt not in rate_opts:
        cur_rt = "fixed"

    c1, c2 = st.columns(2)
    rate_type = c1.selectbox(
        "نظام أجرة المندوب",
        options=rate_opts,
        index=rate_opts.index(cur_rt),
        format_func=lambda x: {"fixed": "أجرة ثابتة لكل فاتورة", "percent": "نسبة % من البضاعة", "manual": "متغيرة حسب المنطقة"}[x],
    )
    rate_val = c2.number_input(
        "الأجرة الافتراضية للمندوب",
        min_value=0,
        value=to_int(existing.get("rateVal"), 25) if existing else 25,
        step=1,
    )
    client_fee = st.number_input(
        "رسوم التوصيل الافتراضية للعميل (ج.م)",
        min_value=0,
        value=to_int(existing.get("defaultClientFee"), 45) if existing else 45,
        step=1,
    )

    b1, b2 = st.columns(2)
    if b1.button("💾 حفظ المندوب", type="primary", use_container_width=True):
        if not name.strip():
            st.error("يرجى إدخال اسم المندوب.")
            return
        if existing:
            existing["name"] = name.strip()
            existing["phone"] = phone.strip()
            existing["rateType"] = rate_type
            existing["rateVal"] = max(0, to_int(rate_val))
            existing["defaultClientFee"] = max(0, to_int(client_fee))
        else:
            data["couriers"].append({
                "id": uid("COUR"),
                "name": name.strip(),
                "phone": phone.strip(),
                "active": "yes",
                "rateType": rate_type,
                "rateVal": max(0, to_int(rate_val)),
                "defaultClientFee": max(0, to_int(client_fee)),
            })
        save_couriers_only(data["couriers"])
        flash_toast("تم حفظ بيانات المندوب بنجاح")
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        st.rerun()


@st.dialog("إضافة / تعديل عميل")
def dialog_customer(data: dict, customer_id: str = None, select_in_pos: bool = False):
    existing = next((c for c in data["customers"] if c["id"] == customer_id), None) if customer_id else None
    st.markdown(f"#### {'تعديل بيانات العميل' if existing else 'إضافة عميل جديد'}")

    name = st.text_input("اسم العميل / المحل / المطعم *", value=existing["name"] if existing else "", placeholder="مثال: مطعم البرنس للمشويات")
    c1, c2 = st.columns(2)
    phone = c1.text_input("رقم الهاتف", value=existing.get("phone", "") if existing else "", placeholder="011xxxxxxxx")
    area = c2.text_input("المنطقة", value=existing.get("area", "") if existing else "", placeholder="مثال: مدينة نصر")
    address = st.text_input("العنوان بالتفصيل", value=existing.get("address", "") if existing else "", placeholder="الشارع / علامة مميزة")

    b1, b2 = st.columns(2)
    if b1.button("💾 حفظ العميل", type="primary", use_container_width=True):
        if not name.strip():
            st.error("يرجى إدخال اسم العميل أو المحل.")
            return
        if existing:
            existing["name"] = name.strip()
            existing["phone"] = phone.strip()
            existing["area"] = area.strip()
            existing["address"] = address.strip()
        else:
            new_cid = uid("CUST")
            new_cust = {
                "id": new_cid,
                "name": name.strip(),
                "phone": phone.strip(),
                "area": area.strip(),
                "address": address.strip(),
            }
            data["customers"].append(new_cust)
            if select_in_pos and not st.session_state.get("editing_invoice_id"):
                st.session_state["pos_cust_select"] = new_cid
                st.session_state["pos_cust_name_in"] = new_cust["name"]
                st.session_state["pos_cust_phone_in"] = new_cust["phone"]
        save_customers_only(data["customers"])
        flash_toast("تم حفظ بيانات العميل بنجاح")
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        st.rerun()


@st.dialog("توريد / دفعة للشريك")
def dialog_partner_settlement(data: dict, record_id: str = None):
    existing = next((p for p in data["partnerSettlements"] if p["id"] == record_id), None) if record_id else None
    stats = get_financial_summary(data)
    st.markdown(f"#### {'تعديل سجل توريد / دفعة للشريك' if existing else 'تسجيل توريد / دفعة للشريك'}")

    default_amt = to_int(existing.get("amount"), 1) if existing else max(1, to_int(stats["partnerRemainingDue"], 1))
    amount = st.number_input("المبلغ (ج.م) *", min_value=1, value=max(1, default_amt), step=1)

    c1, c2 = st.columns(2)
    dt = c1.date_input("التاريخ", value=parse_iso_date(existing.get("date")) if existing else date.today())
    cur_m = existing.get("method", PAYMENT_METHODS[0]) if existing else PAYMENT_METHODS[0]
    methods = PAYMENT_METHODS if cur_m in PAYMENT_METHODS else [cur_m] + PAYMENT_METHODS
    method = c2.selectbox("طريقة التوريد / السداد", options=methods, index=methods.index(cur_m))

    st_opts = ["completed", "pending"]
    cur_st = existing.get("status", "completed") if existing else "completed"
    status = st.selectbox(
        "حالة التوريد",
        options=st_opts,
        index=st_opts.index(cur_st if cur_st in st_opts else "completed"),
        format_func=lambda x: "تم التوريد / السداد" if x == "completed" else "قيد التوريد",
    )
    notes = st.text_input("ملاحظات", value=existing.get("notes", "") if existing else "", placeholder="مثال: توريد مستحقات بضاعة مباعة")

    b1, b2 = st.columns(2)
    if b1.button("💾 حفظ التعديلات" if existing else "💾 حفظ التوريد", type="primary", use_container_width=True):
        if to_int(amount) <= 0:
            st.error("يرجى إدخال مبلغ صحيح أكبر من صفر.")
            return
        if existing:
            existing["amount"] = to_int(amount)
            existing["date"] = dt.isoformat()
            existing["method"] = method
            existing["status"] = status
            existing["notes"] = notes.strip()
            flash_toast("تم تعديل سجل توريد الشريك وإعادة احتساب الرصيد")
        else:
            data["partnerSettlements"].append({
                "id": uid("PS"),
                "date": dt.isoformat(),
                "amount": to_int(amount),
                "method": method,
                "status": status,
                "notes": notes.strip(),
            })
            flash_toast("تم تسجيل توريد الشريك بنجاح")
        save_settlements_only(
            data["partnerSettlements"],
            data["settlements"],
            data["couriers"],
            data["settings"].get("partnerName", "الشريك"),
        )
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        st.rerun()


@st.dialog("توريد عهدة من المندوب")
def dialog_courier_settlement(data: dict, courier_id: str = None, record_id: str = None):
    if not data["couriers"]:
        st.info("يرجى إضافة مندوب أولاً.")
        if st.button("إغلاق", use_container_width=True):
            st.rerun()
        return

    existing = next((s for s in data["settlements"] if s["id"] == record_id), None) if record_id else None
    st.markdown(f"#### {'تعديل سجل توريد عهدة المندوب' if existing else 'تسجيل توريد عهدة من المندوب'}")

    cmap = {c["id"]: c["name"] for c in data["couriers"]}
    ckeys = list(cmap.keys())
    init_cid = (
        existing.get("courierId") if existing and existing.get("courierId") in cmap
        else (courier_id if courier_id and courier_id in cmap else ckeys[0])
    )

    if st.session_state.get("dlg_cs_marker") != (record_id or f"new_{courier_id or ''}"):
        st.session_state["dlg_cs_marker"] = record_id or f"new_{courier_id or ''}"
        st.session_state["dlg_cs_cid"] = init_cid
        if existing:
            st.session_state["dlg_cs_amt"] = max(1, to_int(existing.get("amount"), 1))
        else:
            rem = get_courier_stats(data, init_cid)["remainingToRemit"]
            st.session_state["dlg_cs_amt"] = max(1, rem)

    def _on_cs_courier_change():
        if not existing:
            cid_now = st.session_state["dlg_cs_cid"]
            rem_now = get_courier_stats(data, cid_now)["remainingToRemit"]
            st.session_state["dlg_cs_amt"] = max(1, rem_now)

    sel_cid = st.selectbox(
        "المندوب *",
        options=ckeys,
        format_func=lambda cid: cmap[cid],
        key="dlg_cs_cid",
        on_change=_on_cs_courier_change,
    )

    effective_rem = get_courier_stats(data, sel_cid)["remainingToRemit"]
    if existing and existing.get("courierId") == sel_cid and (existing.get("status") or "completed") == "completed":
        effective_rem += to_int(existing.get("amount"), 0)

    st.markdown(
        f'<div class="pos-box-blue" style="font-size:12px;">'
        f'الصافي المتبقي في عهدته (للأوردرات المُسلمة بعد خصم توصيله): <strong style="color:#1d4ed8;font-size:14px;">{fmt_money(effective_rem)}</strong>'
        f'</div>',
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns(2)
    amount = c1.number_input("المبلغ المورد (ج.م) *", min_value=1, step=1, key="dlg_cs_amt")
    dt = c2.date_input("تاريخ التوريد", value=parse_iso_date(existing.get("date")) if existing else date.today())

    c3, c4 = st.columns(2)
    cur_m = existing.get("method", PAYMENT_METHODS[0]) if existing else PAYMENT_METHODS[0]
    methods = PAYMENT_METHODS if cur_m in PAYMENT_METHODS else [cur_m] + PAYMENT_METHODS
    method = c3.selectbox("طريقة التوريد", options=methods, index=methods.index(cur_m))

    st_opts = ["completed", "pending"]
    cur_st = existing.get("status", "completed") if existing else "completed"
    status = c4.selectbox(
        "حالة التوريد",
        options=st_opts,
        index=st_opts.index(cur_st if cur_st in st_opts else "completed"),
        format_func=lambda x: "تم التوريد" if x == "completed" else "قيد التوريد",
    )
    notes = st.text_input("ملاحظات", value=existing.get("notes", "") if existing else "", placeholder="تسوية يومية")

    def _clear_cs_state():
        for k in ("dlg_cs_marker", "dlg_cs_cid", "dlg_cs_amt"):
            st.session_state.pop(k, None)

    b1, b2 = st.columns(2)
    if b1.button("💾 حفظ التعديلات" if existing else "تأكيد التوريد", type="primary", use_container_width=True):
        if to_int(amount) <= 0:
            st.error("يرجى إدخال مبلغ التوريد بشكل صحيح.")
            return
        if existing:
            existing["courierId"] = sel_cid
            existing["amount"] = to_int(amount)
            existing["date"] = dt.isoformat()
            existing["method"] = method
            existing["status"] = status
            existing["notes"] = notes.strip()
            flash_toast("تم تعديل سجل توريد العهدة وتحديث رصيد المندوب")
        else:
            data["settlements"].append({
                "id": uid("CS"),
                "courierId": sel_cid,
                "date": dt.isoformat(),
                "amount": to_int(amount),
                "method": method,
                "status": status,
                "notes": notes.strip(),
            })
            flash_toast("تم تسجيل توريد العهدة من المندوب بنجاح")
        save_settlements_only(
            data["partnerSettlements"],
            data["settlements"],
            data["couriers"],
            data["settings"].get("partnerName", "الشريك"),
        )
        _clear_cs_state()
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        _clear_cs_state()
        st.rerun()


@st.dialog("تعديل بيانات مستخدم")
def dialog_edit_user(data: dict, target_username: str, current_user: dict):
    u = next((x for x in data["users"] if x["username"] == target_username), None)
    if not u:
        st.error("المستخدم غير موجود.")
        return
    st.markdown(f"#### تعديل حساب: `{u['username']}`")
    new_pass = st.text_input("كلمة المرور *", value=u.get("password", ""))
    new_name = st.text_input("الاسم الظاهر *", value=u.get("name", ""))
    role_keys = list(ROLE_LABELS.keys())
    cur_role = u.get("role", "staff") if u.get("role") in role_keys else "staff"
    new_role = st.selectbox("الصلاحية", options=role_keys, index=role_keys.index(cur_role), format_func=lambda x: ROLE_LABELS[x])

    c_map = {"": "غير مرتبط بمندوب"}
    for c in data["couriers"]:
        c_map[c["id"]] = c["name"]
    c_keys = list(c_map.keys())
    cur_cid = u.get("courier_id", "") if u.get("courier_id", "") in c_map else ""
    new_cid = st.selectbox("ربط بحساب مندوب", options=c_keys, index=c_keys.index(cur_cid), format_func=lambda x: c_map.get(x, ""))

    b1, b2 = st.columns(2)
    if b1.button("💾 حفظ التعديلات", type="primary", use_container_width=True):
        if not new_pass.strip():
            st.error("كلمة المرور مطلوبة.")
            return
        u["password"] = new_pass.strip()
        u["name"] = new_name.strip() or u["username"]
        u["role"] = new_role
        u["courier_id"] = new_cid
        save_users_only(data["users"])
        if current_user.get("username") == u["username"]:
            st.session_state["auth_user"] = dict(u)
        flash_toast("تم تحديث بيانات المستخدم بنجاح")
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        st.rerun()


@st.dialog("تأكيد الإجراء")
def dialog_confirm_action(data: dict, message: str, action: str, payload: dict):
    st.markdown(
        f'<div style="text-align:center;padding:8px 4px;">'
        f'<div style="width:48px;height:48px;border-radius:9999px;background:#fef3c7;color:#d97706;'
        f'display:flex;align-items:center;justify-content:center;margin:0 auto 10px auto;font-size:20px;">'
        f'<i class="fa-solid fa-circle-question"></i></div>'
        f'<p style="font-size:13px;color:#374151;line-height:1.7;">{esc(message)}</p>'
        f'</div>',
        unsafe_allow_html=True,
    )
    b1, b2 = st.columns(2)
    if b1.button("نعم، متابعة", type="primary", use_container_width=True):
        if action == "delete_invoice":
            inv_id = payload["id"]
            if st.session_state.get("editing_invoice_id") == inv_id:
                st.session_state["editing_invoice_id"] = None
                st.session_state["pos_cart"] = []
            data["invoices"] = [x for x in data["invoices"] if x["id"] != inv_id]
            save_invoices_only(data["invoices"], data["couriers"])
            flash_toast(f"تم حذف الفاتورة {inv_id} نهائياً وإرجاع البضاعة للمخزن", "ℹ️")
        elif action == "delete_product":
            pid = payload["id"]
            data["products"] = [x for x in data["products"] if x["id"] != pid]
            save_products_only(data["products"], data["supplyVouchers"])
            flash_toast("تم حذف الصنف", "ℹ️")
        elif action == "delete_supply":
            vid = payload["id"]
            data["supplyVouchers"] = [v for v in data["supplyVouchers"] if v["id"] != vid]
            save_supply_vouchers_only(data["supplyVouchers"])
            save_products_only(data["products"], data["supplyVouchers"])
            flash_toast("تم حذف إذن التوريد", "ℹ️")
        elif action == "delete_partner_settle":
            psid = payload["id"]
            data["partnerSettlements"] = [p for p in data["partnerSettlements"] if p["id"] != psid]
            save_settlements_only(data["partnerSettlements"], data["settlements"], data["couriers"], data["settings"].get("partnerName", "الشريك"))
            flash_toast("تم حذف سجل التوريد للشريك", "ℹ️")
        elif action == "delete_courier_settle":
            csid = payload["id"]
            data["settlements"] = [s for s in data["settlements"] if s["id"] != csid]
            save_settlements_only(data["partnerSettlements"], data["settlements"], data["couriers"], data["settings"].get("partnerName", "الشريك"))
            flash_toast("تم حذف سجل توريد العهدة", "ℹ️")
        elif action == "delete_courier":
            cid = payload["id"]
            data["couriers"] = [c for c in data["couriers"] if c["id"] != cid]
            save_couriers_only(data["couriers"])
            flash_toast("تم حذف المندوب", "ℹ️")
        elif action == "delete_customer":
            cuid = payload["id"]
            data["customers"] = [c for c in data["customers"] if c["id"] != cuid]
            save_customers_only(data["customers"])
            flash_toast("تم حذف العميل", "ℹ️")
        elif action == "delete_user":
            uname = payload["username"]
            data["users"] = [u for u in data["users"] if u["username"] != uname]
            save_users_only(data["users"])
            flash_toast("تم حذف المستخدم", "ℹ️")
        elif action == "clear_all":
            empty_data = {
                "settings": data["settings"],
                "products": [],
                "supplyVouchers": [],
                "couriers": [],
                "customers": [],
                "invoices": [],
                "partnerSettlements": [],
                "settlements": [],
            }
            st.session_state["pos_cart"] = []
            st.session_state["editing_invoice_id"] = None
            save_full_app_data(empty_data)
            flash_toast("تم تصفير جميع البيانات بنجاح، يمكنك الآن البدء بإدخال بياناتك الفعلية", "ℹ️")
        elif action == "load_demo":
            demo = build_demo_data(data["settings"])
            st.session_state["pos_cart"] = []
            st.session_state["editing_invoice_id"] = None
            save_full_app_data(demo)
            flash_toast("تم استعادة البيانات التجريبية بنجاح")
        st.rerun()

    if b2.button("إلغاء", use_container_width=True):
        st.rerun()


# =========================================================
# 7. شاشة تسجيل الدخول
# =========================================================
def login_screen(users_list: list, cfg: dict):
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        st.markdown(
            f"""
            <div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:20px;padding:26px 24px 18px 24px;
                        box-shadow:0 8px 24px rgba(41,55,34,0.08);margin-top:32px;border-top:5px solid #e2b056;text-align:center;">
                <div style="width:56px;height:56px;border-radius:16px;background:#d99834;color:#293722;
                            display:flex;align-items:center;justify-content:center;font-size:26px;margin:0 auto 12px auto;">
                    <i class="fa-solid fa-jar"></i>
                </div>
                <h1 style="margin:0;font-size:22px;font-weight:800;color:#293722;">{esc(cfg.get("projectName", "البركة للمخللات"))}</h1>
                <p style="margin:4px 0 0 0;font-size:12px;color:#6b7280;">نظام إدارة التوزيع والمبيعات والشراكة — تسجيل الدخول</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.container(border=True):
            st.caption("أدخل بيانات حسابك للوصول إلى الشاشات والصلاحيات الخاصة بقسمك.")
            with st.form("login_form"):
                username = st.text_input("اسم المستخدم").strip()
                password = st.text_input("كلمة المرور", type="password").strip()
                submitted = st.form_submit_button("🔐 دخول إلى النظام", use_container_width=True)

            if submitted:
                if not users_list:
                    st.error("لا يوجد مستخدمون مسجلون في شيت users.")
                    return
                matched = next(
                    (u for u in users_list if u["username"] == username and u["password"] == password),
                    None,
                )
                if matched:
                    st.session_state["auth_user"] = matched
                    st.rerun()
                else:
                    st.error("اسم المستخدم أو كلمة المرور غير صحيحة.")


# =========================================================
# 8. إدارة حالة نقطة البيع (POS State Helpers)
# =========================================================
def compute_courier_wage_for_cart(cour: dict, cart: list) -> int:
    if not cour:
        return 0
    rt = cour.get("rateType", "fixed")
    rv = to_int(cour.get("rateVal"), 0)
    if rt == "fixed":
        return rv
    if rt == "percent":
        g_sub = sum(to_int(x.get("qty")) * to_int(x.get("sellPrice")) for x in cart)
        return int(round((g_sub * rv) / 100.0))
    return rv


def courier_rule_hint_text(cour: dict) -> str:
    if not cour:
        return "أجرة المندوب داخلية ولا تظهر للعميل في الفاتورة."
    rt = cour.get("rateType", "fixed")
    rv = to_int(cour.get("rateVal"), 0)
    if rt == "fixed":
        return f"أجرة المندوب الثابتة: {fmt_money(rv)} | والباقي من رسوم التوصيل ربح صافي لك."
    if rt == "percent":
        return f"أجرة المندوب بنسبة {rv}% من قيمة البضاعة."
    return "أدخل رسوم توصيل العميل وأجرة المندوب الفعلية حسب المنطقة."


def _clear_cart_widget_keys():
    for k in list(st.session_state.keys()):
        if k.startswith("cart_q_") or k.startswith("cart_p_"):
            st.session_state.pop(k, None)


def reset_pos_form_state(data: dict):
    st.session_state["editing_invoice_id"] = None
    st.session_state["pos_cart"] = []
    _clear_cart_widget_keys()

    customers = data.get("customers", [])
    couriers = data.get("couriers", [])
    products = data.get("products", [])

    if customers:
        st.session_state["pos_cust_select"] = customers[0]["id"]
        st.session_state["pos_cust_name_in"] = customers[0]["name"]
        st.session_state["pos_cust_phone_in"] = customers[0].get("phone", "")
    else:
        st.session_state["pos_cust_select"] = ""
        st.session_state["pos_cust_name_in"] = ""
        st.session_state["pos_cust_phone_in"] = ""

    if couriers:
        first_c = couriers[0]
        st.session_state["pos_cour_select"] = first_c["id"]
        st.session_state["pos_dfee_in"] = max(0, to_int(first_c.get("defaultClientFee"), 0))
        st.session_state["pos_cwage_in"] = max(0, compute_courier_wage_for_cart(first_c, []))
    else:
        st.session_state["pos_cour_select"] = ""
        st.session_state["pos_dfee_in"] = 0
        st.session_state["pos_cwage_in"] = 0

    st.session_state["pos_inv_date_in"] = date.today()
    st.session_state["pos_deliv_date_in"] = date.today()
    st.session_state["pos_status_in"] = "delivered"
    st.session_state["pos_pay_in"] = "cash"
    st.session_state["pos_disc_in"] = 0
    st.session_state["pos_notes_in"] = ""

    if products:
        st.session_state["pos_add_pid"] = products[0]["id"]
        st.session_state["pos_add_price"] = to_int(products[0].get("sellPrice"), 0)
    st.session_state["pos_add_qty"] = 1
    st.session_state["pos_initialized"] = True


def load_invoice_into_pos(inv: dict, data: dict):
    cust_ids = {c["id"] for c in data.get("customers", [])}
    cour_ids = {c["id"] for c in data.get("couriers", [])}

    _clear_cart_widget_keys()
    st.session_state["editing_invoice_id"] = inv["id"]
    st.session_state["pos_cart"] = _prepare_cart_items(inv.get("items", []))
    cid = inv.get("customerId", "")
    st.session_state["pos_cust_select"] = cid if cid in cust_ids else ""
    st.session_state["pos_cust_name_in"] = inv.get("customerName", "")
    st.session_state["pos_cust_phone_in"] = inv.get("customerPhone", "")
    coid = inv.get("courierId", "")
    st.session_state["pos_cour_select"] = coid if coid in cour_ids else ""
    st.session_state["pos_inv_date_in"] = parse_iso_date(inv.get("date"))
    st.session_state["pos_deliv_date_in"] = parse_iso_date(inv.get("deliveryDate") or inv.get("date"))
    st.session_state["pos_status_in"] = normalize_order_status(inv.get("orderStatus"))
    st.session_state["pos_pay_in"] = normalize_payment_type(inv.get("paymentType"))
    st.session_state["pos_disc_in"] = max(0, to_int(inv.get("discount"), 0))
    st.session_state["pos_dfee_in"] = max(0, to_int(inv.get("deliveryFee"), 0))
    st.session_state["pos_cwage_in"] = max(
        0,
        to_int(inv.get("courierWage") if inv.get("courierWage") is not None else inv.get("deliveryFee"), 0),
    )
    st.session_state["pos_notes_in"] = inv.get("notes", "")
    st.session_state["pos_initialized"] = True
    st.session_state["active_nav"] = "pos"


# =========================================================
# 9. الشاشات (Views)
# =========================================================
def render_dashboard_view(data: dict, user: dict):
    stats = get_financial_summary(data)

    # صلاحيات العرض يحددها الأدمن من شاشة الإعدادات فقط.
    current_user = next(
        (u for u in data.get("users", []) if u.get("username") == user.get("username")),
        user,
    )
    saved_kpis = str(current_user.get("dashboard_kpis") or "").strip()
    if saved_kpis == "__NONE__":
        visible_kpi_keys = []
    elif saved_kpis:
        visible_kpi_keys = [k for k in saved_kpis.split("|") if k in {
            "net_goods", "stock_value", "delivery", "delivery_profit", "finance_banner"
        }]
    else:
        # الحسابات القديمة التي لم يحدد لها الأدمن صلاحيات بعد تحتفظ بالعرض الكامل.
        visible_kpi_keys = ["net_goods", "stock_value", "delivery", "delivery_profit", "finance_banner"]

    kpi_cards = {
        "net_goods": f"""
            <div class="kpi-card kpi-amber">
                <div class="kpi-top">
                    <span class="kpi-label">صافي مبيعات البضاعة (للشريك)</span>
                    <div class="kpi-icon" style="background:#fef3c7;color:#b45309;"><i class="fa-solid fa-handshake"></i></div>
                </div>
                <div class="kpi-val" style="color:#92400e;">{fmt_money(stats['netGoodsSales'])}</div>
                <div class="kpi-sub">
                    <span>المتبقي للشريك: <strong style="color:#dc2626;">{fmt_money(stats['partnerRemainingDue'])}</strong></span>
                    <span style="color:#9ca3af;">خصومات: {fmt_money(stats['totalDiscounts'])}</span>
                </div>
            </div>
        """,
        "stock_value": f"""
            <div class="kpi-card">
                <div class="kpi-top">
                    <span class="kpi-label">قيمة المخزون المتبقي (بضاعة الشريك)</span>
                    <div class="kpi-icon" style="background:#faf2de;color:#9f5e23;"><i class="fa-solid fa-warehouse"></i></div>
                </div>
                <div class="kpi-val" style="color:#1f2937;">{fmt_money(stats['invSellValue'])}</div>
                <div class="kpi-sub">
                    <span>فواتير الآجل: <strong style="color:#d97706;">{fmt_money(stats['creditSales'])}</strong></span>
                    <span>الفواتير: <strong style="color:#3a512f;">{len(data['invoices'])}</strong></span>
                </div>
            </div>
        """,
        "delivery": f"""
            <div class="kpi-card kpi-blue">
                <div class="kpi-top">
                    <span class="kpi-label">إيراد التوصيل وأجور المناديب</span>
                    <div class="kpi-icon" style="background:#dbeafe;color:#1d4ed8;"><i class="fa-solid fa-motorcycle"></i></div>
                </div>
                <div class="kpi-val" style="color:#1e40af;">{fmt_money(stats['totalDeliveryRev'])}</div>
                <div class="kpi-sub">
                    <span>أجور المناديب (للمُسلم): <strong style="color:#dc2626;">{fmt_money(stats['totalCourierWages'])}</strong></span>
                </div>
            </div>
        """,
        "delivery_profit": f"""
            <div class="kpi-card kpi-emerald">
                <div class="kpi-top">
                    <span class="kpi-label">صافي ربحك (هامش التوصيل)</span>
                    <div class="kpi-icon" style="background:#d1fae5;color:#047857;"><i class="fa-solid fa-coins"></i></div>
                </div>
                <div class="kpi-val" style="color:#047857;">{fmt_money(stats['totalOwnerDeliveryProfit'])}</div>
                <div class="kpi-sub">
                    <span>رسوم توصيل العملاء - أجور المناديب</span>
                </div>
            </div>
        """,
    }

    kpi_cards = {key: textwrap.dedent(value).strip() for key, value in kpi_cards.items()}
    visible_cards = [kpi_cards[key] for key in visible_kpi_keys if key in kpi_cards]
    if visible_cards:
        grid_cols = min(4, len(visible_cards))
        cards_html = (
            f'<div class="kpi-grid-dynamic" style="grid-template-columns:repeat({grid_cols},minmax(0,1fr));">'
            + "".join(visible_cards)
            + "</div>"
        )
        st.markdown(cards_html, unsafe_allow_html=True)

    if "finance_banner" in visible_kpi_keys:
        st.markdown(
            textwrap.dedent(f"""
            <div class="finance-banner">
                <div>
                    <div style="font-weight:800;color:#e2b056;font-size:15px;display:flex;align-items:center;gap:8px;">
                        <i class="fa-solid fa-shield-halved"></i>
                        <span>ملخص الفصل المالي (البضاعة للشريك والتوصيل لك)</span>
                    </div>
                    <div style="font-size:12px;color:#e5ece0;margin-top:4px;">
                        100% من صافي قيمة البضاعة المباعة (بعد خصم العميل) تذهب للشريك، وربحك الصافي هو الفرق بين رسوم توصيل العميل وأجرة المندوب.
                    </div>
                </div>
                <div class="finance-banner-boxes">
                    <div class="finance-mini-box">
                        <div style="font-size:11px;color:#ccd9c3;">حق الشريك (بضاعة مباعة)</div>
                        <div style="font-weight:800;color:#eccb88;font-size:14px;">{fmt_money(stats["partnerTotalEarned"])}</div>
                    </div>
                    <div class="finance-mini-box">
                        <div style="font-size:11px;color:#ccd9c3;">ربحك الصافي (التوصيل)</div>
                        <div style="font-weight:800;color:#34d399;font-size:14px;">{fmt_money(stats["totalOwnerDeliveryProfit"])}</div>
                    </div>
                    <div class="finance-mini-box">
                        <div style="font-size:11px;color:#ccd9c3;">عهدة المناديب (المُسلم)</div>
                        <div style="font-weight:800;color:#7dd3fc;font-size:14px;">{fmt_money(stats["totalCourierCustodyRemaining"])}</div>
                    </div>
                </div>
            </div>
            """),
            unsafe_allow_html=True,
        )

    ch_col, low_col = st.columns([2, 1])
    with ch_col:
        with st.container(border=True):
            st.markdown(
                """
                <div class="section-head">
                    <span style="font-weight:800;font-size:15px;color:#1f2937;">تحليل مبيعات الأصناف</span>
                    <span class="pill pill-olive">أعلى الأصناف حركة</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            labels = []
            sales_vals = []
            for p in data["products"]:
                p_sales = sum(
                    to_int(item.get("qty")) * to_int(item.get("sellPrice"))
                    for inv in data["invoices"]
                    for item in inv.get("items", [])
                    if item.get("productId") == p["id"] or item.get("name") == p["name"]
                )
                labels.append(p["name"])
                sales_vals.append(p_sales)

            if labels:
                st.components.v1.html(
                    f"""
                    <!DOCTYPE html>
                    <html lang="ar" dir="rtl">
                    <head>
                    <link href="https://fonts.googleapis.com/css2?family=Cairo:wght@500;700&display=swap" rel="stylesheet">
                    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
                    <style>body {{ margin:0; padding:0; font-family:'Cairo',sans-serif; background:transparent; }}</style>
                    </head>
                    <body>
                      <div style="height:255px;position:relative;">
                        <canvas id="salesChart"></canvas>
                      </div>
                      <script>
                        const ctx = document.getElementById('salesChart');
                        new Chart(ctx, {{
                          type: 'bar',
                          data: {{
                            labels: {json.dumps(labels, ensure_ascii=False)},
                            datasets: [{{
                              label: 'قيمة المبيعات (ج.م)',
                              data: {json.dumps(sales_vals)},
                              backgroundColor: '#49663a',
                              borderRadius: 8,
                              maxBarThickness: 42
                            }}]
                          }},
                          options: {{
                            responsive: true,
                            maintainAspectRatio: false,
                            plugins: {{ legend: {{ display: false }} }},
                            scales: {{
                              y: {{ beginAtZero: true, ticks: {{ font: {{ family: 'Cairo' }} }} }},
                              x: {{ ticks: {{ font: {{ family: 'Cairo', size: 11 }} }} }}
                            }}
                          }}
                        }});
                      </script>
                    </body>
                    </html>
                    """,
                    height=265,
                )
            else:
                st.info("لا توجد بيانات أصناف للعرض.")

    with low_col:
        with st.container(border=True):
            low_items = [
                p for p in data["products"]
                if get_product_stock_info(data, p["id"])["remaining"] <= to_int(p.get("minStock"), 5)
            ]
            lc1, lc2 = st.columns([2.2, 1.3])
            with lc1:
                st.markdown(
                    f'<div style="font-weight:800;font-size:15px;color:#1f2937;display:flex;align-items:center;gap:6px;">'
                    f'<i class="fa-solid fa-triangle-exclamation" style="color:#f59e0b;"></i>'
                    f'<span>نواقص المخزون والمنتهي</span>'
                    f'<span class="pill pill-red">{len(low_items)}</span></div>',
                    unsafe_allow_html=True,
                )
            with lc2:
                if st.button("🖨️ طباعة النواقص", key="dash_print_low", use_container_width=True):
                    rep_html = render_low_stock_report_html(data)
                    if not rep_html:
                        st.toast("جميع الأصناف متوفرة حالياً ولا توجد نواقص للطباعة.", icon="ℹ️")
                    else:
                        open_print_modal("طباعة كشف النواقص والمنتهي للشريك", rep_html)
                        st.rerun()

            if not low_items:
                st.markdown(
                    '<div style="text-align:center;padding:34px 10px;color:#9ca3af;font-size:12px;">'
                    '<i class="fa-solid fa-circle-check" style="color:#10b981;font-size:26px;display:block;margin-bottom:8px;"></i>'
                    'جميع الأصناف متوفرة بكميات آمنة</div>',
                    unsafe_allow_html=True,
                )
            else:
                cards_html = []
                for p in low_items:
                    rem = get_product_stock_info(data, p["id"])["remaining"]
                    is_out = rem <= 0
                    bg = "rgba(254, 226, 226, 0.8)" if is_out else "rgba(255, 251, 235, 0.9)"
                    brd = "#fca5a5" if is_out else "#fde68a"
                    badge_bg = "#dc2626" if is_out else "#f59e0b"
                    badge_txt = "منتهي (0)" if is_out else f"متبقي {rem}"
                    cards_html.append(
                        f'<div style="display:flex;align-items:center;justify-content:space-between;padding:10px 12px;border-radius:12px;'
                        f'background:{bg};border:1px solid {brd};margin-bottom:8px;">'
                        f'<div><div style="font-weight:700;font-size:12px;color:#111827;">{esc(p["name"])}</div>'
                        f'<div style="font-size:11px;color:#4b5563;">{esc(p["unit"])} (حد التنبيه: {to_int(p.get("minStock"), 0)})</div></div>'
                        f'<span style="background:{badge_bg};color:#fff;padding:4px 9px;border-radius:8px;font-weight:700;font-size:11px;">{badge_txt}</span>'
                        f'</div>'
                    )
                st.markdown(
                    f'<div style="max-height:245px;overflow-y:auto;padding-left:2px;">{"".join(cards_html)}</div>',
                    unsafe_allow_html=True,
                )

    with st.container(border=True):
        rh1, rh2 = st.columns([3, 1])
        rh1.markdown("#### 🧾 أحدث فواتير التوزيع")
        if rh2.button("عرض كل الفواتير ←", key="dash_all_invs", use_container_width=True):
            st.session_state["active_nav"] = "invoices"
            st.rerun()

        recent_inv = list(reversed(data["invoices"]))[:5]
        if not recent_inv:
            st.info("لا توجد فواتير مسجلة حتى الآن.")
        else:
            hc = st.columns([1.1, 1.1, 1.8, 1.3, 1.1, 1.2, 1.1, 2.2])
            headers = ["رقم الفاتورة", "تاريخ التسليم", "العميل", "المندوب", "حالة الأوردر", "صافي البضاعة (للشريك)", "ربحك بالتوصيل", "إجراءات"]
            for col_w, h_txt in zip(hc, headers):
                col_w.markdown(f'<div style="font-size:12px;font-weight:700;color:#4b5563;">{h_txt}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            cmap = {c["id"]: c["name"] for c in data["couriers"]}
            for inv in recent_inv:
                is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
                rc = st.columns([1.1, 1.1, 1.8, 1.3, 1.1, 1.2, 1.1, 2.2])
                rc[0].markdown(f'<strong style="color:#314228;font-size:13px;">{esc(inv.get("id"))}</strong>', unsafe_allow_html=True)
                rc[1].markdown(f'<span style="font-size:12px;color:#4b5563;">{fmt_date_ddmmyyyy(inv.get("deliveryDate") or inv.get("date"))}</span>', unsafe_allow_html=True)
                rc[2].markdown(f'<strong style="font-size:13px;">{esc(inv.get("customerName") or "عميل")}</strong>', unsafe_allow_html=True)
                rc[3].markdown(f'<span style="font-size:12px;color:#1d4ed8;font-weight:600;">{esc(cmap.get(inv.get("courierId"), "-"))}</span>', unsafe_allow_html=True)
                rc[4].markdown(
                    '<span class="pill pill-amber">تحت التحضير</span>' if is_prep else '<span class="pill pill-emerald">تم التسليم</span>',
                    unsafe_allow_html=True,
                )
                rc[5].markdown(f'<strong style="color:#92400e;font-size:13px;">{fmt_money(inv.get("netGoodsTotal", 0))}</strong>', unsafe_allow_html=True)
                rc[6].markdown(f'<strong style="color:#047857;font-size:13px;">+{fmt_money(inv.get("deliveryProfit", 0))}</strong>', unsafe_allow_html=True)

                with rc[7]:
                    ac1, ac2, ac3 = st.columns(3)
                    if is_prep:
                        if ac1.button("🚚", key=f"d_dlv_{inv['id']}", help="تسليم للمندوب الآن", use_container_width=True):
                            inv["orderStatus"] = "delivered"
                            if not inv.get("deliveryDate"):
                                inv["deliveryDate"] = today_iso()
                            save_invoices_only(data["invoices"], data["couriers"])
                            flash_toast(f"تم تسليم الفاتورة {inv['id']} للمندوب وإضافتها لعهدة التحصيل")
                            st.rerun()
                    if ac2.button("✏️", key=f"d_ed_{inv['id']}", help="تعديل الفاتورة", use_container_width=True):
                        load_invoice_into_pos(inv, data)
                        flash_toast(f"تم فتح الفاتورة {inv['id']} للتعديل الكامل", "ℹ️")
                        st.rerun()
                    if ac3.button("🖨️", key=f"d_pr_{inv['id']}", help="طباعة الفاتورة", use_container_width=True):
                        open_print_modal(f"معاينة وطباعة الفاتورة ({inv['id']})", render_invoice_html(data, inv))
                        st.rerun()
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)


def render_pos_view(data: dict):
    if not st.session_state.get("pos_initialized"):
        reset_pos_form_state(data)

    edit_id = st.session_state.get("editing_invoice_id")
    editing_inv = next((i for i in data["invoices"] if i["id"] == edit_id), None) if edit_id else None
    if edit_id and not editing_inv:
        reset_pos_form_state(data)
        edit_id = None

    if editing_inv:
        eb1, eb2 = st.columns([3.2, 1.3])
        with eb1:
            st.markdown(
                f"""
                <div style="background:#fef3c7;border-right:4px solid #d97706;color:#451a03;padding:12px 16px;border-radius:14px;">
                    <div style="font-weight:800;font-size:14px;">✏️ وضع تعديل الفاتورة: <span style="text-decoration:underline;">{esc(editing_inv['id'])}</span></div>
                    <div style="font-size:12px;color:#92400e;">يمكنك تعديل العميل، الهاتف، المندوب، التاريخ، الحالة، الأصناف، الكميات، الأسعار، الخصم، أو رسوم التوصيل وأجرة المندوب مع ضبط المخزون تلقائياً.</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with eb2:
            if st.button("إلغاء التعديل والعودة لفاتورة جديدة", key="cancel_edit_inv_btn", use_container_width=True):
                reset_pos_form_state(data)
                st.rerun()

    cust_map = {c["id"]: c for c in data["customers"]}
    cour_map = {c["id"]: c for c in data["couriers"]}

    # ضمان صلاحية المفاتيح في session_state
    if st.session_state.get("pos_cust_select") not in cust_map and st.session_state.get("pos_cust_select") != "":
        st.session_state["pos_cust_select"] = ""
    if st.session_state.get("pos_cour_select") not in cour_map and st.session_state.get("pos_cour_select") != "":
        st.session_state["pos_cour_select"] = ""

    def _on_pos_cust_change():
        cid = st.session_state.get("pos_cust_select", "")
        c = cust_map.get(cid)
        if c:
            st.session_state["pos_cust_name_in"] = c.get("name", "")
            st.session_state["pos_cust_phone_in"] = c.get("phone", "")

    def _on_pos_cour_change():
        if st.session_state.get("editing_invoice_id"):
            return
        coid = st.session_state.get("pos_cour_select", "")
        cour = cour_map.get(coid)
        if cour:
            st.session_state["pos_dfee_in"] = max(0, to_int(cour.get("defaultClientFee"), 0))
            st.session_state["pos_cwage_in"] = max(0, compute_courier_wage_for_cart(cour, st.session_state.get("pos_cart", [])))
        else:
            st.session_state["pos_dfee_in"] = 0
            st.session_state["pos_cwage_in"] = 0

    def _on_pos_inv_date_change():
        if not st.session_state.get("editing_invoice_id"):
            st.session_state["pos_deliv_date_in"] = st.session_state["pos_inv_date_in"]

    pos_l, pos_r = st.columns([2.1, 1])

    with pos_l:
        with st.container(border=True):
            inv_badge_txt = f"تعديل {editing_inv['id']}" if editing_inv else next_invoice_code(data["invoices"])
            heading_txt = f"تعديل بيانات الفاتورة ({editing_inv['id']})" if editing_inv else "إنشاء فاتورة بيع وتوزيع جديدة"
            st.markdown(
                f"""
                <div style="display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #e5e7eb;padding-bottom:10px;margin-bottom:12px;">
                    <h3 style="margin:0;font-size:17px;font-weight:800;color:#293722;">
                        <i class="fa-solid fa-cart-plus" style="color:#c07b28;margin-left:6px;"></i>{esc(heading_txt)}
                    </h3>
                    <span class="pill pill-olive" style="font-size:12px;padding:4px 12px;">{esc(inv_badge_txt)}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            cust_keys = [""] + list(cust_map.keys())
            cour_keys = [""] + list(cour_map.keys())

            r1_1, r1_btn, r1_2 = st.columns([1.8, 0.35, 2.0])
            r1_1.selectbox(
                "اختيار عميل مسجل *",
                options=cust_keys,
                format_func=lambda k: "-- عميل مباشر --" if k == "" else f"{cust_map[k]['name']} ({cust_map[k].get('area', '')})",
                key="pos_cust_select",
                on_change=_on_pos_cust_change,
            )
            with r1_btn:
                st.markdown("<div style='height:27px'></div>", unsafe_allow_html=True)
                if st.button("➕", key="pos_quick_cust_btn", help="إضافة عميل جديد للقائمة", use_container_width=True):
                    dialog_customer(data, None, select_in_pos=True)

            sel_cour_id = r1_2.selectbox(
                "مندوب التوصيل *",
                options=cour_keys,
                format_func=lambda k: "-- بدون مندوب --" if k == "" else cour_map[k]["name"],
                key="pos_cour_select",
                on_change=_on_pos_cour_change,
            )

            r2_1, r2_2 = st.columns(2)
            cust_name_val = r2_1.text_input("اسم العميل على الفاتورة *", placeholder="اكتب اسم العميل أو المحل", key="pos_cust_name_in")
            cust_phone_val = r2_2.text_input("رقم هاتف العميل", placeholder="01xxxxxxxxx", key="pos_cust_phone_in")

            r3_1, r3_2 = st.columns(2)
            inv_date_val = r3_1.date_input("تاريخ تحرير الفاتورة", key="pos_inv_date_in", on_change=_on_pos_inv_date_change)
            deliv_date_val = r3_2.date_input("تاريخ التسليم للمندوب / العميل *", key="pos_deliv_date_in")

            r4_1, r4_2 = st.columns(2)
            order_status_val = r4_1.selectbox(
                "حالة الأوردر وعهدة المندوب *",
                options=["delivered", "under_prep"],
                format_func=lambda s: "تم التسليم للمندوب (مستحق التحصيل)" if s == "delivered" else "تحت التحضير (لم يستلمه المندوب بعد)",
                key="pos_status_in",
            )
            pay_type_val = r4_2.selectbox(
                "طريقة الدفع",
                options=["cash", "credit"],
                format_func=lambda p: "نقدي (تحصيل فوري مع المندوب)" if p == "cash" else "آجل (مديونية على العميل)",
                key="pos_pay_in",
            )

            st.markdown('<div class="pos-box-olive"><strong style="font-size:12px;color:#293722;">إضافة أصناف للفاتورة</strong></div>', unsafe_allow_html=True)
            if not data["products"]:
                st.warning("أضف أصنافاً من قسم المخزون أولاً.")
            else:
                prod_map = {p["id"]: p for p in data["products"]}
                p_keys = list(prod_map.keys())
                if st.session_state.get("pos_add_pid") not in prod_map:
                    st.session_state["pos_add_pid"] = p_keys[0]
                    st.session_state["pos_add_price"] = to_int(prod_map[p_keys[0]].get("sellPrice"), 0)
                st.session_state.setdefault("pos_add_qty", 1)
                st.session_state.setdefault("pos_add_price", to_int(prod_map[st.session_state["pos_add_pid"]].get("sellPrice"), 0))

                def _on_pos_prod_change():
                    pid_now = st.session_state.get("pos_add_pid")
                    if pid_now in prod_map:
                        st.session_state["pos_add_price"] = to_int(prod_map[pid_now].get("sellPrice"), 0)

                pa1, pa2, pa3, pa4 = st.columns([3, 1, 1.2, 1.1])
                sel_pid = pa1.selectbox(
                    "الصنف (المتاح بالمخزن)",
                    options=p_keys,
                    format_func=lambda pid: (
                        f"{prod_map[pid]['name']} ({prod_map[pid]['unit']}) — المتاح: {get_product_stock_info(data, pid, edit_id)['remaining']}"
                        + (" [منتهي]" if get_product_stock_info(data, pid, edit_id)["remaining"] <= 0 else "")
                    ),
                    key="pos_add_pid",
                    on_change=_on_pos_prod_change,
                )
                add_qty = pa2.number_input("الكمية", min_value=1, step=1, key="pos_add_qty")
                add_price = pa3.number_input("سعر الصنف", min_value=0, step=1, key="pos_add_price")
                with pa4:
                    st.markdown("<div style='height:27px'></div>", unsafe_allow_html=True)
                    if st.button("➕ إضافة", key="pos_add_item_btn", type="primary", use_container_width=True):
                        avail = get_product_stock_info(data, sel_pid, edit_id)["remaining"]
                        existing_line = next((x for x in st.session_state["pos_cart"] if x["productId"] == sel_pid), None)
                        req_total = to_int(add_qty) + (to_int(existing_line["qty"]) if existing_line else 0)
                        if req_total > avail:
                            st.error(f"الكمية المطلوبة ({req_total}) تتجاوز المتاح بالمخزن ({avail})!")
                        else:
                            if existing_line:
                                existing_line["qty"] = to_int(existing_line["qty"]) + to_int(add_qty)
                                existing_line["sellPrice"] = to_int(add_price)
                                st.session_state[f"cart_q_{existing_line['line_id']}"] = existing_line["qty"]
                                st.session_state[f"cart_p_{existing_line['line_id']}"] = existing_line["sellPrice"]
                            else:
                                st.session_state["pos_cart"].append({
                                    "line_id": uid("LINE"),
                                    "productId": prod_map[sel_pid]["id"],
                                    "name": prod_map[sel_pid]["name"],
                                    "unit": prod_map[sel_pid]["unit"],
                                    "qty": to_int(add_qty),
                                    "sellPrice": to_int(add_price),
                                })
                            st.session_state["pos_add_qty"] = 1
                            cour_now = cour_map.get(st.session_state.get("pos_cour_select", ""))
                            if not edit_id and cour_now and cour_now.get("rateType") == "percent":
                                st.session_state["pos_cwage_in"] = compute_courier_wage_for_cart(cour_now, st.session_state["pos_cart"])
                            st.rerun()

            st.markdown("##### أصناف الفاتورة الحالية")
            cart = st.session_state["pos_cart"]
            if not cart:
                st.info("لم يتم إضافة أصناف للفاتورة بعد")
            else:
                ch = st.columns([2.8, 1.1, 1.2, 1.3, 0.7])
                for cw, ht in zip(ch, ["الصنف", "الكمية", "سعر الوحدة", "الإجمالي", "حذف"]):
                    cw.markdown(f'<div style="font-size:12px;font-weight:700;color:#4b5563;">{ht}</div>', unsafe_allow_html=True)
                for item in list(cart):
                    lid = item["line_id"]
                    cc1, cc2, cc3, cc4, cc5 = st.columns([2.8, 1.1, 1.2, 1.3, 0.7])
                    cc1.markdown(f"**{esc(item['name'])}** <span style='font-size:11px;color:#6b7280;'>({esc(item['unit'])})</span>", unsafe_allow_html=True)
                    st.session_state.setdefault(f"cart_q_{lid}", to_int(item["qty"], 1))
                    st.session_state.setdefault(f"cart_p_{lid}", to_int(item["sellPrice"], 0))
                    new_q = cc2.number_input("الكمية", min_value=1, step=1, key=f"cart_q_{lid}", label_visibility="collapsed")
                    new_p = cc3.number_input("السعر", min_value=0, step=1, key=f"cart_p_{lid}", label_visibility="collapsed")
                    cc4.markdown(f"<strong style='color:#314228;'>{fmt_money(to_int(new_q) * to_int(new_p))}</strong>", unsafe_allow_html=True)
                    with cc5:
                        if st.button("🗑️", key=f"cart_del_{lid}", use_container_width=True):
                            st.session_state["pos_cart"] = [x for x in st.session_state["pos_cart"] if x["line_id"] != lid]
                            cour_now = cour_map.get(st.session_state.get("pos_cour_select", ""))
                            if not edit_id and cour_now and cour_now.get("rateType") == "percent":
                                st.session_state["pos_cwage_in"] = compute_courier_wage_for_cart(cour_now, st.session_state["pos_cart"])
                            st.rerun()

                    avail_item = get_product_stock_info(data, item["productId"], edit_id)["remaining"]
                    if to_int(new_q) > avail_item:
                        st.warning(f"الحد الأقصى المتاح بالمخزن للصنف ({item['name']}) هو {avail_item}.")
                    else:
                        changed_cart = (item["qty"] != to_int(new_q)) or (item["sellPrice"] != to_int(new_p))
                        item["qty"] = to_int(new_q)
                        item["sellPrice"] = to_int(new_p)
                        if changed_cart and not edit_id:
                            cour_now = cour_map.get(st.session_state.get("pos_cour_select", ""))
                            if cour_now and cour_now.get("rateType") == "percent":
                                st.session_state["pos_cwage_in"] = compute_courier_wage_for_cart(cour_now, st.session_state["pos_cart"])

            notes_val = st.text_input("ملاحظات على الفاتورة (اختياري)", placeholder="مثال: التسليم قبل الساعة 4 عصراً...", key="pos_notes_in")

    with pos_r:
        with st.container(border=True):
            st.markdown(
                """
                <div style="border-bottom:1px solid #e5e7eb;padding-bottom:10px;margin-bottom:12px;font-weight:800;font-size:16px;color:#1f2937;">
                    <i class="fa-solid fa-calculator" style="color:#3a512f;margin-left:6px;"></i>التفصيل المالي وفصل الذمم
                </div>
                """,
                unsafe_allow_html=True,
            )

            st.markdown('<div class="pos-box-rose"><span style="font-size:12px;font-weight:700;color:#881337;">خصم للعميل (ج.م) — يُخصم من البضاعة</span></div>', unsafe_allow_html=True)
            discount_val = st.number_input("خصم للعميل (ج.م)", min_value=0, step=1, key="pos_disc_in", label_visibility="collapsed")

            st.markdown('<div class="pos-box-blue"><span style="font-size:12px;font-weight:700;color:#172554;">حساب التوصيل وربحك الصافي (مفصول عن الشريك)</span></div>', unsafe_allow_html=True)
            d_c1, d_c2 = st.columns(2)
            delivery_fee_val = d_c1.number_input("توصيل للعميل (فاتورة)", min_value=0, step=1, key="pos_dfee_in")
            courier_wage_val = d_c2.number_input("أجرة المندوب الفعلية", min_value=0, step=1, key="pos_cwage_in")
            st.caption(courier_rule_hint_text(cour_map.get(sel_cour_id)))

            goods_subtotal = sum(to_int(x["qty"]) * to_int(x["sellPrice"]) for x in st.session_state["pos_cart"])
            applied_discount = min(goods_subtotal, to_int(discount_val))
            net_goods_total = goods_subtotal - applied_discount
            d_fee = to_int(delivery_fee_val)
            c_wage = to_int(courier_wage_val)
            delivery_profit = d_fee - c_wage
            grand_total = net_goods_total + d_fee

            st.markdown(
                f"""
                <div style="font-size:13px;margin-top:8px;">
                    <div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px dashed #e5e7eb;">
                        <span style="color:#4b5563;">إجمالي البضاعة قبل الخصم:</span><strong>{fmt_money(goods_subtotal)}</strong>
                    </div>
                    <div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px dashed #e5e7eb;color:#be123c;">
                        <span>خصم العميل:</span><strong>-{fmt_money(applied_discount)}</strong>
                    </div>
                    <div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px dashed #e5e7eb;">
                        <span style="color:#4b5563;">رسوم التوصيل للعميل:</span><strong style="color:#2563eb;">+{fmt_money(d_fee)}</strong>
                    </div>
                    <div style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;background:#f4f7f2;border-radius:12px;margin-top:8px;">
                        <span style="font-weight:700;color:#293722;">المطلوب تحصيله من العميل:</span>
                        <span style="font-weight:800;font-size:17px;color:#314228;">{fmt_money(grand_total)}</span>
                    </div>
                </div>

                <div class="pos-box-amber">
                    <div style="font-weight:800;color:#78350f;margin-bottom:6px;"><i class="fa-solid fa-eye-slash" style="margin-left:5px;"></i>توزيع المستحقات الداخلي (لا يظهر للعميل):</div>
                    <div style="display:flex;justify-content:space-between;margin-bottom:4px;"><span>مستحق الشريك (100% صافي البضاعة):</span><strong style="color:#78350f;">{fmt_money(net_goods_total)}</strong></div>
                    <div style="display:flex;justify-content:space-between;margin-bottom:4px;"><span>مستحق المندوب (أجرة التوصيل):</span><strong style="color:#3730a3;">{fmt_money(c_wage)}</strong></div>
                    <div style="display:flex;justify-content:space-between;padding-top:6px;border-top:1px solid #fcd34d;">
                        <strong style="color:#064e3b;">صافي ربحك (هامش التوصيل):</strong>
                        <strong style="color:#047857;font-size:14px;">{fmt_money(delivery_profit)}</strong>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            def _commit_pos_invoice(and_print: bool):
                if not st.session_state["pos_cart"]:
                    st.error("لا يمكن حفظ فاتورة فارغة! أضف صنفاً واحداً على الأقل.")
                    return
                if not cust_name_val.strip():
                    st.error("يرجى إدخال اسم العميل على الفاتورة أولاً.")
                    return
                for item in st.session_state["pos_cart"]:
                    avail = get_product_stock_info(data, item["productId"], edit_id)["remaining"]
                    if to_int(item["qty"]) > avail:
                        st.error(f"عذراً، كمية ({item['name']}) المطلوبة ({item['qty']}) أكبر من المتاح بالمخزن ({avail})!")
                        return

                new_code = editing_inv["id"] if editing_inv else next_invoice_code(data["invoices"])
                record = {
                    "id": new_code,
                    "_sheetId": editing_inv.get("_sheetId") if editing_inv else new_code,
                    "date": inv_date_val.isoformat(),
                    "deliveryDate": deliv_date_val.isoformat(),
                    "orderStatus": normalize_order_status(order_status_val),
                    "customerId": st.session_state.get("pos_cust_select", ""),
                    "customerName": cust_name_val.strip(),
                    "customerPhone": cust_phone_val.strip(),
                    "courierId": sel_cour_id,
                    "paymentType": pay_type_val,
                    "items": [dict(x) for x in st.session_state["pos_cart"]],
                    "goodsSubtotal": goods_subtotal,
                    "discount": applied_discount,
                    "netGoodsTotal": net_goods_total,
                    "deliveryFee": d_fee,
                    "courierWage": c_wage,
                    "deliveryProfit": delivery_profit,
                    "grandTotal": grand_total,
                    "notes": notes_val.strip(),
                }
                if editing_inv:
                    data["invoices"] = [record if i["id"] == editing_inv["id"] else i for i in data["invoices"]]
                    flash_toast(f"تم حفظ تعديلات الفاتورة {new_code} وتحديث المخزون بنجاح")
                else:
                    data["invoices"].append(record)
                    flash_toast(f"تم حفظ الفاتورة الجديدة {new_code} باسم ({cust_name_val.strip()})")

                save_invoices_only(data["invoices"], data["couriers"])
                reset_pos_form_state(data)
                if and_print:
                    open_print_modal(f"معاينة وطباعة الفاتورة ({record['id']})", render_invoice_html(data, record))
                st.rerun()

            st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
            btn_print_label = "🖨️ حفظ التعديلات وطباعة الفاتورة" if editing_inv else "🖨️ حفظ الفاتورة وطباعتها"
            btn_only_label = "💾 حفظ التعديلات فقط" if editing_inv else "💾 حفظ الفاتورة فقط"

            if st.button(btn_print_label, key="pos_save_print_btn", type="primary", use_container_width=True):
                _commit_pos_invoice(and_print=True)
            if st.button(btn_only_label, key="pos_save_only_btn", use_container_width=True):
                _commit_pos_invoice(and_print=False)


def render_invoices_view(data: dict, role: str):
    with st.container(border=True):
        st.markdown("#### 📋 سجل الفواتير والمبيعات")
        f1, f2, f3, f4 = st.columns(4)
        q_txt = f1.text_input("بحث برقم الفاتورة أو العميل", placeholder="ابحث...", key="inv_q_txt").strip().lower()
        c_opts = [""] + [c["id"] for c in data["couriers"]]
        c_names = {c["id"]: c["name"] for c in data["couriers"]}
        f_cour = f2.selectbox("المندوب", options=c_opts, format_func=lambda x: "كل المناديب" if x == "" else c_names.get(x, x), key="inv_f_cour")
        f_stat = f3.selectbox("حالة الأوردر", options=["", "delivered", "under_prep"], format_func=lambda x: {"": "كل حالات الأوردر", "delivered": "تم التسليم للمندوب", "under_prep": "تحت التحضير (لم يُسلم)"}[x], key="inv_f_stat")
        f_pay = f4.selectbox("طريقة الدفع", options=["", "cash", "credit"], format_func=lambda x: {"": "كل حالات الدفع", "cash": "نقدي", "credit": "آجل (مديونية)"}[x], key="inv_f_pay")

        filtered = []
        for inv in reversed(data["invoices"]):
            cname = (inv.get("customerName") or "").lower()
            iid = (inv.get("id") or "").lower()
            if q_txt and q_txt not in cname and q_txt not in iid:
                continue
            if f_cour and inv.get("courierId") != f_cour:
                continue
            if f_stat and normalize_order_status(inv.get("orderStatus")) != f_stat:
                continue
            if f_pay and inv.get("paymentType") != f_pay:
                continue
            filtered.append(inv)

        if not filtered:
            st.info("لا توجد فواتير مطابقة للبحث")
            return

        col_widths = [1.0, 1.0, 1.5, 1.1, 1.0, 0.7, 1.1, 0.9, 0.9, 1.0, 2.3]
        headers = ["رقم الفاتورة", "تاريخ التسليم", "العميل", "المندوب", "حالة الأوردر", "الدفع", "صافي البضاعة", "توصيل العميل", "أجرة المندوب", "ربحك بالتوصيل", "إجراءات"]
        hc = st.columns(col_widths)
        for cw, ht in zip(hc, headers):
            cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{ht}</div>', unsafe_allow_html=True)
        st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

        for inv in filtered:
            is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
            c_wage = to_int(inv.get("courierWage") if inv.get("courierWage") is not None else inv.get("deliveryFee"), 0)
            rc = st.columns(col_widths)
            rc[0].markdown(f'<strong style="color:#293722;font-size:12px;">{esc(inv["id"])}</strong>', unsafe_allow_html=True)
            rc[1].markdown(f'<span style="font-size:12px;">{fmt_date_ddmmyyyy(inv.get("deliveryDate") or inv.get("date"))}</span>', unsafe_allow_html=True)
            rc[2].markdown(f'<strong style="font-size:12px;">{esc(inv.get("customerName") or "عميل")}</strong>', unsafe_allow_html=True)
            rc[3].markdown(f'<span style="font-size:12px;color:#1d4ed8;font-weight:600;">{esc(c_names.get(inv.get("courierId"), "-"))}</span>', unsafe_allow_html=True)
            rc[4].markdown('<span class="pill pill-amber">تحت التحضير</span>' if is_prep else '<span class="pill pill-blue">تم التسليم</span>', unsafe_allow_html=True)
            rc[5].markdown('<span class="pill pill-emerald">نقدي</span>' if inv.get("paymentType") == "cash" else '<span class="pill pill-amber">آجل</span>', unsafe_allow_html=True)
            rc[6].markdown(f'<strong style="color:#92400e;font-size:12px;">{fmt_money(inv.get("netGoodsTotal", 0))}</strong>', unsafe_allow_html=True)
            rc[7].markdown(f'<span style="color:#2563eb;font-weight:700;font-size:12px;">{fmt_money(inv.get("deliveryFee", 0))}</span>', unsafe_allow_html=True)
            rc[8].markdown(f'<span style="color:#4338ca;font-weight:600;font-size:12px;">{fmt_money(c_wage)}</span>', unsafe_allow_html=True)
            rc[9].markdown(f'<strong style="color:#047857;font-size:12px;">+{fmt_money(inv.get("deliveryProfit", 0))}</strong>', unsafe_allow_html=True)

            with rc[10]:
                ac = st.columns(5 if role == "admin" else 4)
                idx_a = 0
                if is_prep:
                    if ac[idx_a].button("🚚", key=f"inv_dlv_{inv['id']}", help="تسليم الأوردر للمندوب الآن", use_container_width=True):
                        inv["orderStatus"] = "delivered"
                        if not inv.get("deliveryDate"):
                            inv["deliveryDate"] = today_iso()
                        save_invoices_only(data["invoices"], data["couriers"])
                        flash_toast(f"تم تسليم الفاتورة {inv['id']} للمندوب وإضافتها لعهدة التحصيل")
                        st.rerun()
                idx_a += 1
                if ac[idx_a].button("✏️", key=f"inv_ed_{inv['id']}", help="تعديل الفاتورة بالكامل", use_container_width=True):
                    load_invoice_into_pos(inv, data)
                    flash_toast(f"تم فتح الفاتورة {inv['id']} للتعديل الكامل", "ℹ️")
                    st.rerun()
                idx_a += 1
                if ac[idx_a].button("🖨️", key=f"inv_pr_{inv['id']}", help="طباعة الفاتورة", use_container_width=True):
                    open_print_modal(f"معاينة وطباعة الفاتورة ({inv['id']})", render_invoice_html(data, inv))
                    st.rerun()
                idx_a += 1
                if inv.get("paymentType") == "credit":
                    if ac[idx_a].button("💵", key=f"inv_csh_{inv['id']}", help="تحصيل الفاتورة الآجل (تحويل لنقدي)", use_container_width=True):
                        inv["paymentType"] = "cash"
                        save_invoices_only(data["invoices"], data["couriers"])
                        flash_toast("تم تحويل الفاتورة إلى مدفوعة (نقدي) وإضافتها لعهدة المندوب")
                        st.rerun()
                if role == "admin":
                    if ac[4].button("🗑️", key=f"inv_rm_{inv['id']}", help="حذف الفاتورة", use_container_width=True):
                        dialog_confirm_action(data, f"حذف الفاتورة ({inv['id']}) سيعيد الكميات للمخزون، هل أنت متأكد؟", "delete_invoice", {"id": inv["id"]})
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)


def render_inventory_view(data: dict, role: str):
    with st.container(border=True):
        h1, h2, h3, h4 = st.columns([2.5, 1.3, 1.1, 1.4])
        h1.markdown(
            "#### 📦 إدارة الأصناف والمخزون\n"
            "<span style='font-size:12px;color:#6b7280;'>متابعة الكميات الواردة من الشريك، الصادر للمبيعات، والرصيد المتبقي بالمخزن</span>",
            unsafe_allow_html=True,
        )
        if h2.button("🖨️ طباعة كشف النواقص والمنتهي", key="inv_print_low", use_container_width=True):
            rep_html = render_low_stock_report_html(data)
            if not rep_html:
                st.toast("جميع الأصناف متوفرة حالياً ولا توجد نواقص للطباعة.", icon="ℹ️")
            else:
                open_print_modal("طباعة كشف النواقص والمنتهي للشريك", rep_html)
                st.rerun()
        if role in ("admin", "staff"):
            if h3.button("➕ إضافة صنف جديد", key="inv_add_prod_btn", type="primary", use_container_width=True):
                dialog_product(data, None)
            if h4.button("🚚 تسجيل إذن وارد", key="inv_add_sup_btn", use_container_width=True):
                dialog_supply_voucher(data)

    with st.container(border=True):
        fc1, fc2 = st.columns([2.5, 1.3])
        fc1.markdown("#### جدول أرصدة الأصناف الحالية")
        stock_filter = fc2.selectbox(
            "فلتر المخزون",
            options=["all", "low", "out"],
            format_func=lambda x: {"all": "عرض كل الأصناف", "low": "النواقص والأصناف المنتهية فقط", "out": "الأصناف المنتهية تماماً (0)"}[x],
            key="inv_stock_filter_sel",
            label_visibility="collapsed",
        )

        filtered_prods = []
        for p in data["products"]:
            rem = get_product_stock_info(data, p["id"])["remaining"]
            min_s = to_int(p.get("minStock"), 5)
            if stock_filter == "low" and rem > min_s:
                continue
            if stock_filter == "out" and rem > 0:
                continue
            filtered_prods.append(p)

        if not filtered_prods:
            st.info("لا توجد أصناف مطابقة للعرض.")
        else:
            can_edit = role in ("admin", "staff")
            widths = [1.8, 1.1, 1.2, 0.9, 0.9, 1.0, 0.9, 1.3, 1.2] if can_edit else [2.0, 1.2, 1.3, 1.0, 1.0, 1.0, 1.0, 1.4]
            headers = ["اسم الصنف", "الوحدة", "سعر البضاعة (للشريك)", "إجمالي الوارد", "المباع (الصادر)", "المتبقي الفعلي", "الحالة", "قيمة المتبقي بالمخزن"]
            if can_edit:
                headers.append("إجراء")
            hc = st.columns(widths)
            for cw, ht in zip(hc, headers):
                cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{ht}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            for p in filtered_prods:
                st_i = get_product_stock_info(data, p["id"])
                rem = st_i["remaining"]
                min_s = to_int(p.get("minStock"), 5)
                is_out = rem <= 0
                is_low = (not is_out) and (rem <= min_s)
                rem_val = max(0, rem) * to_int(p.get("sellPrice"), 0)

                rc = st.columns(widths)
                rc[0].markdown(f'<strong style="font-size:13px;">{esc(p["name"])}</strong>', unsafe_allow_html=True)
                rc[1].markdown(f'<span style="font-size:12px;color:#4b5563;">{esc(p["unit"])}</span>', unsafe_allow_html=True)
                rc[2].markdown(f'<strong style="color:#314228;font-size:12px;">{fmt_money(p["sellPrice"])}</strong>', unsafe_allow_html=True)
                rc[3].markdown(f'<span style="font-weight:600;">{st_i["totalIn"]}</span>', unsafe_allow_html=True)
                rc[4].markdown(f'<span style="color:#1d4ed8;font-weight:600;">{st_i["totalOut"]}</span>', unsafe_allow_html=True)
                rem_pill = "pill-red" if is_out else ("pill-amber" if is_low else "pill-emerald")
                rc[5].markdown(f'<span class="pill {rem_pill}">{rem}</span>', unsafe_allow_html=True)
                st_pill = '<span class="pill pill-red-solid">منتهي (0)</span>' if is_out else ('<span class="pill pill-amber">ناقص</span>' if is_low else '<span class="pill pill-emerald">متوفر</span>')
                rc[6].markdown(st_pill, unsafe_allow_html=True)
                rc[7].markdown(f'<strong style="font-size:12px;">{fmt_money(rem_val)}</strong>', unsafe_allow_html=True)

                if can_edit:
                    with rc[8]:
                        bc1, bc2 = st.columns(2)
                        if bc1.button("✏️", key=f"prod_ed_{p['id']}", help="تعديل الصنف", use_container_width=True):
                            dialog_product(data, p["id"])
                        if role == "admin":
                            if bc2.button("🗑️", key=f"prod_rm_{p['id']}", help="حذف الصنف", use_container_width=True):
                                dialog_confirm_action(data, f"حذف الصنف ({p['name']})؟", "delete_product", {"id": p["id"]})
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("#### 🚚 سجل أذونات البضاعة الواردة من الشريك")
        vouchers = list(reversed(data["supplyVouchers"]))
        if not vouchers:
            st.info("لم يتم تسجيل أذونات وارد من الشريك بعد.")
        else:
            pmap = {p["id"]: p["name"] for p in data["products"]}
            can_del_v = role in ("admin", "staff")
            vw = [1.2, 1.1, 1.6, 0.9, 1.1, 1.1, 1.8, 0.7] if can_del_v else [1.3, 1.1, 1.7, 1.0, 1.2, 1.2, 2.0]
            vh = ["رقم الإذن", "تاريخ الاستلام", "الصنف", "الكمية الواردة", "سعر الوحدة المعتمد", "إجمالي القيمة", "ملاحظات"]
            if can_del_v:
                vh.append("حذف")
            hc = st.columns(vw)
            for cw, ht in zip(hc, vh):
                cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#78350f;">{ht}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            for v in vouchers:
                rc = st.columns(vw)
                rc[0].markdown(f'<strong style="color:#78350f;font-size:12px;">{esc(v["id"])}</strong>', unsafe_allow_html=True)
                rc[1].markdown(f'<span style="font-size:12px;">{fmt_date_ddmmyyyy(v.get("date"))}</span>', unsafe_allow_html=True)
                rc[2].markdown(f'<strong style="font-size:12px;">{esc(pmap.get(v.get("productId"), "صنف محذوف"))}</strong>', unsafe_allow_html=True)
                rc[3].markdown(f'<strong style="color:#314228;">+{to_int(v.get("qty"))}</strong>', unsafe_allow_html=True)
                rc[4].markdown(f'<span style="font-size:12px;">{fmt_money(v.get("unitPrice"))}</span>', unsafe_allow_html=True)
                rc[5].markdown(f'<strong style="color:#78350f;font-size:12px;">{fmt_money(v.get("total"))}</strong>', unsafe_allow_html=True)
                rc[6].markdown(f'<span style="font-size:12px;color:#6b7280;">{esc(v.get("notes") or "-")}</span>', unsafe_allow_html=True)
                if can_del_v:
                    if rc[7].button("🗑️", key=f"sup_rm_{v['id']}", help="حذف إذن التوريد", use_container_width=True):
                        dialog_confirm_action(data, "حذف إذن التوريد سيخصم الكمية من رصيد المخزن، متأكد؟", "delete_supply", {"id": v["id"]})
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)


def render_accounting_view(data: dict, role: str):
    cfg = data["settings"]
    stats = get_financial_summary(data)

    # القسم الأول: كشف حساب وتوريد الشريك
    with st.container(border=True):
        ph1, ph2 = st.columns([3, 1.2])
        ph1.markdown(
            f"#### 🤝 كشف حساب وتوريد الشريك ({esc(cfg.get('partnerName', 'الشريك'))})\n"
            "<span style='font-size:12px;color:#6b7280;'>يستحق الشريك 100% من صافي قيمة البضاعة المباعة بعد خصومات العملاء، مع إمكانية تسجيل أو تعديل أو حذف أي توريد.</span>",
            unsafe_allow_html=True,
        )
        if role == "admin":
            if ph2.button("💸 تسجيل توريد / دفعة للشريك", key="acc_add_ppay_btn", type="primary", use_container_width=True):
                dialog_partner_settlement(data, None)

        st.markdown(
            f"""
            <div class="kpi-grid-5">
                <div class="kpi-card" style="background:#f9fafb;border-color:#e5e7eb;">
                    <div class="kpi-label">إجمالي قيمة البضاعة الموردة</div>
                    <div class="kpi-val" style="font-size:19px;margin-top:6px;">{fmt_money(stats['totalSuppliedValue'])}</div>
                </div>
                <div class="kpi-card" style="background:rgba(255,251,235,0.8);border-color:#fde68a;">
                    <div class="kpi-label" style="color:#78350f;">إجمالي البضاعة قبل الخصم</div>
                    <div class="kpi-val" style="font-size:19px;color:#92400e;margin-top:6px;">{fmt_money(stats['grossGoodsSales'])}</div>
                    <div style="font-size:11px;color:#be123c;margin-top:4px;">خصومات العملاء: -{fmt_money(stats['totalDiscounts'])}</div>
                </div>
                <div class="kpi-card" style="background:#fdfaf3;border-color:#eccb88;">
                    <div class="kpi-label" style="color:#6b3e1f;">صافي مستحقات الشريك (100%)</div>
                    <div class="kpi-val" style="font-size:19px;color:#824b22;margin-top:6px;">{fmt_money(stats['partnerTotalEarned'])}</div>
                </div>
                <div class="kpi-card" style="background:rgba(236,253,245,0.8);border-color:#a7f3d0;">
                    <div class="kpi-label" style="color:#065f46;">إجمالي التوريد/المدفوع للشريك</div>
                    <div class="kpi-val" style="font-size:19px;color:#047857;margin-top:6px;">{fmt_money(stats['totalPartnerPaid'])}</div>
                </div>
                <div class="kpi-card" style="background:#fef2f2;border-color:#fecaca;">
                    <div class="kpi-label" style="color:#7f1d1d;">الرصيد المتبقي للشريك</div>
                    <div class="kpi-val" style="font-size:21px;color:#b91c1c;margin-top:6px;">{fmt_money(stats['partnerRemainingDue'])}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("**سجل توريدات ودفعات الشريك (قابل للتعديل والحذف)**")
        p_list = list(reversed(data["partnerSettlements"]))
        if not p_list:
            st.info("لم يتم تسجيل أي توريدات أو دفعات للشريك حتى الآن.")
        else:
            pw = [1.1, 1.2, 1.4, 1.1, 1.8, 1.2] if role == "admin" else [1.2, 1.3, 1.5, 1.2, 2.0]
            ph = ["التاريخ", "المبلغ", "طريقة التوريد / السداد", "الحالة", "ملاحظات"]
            if role == "admin":
                ph.append("تعديل / حذف")
            hc = st.columns(pw)
            for cw, ht in zip(hc, ph):
                cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{ht}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            for pay in p_list:
                is_pend = (pay.get("status") or "completed") == "pending"
                rc = st.columns(pw)
                rc[0].markdown(f'<span style="font-size:12px;font-weight:600;">{fmt_date_ddmmyyyy(pay.get("date"))}</span>', unsafe_allow_html=True)
                rc[1].markdown(f'<strong style="color:#047857;">{fmt_money(pay.get("amount"))}</strong>', unsafe_allow_html=True)
                rc[2].markdown(f'<span style="font-size:12px;font-weight:600;">{esc(pay.get("method") or "نقدي (كاش)")}</span>', unsafe_allow_html=True)
                rc[3].markdown('<span class="pill pill-amber">قيد التوريد</span>' if is_pend else '<span class="pill pill-emerald">تم التوريد</span>', unsafe_allow_html=True)
                rc[4].markdown(f'<span style="font-size:12px;color:#6b7280;">{esc(pay.get("notes") or "-")}</span>', unsafe_allow_html=True)
                if role == "admin":
                    with rc[5]:
                        bc1, bc2 = st.columns(2)
                        if bc1.button("✏️", key=f"ps_ed_{pay['id']}", help="تعديل التوريد", use_container_width=True):
                            dialog_partner_settlement(data, pay["id"])
                        if bc2.button("🗑️", key=f"ps_rm_{pay['id']}", help="حذف التوريد", use_container_width=True):
                            dialog_confirm_action(data, "حذف هذا التوريد/الدفعة للشريك؟", "delete_partner_settle", {"id": pay["id"]})
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

    # القسم الثاني: حسابات وتوريد المناديب حسب تاريخ التسليم (Admin)
    if role != "admin":
        return

    with st.container(border=True):
        ch1, ch2, ch3 = st.columns([2.6, 1.2, 1.3])
        ch1.markdown(
            "#### 🚚 حسابات وتوريد المناديب حسب تاريخ التسليم\n"
            "<span style='font-size:12px;color:#6b7280;'>يتم احتساب عهدة المندوب على الأوردرات <b>المُسلمة للمندوب فقط</b> في التاريخ المحدد، مع فصل الأوردرات تحت التحضير.</span>",
            unsafe_allow_html=True,
        )
        if ch2.button("💵 تسجيل توريد عهدة جديد", key="acc_add_cset_btn", type="primary", use_container_width=True):
            dialog_courier_settlement(data, None, None)

        st.session_state.setdefault("acc_use_from", False)
        st.session_state.setdefault("acc_use_to", False)
        st.session_state.setdefault("acc_d_from", date.today())
        st.session_state.setdefault("acc_d_to", date.today())
        st.session_state.setdefault("acc_cour_f", "")
        st.session_state.setdefault("acc_st_f", "all")

        def _set_today():
            st.session_state["acc_use_from"] = True
            st.session_state["acc_use_to"] = True
            st.session_state["acc_d_from"] = date.today()
            st.session_state["acc_d_to"] = date.today()

        def _reset_dates():
            st.session_state["acc_use_from"] = False
            st.session_state["acc_use_to"] = False
            st.session_state["acc_cour_f"] = ""
            st.session_state["acc_st_f"] = "all"

        c_opts = [""] + [c["id"] for c in data["couriers"]]
        c_names = {c["id"]: c["name"] for c in data["couriers"]}
        if st.session_state["acc_cour_f"] not in c_opts:
            st.session_state["acc_cour_f"] = ""

        fc1, fc2, fc3, fc4, fc5, fc6 = st.columns([1.4, 1.2, 1.2, 1.3, 0.9, 0.9])
        sel_cf = fc1.selectbox("المندوب", options=c_opts, format_func=lambda x: "جميع المناديب" if x == "" else c_names.get(x, x), key="acc_cour_f")
        use_from = fc2.checkbox("من تاريخ تسليم", key="acc_use_from")
        d_from = fc2.date_input("من", key="acc_d_from", label_visibility="collapsed") if use_from else None
        use_to = fc3.checkbox("إلى تاريخ تسليم", key="acc_use_to")
        d_to = fc3.date_input("إلى", key="acc_d_to", label_visibility="collapsed") if use_to else None
        st_filt = fc4.selectbox("فلتر الحالة", options=["all", "delivered", "under_prep"], format_func=lambda x: {"all": "الكل (مفصول بالجدول)", "delivered": "المُسلم للمندوب فقط", "under_prep": "تحت التحضير فقط"}[x], key="acc_st_f")
        with fc5:
            st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            st.button("تسليمات اليوم", key="acc_today_btn", on_click=_set_today, use_container_width=True)
        with fc6:
            st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            st.button("كل التواريخ", key="acc_reset_btn", on_click=_reset_dates, use_container_width=True)

        d_from_str = d_from.isoformat() if d_from else ""
        d_to_str = d_to.isoformat() if d_to else ""

        if ch3.button("🖨️ طباعة كشف تصفية المندوب", key="acc_print_cour_btn", use_container_width=True):
            rep_html = render_courier_settlement_report_html(data, sel_cf, d_from_str, d_to_str)
            cour_title = c_names.get(sel_cf, "جميع المناديب") if sel_cf else "جميع المناديب"
            open_print_modal(f"كشف تصفية عهدة ({cour_title})", rep_html)
            st.rerun()

        target_couriers = [c for c in data["couriers"] if not sel_cf or c["id"] == sel_cf]
        tot_deliv_cnt = 0
        tot_cash_col = 0
        tot_wages = 0
        tot_net_rem = 0
        tot_prep_cnt = 0
        tot_prep_val = 0

        for c in target_couriers:
            st_c = get_courier_stats(data, c["id"], d_from_str, d_to_str)
            tot_deliv_cnt += st_c["orderCount"]
            tot_cash_col += st_c["cashCollected"]
            tot_wages += st_c["wageEarned"]
            tot_net_rem += st_c["periodNetRemit"]
            tot_prep_cnt += st_c["preparingCount"]
            tot_prep_val += st_c["preparingTotalValue"]

        period_orders = []
        period_owner_profit = 0
        for inv in data["invoices"]:
            if sel_cf and inv.get("courierId") != sel_cf:
                continue
            dd = inv.get("deliveryDate") or inv.get("date") or ""
            if d_from_str and dd < d_from_str:
                continue
            if d_to_str and dd > d_to_str:
                continue
            ost = normalize_order_status(inv.get("orderStatus"))
            if st_filt != "all" and ost != st_filt:
                continue
            period_orders.append(inv)
            if ost == "delivered":
                d_fee = to_int(inv.get("deliveryFee"), 0)
                c_wage = to_int(inv.get("courierWage") if inv.get("courierWage") is not None else d_fee, 0)
                period_owner_profit += to_int(inv.get("deliveryProfit"), d_fee - c_wage)

        st.markdown(
            f"""
            <div class="kpi-grid-5">
                <div class="kpi-card" style="background:rgba(236,253,245,0.8);border-color:#a7f3d0;">
                    <div class="kpi-label" style="color:#064e3b;">أوردرات مُسلمة (للتوريد)</div>
                    <div class="kpi-val" style="font-size:19px;color:#065f46;margin-top:4px;">{tot_deliv_cnt} أوردر</div>
                    <div style="font-size:11px;color:#047857;margin-top:4px;">تحصيل نقدي: {fmt_money(tot_cash_col)}</div>
                </div>
                <div class="kpi-card" style="background:rgba(238,242,255,0.8);border-color:#c7d2fe;">
                    <div class="kpi-label" style="color:#312e81;">أجرة المندوب المستحقة</div>
                    <div class="kpi-val" style="font-size:19px;color:#3730a3;margin-top:4px;">{fmt_money(tot_wages)}</div>
                    <div style="font-size:11px;color:#4f46e5;margin-top:4px;">تُخصم من عهدة المندوب</div>
                </div>
                <div class="kpi-card" style="background:#1e3a8a;border-color:#1e3a8a;color:#ffffff;">
                    <div class="kpi-label" style="color:#bfdbfe;">صافي المطلوب توريده من المندوب</div>
                    <div class="kpi-val" style="font-size:19px;color:#e2b056;margin-top:4px;">{fmt_money(tot_net_rem)}</div>
                    <div style="font-size:10px;color:#bfdbfe;margin-top:4px;">عن الأوردرات المُسلمة في الفترة</div>
                </div>
                <div class="kpi-card" style="background:rgba(255,251,235,0.9);border-color:#fcd34d;">
                    <div class="kpi-label" style="color:#78350f;">أوردرات تحت التحضير (مُعلقة)</div>
                    <div class="kpi-val" style="font-size:19px;color:#92400e;margin-top:4px;">{tot_prep_cnt} أوردر</div>
                    <div style="font-size:11px;color:#b45309;margin-top:4px;">قيمة مؤجلة: {fmt_money(tot_prep_val)}</div>
                </div>
                <div class="kpi-card" style="background:#f9fafb;border-color:#e5e7eb;">
                    <div class="kpi-label" style="color:#374151;">إجمالي ربحك بالتوصيل (الفترة)</div>
                    <div class="kpi-val" style="font-size:19px;color:#314228;margin-top:4px;">{fmt_money(period_owner_profit)}</div>
                    <div style="font-size:11px;color:#6b7280;margin-top:4px;">للمُسلم في الفترة المحددة</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # جدول ملخص المناديب مع زر توريد عهدة لكل مندوب
        if not target_couriers:
            st.info("لا يوجد مناديب مسجلون.")
        else:
            cw_list = [1.5, 0.9, 1.3, 1.3, 1.0, 1.2, 1.3, 1.2]
            ch_list = ["اسم المندوب", "مُسلم (الفترة)", "تحت التحضير", "النقدية المحصلة (المُسلم)", "أجرة المندوب", "الصافي المطلوب للفترة", "إجمالي المتبقي التراكمي", "توريد العهدة"]
            hc = st.columns(cw_list)
            for cw, ht in zip(hc, ch_list):
                cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#172554;">{ht}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            for c in target_couriers:
                st_c = get_courier_stats(data, c["id"], d_from_str, d_to_str)
                rc = st.columns(cw_list)
                rc[0].markdown(f'<strong>{esc(c["name"])}</strong>', unsafe_allow_html=True)
                rc[1].markdown(f'<strong style="color:#065f46;">{st_c["orderCount"]}</strong>', unsafe_allow_html=True)
                rc[2].markdown(
                    f'<span class="pill pill-amber">{st_c["preparingCount"]} ({fmt_money(st_c["preparingTotalValue"])})</span>'
                    if st_c["preparingCount"] > 0 else '<span style="color:#9ca3af;font-size:12px;">0</span>',
                    unsafe_allow_html=True,
                )
                rc[3].markdown(f'<strong>{fmt_money(st_c["cashCollected"])}</strong>', unsafe_allow_html=True)
                rc[4].markdown(f'<strong style="color:#4338ca;">-{fmt_money(st_c["wageEarned"])}</strong>', unsafe_allow_html=True)
                rc[5].markdown(f'<span class="pill pill-blue">{fmt_money(st_c["periodNetRemit"])}</span>', unsafe_allow_html=True)
                rem_p = "pill-amber" if st_c["remainingToRemit"] > 0 else "pill-emerald"
                rc[6].markdown(f'<span class="pill {rem_p}">{fmt_money(st_c["remainingToRemit"])}</span>', unsafe_allow_html=True)
                if rc[7].button("توريد عهدة", key=f"acc_set_c_{c['id']}", type="primary", use_container_width=True):
                    dialog_courier_settlement(data, c["id"], None)
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

        st.markdown("---")
        st.markdown("##### 🕒 سجل توريدات العهد المسجلة للمناديب (إمكانية التعديل والحذف)")
        filt_settles = [s for s in reversed(data["settlements"]) if not sel_cf or s.get("courierId") == sel_cf]
        if not filt_settles:
            st.info("لا توجد توريدات عهد مسجلة للمناديب.")
        else:
            sw = [1.0, 1.4, 1.1, 1.3, 1.0, 1.5, 1.2]
            sh_lbls = ["التاريخ", "المندوب", "المبلغ المورد", "طريقة التوريد", "الحالة", "ملاحظات", "تعديل / حذف"]
            hc = st.columns(sw)
            for cw, ht in zip(hc, sh_lbls):
                cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#172554;">{ht}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            for s in filt_settles:
                is_p = (s.get("status") or "completed") == "pending"
                rc = st.columns(sw)
                rc[0].markdown(f'<span style="font-size:12px;font-weight:600;">{fmt_date_ddmmyyyy(s.get("date"))}</span>', unsafe_allow_html=True)
                rc[1].markdown(f'<strong style="color:#1e3a8a;font-size:12px;">{esc(c_names.get(s.get("courierId"), "مندوب"))}</strong>', unsafe_allow_html=True)
                rc[2].markdown(f'<strong style="color:#047857;">{fmt_money(s.get("amount"))}</strong>', unsafe_allow_html=True)
                rc[3].markdown(f'<span style="font-size:12px;">{esc(s.get("method") or "نقدي (كاش)")}</span>', unsafe_allow_html=True)
                rc[4].markdown('<span class="pill pill-amber">قيد التوريد</span>' if is_p else '<span class="pill pill-emerald">تم التوريد</span>', unsafe_allow_html=True)
                rc[5].markdown(f'<span style="font-size:12px;color:#6b7280;">{esc(s.get("notes") or "-")}</span>', unsafe_allow_html=True)
                with rc[6]:
                    bc1, bc2 = st.columns(2)
                    if bc1.button("✏️", key=f"cs_ed_{s['id']}", help="تعديل التوريد", use_container_width=True):
                        dialog_courier_settlement(data, s.get("courierId"), s["id"])
                    if bc2.button("🗑️", key=f"cs_rm_{s['id']}", help="حذف التوريد", use_container_width=True):
                        dialog_confirm_action(data, "حذف سجل توريد العهدة هذا؟", "delete_courier_settle", {"id": s["id"]})
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

        st.markdown("---")
        cour_lbl = c_names.get(sel_cf, "جميع المناديب") if sel_cf else "جميع المناديب"
        rng_lbl = f"من {fmt_date_ddmmyyyy(d_from_str) if d_from_str else 'البداية'} إلى {fmt_date_ddmmyyyy(d_to_str) if d_to_str else 'الآن'}" if (d_from_str or d_to_str) else "كافة التواريخ"
        st.markdown(f"##### 📋 تفصيل أوردرات المناديب حسب الفلتر المحدد &nbsp; <span style='font-size:12px;color:#6b7280;'>({esc(cour_lbl)} | {esc(rng_lbl)})</span>", unsafe_allow_html=True)

        if not period_orders:
            st.info("لا توجد أوردرات مطابقة للتاريخ أو المندوب المحدد.")
        else:
            ow = [1.0, 1.0, 1.2, 1.4, 1.0, 0.7, 1.1, 1.0, 1.2, 1.1]
            oh = ["رقم الفاتورة", "تاريخ التسليم", "المندوب", "العميل", "الحالة", "الدفع", "إجمالي الفاتورة", "أجرة المندوب", "صافي التوريد للإدارة", "إجراء"]
            hc = st.columns(ow)
            for cw, ht in zip(hc, oh):
                cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{ht}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            for inv in period_orders:
                is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
                c_wage = to_int(inv.get("courierWage") if inv.get("courierWage") is not None else inv.get("deliveryFee"), 0)
                g_tot = to_int(inv.get("grandTotal"), 0)
                net_rem = (g_tot - c_wage) if (not is_prep and inv.get("paymentType") == "cash") else 0

                rc = st.columns(ow)
                rc[0].markdown(f'<strong style="color:#293722;font-size:12px;">{esc(inv["id"])}</strong>', unsafe_allow_html=True)
                rc[1].markdown(f'<span style="font-size:12px;">{fmt_date_ddmmyyyy(inv.get("deliveryDate") or inv.get("date"))}</span>', unsafe_allow_html=True)
                rc[2].markdown(f'<span style="font-size:12px;color:#1e40af;font-weight:600;">{esc(c_names.get(inv.get("courierId"), "-"))}</span>', unsafe_allow_html=True)
                rc[3].markdown(f'<strong style="font-size:12px;">{esc(inv.get("customerName") or "عميل")}</strong>', unsafe_allow_html=True)
                rc[4].markdown('<span class="pill pill-amber">تحت التحضير</span>' if is_prep else '<span class="pill pill-emerald">تم التسليم</span>', unsafe_allow_html=True)
                rc[5].markdown('<span style="font-size:12px;">نقدي</span>' if inv.get("paymentType") == "cash" else '<span style="font-size:12px;">آجل</span>', unsafe_allow_html=True)
                rc[6].markdown(f'<strong style="font-size:12px;">{fmt_money(g_tot)}</strong>', unsafe_allow_html=True)
                rc[7].markdown('<span style="color:#4338ca;font-weight:700;font-size:12px;">معلق</span>' if is_prep else f'<strong style="color:#4338ca;font-size:12px;">{fmt_money(c_wage)}</strong>', unsafe_allow_html=True)
                rc[8].markdown('<strong style="color:#b45309;font-size:12px;">لم يُسلم بعد</strong>' if is_prep else f'<strong style="color:#1e3a8a;font-size:12px;">{fmt_money(net_rem)}</strong>', unsafe_allow_html=True)
                if is_prep:
                    if rc[9].button("تسليم الآن", key=f"per_dlv_{inv['id']}", type="primary", use_container_width=True):
                        inv["orderStatus"] = "delivered"
                        if not inv.get("deliveryDate"):
                            inv["deliveryDate"] = today_iso()
                        save_invoices_only(data["invoices"], data["couriers"])
                        flash_toast(f"تم تسليم الفاتورة {inv['id']} للمندوب وإضافتها لعهدة التحصيل")
                        st.rerun()
                else:
                    if rc[9].button("🖨️ طباعة", key=f"per_pr_{inv['id']}", use_container_width=True):
                        open_print_modal(f"معاينة وطباعة الفاتورة ({inv['id']})", render_invoice_html(data, inv))
                        st.rerun()
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)


def render_people_view(data: dict, role: str):
    col_c, col_cu = st.columns(2)

    with col_c:
        with st.container(border=True):
            h1, h2 = st.columns([2.2, 1.1])
            h1.markdown("#### 🚚 إدارة المناديب")
            if h2.button("➕ مندوب جديد", key="ppl_add_cour", type="primary", use_container_width=True):
                dialog_courier(data, None)

            if not data["couriers"]:
                st.info("لا يوجد مناديب مسجلون.")
            else:
                cw = [1.5, 1.2, 1.6, 1.1]
                hc = st.columns(cw)
                for c_w, h_t in zip(hc, ["الاسم", "الهاتف", "نظام الحساب", "إجراء"]):
                    c_w.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{h_t}</div>', unsafe_allow_html=True)
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

                for c in data["couriers"]:
                    rt = c.get("rateType", "fixed")
                    rv = to_int(c.get("rateVal"), 0)
                    rule_txt = f"ثابت {fmt_money(rv)} / أوردر" if rt == "fixed" else (f"نسبة {rv}%" if rt == "percent" else "متغير حسب المنطقة")
                    rc = st.columns(cw)
                    rc[0].markdown(f'<strong style="font-size:13px;">{esc(c["name"])}</strong>', unsafe_allow_html=True)
                    rc[1].markdown(f'<span style="font-size:12px;color:#4b5563;">{esc(c.get("phone") or "-")}</span>', unsafe_allow_html=True)
                    rc[2].markdown(f'<span style="font-size:12px;font-weight:600;color:#1d4ed8;">{rule_txt}</span>', unsafe_allow_html=True)
                    with rc[3]:
                        b1, b2 = st.columns(2)
                        if b1.button("✏️", key=f"cour_ed_{c['id']}", help="تعديل", use_container_width=True):
                            dialog_courier(data, c["id"])
                        if role == "admin":
                            if b2.button("🗑️", key=f"cour_rm_{c['id']}", help="حذف", use_container_width=True):
                                dialog_confirm_action(data, f"حذف المندوب ({c['name']})؟", "delete_courier", {"id": c["id"]})
                    st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

    with col_cu:
        with st.container(border=True):
            h1, h2 = st.columns([2.2, 1.1])
            h1.markdown("#### 🏪 إدارة العملاء (المطاعم والمحلات)")
            if h2.button("➕ عميل جديد", key="ppl_add_cust", type="primary", use_container_width=True):
                dialog_customer(data, None, select_in_pos=False)

            if not data["customers"]:
                st.info("لا يوجد عملاء مسجلون.")
            else:
                cw = [1.5, 1.5, 1.1, 1.1]
                hc = st.columns(cw)
                for c_w, h_t in zip(hc, ["العميل / المحل", "المنطقة / الهاتف", "مديونية الآجل", "إجراء"]):
                    c_w.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{h_t}</div>', unsafe_allow_html=True)
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

                for cu in data["customers"]:
                    debt = sum(
                        to_int(inv.get("grandTotal"))
                        for inv in data["invoices"]
                        if inv.get("customerId") == cu["id"] and inv.get("paymentType") == "credit"
                    )
                    rc = st.columns(cw)
                    rc[0].markdown(f'<strong style="font-size:13px;">{esc(cu["name"])}</strong>', unsafe_allow_html=True)
                    rc[1].markdown(f'<span style="font-size:12px;color:#4b5563;">{esc(cu.get("area") or "")} - {esc(cu.get("phone") or "")}</span>', unsafe_allow_html=True)
                    rc[2].markdown(
                        f'<span class="pill pill-red">{fmt_money(debt)}</span>' if debt > 0 else '<span style="font-size:12px;color:#9ca3af;">0 ج.م</span>',
                        unsafe_allow_html=True,
                    )
                    with rc[3]:
                        b1, b2 = st.columns(2)
                        if b1.button("✏️", key=f"cust_ed_{cu['id']}", help="تعديل", use_container_width=True):
                            dialog_customer(data, cu["id"], select_in_pos=False)
                        if role == "admin":
                            if b2.button("🗑️", key=f"cust_rm_{cu['id']}", help="حذف", use_container_width=True):
                                dialog_confirm_action(data, f"حذف العميل ({cu['name']})؟", "delete_customer", {"id": cu["id"]})
                    st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)


def render_reports_view(data: dict):
    st.session_state.setdefault("rep_u_from", False)
    st.session_state.setdefault("rep_u_to", False)
    st.session_state.setdefault("rep_d_from", date.today())
    st.session_state.setdefault("rep_d_to", date.today())

    def _reset_rep_dates():
        st.session_state["rep_u_from"] = False
        st.session_state["rep_u_to"] = False

    with st.container(border=True):
        rf1, rf2, rf3, rf4, rf5, rf6 = st.columns([1.2, 1.2, 0.9, 1.2, 1.3, 1.1])
        u_rf = rf1.checkbox("من تاريخ", key="rep_u_from")
        d_rf = rf1.date_input("من", key="rep_d_from", label_visibility="collapsed") if u_rf else None
        u_rt = rf2.checkbox("إلى تاريخ", key="rep_u_to")
        d_rt = rf2.date_input("إلى", key="rep_d_to", label_visibility="collapsed") if u_rt else None
        with rf3:
            st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            st.button("كل الأوقات", key="rep_all_time_btn", on_click=_reset_rep_dates, use_container_width=True)

        f_str = d_rf.isoformat() if d_rf else ""
        t_str = d_rt.isoformat() if d_rt else ""
        rep_invs = [
            inv for inv in data["invoices"]
            if (not f_str or (inv.get("date") or "") >= f_str)
            and (not t_str or (inv.get("date") or "") <= t_str)
        ]

        rep_net_sales = sum(to_int(i.get("netGoodsTotal"), 0) for i in rep_invs)
        rep_deliv_rev = sum(to_int(i.get("deliveryFee"), 0) for i in rep_invs)
        rep_cour_wage = sum(to_int(i.get("courierWage") if i.get("courierWage") is not None else i.get("deliveryFee"), 0) for i in rep_invs)
        rep_profit = sum(to_int(i.get("deliveryProfit"), 0) for i in rep_invs)

        rep_item_rows = []
        for p in data["products"]:
            st_i = get_product_stock_info(data, p["id"])
            sold_p = 0
            rev_p = 0
            for inv in rep_invs:
                for it in inv.get("items", []):
                    if it.get("productId") == p["id"] or it.get("name") == p["name"]:
                        q = to_int(it.get("qty"))
                        sp = to_int(it.get("sellPrice"))
                        sold_p += q
                        rev_p += q * sp
            rep_item_rows.append({
                "الصنف": p["name"],
                "الوحدة": p["unit"],
                "إجمالي الوارد": st_i["totalIn"],
                "المباع (الفترة)": sold_p,
                "المتبقي الحالي": st_i["remaining"],
                "سعر الوحدة": fmt_money(p["sellPrice"]),
                "قيمة المباع (للشريك)": fmt_money(rev_p),
                "قيمة المتبقي بالمخزن": fmt_money(max(0, st_i["remaining"]) * to_int(p["sellPrice"])),
                "_sort": sold_p,
            })
        rep_item_rows.sort(key=lambda x: x["_sort"], reverse=True)
        clean_rows = [{k: v for k, v in r.items() if k != "_sort"} for r in rep_item_rows]
        rep_df = pd.DataFrame(clean_rows)

        with rf4:
            st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            if st.button("⚠️ طباعة النواقص", key="rep_print_low", use_container_width=True):
                rep_html = render_low_stock_report_html(data)
                if not rep_html:
                    st.toast("جميع الأصناف متوفرة حالياً ولا توجد نواقص للطباعة.", icon="ℹ️")
                else:
                    open_print_modal("طباعة كشف النواقص والمنتهي للشريك", rep_html)
                    st.rerun()
        with rf5:
            st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            csv_bytes = rep_df.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="📊 تصدير Excel / CSV",
                data=csv_bytes,
                file_name=f"تقرير_مبيعات_ومخزون_المخللات_{today_iso()}.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with rf6:
            st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            if st.button("🖨️ طباعة التقرير", key="rep_print_full", type="primary", use_container_width=True):
                full_rep_html = render_full_report_html(data, f_str, t_str, rep_net_sales, rep_deliv_rev, rep_cour_wage, rep_profit, clean_rows)
                open_print_modal("معاينة وطباعة التقرير الشامل", full_rep_html)
                st.rerun()

    st.markdown(
        f"""
        <div class="kpi-grid-4">
            <div class="kpi-card">
                <div class="kpi-label">صافي مبيعات البضاعة (للشريك)</div>
                <div class="kpi-val" style="color:#92400e;margin-top:6px;">{fmt_money(rep_net_sales)}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">رسوم التوصيل المحصلة من العملاء</div>
                <div class="kpi-val" style="color:#1d4ed8;margin-top:6px;">{fmt_money(rep_deliv_rev)}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">أجور المناديب الفعلية</div>
                <div class="kpi-val" style="color:#4338ca;margin-top:6px;">{fmt_money(rep_cour_wage)}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">صافي ربحك (هامش التوصيل)</div>
                <div class="kpi-val" style="color:#047857;margin-top:6px;">{fmt_money(rep_profit)}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        st.markdown("#### تقرير حركة الأصناف (الوارد، الصادر المباع، والمتبقي بالمخزن)")
        if not clean_rows:
            st.info("لا توجد بيانات أصناف.")
        else:
            trs = []
            for r in clean_rows:
                trs.append(
                    "<tr>"
                    f"<td style='font-weight:700;color:#1f2937;'>{esc(r['الصنف'])}</td>"
                    f"<td style='font-size:12px;color:#6b7280;'>{esc(r['الوحدة'])}</td>"
                    f"<td style='font-weight:600;'>{r['إجمالي الوارد']}</td>"
                    f"<td style='font-weight:800;color:#1d4ed8;'>{r['المباع (الفترة)']}</td>"
                    f"<td style='font-weight:700;color:#314228;'>{r['المتبقي الحالي']}</td>"
                    f"<td style='font-size:12px;'>{esc(r['سعر الوحدة'])}</td>"
                    f"<td style='font-weight:700;color:#92400e;'>{esc(r['قيمة المباع (للشريك)'])}</td>"
                    f"<td style='font-weight:700;color:#374151;'>{esc(r['قيمة المتبقي بالمخزن'])}</td>"
                    "</tr>"
                )
            st.markdown(
                f"""
                <div class="erp-table-wrap">
                    <table class="erp-table">
                        <thead>
                            <tr>
                                <th>الصنف</th><th>الوحدة</th><th>إجمالي الوارد</th><th>المباع (الفترة)</th>
                                <th>المتبقي الحالي</th><th>سعر الوحدة</th><th>قيمة المباع (للشريك)</th><th>قيمة المتبقي بالمخزن</th>
                            </tr>
                        </thead>
                        <tbody>{"".join(trs)}</tbody>
                    </table>
                </div>
                """,
                unsafe_allow_html=True,
            )


def render_settings_view(data: dict, current_user: dict):
    cfg = data["settings"]
    sc1, sc2 = st.columns(2)

    with sc1:
        with st.container(border=True):
            st.markdown("#### ⚙️ إعدادات المشروع ونموذج الشراكة")
            with st.form("form_settings"):
                pn = st.text_input("اسم المشروع / العلامة التجارية (يظهر في الفواتير)", value=cfg.get("projectName", ""))
                pp1, pp2 = st.columns(2)
                pp = pp1.text_input("رقم هاتف المشروع", value=cfg.get("projectPhone", ""))
                ptn = pp2.text_input("اسم الشريك المورد", value=cfg.get("partnerName", ""))
                pa = st.text_input("عنوان المشروع / المخزن", value=cfg.get("projectAddress", ""))
                st.markdown(
                    """
                    <div class="pos-box-olive" style="font-size:12px;color:#293722;">
                        <div style="font-weight:800;margin-bottom:4px;"><i class="fa-solid fa-circle-info" style="margin-left:5px;"></i>قاعدة المحاسبة المفعلة في النظام:</div>
                        <ul style="margin:0;padding-right:18px;color:#374151;">
                            <li><strong>الشريك المورد:</strong> يستحق 100% من صافي قيمة البضاعة المباعة (بعد خصم العميل).</li>
                            <li><strong>أنت (الإدارة والتوزيع):</strong> تستحق 100% من صافي هامش التوصيل (رسوم توصيل العميل - أجرة المندوب).</li>
                        </ul>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if st.form_submit_button("💾 حفظ الإعدادات", use_container_width=True):
                    data["settings"] = {
                        "projectName": pn.strip() or "البركة للمخللات",
                        "projectPhone": pp.strip(),
                        "partnerName": ptn.strip() or "الشريك المورد",
                        "projectAddress": pa.strip(),
                    }
                    save_settings_only(data["settings"])
                    flash_toast("تم حفظ إعدادات المشروع في Google Sheets بنجاح")
                    st.rerun()

    with sc2:
        with st.container(border=True):
            st.markdown("#### 💾 النسخ الاحتياطي وإدارة البيانات")
            st.caption("يتم حفظ كافة البيانات سحابياً على Google Sheets. يُنصح بتحميل نسخة احتياطية (JSON) بشكل دوري للاحتفاظ بها.")

            st.download_button(
                label="📥 تصدير نسخة احتياطية JSON",
                data=json.dumps(build_export_payload(data), ensure_ascii=False, indent=2),
                file_name=f"نسخة_احتياطية_مشروع_المخللات_{today_iso()}.json",
                mime="application/json",
                use_container_width=True,
            )

            up_file = st.file_uploader("📤 استيراد نسخة احتياطية JSON", type=["json"], key="set_import_json")
            if up_file is not None and st.button("استيراد الآن إلى Google Sheets", key="set_apply_import", type="primary", use_container_width=True):
                try:
                    raw_str = up_file.getvalue().decode("utf-8-sig")
                    imported = normalize_imported_data(json.loads(raw_str), cfg)
                    save_full_app_data(imported)
                    reset_pos_form_state(imported)
                    flash_toast("تم استعادة النسخة الاحتياطية إلى Google Sheets بنجاح!")
                    st.rerun()
                except Exception as ex:
                    st.error(f"خطأ أثناء قراءة الملف: {ex}")

            st.markdown("---")
            st.markdown("<span style='font-size:12px;font-weight:700;color:#b91c1c;'>منطقة تصفير البيانات للبدء الفعلي</span>", unsafe_allow_html=True)
            z1, z2 = st.columns(2)
            if z1.button("🗑️ تصفير كافة البيانات (البدء من الصفر)", key="clear_all_btn", use_container_width=True):
                dialog_confirm_action(data, "هل أنت متأكد من مسح جميع البيانات والبدء بنظام فارغ تماماً؟", "clear_all", {})
            if z2.button("🔄 إعادة تحميل البيانات التجريبية", key="load_demo_btn", use_container_width=True):
                dialog_confirm_action(data, "سيتم استعادة البيانات التجريبية الافتراضية، هل تود المتابعة؟", "load_demo", {})

    with st.container(border=True):
        st.markdown("#### 👥 إدارة حسابات وصلاحيات المستخدمين (Google Sheets)")
        with st.form("add_user_form", clear_on_submit=True):
            u1, u2, u3, u4 = st.columns(4)
            new_u = u1.text_input("اسم المستخدم *")
            new_p = u2.text_input("كلمة المرور *")
            new_n = u3.text_input("الاسم الظاهر *")
            new_r = u4.selectbox("الصلاحية", options=list(ROLE_LABELS.keys()), format_func=lambda x: ROLE_LABELS[x])

            c_map = {"": "غير مرتبط بمندوب"}
            for c in data["couriers"]:
                c_map[c["id"]] = c["name"]
            linked_cid = st.selectbox("ربط بحساب مندوب (في حالة دور المندوب)", options=list(c_map.keys()), format_func=lambda x: c_map.get(x, ""))
            if st.form_submit_button("➕ إضافة مستخدم", use_container_width=True):
                uname_clean = new_u.strip()
                if not uname_clean or not new_p.strip():
                    st.error("يرجى إدخال اسم المستخدم وكلمة المرور.")
                elif any(u["username"] == uname_clean for u in data["users"]):
                    st.error("اسم المستخدم موجود بالفعل، اختر اسماً آخر.")
                else:
                    data["users"].append({
                        "username": uname_clean,
                        "password": new_p.strip(),
                        "name": new_n.strip() or uname_clean,
                        "role": new_r,
                        "courier_id": linked_cid,
                        "dashboard_kpis": "__NONE__",
                    })
                    save_users_only(data["users"])
                    flash_toast("تم إضافة المستخدم بنجاح")
                    st.rerun()

        if data["users"]:
            uw = [1.2, 1.5, 1.8, 1.4, 1.0]
            uh = ["اسم المستخدم", "الاسم الظاهر", "الصلاحية", "المندوب المرتبط", "تعديل / حذف"]
            hc = st.columns(uw)
            for cw, ht in zip(hc, uh):
                cw.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{ht}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            cmap_u = {c["id"]: c["name"] for c in data["couriers"]}
            for u in data["users"]:
                rc = st.columns(uw)
                rc[0].markdown(f'<strong>{esc(u["username"])}</strong>', unsafe_allow_html=True)
                rc[1].markdown(f'<span style="font-size:12px;">{esc(u["name"])}</span>', unsafe_allow_html=True)
                rc[2].markdown(f'<span class="pill pill-olive">{esc(ROLE_LABELS.get(u["role"], u["role"]))}</span>', unsafe_allow_html=True)
                rc[3].markdown(f'<span style="font-size:12px;color:#4b5563;">{esc(cmap_u.get(u.get("courier_id"), u.get("courier_id") or "-"))}</span>', unsafe_allow_html=True)
                with rc[4]:
                    b1, b2 = st.columns(2)
                    if b1.button("✏️", key=f"usr_ed_{u['username']}", help="تعديل المستخدم", use_container_width=True):
                        dialog_edit_user(data, u["username"], current_user)
                    if u["username"] != current_user.get("username"):
                        if b2.button("🗑️", key=f"usr_rm_{u['username']}", help="حذف المستخدم", use_container_width=True):
                            dialog_confirm_action(data, f"حذف المستخدم ({u['username']}) نهائياً؟", "delete_user", {"username": u["username"]})
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

        # الأدمن وحده يحدد المؤشرات المسموح لكل مستخدم برؤيتها.
        st.markdown("#### 🔐 تحديد مؤشرات لوحة القيادة لكل مستخدم")
        if data["users"]:
            usernames = [u["username"] for u in data["users"]]
            target_username = st.selectbox(
                "اختر المستخدم",
                options=usernames,
                format_func=lambda x: next((f"{u.get('name', x)} ({x})" for u in data["users"] if u["username"] == x), x),
                key="admin_dashboard_target_user",
            )
            target_user = next(u for u in data["users"] if u["username"] == target_username)
            dashboard_options = {
                "net_goods": "صافي مبيعات البضاعة للشريك",
                "stock_value": "قيمة المخزون المتبقي",
                "delivery": "إيراد التوصيل وأجور المناديب",
                "delivery_profit": "صافي ربح التوصيل",
                "finance_banner": "ملخص الفصل المالي",
            }
            stored = str(target_user.get("dashboard_kpis") or "").strip()
            default_for_admin = (
                [] if stored == "__NONE__" else
                [x for x in stored.split("|") if x in dashboard_options] if stored else
                list(dashboard_options.keys())
            )
            allowed = st.multiselect(
                "حدد ما يظهر لهذا المستخدم",
                options=list(dashboard_options.keys()),
                default=default_for_admin,
                format_func=lambda x: dashboard_options[x],
                key=f"admin_kpis_{target_username}",
            )
            if st.button("💾 حفظ صلاحيات لوحة القيادة", key="admin_save_dashboard_kpis", type="primary", use_container_width=True):
                target_user["dashboard_kpis"] = "|".join(allowed) if allowed else "__NONE__"
                save_users_only(data["users"])
                st.success(f"تم حفظ مؤشرات العرض للمستخدم {target_username}.")
                st.rerun()
            st.caption("المستخدم لا يستطيع تعديل هذه الاختيارات؛ تغييرها متاح للإدارة فقط.")


def render_courier_portal_view(data: dict, user: dict):
    cid = str(user.get("courier_id", "")).strip()
    if not cid:
        st.warning("هذا الحساب غير مرتبط بمندوب محدد. تواصل مع الإدارة لربط الحساب.")
        return

    st_c = get_courier_stats(data, cid)
    st.markdown(
        f"""
        <div class="kpi-grid-4">
            <div class="kpi-card kpi-emerald">
                <div class="kpi-top">
                    <span class="kpi-label">تحصيل أوردراتي المُسلمة</span>
                    <div class="kpi-icon" style="background:#d1fae5;color:#047857;"><i class="fa-solid fa-money-bill-wave"></i></div>
                </div>
                <div class="kpi-val" style="color:#047857;">{fmt_money(st_c['cashCollected'])}</div>
                <div class="kpi-sub"><span>أوردرات مُسلمة: {st_c['orderCount']}</span><span>تحت التحضير: {st_c['preparingCount']}</span></div>
            </div>
            <div class="kpi-card kpi-blue">
                <div class="kpi-top">
                    <span class="kpi-label">أجرتي المستحقة</span>
                    <div class="kpi-icon" style="background:#e0e7ff;color:#4338ca;"><i class="fa-solid fa-motorcycle"></i></div>
                </div>
                <div class="kpi-val" style="color:#3730a3;">{fmt_money(st_c['wageEarned'])}</div>
            </div>
            <div class="kpi-card kpi-amber">
                <div class="kpi-top">
                    <span class="kpi-label">صافي التوريد المستحق</span>
                    <div class="kpi-icon" style="background:#fef3c7;color:#b45309;"><i class="fa-solid fa-hand-holding-dollar"></i></div>
                </div>
                <div class="kpi-val" style="color:#92400e;">{fmt_money(st_c['periodNetRemit'])}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-top">
                    <span class="kpi-label">المورد فعلياً / المتبقي</span>
                    <div class="kpi-icon" style="background:#dbeafe;color:#1e40af;"><i class="fa-solid fa-scale-balanced"></i></div>
                </div>
                <div class="kpi-val" style="font-size:18px;color:#1e3a8a;">{fmt_money(st_c['remitted'])} / {fmt_money(st_c['remainingToRemit'])}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        st.markdown(f"#### 🚚 أوردراتي وعهدتي — {esc(user['name'])}")
        my_invs = [i for i in reversed(data["invoices"]) if i.get("courierId") == cid]
        if not my_invs:
            st.info("لا توجد أوردرات مسجلة لك حتى الآن.")
        else:
            cw = [1.0, 1.4, 1.1, 1.1, 1.0, 1.1, 1.6, 0.8]
            ch = ["رقم الفاتورة", "العميل", "الهاتف", "تاريخ التسليم", "الحالة", "المطلوب تحصيله", "ملاحظات", "طباعة"]
            hc = st.columns(cw)
            for col_w, h_t in zip(hc, ch):
                col_w.markdown(f'<div style="font-size:11px;font-weight:700;color:#4b5563;">{h_t}</div>', unsafe_allow_html=True)
            st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)

            for inv in my_invs:
                is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
                rc = st.columns(cw)
                rc[0].markdown(f'<strong>{esc(inv["id"])}</strong>', unsafe_allow_html=True)
                rc[1].markdown(f'<strong>{esc(inv.get("customerName") or "-")}</strong>', unsafe_allow_html=True)
                rc[2].markdown(f'<span style="font-size:12px;">{esc(inv.get("customerPhone") or "-")}</span>', unsafe_allow_html=True)
                rc[3].markdown(f'<span style="font-size:12px;">{fmt_date_ddmmyyyy(inv.get("deliveryDate") or inv.get("date"))}</span>', unsafe_allow_html=True)
                rc[4].markdown('<span class="pill pill-amber">تحت التحضير</span>' if is_prep else '<span class="pill pill-emerald">تم التسليم</span>', unsafe_allow_html=True)
                rc[5].markdown(f'<strong style="color:#314228;">{fmt_money(inv.get("grandTotal", 0))}</strong>', unsafe_allow_html=True)
                rc[6].markdown(f'<span style="font-size:12px;color:#6b7280;">{esc(inv.get("notes") or "-")}</span>', unsafe_allow_html=True)
                if rc[7].button("🖨️", key=f"cp_pr_{inv['id']}", help="عرض وطباعة الفاتورة", use_container_width=True):
                    open_print_modal(f"معاينة وطباعة الفاتورة ({inv['id']})", render_invoice_html(data, inv))
                    st.rerun()
                st.markdown('<div class="row-divider"></div>', unsafe_allow_html=True)


# =========================================================
# 10. نقطة الدخول الرئيسية
# =========================================================
def main():
    inject_custom_css()

    toast_payload = st.session_state.pop("flash_toast", None)
    if toast_payload:
        t_icon, t_msg = toast_payload
        st.toast(t_msg, icon=t_icon)

    try:
        data = load_app_data()
    except Exception as ex:
        st.markdown(
            """
            <div class="erp-topbar">
                <h1 class="erp-topbar-title">🫙 نظام إدارة توزيع ومبيعات المخللات</h1>
                <p class="erp-topbar-sub">تعذر تحميل البيانات من Google Sheets</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.error(f"حدث خطأ أثناء الاتصال أو قراءة البيانات: {ex}")
        if st.button("🔄 إعادة المحاولة وتفريغ الكاش", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
        return

    cfg = data["settings"]

    if "auth_user" not in st.session_state:
        login_screen(data["users"], cfg)
        return

    user = st.session_state["auth_user"]
    role = user.get("role", "staff")

    if role == "admin":
        nav_items = [
            ("dashboard", "📊 لوحة القيادة والملخص"),
            ("pos", "🧾 نقطة البيع وإصدار فاتورة"),
            ("invoices", "📋 سجل الفواتير والمبيعات"),
            ("inventory", "📦 المخزون ووارد الشريك"),
            ("accounting", "⚖️ التوريد وتصفية الشريك والمناديب"),
            ("people", "👥 المناديب والعملاء"),
            ("reports", "📈 التقارير الشاملة والتصدير"),
            ("settings", "⚙️ الإعدادات والنسخ الاحتياطي"),
        ]
    elif role == "staff":
        nav_items = [
            ("pos", "🧾 نقطة البيع وإصدار فاتورة"),
            ("invoices", "📋 سجل الفواتير والمبيعات"),
            ("inventory", "📦 المخزون ووارد الشريك"),
            ("people", "👥 المناديب والعملاء"),
        ]
    elif role == "partner":
        nav_items = [
            ("inventory", "📦 المخزون ووارد الشريك"),
            ("accounting", "⚖️ التوريد وتصفية الشريك والمناديب"),
            ("reports", "📈 التقارير الشاملة والتصدير"),
        ]
    else:
        nav_items = [
            ("courier_portal", "🚚 أوردراتي وعهدتي"),
        ]

    allowed_keys = [k for k, _ in nav_items]
    st.session_state.setdefault("active_nav", allowed_keys[0])
    if st.session_state["active_nav"] not in allowed_keys:
        st.session_state["active_nav"] = allowed_keys[0]

    st.session_state.setdefault("pos_cart", [])
    st.session_state["pos_cart"] = _prepare_cart_items(st.session_state["pos_cart"])
    st.session_state.setdefault("editing_invoice_id", None)

    page_titles = {
        "dashboard": "لوحة القيادة والملخص التنفيذي",
        "pos": "نقطة البيع وإصدار فاتورة توزيع",
        "invoices": "سجل الفواتير والمبيعات",
        "inventory": "إدارة المخزون ووارد الشريك",
        "accounting": "التوريد وتصفية حسابات الشريك والمناديب",
        "people": "إدارة المناديب والعملاء",
        "reports": "التقارير الشاملة والتصدير",
        "settings": "الإعدادات والنسخ الاحتياطي",
        "courier_portal": f"أوردراتي وعهدتي — {user['name']}",
    }

    with st.sidebar:
        st.markdown(
            f"""
            <div style="display:flex;align-items:center;gap:12px;padding:6px 4px 14px 4px;border-bottom:1px solid #314228;margin-bottom:12px;">
                <div style="width:42px;height:42px;border-radius:12px;background:#d99834;color:#293722;
                            display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:800;flex-shrink:0;">
                    <i class="fa-solid fa-jar"></i>
                </div>
                <div>
                    <div style="font-size:16px;font-weight:800;color:#ffffff;line-height:1.2;">{esc(cfg.get("projectName", "البركة للمخللات"))}</div>
                    <div style="font-size:11px;color:#a7be99;">إدارة التوزيع والشراكة</div>
                </div>
            </div>
            <div style="background:#314228;padding:10px 12px;border-radius:12px;border-right:4px solid #e2b056;margin-bottom:12px;">
                <div style="font-size:13px;font-weight:700;color:#eccb88;">👤 {esc(user['name'])}</div>
                <div style="font-size:11px;color:#e5ece0;">{esc(ROLE_LABELS.get(role, role))}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        for key_nav, label_nav in nav_items:
            is_curr = st.session_state["active_nav"] == key_nav
            if st.button(
                label_nav,
                key=f"nav_{key_nav}",
                type="primary" if is_curr else "secondary",
                use_container_width=True,
            ):
                st.session_state["active_nav"] = key_nav
                st.rerun()

        st.markdown("---")
        sb_c1, sb_c2 = st.columns(2)
        with sb_c1:
            if st.button("🔄 مزامنة", key="sb_sync_btn", use_container_width=True):
                st.cache_data.clear()
                flash_toast("تمت المزامنة مع Google Sheets", "🔄")
                st.rerun()
        with sb_c2:
            if st.button("🚪 خروج", key="sb_logout_btn", use_container_width=True):
                del st.session_state["auth_user"]
                st.rerun()

        if role == "admin":
            st.download_button(
                label="📥 نسخة JSON",
                data=json.dumps(build_export_payload(data), ensure_ascii=False, indent=2),
                file_name=f"نسخة_احتياطية_مشروع_المخللات_{today_iso()}.json",
                mime="application/json",
                use_container_width=True,
            )
            uploaded_sb = st.file_uploader("📤 استيراد JSON", type=["json"], key="sb_import_json")
            if uploaded_sb is not None and st.button("تطبيق الاستيراد الآن", key="sb_apply_import", use_container_width=True):
                try:
                    raw_txt = uploaded_sb.getvalue().decode("utf-8-sig")
                    imported = normalize_imported_data(json.loads(raw_txt), cfg)
                    save_full_app_data(imported)
                    reset_pos_form_state(imported)
                    flash_toast("تم استيراد النسخة الاحتياطية إلى Google Sheets بنجاح!")
                    st.rerun()
                except Exception as ex:
                    st.error(f"تعذر استيراد الملف: {ex}")

        st.markdown(
            """
            <div style="background:#1f2a19;padding:12px;border-radius:12px;margin-top:12px;font-size:12px;border:1px solid #3a512f;">
                <div style="display:flex;justify-content:space-between;margin-bottom:6px;">
                    <span style="color:#ccd9c3;">حصة الشريك (البضاعة):</span>
                    <strong style="color:#e2b056;">100% صافي</strong>
                </div>
                <div style="display:flex;justify-content:space-between;">
                    <span style="color:#ccd9c3;">ربحك (الإدارة):</span>
                    <strong style="color:#34d399;">صافي التوصيل</strong>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    active_nav = st.session_state["active_nav"]

    # الشريط العلوي (مطابق لـ <header> في HTML)
    top_l, top_r = st.columns([2.6, 1.5])
    with top_l:
        st.markdown(
            f"""
            <div class="erp-topbar">
                <h2 class="erp-topbar-title">{esc(page_titles.get(active_nav, ""))}</h2>
                <p class="erp-topbar-sub">
                    تاريخ اليوم: <strong>{fmt_date_ddmmyyyy(today_iso())}</strong>
                    &nbsp;|&nbsp; الشريك المورد: <strong>{esc(cfg.get("partnerName", "الشريك"))}</strong>
                    &nbsp;|&nbsp; قاعدة البيانات: <span style="color:#047857;font-weight:700;">Google Sheets</span>
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with top_r:
        if role in ("admin", "staff"):
            st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
            q1, q2 = st.columns(2)
            with q1:
                if st.button("➕ فاتورة بيع جديدة", key="top_new_inv", type="primary", use_container_width=True):
                    reset_pos_form_state(data)
                    st.session_state["active_nav"] = "pos"
                    st.rerun()
            with q2:
                if st.button("🚚 استلام بضاعة من الشريك", key="top_supply_btn", use_container_width=True):
                    dialog_supply_voucher(data)

    if active_nav == "dashboard":
        render_dashboard_view(data, user)
    elif active_nav == "pos":
        render_pos_view(data)
    elif active_nav == "invoices":
        render_invoices_view(data, role)
    elif active_nav == "inventory":
        render_inventory_view(data, role)
    elif active_nav == "accounting":
        render_accounting_view(data, role)
    elif active_nav == "people":
        render_people_view(data, role)
    elif active_nav == "reports":
        render_reports_view(data)
    elif active_nav == "settings":
        render_settings_view(data, user)
    elif active_nav == "courier_portal":
        render_courier_portal_view(data, user)

    pending_print = st.session_state.pop("pending_print_modal", None)
    if pending_print:
        dialog_print_preview(pending_print["title"], pending_print["html"])


if __name__ == "__main__":
    main()
