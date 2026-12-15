import streamlit as st
import pandas as pd
import json
import os
import datetime
import random
import string
import streamlit.components.v1 as components
import plotly.express as px

# ==============================================================================
# إعداد الصفحة والتصميم العام (RTL + خط Cairo + ألوان الزيتوني والذهبي)
# ==============================================================================
st.set_page_config(
    page_title="نظام إدارة توزيع ومبيعات المخللات",
    page_icon="🥒",
    layout="wide",
    initial_sidebar_state="expanded"
)

DATA_FILE = "pickles_erp_data.json"

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"], .stApp {
        font-family: 'Cairo', sans-serif !important;
        direction: rtl;
        text-align: right;
    }

    /* القائمة الجانبية بلون الزيتوني الغامق */
    section[data-testid="stSidebar"] {
        background-color: #293722 !important;
        color: #ffffff !important;
    }
    section[data-testid="stSidebar"] * {
        color: #f4f7f2 !important;
    }
    section[data-testid="stSidebar"] .stRadio > div {
        gap: 6px;
    }
    section[data-testid="stSidebar"] label[data-baseweb="radio"] {
        background-color: #314228;
        padding: 10px 14px;
        border-radius: 12px;
        border-right: 4px solid transparent;
        transition: all 0.2s;
    }
    section[data-testid="stSidebar"] label[data-baseweb="radio"]:has(input:checked) {
        background-color: #3a512f !important;
        border-right: 4px solid #e2b056 !important;
        font-weight: 800 !important;
    }

    /* البطاقات والمؤشرات */
    .kpi-card {
        background: #ffffff;
        border-radius: 16px;
        padding: 18px 20px;
        border: 1px solid #e5ece0;
        box-shadow: 0 2px 8px rgba(0,0,0,0.04);
        margin-bottom: 10px;
    }
    .kpi-title {
        font-size: 13px;
        font-weight: 700;
        color: #64748b;
        margin-bottom: 6px;
    }
    .kpi-value {
        font-size: 24px;
        font-weight: 800;
        color: #1f2937;
    }
    .kpi-sub {
        font-size: 12px;
        color: #6b7280;
        margin-top: 6px;
    }
    .border-amber { border-right: 5px solid #f59e0b !important; }
    .border-gold { border-right: 5px solid #d99834 !important; }
    .border-blue { border-right: 5px solid #2563eb !important; }
    .border-emerald { border-right: 5px solid #059669 !important; }

    .banner-olive {
        background: linear-gradient(270deg, #293722 0%, #3a512f 100%);
        color: #ffffff;
        padding: 20px;
        border-radius: 16px;
        margin: 12px 0 20px 0;
        box-shadow: 0 4px 12px rgba(41,55,34,0.15);
    }

    .stButton > button {
        border-radius: 12px !important;
        font-weight: 700 !important;
        font-family: 'Cairo', sans-serif !important;
    }

    /* تحسين الجداول */
    [data-testid="stDataFrame"] {
        direction: rtl;
    }
</style>
""", unsafe_allow_html=True)

# ==============================================================================
# دوال التواريخ والتنسيق والأرقام الصحيحة
# ==============================================================================
def get_today_iso() -> str:
    return datetime.date.today().strftime("%Y-%m-%d")

def get_offset_iso(days: int) -> str:
    return (datetime.date.today() + datetime.timedelta(days=days)).strftime("%Y-%m-%d")

def format_date_ddmmyyyy(iso_str: str) -> str:
    if not iso_str:
        return "-"
    parts = str(iso_str).split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return str(iso_str)

def format_money(val) -> str:
    num = int(round(float(val or 0)))
    return f"{num:,} ج.م"

def gen_id(prefix: str) -> str:
    rand = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    ts = int(datetime.datetime.now().timestamp() * 1000)
    return f"{prefix}-{ts}-{rand}"

def normalize_order_status(raw: str) -> str:
    if raw in ("under_prep", "preparing"):
        return "under_prep"
    return "delivered"

# ==============================================================================
# إدارة البيانات (الحفظ التلقائي في JSON + البيانات التجريبية)
# ==============================================================================
def get_demo_data() -> dict:
    today = get_today_iso()
    yesterday = get_offset_iso(-1)
    two_days_ago = get_offset_iso(-2)
    tomorrow = get_offset_iso(1)

    return {
        "settings": {
            "projectName": "البركة للمخللات",
            "projectPhone": "01098765432",
            "projectAddress": "القاهرة - مدينة نصر - مخزن التوزيع",
            "partnerName": "الحاج سيد (شريك البضاعة)"
        },
        "products": [
            {"id": "p1", "name": "مخلل مشكل", "unit": "جردل 10 كيلو", "sellPrice": 185, "minStock": 10},
            {"id": "p2", "name": "زيتون كلاماتا", "unit": "جردل 5 كيلو", "sellPrice": 350, "minStock": 5},
            {"id": "p3", "name": "خيار مخلل", "unit": "جردل 10 كيلو", "sellPrice": 210, "minStock": 8},
            {"id": "p4", "name": "ليمون معصفر", "unit": "جردل 5 كيلو", "sellPrice": 240, "minStock": 5},
            {"id": "p5", "name": "هالبينو مخلل", "unit": "برطمان", "sellPrice": 60, "minStock": 12},
            {"id": "p6", "name": "جزر مخلل", "unit": "جردل 10 كيلو", "sellPrice": 150, "minStock": 6}
        ],
        "supplyVouchers": [
            {"id": "SUP-101", "date": two_days_ago, "productId": "p1", "qty": 25, "unitPrice": 185, "total": 4625, "notes": "توريد أولي مخلل مشكل"},
            {"id": "SUP-102", "date": two_days_ago, "productId": "p2", "qty": 18, "unitPrice": 350, "total": 6300, "notes": "توريد زيتون كلاماتا"},
            {"id": "SUP-103", "date": two_days_ago, "productId": "p3", "qty": 24, "unitPrice": 210, "total": 5040, "notes": "توريد خيار مخلل"},
            {"id": "SUP-104", "date": yesterday, "productId": "p4", "qty": 15, "unitPrice": 240, "total": 3600, "notes": "توريد ليمون معصفر"},
            {"id": "SUP-105", "date": yesterday, "productId": "p5", "qty": 12, "unitPrice": 60, "total": 720, "notes": "توريد هالبينو مخلل"},
            {"id": "SUP-106", "date": yesterday, "productId": "p6", "qty": 16, "unitPrice": 150, "total": 2400, "notes": "توريد جزر مخلل"}
        ],
        "couriers": [
            {"id": "c1", "name": "كابتن أحمد حسن", "phone": "01011223344", "rateType": "fixed", "rateVal": 25, "defaultClientFee": 45},
            {"id": "c2", "name": "كابتن كريم عادل", "phone": "01122334455", "rateType": "fixed", "rateVal": 30, "defaultClientFee": 50},
            {"id": "c3", "name": "كابتن مصطفى طارق", "phone": "01233445566", "rateType": "manual", "rateVal": 0, "defaultClientFee": 40}
        ],
        "customers": [
            {"id": "cust1", "name": "مطعم أبو شقرة للمشويات", "phone": "01055566677", "area": "مصر الجديدة", "address": "شارع الميرغني"},
            {"id": "cust2", "name": "سوبر ماركت أولاد رجب", "phone": "01144433322", "area": "مدينة نصر", "address": "الحي العاشر"},
            {"id": "cust3", "name": "مطعم البرنس الشعبي", "phone": "01299988877", "area": "إمبابة", "address": "شارع طلعت حرب"}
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
                    {"productId": "p3", "name": "خيار مخلل", "unit": "جردل 10 كيلو", "qty": 8, "sellPrice": 210}
                ],
                "goodsSubtotal": 3780,
                "discount": 80,
                "netGoodsTotal": 3700,
                "deliveryFee": 45,
                "courierWage": 25,
                "deliveryProfit": 20,
                "grandTotal": 3745,
                "notes": "خصم عميل 80 ج.م"
            },
            {
                "id": "INV-1002",
                "date": today,
                "deliveryDate": today,
                "orderStatus": "delivered",
                "customerId": "cust2",
                "customerName": "سوبر ماركت أولاد رجب",
                "customerPhone": "01144433322",
                "courierId": "c2",
                "paymentType": "cash",
                "items": [
                    {"productId": "p1", "name": "مخلل مشكل", "unit": "جردل 10 كيلو", "qty": 10, "sellPrice": 185},
                    {"productId": "p4", "name": "ليمون معصفر", "unit": "جردل 5 كيلو", "qty": 11, "sellPrice": 240}
                ],
                "goodsSubtotal": 4490,
                "discount": 0,
                "netGoodsTotal": 4490,
                "deliveryFee": 50,
                "courierWage": 30,
                "deliveryProfit": 20,
                "grandTotal": 4540,
                "notes": ""
            },
            {
                "id": "INV-1003",
                "date": today,
                "deliveryDate": tomorrow,
                "orderStatus": "under_prep",
                "customerId": "cust3",
                "customerName": "مطعم البرنس الشعبي",
                "customerPhone": "01299988877",
                "courierId": "c1",
                "paymentType": "cash",
                "items": [
                    {"productId": "p6", "name": "جزر مخلل", "unit": "جردل 10 كيلو", "qty": 11, "sellPrice": 150}
                ],
                "goodsSubtotal": 1650,
                "discount": 50,
                "netGoodsTotal": 1600,
                "deliveryFee": 45,
                "courierWage": 25,
                "deliveryProfit": 20,
                "grandTotal": 1645,
                "notes": "تجهيز وتسليم غداً صباحاً"
            }
        ],
        "partnerSettlements": [
            {"id": "PS-101", "date": today, "amount": 3000, "method": "انستاباي / تحويل بنكي", "status": "completed", "notes": "توريد دفعة من قيمة البضاعة المباعة"}
        ],
        "settlements": [
            {"id": "CS-101", "courierId": "c1", "date": today, "amount": 2000, "method": "نقدي (كاش)", "status": "completed", "notes": "توريد جزء من عهدة التحصيل"}
        ]
    }

def migrate_loaded_data(parsed: dict) -> dict:
    default_settings = {
        "projectName": "البركة للمخللات",
        "projectPhone": "01012345678",
        "projectAddress": "القاهرة - منطقة التوزيع الرئيسية",
        "partnerName": "الحاج سيد (شريك البضاعة)"
    }
    raw_c_settle = parsed.get("settlements") or parsed.get("courierSettlements") or []
    raw_p_settle = parsed.get("partnerSettlements") or parsed.get("partnerPayments") or []

    invoices = []
    for inv in parsed.get("invoices", []):
        inv_date = inv.get("date") or get_today_iso()
        invoices.append({
            **inv,
            "date": inv_date,
            "deliveryDate": inv.get("deliveryDate") or inv_date,
            "orderStatus": normalize_order_status(inv.get("orderStatus") or inv.get("status", "delivered"))
        })

    settlements = []
    for s in raw_c_settle:
        settlements.append({
            "id": s.get("id") or gen_id("CS"),
            "courierId": s.get("courierId", ""),
            "date": s.get("date") or get_today_iso(),
            "amount": max(0, int(round(float(s.get("amount", 0))))),
            "method": s.get("method") or "نقدي (كاش)",
            "status": s.get("status") or "completed",
            "notes": s.get("notes") or ""
        })

    partner_settlements = []
    for p in raw_p_settle:
        partner_settlements.append({
            "id": p.get("id") or gen_id("PS"),
            "date": p.get("date") or get_today_iso(),
            "amount": max(0, int(round(float(p.get("amount", 0))))),
            "method": p.get("method") or "نقدي (كاش)",
            "status": p.get("status") or "completed",
            "notes": p.get("notes") or ""
        })

    return {
        "settings": {**default_settings, **(parsed.get("settings") or {})},
        "products": parsed.get("products", []),
        "supplyVouchers": parsed.get("supplyVouchers", []),
        "couriers": parsed.get("couriers", []),
        "customers": parsed.get("customers", []),
        "invoices": invoices,
        "settlements": settlements,
        "partnerSettlements": partner_settlements
    }

def load_data() -> dict:
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return migrate_loaded_data(json.load(f))
        except Exception:
            pass
    data = get_demo_data()
    save_data(data)
    return data

def save_data(data: dict):
    payload = {
        **data,
        "courierSettlements": data["settlements"],
        "partnerPayments": data["partnerSettlements"]
    }
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

# تهيئة حالة الجلسة
if "app_data" not in st.session_state:
    st.session_state.app_data = load_data()
if "nav_tab" not in st.session_state:
    st.session_state.nav_tab = "لوحة القيادة والملخص"
if "pos_cart" not in st.session_state:
    st.session_state.pos_cart = []
if "editing_invoice_id" not in st.session_state:
    st.session_state.editing_invoice_id = None
if "print_html" not in st.session_state:
    st.session_state.print_html = None
if "print_title" not in st.session_state:
    st.session_state.print_title = ""

app_data = st.session_state.app_data

# ==============================================================================
# المحرك المحاسبي وحساب المخزون
# ==============================================================================
def get_product_stock_info(product_id: str, exclude_invoice_id: str = None) -> dict:
    total_in = sum(
        int(round(float(v.get("qty", 0))))
        for v in app_data["supplyVouchers"]
        if v.get("productId") == product_id
    )
    total_out = 0
    for inv in app_data["invoices"]:
        if exclude_invoice_id and inv.get("id") == exclude_invoice_id:
            continue
        for item in inv.get("items", []):
            if item.get("productId") == product_id:
                total_out += int(round(float(item.get("qty", 0))))
    return {
        "totalIn": total_in,
        "totalOut": total_out,
        "remaining": total_in - total_out
    }

def generate_fresh_invoice_id() -> str:
    max_seq = 1000
    for inv in app_data["invoices"]:
        inv_id = str(inv.get("id", ""))
        digits = ''.join(ch for ch in inv_id if ch.isdigit())
        if digits:
            max_seq = max(max_seq, int(digits))
    candidate = f"INV-{max_seq + 1}"
    if any(i.get("id") == candidate for i in app_data["invoices"]):
        return gen_id("INV")
    return candidate

def get_courier_stats(courier_id: str, date_from: str = "", date_to: str = "") -> dict:
    period_invoices = []
    for inv in app_data["invoices"]:
        if inv.get("courierId") != courier_id:
            continue
        d_date = inv.get("deliveryDate") or inv.get("date") or ""
        if date_from and d_date < date_from:
            continue
        if date_to and d_date > date_to:
            continue
        period_invoices.append(inv)

    delivered_period = [i for i in period_invoices if normalize_order_status(i.get("orderStatus")) == "delivered"]
    preparing_period = [i for i in period_invoices if normalize_order_status(i.get("orderStatus")) == "under_prep"]

    cash_collected = sum(int(round(float(i.get("grandTotal", 0)))) for i in delivered_period if i.get("paymentType") == "cash")
    preparing_val = sum(int(round(float(i.get("grandTotal", 0)))) for i in preparing_period)
    wage_earned = sum(int(round(float(i.get("courierWage", i.get("deliveryFee", 0))))) for i in delivered_period)
    period_net_remit = cash_collected - wage_earned

    all_delivered = [i for i in app_data["invoices"] if i.get("courierId") == courier_id and normalize_order_status(i.get("orderStatus")) == "delivered"]
    all_cash = sum(int(round(float(i.get("grandTotal", 0)))) for i in all_delivered if i.get("paymentType") == "cash")
    all_wages = sum(int(round(float(i.get("courierWage", i.get("deliveryFee", 0))))) for i in all_delivered)
    remitted = sum(
        int(round(float(s.get("amount", 0))))
        for s in app_data["settlements"]
        if s.get("courierId") == courier_id and (s.get("status") or "completed") == "completed"
    )
    remaining_to_remit = all_cash - all_wages - remitted

    return {
        "orderCount": len(delivered_period),
        "preparingCount": len(preparing_period),
        "preparingTotalValue": preparing_val,
        "cashCollected": cash_collected,
        "wageEarned": wage_earned,
        "periodNetRemit": period_net_remit,
        "remitted": remitted,
        "remainingToRemit": remaining_to_remit
    }

def get_financial_summary() -> dict:
    gross_goods = 0
    total_discounts = 0
    net_goods = 0
    credit_sales = 0
    total_delivery_rev = 0
    total_courier_wages = 0
    total_owner_profit = 0

    for inv in app_data["invoices"]:
        g_sub = int(round(float(inv.get("goodsSubtotal", 0))))
        disc = int(round(float(inv.get("discount", 0))))
        net_g = int(round(float(inv.get("netGoodsTotal", g_sub - disc))))
        d_fee = int(round(float(inv.get("deliveryFee", 0))))
        c_wage = int(round(float(inv.get("courierWage", d_fee))))
        d_prof = int(round(float(inv.get("deliveryProfit", d_fee - c_wage))))
        is_deliv = normalize_order_status(inv.get("orderStatus")) == "delivered"

        gross_goods += g_sub
        total_discounts += disc
        net_goods += net_g
        if inv.get("paymentType") == "credit":
            credit_sales += int(round(float(inv.get("grandTotal", 0))))
        if is_deliv:
            total_delivery_rev += d_fee
            total_courier_wages += c_wage
            total_owner_profit += d_prof

    inv_sell_val = 0
    for p in app_data["products"]:
        rem = get_product_stock_info(p["id"])["remaining"]
        if rem > 0:
            inv_sell_val += rem * int(round(float(p.get("sellPrice", 0))))

    total_supplied_val = sum(int(round(float(v.get("total", 0)))) for v in app_data["supplyVouchers"])
    partner_earned = net_goods
    total_partner_paid = sum(
        int(round(float(p.get("amount", 0))))
        for p in app_data["partnerSettlements"]
        if (p.get("status") or "completed") == "completed"
    )
    partner_due = partner_earned - total_partner_paid

    total_courier_custody = sum(get_courier_stats(c["id"])["remainingToRemit"] for c in app_data["couriers"])

    return {
        "grossGoodsSales": gross_goods,
        "totalDiscounts": total_discounts,
        "netGoodsSales": net_goods,
        "creditSales": credit_sales,
        "totalDeliveryRev": total_delivery_rev,
        "totalCourierWages": total_courier_wages,
        "totalOwnerDeliveryProfit": total_owner_profit,
        "invSellValue": inv_sell_val,
        "totalSuppliedValue": total_supplied_val,
        "partnerTotalEarned": partner_earned,
        "totalPartnerPaid": total_partner_paid,
        "partnerRemainingDue": partner_due,
        "totalCourierCustodyRemaining": total_courier_custody
    }

# ==============================================================================
# مولدات مستندات الطباعة النظيفة (HTML للطباعة المباشرة بدون صفحات بيضاء)
# ==============================================================================
def render_print_box():
    if not st.session_state.print_html:
        return
    with st.container():
        st.markdown("---")
        c1, c2 = st.columns([5, 1])
        with c1:
            st.subheader(f"🖨️ {st.session_state.print_title}")
        with c2:
            if st.button("✖ إغلاق المعاينة", use_container_width=True):
                st.session_state.print_html = None
                st.rerun()

        full_doc = f"""
        <!DOCTYPE html>
        <html lang="ar" dir="rtl">
        <head>
            <meta charset="UTF-8">
            <link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&display=swap" rel="stylesheet">
            <style>
                body {{ font-family: 'Cairo', sans-serif; direction: rtl; color: #111827; padding: 16px; background: #fff; }}
                table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 13px; }}
                th, td {{ border: 1px solid #cbd5e1; padding: 8px 10px; text-align: right; }}
                th {{ background-color: #314228; color: #ffffff; }}
                .header {{ display: flex; justify-content: space-between; border-bottom: 2px solid #3a512f; padding-bottom: 12px; margin-bottom: 14px; }}
                .box {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px; margin-bottom: 12px; font-size: 13px; }}
                .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
                .grid-3 {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; text-align: center; }}
                .print-btn {{ background: #3a512f; color: white; border: none; padding: 10px 22px; border-radius: 8px; font-family: 'Cairo'; font-weight: 700; cursor: pointer; margin-bottom: 14px; font-size: 14px; }}
                @media print {{ .no-print {{ display: none !important; }} body {{ padding: 0; }} }}
            </style>
        </head>
        <body>
            <button class="print-btn no-print" onclick="window.print()">🖨️ طباعة المستند الآن</button>
            {st.session_state.print_html}
        </body>
        </html>
        """
        components.html(full_doc, height=580, scrolling=True)
        st.markdown("---")

def build_invoice_print_html(inv_id: str) -> str:
    inv = next((i for i in app_data["invoices"] if i["id"] == inv_id), None)
    if not inv:
        return ""
    cust = next((c for c in app_data["customers"] if c["id"] == inv.get("customerId")), None)
    cour = next((c for c in app_data["couriers"] if c["id"] == inv.get("courierId")), None)

    cust_name = inv.get("customerName") or (cust["name"] if cust else "عميل")
    cust_phone = inv.get("customerPhone") or (cust.get("phone") if cust else "-")
    cust_addr = f"{cust.get('area', '')} - {cust.get('address', '')}".strip(" -") if cust else "-"

    g_sub = int(round(float(inv.get("goodsSubtotal", 0))))
    disc = int(round(float(inv.get("discount", 0))))
    d_fee = int(round(float(inv.get("deliveryFee", 0))))
    g_tot = int(round(float(inv.get("grandTotal", 0))))

    rows = ""
    for idx, item in enumerate(inv.get("items", []), 1):
        tot_line = int(round(float(item["qty"]))) * int(round(float(item["sellPrice"])))
        rows += f"""
        <tr>
            <td>{idx}</td>
            <td><strong>{item['name']}</strong></td>
            <td>{item['unit']}</td>
            <td><strong>{int(item['qty'])}</strong></td>
            <td>{format_money(item['sellPrice'])}</td>
            <td><strong>{format_money(tot_line)}</strong></td>
        </tr>
        """

    disc_row = f"<tr><td>خصم خاص للعميل:</td><td><strong>-{format_money(disc)}</strong></td></tr>" if disc > 0 else ""
    status_txt = "تحت التحضير" if normalize_order_status(inv.get("orderStatus")) == "under_prep" else "تم التسليم"
    pay_txt = "نقدي (كاش)" if inv.get("paymentType") == "cash" else "آجل (ذمم)"

    return f"""
    <div class="header">
        <div>
            <h2 style="margin:0; color:#293722;">{app_data['settings']['projectName']}</h2>
            <div style="font-size:12px; color:#4b5563;">{app_data['settings']['projectAddress']}</div>
            <div style="font-size:12px; color:#4b5563;">هاتف: {app_data['settings']['projectPhone']}</div>
        </div>
        <div style="text-align:left; font-size:13px;">
            <div style="background:#e5ece0; color:#293722; padding:4px 10px; border-radius:6px; font-weight:800; display:inline-block; margin-bottom:4px;">فاتورة مبيعات</div>
            <div>رقم الفاتورة: <strong>{inv['id']}</strong></div>
            <div>تاريخ الفاتورة: <strong>{format_date_ddmmyyyy(inv['date'])}</strong></div>
            <div>تاريخ التسليم: <strong>{format_date_ddmmyyyy(inv.get('deliveryDate') or inv['date'])}</strong></div>
            <div>الدفع: <strong>{pay_txt}</strong></div>
        </div>
    </div>
    <div class="grid-2">
        <div class="box">
            <div style="color:#64748b; font-size:11px;">بيانات العميل:</div>
            <div style="font-weight:800; font-size:15px;">{cust_name}</div>
            <div>الهاتف: {cust_phone or '-'}</div>
            <div>العنوان: {cust_addr or '-'}</div>
        </div>
        <div class="box">
            <div style="color:#64748b; font-size:11px;">بيانات التوصيل:</div>
            <div style="font-weight:800; font-size:15px;">المندوب: {cour['name'] if cour else '-'}</div>
            <div>حالة الأوردر: <strong>{status_txt}</strong></div>
            <div>ملاحظات: {inv.get('notes') or '-'}</div>
        </div>
    </div>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>الصنف</th>
                <th>الوحدة</th>
                <th>الكمية</th>
                <th>سعر الوحدة</th>
                <th>الإجمالي</th>
            </tr>
        </thead>
        <tbody>{rows}</tbody>
    </table>
    <div style="width:280px; margin-right:auto; margin-top:14px;">
        <table>
            <tr><td>إجمالي البضاعة قبل الخصم:</td><td><strong>{format_money(g_sub)}</strong></td></tr>
            {disc_row}
            <tr><td>رسوم التوصيل:</td><td><strong>{format_money(d_fee)}</strong></td></tr>
            <tr style="background:#f4f7f2; font-size:15px;"><td><strong>الإجمالي المطلوب:</strong></td><td><strong>{format_money(g_tot)}</strong></td></tr>
        </table>
    </div>
    <div class="grid-2" style="margin-top:36px; text-align:center; font-size:12px; color:#64748b;">
        <div>توقيع المستلم (العميل)<br><br>_____________________</div>
        <div>توقيع مندوب التوصيل<br><br>_____________________</div>
    </div>
    """

def build_low_stock_print_html() -> str:
    shortages = []
    for p in app_data["products"]:
        st_info = get_product_stock_info(p["id"])
        if st_info["remaining"] <= int(p.get("minStock", 0)):
            shortages.append({**p, **st_info})
    shortages.sort(key=lambda x: x["remaining"])

    rows = ""
    for idx, item in enumerate(shortages, 1):
        is_out = item["remaining"] <= 0
        min_s = int(item.get("minStock", 5))
        suggested = max(min_s * 2 - item["remaining"], 5)
        rows += f"""
        <tr>
            <td>{idx}</td>
            <td><strong>{item['name']}</strong></td>
            <td>{item['unit']}</td>
            <td>{item['totalOut']}</td>
            <td style="color:{'#b91c1c' if is_out else '#92400e'}; font-weight:800;">{item['remaining']}</td>
            <td><strong>{'منتهي (0)' if is_out else 'ناقص'}</strong></td>
            <td><strong>{suggested}</strong></td>
        </tr>
        """

    return f"""
    <div class="header">
        <div>
            <h2 style="margin:0;">{app_data['settings']['projectName']}</h2>
            <div style="color:#b91c1c; font-weight:800;">كشف طلب بضاعة عاجل (النواقص والأصناف المنتهية)</div>
            <div>موجه إلى: <strong>{app_data['settings']['partnerName']}</strong></div>
        </div>
        <div style="text-align:left; font-size:13px;">
            <div>تاريخ الكشف: <strong>{format_date_ddmmyyyy(get_today_iso())}</strong></div>
            <div>عدد الأصناف المطلوبة: <strong>{len(shortages)}</strong></div>
            <div>هاتف الإدارة: <strong>{app_data['settings']['projectPhone']}</strong></div>
        </div>
    </div>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>اسم الصنف</th>
                <th>الوحدة</th>
                <th>إجمالي المباع</th>
                <th>المتبقي الفعلي</th>
                <th>الحالة</th>
                <th>الكمية المقترح توريدها</th>
            </tr>
        </thead>
        <tbody>{rows or '<tr><td colspan="7">لا توجد نواقص حالياً</td></tr>'}</tbody>
    </table>
    """

# ==============================================================================
# القائمة الجانبية والشريط العلوي
# ==============================================================================
NAV_ITEMS = [
    "لوحة القيادة والملخص",
    "نقطة البيع وإصدار فاتورة",
    "سجل الفواتير والمبيعات",
    "المخزون ووارد الشريك",
    "التوريد وتصفية الشريك والمناديب",
    "المناديب والعملاء",
    "التقارير الشاملة والتصدير",
    "الإعدادات والنسخ الاحتياطي"
]

with st.sidebar:
    st.markdown(f"""
    <div style="padding: 10px 4px 16px 4px; border-bottom: 1px solid #3a512f; margin-bottom: 12px;">
        <div style="font-size: 20px; font-weight: 800; color: #e2b056;">🥒 {app_data['settings']['projectName']}</div>
        <div style="font-size: 12px; color: #ccd9c3;">إدارة التوزيع والشراكة</div>
    </div>
    """, unsafe_allow_html=True)

    selected_nav = st.radio(
        "القائمة الرئيسية",
        NAV_ITEMS,
        index=NAV_ITEMS.index(st.session_state.nav_tab),
        label_visibility="collapsed"
    )
    if selected_nav != st.session_state.nav_tab:
        st.session_state.nav_tab = selected_nav
        st.rerun()

    st.markdown("---")
    st.caption("نسخ احتياطي سريع (JSON)")
    backup_payload = json.dumps({
        **app_data,
        "courierSettlements": app_data["settlements"],
        "partnerPayments": app_data["partnerSettlements"]
    }, ensure_ascii=False, indent=2)
    st.download_button(
        "⬇️ تحميل نسخة JSON",
        data=backup_payload.encode("utf-8"),
        file_name=f"نسخة_احتياطية_مشروع_المخللات_{get_today_iso()}.json",
        mime="application/json",
        use_container_width=True
    )

    uploaded_sidebar = st.file_uploader("⬆️ استيراد نسخة JSON", type=["json"], key="sidebar_json_up")
    if uploaded_sidebar is not None:
        try:
            imported = json.loads(uploaded_sidebar.read().decode("utf-8"))
            if isinstance(imported, dict) and isinstance(imported.get("products"), list):
                st.session_state.app_data = migrate_loaded_data(imported)
                save_data(st.session_state.app_data)
                st.success("تم استعادة النسخة الاحتياطية بنجاح!")
                st.rerun()
        except Exception as e:
            st.error(f"ملف غير صالح: {e}")

    st.markdown("""
    <div style="background:#1e2919; padding:12px; border-radius:12px; margin-top:14px; font-size:12px;">
        <div style="display:flex; justify-content:space-between; margin-bottom:6px;">
            <span>حصة الشريك (البضاعة):</span>
            <strong style="color:#e2b056;">100% صافي</strong>
        </div>
        <div style="display:flex; justify-content:space-between;">
            <span>ربحك (الإدارة):</span>
            <strong style="color:#34d399;">صافي التوصيل</strong>
        </div>
    </div>
    """, unsafe_allow_html=True)

# الشريط العلوي
top_c1, top_c2, top_c3 = st.columns([5, 2, 2])
with top_c1:
    st.markdown(f"### {st.session_state.nav_tab}")
    st.caption(f"تاريخ اليوم: {format_date_ddmmyyyy(get_today_iso())}")
with top_c2:
    if st.button("➕ فاتورة بيع جديدة", use_container_width=True, type="primary"):
        st.session_state.editing_invoice_id = None
        st.session_state.pos_cart = []
        st.session_state.nav_tab = "نقطة البيع وإصدار فاتورة"
        st.rerun()
with top_c3:
    if st.button("🚚 استلام بضاعة من الشريك", use_container_width=True):
        st.session_state.nav_tab = "المخزون ووارد الشريك"
        st.rerun()

render_print_box()

# ==============================================================================
# 1. لوحة القيادة والملخص التنفيذي
# ==============================================================================
if st.session_state.nav_tab == "لوحة القيادة والملخص":
    stats = get_financial_summary()

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        st.markdown(f"""
        <div class="kpi-card border-amber">
            <div class="kpi-title">🤝 صافي مبيعات البضاعة (للشريك)</div>
            <div class="kpi-value" style="color:#92400e;">{format_money(stats['netGoodsSales'])}</div>
            <div class="kpi-sub">المتبقي للشريك: <strong style="color:#dc2626;">{format_money(stats['partnerRemainingDue'])}</strong> | خصومات: {format_money(stats['totalDiscounts'])}</div>
        </div>
        """, unsafe_allow_html=True)
    with k2:
        st.markdown(f"""
        <div class="kpi-card border-gold">
            <div class="kpi-title">🏭 قيمة المخزون المتبقي (بضاعة الشريك)</div>
            <div class="kpi-value">{format_money(stats['invSellValue'])}</div>
            <div class="kpi-sub">فواتير الآجل: <strong style="color:#d97706;">{format_money(stats['creditSales'])}</strong> | الفواتير: <strong>{len(app_data['invoices'])}</strong></div>
        </div>
        """, unsafe_allow_html=True)
    with k3:
        st.markdown(f"""
        <div class="kpi-card border-blue">
            <div class="kpi-title">🏍️ إيراد التوصيل وأجور المناديب</div>
            <div class="kpi-value" style="color:#1e40af;">{format_money(stats['totalDeliveryRev'])}</div>
            <div class="kpi-sub">أجور المناديب (للمُسلم): <strong style="color:#dc2626;">{format_money(stats['totalCourierWages'])}</strong></div>
        </div>
        """, unsafe_allow_html=True)
    with k4:
        st.markdown(f"""
        <div class="kpi-card border-emerald">
            <div class="kpi-title">💰 صافي ربحك (هامش التوصيل)</div>
            <div class="kpi-value" style="color:#047857;">{format_money(stats['totalOwnerDeliveryProfit'])}</div>
            <div class="kpi-sub">رسوم توصيل العملاء - أجور المناديب</div>
        </div>
        """, unsafe_allow_html=True)

    st.markdown(f"""
    <div class="banner-olive">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:16px;">
            <div>
                <div style="font-weight:800; font-size:16px; color:#e2b056;">🛡️ ملخص الفصل المالي (البضاعة للشريك والتوصيل لك)</div>
                <div style="font-size:12px; color:#e5ece0; margin-top:4px;">100% من صافي قيمة البضاعة المباعة (بعد خصم العميل) تذهب للشريك، وربحك الصافي هو الفرق بين رسوم توصيل العميل وأجرة المندوب.</div>
            </div>
            <div style="display:flex; gap:12px; flex-wrap:wrap;">
                <div style="background:rgba(255,255,255,0.1); padding:10px 16px; border-radius:12px; text-align:center;">
                    <div style="font-size:11px; color:#ccd9c3;">حق الشريك (بضاعة مباعة)</div>
                    <div style="font-weight:800; color:#fcd34d;">{format_money(stats['partnerTotalEarned'])}</div>
                </div>
                <div style="background:rgba(255,255,255,0.1); padding:10px 16px; border-radius:12px; text-align:center;">
                    <div style="font-size:11px; color:#ccd9c3;">ربحك الصافي (التوصيل)</div>
                    <div style="font-weight:800; color:#6ee7b7;">{format_money(stats['totalOwnerDeliveryProfit'])}</div>
                </div>
                <div style="background:rgba(255,255,255,0.1); padding:10px 16px; border-radius:12px; text-align:center;">
                    <div style="font-size:11px; color:#ccd9c3;">عهدة المناديب (المُسلم)</div>
                    <div style="font-weight:800; color:#7dd3fc;">{format_money(stats['totalCourierCustodyRemaining'])}</div>
                </div>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    col_chart, col_low = st.columns([2, 1])
    with col_chart:
        st.subheader("📊 تحليل مبيعات الأصناف")
        chart_rows = []
        for p in app_data["products"]:
            p_sales = 0
            for inv in app_data["invoices"]:
                for item in inv.get("items", []):
                    if item.get("productId") == p["id"]:
                        p_sales += int(round(float(item["qty"]))) * int(round(float(item["sellPrice"])))
            chart_rows.append({"الصنف": p["name"], "قيمة المبيعات (ج.م)": p_sales})
        if chart_rows:
            df_chart = pd.DataFrame(chart_rows)
            fig = px.bar(df_chart, x="الصنف", y="قيمة المبيعات (ج.م)", text_auto=True, color_discrete_sequence=["#49663a"])
            fig.update_layout(font=dict(family="Cairo"), margin=dict(t=20, b=20, l=10, r=10), height=320)
            st.plotly_chart(fig, use_container_width=True)

    with col_low:
        low_head1, low_head2 = st.columns([3, 2])
        with low_head1:
            st.subheader("⚠️ نواقص المخزون")
        with low_head2:
            if st.button("🖨️ طباعة النواقص", use_container_width=True):
                st.session_state.print_title = "كشف النواقص والمنتهي للشريك"
                st.session_state.print_html = build_low_stock_print_html()
                st.rerun()

        low_items = [p for p in app_data["products"] if get_product_stock_info(p["id"])["remaining"] <= int(p.get("minStock", 0))]
        if not low_items:
            st.success("✅ جميع الأصناف متوفرة بكميات آمنة")
        else:
            for p in low_items:
                rem = get_product_stock_info(p["id"])["remaining"]
                if rem <= 0:
                    st.error(f"**{p['name']}** ({p['unit']}) — **منتهي (0)** (حد التنبيه: {p['minStock']})")
                else:
                    st.warning(f"**{p['name']}** ({p['unit']}) — **متبقي {rem}** (حد التنبيه: {p['minStock']})")

    st.subheader("🧾 أحدث فواتير التوزيع")
    recent_invs = list(reversed(app_data["invoices"]))[:5]
    if not recent_invs:
        st.info("لا توجد فواتير مسجلة حتى الآن")
    else:
        for inv in recent_invs:
            cour = next((c for c in app_data["couriers"] if c["id"] == inv.get("courierId")), None)
            is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
            status_lbl = "🟡 تحت التحضير" if is_prep else "🟢 تم التسليم"
            rc1, rc2, rc3, rc4, rc5, rc6 = st.columns([1.2, 2.2, 1.5, 1.5, 1.5, 2.2])
            rc1.markdown(f"**{inv['id']}**\n\n\n\n{format_date_ddmmyyyy(inv.get('deliveryDate') or inv['date'])}")
            rc2.markdown(f"**{inv.get('customerName', 'عميل')}**\n\n\n\n{cour['name'] if cour else '-'}")
            rc3.markdown(status_lbl)
            rc4.markdown(f"للشريك: **{format_money(inv.get('netGoodsTotal', 0))}**")
            rc5.markdown(f"ربحك: **+{format_money(inv.get('deliveryProfit', 0))}**")
            with rc6:
                b1, b2 = st.columns(2)
                if b1.button("✏️ تعديل", key=f"dash_ed_{inv['id']}", use_container_width=True):
                    st.session_state.editing_invoice_id = inv["id"]
                    st.session_state.pos_cart = [dict(x) for x in inv.get("items", [])]
                    st.session_state.nav_tab = "نقطة البيع وإصدار فاتورة"
                    st.rerun()
                if b2.button("🖨️ طباعة", key=f"dash_pr_{inv['id']}", use_container_width=True):
                    st.session_state.print_title = f"معاينة وطباعة الفاتورة ({inv['id']})"
                    st.session_state.print_html = build_invoice_print_html(inv["id"])
                    st.rerun()
            st.divider()

# ==============================================================================
# 2. نقطة البيع وإصدار / تعديل فاتورة
# ==============================================================================
elif st.session_state.nav_tab == "نقطة البيع وإصدار فاتورة":
    edit_id = st.session_state.editing_invoice_id
    editing_inv = next((i for i in app_data["invoices"] if i["id"] == edit_id), None) if edit_id else None

    if editing_inv:
        eb1, eb2 = st.columns([4, 1])
        eb1.warning(f"✏️ **وضع تعديل الفاتورة: {editing_inv['id']}** — يتم ضبط المخزون تلقائياً عند حفظ التعديلات.")
        if eb2.button("إلغاء التعديل", use_container_width=True):
            st.session_state.editing_invoice_id = None
            st.session_state.pos_cart = []
            st.rerun()

    col_form, col_summary = st.columns([2, 1])

    with col_form:
        inv_badge = f"تعديل {editing_inv['id']}" if editing_inv else generate_fresh_invoice_id()
        st.markdown(f"#### 🛒 بيانات الفاتورة (`{inv_badge}`)")

        c1, c2 = st.columns(2)
        cust_options = {"": "عميل مباشر"}
        for c in app_data["customers"]:
            cust_options[c["id"]] = f"{c['name']} ({c.get('area', '')})"

        default_cust_id = editing_inv.get("customerId", "") if editing_inv else (app_data["customers"][0]["id"] if app_data["customers"] else "")
        cust_keys = list(cust_options.keys())
        cust_idx = cust_keys.index(default_cust_id) if default_cust_id in cust_keys else 0
        selected_cust_id = c1.selectbox("اختيار عميل مسجل *", cust_keys, index=cust_idx, format_func=lambda k: cust_options[k])

        cour_options = {"": "بدون مندوب"}
        for c in app_data["couriers"]:
            cour_options[c["id"]] = c["name"]
        default_cour_id = editing_inv.get("courierId", "") if editing_inv else (app_data["couriers"][0]["id"] if app_data["couriers"] else "")
        cour_keys = list(cour_options.keys())
        cour_idx = cour_keys.index(default_cour_id) if default_cour_id in cour_keys else 0
        selected_cour_id = c2.selectbox("مندوب التوصيل *", cour_keys, index=cour_idx, format_func=lambda k: cour_options[k])

        selected_cust_obj = next((c for c in app_data["customers"] if c["id"] == selected_cust_id), None)
        init_cust_name = editing_inv.get("customerName", "") if editing_inv else (selected_cust_obj["name"] if selected_cust_obj else "")
        init_cust_phone = editing_inv.get("customerPhone", "") if editing_inv else (selected_cust_obj.get("phone", "") if selected_cust_obj else "")

        c3, c4 = st.columns(2)
        cust_name_input = c3.text_input("اسم العميل على الفاتورة *", value=init_cust_name, placeholder="اكتب اسم العميل أو المحل")
        cust_phone_input = c4.text_input("رقم هاتف العميل", value=init_cust_phone, placeholder="01xxxxxxxxx")

        c5, c6 = st.columns(2)
        init_inv_date = datetime.date.fromisoformat(editing_inv["date"]) if editing_inv and editing_inv.get("date") else datetime.date.today()
        init_deliv_date = datetime.date.fromisoformat(editing_inv.get("deliveryDate") or editing_inv["date"]) if editing_inv else init_inv_date
        inv_date_val = c5.date_input("تاريخ تحرير الفاتورة", value=init_inv_date)
        deliv_date_val = c6.date_input("تاريخ التسليم للمندوب / العميل *", value=init_deliv_date)

        c7, c8 = st.columns(2)
        status_map = {"delivered": "تم التسليم للمندوب (مستحق التحصيل)", "under_prep": "تحت التحضير (لم يستلمه المندوب بعد)"}
        init_status = normalize_order_status(editing_inv.get("orderStatus")) if editing_inv else "delivered"
        order_status_val = c7.selectbox("حالة الأوردر وعهدة المندوب *", list(status_map.keys()), index=0 if init_status == "delivered" else 1, format_func=lambda k: status_map[k])

        pay_map = {"cash": "نقدي (تحصيل فوري مع المندوب)", "credit": "آجل (مديونية على العميل)"}
        init_pay = editing_inv.get("paymentType", "cash") if editing_inv else "cash"
        payment_type_val = c8.selectbox("طريقة الدفع", list(pay_map.keys()), index=0 if init_pay == "cash" else 1, format_func=lambda k: pay_map[k])

        st.markdown("##### 📦 إضافة أصناف للفاتورة")
        if not app_data["products"]:
            st.warning("لا توجد أصناف مسجلة بالمخزن. أضف أصنافاً أولاً من شاشة المخزون.")
        else:
            p_col1, p_col2, p_col3, p_col4 = st.columns([4, 1.5, 1.8, 1.5])
            prod_ids = [p["id"] for p in app_data["products"]]
            selected_prod_id = p_col1.selectbox(
                "الصنف (المتاح بالمخزن)",
                prod_ids,
                format_func=lambda pid: next(
                    f"{p['name']} ({p['unit']}) — المتاح: {get_product_stock_info(pid, edit_id)['remaining']}"
                    for p in app_data["products"] if p["id"] == pid
                )
            )
            sel_prod_obj = next(p for p in app_data["products"] if p["id"] == selected_prod_id)
            add_qty = p_col2.number_input("الكمية", min_value=1, value=1, step=1)
            add_price = p_col3.number_input("سعر الصنف", min_value=0, value=int(sel_prod_obj["sellPrice"]), step=1)
            p_col4.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
            if p_col4.button("➕ إضافة", use_container_width=True):
                stock_info = get_product_stock_info(selected_prod_id, edit_id)
                existing_item = next((x for x in st.session_state.pos_cart if x["productId"] == selected_prod_id), None)
                req_qty = int(add_qty) + (int(existing_item["qty"]) if existing_item else 0)
                if req_qty > stock_info["remaining"]:
                    st.error(f"الكمية المطلوبة ({req_qty}) تتجاوز المتاح بالمخزن ({stock_info['remaining']})!")
                else:
                    if existing_item:
                        existing_item["qty"] += int(add_qty)
                        existing_item["sellPrice"] = int(add_price)
                    else:
                        st.session_state.pos_cart.append({
                            "productId": sel_prod_obj["id"],
                            "name": sel_prod_obj["name"],
                            "unit": sel_prod_obj["unit"],
                            "qty": int(add_qty),
                            "sellPrice": int(add_price)
                        })
                    st.rerun()

        # عرض سلة الفاتورة
        if not st.session_state.pos_cart:
            st.info("لم يتم إضافة أصناف للفاتورة بعد")
        else:
            for idx, item in enumerate(st.session_state.pos_cart):
                ic1, ic2, ic3, ic4, ic5 = st.columns([3.5, 1.5, 1.8, 1.8, 1])
                ic1.markdown(f"**{item['name']}** ({item['unit']})")
                new_q = ic2.number_input("كمية", min_value=1, value=int(item["qty"]), step=1, key=f"cart_q_{idx}", label_visibility="collapsed")
                new_p = ic3.number_input("سعر", min_value=0, value=int(item["sellPrice"]), step=1, key=f"cart_p_{idx}", label_visibility="collapsed")
                if new_q != item["qty"] or new_p != item["sellPrice"]:
                    max_rem = get_product_stock_info(item["productId"], edit_id)["remaining"]
                    if new_q <= max_rem:
                        item["qty"] = int(new_q)
                        item["sellPrice"] = int(new_p)
                        st.rerun()
                    else:
                        st.error(f"الحد الأقصى المتاح: {max_rem}")
                ic4.markdown(f"**{format_money(int(item['qty']) * int(item['sellPrice']))}**")
                if ic5.button("🗑️", key=f"cart_del_{idx}"):
                    st.session_state.pos_cart.pop(idx)
                    st.rerun()

        notes_input = st.text_input("ملاحظات على الفاتورة (اختياري)", value=editing_inv.get("notes", "") if editing_inv else "", placeholder="مثال: التسليم قبل الساعة 4 عصراً...")

    with col_summary:
        st.markdown("#### 🧮 التفصيل المالي وفصل الذمم")
        goods_subtotal = sum(int(i["qty"]) * int(i["sellPrice"]) for i in st.session_state.pos_cart)

        selected_cour_obj = next((c for c in app_data["couriers"] if c["id"] == selected_cour_id), None)
        default_deliv_fee = int(editing_inv.get("deliveryFee", 0)) if editing_inv else (int(selected_cour_obj.get("defaultClientFee", 0)) if selected_cour_obj else 0)
        if editing_inv:
            default_cour_wage = int(editing_inv.get("courierWage", default_deliv_fee))
        elif selected_cour_obj:
            if selected_cour_obj.get("rateType") == "fixed":
                default_cour_wage = int(selected_cour_obj.get("rateVal", 0))
            elif selected_cour_obj.get("rateType") == "percent":
                default_cour_wage = int(round(goods_subtotal * float(selected_cour_obj.get("rateVal", 0)) / 100))
            else:
                default_cour_wage = 0
        else:
            default_cour_wage = 0

        discount_val = st.number_input("خصم للعميل (يُخصم من البضاعة - ج.م)", min_value=0, value=int(editing_inv.get("discount", 0)) if editing_inv else 0, step=5)
        d_col1, d_col2 = st.columns(2)
        delivery_fee_val = d_col1.number_input("توصيل للعميل (فاتورة)", min_value=0, value=default_deliv_fee, step=5)
        courier_wage_val = d_col2.number_input("أجرة المندوب الفعلية", min_value=0, value=default_cour_wage, step=5)

        actual_discount = min(goods_subtotal, int(discount_val))
        net_goods_total = goods_subtotal - actual_discount
        delivery_profit = int(delivery_fee_val) - int(courier_wage_val)
        grand_total = net_goods_total + int(delivery_fee_val)

        st.markdown(f"""
        <div class="kpi-card">
            <div style="display:flex; justify-content:space-between; margin-bottom:6px;"><span>إجمالي البضاعة قبل الخصم:</span><strong>{format_money(goods_subtotal)}</strong></div>
            <div style="display:flex; justify-content:space-between; margin-bottom:6px; color:#be123c;"><span>خصم العميل:</span><strong>-{format_money(actual_discount)}</strong></div>
            <div style="display:flex; justify-content:space-between; margin-bottom:8px; color:#1d4ed8;"><span>رسوم التوصيل للعميل:</span><strong>+{format_money(delivery_fee_val)}</strong></div>
            <div style="background:#f4f7f2; padding:10px; border-radius:10px; display:flex; justify-content:space-between; font-size:16px; color:#293722;">
                <strong>المطلوب تحصيله:</strong><strong>{format_money(grand_total)}</strong>
            </div>
        </div>
        <div style="background:#fffbeb; border:1px solid #fde68a; border-radius:12px; padding:12px; font-size:13px; margin-bottom:12px;">
            <div style="font-weight:800; color:#78350f; margin-bottom:6px;">🔒 توزيع المستحقات الداخلي (لا يظهر للعميل):</div>
            <div style="display:flex; justify-content:space-between;"><span>مستحق الشريك (100% صافي البضاعة):</span><strong style="color:#92400e;">{format_money(net_goods_total)}</strong></div>
            <div style="display:flex; justify-content:space-between;"><span>مستحق المندوب (أجرة التوصيل):</span><strong style="color:#3730a3;">{format_money(courier_wage_val)}</strong></div>
            <hr style="margin:6px 0; border-color:#fcd34d;">
            <div style="display:flex; justify-content:space-between; color:#065f46; font-size:14px;"><strong>صافي ربحك (هامش التوصيل):</strong><strong>{format_money(delivery_profit)}</strong></div>
        </div>
        """, unsafe_allow_html=True)

        def commit_invoice(and_print: bool):
            if not st.session_state.pos_cart:
                st.error("لا يمكن حفظ فاتورة فارغة! أضف صنفاً واحداً على الأقل.")
                return
            if not cust_name_input.strip():
                st.error("يرجى إدخال اسم العميل على الفاتورة أولاً.")
                return
            for item in st.session_state.pos_cart:
                rem = get_product_stock_info(item["productId"], edit_id)["remaining"]
                if int(item["qty"]) > rem:
                    st.error(f"كمية ({item['name']}) المطلوبة ({item['qty']}) أكبر من المتاح بالمخزن ({rem})")
                    return

            inv_record = {
                "id": edit_id if edit_id else generate_fresh_invoice_id(),
                "date": inv_date_val.strftime("%Y-%m-%d"),
                "deliveryDate": deliv_date_val.strftime("%Y-%m-%d"),
                "orderStatus": order_status_val,
                "customerId": selected_cust_id,
                "customerName": cust_name_input.strip(),
                "customerPhone": cust_phone_input.strip(),
                "courierId": selected_cour_id,
                "paymentType": payment_type_val,
                "items": [dict(x) for x in st.session_state.pos_cart],
                "goodsSubtotal": goods_subtotal,
                "discount": actual_discount,
                "netGoodsTotal": net_goods_total,
                "deliveryFee": int(delivery_fee_val),
                "courierWage": int(courier_wage_val),
                "deliveryProfit": delivery_profit,
                "grandTotal": grand_total,
                "notes": notes_input.strip()
            }

            if edit_id:
                idx = next(i for i, x in enumerate(app_data["invoices"]) if x["id"] == edit_id)
                app_data["invoices"][idx] = inv_record
            else:
                app_data["invoices"].append(inv_record)

            save_data(app_data)
            saved_id = inv_record["id"]
            st.session_state.editing_invoice_id = None
            st.session_state.pos_cart = []
            if and_print:
                st.session_state.print_title = f"معاينة وطباعة الفاتورة ({saved_id})"
                st.session_state.print_html = build_invoice_print_html(saved_id)
            st.success(f"تم حفظ الفاتورة {saved_id} بنجاح!")
            st.rerun()

        if st.button("🖨️ حفظ الفاتورة وطباعتها", type="primary", use_container_width=True):
            commit_invoice(True)
        if st.button("💾 حفظ الفاتورة فقط", use_container_width=True):
            commit_invoice(False)

# ==============================================================================
# 3. سجل الفواتير والمبيعات
# ==============================================================================
elif st.session_state.nav_tab == "سجل الفواتير والمبيعات":
    f1, f2, f3, f4 = st.columns(4)
    q_search = f1.text_input("🔍 بحث برقم الفاتورة أو العميل", "")
    cour_f_opts = {"": "كل المناديب", **{c["id"]: c["name"] for c in app_data["couriers"]}}
    q_cour = f2.selectbox("المندوب", list(cour_f_opts.keys()), format_func=lambda k: cour_f_opts[k])
    status_f_opts = {"": "كل حالات الأوردر", "delivered": "تم التسليم للمندوب", "under_prep": "تحت التحضير (لم يُسلم)"}
    q_status = f3.selectbox("حالة الأوردر", list(status_f_opts.keys()), format_func=lambda k: status_f_opts[k])
    pay_f_opts = {"": "كل حالات الدفع", "cash": "نقدي", "credit": "آجل (مديونية)"}
    q_pay = f4.selectbox("الدفع", list(pay_f_opts.keys()), format_func=lambda k: pay_f_opts[k])

    filtered = []
    for inv in reversed(app_data["invoices"]):
        if q_search.strip() and q_search.lower() not in inv["id"].lower() and q_search.lower() not in inv.get("customerName", "").lower():
            continue
        if q_cour and inv.get("courierId") != q_cour:
            continue
        if q_status and normalize_order_status(inv.get("orderStatus")) != q_status:
            continue
        if q_pay and inv.get("paymentType") != q_pay:
            continue
        filtered.append(inv)

    if not filtered:
        st.info("لا توجد فواتير مطابقة للبحث")
    else:
        for inv in filtered:
            cour = next((c for c in app_data["couriers"] if c["id"] == inv.get("courierId")), None)
            is_prep = normalize_order_status(inv.get("orderStatus")) == "under_prep"
            st_lbl = "🟡 تحت التحضير" if is_prep else "🔵 تم التسليم"
            pay_lbl = "🟢 نقدي" if inv.get("paymentType") == "cash" else "🟠 آجل"

            with st.container(border=True):
                c1, c2, c3, c4, c5 = st.columns([1.4, 2.2, 1.5, 2.2, 2.5])
                c1.markdown(f"**{inv['id']}**\n\n\n\nتسليم: {format_date_ddmmyyyy(inv.get('deliveryDate') or inv['date'])}")
                c2.markdown(f"**{inv.get('customerName', 'عميل')}**\n\n\n\nالمندوب: {cour['name'] if cour else '-'}")
                c3.markdown(f"{st_lbl}\n\n\n\n{pay_lbl}")
                c4.markdown(f"للشريك: **{format_money(inv.get('netGoodsTotal', 0))}**\n\n\n\nربحك بالتوصيل: **+{format_money(inv.get('deliveryProfit', 0))}**")
                with c5:
                    ac1, ac2, ac3, ac4 = st.columns(4)
                    if is_prep:
                        if ac1.button("🚚", key=f"deliv_{inv['id']}", help="تسليم للمندوب الآن"):
                            inv["orderStatus"] = "delivered"
                            save_data(app_data)
                            st.rerun()
                    elif inv.get("paymentType") == "credit":
                        if ac1.button("✅", key=f"paid_{inv['id']}", help="تحصيل الفاتورة الآجل"):
                            inv["paymentType"] = "cash"
                            save_data(app_data)
                            st.rerun()

                    if ac2.button("✏️", key=f"ed_{inv['id']}", help="تعديل الفاتورة"):
                        st.session_state.editing_invoice_id = inv["id"]
                        st.session_state.pos_cart = [dict(x) for x in inv.get("items", [])]
                        st.session_state.nav_tab = "نقطة البيع وإصدار فاتورة"
                        st.rerun()

                    if ac3.button("🖨️", key=f"pr_{inv['id']}", help="طباعة الفاتورة"):
                        st.session_state.print_title = f"معاينة وطباعة الفاتورة ({inv['id']})"
                        st.session_state.print_html = build_invoice_print_html(inv["id"])
                        st.rerun()

                    if ac4.button("🗑️", key=f"rm_{inv['id']}", help="حذف الفاتورة"):
                        app_data["invoices"] = [x for x in app_data["invoices"] if x["id"] != inv["id"]]
                        save_data(app_data)
                        st.rerun()

# ==============================================================================
# 4. المخزون ووارد الشريك
# ==============================================================================
elif st.session_state.nav_tab == "المخزون ووارد الشريك":
    tab_stock, tab_add_prod, tab_supply = st.tabs(["📦 أرصدة الأصناف الحالية", "➕ إضافة / تعديل صنف", "🚚 أذونات الوارد من الشريك"])

    with tab_stock:
        top_s1, top_s2 = st.columns([3, 1])
        stock_filter = top_s1.selectbox("فلتر العرض", ["all", "low", "out"], format_func=lambda k: {"all": "عرض كل الأصناف", "low": "النواقص والأصناف المنتهية فقط", "out": "الأصناف المنتهية تماماً (0)"}[k])
        with top_s2:
            st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
            if st.button("🖨️ طباعة كشف النواقص", use_container_width=True):
                st.session_state.print_title = "كشف النواقص والمنتهي للشريك"
                st.session_state.print_html = build_low_stock_print_html()
                st.rerun()

        rows = []
        for p in app_data["products"]:
            st_info = get_product_stock_info(p["id"])
            rem = st_info["remaining"]
            min_s = int(p.get("minStock", 0))
            if stock_filter == "low" and rem > min_s:
                continue
            if stock_filter == "out" and rem > 0:
                continue
            status_txt = "🔴 منتهي (0)" if rem <= 0 else ("🟠 ناقص" if rem <= min_s else "🟢 متوفر")
            rows.append({
                "اسم الصنف": p["name"],
                "الوحدة": p["unit"],
                "سعر البضاعة (للشريك)": format_money(p["sellPrice"]),
                "إجمالي الوارد": st_info["totalIn"],
                "المباع (الصادر)": st_info["totalOut"],
                "المتبقي الفعلي": rem,
                "الحالة": status_txt,
                "قيمة المتبقي بالمخزن": format_money(max(0, rem) * int(p["sellPrice"]))
            })
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.info("لا توجد أصناف مطابقة للعرض")

    with tab_add_prod:
        with st.form("add_product_form"):
            st.subheader("إضافة صنف مخلل جديد")
            pn = st.text_input("اسم الصنف *", placeholder="مثال: زيتون كلاماتا فاخر")
            pc1, pc2 = st.columns(2)
            pu = pc1.selectbox("الوحدة / العبوة *", ["جردل 5 كيلو", "جردل 10 كيلو", "جردل 15 كيلو", "برطمان", "كرتونة", "كيلو"])
            pmin = pc2.number_input("حد التنبيه للنواقص", min_value=0, value=5, step=1)
            psell = st.number_input("سعر بيع الصنف المعتمد (قيمة بضاعة الشريك) *", min_value=1, value=150, step=5)
            pinit = st.number_input("رصيد افتتاحي وارد من الشريك (اختياري)", min_value=0, value=0, step=1)
            if st.form_submit_button("💾 حفظ الصنف", type="primary"):
                if not pn.strip():
                    st.error("يرجى إدخال اسم الصنف")
                else:
                    new_pid = gen_id("PRD")
                    app_data["products"].append({
                        "id": new_pid,
                        "name": pn.strip(),
                        "unit": pu,
                        "sellPrice": int(psell),
                        "minStock": int(pmin)
                    })
                    if int(pinit) > 0:
                        app_data["supplyVouchers"].append({
                            "id": gen_id("SUP"),
                            "date": get_today_iso(),
                            "productId": new_pid,
                            "qty": int(pinit),
                            "unitPrice": int(psell),
                            "total": int(pinit) * int(psell),
                            "notes": "رصيد افتتاحي عند إضافة الصنف"
                        })
                    save_data(app_data)
                    st.success("تم إضافة الصنف بنجاح!")
                    st.rerun()

    with tab_supply:
        if app_data["products"]:
            with st.form("supply_voucher_form"):
                st.subheader("تسجيل إذن وارد بضاعة من الشريك")
                sp_id = st.selectbox("اختر الصنف *", [p["id"] for p in app_data["products"]], format_func=lambda pid: next(f"{p['name']} ({p['unit']})" for p in app_data["products"] if p["id"] == pid))
                sc1, sc2, sc3 = st.columns(3)
                sp_qty = sc1.number_input("الكمية الواردة *", min_value=1, value=10, step=1)
                default_sp_price = next(int(p["sellPrice"]) for p in app_data["products"] if p["id"] == sp_id)
                sp_price = sc2.number_input("سعر الوحدة المعتمد", min_value=0, value=default_sp_price, step=5)
                sp_date = sc3.date_input("تاريخ الاستلام", value=datetime.date.today())
                sp_notes = st.text_input("ملاحظات (رقم النقلة / السيارة)", placeholder="مثال: توريد الأسبوع الأول")
                if st.form_submit_button("✅ اعتماد الإذن وإضافة للمخزن", type="primary"):
                    prod_obj = next(p for p in app_data["products"] if p["id"] == sp_id)
                    prod_obj["sellPrice"] = int(sp_price)
                    app_data["supplyVouchers"].append({
                        "id": gen_id("SUP"),
                        "date": sp_date.strftime("%Y-%m-%d"),
                        "productId": sp_id,
                        "qty": int(sp_qty),
                        "unitPrice": int(sp_price),
                        "total": int(sp_qty) * int(sp_price),
                        "notes": sp_notes.strip()
                    })
                    save_data(app_data)
                    st.success("تم تسجيل إذن الوارد وإضافة الكمية للمخزون!")
                    st.rerun()

        st.markdown("#### سجل أذونات البضاعة الواردة من الشريك")
        for v in reversed(app_data["supplyVouchers"]):
            prod = next((p for p in app_data["products"] if p["id"] == v.get("productId")), None)
            vc1, vc2, vc3, vc4, vc5 = st.columns([1.5, 1.5, 2.5, 2, 1])
            vc1.markdown(f"**{v['id']}**")
            vc2.markdown(format_date_ddmmyyyy(v.get("date")))
            vc3.markdown(f"**{prod['name'] if prod else 'صنف'}** (+{v['qty']})")
            vc4.markdown(f"**{format_money(v.get('total', 0))}**")
            if vc5.button("🗑️", key=f"del_sup_{v['id']}"):
                app_data["supplyVouchers"] = [x for x in app_data["supplyVouchers"] if x["id"] != v["id"]]
                save_data(app_data)
                st.rerun()

# ==============================================================================
# 5. التوريد وتصفية الشريك والمناديب بالتاريخ
# ==============================================================================
elif st.session_state.nav_tab == "التوريد وتصفية الشريك والمناديب":
    tab_partner, tab_couriers = st.tabs(["🤝 كشف حساب وتوريد الشريك", "🏍️ حسابات وتوريد المناديب بالتاريخ"])

    with tab_partner:
        stats = get_financial_summary()
        st.markdown(f"#### كشف حساب الشريك: **{app_data['settings']['partnerName']}**")
        p1, p2, p3, p4, p5 = st.columns(5)
        p1.metric("قيمة البضاعة الموردة", format_money(stats["totalSuppliedValue"]))
        p2.metric("المباع قبل الخصم", format_money(stats["grossGoodsSales"]), f"-{format_money(stats['totalDiscounts'])} خصم")
        p3.metric("مستحقات الشريك (100%)", format_money(stats["partnerTotalEarned"]))
        p4.metric("إجمالي المدفوع للشريك", format_money(stats["totalPartnerPaid"]))
        p5.metric("المتبقي للشريك", format_money(stats["partnerRemainingDue"]))

        with st.form("partner_pay_form"):
            st.markdown("##### 💸 تسجيل توريد / دفعة جديدة للشريك")
            pp1, pp2, pp3, pp4 = st.columns(4)
            pp_amt = pp1.number_input("المبلغ (ج.م) *", min_value=1, value=max(1, stats["partnerRemainingDue"]), step=50)
            pp_date = pp2.date_input("التاريخ", value=datetime.date.today())
            pp_method = pp3.selectbox("طريقة التوريد", ["نقدي (كاش)", "انستاباي / تحويل بنكي", "فودافون كاش"])
            pp_status = pp4.selectbox("الحالة", ["completed", "pending"], format_func=lambda k: "تم التوريد / السداد" if k == "completed" else "قيد التوريد")
            pp_notes = st.text_input("ملاحظات", placeholder="مثال: توريد مستحقات بضاعة مباعة")
            if st.form_submit_button("✅ حفظ التوريد للشريك", type="primary"):
                app_data["partnerSettlements"].append({
                    "id": gen_id("PS"),
                    "date": pp_date.strftime("%Y-%m-%d"),
                    "amount": int(pp_amt),
                    "method": pp_method,
                    "status": pp_status,
                    "notes": pp_notes.strip()
                })
                save_data(app_data)
                st.success("تم تسجيل توريد الشريك بنجاح!")
                st.rerun()

        st.markdown("##### سجل توريدات ودفعات الشريك")
        for pay in reversed(app_data["partnerSettlements"]):
            pc1, pc2, pc3, pc4, pc5 = st.columns([1.5, 1.5, 2, 2.5, 1])
            pc1.markdown(format_date_ddmmyyyy(pay.get("date")))
            pc2.markdown(f"**{format_money(pay.get('amount', 0))}**")
            pc3.markdown(f"{pay.get('method', '')} ({'تم التوريد' if pay.get('status') == 'completed' else 'قيد التوريد'})")
            pc4.markdown(pay.get("notes") or "-")
            if pc5.button("🗑️", key=f"del_pp_{pay['id']}"):
                app_data["partnerSettlements"] = [x for x in app_data["partnerSettlements"] if x["id"] != pay["id"]]
                save_data(app_data)
                st.rerun()

    with tab_couriers:
        fc1, fc2, fc3, fc4 = st.columns(4)
        c_opts = {"": "جميع المناديب", **{c["id"]: c["name"] for c in app_data["couriers"]}}
        sel_c_filter = fc1.selectbox("المندوب", list(c_opts.keys()), format_func=lambda k: c_opts[k], key="acc_c_filt")
        use_date_filter = fc2.checkbox("تفعيل فلتر تاريخ التسليم", value=False)
        d_from = fc3.date_input("من تاريخ تسليم", value=datetime.date.today(), disabled=not use_date_filter)
        d_to = fc4.date_input("إلى تاريخ تسليم", value=datetime.date.today(), disabled=not use_date_filter)

        d_from_str = d_from.strftime("%Y-%m-%d") if use_date_filter else ""
        d_to_str = d_to.strftime("%Y-%m-%d") if use_date_filter else ""

        target_couriers = [c for c in app_data["couriers"] if not sel_c_filter or c["id"] == sel_c_filter]
        cour_rows = []
        for c in target_couriers:
            st_c = get_courier_stats(c["id"], d_from_str, d_to_str)
            cour_rows.append({
                "اسم المندوب": c["name"],
                "مُسلم (الفترة)": st_c["orderCount"],
                "تحت التحضير": st_c["preparingCount"],
                "النقدية المحصلة": format_money(st_c["cashCollected"]),
                "أجرة المندوب": format_money(st_c["wageEarned"]),
                "الصافي المطلوب للفترة": format_money(st_c["periodNetRemit"]),
                "إجمالي المتبقي التراكمي": format_money(st_c["remainingToRemit"])
            })
        if cour_rows:
            st.dataframe(pd.DataFrame(cour_rows), use_container_width=True, hide_index=True)

        if app_data["couriers"]:
            with st.form("courier_settle_form"):
                st.markdown("##### 💵 تسجيل توريد عهدة نقدية من المندوب")
                cs1, cs2, cs3, cs4 = st.columns(4)
                cs_cid = cs1.selectbox("المندوب *", [c["id"] for c in app_data["couriers"]], format_func=lambda cid: next(c["name"] for c in app_data["couriers"] if c["id"] == cid))
                cs_amt = cs2.number_input("المبلغ المورد (ج.م) *", min_value=1, value=500, step=50)
                cs_date = cs3.date_input("تاريخ التوريد", value=datetime.date.today())
                cs_method = cs4.selectbox("طريقة التوريد", ["نقدي (كاش)", "انستاباي / تحويل بنكي", "فودافون كاش"])
                cs_notes = st.text_input("ملاحظات", placeholder="تسوية يومية")
                if st.form_submit_button("✅ تأكيد توريد العهدة", type="primary"):
                    app_data["settlements"].append({
                        "id": gen_id("CS"),
                        "courierId": cs_cid,
                        "date": cs_date.strftime("%Y-%m-%d"),
                        "amount": int(cs_amt),
                        "method": cs_method,
                        "status": "completed",
                        "notes": cs_notes.strip()
                    })
                    save_data(app_data)
                    st.success("تم تسجيل توريد العهدة من المندوب بنجاح!")
                    st.rerun()

# ==============================================================================
# 6. المناديب والعملاء
# ==============================================================================
elif st.session_state.nav_tab == "المناديب والعملاء":
    col_cour, col_cust = st.columns(2)

    with col_cour:
        st.subheader("🚚 إدارة المناديب")
        with st.form("new_courier_form"):
            cn = st.text_input("اسم المندوب *", placeholder="مثال: أحمد محمود")
            cp = st.text_input("رقم الهاتف", placeholder="010xxxxxxxx")
            cc1, cc2, cc3 = st.columns(3)
            crt = cc1.selectbox("نظام الأجرة", ["fixed", "percent", "manual"], format_func=lambda k: {"fixed": "ثابت لكل فاتورة", "percent": "نسبة %", "manual": "متغيرة"}[k])
            crv = cc2.number_input("أجرة المندوب", min_value=0, value=25, step=5)
            ccf = cc3.number_input("توصيل العميل", min_value=0, value=45, step=5)
            if st.form_submit_button("➕ إضافة مندوب", type="primary"):
                if cn.strip():
                    app_data["couriers"].append({
                        "id": gen_id("COUR"),
                        "name": cn.strip(),
                        "phone": cp.strip(),
                        "rateType": crt,
                        "rateVal": int(crv),
                        "defaultClientFee": int(ccf)
                    })
                    save_data(app_data)
                    st.success("تم إضافة المندوب!")
                    st.rerun()

        for c in app_data["couriers"]:
            r1, r2, r3 = st.columns([3, 3, 1])
            r1.markdown(f"**{c['name']}** ({c.get('phone', '-')})")
            r2.markdown(f"أجرة: {format_money(c.get('rateVal', 0))} | عميل: {format_money(c.get('defaultClientFee', 0))}")
            if r3.button("🗑️", key=f"del_c_{c['id']}"):
                app_data["couriers"] = [x for x in app_data["couriers"] if x["id"] != c["id"]]
                save_data(app_data)
                st.rerun()

    with col_cust:
        st.subheader("🏪 إدارة العملاء (المطاعم والمحلات)")
        with st.form("new_customer_form"):
            cun = st.text_input("اسم العميل / المحل *", placeholder="مثال: مطعم البرنس للمشويات")
            cuc1, cuc2 = st.columns(2)
            cup = cuc1.text_input("رقم الهاتف", placeholder="011xxxxxxxx")
            cua = cuc2.text_input("المنطقة", placeholder="مثال: مدينة نصر")
            cuaddr = st.text_input("العنوان بالتفصيل", placeholder="الشارع / علامة مميزة")
            if st.form_submit_button("➕ إضافة عميل", type="primary"):
                if cun.strip():
                    app_data["customers"].append({
                        "id": gen_id("CUST"),
                        "name": cun.strip(),
                        "phone": cup.strip(),
                        "area": cua.strip(),
                        "address": cuaddr.strip()
                    })
                    save_data(app_data)
                    st.success("تم إضافة العميل!")
                    st.rerun()

        for c in app_data["customers"]:
            debt = sum(int(i.get("grandTotal", 0)) for i in app_data["invoices"] if i.get("customerId") == c["id"] and i.get("paymentType") == "credit")
            r1, r2, r3 = st.columns([3, 3, 1])
            r1.markdown(f"**{c['name']}** ({c.get('area', '')})")
            r2.markdown(f"آجل: **{format_money(debt)}**")
            if r3.button("🗑️", key=f"del_cu_{c['id']}"):
                app_data["customers"] = [x for x in app_data["customers"] if x["id"] != c["id"]]
                save_data(app_data)
                st.rerun()

# ==============================================================================
# 7. التقارير الشاملة والتصدير
# ==============================================================================
elif st.session_state.nav_tab == "التقارير الشاملة والتصدير":
    rc1, rc2, rc3 = st.columns([2, 2, 2])
    use_rep_dates = rc1.checkbox("فلترة التقارير بالتاريخ", value=False)
    rep_from = rc2.date_input("من تاريخ", value=datetime.date.today(), disabled=not use_rep_dates)
    rep_to = rc3.date_input("إلى تاريخ", value=datetime.date.today(), disabled=not use_rep_dates)

    rep_invs = []
    for inv in app_data["invoices"]:
        if use_rep_dates:
            if inv["date"] < rep_from.strftime("%Y-%m-%d") or inv["date"] > rep_to.strftime("%Y-%m-%d"):
                continue
        rep_invs.append(inv)

    p_net_sales = sum(int(i.get("netGoodsTotal", 0)) for i in rep_invs)
    p_deliv_rev = sum(int(i.get("deliveryFee", 0)) for i in rep_invs)
    p_cour_wage = sum(int(i.get("courierWage", 0)) for i in rep_invs)
    p_profit = sum(int(i.get("deliveryProfit", 0)) for i in rep_invs)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("صافي مبيعات البضاعة (للشريك)", format_money(p_net_sales))
    m2.metric("رسوم التوصيل المحصلة", format_money(p_deliv_rev))
    m3.metric("أجور المناديب الفعلية", format_money(p_cour_wage))
    m4.metric("صافي ربحك (هامش التوصيل)", format_money(p_profit))

    rep_rows = []
    for p in app_data["products"]:
        st_info = get_product_stock_info(p["id"])
        sold_p = 0
        rev_p = 0
        for inv in rep_invs:
            for item in inv.get("items", []):
                if item.get("productId") == p["id"]:
                    sold_p += int(item["qty"])
                    rev_p += int(item["qty"]) * int(item["sellPrice"])
        rep_rows.append({
            "الصنف": p["name"],
            "الوحدة": p["unit"],
            "إجمالي الوارد": st_info["totalIn"],
            "المباع (الفترة)": sold_p,
            "المتبقي الحالي": st_info["remaining"],
            "سعر الوحدة": int(p["sellPrice"]),
            "قيمة المباع (للشريك)": rev_p,
            "قيمة المتبقي بالمخزن": max(0, st_info["remaining"]) * int(p["sellPrice"])
        })

    df_rep = pd.DataFrame(rep_rows)
    st.dataframe(df_rep, use_container_width=True, hide_index=True)

    csv_data = ("﻿" + df_rep.to_csv(index=False)).encode("utf-8")
    st.download_button(
        "📥 تصدير التقرير Excel / CSV",
        data=csv_data,
        file_name=f"تقرير_مبيعات_ومخزون_المخللات_{get_today_iso()}.csv",
        mime="text/csv"
    )

# ==============================================================================
# 8. الإعدادات والنسخ الاحتياطي
# ==============================================================================
elif st.session_state.nav_tab == "الإعدادات والنسخ الاحتياطي":
    sc1, sc2 = st.columns(2)
    with sc1:
        with st.form("settings_form"):
            st.subheader("⚙️ إعدادات المشروع ونموذج الشراكة")
            s_name = st.text_input("اسم المشروع / العلامة التجارية", value=app_data["settings"]["projectName"])
            s_phone = st.text_input("رقم هاتف المشروع", value=app_data["settings"]["projectPhone"])
            s_partner = st.text_input("اسم الشريك المورد", value=app_data["settings"]["partnerName"])
            s_addr = st.text_input("عنوان المشروع / المخزن", value=app_data["settings"]["projectAddress"])
            if st.form_submit_button("💾 حفظ الإعدادات", type="primary"):
                app_data["settings"] = {
                    "projectName": s_name.strip() or "البركة للمخللات",
                    "projectPhone": s_phone.strip(),
                    "partnerName": s_partner.strip() or "الشريك المورد",
                    "projectAddress": s_addr.strip()
                }
                save_data(app_data)
                st.success("تم حفظ الإعدادات بنجاح!")
                st.rerun()

    with sc2:
        st.subheader("🗄️ إدارة البيانات والتصفير")
        st.info("يتم حفظ كافة البيانات تلقائياً في ملف JSON محلي بجانب التطبيق، كما يمكنك تحميل أو استعادة نسخة احتياطية في أي وقت.")
        b1, b2 = st.columns(2)
        if b1.button("🗑️ تصفير كافة البيانات (البدء من الصفر)", use_container_width=True):
            app_data["products"] = []
            app_data["supplyVouchers"] = []
            app_data["couriers"] = []
            app_data["customers"] = []
            app_data["invoices"] = []
            app_data["settlements"] = []
            app_data["partnerSettlements"] = []
            save_data(app_data)
            st.warning("تم تصفير جميع البيانات بنجاح!")
            st.rerun()
        if b2.button("🔄 إعادة تحميل البيانات التجريبية", use_container_width=True):
            st.session_state.app_data = get_demo_data()
            save_data(st.session_state.app_data)
            st.success("تم استعادة البيانات التجريبية!")
            st.rerun()
