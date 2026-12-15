import json
import uuid
from datetime import date, datetime, timedelta
import pandas as pd
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials

st.set_page_config(
    page_title="نظام إدارة توزيع ومبيعات المخللات",
    page_icon="🫙",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;500;600;700;800&display=swap');

        html, body, .stApp {
            direction: rtl;
            text-align: right;
            font-family: 'Cairo', sans-serif;
            background-color: #f6f8f5;
            color: #1f2937;
        }

        [data-testid="stSidebar"] {
            background-color: #293722 !important;
            color: #ffffff !important;
        }
        [data-testid="stSidebar"] * {
            color: #f4f7f2;
        }
        [data-testid="stSidebar"] .stButton button {
            background-color: #3a512f !important;
            color: #ffffff !important;
            border: 1px solid #49663a !important;
            border-radius: 10px !important;
            font-weight: 700 !important;
        }
        [data-testid="stSidebar"] .stButton button:hover {
            background-color: #49663a !important;
            border-color: #e2b056 !important;
        }

        div[data-testid="stMetricValue"] {
            font-variant-numeric: tabular-nums;
            font-weight: 800;
        }
        table {
            direction: rtl;
            text-align: right;
        }
        th, td {
            text-align: right !important;
        }

        .brand-header {
            background: linear-gradient(135deg, #293722 0%, #3a512f 65%, #49663a 100%);
            color: #ffffff;
            padding: 18px 22px;
            border-radius: 18px;
            border-right: 6px solid #e2b056;
            margin-bottom: 16px;
            box-shadow: 0 4px 14px rgba(41, 55, 34, 0.14);
        }
        .brand-header h1 {
            margin: 0;
            font-size: 22px;
            font-weight: 800;
            color: #ffffff;
        }
        .brand-header p {
            margin: 4px 0 0 0;
            font-size: 13px;
            color: #e5ece0;
        }

        .finance-banner {
            background: linear-gradient(90deg, #293722 0%, #3a512f 100%);
            color: #ffffff;
            padding: 16px 20px;
            border-radius: 16px;
            margin: 12px 0 18px 0;
            border: 1px solid #49663a;
        }

        .printable-sheet {
            background: #ffffff;
            border: 1px solid #cbd5e1;
            border-radius: 14px;
            padding: 20px;
            color: #111827;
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
    "users": ["username", "password", "name", "role", "courier_id"],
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


# =========================================================
# 1. الاتصال بـ Google Sheets وإدارة الجداول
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
# 2. طبقة التوافق بين Google Sheets وهيكل البيانات الموحد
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
# 3. دوال الحسابات والمنطق التجاري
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
            f'<td style="padding:8px;border:1px solid #cbd5e1;font-weight:700;">{item.get("name", "")}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;">{item.get("unit", "")}</td>'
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
    notes_html = f"<div>ملاحظات: <strong>{inv.get('notes')}</strong></div>" if inv.get("notes") else ""

    return "".join([
        '<div class="printable-sheet" dir="rtl">',
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:3px solid #3a512f;padding-bottom:12px;margin-bottom:16px;">',
        "<div>",
        f'<h2 style="margin:0;color:#293722;font-size:22px;font-weight:800;">{cfg.get("projectName", "البركة للمخللات")}</h2>',
        f'<div style="font-size:12px;color:#4b5563;margin-top:4px;">{cfg.get("projectAddress", "")}</div>',
        f'<div style="font-size:12px;color:#4b5563;">هاتف: {cfg.get("projectPhone", "")}</div>',
        "</div>",
        '<div style="text-align:left;font-size:12px;color:#1f2937;">',
        '<span style="background:#e5ece0;color:#293722;padding:4px 10px;border-radius:8px;font-weight:800;display:inline-block;margin-bottom:6px;">فاتورة مبيعات وتوزيع</span>',
        f"<div>رقم الفاتورة: <strong>{inv.get('id')}</strong></div>",
        f"<div>تاريخ الفاتورة: <strong>{fmt_date_ddmmyyyy(inv.get('date'))}</strong></div>",
        f"<div>تاريخ التسليم: <strong>{fmt_date_ddmmyyyy(inv.get('deliveryDate') or inv.get('date'))}</strong></div>",
        f"<div>الدفع: <strong>{pay_label}</strong></div>",
        "</div>",
        "</div>",
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px;margin-bottom:16px;font-size:12px;">',
        "<div>",
        '<div style="color:#64748b;margin-bottom:3px;">بيانات العميل:</div>',
        f'<div style="font-weight:800;font-size:14px;color:#111827;">{cust_name}</div>',
        f'<div style="color:#4b5563;">الهاتف: {cust_phone}</div>',
        f'<div style="color:#4b5563;">العنوان: {cust_address}</div>',
        "</div>",
        '<div style="border-right:1px solid #e2e8f0;padding-right:12px;">',
        '<div style="color:#64748b;margin-bottom:3px;">بيانات التوصيل:</div>',
        f'<div style="font-weight:800;font-size:14px;color:#111827;">مندوب التوصيل: {cour["name"] if cour else "-"}</div>',
        f'<div style="color:#4b5563;">حالة الأوردر: <strong>{status_label}</strong></div>',
        notes_html,
        "</div>",
        "</div>",
        '<table style="width:100%;border-collapse:collapse;font-size:12px;margin-bottom:16px;">',
        "<thead>",
        '<tr style="background:#3a512f;color:#ffffff;">',
        '<th style="padding:8px;border:1px solid #3a512f;text-align:center;">#</th>',
        '<th style="padding:8px;border:1px solid #3a512f;">الصنف</th>',
        '<th style="padding:8px;border:1px solid #3a512f;text-align:center;">الوحدة</th>',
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
        "</div>",
    ])


# =========================================================
# 4. شاشة تسجيل الدخول والصلاحيات (من شيت users)
# =========================================================
def login_screen(users_list: list, cfg: dict):
    st.markdown(
        f"""
        <div class="brand-header">
            <h1>🫙 {cfg.get("projectName", "البركة للمخللات")}</h1>
            <p>نظام إدارة التوزيع والمبيعات والشراكة — تسجيل الدخول إلى النظام</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.caption("أدخل بيانات حسابك للوصول إلى الشاشات والصلاحيات الخاصة بقسمك فقط.")

    with st.form("login_form"):
        username = st.text_input("اسم المستخدم").strip()
        password = st.text_input("كلمة المرور", type="password").strip()
        submitted = st.form_submit_button("دخول", use_container_width=True)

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


def build_export_payload(data: dict) -> dict:
    return {
        "settings": data["settings"],
        "products": [
            {k: v for k, v in p.items() if not k.startswith("_")}
            for p in data["products"]
        ],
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
    }


def main():
    try:
        data = load_app_data()
    except Exception as ex:
        st.markdown(
            """
            <div class="brand-header">
                <h1>🫙 نظام إدارة توزيع ومبيعات المخللات</h1>
                <p>تعذر تحميل البيانات من Google Sheets</p>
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
    st.session_state.setdefault("print_doc_html", None)
    st.session_state.setdefault("print_doc_title", "")

    with st.sidebar:
        st.markdown(
            f"""
            <div style="background:#314228;padding:14px;border-radius:14px;border-right:4px solid #e2b056;margin-bottom:12px;">
                <div style="font-size:16px;font-weight:800;color:#ffffff;">🫙 {cfg.get("projectName", "البركة للمخللات")}</div>
                <div style="font-size:11px;color:#ccd9c3;margin-top:2px;">إدارة التوزيع والشراكة (Google Sheets)</div>
                <hr style="border-color:#49663a;margin:8px 0;">
                <div style="font-size:13px;font-weight:700;color:#eccb88;">👤 {user['name']}</div>
                <div style="font-size:11px;color:#e5ece0;">{ROLE_LABELS.get(role, role)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        for key_nav, label_nav in nav_items:
            is_curr = st.session_state["active_nav"] == key_nav
            prefix = "▸ " if is_curr else ""
            if st.button(f"{prefix}{label_nav}", key=f"nav_{key_nav}", use_container_width=True):
                st.session_state["active_nav"] = key_nav
                st.rerun()

        st.markdown("---")
        sb_c1, sb_c2 = st.columns(2)
        with sb_c1:
            if st.button("🔄 مزامنة", key="sb_sync_btn", use_container_width=True):
                st.cache_data.clear()
                st.rerun()
        with sb_c2:
            if st.button("🚪 خروج", key="sb_logout_btn", use_container_width=True):
                del st.session_state["auth_user"]
                st.rerun()

        if role == "admin":
            st.download_button(
                label="📥 تحميل نسخة JSON",
                data=json.dumps(build_export_payload(data), ensure_ascii=False, indent=2),
                file_name=f"نسخة_احتياطية_مشروع_المخللات_{today_iso()}.json",
                mime="application/json",
                use_container_width=True,
            )
            uploaded_sb = st.file_uploader("📤 استيراد نسخة JSON", type=["json"], key="sb_import_json")
            if uploaded_sb is not None:
                if st.button("تطبيق الاستيراد الآن", key="sb_apply_import", use_container_width=True):
                    try:
                        raw_txt = uploaded_sb.getvalue().decode("utf-8-sig")
                        imported = normalize_imported_data(json.loads(raw_txt), cfg)
                        st.session_state["pos_cart"] = []
                        st.session_state["editing_invoice_id"] = None
                        save_full_app_data(imported)
                        st.success("تم استيراد النسخة الاحتياطية إلى Google Sheets بنجاح!")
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

    top_l, top_r = st.columns([3, 1.4])
    with top_l:
        st.markdown(
            f"""
            <div class="brand-header">
                <h1>🫙 {cfg.get("projectName", "البركة للمخللات")} — نظام إدارة التوزيع والمبيعات</h1>
                <p>تاريخ اليوم: {fmt_date_ddmmyyyy(today_iso())} &nbsp;|&nbsp; الشريك المورد: <strong>{cfg.get("partnerName", "الشريك")}</strong> &nbsp;|&nbsp; قاعدة البيانات: Google Sheets</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with top_r:
        if role in ("admin", "staff"):
            q1, q2 = st.columns(2)
            with q1:
                if st.button("➕ فاتورة بيع جديدة", key="top_new_inv", use_container_width=True):
                    st.session_state["editing_invoice_id"] = None
                    st.session_state["pos_cart"] = []
                    st.session_state.pop("pos_last_cour_id", None)
                    st.session_state["active_nav"] = "pos"
                    st.rerun()
            with q2:
                if st.button("🚚 استلام وارد", key="top_supply_btn", use_container_width=True):
                    st.session_state["active_nav"] = "inventory"
                    st.rerun()

    if st.session_state.get("print_doc_html"):
        with st.container(border=True):
            st.markdown(f"### 🖨️ {st.session_state.get('print_doc_title', 'معاينة المستند قبل الطباعة')}")
            st.markdown(st.session_state["print_doc_html"], unsafe_allow_html=True)
            pc1, pc2, _ = st.columns([1.2, 1.2, 3])
            with pc1:
                st.components.v1.html(
                    """
                    <button onclick="window.parent.print()" style="background:#3a512f;color:#fff;border:none;padding:9px 16px;border-radius:10px;font-family:Cairo,sans-serif;font-weight:700;cursor:pointer;width:100%;">
                        🖨️ طباعة الآن
                    </button>
                    """,
                    height=48,
                )
            with pc2:
                if st.button("إغلاق المعاينة", key="close_print_doc_btn", use_container_width=True):
                    st.session_state["print_doc_html"] = None
                    st.rerun()

    active_nav = st.session_state["active_nav"]

    # =========================================================
    # 1. لوحة القيادة والملخص
    # =========================================================
    if active_nav == "dashboard":
        stats = get_financial_summary(data)

        c1, c2, c3, c4 = st.columns(4)
        c1.metric(
            "صافي مبيعات البضاعة (للشريك)",
            fmt_money(stats["netGoodsSales"]),
            f"المتبقي للشريك: {fmt_money(stats['partnerRemainingDue'])}",
        )
        c2.metric(
            "قيمة المخزون المتبقي (بضاعة الشريك)",
            fmt_money(stats["invSellValue"]),
            f"فواتير الآجل: {fmt_money(stats['creditSales'])} | الفواتير: {len(data['invoices'])}",
        )
        c3.metric(
            "إيراد التوصيل وأجور المناديب",
            fmt_money(stats["totalDeliveryRev"]),
            f"أجور المناديب (للمُسلم): {fmt_money(stats['totalCourierWages'])}",
        )
        c4.metric(
            "صافي ربحك (هامش التوصيل)",
            fmt_money(stats["totalOwnerDeliveryProfit"]),
            "رسوم توصيل العملاء - أجور المناديب",
        )

        st.markdown(
            f"""
            <div class="finance-banner">
                <div style="font-weight:800;color:#e2b056;font-size:15px;margin-bottom:4px;">
                    🛡️ ملخص الفصل المالي (البضاعة للشريك والتوصيل لك)
                </div>
                <div style="font-size:12px;color:#e5ece0;margin-bottom:10px;">
                    100% من صافي قيمة البضاعة المباعة (بعد خصم العميل) تذهب للشريك، وربحك الصافي هو الفرق بين رسوم توصيل العميل وأجرة المندوب.
                </div>
                <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;text-align:center;">
                    <div style="background:rgba(255,255,255,0.1);padding:8px;border-radius:10px;">
                        <div style="font-size:11px;color:#ccd9c3;">حق الشريك (بضاعة مباعة)</div>
                        <div style="font-weight:800;color:#eccb88;font-size:14px;">{fmt_money(stats["partnerTotalEarned"])}</div>
                    </div>
                    <div style="background:rgba(255,255,255,0.1);padding:8px;border-radius:10px;">
                        <div style="font-size:11px;color:#ccd9c3;">ربحك الصافي (التوصيل)</div>
                        <div style="font-weight:800;color:#34d399;font-size:14px;">{fmt_money(stats["totalOwnerDeliveryProfit"])}</div>
                    </div>
                    <div style="background:rgba(255,255,255,0.1);padding:8px;border-radius:10px;">
                        <div style="font-size:11px;color:#ccd9c3;">عهدة المناديب (المُسلم)</div>
                        <div style="font-weight:800;color:#7dd3fc;font-size:14px;">{fmt_money(stats["totalCourierCustodyRemaining"])}</div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        ch_col, low_col = st.columns([2, 1])
        with ch_col:
            st.markdown("### 📊 تحليل مبيعات الأصناف")
            chart_df = pd.DataFrame({
                "الصنف": [p["name"] for p in data["products"]],
                "قيمة المبيعات (ج.م)": [
                    sum(
                        to_int(item.get("qty")) * to_int(item.get("sellPrice"))
                        for inv in data["invoices"]
                        for item in inv.get("items", [])
                        if item.get("productId") == p["id"] or item.get("name") == p["name"]
                    )
                    for p in data["products"]
                ],
            })
            if not chart_df.empty:
                st.bar_chart(chart_df.set_index("الصنف"), height=260)
            else:
                st.info("لا توجد بيانات مبيعات بعد.")

        with low_col:
            lc1, lc2 = st.columns([2, 1])
            with lc1:
                st.markdown("### ⚠️ نواقص المخزون والمنتهي")
            with lc2:
                if st.button("🖨️ طباعة النواقص", key="dash_print_low", use_container_width=True):
                    shortage = [
                        {**p, **get_product_stock_info(data, p["id"])}
                        for p in data["products"]
                        if get_product_stock_info(data, p["id"])["remaining"] <= to_int(p.get("minStock"), 5)
                    ]
                    if shortage:
                        rows_s = "".join(
                            f"<tr><td style='padding:8px;border:1px solid #cbd5e1;'>{i+1}</td><td style='padding:8px;border:1px solid #cbd5e1;'><b>{x['name']}</b></td><td style='padding:8px;border:1px solid #cbd5e1;'>{x['unit']}</td><td style='padding:8px;border:1px solid #cbd5e1;'>{x['totalOut']}</td><td style='padding:8px;border:1px solid #cbd5e1;'><b>{x['remaining']}</b></td><td style='padding:8px;border:1px solid #cbd5e1;'>{max(to_int(x.get('minStock'),5)*2 - x['remaining'], 5)}</td></tr>"
                            for i, x in enumerate(shortage)
                        )
                        st.session_state["print_doc_title"] = "كشف النواقص والمنتهي للشريك"
                        st.session_state["print_doc_html"] = (
                            f'<div class="printable-sheet" dir="rtl"><h2>{cfg["projectName"]} — كشف نواقص عاجل</h2>'
                            f'<p>إلى: <b>{cfg["partnerName"]}</b> | التاريخ: <b>{fmt_date_ddmmyyyy(today_iso())}</b></p>'
                            f'<table style="width:100%;border-collapse:collapse;"><thead><tr style="background:#3a512f;color:#fff;"><th style="padding:8px;">#</th><th style="padding:8px;">الصنف</th><th style="padding:8px;">الوحدة</th><th style="padding:8px;">المباع</th><th style="padding:8px;">المتبقي</th><th style="padding:8px;">المقترح توريده</th></tr></thead><tbody>{rows_s}</tbody></table></div>'
                        )
                        st.rerun()

            low_items = [
                p for p in data["products"]
                if get_product_stock_info(data, p["id"])["remaining"] <= to_int(p.get("minStock"), 5)
            ]
            if not low_items:
                st.success("جميع الأصناف متوفرة بكميات آمنة.")
            else:
                for p in low_items:
                    rem = get_product_stock_info(data, p["id"])["remaining"]
                    if rem <= 0:
                        st.error(f"**{p['name']}** ({p['unit']}) — منتهي (0)")
                    else:
                        st.warning(f"**{p['name']}** ({p['unit']}) — متبقي: **{rem}** (حد التنبيه: {p['minStock']})")

        st.markdown("### 🧾 أحدث فواتير التوزيع")
        recent_inv = list(reversed(data["invoices"]))[:5]
        if not recent_inv:
            st.info("لا توجد فواتير مسجلة حتى الآن.")
        else:
            rec_rows = []
            for inv in recent_inv:
                cour = next((c for c in data["couriers"] if c["id"] == inv.get("courierId")), None)
                is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
                rec_rows.append({
                    "رقم الفاتورة": inv.get("id"),
                    "تاريخ التسليم": fmt_date_ddmmyyyy(inv.get("deliveryDate") or inv.get("date")),
                    "العميل": inv.get("customerName") or "عميل",
                    "المندوب": cour["name"] if cour else "-",
                    "حالة الأوردر": "تحت التحضير" if is_prep else "تم التسليم",
                    "صافي البضاعة (للشريك)": fmt_money(inv.get("netGoodsTotal", 0)),
                    "ربحك بالتوصيل": f"+{fmt_money(inv.get('deliveryProfit', 0))}",
                })
            st.dataframe(pd.DataFrame(rec_rows), use_container_width=True, hide_index=True)

    # =========================================================
    # 2. نقطة البيع وإصدار/تعديل الفاتورة
    # =========================================================
    elif active_nav == "pos":
        edit_id = st.session_state.get("editing_invoice_id")
        editing_inv = next((i for i in data["invoices"] if i["id"] == edit_id), None) if edit_id else None

        if editing_inv:
            eb1, eb2 = st.columns([3, 1])
            with eb1:
                st.warning(f"✏️ وضع تعديل الفاتورة: **{editing_inv['id']}** — يمكنك تعديل البيانات والأصناف والخصم والتوصيل مع ضبط المخزون تلقائياً.")
            with eb2:
                if st.button("إلغاء التعديل", key="cancel_edit_inv_btn", use_container_width=True):
                    st.session_state["editing_invoice_id"] = None
                    st.session_state["pos_cart"] = []
                    st.session_state.pop("pos_last_cour_id", None)
                    st.rerun()

        pos_l, pos_r = st.columns([2.1, 1])

        with pos_l:
            st.subheader(f"تعديل الفاتورة ({editing_inv['id']})" if editing_inv else "إنشاء فاتورة بيع وتوزيع جديدة")
            st.caption(f"رقم الفاتورة: **{editing_inv['id'] if editing_inv else next_invoice_code(data['invoices'])}**")

            cust_map = {c["id"]: c for c in data["customers"]}
            cust_keys = [""] + list(cust_map.keys())
            default_cust_idx = 0
            if editing_inv and editing_inv.get("customerId") in cust_map:
                default_cust_idx = cust_keys.index(editing_inv["customerId"])
            elif cust_map:
                default_cust_idx = 1

            r1_1, r1_2 = st.columns(2)
            sel_cust_id = r1_1.selectbox(
                "اختيار عميل مسجل",
                options=cust_keys,
                index=default_cust_idx,
                format_func=lambda k: "-- عميل مباشر --" if k == "" else f"{cust_map[k]['name']} ({cust_map[k].get('area', '')})",
                key="pos_cust_select",
            )

            cour_map = {c["id"]: c for c in data["couriers"]}
            cour_keys = [""] + list(cour_map.keys())
            default_cour_idx = 0
            if editing_inv and editing_inv.get("courierId") in cour_map:
                default_cour_idx = cour_keys.index(editing_inv["courierId"])
            elif cour_map:
                default_cour_idx = 1

            sel_cour_id = r1_2.selectbox(
                "مندوب التوصيل *",
                options=cour_keys,
                index=default_cour_idx,
                format_func=lambda k: "-- بدون مندوب --" if k == "" else cour_map[k]["name"],
                key="pos_cour_select",
            )

            if not editing_inv and st.session_state.get("pos_last_cour_id") != sel_cour_id:
                st.session_state["pos_last_cour_id"] = sel_cour_id
                if sel_cour_id in cour_map:
                    st.session_state["pos_dfee_in"] = max(0, to_int(cour_map[sel_cour_id].get("defaultClientFee"), 0))
                    st.session_state["pos_cwage_in"] = max(0, to_int(cour_map[sel_cour_id].get("rateVal"), 0))
                else:
                    st.session_state["pos_dfee_in"] = 0
                    st.session_state["pos_cwage_in"] = 0

            def_cname = editing_inv.get("customerName", "") if editing_inv else (cust_map[sel_cust_id]["name"] if sel_cust_id in cust_map else "")
            def_cphone = editing_inv.get("customerPhone", "") if editing_inv else (cust_map[sel_cust_id].get("phone", "") if sel_cust_id in cust_map else "")

            r2_1, r2_2 = st.columns(2)
            cust_name_val = r2_1.text_input("اسم العميل على الفاتورة *", value=def_cname, key="pos_cust_name_in")
            cust_phone_val = r2_2.text_input("رقم هاتف العميل", value=def_cphone, key="pos_cust_phone_in")

            r3_1, r3_2, r3_3, r3_4 = st.columns(4)
            inv_date_val = r3_1.date_input(
                "تاريخ تحرير الفاتورة",
                value=date.fromisoformat(str(editing_inv["date"])[:10]) if editing_inv and editing_inv.get("date") else date.today(),
                key="pos_inv_date_in",
            )
            deliv_date_val = r3_2.date_input(
                "تاريخ التسليم للمندوب / العميل *",
                value=date.fromisoformat(str(editing_inv.get("deliveryDate") or editing_inv.get("date"))[:10]) if editing_inv else inv_date_val,
                key="pos_deliv_date_in",
            )
            order_status_val = r3_3.selectbox(
                "حالة الأوردر وعهدة المندوب *",
                options=["delivered", "under_prep"],
                index=0 if (not editing_inv or normalize_order_status(editing_inv.get("orderStatus")) == "delivered") else 1,
                format_func=lambda s: "تم التسليم للمندوب (مستحق التحصيل)" if s == "delivered" else "تحت التحضير (لم يستلمه المندوب بعد)",
                key="pos_status_in",
            )
            pay_type_val = r3_4.selectbox(
                "طريقة الدفع",
                options=["cash", "credit"],
                index=0 if (not editing_inv or editing_inv.get("paymentType") == "cash") else 1,
                format_func=lambda p: "نقدي (تحصيل فوري مع المندوب)" if p == "cash" else "آجل (مديونية على العميل)",
                key="pos_pay_in",
            )

            st.markdown("#### إضافة أصناف للفاتورة")
            if not data["products"]:
                st.warning("أضف أصنافاً من قسم المخزون أولاً.")
            else:
                prod_map = {p["id"]: p for p in data["products"]}
                p_keys = list(prod_map.keys())
                pa1, pa2, pa3, pa4 = st.columns([3, 1, 1.2, 1])
                sel_pid = pa1.selectbox(
                    "الصنف (المتاح بالمخزن)",
                    options=p_keys,
                    format_func=lambda pid: f"{prod_map[pid]['name']} ({prod_map[pid]['unit']}) — المتاح: {get_product_stock_info(data, pid, edit_id)['remaining']}",
                    key="pos_add_pid",
                )
                add_qty = pa2.number_input("الكمية", min_value=1, value=1, step=1, key="pos_add_qty")
                add_price = pa3.number_input(
                    "سعر الصنف",
                    min_value=0,
                    value=to_int(prod_map[sel_pid].get("sellPrice"), 0),
                    step=1,
                    key="pos_add_price",
                )
                with pa4:
                    st.markdown("<br>", unsafe_allow_html=True)
                    if st.button("➕ إضافة", key="pos_add_item_btn", use_container_width=True):
                        avail = get_product_stock_info(data, sel_pid, edit_id)["remaining"]
                        existing_line = next((x for x in st.session_state["pos_cart"] if x["productId"] == sel_pid), None)
                        req_total = to_int(add_qty) + (to_int(existing_line["qty"]) if existing_line else 0)
                        if req_total > avail:
                            st.error(f"الكمية المطلوبة ({req_total}) تتجاوز المتاح بالمخزن ({avail})!")
                        else:
                            if existing_line:
                                existing_line["qty"] = to_int(existing_line["qty"]) + to_int(add_qty)
                                existing_line["sellPrice"] = to_int(add_price)
                            else:
                                st.session_state["pos_cart"].append({
                                    "line_id": uid("LINE"),
                                    "productId": prod_map[sel_pid]["id"],
                                    "name": prod_map[sel_pid]["name"],
                                    "unit": prod_map[sel_pid]["unit"],
                                    "qty": to_int(add_qty),
                                    "sellPrice": to_int(add_price),
                                })
                            st.rerun()

            st.markdown("#### أصناف الفاتورة الحالية")
            cart = st.session_state["pos_cart"]
            if not cart:
                st.info("لم يتم إضافة أصناف للفاتورة بعد.")
            else:
                for item in list(cart):
                    lid = item["line_id"]
                    cc1, cc2, cc3, cc4, cc5 = st.columns([2.8, 1, 1.2, 1.3, 0.7])
                    cc1.write(f"**{item['name']}** ({item['unit']})")
                    new_q = cc2.number_input("الكمية", min_value=1, value=to_int(item["qty"], 1), step=1, key=f"cart_q_{lid}")
                    new_p = cc3.number_input("السعر", min_value=0, value=to_int(item["sellPrice"], 0), step=1, key=f"cart_p_{lid}")
                    cc4.write(f"**{fmt_money(to_int(new_q) * to_int(new_p))}**")
                    with cc5:
                        if st.button("🗑️", key=f"cart_del_{lid}"):
                            st.session_state["pos_cart"] = [x for x in st.session_state["pos_cart"] if x["line_id"] != lid]
                            st.rerun()

                    avail_item = get_product_stock_info(data, item["productId"], edit_id)["remaining"]
                    if to_int(new_q) > avail_item:
                        st.warning(f"الحد الأقصى المتاح للصنف ({item['name']}) هو {avail_item}.")
                    else:
                        item["qty"] = to_int(new_q)
                        item["sellPrice"] = to_int(new_p)

            notes_val = st.text_input(
                "ملاحظات على الفاتورة (اختياري)",
                value=editing_inv.get("notes", "") if editing_inv else "",
                key="pos_notes_in",
            )

        with pos_r:
            st.subheader("🧮 التفصيل المالي وفصل الذمم")
            def_disc = to_int(editing_inv.get("discount"), 0) if editing_inv else 0
            def_dfee = (
                to_int(editing_inv.get("deliveryFee"), 0)
                if editing_inv
                else (to_int(cour_map[sel_cour_id].get("defaultClientFee"), 0) if sel_cour_id in cour_map else 0)
            )
            def_cwage = (
                to_int(editing_inv.get("courierWage"), def_dfee)
                if editing_inv
                else (to_int(cour_map[sel_cour_id].get("rateVal"), 0) if sel_cour_id in cour_map else 0)
            )

            st.session_state.setdefault("pos_dfee_in", def_dfee)
            st.session_state.setdefault("pos_cwage_in", def_cwage)

            discount_val = st.number_input("خصم للعميل (ج.م) — يُخصم من البضاعة", min_value=0, value=def_disc, step=1, key="pos_disc_in")
            delivery_fee_val = st.number_input("توصيل للعميل (فاتورة)", min_value=0, step=1, key="pos_dfee_in")
            courier_wage_val = st.number_input("أجرة المندوب الفعلية", min_value=0, step=1, key="pos_cwage_in")

            goods_subtotal = sum(to_int(x["qty"]) * to_int(x["sellPrice"]) for x in st.session_state["pos_cart"])
            applied_discount = min(goods_subtotal, to_int(discount_val))
            net_goods_total = goods_subtotal - applied_discount
            d_fee = to_int(delivery_fee_val)
            c_wage = to_int(courier_wage_val)
            delivery_profit = d_fee - c_wage
            grand_total = net_goods_total + d_fee

            st.markdown(f"- إجمالي البضاعة قبل الخصم: **{fmt_money(goods_subtotal)}**")
            st.markdown(f"- خصم العميل: **-{fmt_money(applied_discount)}**")
            st.markdown(f"- رسوم التوصيل للعميل: **+{fmt_money(d_fee)}**")
            st.markdown(f"### المطلوب تحصيله من العميل: `{fmt_money(grand_total)}`")

            st.markdown("#### 🔒 توزيع المستحقات الداخلي (لا يظهر للعميل)")
            st.markdown(f"- مستحق الشريك (100% صافي البضاعة): **{fmt_money(net_goods_total)}**")
            st.markdown(f"- مستحق المندوب (أجرة التوصيل): **{fmt_money(c_wage)}**")
            st.markdown(f"- صافي ربحك (هامش التوصيل): **{fmt_money(delivery_profit)}**")

            if st.button("💾 حفظ الفاتورة", key="pos_save_only_btn", type="primary", use_container_width=True):
                if not st.session_state["pos_cart"]:
                    st.error("لا يمكن حفظ فاتورة فارغة! أضف صنفاً واحداً على الأقل.")
                elif not cust_name_val.strip():
                    st.error("يرجى إدخال اسم العميل على الفاتورة أولاً.")
                else:
                    stock_ok = True
                    for item in st.session_state["pos_cart"]:
                        avail = get_product_stock_info(data, item["productId"], edit_id)["remaining"]
                        if to_int(item["qty"]) > avail:
                            st.error(f"كمية ({item['name']}) المطلوبة ({item['qty']}) أكبر من المتاح ({avail})!")
                            stock_ok = False
                            break
                    if stock_ok:
                        new_code = editing_inv["id"] if editing_inv else next_invoice_code(data["invoices"])
                        record = {
                            "id": new_code,
                            "_sheetId": editing_inv.get("_sheetId") if editing_inv else new_code,
                            "date": inv_date_val.isoformat(),
                            "deliveryDate": deliv_date_val.isoformat(),
                            "orderStatus": normalize_order_status(order_status_val),
                            "customerId": sel_cust_id,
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
                        else:
                            data["invoices"].append(record)

                        save_invoices_only(data["invoices"], data["couriers"])
                        st.session_state["editing_invoice_id"] = None
                        st.session_state["pos_cart"] = []
                        st.session_state.pop("pos_last_cour_id", None)
                        st.session_state["print_doc_title"] = f"معاينة وطباعة الفاتورة ({record['id']})"
                        st.session_state["print_doc_html"] = render_invoice_html(data, record)
                        st.success(f"تم حفظ الفاتورة {record['id']} في Google Sheets بنجاح!")
                        st.rerun()

    # =========================================================
    # 3. سجل الفواتير والمبيعات
    # =========================================================
    elif active_nav == "invoices":
        st.subheader("سجل الفواتير والمبيعات")
        f1, f2, f3, f4 = st.columns(4)
        q_txt = f1.text_input("بحث برقم الفاتورة أو العميل", key="inv_q_txt").strip().lower()
        c_opts = [""] + [c["id"] for c in data["couriers"]]
        c_names = {c["id"]: c["name"] for c in data["couriers"]}
        f_cour = f2.selectbox("المندوب", options=c_opts, format_func=lambda x: "كل المناديب" if x == "" else c_names.get(x, x), key="inv_f_cour")
        f_stat = f3.selectbox("حالة الأوردر", options=["", "delivered", "under_prep"], format_func=lambda x: {"": "كل الحالات", "delivered": "تم التسليم للمندوب", "under_prep": "تحت التحضير"}[x], key="inv_f_stat")
        f_pay = f4.selectbox("طريقة الدفع", options=["", "cash", "credit"], format_func=lambda x: {"": "كل طرق الدفع", "cash": "نقدي", "credit": "آجل"}[x], key="inv_f_pay")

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
            st.info("لا توجد فواتير مطابقة للبحث.")
        else:
            for inv in filtered:
                cour = next((c for c in data["couriers"] if c["id"] == inv.get("courierId")), None)
                is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
                st_badge = "⏳ تحت التحضير" if is_prep else "✅ تم التسليم"
                pay_badge = "نقدي" if inv.get("paymentType") == "cash" else "آجل"

                with st.expander(
                    f"**{inv['id']}** | تسليم: {fmt_date_ddmmyyyy(inv.get('deliveryDate') or inv.get('date'))} | "
                    f"{inv.get('customerName') or 'عميل'} | المندوب: {cour['name'] if cour else '-'} | "
                    f"{st_badge} | {pay_badge} | صافي البضاعة: {fmt_money(inv.get('netGoodsTotal', 0))} | "
                    f"ربحك بالتوصيل: +{fmt_money(inv.get('deliveryProfit', 0))}"
                ):
                    if inv.get("items"):
                        st.table(pd.DataFrame([
                            {
                                "الصنف": it["name"],
                                "الوحدة": it["unit"],
                                "الكمية": to_int(it["qty"]),
                                "سعر الوحدة": fmt_money(it["sellPrice"]),
                                "الإجمالي": fmt_money(to_int(it["qty"]) * to_int(it["sellPrice"])),
                            }
                            for it in inv["items"]
                        ]))

                    b1, b2, b3, b4 = st.columns(4)
                    with b1:
                        if st.button("✏️ تعديل", key=f"ed_inv_{inv['id']}", use_container_width=True):
                            st.session_state["editing_invoice_id"] = inv["id"]
                            st.session_state["pos_cart"] = _prepare_cart_items(inv.get("items", []))
                            st.session_state["pos_dfee_in"] = to_int(inv.get("deliveryFee"), 0)
                            st.session_state["pos_cwage_in"] = to_int(inv.get("courierWage"), 0)
                            st.session_state["pos_last_cour_id"] = inv.get("courierId", "")
                            st.session_state["active_nav"] = "pos"
                            st.rerun()
                    with b2:
                        if st.button("🖨️ طباعة", key=f"pr_inv_{inv['id']}", use_container_width=True):
                            st.session_state["print_doc_title"] = f"معاينة وطباعة الفاتورة ({inv['id']})"
                            st.session_state["print_doc_html"] = render_invoice_html(data, inv)
                            st.rerun()
                    with b3:
                        if is_prep:
                            if st.button("🚚 تسليم للمندوب", key=f"dlv_inv_{inv['id']}", use_container_width=True):
                                inv["orderStatus"] = "delivered"
                                if not inv.get("deliveryDate"):
                                    inv["deliveryDate"] = today_iso()
                                save_invoices_only(data["invoices"], data["couriers"])
                                st.rerun()
                        elif inv.get("paymentType") == "credit":
                            if st.button("💵 تحصيل (نقدي)", key=f"csh_inv_{inv['id']}", use_container_width=True):
                                inv["paymentType"] = "cash"
                                save_invoices_only(data["invoices"], data["couriers"])
                                st.rerun()
                    with b4:
                        if role == "admin":
                            if st.button("🗑️ حذف", key=f"rm_inv_{inv['id']}", use_container_width=True):
                                if st.session_state.get("editing_invoice_id") == inv["id"]:
                                    st.session_state["editing_invoice_id"] = None
                                    st.session_state["pos_cart"] = []
                                data["invoices"] = [x for x in data["invoices"] if x["id"] != inv["id"]]
                                save_invoices_only(data["invoices"], data["couriers"])
                                st.rerun()

    # =========================================================
    # 4. المخزون ووارد الشريك
    # =========================================================
    elif active_nav == "inventory":
        st.subheader("إدارة الأصناف والمخزون ووارد الشريك")

        if role in ("admin", "staff"):
            c_add, c_sup = st.columns(2)
            with c_add:
                with st.form("form_add_product", clear_on_submit=True):
                    st.markdown("#### ➕ إضافة صنف جديد")
                    p_name = st.text_input("اسم الصنف *")
                    pa1, pa2 = st.columns(2)
                    p_unit = pa1.selectbox("الوحدة / العبوة", ["جردل 5 كيلو", "جردل 10 كيلو", "جردل 15 كيلو", "برطمان", "كرتونة", "كيلو"])
                    p_min = pa2.number_input("حد التنبيه للنواقص", min_value=0, value=5, step=1)
                    pb1, pb2 = st.columns(2)
                    p_price = pb1.number_input("سعر بيع الصنف المعتمد (قيمة بضاعة الشريك) *", min_value=0, value=0, step=1)
                    p_init = pb2.number_input("رصيد افتتاحي وارد من الشريك", min_value=0, value=0, step=1)
                    if st.form_submit_button("حفظ الصنف", use_container_width=True):
                        if not p_name.strip() or to_int(p_price) <= 0:
                            st.error("يرجى إدخال اسم الصنف وسعر بيع صحيح.")
                        else:
                            new_pid = uid("PRD")
                            data["products"].append({
                                "id": new_pid,
                                "name": p_name.strip(),
                                "unit": p_unit,
                                "sellPrice": to_int(p_price),
                                "minStock": to_int(p_min),
                            })
                            if to_int(p_init) > 0:
                                data["supplyVouchers"].append({
                                    "id": uid("SUP"),
                                    "date": today_iso(),
                                    "productId": new_pid,
                                    "qty": to_int(p_init),
                                    "unitPrice": to_int(p_price),
                                    "total": to_int(p_init) * to_int(p_price),
                                    "notes": "رصيد افتتاحي عند إضافة الصنف",
                                })
                                save_supply_vouchers_only(data["supplyVouchers"])
                            save_products_only(data["products"], data["supplyVouchers"])
                            st.success("تم إضافة الصنف بنجاح.")
                            st.rerun()

            with c_sup:
                with st.form("form_supply_voucher", clear_on_submit=True):
                    st.markdown("#### 🚚 تسجيل إذن وارد بضاعة من الشريك")
                    if not data["products"]:
                        st.info("أضف صنفاً أولاً.")
                        st.form_submit_button("اعتماد الإذن", disabled=True, use_container_width=True)
                    else:
                        pmap = {p["id"]: p for p in data["products"]}
                        s_pid = st.selectbox("اختر الصنف *", options=list(pmap.keys()), format_func=lambda k: f"{pmap[k]['name']} ({pmap[k]['unit']})")
                        sa1, sa2 = st.columns(2)
                        s_qty = sa1.number_input("الكمية الواردة *", min_value=1, value=10, step=1)
                        s_price = sa2.number_input("سعر الوحدة المعتمد", min_value=0, value=to_int(pmap[s_pid].get("sellPrice"), 0), step=1)
                        sb1, sb2 = st.columns(2)
                        s_date = sb1.date_input("تاريخ الاستلام", value=date.today())
                        s_notes = sb2.text_input("ملاحظات (رقم النقلة / السيارة)")
                        if st.form_submit_button("اعتماد الإذن وإضافة للمخزن", use_container_width=True):
                            prod_obj = pmap[s_pid]
                            prod_obj["sellPrice"] = to_int(s_price)
                            data["supplyVouchers"].append({
                                "id": uid("SUP"),
                                "date": s_date.isoformat(),
                                "productId": s_pid,
                                "qty": to_int(s_qty),
                                "unitPrice": to_int(s_price),
                                "total": to_int(s_qty) * to_int(s_price),
                                "notes": s_notes.strip(),
                            })
                            save_supply_vouchers_only(data["supplyVouchers"])
                            save_products_only(data["products"], data["supplyVouchers"])
                            st.success("تم تسجيل إذن الوارد وإضافة الكمية للمخزون.")
                            st.rerun()

        st.markdown("#### جدول أرصدة الأصناف الحالية")
        stock_filter = st.selectbox(
            "فلتر المخزون",
            options=["all", "low", "out"],
            format_func=lambda x: {"all": "عرض كل الأصناف", "low": "النواقص والأصناف المنتهية فقط", "out": "الأصناف المنتهية تماماً (0)"}[x],
            key="inv_stock_filter_sel",
        )
        inv_rows = []
        for p in data["products"]:
            st_info = get_product_stock_info(data, p["id"])
            rem = st_info["remaining"]
            min_s = to_int(p.get("minStock"), 5)
            is_out = rem <= 0
            is_low = (not is_out) and (rem <= min_s)
            if stock_filter == "low" and not (is_out or is_low):
                continue
            if stock_filter == "out" and not is_out:
                continue
            inv_rows.append({
                "اسم الصنف": p["name"],
                "الوحدة": p["unit"],
                "سعر البضاعة (للشريك)": fmt_money(p["sellPrice"]),
                "إجمالي الوارد": st_info["totalIn"],
                "المباع (الصادر)": st_info["totalOut"],
                "المتبقي الفعلي": rem,
                "الحالة": "منتهي (0)" if is_out else ("ناقص" if is_low else "متوفر"),
                "قيمة المتبقي بالمخزن": fmt_money(max(0, rem) * to_int(p["sellPrice"])),
            })
        if inv_rows:
            st.dataframe(pd.DataFrame(inv_rows), use_container_width=True, hide_index=True)
        else:
            st.info("لا توجد أصناف مطابقة.")

        if role in ("admin", "staff") and data["products"]:
            with st.expander("✏️ تعديل سعر أو حد تنبيه أو حذف صنف"):
                pmap_ed = {p["id"]: p for p in data["products"]}
                ed_pid = st.selectbox("اختر الصنف", options=list(pmap_ed.keys()), format_func=lambda k: f"{pmap_ed[k]['name']} ({pmap_ed[k]['unit']})", key="inv_ed_pid")
                cur_p = pmap_ed[ed_pid]
                ec1, ec2, ec3 = st.columns(3)
                new_sp = ec1.number_input("سعر البضاعة (للشريك)", min_value=0, value=to_int(cur_p["sellPrice"]), step=1, key="inv_ed_sp")
                new_ms = ec2.number_input("حد التنبيه للنواقص", min_value=0, value=to_int(cur_p["minStock"]), step=1, key="inv_ed_ms")
                with ec3:
                    st.markdown("<br>", unsafe_allow_html=True)
                    if st.button("💾 حفظ التعديل", key="inv_ed_save", use_container_width=True):
                        cur_p["sellPrice"] = to_int(new_sp)
                        cur_p["minStock"] = to_int(new_ms)
                        save_products_only(data["products"], data["supplyVouchers"])
                        st.success("تم تحديث الصنف.")
                        st.rerun()
                if role == "admin":
                    if st.button("🗑️ حذف هذا الصنف نهائياً", key="inv_del_prod_btn"):
                        data["products"] = [x for x in data["products"] if x["id"] != ed_pid]
                        save_products_only(data["products"], data["supplyVouchers"])
                        st.success("تم حذف الصنف.")
                        st.rerun()

        st.markdown("#### سجل أذونات البضاعة الواردة من الشريك")
        if data["supplyVouchers"]:
            pmap = {p["id"]: p["name"] for p in data["products"]}
            v_df = pd.DataFrame([
                {
                    "رقم الإذن": v["id"],
                    "تاريخ الاستلام": fmt_date_ddmmyyyy(v.get("date")),
                    "الصنف": pmap.get(v.get("productId"), "صنف محذوف"),
                    "الكمية الواردة": f"+{to_int(v.get('qty'))}",
                    "سعر الوحدة المعتمد": fmt_money(v.get("unitPrice")),
                    "إجمالي القيمة": fmt_money(v.get("total")),
                    "ملاحظات": v.get("notes") or "-",
                }
                for v in reversed(data["supplyVouchers"])
            ])
            st.dataframe(v_df, use_container_width=True, hide_index=True)
        else:
            st.info("لا توجد أذونات وارد مسجلة.")

    # =========================================================
    # 5. التوريد وتصفية الشريك والمناديب بالتاريخ
    # =========================================================
    elif active_nav == "accounting":
        stats = get_financial_summary(data)

        st.subheader(f"🤝 كشف حساب وتوريد الشريك ({cfg.get('partnerName', 'الشريك')})")
        p1, p2, p3, p4, p5 = st.columns(5)
        p1.metric("إجمالي قيمة البضاعة الموردة", fmt_money(stats["totalSuppliedValue"]))
        p2.metric("إجمالي البضاعة قبل الخصم", fmt_money(stats["grossGoodsSales"]), f"خصومات العملاء: -{fmt_money(stats['totalDiscounts'])}")
        p3.metric("صافي مستحقات الشريك (100%)", fmt_money(stats["partnerTotalEarned"]))
        p4.metric("إجمالي التوريد/المدفوع للشريك", fmt_money(stats["totalPartnerPaid"]))
        p5.metric("الرصيد المتبقي للشريك", fmt_money(stats["partnerRemainingDue"]))

        if role == "admin":
            with st.expander("➕ تسجيل توريد / دفعة جديدة للشريك"):
                with st.form("form_add_partner_pay", clear_on_submit=True):
                    pa1, pa2, pa3 = st.columns(3)
                    pp_amt = pa1.number_input("المبلغ (ج.م) *", min_value=1, value=max(1, stats["partnerRemainingDue"]), step=1)
                    pp_dt = pa2.date_input("التاريخ", value=date.today())
                    pp_meth = pa3.selectbox("طريقة التوريد / السداد", ["نقدي (كاش)", "انستاباي / تحويل بنكي", "فودافون كاش"])
                    pb1, pb2 = st.columns(2)
                    pp_st = pb1.selectbox("الحالة", ["completed", "pending"], format_func=lambda x: "تم التوريد / السداد" if x == "completed" else "قيد التوريد")
                    pp_nt = pb2.text_input("ملاحظات")
                    if st.form_submit_button("حفظ التوريد للشريك", use_container_width=True):
                        data["partnerSettlements"].append({
                            "id": uid("PS"),
                            "date": pp_dt.isoformat(),
                            "amount": to_int(pp_amt),
                            "method": pp_meth,
                            "status": pp_st,
                            "notes": pp_nt.strip(),
                        })
                        save_settlements_only(data["partnerSettlements"], data["settlements"], data["couriers"], cfg.get("partnerName", "الشريك"))
                        st.success("تم تسجيل توريد الشريك.")
                        st.rerun()

        if data["partnerSettlements"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "المعرف": x["id"],
                        "التاريخ": fmt_date_ddmmyyyy(x.get("date")),
                        "المبلغ": fmt_money(x.get("amount")),
                        "طريقة التوريد": x.get("method"),
                        "الحالة": "قيد التوريد" if x.get("status") == "pending" else "تم التوريد",
                        "ملاحظات": x.get("notes") or "-",
                    }
                    for x in reversed(data["partnerSettlements"])
                ]),
                use_container_width=True,
                hide_index=True,
            )

        if role == "admin":
            st.divider()
            st.subheader("🚚 حسابات وتوريد المناديب حسب تاريخ التسليم")

            fc1, fc2, fc3, fc4 = st.columns(4)
            c_opts = [""] + [c["id"] for c in data["couriers"]]
            c_names = {c["id"]: c["name"] for c in data["couriers"]}
            sel_cf = fc1.selectbox("المندوب", options=c_opts, format_func=lambda x: "جميع المناديب" if x == "" else c_names.get(x, x), key="acc_cour_f")
            use_from = fc2.checkbox("تحديد تاريخ بداية", value=False, key="acc_use_from")
            d_from = fc2.date_input("من تاريخ تسليم", value=date.today(), key="acc_d_from") if use_from else None
            use_to = fc3.checkbox("تحديد تاريخ نهاية", value=False, key="acc_use_to")
            d_to = fc3.date_input("إلى تاريخ تسليم", value=date.today(), key="acc_d_to") if use_to else None
            st_filt = fc4.selectbox("فلتر الحالة", options=["all", "delivered", "under_prep"], format_func=lambda x: {"all": "الكل", "delivered": "المُسلم للمندوب فقط", "under_prep": "تحت التحضير فقط"}[x], key="acc_st_f")

            d_from_str = d_from.isoformat() if d_from else ""
            d_to_str = d_to.isoformat() if d_to else ""

            target_couriers = [c for c in data["couriers"] if not sel_cf or c["id"] == sel_cf]
            c_summary_rows = []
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
                c_summary_rows.append({
                    "اسم المندوب": c["name"],
                    "مُسلم (الفترة)": st_c["orderCount"],
                    "تحت التحضير": f"{st_c['preparingCount']} ({fmt_money(st_c['preparingTotalValue'])})" if st_c["preparingCount"] > 0 else "0",
                    "النقدية المحصلة (المُسلم)": fmt_money(st_c["cashCollected"]),
                    "أجرة المندوب": f"-{fmt_money(st_c['wageEarned'])}",
                    "الصافي المطلوب للفترة": fmt_money(st_c["periodNetRemit"]),
                    "إجمالي المتبقي التراكمي": fmt_money(st_c["remainingToRemit"]),
                })

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("أوردرات مُسلمة (للتوريد)", f"{tot_deliv_cnt} أوردر", f"تحصيل نقدي: {fmt_money(tot_cash_col)}")
            m2.metric("أجرة المندوب المستحقة", fmt_money(tot_wages))
            m3.metric("صافي المطلوب توريده من المندوب", fmt_money(tot_net_rem))
            m4.metric("أوردرات تحت التحضير (مُعلقة)", f"{tot_prep_cnt} أوردر", f"قيمة مؤجلة: {fmt_money(tot_prep_val)}")

            if c_summary_rows:
                st.dataframe(pd.DataFrame(c_summary_rows), use_container_width=True, hide_index=True)

            with st.expander("➕ تسجيل توريد عهدة نقدية من مندوب"):
                with st.form("form_add_courier_settle", clear_on_submit=True):
                    if not data["couriers"]:
                        st.info("أضف مندوباً أولاً.")
                        st.form_submit_button("حفظ التوريد", disabled=True, use_container_width=True)
                    else:
                        cs1, cs2, cs3 = st.columns(3)
                        cs_cid = cs1.selectbox("المندوب *", options=[c["id"] for c in data["couriers"]], format_func=lambda cid: f"{c_names[cid]} (متبقي: {fmt_money(get_courier_stats(data, cid)['remainingToRemit'])})")
                        cs_amt = cs2.number_input("المبلغ المورد (ج.م) *", min_value=1, value=max(1, get_courier_stats(data, cs_cid)["remainingToRemit"]), step=1)
                        cs_dt = cs3.date_input("تاريخ التوريد", value=date.today())
                        cb1, cb2 = st.columns(2)
                        cs_meth = cb1.selectbox("طريقة التوريد", ["نقدي (كاش)", "انستاباي / تحويل بنكي", "فودافون كاش"])
                        cs_nt = cb2.text_input("ملاحظات")
                        if st.form_submit_button("تأكيد توريد العهدة", use_container_width=True):
                            data["settlements"].append({
                                "id": uid("CS"),
                                "courierId": cs_cid,
                                "date": cs_dt.isoformat(),
                                "amount": to_int(cs_amt),
                                "method": cs_meth,
                                "status": "completed",
                                "notes": cs_nt.strip(),
                            })
                            save_settlements_only(data["partnerSettlements"], data["settlements"], data["couriers"], cfg.get("partnerName", "الشريك"))
                            st.success("تم تسجيل توريد العهدة من المندوب.")
                            st.rerun()

            if data["settlements"]:
                st.markdown("#### سجل توريدات العهد المسجلة للمناديب")
                st.dataframe(
                    pd.DataFrame([
                        {
                            "المعرف": s["id"],
                            "التاريخ": fmt_date_ddmmyyyy(s.get("date")),
                            "المندوب": c_names.get(s.get("courierId"), "مندوب"),
                            "المبلغ المورد": fmt_money(s.get("amount")),
                            "طريقة التوريد": s.get("method"),
                            "ملاحظات": s.get("notes") or "-",
                        }
                        for s in reversed(data["settlements"])
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )

            period_orders = []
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

            if period_orders:
                st.markdown("#### تفصيل أوردرات المناديب حسب الفلتر المحدد")
                st.dataframe(
                    pd.DataFrame([
                        {
                            "رقم الفاتورة": inv["id"],
                            "تاريخ التسليم": fmt_date_ddmmyyyy(inv.get("deliveryDate") or inv.get("date")),
                            "المندوب": c_names.get(inv.get("courierId"), "-"),
                            "العميل": inv.get("customerName") or "عميل",
                            "الحالة": "تحت التحضير" if normalize_order_status(inv.get("orderStatus")) == "under_prep" else "تم التسليم",
                            "الدفع": "نقدي" if inv.get("paymentType") == "cash" else "آجل",
                            "إجمالي الفاتورة": fmt_money(inv.get("grandTotal", 0)),
                            "أجرة المندوب": "معلق" if normalize_order_status(inv.get("orderStatus")) == "under_prep" else fmt_money(inv.get("courierWage", 0)),
                            "صافي التوريد للإدارة": "لم يُسلم بعد" if normalize_order_status(inv.get("orderStatus")) == "under_prep" else (fmt_money(to_int(inv.get("grandTotal")) - to_int(inv.get("courierWage"))) if inv.get("paymentType") == "cash" else fmt_money(0)),
                        }
                        for inv in period_orders
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )

    # =========================================================
    # 6. المناديب والعملاء
    # =========================================================
    elif active_nav == "people":
        col_c, col_cu = st.columns(2)

        with col_c:
            st.subheader("🚚 إدارة المناديب")
            with st.form("form_add_courier", clear_on_submit=True):
                cn = st.text_input("اسم المندوب *")
                cp = st.text_input("رقم الهاتف")
                ca1, ca2, ca3 = st.columns(3)
                crt = ca1.selectbox("نظام الأجرة", ["fixed", "percent", "manual"], format_func=lambda x: {"fixed": "أجرة ثابتة", "percent": "نسبة %", "manual": "متغير"}[x])
                crv = ca2.number_input("الأجرة الافتراضية", min_value=0, value=25, step=1)
                cdf = ca3.number_input("رسوم توصيل العميل", min_value=0, value=45, step=1)
                if st.form_submit_button("إضافة مندوب", use_container_width=True):
                    if cn.strip():
                        data["couriers"].append({
                            "id": uid("COUR"),
                            "name": cn.strip(),
                            "phone": cp.strip(),
                            "active": "yes",
                            "rateType": crt,
                            "rateVal": to_int(crv),
                            "defaultClientFee": to_int(cdf),
                        })
                        save_couriers_only(data["couriers"])
                        st.success("تم إضافة المندوب.")
                        st.rerun()

            if data["couriers"]:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "الاسم": c["name"],
                            "الهاتف": c.get("phone") or "-",
                            "نظام الحساب": f"ثابت {fmt_money(c.get('rateVal', 0))}" if c.get("rateType") == "fixed" else (f"نسبة {c.get('rateVal', 0)}%" if c.get("rateType") == "percent" else "متغير"),
                            "توصيل العميل": fmt_money(c.get("defaultClientFee", 0)),
                        }
                        for c in data["couriers"]
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )

        with col_cu:
            st.subheader("🏪 إدارة العملاء (المطاعم والمحلات)")
            with st.form("form_add_customer", clear_on_submit=True):
                cun = st.text_input("اسم العميل / المحل / المطعم *")
                cua1, cua2 = st.columns(2)
                cup = cua1.text_input("رقم الهاتف")
                cua = cua2.text_input("المنطقة")
                cuad = st.text_input("العنوان بالتفصيل")
                if st.form_submit_button("إضافة عميل", use_container_width=True):
                    if cun.strip():
                        data["customers"].append({
                            "id": uid("CUST"),
                            "name": cun.strip(),
                            "phone": cup.strip(),
                            "area": cua.strip(),
                            "address": cuad.strip(),
                        })
                        save_customers_only(data["customers"])
                        st.success("تم إضافة العميل.")
                        st.rerun()

            if data["customers"]:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "العميل / المحل": cu["name"],
                            "المنطقة": cu.get("area") or "-",
                            "الهاتف": cu.get("phone") or "-",
                            "مديونية الآجل": fmt_money(sum(
                                to_int(inv.get("grandTotal"))
                                for inv in data["invoices"]
                                if inv.get("customerId") == cu["id"] and inv.get("paymentType") == "credit"
                            )),
                        }
                        for cu in data["customers"]
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )

    # =========================================================
    # 7. التقارير الشاملة والتصدير
    # =========================================================
    elif active_nav == "reports":
        st.subheader("التقارير الشاملة والتصدير")
        rf1, rf2, rf3 = st.columns([1.5, 1.5, 2])
        u_rf = rf1.checkbox("تحديد (من تاريخ)", value=False, key="rep_u_from")
        d_rf = rf1.date_input("من تاريخ", value=date.today(), key="rep_d_from") if u_rf else None
        u_rt = rf2.checkbox("تحديد (إلى تاريخ)", value=False, key="rep_u_to")
        d_rt = rf2.date_input("إلى تاريخ", value=date.today(), key="rep_d_to") if u_rt else None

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

        r1, r2, r3, r4 = st.columns(4)
        r1.metric("صافي مبيعات البضاعة (للشريك)", fmt_money(rep_net_sales))
        r2.metric("رسوم التوصيل المحصلة من العملاء", fmt_money(rep_deliv_rev))
        r3.metric("أجور المناديب الفعلية", fmt_money(rep_cour_wage))
        r4.metric("صافي ربحك (هامش التوصيل)", fmt_money(rep_profit))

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
            })

        rep_df = pd.DataFrame(rep_item_rows)
        st.dataframe(rep_df, use_container_width=True, hide_index=True)

        with rf3:
            st.markdown("<br>", unsafe_allow_html=True)
            csv_bytes = rep_df.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="📊 تصدير Excel / CSV",
                data=csv_bytes,
                file_name=f"تقرير_مبيعات_ومخزون_المخللات_{today_iso()}.csv",
                mime="text/csv",
                use_container_width=True,
            )

    # =========================================================
    # 8. الإعدادات والمستخدمون والنسخ الاحتياطي (Admin)
    # =========================================================
    elif active_nav == "settings":
        st.subheader("الإعدادات والنسخ الاحتياطي وحسابات المستخدمين")
        sc1, sc2 = st.columns(2)

        with sc1:
            with st.form("form_settings"):
                st.markdown("#### إعدادات المشروع ونموذج الشراكة")
                pn = st.text_input("اسم المشروع / العلامة التجارية", value=cfg.get("projectName", ""))
                pp = st.text_input("رقم هاتف المشروع", value=cfg.get("projectPhone", ""))
                ptn = st.text_input("اسم الشريك المورد", value=cfg.get("partnerName", ""))
                pa = st.text_input("عنوان المشروع / المخزن", value=cfg.get("projectAddress", ""))
                if st.form_submit_button("حفظ الإعدادات", use_container_width=True):
                    data["settings"] = {
                        "projectName": pn.strip() or "البركة للمخللات",
                        "projectPhone": pp.strip(),
                        "partnerName": ptn.strip() or "الشريك المورد",
                        "projectAddress": pa.strip(),
                    }
                    save_settings_only(data["settings"])
                    st.success("تم حفظ الإعدادات في Google Sheets بنجاح.")
                    st.rerun()

        with sc2:
            st.markdown("#### النسخ الاحتياطي وإدارة البيانات")
            st.download_button(
                label="📥 تصدير نسخة احتياطية JSON",
                data=json.dumps(build_export_payload(data), ensure_ascii=False, indent=2),
                file_name=f"نسخة_احتياطية_مشروع_المخللات_{today_iso()}.json",
                mime="application/json",
                use_container_width=True,
            )

            up_file = st.file_uploader("استيراد نسخة احتياطية JSON", type=["json"], key="set_import_json")
            if up_file is not None and st.button("استيراد الآن إلى Google Sheets", key="set_apply_import", use_container_width=True):
                try:
                    raw_str = up_file.getvalue().decode("utf-8-sig")
                    imported = normalize_imported_data(json.loads(raw_str), cfg)
                    st.session_state["pos_cart"] = []
                    st.session_state["editing_invoice_id"] = None
                    save_full_app_data(imported)
                    st.success("تم استعادة النسخة الاحتياطية إلى Google Sheets بنجاح!")
                    st.rerun()
                except Exception as ex:
                    st.error(f"خطأ أثناء قراءة الملف: {ex}")

            st.markdown("---")
            if st.button("🗑️ تصفير كافة البيانات في Google Sheets", key="clear_all_btn", use_container_width=True):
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
                st.success("تم تصفير كافة البيانات.")
                st.rerun()

        st.divider()
        st.subheader("👥 إدارة حسابات وصلاحيات المستخدمين (Google Sheets)")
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
            if st.form_submit_button("إضافة مستخدم", use_container_width=True):
                if new_u.strip() and new_p.strip():
                    data["users"].append({
                        "username": new_u.strip(),
                        "password": new_p.strip(),
                        "name": new_n.strip() or new_u.strip(),
                        "role": new_r,
                        "courier_id": linked_cid,
                    })
                    save_users_only(data["users"])
                    st.success("تم إضافة المستخدم بنجاح.")
                    st.rerun()

        if data["users"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "اسم المستخدم": u["username"],
                        "الاسم الظاهر": u["name"],
                        "الصلاحية": ROLE_LABELS.get(u["role"], u["role"]),
                        "المندوب المرتبط": u.get("courier_id") or "-",
                    }
                    for u in data["users"]
                ]),
                use_container_width=True,
                hide_index=True,
            )

    # =========================================================
    # 9. بوابة المندوب (Courier)
    # =========================================================
    elif active_nav == "courier_portal":
        st.subheader(f"🚚 أوردراتي وعهدتي — {user['name']}")
        cid = str(user.get("courier_id", "")).strip()
        if not cid:
            st.warning("هذا الحساب غير مرتبط بمندوب محدد. تواصل مع الإدارة لربط الحساب.")
        else:
            st_c = get_courier_stats(data, cid)
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("تحصيل أوردراتي المُسلمة", fmt_money(st_c["cashCollected"]))
            c2.metric("أجرتي المستحقة", fmt_money(st_c["wageEarned"]))
            c3.metric("صافي التوريد المستحق", fmt_money(st_c["periodNetRemit"]))
            c4.metric("المورد فعلياً / المتبقي", f"{fmt_money(st_c['remitted'])} / {fmt_money(st_c['remainingToRemit'])}")

            my_invs = [i for i in reversed(data["invoices"]) if i.get("courierId") == cid]
            if not my_invs:
                st.info("لا توجد أوردرات مسجلة لك حتى الآن.")
            else:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "رقم الفاتورة": i["id"],
                            "العميل": i.get("customerName") or "-",
                            "الهاتف": i.get("customerPhone") or "-",
                            "تاريخ التسليم": fmt_date_ddmmyyyy(i.get("deliveryDate") or i.get("date")),
                            "الحالة": "تحت التحضير" if normalize_order_status(i.get("orderStatus")) == "under_prep" else "تم التسليم",
                            "المطلوب تحصيله": fmt_money(i.get("grandTotal", 0)),
                            "ملاحظات": i.get("notes") or "-",
                        }
                        for i in my_invs
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )


if __name__ == "__main__":
    main()
