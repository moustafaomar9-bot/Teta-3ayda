import json
import uuid
from datetime import date, datetime
import pandas as pd
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials

st.set_page_config(
    page_title="نظام إدارة توزيع ومبيعات المخللات",
    page_icon="🥒",
    layout="wide",
    initial_sidebar_state="expanded",
)

# دعم الاتجاه من اليمين لليسار وتحسين شكل الجداول والبطاقات والطباعة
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
    "couriers": ["id", "name", "phone", "active", "rate_type", "rate_val", "default_client_fee"],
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


def safe_float(val, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        if isinstance(val, (int, float)):
            return float(val)
        cleaned = str(val).replace(",", "").replace("ج.م", "").strip()
        if not cleaned:
            return default
        return float(cleaned)
    except Exception:
        return default


def fmt_num(val) -> str:
    try:
        n = safe_float(val, 0.0)
        if float(n).is_integer():
            return f"{int(round(n)):,}"
        return f"{n:,.2f}"
    except Exception:
        return "0"


def fmt_money(val) -> str:
    return f"{fmt_num(val)} ج.م"


def fmt_date(val: str) -> str:
    if not val:
        return "-"
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%d/%m/%Y")
        except Exception:
            pass
    return s


def normalize_order_status(raw_status) -> str:
    s = str(raw_status or "").strip().lower()
    if s in ("cancelled", "canceled", "returned", "void", "ملغي", "ملغى", "مرتجع"):
        return "cancelled"
    if s in ("under_prep", "preparing", "prep", "pending", "تحت التحضير", "تحت التجهيز", "معلق"):
        return "under_prep"
    return "delivered"


def normalize_payment_type(raw_pay) -> str:
    s = str(raw_pay or "").strip().lower()
    if s in ("credit", "deferred", "آجل", "اجل", "ذمم"):
        return "credit"
    return "cash"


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
    missing = [
        [k, v]
        for k, v in DEFAULT_SETTINGS.items()
        if k not in existing_keys
    ]
    if missing:
        ws.append_rows(missing, value_input_option="USER_ENTERED")


def _rows_to_aligned_df(all_values: list, target_cols: list) -> pd.DataFrame:
    if not all_values:
        return pd.DataFrame(columns=target_cols)

    raw_headers = [str(h or "").strip() for h in all_values[0]]
    body_rows = all_values[1:]
    if not body_rows:
        return pd.DataFrame(columns=target_cols)

    # تطبيع أسماء الأعمدة الشائعة في حال وجود اختلاف طفيف في التسمية
    alias_map = {
        "invoiceno": "invoice_no",
        "invoice_number": "invoice_no",
        "customerid": "customer_id",
        "customername": "customer_name",
        "customerphone": "customer_phone",
        "courierid": "courier_id",
        "couriername": "courier_name",
        "createddate": "created_date",
        "date": "created_date",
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
        "courierid_ref": "courier_id",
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


def load_all_data() -> dict:
    sh = open_spreadsheet()
    data = {}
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

        # إذا كانت الأعمدة الموجودة في الشيت مختلفة أو ناقصة، نعيد محاذاة البيانات أولاً قبل ضبط الصف الأول
        if raw_headers != cols:
            end_col = gspread.utils.rowcol_to_a1(1, len(cols)).replace("1", "")
            clean_df = df.reindex(columns=cols).fillna("")
            out_rows = [cols] + clean_df.astype(str).values.tolist()
            ws.clear()
            ws.update(f"A1:{end_col}{len(out_rows)}", out_rows, value_input_option="USER_ENTERED")

        data[tab] = df
    for k, df_tab in data.items():
        if isinstance(df_tab, pd.DataFrame):
            data[k] = df_tab.astype(object)
    return data


def save_table(tab: str, df: pd.DataFrame):
    sh = open_spreadsheet()
    cols = SHEETS_SCHEMA[tab]
    ws = sh.worksheet(tab)
    clean_df = df.reindex(columns=cols).fillna("")
    rows = [cols] + clean_df.astype(str).values.tolist()
    ws.clear()
    ws.update("A1", rows, value_input_option="USER_ENTERED")
    st.cache_data.clear()


@st.cache_data(ttl=15)
def cached_load_data() -> dict:
    return load_all_data()


def get_settings_map(settings_df: pd.DataFrame) -> dict:
    cfg = dict(DEFAULT_SETTINGS)
    if settings_df is not None and not settings_df.empty:
        for _, r in settings_df.iterrows():
            k = str(r.get("key", "")).strip()
            if k:
                cfg[k] = str(r.get("value", "") or "")
    return cfg


def save_settings_map(cfg: dict):
    rows = [{"key": k, "value": str(v or "")} for k, v in cfg.items()]
    save_table("settings", pd.DataFrame(rows, columns=SHEETS_SCHEMA["settings"]))


def parse_invoice_items(items_json_str) -> list:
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

    normalized = []
    for line in raw_list:
        if not isinstance(line, dict):
            continue
        name = (
            line.get("name")
            or line.get("item_name")
            or line.get("product_name")
            or line.get("title")
            or "صنف"
        )
        unit = line.get("unit") or line.get("package") or line.get("uom") or "وحدة"
        qty = safe_float(
            line.get("qty") if line.get("qty") is not None else line.get("quantity", 0),
            0.0,
        )
        price = safe_float(
            line.get("price")
            if line.get("price") is not None
            else (line.get("sellPrice") if line.get("sellPrice") is not None else line.get("unit_price", 0)),
            0.0,
        )
        cost = safe_float(
            line.get("cost")
            if line.get("cost") is not None
            else (line.get("unitPrice") if line.get("unitPrice") is not None else line.get("costPrice", 0)),
            0.0,
        )
        item_id = str(line.get("item_id") or line.get("productId") or line.get("id") or name)
        normalized.append({
            "item_id": item_id,
            "name": str(name),
            "unit": str(unit),
            "qty": qty,
            "price": price,
            "cost": cost,
        })
    return normalized


def get_item_price_map(items_df: pd.DataFrame) -> dict:
    price_map = {}
    if items_df is not None and not items_df.empty:
        for _, r in items_df.iterrows():
            p_val = safe_float(r.get("price") if r.get("price") not in (None, "") else r.get("cost"), 0.0)
            iid = str(r.get("id", "") or "").strip()
            inm = str(r.get("name", "") or "").strip()
            if iid:
                price_map[iid] = p_val
            if inm:
                price_map[inm] = p_val
    return price_map


def compute_invoice_metrics(inv_row: pd.Series, items_df: pd.DataFrame) -> dict:
    cost_map = {}
    price_map = get_item_price_map(items_df)
    if items_df is not None and not items_df.empty:
        for _, r in items_df.iterrows():
            cost_val = safe_float(r.get("cost") or r.get("price") or 0, 0.0)
            iid = str(r.get("id", "") or "").strip()
            inm = str(r.get("name", "") or "").strip()
            if iid:
                cost_map[iid] = cost_val
            if inm:
                cost_map[inm] = cost_val

    lines = parse_invoice_items(inv_row.get("items_json", "[]"))
    goods_subtotal = 0.0
    goods_cost = 0.0

    for line in lines:
        qty = safe_float(line.get("qty") or 0, 0.0)
        lid = str(line.get("item_id", "") or "").strip()
        lnm = str(line.get("name", "") or "").strip()
        raw_p = safe_float(line.get("price"), 0.0)
        price = raw_p if raw_p > 0 else price_map.get(lid, price_map.get(lnm, 0.0))
        line_cost = safe_float(
            line.get("cost") if line.get("cost") else cost_map.get(lid, cost_map.get(lnm, 0.0)),
            0.0,
        )
        goods_subtotal += qty * price
        goods_cost += qty * line_cost

    discount = max(0.0, safe_float(inv_row.get("discount") or 0, 0.0))
    discount = min(goods_subtotal, discount) if goods_subtotal > 0 else discount
    net_goods_for_partner = max(0.0, goods_subtotal - discount)
    cust_delivery = max(0.0, safe_float(inv_row.get("customer_delivery") or 0, 0.0))
    courier_fee = max(0.0, safe_float(inv_row.get("courier_fee") or 0, 0.0))
    delivery_profit = cust_delivery - courier_fee
    customer_total = net_goods_for_partner + cust_delivery
    courier_collect = customer_total
    courier_net_to_remit = max(0.0, courier_collect - courier_fee)

    return {
        "goods_subtotal": goods_subtotal,
        "goods_cost": goods_cost,
        "discount": discount,
        "net_goods_for_partner": net_goods_for_partner,
        "cust_delivery": cust_delivery,
        "courier_fee": courier_fee,
        "delivery_profit": delivery_profit,
        "customer_total": customer_total,
        "courier_collect": courier_collect,
        "courier_net_to_remit": courier_net_to_remit,
    }


def login_screen(users_df: pd.DataFrame, cfg: dict):
    st.markdown(
        f"""
        <div class="brand-header">
            <h1>🥒 {cfg.get("project_name", "البركة للمخللات")}</h1>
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
        if users_df.empty:
            st.error("لا يوجد مستخدمون مسجلون في النظام.")
            return
        match = users_df[
            (users_df["username"].astype(str).str.strip() == username)
            & (users_df["password"].astype(str).str.strip() == password)
        ]
        if not match.empty:
            u = match.iloc[0].to_dict()
            st.session_state["auth_user"] = {
                "username": str(u.get("username", "")),
                "name": str(u.get("name", "")),
                "role": str(u.get("role", "staff")),
                "courier_id": str(u.get("courier_id", "")),
            }
            st.rerun()
        else:
            st.error("اسم المستخدم أو كلمة المرور غير صحيحة.")


def build_export_json_payload(data: dict) -> str:
    cfg = get_settings_map(data.get("settings", pd.DataFrame()))
    products_list = []
    for _, r in data.get("items", pd.DataFrame()).iterrows():
        products_list.append({
            "id": str(r.get("id", "")),
            "name": str(r.get("name", "")),
            "unit": str(r.get("unit", "جردل")),
            "costPrice": safe_float(r.get("cost"), 0.0),
            "sellPrice": safe_float(r.get("price"), 0.0),
            "stock": safe_float(r.get("stock"), 0.0),
            "minStock": safe_float(r.get("min_stock"), 5.0),
        })

    couriers_list = []
    for _, r in data.get("couriers", pd.DataFrame()).iterrows():
        couriers_list.append({
            "id": str(r.get("id", "")),
            "name": str(r.get("name", "")),
            "phone": str(r.get("phone", "")),
            "active": str(r.get("active", "yes")),
            "rateType": str(r.get("rate_type", "fixed")),
            "rateVal": safe_float(r.get("rate_val"), 25.0),
            "defaultClientFee": safe_float(r.get("default_client_fee"), 45.0),
        })

    invoices_list = []
    for _, r in data.get("invoices", pd.DataFrame()).iterrows():
        m = compute_invoice_metrics(r, data.get("items", pd.DataFrame()))
        invoices_list.append({
            "id": str(r.get("id", "")),
            "invoiceNo": str(r.get("invoice_no", "")),
            "customerId": str(r.get("customer_id", "")),
            "customerName": str(r.get("customer_name", "")),
            "customerPhone": str(r.get("customer_phone", "")),
            "courierId": str(r.get("courier_id", "")),
            "courierName": str(r.get("courier_name", "")),
            "date": str(r.get("created_date", "")),
            "deliveryDate": str(r.get("delivery_date", "")),
            "orderStatus": normalize_order_status(r.get("status")),
            "paymentType": normalize_payment_type(r.get("payment_type")),
            "discount": m["discount"],
            "deliveryFee": m["cust_delivery"],
            "courierWage": m["courier_fee"],
            "deliveryProfit": m["delivery_profit"],
            "netGoodsTotal": m["net_goods_for_partner"],
            "grandTotal": m["customer_total"],
            "items": parse_invoice_items(r.get("items_json", "[]")),
            "notes": str(r.get("notes", "")),
        })

    courier_settles = []
    partner_settles = []
    for _, r in data.get("settlements", pd.DataFrame()).iterrows():
        rec = {
            "id": str(r.get("id", "")),
            "type": str(r.get("type", "courier")),
            "partyId": str(r.get("party_id", "")),
            "partyName": str(r.get("party_name", "")),
            "amount": safe_float(r.get("amount"), 0.0),
            "date": str(r.get("date", "")),
            "method": str(r.get("method", "نقدي (كاش)")),
            "status": str(r.get("status", "completed")),
            "notes": str(r.get("notes", "")),
        }
        if rec["type"] == "partner":
            partner_settles.append(rec)
        else:
            courier_settles.append({**rec, "courierId": rec["partyId"]})

    payload = {
        "settings": {
            "projectName": cfg.get("project_name", "البركة للمخللات"),
            "projectPhone": cfg.get("project_phone", ""),
            "projectAddress": cfg.get("project_address", ""),
            "partnerName": cfg.get("partner_name", "الشريك"),
        },
        "products": products_list,
        "items": products_list,
        "couriers": couriers_list,
        "invoices": invoices_list,
        "settlements": courier_settles,
        "courierSettlements": courier_settles,
        "partnerSettlements": partner_settles,
        "partnerPayments": partner_settles,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def import_legacy_json(legacy_obj, data: dict) -> dict:
    if isinstance(legacy_obj, list):
        legacy_obj = {"invoices": legacy_obj}
    if not isinstance(legacy_obj, dict):
        raise ValueError("صيغة ملف JSON غير متوقعة.")

    items_df = data["items"].copy().astype(object)
    couriers_df = data["couriers"].copy().astype(object)
    invoices_df = data["invoices"].copy().astype(object)
    settlements_df = data["settlements"].copy().astype(object)
    cfg = get_settings_map(data.get("settings", pd.DataFrame()))

    raw_settings = legacy_obj.get("settings")
    if isinstance(raw_settings, dict):
        if raw_settings.get("projectName"):
            cfg["project_name"] = str(raw_settings["projectName"]).strip()
        if raw_settings.get("projectPhone"):
            cfg["project_phone"] = str(raw_settings["projectPhone"]).strip()
        if raw_settings.get("projectAddress"):
            cfg["project_address"] = str(raw_settings["projectAddress"]).strip()
        if raw_settings.get("partnerName"):
            cfg["partner_name"] = str(raw_settings["partnerName"]).strip()
        save_settings_map(cfg)

    raw_items = legacy_obj.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raw_items = legacy_obj.get("products") if isinstance(legacy_obj.get("products"), list) else []

    # تجميع كميات أذون التوريد (supplyVouchers) لكل صنف إذا وُجدت في النسخة الاحتياطية
    supply_qty_by_pid = {}
    supply_cost_by_pid = {}
    raw_vouchers = legacy_obj.get("supplyVouchers") if isinstance(legacy_obj.get("supplyVouchers"), list) else []
    for sv in raw_vouchers:
        if isinstance(sv, dict):
            pid_s = str(sv.get("productId") or sv.get("product_id") or "").strip()
            if pid_s:
                supply_qty_by_pid[pid_s] = supply_qty_by_pid.get(pid_s, 0.0) + safe_float(sv.get("qty"), 0.0)
                if safe_float(sv.get("costPrice"), 0.0) > 0:
                    supply_cost_by_pid[pid_s] = safe_float(sv.get("costPrice"), 0.0)

    existing_item_ids = set(items_df["id"].astype(str))
    existing_item_names = {str(n).strip() for n in items_df["name"].astype(str) if str(n).strip()}

    for it in raw_items:
        if not isinstance(it, dict):
            continue
        iid = str(it.get("id") or it.get("productId") or uuid.uuid4().hex[:8]).strip()
        iname = str(it.get("name") or it.get("item_name") or it.get("title") or "").strip()
        if not iname:
            continue
        unit_val = str(it.get("unit") or it.get("package") or "جردل/برطمان").strip()
        cost_val = safe_float(it.get("cost") if it.get("cost") is not None else it.get("costPrice"), 0.0)
        price_val = safe_float(it.get("price") if it.get("price") is not None else it.get("sellPrice"), 0.0)
        v_stock = supply_qty_by_pid.get(iid, 0.0)
        stock_val = safe_float(it.get("stock") if it.get("stock") is not None else (v_stock if v_stock > 0 else it.get("qty")), 0.0)
        if cost_val <= 0 and iid in supply_cost_by_pid:
            cost_val = supply_cost_by_pid[iid]
        min_stock_val = safe_float(it.get("minStock") if it.get("minStock") is not None else it.get("min_stock"), 5.0)

        if iid in existing_item_ids:
            mask = items_df["id"].astype(str) == iid
            items_df.loc[mask, "name"] = iname
            items_df.loc[mask, "unit"] = unit_val
            if cost_val > 0:
                items_df.loc[mask, "cost"] = cost_val
            if price_val > 0:
                items_df.loc[mask, "price"] = price_val
            items_df.loc[mask, "stock"] = stock_val
            items_df.loc[mask, "min_stock"] = min_stock_val
        elif iname in existing_item_names:
            mask = items_df["name"].astype(str).str.strip() == iname
            items_df.loc[mask, "stock"] = stock_val
            if price_val > 0:
                items_df.loc[mask, "price"] = price_val
        else:
            items_df = pd.concat(
                [
                    items_df.astype(object),
                    pd.DataFrame([{
                        "id": iid,
                        "name": iname,
                        "unit": unit_val,
                        "cost": cost_val,
                        "price": price_val,
                        "stock": stock_val,
                        "min_stock": min_stock_val,
                    }]),
                ],
                ignore_index=True,
            )
            existing_item_ids.add(iid)
            existing_item_names.add(iname)

    raw_couriers = legacy_obj.get("couriers") if isinstance(legacy_obj.get("couriers"), list) else []
    existing_courier_ids = set(couriers_df["id"].astype(str))
    existing_courier_names = {str(n).strip() for n in couriers_df["name"].astype(str) if str(n).strip()}

    for c in raw_couriers:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or c.get("courierId") or uuid.uuid4().hex[:8]).strip()
        cname = str(c.get("name") or c.get("courierName") or "").strip()
        if not cname:
            continue
        cphone = str(c.get("phone") or "").strip()
        rate_type = str(c.get("rateType") or c.get("rate_type") or "fixed").strip()
        rate_val = safe_float(c.get("rateVal") if c.get("rateVal") is not None else c.get("rate_val"), 25.0)
        def_fee = safe_float(
            c.get("defaultClientFee") if c.get("defaultClientFee") is not None else c.get("default_client_fee"),
            45.0,
        )

        if cid not in existing_courier_ids and cname not in existing_courier_names:
            couriers_df = pd.concat(
                [
                    couriers_df.astype(object),
                    pd.DataFrame([{
                        "id": cid,
                        "name": cname,
                        "phone": cphone,
                        "active": str(c.get("active") or "yes"),
                        "rate_type": rate_type,
                        "rate_val": rate_val,
                        "default_client_fee": def_fee,
                    }]),
                ],
                ignore_index=True,
            )
            existing_courier_ids.add(cid)
            existing_courier_names.add(cname)

    courier_name_to_id = {
        str(r["name"]).strip(): str(r["id"]).strip()
        for _, r in couriers_df.iterrows()
        if str(r.get("name", "")).strip()
    }
    courier_id_to_name = {
        str(r["id"]).strip(): str(r["name"]).strip()
        for _, r in couriers_df.iterrows()
        if str(r.get("id", "")).strip()
    }

    raw_invoices = legacy_obj.get("invoices") if isinstance(legacy_obj.get("invoices"), list) else []
    existing_inv_ids = set(invoices_df["id"].astype(str))
    existing_inv_nos = {str(x).strip().lstrip("-") for x in invoices_df["invoice_no"].astype(str) if str(x).strip()}

    for idx_inv, inv in enumerate(raw_invoices, start=1):
        if not isinstance(inv, dict):
            continue
        inv_id = str(inv.get("id") or f"INV-{1000 + len(invoices_df) + idx_inv}").strip()
        inv_no_chk = str(inv.get("invoiceNo") or inv.get("invoice_no") or "").strip().lstrip("-")
        if inv_id in existing_inv_ids or (inv_no_chk and inv_no_chk in existing_inv_nos):
            continue

        status_val = normalize_order_status(inv.get("orderStatus") or inv.get("status"))
        pay_val = normalize_payment_type(inv.get("paymentType") or inv.get("payment_type"))
        cid_raw = str(inv.get("courierId") or inv.get("courier_id") or "").strip()
        cname_raw = str(inv.get("courierName") or inv.get("courier_name") or "").strip()

        if not cid_raw and cname_raw in courier_name_to_id:
            cid_raw = courier_name_to_id[cname_raw]
        if not cname_raw and cid_raw in courier_id_to_name:
            cname_raw = courier_id_to_name[cid_raw]

        raw_lines = inv.get("items") or inv.get("items_json") or inv.get("lines") or []
        norm_lines = parse_invoice_items(raw_lines)

        disc_val = safe_float(inv.get("discount"), 0.0)
        cust_del_val = safe_float(
            inv.get("customerDelivery") if inv.get("customerDelivery") is not None else inv.get("deliveryFee"),
            0.0,
        )
        c_fee_val = safe_float(
            inv.get("courierFee") if inv.get("courierFee") is not None else inv.get("courierWage"),
            cust_del_val,
        )

        created_dt = str(inv.get("createdDate") or inv.get("date") or date.today().isoformat()).strip()
        delivery_dt = str(inv.get("deliveryDate") or inv.get("delivery_date") or created_dt).strip()

        invoices_df = pd.concat(
            [
                invoices_df,
                pd.DataFrame([{
                    "id": inv_id,
                    "invoice_no": str(inv.get("invoiceNo") or inv.get("invoice_no") or inv_id).strip(),
                    "customer_id": str(inv.get("customerId") or inv.get("customer_id") or "").strip(),
                    "customer_name": str(inv.get("customerName") or inv.get("customer_name") or "عميل").strip(),
                    "customer_phone": str(inv.get("customerPhone") or inv.get("customer_phone") or "").strip(),
                    "courier_id": cid_raw,
                    "courier_name": cname_raw,
                    "created_date": created_dt,
                    "delivery_date": delivery_dt,
                    "status": status_val,
                    "payment_type": pay_val,
                    "discount": disc_val,
                    "customer_delivery": cust_del_val,
                    "courier_fee": c_fee_val,
                    "items_json": json.dumps(norm_lines, ensure_ascii=False),
                    "notes": str(inv.get("notes") or "").strip(),
                }]),
            ],
            ignore_index=True,
        )
        existing_inv_ids.add(inv_id)

    raw_courier_settles = []
    for key_name in ("settlements", "courierSettlements"):
        if isinstance(legacy_obj.get(key_name), list):
            for s in legacy_obj[key_name]:
                if isinstance(s, dict):
                    raw_courier_settles.append({**s, "type": s.get("type") or "courier"})

    raw_partner_settles = []
    for key_name in ("partnerSettlements", "partnerPayments"):
        if isinstance(legacy_obj.get(key_name), list):
            for p in legacy_obj[key_name]:
                if isinstance(p, dict):
                    raw_partner_settles.append({**p, "type": "partner"})

    existing_set_ids = set(settlements_df["id"].astype(str))
    for st_row in raw_courier_settles + raw_partner_settles:
        sid = str(st_row.get("id") or uuid.uuid4().hex[:8]).strip()
        if sid in existing_set_ids:
            continue
        s_type = str(st_row.get("type") or "courier").strip()
        if s_type not in ("courier", "partner"):
            s_type = "courier"

        party_id = str(st_row.get("partyId") or st_row.get("courierId") or st_row.get("party_id") or "").strip()
        party_name = str(st_row.get("partyName") or st_row.get("courierName") or st_row.get("party_name") or "").strip()

        if s_type == "partner":
            party_id = party_id or "PARTNER"
            party_name = party_name or cfg.get("partner_name", "الشريك")
        else:
            if not party_id and party_name in courier_name_to_id:
                party_id = courier_name_to_id[party_name]
            if not party_name and party_id in courier_id_to_name:
                party_name = courier_id_to_name[party_id]

        settlements_df = pd.concat(
            [
                settlements_df,
                pd.DataFrame([{
                    "id": sid,
                    "type": s_type,
                    "party_id": party_id,
                    "party_name": party_name,
                    "amount": safe_float(st_row.get("amount"), 0.0),
                    "date": str(st_row.get("date") or date.today().isoformat()).strip(),
                    "method": str(st_row.get("method") or "نقدي (كاش)").strip(),
                    "status": str(st_row.get("status") or "completed").strip(),
                    "notes": str(st_row.get("notes") or "").strip(),
                }]),
            ],
            ignore_index=True,
        )
        existing_set_ids.add(sid)

    save_table("items", items_df)
    save_table("couriers", couriers_df)
    save_table("invoices", invoices_df)
    save_table("settlements", settlements_df)
    return cached_load_data()


def render_printable_invoice_html(inv_row: pd.Series, items_df: pd.DataFrame, cfg: dict) -> str:
    m = compute_invoice_metrics(inv_row, items_df)
    lines = parse_invoice_items(inv_row.get("items_json", "[]"))
    rows_html = ""
    for idx, line in enumerate(lines, start=1):
        _pmap_p = get_item_price_map(items_df)
        _u_price = safe_float(line.get("price"), 0.0)
        if _u_price <= 0:
            _u_price = _pmap_p.get(str(line.get("item_id", "")).strip(), _pmap_p.get(str(line.get("name", "")).strip(), 0.0))
        line_total = safe_float(line.get("qty")) * _u_price
        rows_html += (
            "<tr>"
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;">{idx}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;font-weight:700;">{line.get("name", "")}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;">{line.get("unit", "")}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;font-weight:700;">{fmt_num(line.get("qty"))}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:center;">{fmt_money(_u_price)}</td>'
            f'<td style="padding:8px;border:1px solid #cbd5e1;text-align:left;font-weight:700;">{fmt_money(line_total)}</td>'
            "</tr>"
        )

    status_label = "تحت التحضير" if normalize_order_status(inv_row.get("status")) == "under_prep" else "تم التسليم"
    pay_label = "نقدي (كاش)" if normalize_payment_type(inv_row.get("payment_type")) == "cash" else "آجل (ذمم)"
    notes_val = str(inv_row.get("notes", "") or "").strip()
    notes_html = f"<div>ملاحظات: <strong>{notes_val}</strong></div>" if notes_val else ""
    disc_html = (
        '<div style="display:flex;justify-content:space-between;color:#be123c;margin-bottom:6px;">'
        f'<span>خصم خاص للعميل:</span><strong>-{fmt_money(m["discount"])}</strong></div>'
        if m["discount"] > 0
        else ""
    )

    proj_name = cfg.get("project_name", "البركة للمخللات")
    proj_addr = cfg.get("project_address", "")
    proj_phone = cfg.get("project_phone", "")
    inv_no_disp = str(inv_row.get("invoice_no") or inv_row.get("id") or "").lstrip("-")
    created_disp = fmt_date(inv_row.get("created_date"))
    delivery_disp = fmt_date(inv_row.get("delivery_date"))
    cust_name_disp = inv_row.get("customer_name") or "عميل"
    cust_phone_disp = inv_row.get("customer_phone") or "-"
    courier_name_disp = inv_row.get("courier_name") or "-"
    goods_sub_disp = fmt_money(m["goods_subtotal"])
    cust_deliv_disp = fmt_money(m["cust_delivery"])
    cust_tot_disp = fmt_money(m["customer_total"])

    html_chunks = [
        '<div class="printable-sheet" dir="rtl">',
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:3px solid #3a512f;padding-bottom:12px;margin-bottom:16px;">',
        "<div>",
        f'<h2 style="margin:0;color:#293722;font-size:22px;font-weight:800;">{proj_name}</h2>',
        f'<div style="font-size:12px;color:#4b5563;margin-top:4px;">{proj_addr}</div>',
        f'<div style="font-size:12px;color:#4b5563;">هاتف: {proj_phone}</div>',
        "</div>",
        '<div style="text-align:left;font-size:12px;color:#1f2937;">',
        '<span style="background:#e5ece0;color:#293722;padding:4px 10px;border-radius:8px;font-weight:800;display:inline-block;margin-bottom:6px;">فاتورة مبيعات وتوزيع</span>',
        f"<div>رقم الفاتورة: <strong>{inv_no_disp}</strong></div>",
        f"<div>تاريخ الفاتورة: <strong>{created_disp}</strong></div>",
        f"<div>تاريخ التسليم: <strong>{delivery_disp}</strong></div>",
        f"<div>الدفع: <strong>{pay_label}</strong></div>",
        "</div>",
        "</div>",
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px;margin-bottom:16px;font-size:12px;">',
        "<div>",
        '<div style="color:#64748b;margin-bottom:3px;">بيانات العميل:</div>',
        f'<div style="font-weight:800;font-size:14px;color:#111827;">{cust_name_disp}</div>',
        f'<div style="color:#4b5563;">الهاتف: {cust_phone_disp}</div>',
        "</div>",
        '<div style="border-right:1px solid #e2e8f0;padding-right:12px;">',
        '<div style="color:#64748b;margin-bottom:3px;">بيانات التوصيل:</div>',
        f'<div style="font-weight:800;font-size:14px;color:#111827;">مندوب التوصيل: {courier_name_disp}</div>',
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
        '<div style="width:300px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:12px;font-size:12px;">',
        '<div style="display:flex;justify-content:space-between;margin-bottom:6px;">',
        f"<span>إجمالي البضاعة قبل الخصم:</span><strong>{goods_sub_disp}</strong>",
        "</div>",
        disc_html,
        '<div style="display:flex;justify-content:space-between;border-bottom:1px solid #cbd5e1;padding-bottom:8px;margin-bottom:8px;">',
        f"<span>رسوم التوصيل:</span><strong>{cust_deliv_disp}</strong>",
        "</div>",
        '<div style="display:flex;justify-content:space-between;font-size:15px;font-weight:800;color:#293722;">',
        f"<span>الإجمالي النهائي المطلوب:</span><span>{cust_tot_disp}</span>",
        "</div>",
        "</div>",
        "</div>",
        "</div>",
    ]
    return "".join(html_chunks)
def main():
    data = cached_load_data()
    cfg = get_settings_map(data.get("settings", pd.DataFrame()))

    if "auth_user" not in st.session_state:
        login_screen(data["users"], cfg)
        return

    user = st.session_state["auth_user"]
    role = user["role"]

    items_df = data["items"].copy().astype(object)
    couriers_df = data["couriers"].copy().astype(object)
    invoices_df = data["invoices"].copy().astype(object)
    settlements_df = data["settlements"].copy().astype(object)
    users_df = data["users"].copy().astype(object)

    # الشريط الجانبي بالهوية الزيتونية والذهبية + أزرار النسخ الاحتياطي JSON
    with st.sidebar:
        st.markdown(
            f"""
            <div style="background:#314228;padding:14px;border-radius:14px;border-right:4px solid #e2b056;margin-bottom:12px;">
                <div style="font-size:16px;font-weight:800;color:#ffffff;">🥒 {cfg.get("project_name", "البركة للمخللات")}</div>
                <div style="font-size:11px;color:#ccd9c3;margin-top:2px;">إدارة التوزيع والشراكة</div>
                <hr style="border-color:#49663a;margin:10px 0;">
                <div style="font-size:13px;font-weight:700;color:#eccb88;">👤 {user['name']}</div>
                <div style="font-size:11px;color:#e5ece0;">{ROLE_LABELS.get(role, role)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if role == "admin":
            st.download_button(
                label="📥 تحميل نسخة JSON كاملة",
                data=build_export_json_payload(data),
                file_name=f"pickles_erp_backup_{date.today().isoformat()}.json",
                mime="application/json",
                use_container_width=True,
            )

        c_sb1, c_sb2 = st.columns(2)
        with c_sb1:
            if st.button("🔄 تحديث", use_container_width=True):
                st.cache_data.clear()
                st.rerun()
        with c_sb2:
            if st.button("🚪 خروج", use_container_width=True):
                del st.session_state["auth_user"]
                st.rerun()

        st.markdown(
            """
            <div style="background:#1f2a19;padding:12px;border-radius:12px;margin-top:14px;font-size:12px;border:1px solid #3a512f;">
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

    # ترويسة الصفحة الرئيسية
    st.markdown(
        f"""
        <div class="brand-header">
            <h1>🥒 {cfg.get("project_name", "البركة للمخللات")} — نظام إدارة التوزيع والمبيعات</h1>
            <p>تاريخ اليوم: {fmt_date(date.today().isoformat())} &nbsp;|&nbsp; الشريك المورد: <strong>{cfg.get("partner_name", "الشريك")}</strong> &nbsp;|&nbsp; قاعدة البيانات: Google Sheets (متصل)</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if role == "admin":
        tabs_list = [
            "لوحة القيادة",
            "نقطة البيع والفواتير",
            "المخزون ووارد الشريك",
            "تصفية المناديب والشريك",
            "المستخدمون والاستيراد",
        ]
    elif role == "partner":
        tabs_list = [
            "المخزون ووارد الشريك",
        ]
    elif role == "staff":
        tabs_list = [
            "نقطة البيع والفواتير",
            "المخزون ووارد الشريك",
        ]
    else:
        tabs_list = [
            "أوردراتي وعهدتي",
        ]

    selected_tab = st.tabs(tabs_list)

    # ---------------------------------------------------------
    # 1. لوحة القيادة (Admin)
    # ---------------------------------------------------------
    if "لوحة القيادة" in tabs_list:
        idx = tabs_list.index("لوحة القيادة")
        with selected_tab[idx]:
            st.subheader("📊 ملخص الأداء والذمم المالية")

            delivered_inv = (
                invoices_df[invoices_df["status"].apply(normalize_order_status) == "delivered"]
                if not invoices_df.empty
                else pd.DataFrame()
            )
            prep_inv = (
                invoices_df[invoices_df["status"].apply(normalize_order_status) == "under_prep"]
                if not invoices_df.empty
                else pd.DataFrame()
            )

            partner_goods_total = 0.0
            delivery_rev_total = 0.0
            courier_fee_total = 0.0
            delivery_profit_total = 0.0
            credit_sales_total = 0.0
            total_discounts = 0.0

            dash_scope = st.radio(
                "نطاق احتساب لوحة القيادة",
                options=["all", "delivered"],
                format_func=lambda x: "كل الفواتير المسجلة (مطابق لملخص الـ HTML)" if x == "all" else "الفواتير المُسلّمة فقط (delivered)",
                horizontal=True,
                key="dash_scope_radio",
            )
            calc_inv_df = invoices_df if dash_scope == "all" else delivered_inv

            if not calc_inv_df.empty:
                for _, r in calc_inv_df.iterrows():
                    m = compute_invoice_metrics(r, items_df)
                    total_discounts += m["discount"]
                    partner_goods_total += m["net_goods_for_partner"]
                    delivery_rev_total += m["cust_delivery"]
                    courier_fee_total += m["courier_fee"]
                    delivery_profit_total += m["delivery_profit"]
                    if normalize_payment_type(r.get("payment_type")) == "credit":
                        credit_sales_total += m["customer_total"]

            partner_paid = (
                settlements_df[settlements_df["type"] == "partner"]["amount"].apply(safe_float).sum()
                if not settlements_df.empty
                else 0.0
            )
            partner_balance = safe_float(partner_goods_total, 0.0) - safe_float(partner_paid, 0.0)

            dash_sold_id = {}
            dash_sold_name = {}
            if not invoices_df.empty:
                for _, _inv in invoices_df.iterrows():
                    for _ln in parse_invoice_items(_inv.get("items_json", "[]")):
                        _q = safe_float(_ln.get("qty"), 0.0)
                        _lid = str(_ln.get("item_id", "") or "").strip()
                        _lnm = str(_ln.get("name", "") or "").strip()
                        if _lid:
                            dash_sold_id[_lid] = dash_sold_id.get(_lid, 0.0) + _q
                        if _lnm:
                            dash_sold_name[_lnm] = dash_sold_name.get(_lnm, 0.0) + _q

            inv_sell_value = 0.0
            if not items_df.empty:
                for _, r in items_df.iterrows():
                    _iid = str(r.get("id", "") or "").strip()
                    _inm = str(r.get("name", "") or "").strip()
                    _tot = safe_float(r.get("stock"), 0.0)
                    _sld = dash_sold_id.get(_iid, dash_sold_name.get(_inm, 0.0))
                    rem_s = max(0.0, _tot - _sld)
                    u_price = safe_float(r.get("price"), 0.0)
                    inv_sell_value += rem_s * u_price

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("صافي مبيعات البضاعة (للشريك)", fmt_money(partner_goods_total), f"المتبقي للشريك: {fmt_money(partner_balance)}")
            c2.metric("قيمة المخزون المتبقي", fmt_money(inv_sell_value), f"فواتير الآجل: {fmt_money(credit_sales_total)}")
            c3.metric("إيراد التوصيل وأجور المناديب", fmt_money(delivery_rev_total), f"أجور المناديب: {fmt_money(courier_fee_total)}")
            c4.metric("صافي ربحك (هامش التوصيل)", fmt_money(delivery_profit_total), f"أوردرات تحت التحضير: {len(prep_inv)}")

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
                            <div style="font-weight:800;color:#eccb88;font-size:14px;">{fmt_money(partner_goods_total)}</div>
                        </div>
                        <div style="background:rgba(255,255,255,0.1);padding:8px;border-radius:10px;">
                            <div style="font-size:11px;color:#ccd9c3;">ربحك الصافي (التوصيل)</div>
                            <div style="font-weight:800;color:#34d399;font-size:14px;">{fmt_money(delivery_profit_total)}</div>
                        </div>
                        <div style="background:rgba(255,255,255,0.1);padding:8px;border-radius:10px;">
                            <div style="font-size:11px;color:#ccd9c3;">إجمالي الخصومات الممنوحة</div>
                            <div style="font-weight:800;color:#fda4af;font-size:14px;">{fmt_money(total_discounts)}</div>
                        </div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            col_chart, col_low = st.columns([2, 1])
            with col_chart:
                st.markdown("#### 📈 تحليل مبيعات الأصناف")
                item_sales_map = {}
                if not items_df.empty:
                    for _, r in items_df.iterrows():
                        item_sales_map[str(r.get("name", ""))] = 0.0
                if not invoices_df.empty:
                    _pmap = get_item_price_map(items_df)
                    for _, inv in invoices_df.iterrows():
                        for line in parse_invoice_items(inv.get("items_json", "[]")):
                            lname = str(line.get("name", "")).strip()
                            lid = str(line.get("item_id", "")).strip()
                            _lp = safe_float(line.get("price"), 0.0)
                            if _lp <= 0:
                                _lp = _pmap.get(lid, _pmap.get(lname, 0.0))
                            amt = safe_float(line.get("qty")) * _lp
                            if lname:
                                item_sales_map[lname] = item_sales_map.get(lname, 0.0) + amt
                if item_sales_map:
                    sorted_items = sorted(item_sales_map.items(), key=lambda kv: kv[1], reverse=True)
                    max_val = max((v for _, v in sorted_items), default=0.0)
                    bars_html = ""
                    for s_name, s_val in sorted_items:
                        pct = (s_val / max_val * 100.0) if max_val > 0 else 0.0
                        bars_html += (
                            '<div style="margin-bottom:10px;">'
                            '<div style="display:flex;justify-content:space-between;align-items:center;font-size:12px;margin-bottom:4px;">'
                            f'<span style="font-weight:700;color:#111827;">{s_name}</span>'
                            f'<span style="font-weight:800;color:#2563eb;">{fmt_money(s_val)}</span>'
                            "</div>"
                            '<div style="background:#e5e7eb;border-radius:999px;height:12px;overflow:hidden;width:100%;">'
                            f'<div style="background:linear-gradient(90deg,#2563eb,#1d4ed8);width:{pct:.1f}%;height:100%;border-radius:999px;"></div>'
                            "</div></div>"
                        )
                    st.markdown(
                        "".join([
                            '<div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:14px;padding:14px 16px;box-shadow:0 1px 4px rgba(0,0,0,0.04);" dir="rtl">',
                            bars_html,
                            "</div>",
                        ]),
                        unsafe_allow_html=True,
                    )
                else:
                    st.info("لا توجد بيانات مبيعات كافية لرسم المخطط.")

            with col_low:
                st.markdown("#### ⚠️ نواقص المخزون والمنتهي")
                if not items_df.empty:
                    low_rows = []
                    for _, r in items_df.iterrows():
                        _iid = str(r.get("id", "") or "").strip()
                        _inm = str(r.get("name", "") or "").strip()
                        _tot = safe_float(r.get("stock"), 0.0)
                        _sld = dash_sold_id.get(_iid, dash_sold_name.get(_inm, 0.0))
                        _rem = _tot - _sld
                        _min = safe_float(r.get("min_stock"), 2.0)
                        if _rem <= _min:
                            low_rows.append({
                                "الصنف": _inm,
                                "الوحدة": str(r.get("unit", "")),
                                "المتبقي": fmt_num(_rem),
                                "الحد الأدنى": fmt_num(_min),
                            })
                    if not low_rows:
                        st.success("جميع الأصناف متوفرة فوق الحد الأدنى.")
                    else:
                        st.dataframe(pd.DataFrame(low_rows), use_container_width=True, hide_index=True)
                else:
                    st.info("لا توجد أصناف مسجلة.")

    # ---------------------------------------------------------
    # 2. حساب البضاعة والشريك (Partner)
    # ---------------------------------------------------------
    if "حساب البضاعة والشريك" in tabs_list:
        idx = tabs_list.index("حساب البضاعة والشريك")
        with selected_tab[idx]:
            st.subheader("🤝 كشف بضاعة ومستحقات الشريك")
            delivered_inv = (
                invoices_df[invoices_df["status"].apply(normalize_order_status) == "delivered"]
                if not invoices_df.empty
                else pd.DataFrame()
            )
            partner_goods_total = (
                sum(compute_invoice_metrics(r, items_df)["net_goods_for_partner"] for _, r in delivered_inv.iterrows())
                if not delivered_inv.empty
                else 0.0
            )
            partner_paid = (
                settlements_df[settlements_df["type"] == "partner"]["amount"].apply(safe_float).sum()
                if not settlements_df.empty
                else 0.0
            )
            partner_rem = safe_float(partner_goods_total, 0.0) - safe_float(partner_paid, 0.0)

            k1, k2, k3 = st.columns(3)
            k1.metric("إجمالي صافي مبيعات البضاعة", fmt_money(partner_goods_total))
            k2.metric("إجمالي المبالغ المستلمة/المحولة", fmt_money(partner_paid))
            k3.metric("الرصيد المتبقي للشريك", fmt_money(partner_rem))

            st.markdown("#### سجل توريدات / دفعات الشريك")
            p_set = settlements_df[settlements_df["type"] == "partner"] if not settlements_df.empty else pd.DataFrame()
            st.dataframe(p_set, use_container_width=True, hide_index=True)

    # ---------------------------------------------------------
    # 3. نقطة البيع والفواتير (Admin / Staff)
    # ---------------------------------------------------------
    if "نقطة البيع والفواتير" in tabs_list:
        idx = tabs_list.index("نقطة البيع والفواتير")
        with selected_tab[idx]:
            st.subheader("🧾 إنشاء فاتورة جديدة وإدارة الفواتير وطباعتها")

            if items_df.empty:
                st.warning("أضف أصنافاً في تبويب المخزون أولاً.")
            else:
                courier_options = {"": "-- اختر المندوب --"}
                for _, c in couriers_df.iterrows():
                    courier_options[str(c["id"])] = str(c["name"])

                with st.form("new_invoice_form", clear_on_submit=True):
                    col1, col2, col3 = st.columns(3)
                    customer_name = col1.text_input("اسم العميل *")
                    customer_phone = col2.text_input("رقم هاتف العميل")
                    selected_courier_id = col3.selectbox(
                        "المندوب",
                        options=list(courier_options.keys()),
                        format_func=lambda x: courier_options.get(x, ""),
                    )

                    col4, col5, col6, col7 = st.columns(4)
                    created_dt = col4.date_input("تاريخ الفاتورة", value=date.today())
                    delivery_dt = col5.date_input("تاريخ التسليم للعميل", value=date.today())
                    order_status = col6.selectbox(
                        "حالة الأوردر",
                        options=["under_prep", "delivered"],
                        format_func=lambda x: "تحت التحضير (لم يستلمه المندوب بعد)" if x == "under_prep" else "تم التسليم للمندوب (مستحق التحصيل)",
                    )
                    payment_type = col7.selectbox(
                        "طريقة الدفع",
                        options=["cash", "credit"],
                        format_func=lambda x: "نقدي (تحصيل فوري)" if x == "cash" else "آجل (مديونية على العميل)",
                    )

                    st.markdown("**الأصناف والكميات:**")
                    item_rows = []
                    for _, it in items_df.iterrows():
                        ic1, ic2, ic3 = st.columns([3, 1, 1])
                        ic1.write(f"**{it['name']}** ({it['unit']}) — متاح: `{fmt_num(it['stock'])}`")
                        qty = ic2.number_input(
                            f"كمية - {it['name']}",
                            min_value=0.0,
                            step=1.0,
                            key=f"qty_{it['id']}",
                        )
                        price = ic3.number_input(
                            f"سعر الوحدة - {it['name']}",
                            min_value=0.0,
                            value=safe_float(it["price"], 0.0),
                            step=1.0,
                            key=f"price_{it['id']}",
                        )
                        if qty > 0:
                            item_rows.append({
                                "item_id": str(it["id"]),
                                "name": str(it["name"]),
                                "unit": str(it["unit"]),
                                "qty": float(qty),
                                "price": float(price),
                                "cost": safe_float(it["cost"], 0.0),
                            })

                    col8, col9, col10 = st.columns(3)
                    discount = col8.number_input("خصم للعميل (ج.م)", min_value=0.0, step=1.0)
                    cust_delivery = col9.number_input("توصيل للعميل في الفاتورة (ج.م)", min_value=0.0, step=1.0)
                    courier_fee = col10.number_input("أجرة المندوب الفعلية (ج.م)", min_value=0.0, step=1.0)
                    notes = st.text_input("ملاحظات الفاتورة")

                    save_inv_btn = st.form_submit_button("💾 حفظ الفاتورة", use_container_width=True)

                if save_inv_btn:
                    if not customer_name.strip():
                        st.error("يرجى إدخال اسم العميل.")
                    elif not item_rows:
                        st.error("يرجى إدخال كمية أكبر من صفر لصنف واحد على الأقل.")
                    else:
                        # حساب المباع الحالي لمعرفة المتبقي الفعلي بدقة قبل حفظ الفاتورة
                        cur_sold_id = {}
                        cur_sold_name = {}
                        if not invoices_df.empty:
                            for _, _inv in invoices_df.iterrows():
                                for _ln in parse_invoice_items(_inv.get("items_json", "[]")):
                                    _q = safe_float(_ln.get("qty"), 0.0)
                                    _lid = str(_ln.get("item_id", "") or "").strip()
                                    _lnm = str(_ln.get("name", "") or "").strip()
                                    if _lid:
                                        cur_sold_id[_lid] = cur_sold_id.get(_lid, 0.0) + _q
                                    if _lnm:
                                        cur_sold_name[_lnm] = cur_sold_name.get(_lnm, 0.0) + _q

                        stock_ok = True
                        for line in item_rows:
                            mask = items_df["id"].astype(str) == line["item_id"]
                            tot_in = safe_float(items_df.loc[mask, "stock"].iloc[0], 0.0)
                            already_sold = cur_sold_id.get(line["item_id"], cur_sold_name.get(line["name"], 0.0))
                            avail = tot_in - already_sold
                            if line["qty"] > avail:
                                st.error(f"الكمية المطلوبة للصنف ({line['name']}) أكبر من المتاح في المخزن ({fmt_num(avail)}).")
                                stock_ok = False
                                break

                        if stock_ok:
                            new_id = f"INV-{uuid.uuid4().hex[:8].upper()}"
                            inv_no = str(len(invoices_df) + 1001)
                            new_inv = pd.DataFrame([{
                                "id": new_id,
                                "invoice_no": inv_no,
                                "customer_id": "",
                                "customer_name": customer_name.strip(),
                                "customer_phone": customer_phone.strip(),
                                "courier_id": selected_courier_id,
                                "courier_name": courier_options.get(selected_courier_id, ""),
                                "created_date": created_dt.isoformat(),
                                "delivery_date": delivery_dt.isoformat(),
                                "status": normalize_order_status(order_status),
                                "payment_type": normalize_payment_type(payment_type),
                                "discount": float(discount),
                                "customer_delivery": float(cust_delivery),
                                "courier_fee": float(courier_fee),
                                "items_json": json.dumps(item_rows, ensure_ascii=False),
                                "notes": notes.strip(),
                            }])
                            invoices_df = pd.concat([invoices_df.astype(object), new_inv.astype(object)], ignore_index=True)
                            save_table("invoices", invoices_df)
                            st.session_state["print_preview_inv_id"] = new_id
                            st.success(f"تم حفظ الفاتورة رقم #{inv_no} بنجاح.")
                            st.rerun()

            # معاينة الفاتورة للطباعة المباشرة (Ctrl+P)
            preview_inv_id = st.session_state.get("print_preview_inv_id")
            if preview_inv_id and not invoices_df.empty:
                matched_inv = invoices_df[invoices_df["id"].astype(str) == str(preview_inv_id)]
                if not matched_inv.empty:
                    st.markdown("---")
                    st.markdown("#### 🖨️ معاينة الفاتورة الجاهزة للطباعة")
                    st.markdown(render_printable_invoice_html(matched_inv.iloc[0], items_df, cfg), unsafe_allow_html=True)
                    p_col1, p_col2 = st.columns([1, 4])
                    with p_col1:
                        st.components.v1.html(
                            """
                            <button onclick="window.parent.print()" style="background:#3a512f;color:#fff;border:none;padding:10px 18px;border-radius:10px;font-family:Cairo,sans-serif;font-weight:700;cursor:pointer;width:100%;">
                                🖨️ طباعة الفاتورة الآن
                            </button>
                            """,
                            height=52,
                        )
                    with p_col2:
                        if st.button("إغلاق معاينة الطباعة", key="close_print_preview"):
                            del st.session_state["print_preview_inv_id"]
                            st.rerun()

            st.divider()
            st.markdown("#### سجل الفواتير وتسليم الأوردرات للمناديب وطباعتها")
            if not invoices_df.empty:
                for idx_row, inv in invoices_df.iloc[::-1].iterrows():
                    m = compute_invoice_metrics(inv, items_df)
                    cur_status = normalize_order_status(inv.get("status"))
                    status_badge = "⏳ تحت التحضير" if cur_status == "under_prep" else "✅ تم التسليم للمندوب"
                    with st.expander(
                        f"فاتورة #{inv['invoice_no']} | {inv['customer_name']} | المندوب: {inv['courier_name'] or '-'} | تسليم: {fmt_date(inv['delivery_date'])} | {status_badge} | إجمالي العميل: {fmt_money(m['customer_total'])}"
                    ):
                        lines = parse_invoice_items(inv.get("items_json", "[]"))
                        if lines:
                            normalized_lines = [
                                {
                                    "الصنف": row.get("name") or row.get("item_name") or row.get("title") or "صنف",
                                    "الوحدة": row.get("unit") or "وحدة",
                                    "الكمية": fmt_num(row.get("qty") if row.get("qty") is not None else row.get("quantity", 0)),
                                    "سعر الوحدة": fmt_money(
                                        (safe_float(row.get("price") if row.get("price") is not None else row.get("unit_price", 0), 0.0))
                                        or get_item_price_map(items_df).get(str(row.get("item_id", "")).strip(), get_item_price_map(items_df).get(str(row.get("name", "")).strip(), 0.0))
                                    ),
                                }
                                for row in lines
                                if isinstance(row, dict)
                            ]
                            if normalized_lines:
                                st.table(pd.DataFrame(normalized_lines))
                            else:
                                st.info("لا توجد بنود تفصيلية في هذا السجل.")
                        else:
                            st.info("لا توجد بنود في هذا السجل.")

                        st.write(
                            f"إجمالي البضاعة: **{fmt_money(m['goods_subtotal'])}** | "
                            f"الخصم: **{fmt_money(m['discount'])}** | "
                            f"توصيل للعميل: **{fmt_money(m['cust_delivery'])}** | "
                            f"صافي المطلوب من العميل: **{fmt_money(m['customer_total'])}**"
                        )

                        act_c1, act_c2, act_c3 = st.columns(3)
                        with act_c1:
                            if st.button("🖨️ معاينة وطباعة الفاتورة", key=f"print_{inv['id']}", use_container_width=True):
                                st.session_state["print_preview_inv_id"] = str(inv["id"])
                                st.rerun()
                        with act_c2:
                            if cur_status == "under_prep":
                                if st.button("🚚 تسليم للمندوب الآن", key=f"deliver_{inv['id']}", use_container_width=True):
                                    invoices_df.loc[idx_row, "status"] = "delivered"
                                    save_table("invoices", invoices_df)
                                    st.success("تم تحويل حالة الأوردر إلى: تم التسليم للمندوب.")
                                    st.rerun()
                        with act_c3:
                            if role == "admin":
                                if st.button("🗑️ حذف الفاتورة", key=f"del_inv_{inv['id']}", use_container_width=True):
                                    invoices_df = invoices_df.drop(index=idx_row)
                                    save_table("invoices", invoices_df)
                                    st.success("تم حذف الفاتورة وإعادة الكميات للمخزون.")
                                    st.rerun()

    # ---------------------------------------------------------
    # 4. المخزون ووارد الشريك (Admin / Partner / Staff)
    # ---------------------------------------------------------
    if "المخزون ووارد الشريك" in tabs_list:
        idx = tabs_list.index("المخزون ووارد الشريك")
        with selected_tab[idx]:
            st.subheader("📦 إدارة المخزون والوارد والنواقص")

            if role in ("admin", "staff"):
                with st.form("add_or_restock_item", clear_on_submit=True):
                    st.markdown("**إضافة صنف جديد أو توريد كمية لصنف قائم**")
                    c1, c2, c3, c4, c5 = st.columns(5)
                    name = c1.text_input("اسم الصنف *")
                    unit = c2.text_input("الوحدة", value="جردل")
                    cost = c3.number_input("سعر التكلفة (الشريك)", min_value=0.0, step=1.0)
                    price = c4.number_input("سعر البيع", min_value=0.0, step=1.0)
                    add_qty = c5.number_input("الكمية الموردة / الرصيد", min_value=0.0, step=1.0)
                    min_stock = st.number_input("حد التنبيه للنواقص", min_value=0.0, value=5.0, step=1.0)
                    sub_item = st.form_submit_button("حفظ في المخزون", use_container_width=True)

                if sub_item and name.strip():
                    existing_mask = items_df["name"].astype(str).str.strip() == name.strip()
                    if existing_mask.any():
                        cur_stock = safe_float(items_df.loc[existing_mask, "stock"].iloc[0], 0.0)
                        items_df.loc[existing_mask, "stock"] = cur_stock + float(add_qty)
                        if cost > 0:
                            items_df.loc[existing_mask, "cost"] = float(cost)
                        if price > 0:
                            items_df.loc[existing_mask, "price"] = float(price)
                        items_df.loc[existing_mask, "min_stock"] = float(min_stock)
                    else:
                        new_it = pd.DataFrame([{
                            "id": f"ITM-{uuid.uuid4().hex[:6].upper()}",
                            "name": name.strip(),
                            "unit": unit.strip() or "وحدة",
                            "cost": float(cost),
                            "price": float(price),
                            "stock": float(add_qty),
                            "min_stock": float(min_stock),
                        }])
                        items_df = pd.concat([items_df.astype(object), new_it.astype(object)], ignore_index=True)
                    save_table("items", items_df)
                    st.success("تم تحديث المخزون بنجاح.")
                    st.rerun()

            # حساب المباع (الصادر) لكل صنف من الفواتير (مطابق لنسخة HTML: الفواتير المُسلّمة فقط افتراضياً)
            sold_scope = st.radio(
                "مرجع احتساب المباع (الصادر)",
                options=["delivered", "all"],
                format_func=lambda x: "الفواتير المُسلّمة فقط (مطابق لنسخة HTML)" if x == "delivered" else "كل الفواتير (شامل تحت التحضير)",
                horizontal=True,
                key="stock_sold_scope_radio",
            )
            sold_source_df = (
                invoices_df[invoices_df["status"].apply(normalize_order_status) == "delivered"]
                if (sold_scope == "delivered" and not invoices_df.empty)
                else invoices_df
            )
            sold_by_item_id = {}
            sold_by_item_name = {}
            if sold_source_df is not None and not sold_source_df.empty:
                for _, inv in sold_source_df.iterrows():
                    for line in parse_invoice_items(inv.get("items_json", "[]")):
                        q = safe_float(line.get("qty"), 0.0)
                        lid = str(line.get("item_id", "") or "").strip()
                        lname = str(line.get("name", "") or "").strip()
                        if lid:
                            sold_by_item_id[lid] = sold_by_item_id.get(lid, 0.0) + q
                        if lname:
                            sold_by_item_name[lname] = sold_by_item_name.get(lname, 0.0) + q

            st.markdown("#### جدول أرصدة الأصناف الحالية")
            filter_mode = st.selectbox(
                "تصفية الأصناف",
                options=["all", "low", "out"],
                format_func=lambda x: {
                    "all": "عرض كل الأصناف",
                    "low": "النواقص والأصناف المنتهية فقط",
                    "out": "الأصناف المنتهية تماماً (0)",
                }[x],
                label_visibility="collapsed",
            )

            if items_df.empty:
                st.info("لا توجد أصناف مسجلة في المخزون حالياً.")
            else:
                table_rows_html = ""
                for idx_it, r in items_df.iterrows():
                    iid = str(r.get("id", "") or "").strip()
                    iname = str(r.get("name", "") or "").strip()
                    iunit = str(r.get("unit", "برطمان") or "برطمان").strip()
                    raw_cost = safe_float(r.get("cost"), 0.0)
                    raw_price = safe_float(r.get("price"), 0.0)
                    partner_unit_price = raw_cost if raw_cost > 0 else raw_price
                    total_in = max(0.0, safe_float(r.get("stock"), 0.0))
                    min_st = safe_float(r.get("min_stock"), 2.0)
                    sold_qty = sold_by_item_id.get(iid, sold_by_item_name.get(iname, 0.0))
                    rem_stock = total_in - sold_qty
                    is_out = rem_stock <= 0
                    is_low = (not is_out) and (rem_stock <= min_st)

                    if filter_mode == "low" and not (is_out or is_low):
                        continue
                    if filter_mode == "out" and not is_out:
                        continue

                    rem_val = max(0.0, rem_stock) * partner_unit_price
                    if is_out:
                        status_badge = (
                            '<span style="background:#fee2e2;color:#b91c1c;border:1px solid #fecaca;'
                            'padding:3px 12px;border-radius:999px;font-weight:700;font-size:12px;">منتهي (0)</span>'
                        )
                        stock_pill = (
                            f'<span style="background:#fee2e2;color:#b91c1c;font-weight:800;'
                            f'padding:3px 10px;border-radius:8px;display:inline-block;">{fmt_num(rem_stock)}</span>'
                        )
                    elif is_low:
                        status_badge = (
                            '<span style="background:#fef3c7;color:#b45309;border:1px solid #fde68a;'
                            'padding:3px 12px;border-radius:999px;font-weight:700;font-size:12px;">ناقص</span>'
                        )
                        stock_pill = (
                            f'<span style="background:#fef3c7;color:#b45309;font-weight:800;'
                            f'padding:3px 10px;border-radius:8px;display:inline-block;">{fmt_num(rem_stock)}</span>'
                        )
                    else:
                        status_badge = (
                            '<span style="background:#dcfce7;color:#15803d;border:1px solid #bbf7d0;'
                            'padding:3px 12px;border-radius:999px;font-weight:700;font-size:12px;">متوفر</span>'
                        )
                        stock_pill = (
                            f'<span style="background:#dcfce7;color:#15803d;font-weight:800;'
                            f'padding:3px 10px;border-radius:8px;display:inline-block;">{fmt_num(rem_stock)}</span>'
                        )

                    row_bg = "#f9fafb" if int(idx_it) % 2 == 1 else "#ffffff"
                    table_rows_html += (
                        f'<tr style="background:{row_bg};border-bottom:1px solid #e5e7eb;">'
                        f'<td style="padding:11px 12px;font-weight:700;color:#111827;">{iname}</td>'
                        f'<td style="padding:11px 12px;color:#4b5563;">{iunit}</td>'
                        f'<td style="padding:11px 12px;font-weight:700;color:#1f2937;">{fmt_money(partner_unit_price)}</td>'
                        f'<td style="padding:11px 12px;color:#1f2937;">{fmt_num(total_in)}</td>'
                        f'<td style="padding:11px 12px;color:#2563eb;font-weight:700;">{fmt_num(sold_qty)}</td>'
                        f'<td style="padding:11px 12px;">{stock_pill}</td>'
                        f'<td style="padding:11px 12px;">{status_badge}</td>'
                        f'<td style="padding:11px 12px;font-weight:700;color:#111827;">{fmt_money(rem_val)}</td>'
                        "</tr>"
                    )

                stock_table_html = "".join([
                    '<div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:14px;overflow-x:auto;margin-top:10px;box-shadow:0 1px 4px rgba(0,0,0,0.04);" dir="rtl">',
                    '<table style="width:100%;border-collapse:collapse;font-size:13px;">',
                    '<thead><tr style="background:#f8fafc;border-bottom:1px solid #e5e7eb;color:#475569;font-size:12px;">',
                    '<th style="padding:11px 12px;">اسم الصنف</th>',
                    '<th style="padding:11px 12px;">الوحدة</th>',
                    '<th style="padding:11px 12px;">سعر البضاعة (للشريك)</th>',
                    '<th style="padding:11px 12px;">إجمالي الوارد</th>',
                    '<th style="padding:11px 12px;">المباع (الصادر)</th>',
                    '<th style="padding:11px 12px;">المتبقي الفعلي</th>',
                    '<th style="padding:11px 12px;">الحالة</th>',
                    '<th style="padding:11px 12px;">قيمة المتبقي بالمخزن</th>',
                    "</tr></thead>",
                    f"<tbody>{table_rows_html}</tbody>",
                    "</table></div>",
                ])
                st.markdown(stock_table_html, unsafe_allow_html=True)

                with st.expander("🔍 كشف الفواتير المحتسبة في «المباع (الصادر)» لمراجعة أي فرق"):
                    audit_rows = []
                    if not invoices_df.empty:
                        for _, _inv in invoices_df.iterrows():
                            _st = normalize_order_status(_inv.get("status"))
                            _counted = (_st == "delivered") if sold_scope == "delivered" else (_st != "cancelled")
                            _lns = parse_invoice_items(_inv.get("items_json", "[]"))
                            _items_txt = " ، ".join(
                                f"{ln.get('name', '')} ({fmt_num(ln.get('qty', 0))})"
                                for ln in _lns
                                if safe_float(ln.get("qty"), 0.0) > 0
                            )
                            audit_rows.append({
                                "رقم الفاتورة": str(_inv.get("invoice_no") or _inv.get("id") or ""),
                                "العميل": str(_inv.get("customer_name") or ""),
                                "التاريخ": fmt_date(str(_inv.get("delivery_date") or _inv.get("created_date") or "")),
                                "الحالة": "تم التسليم" if _st == "delivered" else ("تحت التحضير" if _st == "under_prep" else "ملغي"),
                                "محتسبة في المباع؟": "✅ نعم" if _counted else "❌ لا",
                                "الأصناف والكميات": _items_txt,
                            })
                    if audit_rows:
                        st.dataframe(pd.DataFrame(audit_rows), use_container_width=True, hide_index=True)
                    else:
                        st.info("لا توجد فواتير مسجلة.")

                if role in ("admin", "staff"):
                    with st.expander("✏️ تعديل إجمالي الوارد أو سعر صنف قائم"):
                        edit_map = {
                            str(r["id"]): f"{r['name']} ({r['unit']}) — إجمالي الوارد: {fmt_num(r['stock'])}"
                            for _, r in items_df.iterrows()
                        }
                        sel_edit_id = st.selectbox(
                            "اختر الصنف للتعديل",
                            options=list(edit_map.keys()),
                            format_func=lambda x: edit_map.get(x, ""),
                            key="edit_stock_select",
                        )
                        cur_row = items_df[items_df["id"].astype(str) == str(sel_edit_id)].iloc[0]
                        ec1, ec2, ec3 = st.columns(3)
                        new_total_in = ec1.number_input(
                            "إجمالي الوارد الجديد",
                            min_value=0.0,
                            value=max(0.0, safe_float(cur_row.get("stock"), 0.0)),
                            step=1.0,
                            key="edit_rem_stock_val",
                        )
                        new_unit_cost = ec2.number_input(
                            "سعر البضاعة (للشريك)",
                            min_value=0.0,
                            value=max(0.0, safe_float(cur_row.get("cost") or cur_row.get("price"), 0.0)),
                            step=1.0,
                            key="edit_unit_cost_val",
                        )
                        new_min_st = ec3.number_input(
                            "حد التنبيه للنواقص",
                            min_value=0.0,
                            value=max(0.0, safe_float(cur_row.get("min_stock"), 2.0)),
                            step=1.0,
                            key="edit_min_stock_val",
                        )
                        if st.button("💾 حفظ تعديل الصنف", key="save_edit_stock_btn"):
                            mask_ed = items_df["id"].astype(str) == str(sel_edit_id)
                            items_df.loc[mask_ed, "stock"] = float(new_total_in)
                            items_df.loc[mask_ed, "cost"] = float(new_unit_cost)
                            items_df.loc[mask_ed, "min_stock"] = float(new_min_st)
                            save_table("items", items_df)
                            st.success("تم تحديث بيانات الصنف بنجاح.")
                            st.rerun()

                if role == "admin":
                    with st.expander("🗑️ حذف صنف من المخزون"):
                        del_map = {
                            str(r["id"]): f"{r['name']} ({r['unit']}) — وارد: {fmt_num(r['stock'])}"
                            for _, r in items_df.iterrows()
                        }
                        del_iid = st.selectbox("اختر الصنف المراد حذفه", options=list(del_map.keys()), format_func=lambda x: del_map.get(x, ""))
                        if st.button("تأكيد حذف الصنف", key="confirm_delete_stock_item"):
                            cleaned_items = items_df[items_df["id"].astype(str) != str(del_iid)]
                            save_table("items", cleaned_items)
                            st.success("تم حذف الصنف من المخزون.")
                            st.rerun()
    # ---------------------------------------------------------
    # 5. تصفية المناديب والشريك (Admin)
    # ---------------------------------------------------------
    if "تصفية المناديب والشريك" in tabs_list:
        idx = tabs_list.index("تصفية المناديب والشريك")
        with selected_tab[idx]:
            st.subheader("🚚 تصفية عهدة المناديب بالتاريخ وتوريدات الشريك")

            f1, f2 = st.columns(2)
            filter_delivery_date = f1.date_input("تاريخ التسليم المطلوب تصفيته", value=date.today())
            courier_filter_map = {"ALL": "كل المناديب"}
            for _, c in couriers_df.iterrows():
                courier_filter_map[str(c["id"])] = str(c["name"])
            selected_c_filter = f2.selectbox(
                "اختر المندوب",
                options=list(courier_filter_map.keys()),
                format_func=lambda x: courier_filter_map.get(x, ""),
            )

            delivered_inv = (
                invoices_df[invoices_df["status"].apply(normalize_order_status) == "delivered"]
                if not invoices_df.empty
                else pd.DataFrame()
            )
            day_inv = (
                delivered_inv[delivered_inv["delivery_date"].astype(str).str[:10] == filter_delivery_date.isoformat()]
                if not delivered_inv.empty
                else pd.DataFrame()
            )
            if selected_c_filter != "ALL" and not day_inv.empty:
                day_inv = day_inv[day_inv["courier_id"].astype(str) == selected_c_filter]

            st.markdown(f"#### كشف أوردرات التسليم بتاريخ: {fmt_date(filter_delivery_date.isoformat())} (المُسلمة فقط)")
            if day_inv.empty:
                st.info("لا توجد أوردرات مُسلمة للمناديب في هذا التاريخ.")
            else:
                summary_rows = []
                total_collect_day = 0.0
                total_fee_day = 0.0
                total_net_remit_day = 0.0
                for _, r in day_inv.iterrows():
                    m = compute_invoice_metrics(r, items_df)
                    total_collect_day += m["courier_collect"]
                    total_fee_day += m["courier_fee"]
                    total_net_remit_day += m["courier_net_to_remit"]
                    summary_rows.append({
                        "رقم الفاتورة": r["invoice_no"],
                        "العميل": r["customer_name"],
                        "المندوب": r["courier_name"],
                        "تحصيل العميل": fmt_money(m["courier_collect"]),
                        "أجرة المندوب": fmt_money(m["courier_fee"]),
                        "صافي توريد المندوب": fmt_money(m["courier_net_to_remit"]),
                    })
                st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

                m1, m2, m3 = st.columns(3)
                m1.metric("إجمالي التحصيل من العملاء", fmt_money(total_collect_day))
                m2.metric("إجمالي أجرة المناديب", fmt_money(total_fee_day))
                m3.metric("صافي المطلوب توريده للإدارة اليوم", fmt_money(total_net_remit_day))

            st.divider()
            st.markdown("#### تسجيل توريد عهدة أو دفعة للشريك")
            with st.form("add_settlement_form", clear_on_submit=True):
                s1, s2, s3, s4 = st.columns(4)
                st_type = s1.selectbox(
                    "نوع التوريد",
                    options=["courier", "partner"],
                    format_func=lambda x: "توريد عهدة من مندوب" if x == "courier" else "تحويل/دفعة للشريك",
                )
                party_options = {}
                for _, c in couriers_df.iterrows():
                    party_options[str(c["id"])] = str(c["name"])
                party_options["PARTNER"] = cfg.get("partner_name", "الشريك")

                party_id = s2.selectbox(
                    "الجهة",
                    options=list(party_options.keys()),
                    format_func=lambda x: party_options.get(x, ""),
                )
                amount = s3.number_input("المبلغ (ج.م)", min_value=0.0, step=1.0)
                st_date = s4.date_input("تاريخ التوريد", value=date.today())
                st_notes = st.text_input("ملاحظات التوريد")
                sub_set = st.form_submit_button("إضافة سجل التوريد", use_container_width=True)

            if sub_set and amount > 0:
                new_s = pd.DataFrame([{
                    "id": f"SET-{uuid.uuid4().hex[:6].upper()}",
                    "type": st_type,
                    "party_id": party_id,
                    "party_name": party_options.get(party_id, ""),
                    "amount": float(amount),
                    "date": st_date.isoformat(),
                    "method": "نقدي/تحويل",
                    "status": "معتمد",
                    "notes": st_notes.strip(),
                }])
                settlements_df = pd.concat([settlements_df.astype(object), new_s.astype(object)], ignore_index=True)
                save_table("settlements", settlements_df)
                st.success("تم تسجيل التوريد بنجاح.")
                st.rerun()

            if not settlements_df.empty:
                st.markdown("#### سجل التوريدات المسجلة")
                st.dataframe(settlements_df, use_container_width=True, hide_index=True)

    # ---------------------------------------------------------
    # 6. أوردراتي وعهدتي (Courier)
    # ---------------------------------------------------------
    if "أوردراتي وعهدتي" in tabs_list:
        idx = tabs_list.index("أوردراتي وعهدتي")
        with selected_tab[idx]:
            st.subheader(f"📦 أوردراتي وعهدتي — {user['name']}")
            cid = str(user.get("courier_id", "")).strip()
            my_inv = (
                invoices_df[invoices_df["courier_id"].astype(str) == cid]
                if cid and not invoices_df.empty
                else pd.DataFrame()
            )
            my_deliv = (
                my_inv[my_inv["status"].apply(normalize_order_status) == "delivered"]
                if not my_inv.empty
                else pd.DataFrame()
            )

            total_collect = (
                sum(compute_invoice_metrics(r, items_df)["courier_collect"] for _, r in my_deliv.iterrows())
                if not my_deliv.empty
                else 0.0
            )
            total_fee = (
                sum(compute_invoice_metrics(r, items_df)["courier_fee"] for _, r in my_deliv.iterrows())
                if not my_deliv.empty
                else 0.0
            )
            total_net = (
                sum(compute_invoice_metrics(r, items_df)["courier_net_to_remit"] for _, r in my_deliv.iterrows())
                if not my_deliv.empty
                else 0.0
            )
            my_paid = (
                settlements_df[
                    (settlements_df["type"] == "courier") & (settlements_df["party_id"].astype(str) == cid)
                ]["amount"]
                .apply(safe_float)
                .sum()
                if not settlements_df.empty
                else 0.0
            )

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("تحصيل أوردراتي المُسلمة", fmt_money(total_collect))
            c2.metric("أجرتي المستحقة", fmt_money(total_fee))
            c3.metric("صافي التوريد المستحق", fmt_money(total_net))
            c4.metric("المورد فعلياً / المتبقي", f"{fmt_num(my_paid)} / {fmt_money(total_net - my_paid)}")

            if not my_inv.empty:
                st.dataframe(
                    my_inv[["invoice_no", "customer_name", "customer_phone", "delivery_date", "status", "notes"]],
                    use_container_width=True,
                    hide_index=True,
                )

    # ---------------------------------------------------------
    # 7. المستخدمون والاستيراد (Admin)
    # ---------------------------------------------------------
    if "المستخدمون والاستيراد" in tabs_list:
        idx = tabs_list.index("المستخدمون والاستيراد")
        with selected_tab[idx]:
            st.subheader("👥 إدارة حسابات الأقسام واستيراد بيانات النسخة السابقة")

            with st.form("add_user_form", clear_on_submit=True):
                u1, u2, u3, u4 = st.columns(4)
                new_u = u1.text_input("اسم المستخدم *")
                new_p = u2.text_input("كلمة المرور *")
                new_n = u3.text_input("الاسم الظاهر *")
                new_r = u4.selectbox("الصلاحية", options=list(ROLE_LABELS.keys()), format_func=lambda x: ROLE_LABELS[x])

                c_map = {"": "غير مرتبط بمندوب"}
                for _, c in couriers_df.iterrows():
                    c_map[str(c["id"])] = str(c["name"])
                linked_cid = st.selectbox("ربط بحساب مندوب (في حالة دور المندوب)", options=list(c_map.keys()), format_func=lambda x: c_map.get(x, ""))
                add_u_btn = st.form_submit_button("إضافة مستخدم", use_container_width=True)

            if add_u_btn and new_u.strip() and new_p.strip():
                new_user_row = pd.DataFrame([{
                    "username": new_u.strip(),
                    "password": new_p.strip(),
                    "name": new_n.strip() or new_u.strip(),
                    "role": new_r,
                    "courier_id": linked_cid,
                }])
                users_df = pd.concat([users_df.astype(object), new_user_row.astype(object)], ignore_index=True)
                save_table("users", users_df)
                st.success("تم إضافة المستخدم بنجاح.")
                st.rerun()

            st.dataframe(users_df[["username", "name", "role", "courier_id"]], use_container_width=True, hide_index=True)

            st.divider()
            st.markdown("#### 📥 استيراد نسخة احتياطية JSON من النسخة السابقة")
            uploaded_json = st.file_uploader("اختر ملف JSON المصدر من النظام السابق", type=["json"])
            if uploaded_json is not None and st.button("بدء استيراد البيانات إلى Google Sheets", use_container_width=True):
                try:
                    raw_bytes = uploaded_json.getvalue()
                    try:
                        text_content = raw_bytes.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        text_content = raw_bytes.decode("cp1256", errors="replace")
                    legacy_obj = json.loads(text_content)
                    import_legacy_json(legacy_obj, data)
                    st.success("تم استيراد بياناتك السابقة بنجاح إلى Google Sheets دون حذف بياناتك الحالية.")
                    st.rerun()
                except Exception as e:
                    st.error(f"حدث خطأ أثناء قراءة الملف: {e}")


if __name__ == "__main__":
    main()
