import json
import uuid
from datetime import date, datetime
import pandas as pd
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials

st.set_page_config(
    page_title="نظام إدارة مبيعات وتوزيع المخللات",
    page_icon="🥒",
    layout="wide",
)

# دعم الاتجاه من اليمين لليسار وتحسين شكل الجداول والأزرار
st.markdown(
    """
    <style>
        .stApp { direction: rtl; text-align: right; }
        div[data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; }
        table { direction: rtl; text-align: right; }
        th, td { text-align: right !important; }
    </style>
    """,
    unsafe_allow_html=True,
)

SHEETS_SCHEMA = {
    "items": ["id", "name", "unit", "cost", "price", "stock", "min_stock"],
    "couriers": ["id", "name", "phone", "active"],
    "invoices": [
        "id",
        "invoice_no",
        "customer_name",
        "customer_phone",
        "courier_id",
        "courier_name",
        "created_date",
        "delivery_date",
        "status",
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

ROLE_LABELS = {
    "admin": "الإدارة (صلاحية كاملة)",
    "partner": "الشريك (بضاعة المخزن ومستحقاته)",
    "staff": "مسؤول الفواتير والمخزن",
    "courier": "مندوب التوصيل",
}


def fmt_num(val) -> str:
    try:
        n = float(val or 0)
        if n.is_integer():
            return f"{int(n):,}"
        return f"{n:,.2f}"
    except Exception:
        return "0"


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


@st.cache_resource
def get_gspread_client():
    if "gcp_service_account" not in st.secrets:
        return None
    creds = Credentials.from_service_account_info(
        dict(st.secrets["gcp_service_account"]),
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ],
    )
    return gspread.authorize(creds)


def open_spreadsheet():
    client = get_gspread_client()
    sheet_id = st.secrets.get("sheet_id", "")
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


def load_all_data() -> dict:
    sh = open_spreadsheet()
    data = {}
    for tab, cols in SHEETS_SCHEMA.items():
        try:
            ws = sh.worksheet(tab)
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=tab, rows=500, cols=max(10, len(cols) + 2))
            ws.append_row(cols, value_input_option="USER_ENTERED")

        headers = ws.row_values(1)
        if headers != cols:
            ws.update("1:1", [cols])

        if tab == "users":
            ensure_users_seeded(ws)

        records = ws.get_all_records(expected_headers=cols)
        df = pd.DataFrame(records, columns=cols)
        data[tab] = df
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


def parse_invoice_items(items_json_str: str) -> list:
    if not items_json_str:
        return []
    try:
        parsed = json.loads(items_json_str)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def compute_invoice_metrics(inv_row: pd.Series, items_df: pd.DataFrame) -> dict:
    cost_map = {}
    if not items_df.empty:
        for _, r in items_df.iterrows():
            cost_map[str(r.get("id", ""))] = float(r.get("cost") or 0)
            cost_map[str(r.get("name", ""))] = float(r.get("cost") or 0)

    lines = parse_invoice_items(inv_row.get("items_json", "[]"))
    goods_subtotal = 0.0
    goods_cost = 0.0

    for line in lines:
        qty = float(line.get("qty") or 0)
        price = float(line.get("price") or 0)
        line_cost = float(line.get("cost") if line.get("cost") is not None else cost_map.get(str(line.get("item_id", line.get("name", ""))), 0))
        goods_subtotal += qty * price
        goods_cost += qty * line_cost

    discount = float(inv_row.get("discount") or 0)
    net_goods_for_partner = max(0.0, goods_subtotal - discount)
    cust_delivery = float(inv_row.get("customer_delivery") or 0)
    courier_fee = float(inv_row.get("courier_fee") or 0)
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


def login_screen(users_df: pd.DataFrame):
    st.markdown("## 🥒 تسجيل الدخول — نظام إدارة المخللات")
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


def import_legacy_json(legacy_obj: dict, data: dict) -> dict:
    # استيراد آمن لملف JSON من النسخة السابقة مع الحفاظ على البيانات الحالية
    items_df = data["items"].copy()
    couriers_df = data["couriers"].copy()
    invoices_df = data["invoices"].copy()
    settlements_df = data["settlements"].copy()

    existing_item_ids = set(items_df["id"].astype(str))
    for it in legacy_obj.get("items", []):
        iid = str(it.get("id") or uuid.uuid4().hex[:8])
        if iid not in existing_item_ids:
            items_df = pd.concat(
                [
                    items_df,
                    pd.DataFrame([{
                        "id": iid,
                        "name": str(it.get("name", "")),
                        "unit": str(it.get("unit", "جردل/برطمان")),
                        "cost": float(it.get("cost") or 0),
                        "price": float(it.get("price") or 0),
                        "stock": float(it.get("stock") or 0),
                        "min_stock": float(it.get("minStock") or it.get("min_stock") or 5),
                    }]),
                ],
                ignore_index=True,
            )
            existing_item_ids.add(iid)

    existing_courier_ids = set(couriers_df["id"].astype(str))
    for c in legacy_obj.get("couriers", []):
        cid = str(c.get("id") or uuid.uuid4().hex[:8])
        if cid not in existing_courier_ids:
            couriers_df = pd.concat(
                [
                    couriers_df,
                    pd.DataFrame([{
                        "id": cid,
                        "name": str(c.get("name", "")),
                        "phone": str(c.get("phone", "")),
                        "active": "yes",
                    }]),
                ],
                ignore_index=True,
            )
            existing_courier_ids.add(cid)

    existing_inv_ids = set(invoices_df["id"].astype(str))
    for inv in legacy_obj.get("invoices", []):
        inv_id = str(inv.get("id") or uuid.uuid4().hex[:8])
        if inv_id not in existing_inv_ids:
            status_val = str(inv.get("status") or "delivered")
            if status_val not in ("delivered", "under_prep"):
                status_val = "delivered"
            invoices_df = pd.concat(
                [
                    invoices_df,
                    pd.DataFrame([{
                        "id": inv_id,
                        "invoice_no": str(inv.get("invoiceNo") or inv.get("invoice_no") or inv_id[-5:]),
                        "customer_name": str(inv.get("customerName") or inv.get("customer_name") or "عميل"),
                        "customer_phone": str(inv.get("customerPhone") or inv.get("customer_phone") or ""),
                        "courier_id": str(inv.get("courierId") or inv.get("courier_id") or ""),
                        "courier_name": str(inv.get("courierName") or inv.get("courier_name") or ""),
                        "created_date": str(inv.get("createdDate") or inv.get("date") or date.today().isoformat()),
                        "delivery_date": str(inv.get("deliveryDate") or inv.get("delivery_date") or inv.get("date") or date.today().isoformat()),
                        "status": status_val,
                        "discount": float(inv.get("discount") or 0),
                        "customer_delivery": float(inv.get("customerDelivery") or inv.get("deliveryFee") or 0),
                        "courier_fee": float(inv.get("courierFee") or 0),
                        "items_json": json.dumps(inv.get("items") or [], ensure_ascii=False),
                        "notes": str(inv.get("notes") or ""),
                    }]),
                ],
                ignore_index=True,
            )
            existing_inv_ids.add(inv_id)

    existing_set_ids = set(settlements_df["id"].astype(str))
    for st_row in legacy_obj.get("settlements", []):
        sid = str(st_row.get("id") or uuid.uuid4().hex[:8])
        if sid not in existing_set_ids:
            settlements_df = pd.concat(
                [
                    settlements_df,
                    pd.DataFrame([{
                        "id": sid,
                        "type": str(st_row.get("type") or "courier"),
                        "party_id": str(st_row.get("partyId") or st_row.get("courierId") or ""),
                        "party_name": str(st_row.get("partyName") or st_row.get("courierName") or ""),
                        "amount": float(st_row.get("amount") or 0),
                        "date": str(st_row.get("date") or date.today().isoformat()),
                        "method": str(st_row.get("method") or "نقدي"),
                        "status": str(st_row.get("status") or "معتمد"),
                        "notes": str(st_row.get("notes") or ""),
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


def main():
    data = cached_load_data()

    if "auth_user" not in st.session_state:
        login_screen(data["users"])
        return

    user = st.session_state["auth_user"]
    role = user["role"]

    items_df = data["items"].copy()
    couriers_df = data["couriers"].copy()
    invoices_df = data["invoices"].copy()
    settlements_df = data["settlements"].copy()
    users_df = data["users"].copy()

    # الشريط الجانبي
    with st.sidebar:
        st.markdown(f"### 👤 {user['name']}")
        st.caption(f"الدور: {ROLE_LABELS.get(role, role)}")
        if st.button("تحديث البيانات من Google Sheets", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
        if st.button("تسجيل الخروج", use_container_width=True):
            del st.session_state["auth_user"]
            st.rerun()

    # تحديد التبويبات المسموحة لكل دور
    if role == "admin":
        tabs_list = [
            "لوحة القيادة",
            "نقطة البيع والفواتير",
            "المخزون والنواقص",
            "تصفية المناديب والشريك",
            "المستخدمون والاستيراد",
        ]
    elif role == "partner":
        tabs_list = [
            "حساب البضاعة والشريك",
            "المخزون والنواقص",
        ]
    elif role == "staff":
        tabs_list = [
            "نقطة البيع والفواتير",
            "المخزون والنواقص",
        ]
    else:  # courier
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

            delivered_inv = invoices_df[invoices_df["status"] == "delivered"] if not invoices_df.empty else pd.DataFrame()
            prep_inv = invoices_df[invoices_df["status"] == "under_prep"] if not invoices_df.empty else pd.DataFrame()

            partner_goods_total = 0.0
            delivery_profit_total = 0.0
            courier_collect_total = 0.0

            for _, r in delivered_inv.iterrows():
                m = compute_invoice_metrics(r, items_df)
                partner_goods_total += m["net_goods_for_partner"]
                delivery_profit_total += m["delivery_profit"]
                courier_collect_total += m["courier_collect"]

            partner_paid = (
                settlements_df[settlements_df["type"] == "partner"]["amount"].astype(float).sum()
                if not settlements_df.empty
                else 0.0
            )
            partner_balance = partner_goods_total - partner_paid

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("مستحقات الشريك (صافي البضاعة)", f"{fmt_num(partner_goods_total)} ج.م")
            c2.metric("المدفوع للشريك / المتبقي له", f"{fmt_num(partner_paid)} / {fmt_num(partner_balance)} ج.م")
            c3.metric("ربحك الصافي من التوصيل", f"{fmt_num(delivery_profit_total)} ج.م")
            c4.metric("أوردرات تحت التحضير", f"{len(prep_inv)}")

            st.divider()
            st.markdown("#### ⚠️ تنبيه النواقص والأصناف المنتهية")
            if not items_df.empty:
                low_df = items_df[items_df["stock"].astype(float) <= items_df["min_stock"].astype(float)]
                if low_df.empty:
                    st.success("جميع الأصناف متوفرة فوق الحد الأدنى.")
                else:
                    st.dataframe(
                        low_df[["name", "unit", "stock", "min_stock", "cost", "price"]],
                        use_container_width=True,
                        hide_index=True,
                    )

    # ---------------------------------------------------------
    # 2. حساب البضاعة والشريك (Partner)
    # ---------------------------------------------------------
    if "حساب البضاعة والشريك" in tabs_list:
        idx = tabs_list.index("حساب البضاعة والشريك")
        with selected_tab[idx]:
            st.subheader("🤝 كشف بضاعة ومستحقات الشريك")
            delivered_inv = invoices_df[invoices_df["status"] == "delivered"] if not invoices_df.empty else pd.DataFrame()
            partner_goods_total = sum(
                compute_invoice_metrics(r, items_df)["net_goods_for_partner"]
                for _, r in delivered_inv.iterrows()
            )
            partner_paid = (
                settlements_df[settlements_df["type"] == "partner"]["amount"].astype(float).sum()
                if not settlements_df.empty
                else 0.0
            )
            partner_rem = partner_goods_total - partner_paid

            k1, k2, k3 = st.columns(3)
            k1.metric("إجمالي صافي مبيعات البضاعة", f"{fmt_num(partner_goods_total)} ج.م")
            k2.metric("إجمالي المبالغ المستلمة/المحولة", f"{fmt_num(partner_paid)} ج.م")
            k3.metric("الرصيد المتبقي للشريك", f"{fmt_num(partner_rem)} ج.م")

            st.markdown("#### سجل توريدات / دفعات الشريك")
            p_set = settlements_df[settlements_df["type"] == "partner"] if not settlements_df.empty else pd.DataFrame()
            st.dataframe(p_set, use_container_width=True, hide_index=True)

    # ---------------------------------------------------------
    # 3. نقطة البيع والفواتير (Admin / Staff)
    # ---------------------------------------------------------
    if "نقطة البيع والفواتير" in tabs_list:
        idx = tabs_list.index("نقطة البيع والفواتير")
        with selected_tab[idx]:
            st.subheader("🧾 إنشاء فاتورة جديدة وإدارة الفواتير")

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

                    col4, col5, col6 = st.columns(3)
                    created_dt = col4.date_input("تاريخ الفاتورة", value=date.today())
                    delivery_dt = col5.date_input("تاريخ التسليم للعميل", value=date.today())
                    order_status = col6.selectbox(
                        "حالة الأوردر",
                        options=["under_prep", "delivered"],
                        format_func=lambda x: "تحت التحضير (لم يستلمه المندوب بعد)" if x == "under_prep" else "تم التسليم للمندوب (مستحق التحصيل)",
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
                            value=float(it["price"] or 0),
                            step=1.0,
                            key=f"price_{it['id']}",
                        )
                        if qty > 0:
                            item_rows.append({
                                "item_id": str(it["id"]),
                                "name": str(it["name"]),
                                "qty": float(qty),
                                "price": float(price),
                                "cost": float(it["cost"] or 0),
                            })

                    col7, col8, col9 = st.columns(3)
                    discount = col7.number_input("خصم للعميل (ج.م)", min_value=0.0, step=1.0)
                    cust_delivery = col8.number_input("توصيل للعميل في الفاتورة (ج.م)", min_value=0.0, step=1.0)
                    courier_fee = col9.number_input("أجرة المندوب الفعلية (ج.م)", min_value=0.0, step=1.0)
                    notes = st.text_input("ملاحظات الفاتورة")

                    save_inv_btn = st.form_submit_button("💾 حفظ الفاتورة", use_container_width=True)

                if save_inv_btn:
                    if not customer_name.strip():
                        st.error("يرجى إدخال اسم العميل.")
                    elif not item_rows:
                        st.error("يرجى إدخال كمية أكبر من صفر لصنف واحد على الأقل.")
                    else:
                        # التحقق من توفر المخزون
                        stock_ok = True
                        updated_items = items_df.copy()
                        for line in item_rows:
                            mask = updated_items["id"].astype(str) == line["item_id"]
                            avail = float(updated_items.loc[mask, "stock"].iloc[0])
                            if line["qty"] > avail:
                                st.error(f"الكمية المطلوبة للصنف ({line['name']}) أكبر من المتاح في المخزن ({fmt_num(avail)}).")
                                stock_ok = False
                                break
                            updated_items.loc[mask, "stock"] = avail - line["qty"]

                        if stock_ok:
                            new_id = f"INV-{uuid.uuid4().hex[:8].upper()}"
                            inv_no = str(len(invoices_df) + 1001)
                            new_inv = pd.DataFrame([{
                                "id": new_id,
                                "invoice_no": inv_no,
                                "customer_name": customer_name.strip(),
                                "customer_phone": customer_phone.strip(),
                                "courier_id": selected_courier_id,
                                "courier_name": courier_options.get(selected_courier_id, ""),
                                "created_date": created_dt.isoformat(),
                                "delivery_date": delivery_dt.isoformat(),
                                "status": order_status,
                                "discount": float(discount),
                                "customer_delivery": float(cust_delivery),
                                "courier_fee": float(courier_fee),
                                "items_json": json.dumps(item_rows, ensure_ascii=False),
                                "notes": notes.strip(),
                            }])
                            invoices_df = pd.concat([invoices_df, new_inv], ignore_index=True)
                            save_table("items", updated_items)
                            save_table("invoices", invoices_df)
                            st.success(f"تم حفظ الفاتورة رقم #{inv_no} بنجاح.")
                            st.rerun()

            st.divider()
            st.markdown("#### سجل الفواتير وتسليم الأوردرات للمناديب")
            if not invoices_df.empty:
                for idx_row, inv in invoices_df.iloc[::-1].iterrows():
                    m = compute_invoice_metrics(inv, items_df)
                    status_badge = "⏳ تحت التحضير" if inv["status"] == "under_prep" else "✅ تم التسليم للمندوب"
                    with st.expander(
                        f"فاتورة #{inv['invoice_no']} | {inv['customer_name']} | المندوب: {inv['courier_name'] or '-'} | تسليم: {fmt_date(inv['delivery_date'])} | {status_badge} | إجمالي العميل: {fmt_num(m['customer_total'])} ج.م"
                    ):
                        lines = parse_invoice_items(inv.get("items_json", "[]"))
                        if lines:
                            st.table(pd.DataFrame(lines)[["name", "qty", "price"]])
                        st.write(
                            f"إجمالي البضاعة: **{fmt_num(m['goods_subtotal'])}** | "
                            f"الخصم: **{fmt_num(m['discount'])}** | "
                            f"توصيل للعميل: **{fmt_num(m['cust_delivery'])}** | "
                            f"صافي المطلوب من العميل: **{fmt_num(m['customer_total'])} ج.م**"
                        )
                        if inv["status"] == "under_prep":
                            if st.button("🚚 تسليم للمندوب الآن", key=f"deliver_{inv['id']}"):
                                invoices_df.loc[idx_row, "status"] = "delivered"
                                save_table("invoices", invoices_df)
                                st.success("تم تحويل حالة الأوردر إلى: تم التسليم للمندوب.")
                                st.rerun()
                        if role == "admin":
                            if st.button("🗑️ حذف الفاتورة وإعادة المخزون", key=f"del_inv_{inv['id']}"):
                                restored_items = items_df.copy()
                                for line in lines:
                                    mask = restored_items["id"].astype(str) == str(line.get("item_id", ""))
                                    if mask.any():
                                        cur_s = float(restored_items.loc[mask, "stock"].iloc[0])
                                        restored_items.loc[mask, "stock"] = cur_s + float(line.get("qty") or 0)
                                invoices_df = invoices_df.drop(index=idx_row)
                                save_table("items", restored_items)
                                save_table("invoices", invoices_df)
                                st.success("تم حذف الفاتورة وإعادة الكميات للمخزون.")
                                st.rerun()

    # ---------------------------------------------------------
    # 4. المخزون والنواقص (Admin / Partner / Staff)
    # ---------------------------------------------------------
    if "المخزون والنواقص" in tabs_list:
        idx = tabs_list.index("المخزون والنواقص")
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
                        cur_stock = float(items_df.loc[existing_mask, "stock"].iloc[0])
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
                        items_df = pd.concat([items_df, new_it], ignore_index=True)
                    save_table("items", items_df)
                    st.success("تم تحديث المخزون بنجاح.")
                    st.rerun()

            only_low = st.checkbox("عرض النواقص والأصناف المنتهية فقط")
            view_df = items_df.copy()
            if only_low and not view_df.empty:
                view_df = view_df[view_df["stock"].astype(float) <= view_df["min_stock"].astype(float)]
            st.dataframe(view_df, use_container_width=True, hide_index=True)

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

            delivered_inv = invoices_df[invoices_df["status"] == "delivered"] if not invoices_df.empty else pd.DataFrame()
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
                        "تحصيل العميل": fmt_num(m["courier_collect"]),
                        "أجرة المندوب": fmt_num(m["courier_fee"]),
                        "صافي توريد المندوب": fmt_num(m["courier_net_to_remit"]),
                    })
                st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

                m1, m2, m3 = st.columns(3)
                m1.metric("إجمالي التحصيل من العملاء", f"{fmt_num(total_collect_day)} ج.م")
                m2.metric("إجمالي أجرة المناديب", f"{fmt_num(total_fee_day)} ج.م")
                m3.metric("صافي المطلوب توريده للإدارة اليوم", f"{fmt_num(total_net_remit_day)} ج.م")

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
                party_options["PARTNER"] = "الشريك"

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
                settlements_df = pd.concat([settlements_df, new_s], ignore_index=True)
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
            my_inv = invoices_df[invoices_df["courier_id"].astype(str) == cid] if cid and not invoices_df.empty else pd.DataFrame()
            my_deliv = my_inv[my_inv["status"] == "delivered"] if not my_inv.empty else pd.DataFrame()

            total_collect = sum(compute_invoice_metrics(r, items_df)["courier_collect"] for _, r in my_deliv.iterrows())
            total_fee = sum(compute_invoice_metrics(r, items_df)["courier_fee"] for _, r in my_deliv.iterrows())
            total_net = sum(compute_invoice_metrics(r, items_df)["courier_net_to_remit"] for _, r in my_deliv.iterrows())
            my_paid = (
                settlements_df[
                    (settlements_df["type"] == "courier") & (settlements_df["party_id"].astype(str) == cid)
                ]["amount"]
                .astype(float)
                .sum()
                if not settlements_df.empty
                else 0.0
            )

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("تحصيل أوردراتي المُسلمة", f"{fmt_num(total_collect)} ج.م")
            c2.metric("أجرتي المستحقة", f"{fmt_num(total_fee)} ج.م")
            c3.metric("صافي التوريد المستحق", f"{fmt_num(total_net)} ج.م")
            c4.metric("المورد فعلياً / المتبقي", f"{fmt_num(my_paid)} / {fmt_num(total_net - my_paid)} ج.م")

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
                users_df = pd.concat([users_df, new_user_row], ignore_index=True)
                save_table("users", users_df)
                st.success("تم إضافة المستخدم بنجاح.")
                st.rerun()

            st.dataframe(users_df[["username", "name", "role", "courier_id"]], use_container_width=True, hide_index=True)

            st.divider()
            st.markdown("#### 📥 استيراد نسخة احتياطية JSON من النسخة السابقة")
            uploaded_json = st.file_uploader("اختر ملف JSON المصدر من النظام السابق", type=["json"])
            if uploaded_json is not None and st.button("بدء استيراد البيانات إلى Google Sheets", use_container_width=True):
                try:
                    legacy_obj = json.loads(uploaded_json.getvalue().decode("utf-8"))
                    import_legacy_json(legacy_obj, data)
                    st.success("تم استيراد بياناتك السابقة بنجاح إلى Google Sheets دون حذف بياناتك الحالية.")
                    st.rerun()
                except Exception as e:
                    st.error(f"حدث خطأ أثناء قراءة الملف: {e}")


if __name__ == "__main__":
    main()