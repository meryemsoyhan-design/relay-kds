"""Relay KDS — Kriz Anında Otonom Tedarik ve Alternatif Rota Karar Destek Sistemi (Senaryo 1).

Çalıştırma:  streamlit run app.py
"""
from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

import decision_engine as E

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "scenario.json"
POLICY_PATH = BASE_DIR / "relay_policy.json"

st.set_page_config(
    page_title="Relay KDS · Tedarik Kriz Karar Destek",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Görünüm
# ---------------------------------------------------------------------------
st.markdown("""
<style>
  .stApp { background: #f3f6f9; }
  [data-testid="stSidebar"] { background: #0b1f33; }
  [data-testid="stSidebar"] * { color: #eef3f8 !important; }
  [data-testid="stSidebar"] input, [data-testid="stSidebar"] [data-baseweb="select"] * { color: #0b1f33 !important; }
  .block-container { padding-top: 1.2rem; }
  .relay-brand { display:flex; align-items:center; gap:14px; margin-bottom:.2rem; }
  .relay-logo { width:44px; height:44px; border-radius:12px; background:linear-gradient(135deg,#0e7c86,#18b6a6);
                color:white; font-weight:900; font-size:1.35rem; display:flex; align-items:center; justify-content:center; }
  .relay-name { color:#0b1f33; font-size:1.7rem; font-weight:800; line-height:1.1; }
  .relay-name span { color:#0e7c86; }
  .relay-sub { color:#5b6b7c; font-size:.9rem; }
  .relay-event { background:#fff7e6; border:1px solid #f3d08a; color:#6b4b00; border-radius:10px; padding:8px 12px;
                 font-size:.86rem; margin:.4rem 0 .8rem 0; }
  div[data-testid="stMetric"] { background:white; border:1px solid #dbe4ee; padding:10px 14px; border-radius:12px; }
  div[data-testid="stMetricLabel"] { color:#5b6b7c; }
  div[data-testid="stMetricValue"] { color:#0b1f33; }
  .lvl { border-radius:12px; padding:14px 16px; font-weight:800; font-size:1.15rem; color:white; margin-bottom:.4rem; }
  .lvl small { display:block; font-weight:500; font-size:.8rem; opacity:.92; margin-top:2px; }
  .lvl0 { background:#1f9d55; } .lvl1 { background:#d98a00; } .lvl2 { background:#c0392b; }
  .chip { display:inline-block; padding:2px 8px; border-radius:999px; font-size:.75rem; font-weight:700; margin-right:4px; }
  .chip-air { background:#e3f2fd; color:#0d47a1; } .chip-road { background:#e8f5e9; color:#1b5e20; }
  .chip-sea { background:#ede7f6; color:#4527a0; } .chip-multimodal { background:#fff3e0; color:#e65100; }
  .note { color:#5b6b7c; font-size:.8rem; }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Veri ve durum yönetimi
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def _load_base() -> tuple[dict, dict]:
    return E.load_scenario(DATA_PATH), E.load_policy(POLICY_PATH)


BASE, BASE_POLICY = _load_base()
COMP_IDS = [c["id"] for c in BASE["components"]]
SUP_IDS = [s["id"] for s in BASE["suppliers"]]
COMP_NAME = {c["id"]: c["name"] for c in BASE["components"]}
SUP_NAME = {s["id"]: s["name"] for s in BASE["suppliers"]}


def default_state() -> dict:
    d: dict = {}
    for c in BASE["components"]:
        d[f"c_stock_{c['id']}"] = int(c["current_stock"])
        d[f"c_cons_{c['id']}"] = float(c["daily_consumption"])
        d[f"c_cov_{c['id']}"] = int(c["target_coverage_days"])
    for s in BASE["suppliers"]:
        d[f"s_status_{s['id']}"] = s["status"]
        d[f"s_lead_{s['id']}"] = int(s["lead_time_days"])
        d[f"s_risk_{s['id']}"] = float(s["route_disruption_risk"])
        d[f"s_fixed_{s['id']}"] = int(s["fixed_shipping_cost_usd"])
        for cid, cap in s.get("capabilities", {}).items():
            d[f"k_cap_{s['id']}_{cid}"] = int(cap["max_capacity"])
            d[f"k_unit_{s['id']}_{cid}"] = int(cap["unit_cost"])
    g = BASE["governance_rules"]
    d["g_auto"] = int(g["auto_approve_budget_limit"])
    d["g_mgr"] = int(g["manager_approve_budget_limit"])
    d["g_budget"] = int(g["total_emergency_budget_usd"])
    d["g_risk"] = float(g["max_acceptable_risk_for_auto"])
    d["g_prem"] = float(g["max_budget_overrun_percent_for_auto"])
    d["g_crit_risk"] = float(BASE_POLICY["approval"]["crisis_risk_threshold"])
    d["x_delay"] = int(BASE["disruption_event"]["expected_delay_days"])
    d["x_credit"] = bool(BASE_POLICY["modeling"]["credit_delayed_in_transit"])
    d["sel"] = "CMP-105"
    return d


DEFAULTS = default_state()

# Widget durumunu kalıcı kıl: görünmeyen (ör. seçili olmayan bileşenin) girdileri kaybolmasın.
for _k, _v in DEFAULTS.items():
    st.session_state[_k] = st.session_state[_k] if _k in st.session_state else _v
st.session_state.setdefault("active_tests", [])
st.session_state.setdefault("audit", [])


def build_scenario() -> tuple[dict, dict]:
    """Ham veri + oturumdaki What-If değerleri → çalışma senaryosu (dosya değişmez)."""
    ss = st.session_state
    data = copy.deepcopy(BASE)
    for c in data["components"]:
        c["current_stock"] = int(ss[f"c_stock_{c['id']}"])
        c["daily_consumption"] = float(ss[f"c_cons_{c['id']}"])
        c["target_coverage_days"] = int(ss[f"c_cov_{c['id']}"])
    for s in data["suppliers"]:
        s["status"] = ss[f"s_status_{s['id']}"]
        s["lead_time_days"] = int(ss[f"s_lead_{s['id']}"])
        s["route_disruption_risk"] = float(ss[f"s_risk_{s['id']}"])
        s["fixed_shipping_cost_usd"] = int(ss[f"s_fixed_{s['id']}"])
        for cid, cap in s.get("capabilities", {}).items():
            cap["max_capacity"] = int(ss[f"k_cap_{s['id']}_{cid}"])
            cap["unit_cost"] = int(ss[f"k_unit_{s['id']}_{cid}"])
    g = data["governance_rules"]
    g["auto_approve_budget_limit"] = int(ss["g_auto"])
    g["manager_approve_budget_limit"] = int(ss["g_mgr"])
    g["total_emergency_budget_usd"] = int(ss["g_budget"])
    g["max_acceptable_risk_for_auto"] = float(ss["g_risk"])
    g["max_budget_overrun_percent_for_auto"] = float(ss["g_prem"])
    E.apply_disruption_delay(data, int(ss["x_delay"]))
    policy = copy.deepcopy(BASE_POLICY)
    policy["approval"]["crisis_risk_threshold"] = float(ss["g_crit_risk"])
    policy["modeling"]["credit_delayed_in_transit"] = bool(ss["x_credit"])
    return data, policy


@st.cache_data(show_spinner="Relay KDS hesaplıyor…", max_entries=64)
def compute(payload: str) -> tuple[dict, dict]:
    data, policy = json.loads(payload)
    analyses = E.analyze_all(data, policy, with_candidates=True)
    portfolio = E.optimize_portfolio(data, policy, analyses=analyses)
    return analyses, portfolio


def run(data: dict, policy: dict) -> tuple[dict, dict]:
    return compute(json.dumps([data, policy], sort_keys=True, ensure_ascii=False))


def log(action: str, comp_id: str, plan: dict | None, plan_label: str, role: str, reason: str = "") -> None:
    st.session_state.audit.append({
        "Zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Bileşen": comp_id,
        "Plan": plan_label,
        "Tahsis": alloc_text(plan) if plan else "—",
        "Tutar ($)": f"{plan['total_cost']:,.0f}" if plan else "—",
        "Gereken seviye": E.LEVEL_SHORT[plan["approval"]["level"]] if plan else "—",
        "Aksiyon": action,
        "Rol / Onaylayan": role,
        "Gerekçe": reason,
    })


# ---------------------------------------------------------------------------
# Biçimlendirme yardımcıları
# ---------------------------------------------------------------------------
def money(x: float | None) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    return f"-${abs(x):,.0f}" if x < -0.5 else f"${abs(x):,.0f}"


def alloc_text(plan: dict) -> str:
    if not plan["allocations"]:
        return "Sipariş yok"
    return " + ".join(f"{l['supplier_id']}×{l['quantity']}" for l in plan["allocations"])


def level_badge(appr: dict, extra: str = "") -> str:
    lvl = appr["level"]
    sub = {0: "Sistem siparişi açar ve denetim izine yazar",
           1: f"Tedarik / Operasyon Yöneticisi · SLA {appr['sla_minutes']} dk",
           2: f"Kriz Masası · çift onay · SLA {appr['sla_minutes']} dk"}[lvl]
    return f'<div class="lvl lvl{lvl}">{appr["level_name"]}<small>{sub}{extra}</small></div>'


STATUS_ICON = {"KRİTİK": "🔴 KRİTİK", "UYARI": "🟠 UYARI", "NORMAL": "🟢 NORMAL"}
LEVEL_ICON = {0: "🟢 Otonom", 1: "🟠 Yönetici", 2: "🔴 Kriz Masası"}


def plan_groups(plans: dict) -> list[tuple[list[str], dict]]:
    """Aynı tahsise sahip planları birleştirir (ör. 'En hızlı = Önerilen')."""
    groups: dict[tuple, list[str]] = {}
    for key in E.PLAN_KEYS:
        sig = tuple((l["supplier_id"], l["quantity"]) for l in plans[key]["allocations"])
        groups.setdefault(sig, []).append(key)
    return [(keys, plans[keys[0]]) for keys in groups.values()]


# ---------------------------------------------------------------------------
# Kenar çubuğu: stres testleri ve canlı girdiler
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## ◆ Relay KDS")
    st.caption("Senaryo 1 · Arka Hat · Kriz anı tedarik")

    def reset_inputs() -> None:
        for k, v in DEFAULTS.items():
            if k != "sel":
                st.session_state[k] = v
        st.session_state.active_tests = []

    if st.button("↺ Başlangıç verisine dön"):
        reset_inputs()
        st.rerun()

    st.markdown("### Jüri stres testleri")
    st.caption("Her test başlangıç verisinden başlar; jüri sorusu mevcut duruma uygulanır.")
    if st.button("TEST 1A · Tüketimi tam %40 artır"):
        reset_inputs()
        for cid in ("CMP-101", "CMP-105"):
            base_cons = float(E.get_component(BASE, cid)["daily_consumption"])
            st.session_state[f"c_cons_{cid}"] = round(base_cons * 1.4, 4)
        st.session_state.sel = "CMP-101"
        st.session_state.active_tests.append("TEST 1A · CMP-101 9→12,6 · CMP-105 7→9,8 adet/gün")
        st.rerun()
    if st.button("TEST 1B · Kapasite / rota şoku"):
        reset_inputs()
        st.session_state["k_cap_SUP-02_CMP-101"] = 20
        st.session_state["s_lead_SUP-03"] = 7
        st.session_state.sel = "CMP-101"
        st.session_state.active_tests.append("TEST 1B · SUP-02 CMP-101 kapasitesi 45→20 · SUP-03 teslim 4→7 gün")
        st.rerun()
    if st.button("TEST 1C · Otonom bütçe limitini 30.000 $ yap"):
        reset_inputs()
        st.session_state.g_auto = 30000
        st.session_state.sel = "CMP-103"
        st.session_state.active_tests.append("TEST 1C · Otonom limit → $30,000")
        st.rerun()
    if st.button("Jüri sorusu · Limit −%20 ve birincil tedarikçi +3 gün"):
        data_now, pol_now = build_scenario()
        an_now = E.analyze_component(data_now, E.get_component(data_now, st.session_state.sel), pol_now)
        lines = an_now["recommended"]["allocations"]
        new_lim = int(round(st.session_state.g_auto * 0.8))
        st.session_state.g_auto = new_lim
        msg = f"Jüri sorusu · Otonom limit −%20 → ${new_lim:,}"
        if lines:
            primary = max(lines, key=lambda l: (l["quantity"], -l["arrival_day"]))["supplier_id"]
            st.session_state[f"s_lead_{primary}"] = int(st.session_state[f"s_lead_{primary}"]) + 3
            msg += f" · {primary} (önerinin birincil tedarikçisi) teslim +3 gün"
        st.session_state.active_tests.append(msg)
        st.rerun()

    st.markdown("---")
    st.markdown("### Canlı simülasyon")
    st.selectbox("İncelenecek bileşen", options=COMP_IDS,
                 format_func=lambda x: f"{x} · {COMP_NAME[x]}", key="sel")
    sel = st.session_state.sel
    st.number_input("Mevcut stok (adet)", min_value=0, max_value=100000, step=1, key=f"c_stock_{sel}")
    st.number_input("Günlük tüketim (adet/gün)", min_value=0.1, max_value=1000.0, step=0.1, format="%.2f",
                    key=f"c_cons_{sel}")
    st.slider("Hedef kapsama (gün)", min_value=1, max_value=60, key=f"c_cov_{sel}")

    st.markdown("### Kesinti olayı")
    st.slider("Liman kesinti süresi (gün)", min_value=0, max_value=30, key="x_delay",
              help="Gecikmiş sevkiyatların revize ETA'sı = orijinal ETA + kesinti süresi.")
    st.toggle("Gecikmiş sevkiyatı ihtiyaçtan düş", key="x_credit",
              help="Kapalıyken (muhafazakâr) kesintili tedarikçinin yoldaki sevkiyatı hesaba katılmaz. "
                   "Açıkken ETA hedef ufkun içindeyse ihtiyaçtan düşülür ve teslim edilememe riski "
                   "(o tedarikçinin rota riski) beklenen kesinti hesabına eklenir.")

    with st.expander("Yönetişim eşikleri (YBS yetki matrisi)", expanded=False):
        st.number_input("Otonom onay limiti ($)", min_value=0, max_value=1_000_000, step=5000, key="g_auto")
        st.number_input("Yönetici onay limiti ($)", min_value=0, max_value=2_000_000, step=5000, key="g_mgr")
        st.number_input("Toplam acil durum bütçesi ($)", min_value=0, max_value=5_000_000, step=10000, key="g_budget")
        st.number_input("Otonom risk sınırı", min_value=0.0, max_value=1.0, step=0.01, format="%.2f", key="g_risk")
        st.number_input("Kriz risk eşiği", min_value=0.0, max_value=1.0, step=0.01, format="%.2f", key="g_crit_risk")
        st.number_input("Otonom maliyet primi sınırı (%)", min_value=0.0, max_value=200.0, step=1.0,
                        format="%.1f", key="g_prem")

    if st.session_state.active_tests:
        st.markdown("### Aktif stres testleri")
        for t in st.session_state.active_tests:
            st.caption("• " + t)

# ---------------------------------------------------------------------------
# Hesaplama
# ---------------------------------------------------------------------------
DATA, POLICY = build_scenario()
rules = DATA["governance_rules"]
if rules["auto_approve_budget_limit"] >= rules["manager_approve_budget_limit"]:
    st.warning("Otonom onay limiti, yönetici limitinden küçük olmalıdır; yetki matrisi şu an çakışıyor.")

A, PF = run(DATA, POLICY)
A0, PF0 = run(*_load_base())
sel = st.session_state.sel
an = A[sel]
an0 = A0[sel]
comp = an["component"]
metrics = an["metrics"]
plans = an["plans"]
rec = plans["recommended"]

# ---------------------------------------------------------------------------
# Başlık ve özet göstergeler
# ---------------------------------------------------------------------------
st.markdown("""
<div class="relay-brand"><div class="relay-logo">R</div>
<div><div class="relay-name">Relay <span>KDS</span></div>
<div class="relay-sub">Kriz Anında Otonom Tedarik ve Alternatif Rota Karar Destek Sistemi</div></div></div>
""", unsafe_allow_html=True)
ev = DATA["disruption_event"]
st.markdown(
    f'<div class="relay-event">⚠ <b>{ev["event_id"]}</b> · {ev["description"]} · Simülasyon tarihi '
    f'<b>{DATA["simulation_date"]}</b> · Etkilenen: {", ".join(ev["affected_supplier_ids"])} '
    f'({", ".join(ev["affected_route_modes"])}) · Simüle edilen kesinti: <b>{ev["expected_delay_days"]} gün</b></div>',
    unsafe_allow_html=True)


def count(an_map, fn):
    return sum(1 for c in DATA["components"] if fn(an_map[c["id"]]))


crit_now = count(A, lambda a: a["metrics"]["status"] == "KRİTİK")
crit_base = count(A0, lambda a: a["metrics"]["status"] == "KRİTİK")
rec_total = sum(A[c]["recommended"]["total_cost"] for c in COMP_IDS)
rec_total0 = sum(A0[c]["recommended"]["total_cost"] for c in COMP_IDS)
so_now = count(A, lambda a: a["recommended"]["stockout_days"] > 1e-6)
noact = sum(A[c]["metrics"]["no_order_penalty"] for c in COMP_IDS)
lv = [A[c]["recommended"]["approval"]["level"] for c in COMP_IDS if A[c]["recommended"]["quantity"] > 0]

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Kritik bileşen", f"{crit_now} / {len(COMP_IDS)}",
          delta=(f"{crit_now - crit_base:+d} başlangıca göre" if crit_now != crit_base else None), delta_color="inverse")
m2.metric("Aksiyonsuz kesinti kaybı", money(noact), help="Hiç sipariş verilmezse hedef ufukta oluşacak hat duruşu cezası toplamı.")
m3.metric("Öneri sonrası kesintili bileşen", f"{so_now} / {len(COMP_IDS)}")
m4.metric("Önerilen siparişler toplamı", money(rec_total),
          delta=(f"{money(rec_total - rec_total0)} başlangıca göre" if abs(rec_total - rec_total0) > 0.5 else None),
          delta_color="inverse")
m5.metric("Onay dağılımı (0 / 1 / 2)", f"{lv.count(0)} / {lv.count(1)} / {lv.count(2)}",
          help="Seviye 0 Otonom · Seviye 1 Yönetici · Seviye 2 Kriz Masası")

if rec_total > rules["total_emergency_budget_usd"]:
    st.error(f"Tüm önerilen siparişler ({money(rec_total)}) acil durum bütçesini "
             f"({money(rules['total_emergency_budget_usd'])}) {money(rec_total - rules['total_emergency_budget_usd'])} aşıyor. "
             f"Bütçe içi en iyi dağıtım için **Portföy & Bütçe** sekmesine bakın.")

tabs = st.tabs(["📊 Durum paneli", "🔎 Bileşen kararı", "🚚 Tedarikçi & rota", "💼 Portföy & bütçe",
                "🛡️ Yönetişim & KPI", "🧾 Denetim izi", "🧪 Veri & model"])

# ---------------------------------------------------------------------------
# 1) Durum paneli
# ---------------------------------------------------------------------------
with tabs[0]:
    st.markdown("#### Bileşenlerin genel durumu ve önerilen kararlar")
    rows = []
    for c in DATA["components"]:
        a = A[c["id"]]
        m, r = a["metrics"], a["recommended"]
        r0 = A0[c["id"]]["recommended"]
        rows.append({
            "ID": c["id"], "Bileşen": c["name"], "Kritiklik": c["criticality_level"],
            "Stok": c["current_stock"], "Tüketim/gün": c["daily_consumption"],
            "Stok ömrü (gün)": round(m["days_of_supply"], 2),
            "Tükenme tarihi": m["stockout_date"],
            "Durum": STATUS_ICON[m["status"]],
            "Hedef ihtiyaç": m["target_replenishment_qty"],
            "Önerilen tahsis": alloc_text(r),
            "Maliyet": money(r["total_cost"]),
            "Δ maliyet": (money(r["total_cost"] - r0["total_cost"]) if abs(r["total_cost"] - r0["total_cost"]) > 0.5 else "—"),
            "Kesinti (gün)": round(r["stockout_days"], 2),
            "Beklenen kesinti (gün)": round(r["expected_stockout_days"], 2),
            "Onay": LEVEL_ICON[r["approval"]["level"]] if r["quantity"] > 0 else "⚪ Sipariş yok",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("Stok ömrü = Mevcut stok / Günlük tüketim. Kesinti = hedef ufukta stoğun sıfırın altında kaldığı süre "
               "(sürekli zaman, kesin hesap). Beklenen kesinti = rota risklerine göre tüm teslim edilememe "
               "senaryolarının olasılık-ağırlıklı ortalaması. Δ maliyet = başlangıç verisine göre fark.")

    st.markdown("#### Darboğaz zaman çizelgesi (aksiyon alınmazsa)")
    tl = []
    for c in DATA["components"]:
        m = A[c["id"]]["metrics"]
        tl.append({"Bileşen": c["id"], "Güvenlik stoğuna (gün)": round(m["days_to_safety_stock"], 2),
                   "Tükenmeye (gün)": round(m["days_of_supply"], 2),
                   "En hızlı aktif varış (gün)": m["fastest_arrival"] if m["fastest_arrival"] is not None else np.nan})
    st.bar_chart(pd.DataFrame(tl).set_index("Bileşen"), stack=False, height=260)
    st.caption("Tükenme günü, en hızlı aktif tedarikçinin varış gününden küçükse o bileşende kesinti kaçınılmazdır.")

# ---------------------------------------------------------------------------
# 2) Bileşen kararı
# ---------------------------------------------------------------------------
with tabs[1]:
    st.subheader(f"{comp['id']} · {comp['name']}")
    st.caption(f"{comp['category']} · Kritiklik: **{comp['criticality_level']}** · "
               f"Günlük kesinti cezası: **{money(metrics['daily_penalty'])}** · Hedef ufuk: **{int(metrics['horizon_days'])} gün**")

    c1, c2, c3, c4, c5 = st.columns(5)
    d_dos = metrics["days_of_supply"] - an0["metrics"]["days_of_supply"]
    c1.metric("Stok ömrü", f"{metrics['days_of_supply']:.2f} gün",
              delta=(f"{d_dos:+.2f} gün" if abs(d_dos) > 1e-9 else None))
    c2.metric("Tükenme tarihi", metrics["stockout_date"])
    c3.metric("Güvenlik stoğuna kalan", f"{metrics['days_to_safety_stock']:.2f} gün")
    d_need = metrics["target_replenishment_qty"] - an0["metrics"]["target_replenishment_qty"]
    c4.metric(f"{int(metrics['horizon_days'])} günlük hedef için ek ihtiyaç", f"{metrics['target_replenishment_qty']} adet",
              delta=(f"{d_need:+d} adet" if d_need else None), delta_color="off")
    c5.metric("Aksiyonsuz kesinti kaybı", money(metrics["no_order_penalty"]),
              help=f"{metrics['no_order_stockout_days']:.2f} gün × {money(metrics['daily_penalty'])}")

    if metrics["unavoidable_stockout_days"] > 1e-6:
        if metrics["fastest_arrival"] is None:
            st.error(f"Bu bileşen için ACTIVE durumda tedarikçi yok: ufukta **{metrics['unavoidable_stockout_days']:.2f} gün** "
                     f"kesinti kaçınılmaz. Kesintili bir tedarikçiyi yeniden aktive etmek veya yeni kaynak eklemek gerekir.")
        else:
            st.error(f"Mevcut aktif tedarikçilerle **{metrics['unavoidable_stockout_days']:.2f} gün** kesinti kaçınılmaz "
                     f"(stok {metrics['days_of_supply']:.2f}. günde biter, en erken varış {metrics['fastest_arrival']:g}. gün).")
    for cr in metrics["credited_in_transit"]:
        st.info(f"Yoldaki {cr['supplier_id']} sevkiyatı ({cr['quantity']:.0f} adet, ETA {cr['eta']:g}. gün) ihtiyaçtan düşüldü; "
                f"teslim edilememe olasılığı %{cr['p_fail'] * 100:.0f} beklenen kesinti hesabında.")
    transit = comp.get("in_transit_delayed")
    if transit and not metrics["credited_in_transit"]:
        st.caption(f"Yoldaki gecikmiş sevkiyat: {transit['supplier_id']} · {transit['quantity']} adet · revize ETA "
                   f"{transit['revised_eta_days']:g}. gün — muhafazakâr politika gereği ihtiyaçtan düşülmedi.")

    left, right = st.columns([1.35, 1])
    with left:
        st.markdown("#### Önerilen plan · Dengeli (risk-ayarlı)")
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Satın alma", money(rec["total_cost"]),
                  delta=(money(rec["total_cost"] - an0["recommended"]["total_cost"])
                         if abs(rec["total_cost"] - an0["recommended"]["total_cost"]) > 0.5 else None), delta_color="inverse")
        k2.metric("Ufukta kesinti", f"{rec['stockout_days']:.2f} gün")
        k3.metric("Beklenen kesinti", f"{rec['expected_stockout_days']:.2f} gün",
                  help="Rota risklerine göre olasılık-ağırlıklı ortalama.")
        k4.metric("Kesinti olasılığı", f"%{rec['stockout_probability'] * 100:.1f}")
        if rec["allocations"]:
            st.dataframe(pd.DataFrame([{
                "Tedarikçi": f"{l['supplier_id']} · {l['supplier_name']}", "Rota": l["route_mode"],
                "Adet": l["quantity"], "Birim": money(l["unit_cost"]), "Sabit nakliye": money(l["fixed_cost"]),
                "Satır maliyeti": money(l["line_cost"]), "Varış (gün)": l["arrival_day"],
                "Varış tarihi": E.day_to_date(DATA, l["arrival_day"]), "Rota riski": f"{l['route_risk']:.2f}",
            } for l in rec["allocations"]]), hide_index=True)
        elif metrics["target_replenishment_qty"] == 0:
            st.success("Bu ufukta ek sipariş gerekmiyor.")
        if rec["unfilled_qty"]:
            st.error(f"Hedef ihtiyacın {rec['unfilled_qty']} adedi aktif tedarikçi kapasitesiyle karşılanamıyor.")

        st.markdown("#### Neden bu plan?")
        eco = plans["economic"]
        why = [f"Stok **{metrics['days_of_supply']:.2f} gün** sonra ({metrics['stockout_date']}) tükenir; aksiyon alınmazsa "
               f"ufukta **{metrics['no_order_stockout_days']:.2f} gün** hat duruşu = **{money(metrics['no_order_penalty'])}** kayıp."]
        if rec["allocations"]:
            first = min(l["arrival_day"] for l in rec["allocations"])
            why.append(f"Öneri {rec['n_suppliers']} tedarikçiye "
                       f"{'bölünmüş (split-order)' if rec['n_suppliers'] > 1 else 'tek'} sipariştir; ilk varış "
                       f"{first:g}. gün, tamamlanma {rec['completion_day']:g}. gün → ufukta kesinti "
                       f"**{rec['stockout_days']:.2f} gün**.")
        if eco["allocations"] and alloc_text(eco) != alloc_text(rec):
            extra = rec["total_cost"] - eco["total_cost"]
            saved = eco["expected_penalty"] - rec["expected_penalty"]
            txt = (f"En ekonomik plana ({alloc_text(eco)}, {money(eco['total_cost'])}) göre **{money(extra)}** fazla ödeyerek "
                   f"beklenen kesinti cezasını **{money(saved)}** azaltır; net beklenen kazanç "
                   f"**{money(eco['expected_impact'] - rec['expected_impact'])}**.")
            if eco["stockout_days"] > 1e-6:
                txt += f" En ekonomik plan kesin olarak **{eco['stockout_days']:.2f} gün** hat duruşu yaratır ({money(eco['stockout_penalty'])})."
            why.append(txt)
        elif rec["allocations"]:
            why.append("Önerilen plan aynı zamanda en ekonomik plandır; ek maliyet primi yoktur.")
        if rec["allocations"]:
            why.append(f"Miktar-ağırlıklı rota riski {rec['weighted_risk']:.2f}, azami risk {rec['max_risk']:.2f}; "
                       f"normal dönem en ucuz tedarike göre kriz primi %{rec['crisis_premium_pct']:.1f}.")
        for w in why:
            st.markdown("• " + w)
        for n in an["notes"]:
            st.caption("🔬 " + n)

    with right:
        st.markdown("#### Karar yetkisi")
        st.markdown(level_badge(rec["approval"]), unsafe_allow_html=True)
        for r in rec["approval"]["reasons"]:
            st.markdown("• " + r)
        prev_level = an0["recommended"]["approval"]["level"]
        if rec["approval"]["level"] != prev_level and rec["quantity"] > 0:
            st.warning(f"Yetki seviyesi başlangıca göre değişti: {E.LEVEL_SHORT[prev_level]} → "
                       f"{E.LEVEL_SHORT[rec['approval']['level']]}")
        with st.expander("Kural kontrolü (R1–R8) · YBS yetki matrisi ile birebir", expanded=True):
            st.dataframe(pd.DataFrame(rec["approval"]["checks"])[["Kod", "Kural", "Plan değeri", "Sınır", "Sonuç"]],
                         hide_index=True)

        st.markdown("#### İnsan-döngüde işlem")
        lvl = rec["approval"]["level"]
        reason_req = bool(rules.get("override_requires_reason", True))
        if rec["quantity"] == 0:
            st.caption("Sipariş gerekmediği için onay işlemi yok.")
        elif lvl == 0:
            if st.button("▶ Otonom kararı uygula ve logla", key="act_auto"):
                log("OTONOM UYGULANDI", sel, rec, rec["label"], "Sistem (Relay KDS)")
                st.success("Otonom sipariş denetim izine yazıldı. Yönetici "
                           f"{POLICY['approval']['override_undo_window_minutes']} dk içinde gerekçeli geri alabilir.")
        else:
            approver = st.text_input("Onaylayan (ad / rol)", key="act_approver")
            approver2 = st.text_input("İkinci onaylayan (Kriz Masası çift onay)", key="act_approver2") if lvl == 2 else ""
            b1, b2 = st.columns(2)
            if b1.button("✔ Öneriyi onayla", key="act_approve"):
                if not approver.strip():
                    st.error("Onaylayan bilgisi zorunlu.")
                elif lvl == 2 and (not approver2.strip() or approver2.strip() == approver.strip()):
                    st.error("Kriz Masası için iki farklı onaylayan gerekir.")
                else:
                    who = approver.strip() + (f" + {approver2.strip()}" if lvl == 2 else "")
                    log("ONAYLANDI", sel, rec, rec["label"], who)
                    st.success("Onay denetim izine yazıldı.")
            reject_reason = st.text_input("Red gerekçesi", key="act_reject_reason")
            if b2.button("✖ Reddet", key="act_reject"):
                if reason_req and not reject_reason.strip():
                    st.error("Red için gerekçe zorunlu (override_requires_reason).")
                else:
                    log("REDDEDİLDİ", sel, rec, rec["label"], approver.strip() or "—", reject_reason.strip())
                    st.success("Red denetim izine yazıldı.")
        with st.expander("Manuel override · alternatif plan seç"):
            alt_keys = [k for k in E.PLAN_KEYS if k != "recommended"]
            alt = st.selectbox("Uygulanacak plan", alt_keys, format_func=lambda k: f"{E.PLAN_LABELS[k]} · "
                               f"{alloc_text(plans[k])} · {money(plans[k]['total_cost'])}", key="ovr_plan")
            ovr_reason = st.text_area("Override gerekçesi (zorunlu)", key="ovr_reason")
            ovr_who = st.text_input("Override eden", key="ovr_who")
            need_lvl = plans[alt]["approval"]["level"]
            st.caption(f"Seçilen plan için gereken yetki: **{E.LEVEL_SHORT[need_lvl]}**")
            if st.button("Override'ı kaydet", key="ovr_go"):
                if reason_req and not ovr_reason.strip():
                    st.error("Override için gerekçe zorunlu.")
                elif not ovr_who.strip():
                    st.error("Override eden bilgisi zorunlu.")
                else:
                    log("OVERRIDE", sel, plans[alt], E.PLAN_LABELS[alt], ovr_who.strip(), ovr_reason.strip())
                    st.success("Override denetim izine yazıldı.")

    st.markdown("#### Stok zaman çizelgesi")
    groups = plan_groups(plans)
    H = metrics["horizon_days"]
    ctx = an["context"]
    grid = set(np.round(np.arange(0.0, H + 1e-9, 0.05), 4).tolist())
    curves = {"Aksiyonsuz": list(ctx.fixed_arrivals)}
    for keys, p in groups:
        curves[" = ".join(E.PLAN_LABELS[k] for k in keys)] = p["arrivals"]
    for arr in curves.values():
        for t, _ in arr:
            if 0 <= t <= H:
                grid.update({round(max(0.0, t - 1e-3), 4), round(t, 4)})
    times = np.array(sorted(grid))
    chart = pd.DataFrame({"Gün": times})
    for name, arr in curves.items():
        chart[name] = [ctx.stock - ctx.daily * t + sum(q for at, q in arr if at <= t + 1e-9) for t in times]
    chart["Güvenlik stoğu"] = ctx.safety
    chart["Sıfır"] = 0.0
    st.line_chart(chart, x="Gün", height=330)
    st.caption("Stok eğrisi I(t) = S − d·t + Σ(varan sipariş). Sıfırın altı, hat duruşu (birikmiş açık) demektir.")

    st.markdown("#### Plan kıyaslaması · En hızlı / En ekonomik / En düşük risk / Dengeli")
    cmp_rows = []
    for key in E.PLAN_KEYS:
        p = plans[key]
        cmp_rows.append({
            "Plan": E.PLAN_LABELS[key], "Tahsis": alloc_text(p), "Satın alma": money(p["total_cost"]),
            "Kesinti (gün)": round(p["stockout_days"], 2), "Kesinti cezası": money(p["stockout_penalty"]),
            "Beklenen kesinti (gün)": round(p["expected_stockout_days"], 3),
            "Kesinti olasılığı": f"%{p['stockout_probability'] * 100:.1f}",
            "Risk-ayarlı beklenen etki": money(p["expected_impact"]),
            "Tamamlanma (gün)": p["completion_day"], "Azami risk": f"{p['max_risk']:.2f}",
            "Maliyet primi": f"%{p['cost_premium_pct']:.1f}",
            "Yetki": LEVEL_ICON[p["approval"]["level"]] if p["quantity"] > 0 else "⚪ —",
        })
    st.dataframe(pd.DataFrame(cmp_rows), hide_index=True)
    for key in E.PLAN_KEYS:
        st.caption(f"**{E.PLAN_LABELS[key]}:** {E.PLAN_DESCRIPTIONS[key]}")

# ---------------------------------------------------------------------------
# 3) Tedarikçi & rota
# ---------------------------------------------------------------------------
with tabs[2]:
    st.markdown(f"#### {sel} için tedarik seçenekleri")
    dos = metrics["days_of_supply"]
    opt_rows = []
    for s in an["supplier_options"]:
        opt_rows.append({
            "Tedarikçi": f"{s.supplier_id} · {s.supplier_name}", "Rota": s.route_mode,
            "Durum": "🟢 Aktif" if s.status == "ACTIVE" else "⛔ Kesintili",
            "Birim fiyat": money(s.unit_cost), "Sabit nakliye": money(s.fixed_cost), "Kapasite": s.max_capacity,
            "Teslim (gün)": s.lead_time_days,
            "Tükenmeden yetişir mi?": ("✔" if s.arrival <= dos + 1e-9 else f"✖ {s.arrival - dos:.2f} gün geç"),
            "Güvenilirlik": f"%{s.reliability * 100:.0f}", "Rota riski": f"{s.route_risk:.2f}",
            "Önerideki adet": next((l["quantity"] for l in rec["allocations"] if l["supplier_id"] == s.supplier_id), 0),
        })
    st.dataframe(pd.DataFrame(opt_rows), hide_index=True)
    st.caption("Kesintili (DISRUPTED) tedarikçiler plan üretiminde kullanılmaz; durumu Aktif yapılırsa (kesinti bitti) "
               "anında hesaba katılır ve yoldaki sevkiyatı ihtiyaçtan düşülür.")

    st.markdown("#### Tedarikçi parametreleri (What-If)")
    st.caption("Her değişiklik tüm bileşenlerin planlarını ve yetki seviyelerini anlık yeniden hesaplar.")
    for s in BASE["suppliers"]:
        sid = s["id"]
        with st.expander(f"{sid} · {s['name']} · {s['route_mode']} · {s['region']}"):
            a1, a2, a3, a4 = st.columns(4)
            a1.selectbox("Durum", ["ACTIVE", "DISRUPTED"], key=f"s_status_{sid}")
            a2.number_input("Teslim süresi (gün)", min_value=0, max_value=120, step=1, key=f"s_lead_{sid}")
            a3.number_input("Rota riski", min_value=0.0, max_value=1.0, step=0.01, format="%.2f", key=f"s_risk_{sid}")
            a4.number_input("Sabit nakliye ($)", min_value=0, max_value=1_000_000, step=100, key=f"s_fixed_{sid}")
            for cid in s.get("capabilities", {}):
                b1, b2, b3 = st.columns([1.2, 1, 1])
                b1.markdown(f"**{cid}** · {COMP_NAME[cid]}")
                b2.number_input("Kapasite (adet)", min_value=0, max_value=10000, step=1, key=f"k_cap_{sid}_{cid}")
                b3.number_input("Birim fiyat ($)", min_value=1, max_value=10_000_000, step=10, key=f"k_unit_{sid}_{cid}")

# ---------------------------------------------------------------------------
# 4) Portföy & bütçe
# ---------------------------------------------------------------------------
with tabs[3]:
    budget = rules["total_emergency_budget_usd"]
    st.markdown("#### Toplam acil bütçe tavanı altında portföy optimizasyonu")
    st.caption("Amaç: Σ risk-ayarlı beklenen etki (satın alma + beklenen kesinti cezası) en küçük; kısıt: Σ satın alma ≤ bütçe. "
               "Her bileşen için 0..hedef arası tüm tamsayı tahsislerin Pareto cephesi çıkarılıp birleştirilir "
               "(çoklu-seçim sırt çantası)." + (" **Sonuç kesin optimumdur.**" if PF.get("exact") else
                                               " Arama uzayı büyük olduğundan aday-tabanlı çözüm kullanıldı."))
    p1, p2, p3, p4 = st.columns(4)
    p1.metric("Acil durum bütçesi", money(budget))
    p2.metric("Tüm önerilerin toplamı", money(PF["unconstrained_cost"]),
              delta=(f"{money(PF['unconstrained_cost'] - budget)} bütçe açığı" if PF["unconstrained_cost"] > budget else "bütçe içinde"),
              delta_color="inverse" if PF["unconstrained_cost"] > budget else "normal")
    if PF.get("feasible"):
        p3.metric("Bütçe içi optimum harcama", money(PF["total_cost"]))
        extra_loss = PF["total_expected_impact"] - PF["unconstrained_expected_impact"]
        p4.metric("Bütçe tavanının beklenen maliyeti", money(max(0.0, extra_loss)),
                  help="Bütçe sınırı nedeniyle oluşan ek beklenen kayıp (sınırsız öneriler ile karşılaştırma).")
        prow = []
        escalate = []
        for c in DATA["components"]:
            ch = PF["chosen"][c["id"]]
            r = A[c["id"]]["recommended"]
            prow.append({
                "ID": c["id"], "Bileşen": c["name"], "Kritiklik": c["criticality_level"],
                "Bütçe içi tahsis": alloc_text(ch), "Adet": f"{ch['quantity']} / {A[c['id']]['metrics']['target_replenishment_qty']}",
                "Harcama": money(ch["total_cost"]), "Kesinti (gün)": round(ch["stockout_days"], 2),
                "Beklenen etki": money(ch["expected_impact"]),
                "Sınırsız öneri": f"{alloc_text(r)} · {money(r['total_cost'])}",
            })
            if ch["stockout_days"] > 1e-6 and c["criticality_level"] == "CRITICAL":
                escalate.append(f"{c['id']} ({ch['stockout_days']:.2f} gün kesinti)")
        st.dataframe(pd.DataFrame(prow), hide_index=True)
        if escalate:
            st.error("Bütçe tavanı nedeniyle CRITICAL bileşenlerde kesinti öngörülüyor: " + ", ".join(escalate) +
                     f". Bu durum **Kriz Masası** kararı gerektirir: bütçeyi {money(max(0.0, PF['unconstrained_cost'] - budget))} "
                     f"artırmak beklenen kaybı {money(max(0.0, PF['total_expected_impact'] - PF['unconstrained_expected_impact']))} azaltır.")
    else:
        st.error("Bu bütçeyle uygun portföy bulunamadı.")
    if PF.get("curve"):
        cur = pd.DataFrame(PF["curve"], columns=["Bütçe ($)", "Beklenen toplam kayıp ($)"])
        cur = cur[cur["Bütçe ($)"] <= max(PF["unconstrained_cost"], budget) * 1.05]
        st.markdown("##### Bütçe – beklenen kayıp eğrisi (Pareto cephesi)")
        st.line_chart(cur, x="Bütçe ($)", y="Beklenen toplam kayıp ($)", height=280)
        st.caption("Her nokta, o harcama düzeyinde ulaşılabilecek en düşük beklenen toplam kayıptır (satın alma + beklenen ceza). "
                   "Eğrinin düzleştiği nokta ek bütçenin getirisinin azaldığı yerdir.")
    st.caption("Varsayım: sabit nakliye bedeli her bileşen siparişine ayrı uygulanır (muhafazakâr). Aynı tedarikçiden "
               "birden çok bileşenin birleşik sevkiyatı gerçekte bu maliyeti düşürebilir.")

# ---------------------------------------------------------------------------
# 5) Yönetişim & KPI
# ---------------------------------------------------------------------------
with tabs[4]:
    st.markdown("#### Yetki ve onay matrisi (canlı eşiklerle)")
    ap = POLICY["approval"]
    matrix = pd.DataFrame([
        ["Seviye 0 — Otonom", f"≤ {money(rules['auto_approve_budget_limit'])}",
         f"Risk ≤ {rules['max_acceptable_risk_for_auto']:.2f} · prim ≤ %{rules['max_budget_overrun_percent_for_auto']:.0f} · "
         "tam karşılama · kesinti yok", "Otomatik sipariş + log", "Sistem", "Anlık",
         f"Yönetici {ap['override_undo_window_minutes']} dk içinde gerekçeli geri alabilir"],
        ["Seviye 1 — Operasyonel", f"{money(rules['auto_approve_budget_limit'] + 1)} – {money(rules['manager_approve_budget_limit'])}",
         f"Risk {rules['max_acceptable_risk_for_auto']:.2f}–{ap['crisis_risk_threshold']:.2f} veya prim aşımı veya "
         "HIGH/MEDIUM bileşende kesinti/eksik", "Öneri paketi, onay bekler", "Tedarik / Operasyon Yöneticisi",
         f"{ap['sla_minutes']['1']} dk", "Onay / red / override gerekçesi zorunlu"],
        ["Seviye 2 — Kriz Masası", f"> {money(rules['manager_approve_budget_limit'])} veya > acil bütçe",
         f"Risk > {ap['crisis_risk_threshold']:.2f} veya CRITICAL bileşende kesinti / karşılanamayan miktar",
         "Eskalasyon + 4 alternatif plan", "Kriz Masası / Üst Komuta", f"{ap['sla_minutes']['2']} dk",
         "Çift onay + kriz kayıt defteri"],
    ], columns=["Seviye", "Tutar eşiği", "Kritiklik / risk koşulu", "Sistem yetkisi", "Onay merci", "SLA", "Denetim / override"])
    st.dataframe(matrix, hide_index=True)
    st.markdown("""
**Karar kuralları (kodda birebir uygulanır, en yüksek tetiklenen seviye geçerlidir):**
R1 tutar ≤ otonom limit (aksi → S1) · R2 tutar ≤ yönetici limiti (aksi → S2) · R3 tutar ≤ toplam acil bütçe (aksi → S2) ·
R4 azami rota riski ≤ otonom risk sınırı (aksi → S1) · R5 azami risk ≤ kriz risk eşiği (aksi → S2) ·
R6 maliyet primi ≤ `max_budget_overrun_percent_for_auto` (aksi → S1) · R7 hedef miktar tam karşılanıyor (aksi → CRITICAL ise S2, diğer S1) ·
R8 ufukta stok kesintisi yok (aksi → CRITICAL ise S2, diğer S1).
""")

    st.markdown("#### Süreç dönüşümü · As-Is → To-Be")
    g1, g2 = st.columns(2)
    with g1:
        st.caption(f"**As-Is** · ortalama karar süresi ~{POLICY['modeling']['as_is_decision_hours']:.0f} saat")
        st.graphviz_chart("""
digraph { rankdir=TB; node [shape=box, style="rounded,filled", fillcolor="#fdecea", color="#c0392b", fontname="Helvetica", fontsize=11];
A [label="Stok düşüşü / kesinti bildirimi"]; B [label="E-posta / telefonla teyit\\n(bilgi kopukluğu)"];
C [label="Excel'de teklif toplama\\n(kapasite & risk kıyaslanamıyor)"]; D [label="Çok katmanlı manuel imza\\n(düşük tutarda bile üst onay)"];
E [label="Satın alma emri ve sevkiyat"]; A -> B -> C -> D -> E; }
""")
    with g2:
        st.caption("**To-Be** · Relay KDS · hedef < 15 dk")
        st.graphviz_chart("""
digraph { rankdir=TB; node [shape=box, style="rounded,filled", fillcolor="#e6f4f1", color="#0e7c86", fontname="Helvetica", fontsize=11];
A [label="Anlık veri & darboğaz tespiti\\n(stok ömrü, tükenme tarihi)"]; B [label="Karar motoru: 4 plan\\n(kesin optimizasyon + risk)"];
C [label="Yetki kontrolü R1–R8", shape=diamond, fillcolor="#fff7e6", color="#d98a00"];
D [label="S0 · Otonom sipariş\\n+ denetim izi", fillcolor="#e8f5e9", color="#1f9d55"];
E [label="S1 · Yönetici tek-tık onay\\n(30 dk)", fillcolor="#fff3e0", color="#d98a00"];
F [label="S2 · Kriz Masası çift onay\\n(10 dk)", fillcolor="#fdecea", color="#c0392b"];
G [label="Override / geri alma\\n(gerekçe zorunlu)"]; A -> B -> C; C -> D [label="eşik altı"]; C -> E [label="orta"]; C -> F [label="yüksek / kritik"];
D -> G [style=dashed]; E -> G [style=dashed]; F -> G [style=dashed]; }
""")
    st.markdown("#### KPI kartı (canlı)")
    kpis = E.compute_kpis(DATA, POLICY, A, st.session_state.audit)
    st.dataframe(pd.DataFrame(kpis), hide_index=True)

# ---------------------------------------------------------------------------
# 6) Denetim izi
# ---------------------------------------------------------------------------
with tabs[5]:
    st.markdown("#### Denetim izi (audit log)")
    cbtn1, cbtn2 = st.columns([1, 2])
    if cbtn1.button("▶ Karar turunu çalıştır (tüm bileşenler)", key="cycle"):
        for c in DATA["components"]:
            r = A[c["id"]]["recommended"]
            if r["quantity"] == 0:
                continue
            if r["approval"]["level"] == 0:
                log("OTONOM UYGULANDI", c["id"], r, r["label"], "Sistem (Relay KDS)")
            else:
                log("ONAY BEKLİYOR", c["id"], r, r["label"], E.LEVEL_SHORT[r["approval"]["level"]])
        st.success("Karar turu işlendi: otonom kararlar uygulandı, diğerleri onay kuyruğuna alındı.")
    cbtn2.caption("Karar turu, o anki tüm önerileri yetki matrisine göre işler. Seviye 0 olanlar otomatik uygulanır; "
                  "diğerleri ilgili onay merciine düşer.")

    autos = [i for i, e in enumerate(st.session_state.audit) if e["Aksiyon"] == "OTONOM UYGULANDI"]
    if autos:
        with st.expander("Otonom kararı geri al (override)"):
            window = POLICY["approval"]["override_undo_window_minutes"]
            idx = st.selectbox("Geri alınacak otonom karar", autos[::-1],
                               format_func=lambda i: f"{st.session_state.audit[i]['Zaman']} · {st.session_state.audit[i]['Bileşen']} · "
                                                     f"{st.session_state.audit[i]['Tahsis']}", key="undo_idx")
            undo_reason = st.text_input("Geri alma gerekçesi (zorunlu)", key="undo_reason")
            undo_who = st.text_input("Geri alan yönetici", key="undo_who")
            if st.button("Geri al", key="undo_go"):
                e0 = st.session_state.audit[idx]
                age = (dt.datetime.now() - dt.datetime.strptime(e0["Zaman"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60
                if age > window:
                    st.error(f"Geri alma penceresi ({window} dk) geçti; işlem Kriz Masası kaydıyla yapılmalı.")
                elif not undo_reason.strip() or not undo_who.strip():
                    st.error("Gerekçe ve yönetici bilgisi zorunlu.")
                else:
                    st.session_state.audit.append({**e0, "Zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                                   "Aksiyon": "GERİ ALINDI", "Rol / Onaylayan": undo_who.strip(),
                                                   "Gerekçe": undo_reason.strip()})
                    st.success("Otonom karar geri alındı ve kayda geçti.")

    if st.session_state.audit:
        audit_df = pd.DataFrame(st.session_state.audit)
        st.dataframe(audit_df.iloc[::-1], hide_index=True)
        st.download_button("Denetim izini indir (CSV)", audit_df.to_csv(index=False).encode("utf-8-sig"),
                           file_name="relay_kds_denetim_izi.csv", mime="text/csv")
    else:
        st.info("Henüz kayıt yok. 'Karar turunu çalıştır' veya Bileşen kararı sekmesindeki onay işlemlerini kullanın.")

# ---------------------------------------------------------------------------
# 7) Veri & model
# ---------------------------------------------------------------------------
with tabs[6]:
    st.markdown("#### Veri kalitesi doğrulaması (ham veri)")
    st.dataframe(pd.DataFrame(E.validate_scenario(BASE)), hide_index=True)
    st.caption("Ham `scenario.json` hiçbir zaman değiştirilmez; tüm What-If değişiklikleri bellek içi kopyada uygulanır.")
    st.markdown("#### Zenginleştirilmiş veri (türetilmiş analitik alanlar)")
    enriched = E.enrich_scenario(DATA, POLICY, A)
    st.dataframe(pd.DataFrame([{
        "ID": c["id"], "Stok ömrü": c["days_of_supply"], "Aksiyonsuz tükenme": c["stockout_date_without_action"],
        "Aktif alternatif": c["active_alternative_count"], "Aktif kapasite": c["active_capacity"],
        "Kaçınılmaz kesinti (gün)": c["unavoidable_stockout_days"], "Aksiyonsuz ceza": money(c["no_order_penalty_usd"]),
    } for c in enriched["components"]]), hide_index=True)
    d1, d2 = st.columns(2)
    d1.download_button("Zenginleştirilmiş analiz (JSON)", json.dumps(enriched, ensure_ascii=False, indent=2).encode("utf-8"),
                       file_name="relay_kds_zenginlestirilmis.json", mime="application/json")
    d2.download_button("Çalışan What-If senaryosu (JSON)", json.dumps(DATA, ensure_ascii=False, indent=2).encode("utf-8"),
                       file_name="relay_kds_whatif_senaryo.json", mime="application/json")
    st.markdown("#### Model özeti")
    st.markdown(r"""
- **Stok ömrü:** $DoS = S / d$ · **Hedef ek ihtiyaç:** $\lceil H\cdot d - S - \text{kredili yoldaki}\rceil$ (tavan; eksik sipariş riski yok).
- **Stok eğrisi:** $I(t) = S - d\,t + \sum_{i:\,t_i \le t} q_i$; **kesinti süresi** $D$ = $[0,H]$ içinde $I(t)<0$ olan süre (analitik, kesin).
- **Satın alma:** $\sum_i (q_i\,c_i + F_i\,[q_i>0])$ · **Kesinti cezası:** $D \times$ günlük ceza.
- **Risk-ayarlı beklenen kesinti:** her sevkiyat $r_i$ olasılıkla ufuk içinde gelmez; $2^k$ senaryonun tamamı hesaplanır.
- **En ekonomik / En hızlı / En düşük risk:** kümülatif miktar üzerinde dinamik programlama → kesin optimum.
- **Dengeli (Önerilen):** tüm tamsayı tahsisler taranarak beklenen toplam etki (satın alma + beklenen ceza) en küçüklenir.
- **Portföy:** bileşen başına Pareto cepheleri birleştirilir → bütçe kısıtı altında kesin optimum.
- **Doğrulama:** `tests/` altında 3.000+ rastgele senaryoda kaba-kuvvet karşılaştırması.
""")

st.markdown("---")
st.caption("Relay KDS · Karar destek prototipidir; gerçek satın alma emri oluşturmaz. Tüm sonuçlar girdiler değiştikçe "
           "ham JSON verisinden yeniden hesaplanır (hard-coded sonuç yoktur).")
