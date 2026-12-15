import hashlib
import json
import os
import uuid
from datetime import date, timedelta
import pandas as pd
import requests
import streamlit as st

st.set_page_config(
    page_title="نظام إدارة توزيع ومبيعات المخللات",
    page_icon="🫙",
    layout="wide",
    initial_sidebar_state="expanded",
)

LOCAL_CACHE_FILE = "teta_3ayda_sheet_cache.json"
DEFAULT_WEBAPP_URL = ""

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


def offset_date_iso(days_offset: int) -> str:
    return (date.today() + timedelta(days=days_offset)).isoformat()


def fmt_date_ddmmyyyy(iso_str: str) -> str:
    if not iso_str:
        return "-"
    s = str(iso_str).strip()[:10]
    parts = s.split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return s


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:7].upper()}"


def hash_pin(pin: str) -> str:
    return hashlib.sha256(str(pin or "").strip().encode("utf-8")).hexdigest()


def normalize_order_status(raw_status) -> str:
    if raw_status in ("under_prep", "preparing"):
        return "under_prep"
    return "delivered"


def default_users() -> list:
    return [
        {
            "id": "usr-admin",
            "name": "المدير العام",
            "username": "admin",
            "pinHash": hash_pin("1234"),
            "role": "admin",
            "active": True,
        },
        {
            "id": "usr-cashier",
            "name": "مسؤول المبيعات والتحصيل",
            "username": "sales",
            "pinHash": hash_pin("2222"),
            "role": "sales",
            "active": True,
        },
        {
            "id": "usr-partner",
            "name": "الشريك المورد",
            "username": "partner",
            "pinHash": hash_pin("3333"),
            "role": "partner",
            "active": True,
        },
    ]


ROLE_PERMISSIONS = {
    "admin": {"dashboard", "pos", "invoices", "inventory", "accounting", "people", "reports", "settings"},
    "sales": {"dashboard", "pos", "invoices", "people"},
    "partner": {"dashboard", "inventory", "accounting", "reports"},
}

ROLE_LABELS = {
    "admin": "مدير النظام (صلاحيات كاملة)",
    "sales": "مبيعات وفواتير وعملاء",
    "partner": "شريك (مخزون وتوريد وتقارير)",
}


def build_initial_data(webapp_url: str = "") -> dict:
    today = today_iso()
    yesterday = offset_date_iso(-1)
    two_days_ago = offset_date_iso(-2)
    tomorrow = offset_date_iso(1)

    return {
        "settings": {
            "projectName": "تيتا عايدة للمخللات",
            "projectPhone": "01098765432",
            "projectAddress": "القاهرة - مخزن التوزيع",
            "partnerName": "الشريك المورد",
            "sheetWebAppUrl": webapp_url or DEFAULT_WEBAPP_URL,
            "autoSyncOnSave": True,
        },
        "users": default_users(),
        "products": [
            {"id": "p1", "name": "مخلل مشكل", "unit": "جردل 10 كيلو", "sellPrice": 185, "minStock": 10},
            {"id": "p2", "name": "زيتون كلاماتا", "unit": "جردل 5 كيلو", "sellPrice": 350, "minStock": 5},
            {"id": "p3", "name": "خيار مخلل", "unit": "جردل 10 كيلو", "sellPrice": 210, "minStock": 8},
            {"id": "p4", "name": "ليمون معصفر", "unit": "جردل 5 كيلو", "sellPrice": 240, "minStock": 5},
        ],
        "supplyVouchers": [
            {"id": "SUP-101", "date": two_days_ago, "productId": "p1", "qty": 25, "unitPrice": 185, "total": 4625, "notes": "توريد أولي"},
            {"id": "SUP-102", "date": two_days_ago, "productId": "p2", "qty": 18, "unitPrice": 350, "total": 6300, "notes": "توريد أولي"},
            {"id": "SUP-103", "date": yesterday, "productId": "p3", "qty": 24, "unitPrice": 210, "total": 5040, "notes": "توريد أولي"},
            {"id": "SUP-104", "date": yesterday, "productId": "p4", "qty": 15, "unitPrice": 240, "total": 3600, "notes": "توريد أولي"},
        ],
        "couriers": [
            {"id": "c1", "name": "كابتن أحمد حسن", "phone": "01011223344", "rateType": "fixed", "rateVal": 25, "defaultClientFee": 45},
            {"id": "c2", "name": "كابتن كريم عادل", "phone": "01122334455", "rateType": "fixed", "rateVal": 30, "defaultClientFee": 50},
        ],
        "customers": [
            {"id": "cust1", "name": "مطعم أبو شقرة للمشويات", "phone": "01055566677", "area": "مصر الجديدة", "address": "شارع الميرغني"},
            {"id": "cust2", "name": "سوبر ماركت أولاد رجب", "phone": "01144433322", "area": "مدينة نصر", "address": "الحي العاشر"},
        ],
        "invoices": [
            {
                "id": "INV-1001",
                "date": yesterday,
                "deliveryDate": yesterday,
                "orderStatus": "delivered",
                "customerId": "cust1",
                "customerName": "مطعم أبو شقرة للمشويات",
                "customerPhone": "01055566677",
                "courierId": "c1",
                "paymentType": "cash",
                "items": [
                    {"productId": "p2", "name": "زيتون كلاماتا", "unit": "جردل 5 كيلو", "qty": 6, "sellPrice": 350},
                    {"productId": "p3", "name": "خيار مخلل", "unit": "جردل 10 كيلو", "qty": 8, "sellPrice": 210},
                ],
                "goodsSubtotal": 3780,
                "discount": 80,
                "netGoodsTotal": 3700,
                "deliveryFee": 45,
                "courierWage": 25,
                "deliveryProfit": 20,
                "grandTotal": 3745,
                "notes": "",
            },
            {
                "id": "INV-1002",
                "date": today,
                "deliveryDate": tomorrow,
                "orderStatus": "under_prep",
                "customerId": "cust2",
                "customerName": "سوبر ماركت أولاد رجب",
                "customerPhone": "01144433322",
                "courierId": "c2",
                "paymentType": "cash",
                "items": [
                    {"productId": "p1", "name": "مخلل مشكل", "unit": "جردل 10 كيلو", "qty": 10, "sellPrice": 185},
                ],
                "goodsSubtotal": 1850,
                "discount": 0,
                "netGoodsTotal": 1850,
                "deliveryFee": 50,
                "courierWage": 30,
                "deliveryProfit": 20,
                "grandTotal": 1900,
                "notes": "تجهيز للتسليم غداً",
            },
        ],
        "partnerSettlements": [
            {"id": "PS-101", "date": today, "amount": 2000, "method": "انستاباي / تحويل بنكي", "status": "completed", "notes": "توريد دفعة للشريك"},
        ],
        "settlements": [
            {"id": "CS-101", "courierId": "c1", "date": today, "amount": 1500, "method": "نقدي (كاش)", "status": "completed", "notes": "توريد عهدة"},
        ],
    }


def normalize_sheet_payload(parsed: dict, fallback_url: str = "") -> dict:
    src = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
    raw_settings = src.get("settings") or {}

    resolved_url = (
        str(raw_settings.get("sheetWebAppUrl") or "").strip()
        or str(fallback_url or "").strip()
        or str(st.secrets.get("SHEET_WEBAPP_URL", "") if hasattr(st, "secrets") else "").strip()
    )

    settings = {
        "projectName": str(raw_settings.get("projectName") or "تيتا عايدة للمخللات").strip(),
        "projectPhone": str(raw_settings.get("projectPhone") or "").strip(),
        "projectAddress": str(raw_settings.get("projectAddress") or "").strip(),
        "partnerName": str(raw_settings.get("partnerName") or "الشريك المورد").strip(),
        "sheetWebAppUrl": resolved_url,
        "autoSyncOnSave": bool(raw_settings.get("autoSyncOnSave", True)),
    }

    users = []
    for u in src.get("users") or []:
        if isinstance(u, dict) and u.get("username"):
            p_hash = str(u.get("pinHash") or u.get("pin_hash") or "").strip()
            if not p_hash and u.get("pin"):
                p_hash = hash_pin(str(u.get("pin")))
            if not p_hash:
                p_hash = hash_pin("1234")
            role_val = str(u.get("role") or "sales").strip()
            if role_val not in ROLE_PERMISSIONS:
                role_val = "sales"
            users.append({
                "id": str(u.get("id") or uid("USR")),
                "name": str(u.get("name") or u.get("username")).strip(),
                "username": str(u.get("username")).strip().lower(),
                "pinHash": p_hash,
                "role": role_val,
                "active": bool(u.get("active", True)),
            })
    if not users:
        users = default_users()

    products = []
    for p in src.get("products") or []:
        if isinstance(p, dict) and p.get("name"):
            products.append({
                "id": str(p.get("id") or uid("PRD")),
                "name": str(p.get("name")).strip(),
                "unit": str(p.get("unit") or "جردل 10 كيلو").strip(),
                "sellPrice": max(0, to_int(p.get("sellPrice") if p.get("sellPrice") is not None else p.get("price"), 0)),
                "minStock": max(0, to_int(p.get("minStock") if p.get("minStock") is not None else p.get("min_stock"), 5)),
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

    couriers = []
    for c in src.get("couriers") or []:
        if isinstance(c, dict) and c.get("name"):
            couriers.append({
                "id": str(c.get("id") or uid("COUR")),
                "name": str(c.get("name")).strip(),
                "phone": str(c.get("phone") or ""),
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
        raw_items = inv.get("items")
        if isinstance(raw_items, str) and raw_items.strip():
            try:
                raw_items = json.loads(raw_items)
            except Exception:
                raw_items = []
        if not isinstance(raw_items, list):
            raw_items = []

        norm_items = [
            {
                "productId": str(it.get("productId") or it.get("item_id") or ""),
                "name": str(it.get("name") or "صنف"),
                "unit": str(it.get("unit") or "وحدة"),
                "qty": to_int(it.get("qty"), 0),
                "sellPrice": to_int(it.get("sellPrice") if it.get("sellPrice") is not None else it.get("price"), 0),
            }
            for it in raw_items
            if isinstance(it, dict)
        ]

        inv_date = str(inv.get("date") or today_iso())[:10]
        deliv_date = str(inv.get("deliveryDate") or inv.get("delivery_date") or inv_date)[:10]
        g_sub = to_int(inv.get("goodsSubtotal"), sum(x["qty"] * x["sellPrice"] for x in norm_items))
        disc = min(g_sub, max(0, to_int(inv.get("discount"), 0)))
        net_g = to_int(inv.get("netGoodsTotal"), max(0, g_sub - disc))
        d_fee = max(0, to_int(inv.get("deliveryFee") if inv.get("deliveryFee") is not None else inv.get("customer_delivery"), 0))
        c_wage = max(0, to_int(inv.get("courierWage") if inv.get("courierWage") is not None else inv.get("courier_fee"), d_fee))
        d_prof = to_int(inv.get("deliveryProfit"), d_fee - c_wage)
        g_tot = to_int(inv.get("grandTotal"), net_g + d_fee)

        invoices.append({
            "id": str(inv.get("id") or uid("INV")),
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

    partner_settlements = [
        {
            "id": str(p.get("id") or uid("PS")),
            "date": str(p.get("date") or today_iso())[:10],
            "amount": max(0, to_int(p.get("amount"), 0)),
            "method": str(p.get("method") or "نقدي (كاش)"),
            "status": "pending" if p.get("status") == "pending" else "completed",
            "notes": str(p.get("notes") or ""),
        }
        for p in (src.get("partnerSettlements") or [])
        if isinstance(p, dict)
    ]

    settlements = [
        {
            "id": str(s.get("id") or uid("CS")),
            "courierId": str(s.get("courierId") or s.get("partyId") or ""),
            "date": str(s.get("date") or today_iso())[:10],
            "amount": max(0, to_int(s.get("amount"), 0)),
            "method": str(s.get("method") or "نقدي (كاش)"),
            "status": "pending" if s.get("status") == "pending" else "completed",
            "notes": str(s.get("notes") or ""),
        }
        for s in (src.get("settlements") or [])
        if isinstance(s, dict)
    ]

    return {
        "settings": settings,
        "users": users,
        "products": products,
        "supplyVouchers": supply_vouchers,
        "couriers": couriers,
        "customers": customers,
        "invoices": invoices,
        "partnerSettlements": partner_settlements,
        "settlements": settlements,
    }


def write_local_cache(data: dict):
    try:
        with open(LOCAL_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def pull_from_google_sheet(webapp_url: str) -> tuple[bool, dict | None, str]:
    url = str(webapp_url or "").strip()
    if not url:
        return False, None, "لم يتم تحديد رابط Google Apps Script Web App بعد."
    try:
        resp = requests.get(url, params={"action": "getAll"}, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        if isinstance(payload, dict) and payload.get("ok") is False:
            return False, None, str(payload.get("error") or "خطأ من Google Apps Script.")
        norm = normalize_sheet_payload(payload, fallback_url=url)
        return True, norm, "تمت المزامنة وسحب أحدث البيانات من Google Sheet بنجاح."
    except Exception as ex:
        return False, None, f"تعذر السحب من Google Sheet: {ex}"


def push_to_google_sheet(webapp_url: str, data: dict) -> tuple[bool, str]:
    url = str(webapp_url or "").strip()
    if not url:
        return False, "تم الحفظ محلياً (أدخل رابط Web App للمزامنة مع Google Sheet)."
    try:
        body = {
            "action": "saveAll",
            "data": data,
            "settings": data.get("settings", {}),
            "users": data.get("users", []),
            "products": data.get("products", []),
            "supplyVouchers": data.get("supplyVouchers", []),
            "couriers": data.get("couriers", []),
            "customers": data.get("customers", []),
            "invoices": data.get("invoices", []),
            "partnerSettlements": data.get("partnerSettlements", []),
            "settlements": data.get("settlements", []),
        }
        resp = requests.post(url, json=body, timeout=25)
        resp.raise_for_status()
        try:
            res_json = resp.json()
            if isinstance(res_json, dict) and res_json.get("ok") is False:
                return False, f"Google Sheet رفض الحفظ: {res_json.get('error', '')}"
        except Exception:
            pass
        return True, "تمت المزامنة والحفظ على Google Sheet بنجاح."
    except Exception as ex:
        return False, f"تم الحفظ محلياً ولكن تعذرت المزامنة مع Google Sheet: {ex}"


def persist_data(data: dict, force_sheet_sync: bool = False):
    st.session_state["app_data"] = data
    write_local_cache(data)
    url = str((data.get("settings") or {}).get("sheetWebAppUrl") or "").strip()
    auto_sync = bool((data.get("settings") or {}).get("autoSyncOnSave", True))
    if url and (force_sheet_sync or auto_sync):
        ok, msg = push_to_google_sheet(url, data)
        st.session_state["last_sync_status"] = ("success" if ok else "warning", msg)
    else:
        st.session_state["last_sync_status"] = ("info", "محفوظ محلياً (المزامنة التلقائية متوقفة أو الرابط غير مضاف).")


def load_data_once() -> dict:
    if "app_data" in st.session_state and isinstance(st.session_state["app_data"], dict):
        return st.session_state["app_data"]

    secret_url = ""
    try:
        secret_url = str(st.secrets.get("SHEET_WEBAPP_URL", "")).strip()
    except Exception:
        secret_url = ""

    cached = None
    if os.path.exists(LOCAL_CACHE_FILE):
        try:
            with open(LOCAL_CACHE_FILE, "r", encoding="utf-8") as f:
                cached = normalize_sheet_payload(json.load(f), fallback_url=secret_url)
        except Exception:
            cached = None

    effective_url = (cached["settings"]["sheetWebAppUrl"] if cached else "") or secret_url or DEFAULT_WEBAPP_URL
    if effective_url:
        ok, remote_data, msg = pull_from_google_sheet(effective_url)
        if ok and remote_data:
            st.session_state["app_data"] = remote_data
            st.session_state["last_sync_status"] = ("success", msg)
            write_local_cache(remote_data)
            return remote_data
        if cached:
            st.session_state["app_data"] = cached
            st.session_state["last_sync_status"] = ("warning", f"{msg} — تم فتح آخر نسخة محفوظة محلياً.")
            return cached

    if cached:
        st.session_state["app_data"] = cached
        st.session_state["last_sync_status"] = ("info", "تم التحميل من الكاش المحلي.")
        return cached

    initial = build_initial_data(effective_url)
    st.session_state["app_data"] = initial
    st.session_state["last_sync_status"] = ("info", "تم تهيئة بيانات النظام البدائية.")
    write_local_cache(initial)
    return initial


def next_invoice_code(invoices: list) -> str:
    max_seq = 1000
    for inv in invoices:
        digits = "".join(ch for ch in str(inv.get("id") or "") if ch.isdigit())
        if digits:
            max_seq = max(max_seq, int(digits))
    return f"INV-{max_seq + 1}"


def get_product_stock_info(data: dict, product_id: str, exclude_invoice_id: str = None) -> dict:
    total_in = sum(to_int(v.get("qty"), 0) for v in data.get("supplyVouchers", []) if v.get("productId") == product_id)
    total_out = 0
    for inv in data.get("invoices", []):
        if exclude_invoice_id and inv.get("id") == exclude_invoice_id:
            continue
        for item in inv.get("items", []):
            if item.get("productId") == product_id:
                total_out += to_int(item.get("qty"), 0)
    return {"totalIn": total_in, "totalOut": total_out, "remaining": total_in - total_out}


def get_courier_stats(data: dict, courier_id: str, date_from: str = "", date_to: str = "") -> dict:
    period_invs = []
    for inv in data.get("invoices", []):
        if inv.get("courierId") != courier_id:
            continue
        dd = inv.get("deliveryDate") or inv.get("date") or ""
        if date_from and dd < date_from:
            continue
        if date_to and dd > date_to:
            continue
        period_invs.append(inv)

    delivered = [i for i in period_invs if normalize_order_status(i.get("orderStatus")) == "delivered"]
    preparing = [i for i in period_invs if normalize_order_status(i.get("orderStatus")) == "under_prep"]

    order_count = len(delivered)
    preparing_count = len(preparing)
    cash_collected = sum(to_int(i.get("grandTotal"), 0) for i in delivered if i.get("paymentType") == "cash")
    preparing_total_value = sum(to_int(i.get("grandTotal"), 0) for i in preparing)
    wage_earned = sum(to_int(i.get("courierWage") if i.get("courierWage") is not None else i.get("deliveryFee"), 0) for i in delivered)
    period_net_remit = cash_collected - wage_earned

    all_delivered = [i for i in data.get("invoices", []) if i.get("courierId") == courier_id and normalize_order_status(i.get("orderStatus")) == "delivered"]
    all_cash = sum(to_int(i.get("grandTotal"), 0) for i in all_delivered if i.get("paymentType") == "cash")
    all_wages = sum(to_int(i.get("courierWage") if i.get("courierWage") is not None else i.get("deliveryFee"), 0) for i in all_delivered)
    remitted = sum(to_int(s.get("amount"), 0) for s in data.get("settlements", []) if s.get("courierId") == courier_id and (s.get("status") or "completed") == "completed")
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

    inv_sell_value = sum(
        max(0, get_product_stock_info(data, p["id"])["remaining"]) * to_int(p.get("sellPrice"), 0)
        for p in data.get("products", [])
    )
    total_supplied_value = sum(to_int(v.get("total"), 0) for v in data.get("supplyVouchers", []))
    partner_total_earned = net_goods_sales
    total_partner_paid = sum(to_int(p.get("amount"), 0) for p in data.get("partnerSettlements", []) if (p.get("status") or "completed") == "completed")
    partner_remaining_due = partner_total_earned - total_partner_paid
    total_courier_custody_remaining = sum(get_courier_stats(data, c["id"])["remainingToRemit"] for c in data.get("couriers", []))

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


def render_invoice_html(data: dict, inv: dict) -> str:
    cfg = data["settings"]
    cust = next((c for c in data["customers"] if c["id"] == inv.get("customerId")), None)
    cour = next((c for c in data["couriers"] if c["id"] == inv.get("courierId")), None)

    cust_name = inv.get("customerName") or (cust["name"] if cust else "عميل")
    cust_phone = inv.get("customerPhone") or (cust["phone"] if cust else "-")
    cust_address = (f"{cust.get('area', '')} - {cust.get('address', '')}".strip(" -") if cust else "-") or "-"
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
        f'<h2 style="margin:0;color:#293722;font-size:22px;font-weight:800;">{cfg.get("projectName", "تيتا عايدة للمخللات")}</h2>',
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


def main():
    data = load_data_once()
    cfg = data["settings"]

    st.session_state.setdefault("current_user", None)
    st.session_state.setdefault("active_nav", "dashboard")
    st.session_state.setdefault("pos_cart", [])
    st.session_state.setdefault("editing_invoice_id", None)
    st.session_state.setdefault("print_doc_html", None)
    st.session_state.setdefault("print_doc_title", "")

    # =========================================================
    # شاشة تسجيل الدخول بالمستخدمين
    # =========================================================
    if not st.session_state.get("current_user"):
        st.markdown(
            f"""
            <div class="brand-header">
                <h1>🫙 {cfg.get("projectName", "تيتا عايدة للمخللات")} — تسجيل الدخول</h1>
                <p>دخول المستخدمين وصلاحيات النظام مع المزامنة المباشرة لـ Google Sheet</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        lc, rc = st.columns([1.2, 1.3])
        with lc:
            with st.form("login_form"):
                st.subheader("🔐 دخول الحساب")
                u_in = st.text_input("اسم المستخدم", placeholder="مثال: admin")
                p_in = st.text_input("رمز الدخول / كلمة المرور", type="password", placeholder="••••")
                if st.form_submit_button("دخول للنظام", type="primary", use_container_width=True):
                    uname = (u_in or "").strip().lower()
                    phash = hash_pin(p_in or "")
                    matched = next(
                        (
                            u for u in data.get("users", [])
                            if u.get("active", True)
                            and str(u.get("username", "")).strip().lower() == uname
                            and str(u.get("pinHash", "")).strip() == phash
                        ),
                        None,
                    )
                    if matched:
                        st.session_state["current_user"] = matched
                        allowed = sorted(ROLE_PERMISSIONS.get(matched.get("role", "sales"), {"dashboard"}))
                        if st.session_state["active_nav"] not in allowed:
                            st.session_state["active_nav"] = "dashboard" if "dashboard" in allowed else allowed[0]
                        st.rerun()
                    else:
                        st.error("اسم المستخدم أو رمز الدخول غير صحيح.")

            st.caption("الحسابات الافتراضية المبدئية: `admin` / `1234` (مدير) — `sales` / `2222` (مبيعات) — `partner` / `3333` (شريك)")

        with rc:
            with st.expander("🔗 ربط / سحب من رابط Google Apps Script قبل الدخول", expanded=not bool(cfg.get("sheetWebAppUrl"))):
                url_input = st.text_input(
                    "رابط Web App الخاص بـ Google Sheet",
                    value=cfg.get("sheetWebAppUrl", ""),
                    placeholder="https://script.google.com/macros/s/.../exec",
                )
                b_pull, b_save_url = st.columns(2)
                with b_pull:
                    if st.button("🔄 سحب البيانات من الشيت", use_container_width=True):
                        cfg["sheetWebAppUrl"] = url_input.strip()
                        ok, pulled, msg = pull_from_google_sheet(cfg["sheetWebAppUrl"])
                        if ok and pulled:
                            st.session_state["app_data"] = pulled
                            write_local_cache(pulled)
                            st.success(msg)
                            st.rerun()
                        else:
                            st.warning(msg)
                with b_save_url:
                    if st.button("💾 حفظ الرابط محلياً", use_container_width=True):
                        cfg["sheetWebAppUrl"] = url_input.strip()
                        write_local_cache(data)
                        st.success("تم حفظ الرابط.")
        return

    # =========================================================
    # المستخدم مسجل دخول بالفعل
    # =========================================================
    curr_user = st.session_state["current_user"]
    user_role = curr_user.get("role", "sales")
    allowed_tabs = ROLE_PERMISSIONS.get(user_role, {"dashboard"})

    all_nav_items = [
        ("dashboard", "📊 لوحة القيادة والملخص"),
        ("pos", "🧾 نقطة البيع وإصدار فاتورة"),
        ("invoices", "📋 سجل الفواتير والمبيعات"),
        ("inventory", "📦 المخزون ووارد الشريك"),
        ("accounting", "⚖️ التوريد وتصفية الشريك والمناديب"),
        ("people", "👥 المناديب والعملاء"),
        ("reports", "📈 التقارير الشاملة والتصدير"),
        ("settings", "⚙️ الإعدادات واليوزرات والمزامنة"),
    ]
    nav_items = [(k, lbl) for k, lbl in all_nav_items if k in allowed_tabs]

    if st.session_state["active_nav"] not in allowed_tabs:
        st.session_state["active_nav"] = nav_items[0][0] if nav_items else "dashboard"

    with st.sidebar:
        st.markdown(
            f"""
            <div style="background:#314228;padding:14px;border-radius:14px;border-right:4px solid #e2b056;margin-bottom:10px;">
                <div style="font-size:16px;font-weight:800;color:#ffffff;">🫙 {cfg.get("projectName", "تيتا عايدة للمخللات")}</div>
                <div style="font-size:12px;color:#e2b056;margin-top:4px;font-weight:700;">المستخدم: {curr_user.get("name")} ({curr_user.get("username")})</div>
                <div style="font-size:11px;color:#ccd9c3;">{ROLE_LABELS.get(user_role, user_role)}</div>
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
        sync_c1, sync_c2 = st.columns(2)
        with sync_c1:
            if st.button("🔄 سحب من الشيت", key="sb_pull_sheet", use_container_width=True):
                ok, pulled, msg = pull_from_google_sheet(cfg.get("sheetWebAppUrl", ""))
                if ok and pulled:
                    st.session_state["app_data"] = pulled
                    write_local_cache(pulled)
                    st.success(msg)
                    st.rerun()
                else:
                    st.warning(msg)
        with sync_c2:
            if st.button("☁️ رفع للشيت", key="sb_push_sheet", use_container_width=True):
                ok, msg = push_to_google_sheet(cfg.get("sheetWebAppUrl", ""), data)
                if ok:
                    st.success(msg)
                else:
                    st.warning(msg)

        st.download_button(
            label="📥 نسخة احتياطية JSON",
            data=json.dumps(data, ensure_ascii=False, indent=2),
            file_name=f"نسخة_احتياطية_تيتا_عايدة_{today_iso()}.json",
            mime="application/json",
            use_container_width=True,
        )

        if st.button("🚪 تسجيل الخروج", key="sb_logout", use_container_width=True):
            st.session_state["current_user"] = None
            st.session_state["pos_cart"] = []
            st.session_state["editing_invoice_id"] = None
            st.rerun()

    # ترويسة علوية وحالة المزامنة
    top_l, top_r = st.columns([3, 1.3])
    with top_l:
        st.markdown(
            f"""
            <div class="brand-header">
                <h1>🫙 {cfg.get("projectName", "تيتا عايدة للمخللات")} — نظام إدارة التوزيع والمبيعات</h1>
                <p>التاريخ: {fmt_date_ddmmyyyy(today_iso())} &nbsp;|&nbsp; الشريك: <strong>{cfg.get("partnerName", "الشريك")}</strong> &nbsp;|&nbsp; المستخدم: <strong>{curr_user.get("name")}</strong></p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with top_r:
        q1, q2 = st.columns(2)
        with q1:
            if "pos" in allowed_tabs and st.button("➕ فاتورة جديدة", key="top_new_inv", use_container_width=True):
                st.session_state["editing_invoice_id"] = None
                st.session_state["pos_cart"] = []
                st.session_state["active_nav"] = "pos"
                st.rerun()
        with q2:
            if "inventory" in allowed_tabs and st.button("🚚 وارد الشريك", key="top_supply_btn", use_container_width=True):
                st.session_state["active_nav"] = "inventory"
                st.rerun()

    sync_lvl, sync_txt = st.session_state.get("last_sync_status", ("info", "جاهز للعمل."))
    if sync_lvl == "success":
        st.success(f"☁️ {sync_txt}")
    elif sync_lvl == "warning":
        st.warning(f"⚠️ {sync_txt}")
    else:
        st.info(f"ℹ️ {sync_txt}")

    # معاينة وطباعة الفواتير
    if st.session_state.get("print_doc_html"):
        with st.container(border=True):
            st.markdown(f"### 🖨️ {st.session_state.get('print_doc_title', 'معاينة الطباعة')}")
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
        c1.metric("صافي مبيعات البضاعة (للشريك)", fmt_money(stats["netGoodsSales"]), f"المتبقي للشريك: {fmt_money(stats['partnerRemainingDue'])}")
        c2.metric("قيمة المخزون المتبقي (بضاعة الشريك)", fmt_money(stats["invSellValue"]), f"فواتير الآجل: {fmt_money(stats['creditSales'])} | الفواتير: {len(data['invoices'])}")
        c3.metric("إيراد التوصيل وأجور المناديب", fmt_money(stats["totalDeliveryRev"]), f"أجور المناديب (للمُسلم): {fmt_money(stats['totalCourierWages'])}")
        c4.metric("صافي ربحك (هامش التوصيل)", fmt_money(stats["totalOwnerDeliveryProfit"]), "رسوم توصيل العملاء - أجور المناديب")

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
                        if item.get("productId") == p["id"]
                    )
                    for p in data["products"]
                ],
            })
            if not chart_df.empty:
                st.bar_chart(chart_df.set_index("الصنف"), height=260)

        with low_col:
            st.markdown("### ⚠️ نواقص المخزون والمنتهي")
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
        if recent_inv:
            st.dataframe(
                pd.DataFrame([
                    {
                        "رقم الفاتورة": inv.get("id"),
                        "تاريخ التسليم": fmt_date_ddmmyyyy(inv.get("deliveryDate") or inv.get("date")),
                        "العميل": inv.get("customerName") or "عميل",
                        "المندوب": next((c["name"] for c in data["couriers"] if c["id"] == inv.get("courierId")), "-"),
                        "حالة الأوردر": "تحت التحضير" if normalize_order_status(inv.get("orderStatus")) == "under_prep" else "تم التسليم",
                        "صافي البضاعة (للشريك)": fmt_money(inv.get("netGoodsTotal", 0)),
                        "ربحك بالتوصيل": f"+{fmt_money(inv.get('deliveryProfit', 0))}",
                    }
                    for inv in recent_inv
                ]),
                use_container_width=True,
                hide_index=True,
            )

    # =========================================================
    # 2. نقطة البيع وإصدار/تعديل الفاتورة
    # =========================================================
    elif active_nav == "pos":
        edit_id = st.session_state.get("editing_invoice_id")
        editing_inv = next((i for i in data["invoices"] if i["id"] == edit_id), None) if edit_id else None

        if editing_inv:
            eb1, eb2 = st.columns([3, 1])
            with eb1:
                st.warning(f"✏️ وضع تعديل الفاتورة: **{editing_inv['id']}**")
            with eb2:
                if st.button("إلغاء التعديل", key="cancel_edit_inv_btn", use_container_width=True):
                    st.session_state["editing_invoice_id"] = None
                    st.session_state["pos_cart"] = []
                    st.rerun()

        pos_l, pos_r = st.columns([2.1, 1])
        with pos_l:
            st.subheader(f"تعديل الفاتورة ({editing_inv['id']})" if editing_inv else "إنشاء فاتورة بيع وتوزيع جديدة")
            st.caption(f"رقم الفاتورة: **{editing_inv['id'] if editing_inv else next_invoice_code(data['invoices'])}**")

            cust_map = {c["id"]: c for c in data["customers"]}
            cust_keys = [""] + list(cust_map.keys())
            default_cust_idx = cust_keys.index(editing_inv["customerId"]) if (editing_inv and editing_inv.get("customerId") in cust_map) else (1 if cust_map else 0)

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
            default_cour_idx = cour_keys.index(editing_inv["courierId"]) if (editing_inv and editing_inv.get("courierId") in cour_map) else (1 if cour_map else 0)

            sel_cour_id = r1_2.selectbox(
                "مندوب التوصيل *",
                options=cour_keys,
                index=default_cour_idx,
                format_func=lambda k: "-- بدون مندوب --" if k == "" else cour_map[k]["name"],
                key="pos_cour_select",
            )

            def_cname = editing_inv.get("customerName", "") if editing_inv else (cust_map[sel_cust_id]["name"] if sel_cust_id in cust_map else "")
            def_cphone = editing_inv.get("customerPhone", "") if editing_inv else (cust_map[sel_cust_id].get("phone", "") if sel_cust_id in cust_map else "")

            r2_1, r2_2 = st.columns(2)
            cust_name_val = r2_1.text_input("اسم العميل على الفاتورة *", value=def_cname, key="pos_cust_name_in")
            cust_phone_val = r2_2.text_input("رقم هاتف العميل", value=def_cphone, key="pos_cust_phone_in")

            r3_1, r3_2, r3_3, r3_4 = st.columns(4)
            inv_date_val = r3_1.date_input("تاريخ تحرير الفاتورة", value=date.fromisoformat(str(editing_inv["date"])[:10]) if editing_inv and editing_inv.get("date") else date.today(), key="pos_inv_date_in")
            deliv_date_val = r3_2.date_input("تاريخ التسليم *", value=date.fromisoformat(str(editing_inv.get("deliveryDate") or editing_inv.get("date"))[:10]) if editing_inv else inv_date_val, key="pos_deliv_date_in")
            order_status_val = r3_3.selectbox(
                "حالة الأوردر",
                options=["delivered", "under_prep"],
                index=0 if (not editing_inv or normalize_order_status(editing_inv.get("orderStatus")) == "delivered") else 1,
                format_func=lambda s: "تم التسليم للمندوب" if s == "delivered" else "تحت التحضير",
                key="pos_status_in",
            )
            pay_type_val = r3_4.selectbox(
                "طريقة الدفع",
                options=["cash", "credit"],
                index=0 if (not editing_inv or editing_inv.get("paymentType") == "cash") else 1,
                format_func=lambda p: "نقدي" if p == "cash" else "آجل",
                key="pos_pay_in",
            )

            if data["products"]:
                prod_map = {p["id"]: p for p in data["products"]}
                pa1, pa2, pa3, pa4 = st.columns([3, 1, 1.2, 1])
                sel_pid = pa1.selectbox(
                    "الصنف (المتاح بالمخزن)",
                    options=list(prod_map.keys()),
                    format_func=lambda pid: f"{prod_map[pid]['name']} ({prod_map[pid]['unit']}) — المتاح: {get_product_stock_info(data, pid, edit_id)['remaining']}",
                    key="pos_add_pid",
                )
                add_qty = pa2.number_input("الكمية", min_value=1, value=1, step=1, key="pos_add_qty")
                add_price = pa3.number_input("سعر الصنف", min_value=0, value=to_int(prod_map[sel_pid].get("sellPrice"), 0), step=1, key="pos_add_price")
                with pa4:
                    st.markdown("<br>", unsafe_allow_html=True)
                    if st.button("➕ إضافة", key="pos_add_item_btn", use_container_width=True):
                        avail = get_product_stock_info(data, sel_pid, edit_id)["remaining"]
                        existing_line = next((x for x in st.session_state["pos_cart"] if x["productId"] == sel_pid), None)
                        req_total = to_int(add_qty) + (to_int(existing_line["qty"]) if existing_line else 0)
                        if req_total > avail:
                            st.error(f"الكمية المطلوبة ({req_total}) تتجاوز المتاح ({avail})!")
                        else:
                            if existing_line:
                                existing_line["qty"] = to_int(existing_line["qty"]) + to_int(add_qty)
                                existing_line["sellPrice"] = to_int(add_price)
                            else:
                                st.session_state["pos_cart"].append({
                                    "productId": prod_map[sel_pid]["id"],
                                    "name": prod_map[sel_pid]["name"],
                                    "unit": prod_map[sel_pid]["unit"],
                                    "qty": to_int(add_qty),
                                    "sellPrice": to_int(add_price),
                                })
                            st.rerun()

            for idx_c, item in enumerate(list(st.session_state["pos_cart"])):
                cc1, cc2, cc3, cc4, cc5 = st.columns([2.8, 1, 1.2, 1.3, 0.7])
                cc1.write(f"**{item['name']}** ({item['unit']})")
                new_q = cc2.number_input("الكمية", min_value=1, value=to_int(item["qty"], 1), step=1, key=f"cart_q_{idx_c}_{item['productId']}")
                new_p = cc3.number_input("السعر", min_value=0, value=to_int(item["sellPrice"], 0), step=1, key=f"cart_p_{idx_c}_{item['productId']}")
                cc4.write(f"**{fmt_money(to_int(new_q) * to_int(new_p))}**")
                with cc5:
                    if st.button("🗑️", key=f"cart_del_{idx_c}"):
                        st.session_state["pos_cart"].pop(idx_c)
                        st.rerun()
                st.session_state["pos_cart"][idx_c]["qty"] = to_int(new_q)
                st.session_state["pos_cart"][idx_c]["sellPrice"] = to_int(new_p)

            notes_val = st.text_input("ملاحظات على الفاتورة", value=editing_inv.get("notes", "") if editing_inv else "", key="pos_notes_in")

        with pos_r:
            st.subheader("🧮 التفصيل المالي")
            def_disc = to_int(editing_inv.get("discount"), 0) if editing_inv else 0
            def_dfee = to_int(editing_inv.get("deliveryFee"), 0) if editing_inv else (to_int(cour_map[sel_cour_id].get("defaultClientFee"), 0) if sel_cour_id in cour_map else 0)
            def_cwage = to_int(editing_inv.get("courierWage"), def_dfee) if editing_inv else (to_int(cour_map[sel_cour_id].get("rateVal"), 0) if sel_cour_id in cour_map else 0)

            discount_val = st.number_input("خصم للعميل (ج.م)", min_value=0, value=def_disc, step=1, key="pos_disc_in")
            delivery_fee_val = st.number_input("توصيل للعميل", min_value=0, value=def_dfee, step=1, key="pos_dfee_in")
            courier_wage_val = st.number_input("أجرة المندوب الفعلية", min_value=0, value=def_cwage, step=1, key="pos_cwage_in")

            goods_subtotal = sum(to_int(x["qty"]) * to_int(x["sellPrice"]) for x in st.session_state["pos_cart"])
            applied_discount = min(goods_subtotal, to_int(discount_val))
            net_goods_total = goods_subtotal - applied_discount
            d_fee = to_int(delivery_fee_val)
            c_wage = to_int(courier_wage_val)
            delivery_profit = d_fee - c_wage
            grand_total = net_goods_total + d_fee

            st.markdown(f"- المطلوب من العميل: **{fmt_money(grand_total)}**")
            st.markdown(f"- مستحق الشريك (100% صافي البضاعة): **{fmt_money(net_goods_total)}**")
            st.markdown(f"- مستحق المندوب: **{fmt_money(c_wage)}**")
            st.markdown(f"- صافي ربحك بالتوصيل: **{fmt_money(delivery_profit)}**")

            if st.button("💾 حفظ ومزامنة الفاتورة", key="pos_save_btn", type="primary", use_container_width=True):
                if not st.session_state["pos_cart"]:
                    st.error("أضف صنفاً واحداً على الأقل.")
                elif not cust_name_val.strip():
                    st.error("أدخل اسم العميل.")
                else:
                    record = {
                        "id": editing_inv["id"] if editing_inv else next_invoice_code(data["invoices"]),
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

                    st.session_state["editing_invoice_id"] = None
                    st.session_state["pos_cart"] = []
                    st.session_state["print_doc_title"] = f"فاتورة ({record['id']})"
                    st.session_state["print_doc_html"] = render_invoice_html(data, record)
                    persist_data(data)
                    st.rerun()

    # =========================================================
    # 3. سجل الفواتير والمبيعات
    # =========================================================
    elif active_nav == "invoices":
        st.subheader("سجل الفواتير والمبيعات")
        for inv in reversed(data["invoices"]):
            is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
            with st.expander(
                f"**{inv['id']}** | تسليم: {fmt_date_ddmmyyyy(inv.get('deliveryDate') or inv.get('date'))} | "
                f"{inv.get('customerName')} | {'⏳ تحت التحضير' if is_prep else '✅ تم التسليم'} | "
                f"صافي البضاعة: {fmt_money(inv.get('netGoodsTotal', 0))} | ربح التوصيل: +{fmt_money(inv.get('deliveryProfit', 0))}"
            ):
                b1, b2, b3, b4 = st.columns(4)
                with b1:
                    if st.button("✏️ تعديل", key=f"ed_{inv['id']}", use_container_width=True):
                        st.session_state["editing_invoice_id"] = inv["id"]
                        st.session_state["pos_cart"] = [dict(x) for x in inv.get("items", [])]
                        st.session_state["active_nav"] = "pos"
                        st.rerun()
                with b2:
                    if st.button("🖨️ طباعة", key=f"pr_{inv['id']}", use_container_width=True):
                        st.session_state["print_doc_title"] = f"فاتورة ({inv['id']})"
                        st.session_state["print_doc_html"] = render_invoice_html(data, inv)
                        st.rerun()
                with b3:
                    if is_prep and st.button("🚚 تسليم للمندوب", key=f"dlv_{inv['id']}", use_container_width=True):
                        inv["orderStatus"] = "delivered"
                        persist_data(data)
                        st.rerun()
                with b4:
                    if user_role == "admin" and st.button("🗑️ حذف", key=f"rm_{inv['id']}", use_container_width=True):
                        data["invoices"] = [x for x in data["invoices"] if x["id"] != inv["id"]]
                        persist_data(data)
                        st.rerun()

    # =========================================================
    # 4. المخزون ووارد الشريك
    # =========================================================
    elif active_nav == "inventory":
        st.subheader("المخزون ووارد الشريك")
        c_add, c_sup = st.columns(2)
        with c_add:
            with st.form("form_add_prod", clear_on_submit=True):
                st.markdown("#### ➕ إضافة صنف جديد")
                pn = st.text_input("اسم الصنف *")
                pu = st.selectbox("الوحدة", ["جردل 5 كيلو", "جردل 10 كيلو", "جردل 15 كيلو", "برطمان", "كرتونة"])
                ps = st.number_input("سعر البيع المعتمد (قيمة الشريك) *", min_value=0, value=0, step=1)
                pm = st.number_input("حد التنبيه للنواقص", min_value=0, value=5, step=1)
                if st.form_submit_button("حفظ الصنف", use_container_width=True):
                    if pn.strip() and to_int(ps) > 0:
                        data["products"].append({"id": uid("PRD"), "name": pn.strip(), "unit": pu, "sellPrice": to_int(ps), "minStock": to_int(pm)})
                        persist_data(data)
                        st.rerun()

        with c_sup:
            with st.form("form_add_sup", clear_on_submit=True):
                st.markdown("#### 🚚 تسجيل وارد بضاعة من الشريك")
                if data["products"]:
                    pmap = {p["id"]: p for p in data["products"]}
                    spid = st.selectbox("الصنف", options=list(pmap.keys()), format_func=lambda k: f"{pmap[k]['name']} ({pmap[k]['unit']})")
                    sqty = st.number_input("الكمية الواردة", min_value=1, value=10, step=1)
                    sprice = st.number_input("سعر الوحدة", min_value=0, value=to_int(pmap[spid].get("sellPrice"), 0), step=1)
                    sdate = st.date_input("تاريخ الاستلام", value=date.today())
                    snotes = st.text_input("ملاحظات")
                    if st.form_submit_button("اعتماد الوارد", use_container_width=True):
                        pmap[spid]["sellPrice"] = to_int(sprice)
                        data["supplyVouchers"].append({
                            "id": uid("SUP"),
                            "date": sdate.isoformat(),
                            "productId": spid,
                            "qty": to_int(sqty),
                            "unitPrice": to_int(sprice),
                            "total": to_int(sqty) * to_int(sprice),
                            "notes": snotes.strip(),
                        })
                        persist_data(data)
                        st.rerun()

        st.dataframe(
            pd.DataFrame([
                {
                    "الصنف": p["name"],
                    "الوحدة": p["unit"],
                    "سعر الشريك": fmt_money(p["sellPrice"]),
                    "الوارد": get_product_stock_info(data, p["id"])["totalIn"],
                    "المباع": get_product_stock_info(data, p["id"])["totalOut"],
                    "المتبقي": get_product_stock_info(data, p["id"])["remaining"],
                    "قيمة المتبقي": fmt_money(max(0, get_product_stock_info(data, p["id"])["remaining"]) * to_int(p["sellPrice"])),
                }
                for p in data["products"]
            ]),
            use_container_width=True,
            hide_index=True,
        )

    # =========================================================
    # 5. التوريد وتصفية الشريك والمناديب
    # =========================================================
    elif active_nav == "accounting":
        stats = get_financial_summary(data)
        st.subheader(f"🤝 حساب وتوريد الشريك ({cfg.get('partnerName', 'الشريك')})")
        a1, a2, a3, a4 = st.columns(4)
        a1.metric("إجمالي الوارد المسجل", fmt_money(stats["totalSuppliedValue"]))
        a2.metric("مستحق الشريك (100% صافي البضاعة)", fmt_money(stats["partnerTotalEarned"]))
        a3.metric("إجمالي المورد للشريك", fmt_money(stats["totalPartnerPaid"]))
        a4.metric("المتبقي للشريك", fmt_money(stats["partnerRemainingDue"]))

        with st.form("form_partner_pay", clear_on_submit=True):
            st.markdown("#### ➕ تسجيل توريد / دفعة للشريك")
            pc1, pc2, pc3 = st.columns(3)
            pam = pc1.number_input("المبلغ (ج.م)", min_value=1, value=max(1, stats["partnerRemainingDue"]), step=1)
            pdt = pc2.date_input("التاريخ", value=date.today())
            pmt = pc3.selectbox("طريقة التوريد", ["نقدي (كاش)", "انستاباي / تحويل بنكي", "فودافون كاش"])
            pnt = st.text_input("ملاحظات التوريد")
            if st.form_submit_button("حفظ توريد الشريك", use_container_width=True):
                data["partnerSettlements"].append({
                    "id": uid("PS"),
                    "date": pdt.isoformat(),
                    "amount": to_int(pam),
                    "method": pmt,
                    "status": "completed",
                    "notes": pnt.strip(),
                })
                persist_data(data)
                st.rerun()

        st.divider()
        st.subheader("🚚 حسابات وتوريد المناديب بالتاريخ")
        f1, f2, f3 = st.columns(3)
        c_names = {c["id"]: c["name"] for c in data["couriers"]}
        sel_c = f1.selectbox("المندوب", options=[""] + list(c_names.keys()), format_func=lambda x: "كل المناديب" if x == "" else c_names.get(x, x), key="acc_c_sel")
        u_df = f2.checkbox("من تاريخ تسليم", value=False, key="acc_u_df")
        df_v = f2.date_input("بداية الفترة", value=date.today(), key="acc_df_v") if u_df else None
        u_dt = f3.checkbox("إلى تاريخ تسليم", value=False, key="acc_u_dt")
        dt_v = f3.date_input("نهاية الفترة", value=date.today(), key="acc_dt_v") if u_dt else None

        df_s = df_v.isoformat() if df_v else ""
        dt_s = dt_v.isoformat() if dt_v else ""
        target_cs = [c for c in data["couriers"] if not sel_c or c["id"] == sel_c]

        st.dataframe(
            pd.DataFrame([
                {
                    "المندوب": c["name"],
                    "مُسلم (الفترة)": get_courier_stats(data, c["id"], df_s, dt_s)["orderCount"],
                    "تحت التحضير": get_courier_stats(data, c["id"], df_s, dt_s)["preparingCount"],
                    "نقدية مُحصلة": fmt_money(get_courier_stats(data, c["id"], df_s, dt_s)["cashCollected"]),
                    "أجرة المندوب": fmt_money(get_courier_stats(data, c["id"], df_s, dt_s)["wageEarned"]),
                    "صافي الفترة للتوريد": fmt_money(get_courier_stats(data, c["id"], df_s, dt_s)["periodNetRemit"]),
                    "المتبقي التراكمي": fmt_money(get_courier_stats(data, c["id"], df_s, dt_s)["remainingToRemit"]),
                }
                for c in target_cs
            ]),
            use_container_width=True,
            hide_index=True,
        )

        if data["couriers"]:
            with st.form("form_courier_settle", clear_on_submit=True):
                st.markdown("#### ➕ تسجيل توريد عهدة من مندوب")
                sc1, sc2, sc3 = st.columns(3)
                scid = sc1.selectbox("المندوب", options=list(c_names.keys()), format_func=lambda x: c_names.get(x, x))
                samt = sc2.number_input("المبلغ المورد", min_value=1, value=max(1, get_courier_stats(data, scid)["remainingToRemit"]), step=1)
                sdt = sc3.date_input("التاريخ", value=date.today())
                snt = st.text_input("ملاحظات")
                if st.form_submit_button("تأكيد توريد المندوب", use_container_width=True):
                    data["settlements"].append({
                        "id": uid("CS"),
                        "courierId": scid,
                        "date": sdt.isoformat(),
                        "amount": to_int(samt),
                        "method": "نقدي (كاش)",
                        "status": "completed",
                        "notes": snt.strip(),
                    })
                    persist_data(data)
                    st.rerun()

    # =========================================================
    # 6. المناديب والعملاء
    # =========================================================
    elif active_nav == "people":
        c_left, c_right = st.columns(2)
        with c_left:
            st.subheader("🚚 المناديب")
            with st.form("form_add_cour", clear_on_submit=True):
                cn = st.text_input("اسم المندوب *")
                cp = st.text_input("الهاتف")
                cr = st.number_input("أجرة المندوب الافتراضية", min_value=0, value=25, step=1)
                cf = st.number_input("توصيل العميل الافتراضي", min_value=0, value=45, step=1)
                if st.form_submit_button("إضافة مندوب", use_container_width=True) and cn.strip():
                    data["couriers"].append({"id": uid("COUR"), "name": cn.strip(), "phone": cp.strip(), "rateType": "fixed", "rateVal": to_int(cr), "defaultClientFee": to_int(cf)})
                    persist_data(data)
                    st.rerun()
            if data["couriers"]:
                st.dataframe(pd.DataFrame([{"الاسم": x["name"], "الهاتف": x.get("phone") or "-", "الأجرة": fmt_money(x.get("rateVal", 0)), "توصيل العميل": fmt_money(x.get("defaultClientFee", 0))} for x in data["couriers"]]), use_container_width=True, hide_index=True)

        with c_right:
            st.subheader("🏪 العملاء")
            with st.form("form_add_cust", clear_on_submit=True):
                cun = st.text_input("اسم العميل *")
                cup = st.text_input("الهاتف")
                cua = st.text_input("المنطقة")
                cuad = st.text_input("العنوان")
                if st.form_submit_button("إضافة عميل", use_container_width=True) and cun.strip():
                    data["customers"].append({"id": uid("CUST"), "name": cun.strip(), "phone": cup.strip(), "area": cua.strip(), "address": cuad.strip()})
                    persist_data(data)
                    st.rerun()
            if data["customers"]:
                st.dataframe(pd.DataFrame([{"العميل": x["name"], "المنطقة": x.get("area") or "-", "الهاتف": x.get("phone") or "-"} for x in data["customers"]]), use_container_width=True, hide_index=True)

    # =========================================================
    # 7. التقارير الشاملة والتصدير
    # =========================================================
    elif active_nav == "reports":
        st.subheader("التقارير الشاملة والتصدير")
        rep_df = pd.DataFrame([
            {
                "الصنف": p["name"],
                "الوحدة": p["unit"],
                "الوارد": get_product_stock_info(data, p["id"])["totalIn"],
                "المباع": get_product_stock_info(data, p["id"])["totalOut"],
                "المتبقي": get_product_stock_info(data, p["id"])["remaining"],
                "قيمة المتبقي": fmt_money(max(0, get_product_stock_info(data, p["id"])["remaining"]) * to_int(p["sellPrice"])),
            }
            for p in data["products"]
        ])
        st.dataframe(rep_df, use_container_width=True, hide_index=True)
        st.download_button(
            label="📊 تصدير CSV",
            data=rep_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"تقرير_تيتا_عايدة_{today_iso()}.csv",
            mime="text/csv",
        )

    # =========================================================
    # 8. الإعدادات واليوزرات والمزامنة
    # =========================================================
    elif active_nav == "settings":
        st.subheader("إعدادات Google Sheet، اليوزرات، والنظام")

        with st.form("form_sheet_and_cfg"):
            st.markdown("#### 🔗 ربط ومزامنة Google Sheet")
            s_url = st.text_input("رابط Google Apps Script Web App URL", value=cfg.get("sheetWebAppUrl", ""))
            s_auto = st.checkbox("مزامنة تلقائية مع Google Sheet عند كل حفظ", value=bool(cfg.get("autoSyncOnSave", True)))
            s_pname = st.text_input("اسم المشروع", value=cfg.get("projectName", ""))
            s_partner = st.text_input("اسم الشريك المورد", value=cfg.get("partnerName", ""))
            s_phone = st.text_input("هاتف المشروع", value=cfg.get("projectPhone", ""))
            s_addr = st.text_input("عنوان المشروع", value=cfg.get("projectAddress", ""))

            if st.form_submit_button("💾 حفظ الإعدادات ومزامنة الشيت", type="primary", use_container_width=True):
                data["settings"].update({
                    "sheetWebAppUrl": s_url.strip(),
                    "autoSyncOnSave": bool(s_auto),
                    "projectName": s_pname.strip() or "تيتا عايدة للمخللات",
                    "partnerName": s_partner.strip() or "الشريك المورد",
                    "projectPhone": s_phone.strip(),
                    "projectAddress": s_addr.strip(),
                })
                persist_data(data, force_sheet_sync=True)
                st.rerun()

        if user_role == "admin":
            st.divider()
            st.markdown("#### 👥 إدارة المستخدمين والصلاحيات")
            with st.form("form_add_user", clear_on_submit=True):
                uc1, uc2, uc3, uc4 = st.columns(4)
                u_name = uc1.text_input("الاسم الظاهر *")
                u_user = uc2.text_input("اسم المستخدم (Login) *")
                u_pin = uc3.text_input("رمز الدخول / PIN *", type="password")
                u_role = uc4.selectbox("الصلاحية", options=list(ROLE_LABELS.keys()), format_func=lambda r: ROLE_LABELS[r])
                if st.form_submit_button("➕ إضافة مستخدم", use_container_width=True):
                    clean_u = (u_user or "").strip().lower()
                    if not u_name.strip() or not clean_u or not (u_pin or "").strip():
                        st.error("أكمل الاسم واسم المستخدم ورمز الدخول.")
                    elif any(str(x.get("username", "")).strip().lower() == clean_u for x in data.get("users", [])):
                        st.error("اسم المستخدم موجود بالفعل.")
                    else:
                        data.setdefault("users", []).append({
                            "id": uid("USR"),
                            "name": u_name.strip(),
                            "username": clean_u,
                            "pinHash": hash_pin(u_pin),
                            "role": u_role,
                            "active": True,
                        })
                        persist_data(data)
                        st.success("تم إضافة المستخدم ومزامنته.")
                        st.rerun()

            for idx_u, u in enumerate(data.get("users", [])):
                ru1, ru2, ru3, ru4 = st.columns([2.2, 2.2, 1.3, 1.3])
                ru1.write(f"**{u.get('name')}** (`{u.get('username')}`)")
                ru2.write(ROLE_LABELS.get(u.get("role"), u.get("role")))
                is_act = bool(u.get("active", True))
                with ru3:
                    if st.button("تعطيل" if is_act else "تفعيل", key=f"tog_u_{u['id']}", use_container_width=True):
                        if u.get("username") == curr_user.get("username"):
                            st.warning("لا يمكنك تعطيل حسابك الحالي أثناء الدخول.")
                        else:
                            u["active"] = not is_act
                            persist_data(data)
                            st.rerun()
                with ru4:
                    if u.get("username") != "admin" and st.button("حذف", key=f"del_u_{u['id']}", use_container_width=True):
                        data["users"].pop(idx_u)
                        persist_data(data)
                        st.rerun()


if __name__ == "__main__":
    main()
