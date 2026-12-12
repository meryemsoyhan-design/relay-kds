"""Relay KDS — yönetici arayüzü (Senaryo 1).

Çalıştırma:  streamlit run app.py
Ekip adı ve üye isimleri: relay_team.json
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
TEAM_PATH = BASE_DIR / "relay_team.json"

TEAM = json.loads(TEAM_PATH.read_text(encoding="utf-8")) if TEAM_PATH.exists() else {}

st.set_page_config(
    page_title=f"{TEAM.get('product_name', 'Relay KDS')} · Kriz Tedarik Karar Destek",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Görünüm — açık, koyu ve sistem temasında okunur kalacak şekilde:
# metin rengi hiçbir yerde sabitlenmez (temadan gelir); renk yalnızca kendi
# zeminini de taşıyan rozet ve başlık bandında kullanılır.
# ---------------------------------------------------------------------------
st.markdown("""
<style>
  .block-container { padding-top: 1.4rem; max-width: 1320px; }
  .rk-hero { background: linear-gradient(120deg, #0b2a3c 0%, #0f5f6b 55%, #12908f 100%);
             border-radius: 18px; padding: 22px 28px; margin-bottom: 14px; display: flex; gap: 18px; align-items: center; }
  .rk-hero * { color: #ffffff !important; }
  .rk-logo { min-width: 52px; height: 52px; border-radius: 14px; background: rgba(255,255,255,.16);
             display: flex; align-items: center; justify-content: center; font-weight: 900; font-size: 1.6rem; }
  .rk-title { font-size: 2rem; font-weight: 800; line-height: 1.1; letter-spacing: -.01em; }
  .rk-sub { font-size: .98rem; opacity: .92; margin-top: 2px; }
  .rk-team { font-size: .84rem; opacity: .85; margin-top: 8px; }
  .rk-event { border-left: 4px solid #e0a100; background: rgba(224,161,0,.12); border-radius: 10px;
              padding: 10px 14px; margin: 0 0 14px 0; font-size: .92rem; }
  .rk-badge { display: inline-block; padding: 5px 12px; border-radius: 999px; font-weight: 700; font-size: .85rem;
              color: #ffffff !important; white-space: nowrap; }
  .rk-l0 { background: #1e8e5a; } .rk-l1 { background: #c27300; } .rk-l2 { background: #c0392b; } .rk-ln { background: #6b7785; }
  .rk-big { border-radius: 14px; padding: 16px 18px; color: #ffffff !important; margin-bottom: 8px; }
  .rk-big * { color: #ffffff !important; }
  .rk-big b { font-size: 1.25rem; } .rk-big div { font-size: .88rem; opacity: .95; margin-top: 3px; }
  .rk-plan { font-size: 1.05rem; line-height: 1.7; }
  .rk-muted { opacity: .7; font-size: .85rem; }
  .rk-dot { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px; }
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Veri ve durum
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def _load_base() -> tuple[dict, dict]:
    return E.load_scenario(DATA_PATH), E.load_policy(POLICY_PATH)


BASE, BASE_POLICY = _load_base()
COMP_IDS = [c["id"] for c in BASE["components"]]
COMP_NAME = {c["id"]: c["name"] for c in BASE["components"]}
ROUTE_TR = {"AIR": "Hava", "ROAD": "Kara", "SEA": "Deniz", "MULTIMODAL": "Çoklu mod"}
MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
LEVEL_TEXT = {0: "Otonom onay", 1: "Yönetici onayı", 2: "Kriz Masası onayı"}
LEVEL_WHO = {0: "Sistem siparişi kendisi açar ve kayda geçirir",
             1: "Tedarik / Operasyon Yöneticisi onaylamalı",
             2: "Kriz Masası çift onayla karar vermeli"}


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
    d.update({
        "g_auto": int(g["auto_approve_budget_limit"]), "g_mgr": int(g["manager_approve_budget_limit"]),
        "g_budget": int(g["total_emergency_budget_usd"]), "g_risk": float(g["max_acceptable_risk_for_auto"]),
        "g_prem": float(g["max_budget_overrun_percent_for_auto"]),
        "g_crit_risk": float(BASE_POLICY["approval"]["crisis_risk_threshold"]),
        "x_delay": int(BASE["disruption_event"]["expected_delay_days"]),
        "x_credit": bool(BASE_POLICY["modeling"]["credit_delayed_in_transit"]),
        "sel": "CMP-105",
    })
    return d


DEFAULTS = default_state()
# Görünmeyen girdilerin (ör. seçili olmayan bileşen) değerleri kaybolmasın.
for _k, _v in DEFAULTS.items():
    st.session_state[_k] = st.session_state[_k] if _k in st.session_state else _v
st.session_state.setdefault("active_tests", [])
st.session_state.setdefault("audit", [])


def build_scenario() -> tuple[dict, dict]:
    """Ham veri + ekrandaki What-If değerleri → çalışma kopyası (dosya değişmez)."""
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
    return analyses, E.optimize_portfolio(data, policy, analyses=analyses)


def run(data: dict, policy: dict) -> tuple[dict, dict]:
    return compute(json.dumps([data, policy], sort_keys=True, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Biçim yardımcıları (Türkçe sayı biçimi)
# ---------------------------------------------------------------------------
def money(x: float | None) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    s = f"{abs(x):,.0f}".replace(",", ".")
    return f"-{s} $" if x < -0.5 else f"{s} $"


def num(x: float, d: int = 1) -> str:
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def tr_date(day: float | None) -> str:
    iso = E.day_to_date(DATA, day)
    if iso is None:
        return "—"
    y, m, dd = iso.split("-")
    return f"{int(dd)} {MONTHS[int(m) - 1]}"


def alloc_short(plan: dict) -> str:
    if not plan["allocations"]:
        return "Sipariş yok"
    return " + ".join(f"{l['supplier_id']}×{l['quantity']}" for l in plan["allocations"])


def badge(plan: dict) -> str:
    if plan["quantity"] == 0:
        return '<span class="rk-badge rk-ln">Sipariş gerekmiyor</span>'
    lvl = plan["approval"]["level"]
    return f'<span class="rk-badge rk-l{lvl}">{LEVEL_TEXT[lvl]}</span>'


def friendly_reasons(plan: dict) -> list[str]:
    """R1–R8 kontrollerini yönetici diline çevirir."""
    out = []
    for c in plan["approval"]["checks"]:
        if c["ok"]:
            continue
        code = c["Kod"]
        text = {
            "R1": f"Tutar ({money(plan['total_cost'])}) otonom limitin ({money(rules['auto_approve_budget_limit'])}) üstünde.",
            "R2": f"Tutar yönetici yetkisini ({money(rules['manager_approve_budget_limit'])}) aşıyor.",
            "R3": f"Tutar toplam acil bütçeyi ({money(rules['total_emergency_budget_usd'])}) aşıyor.",
            "R4": f"Planda rota riski {num(plan['max_risk'], 2)} olan bir tedarikçi var (otonom sınır {num(rules['max_acceptable_risk_for_auto'], 2)}).",
            "R5": f"Rota riski {num(plan['max_risk'], 2)}, kriz eşiğinin ({num(POLICY['approval']['crisis_risk_threshold'], 2)}) üstünde.",
            "R6": f"En ucuz seçeneğe göre %{num(plan['cost_premium_pct'])} pahalı (otonom sınır %{num(rules['max_budget_overrun_percent_for_auto'], 0)}).",
            "R7": f"İhtiyacın {plan['unfilled_qty']} adedi mevcut kapasiteyle karşılanamıyor.",
            "R8": f"Bu planla bile {num(plan['stockout_days'], 2)} gün hat duruşu oluşuyor.",
        }[code]
        out.append(text)
    return out or ["Tutar, risk ve maliyet otonom sınırların içinde; hat duruşu yok."]


def log(action: str, comp_id: str, plan: dict | None, label: str, who: str, reason: str = "") -> None:
    st.session_state.audit.append({
        "Zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "Bileşen": comp_id, "Plan": label,
        "Tahsis": alloc_short(plan) if plan else "—", "Tutar": money(plan["total_cost"]) if plan else "—",
        "Gereken seviye": E.LEVEL_SHORT[plan["approval"]["level"]] if plan else "—",
        "Aksiyon": action, "Rol / Onaylayan": who, "Gerekçe": reason,
    })


# ---------------------------------------------------------------------------
# Kenar çubuğu — senaryoyu değiştir
# ---------------------------------------------------------------------------
def reset_inputs() -> None:
    for k, v in DEFAULTS.items():
        if k != "sel":
            st.session_state[k] = v
    st.session_state.active_tests = []


with st.sidebar:
    st.markdown(f"### ◆ {TEAM.get('product_name', 'Relay KDS')}")
    st.caption("Senaryoyu değiştirin; tüm kararlar anında yeniden hesaplanır.")

    st.markdown("**Hazır stres testleri**")
    if st.button("TEST 1A · Tüketim +%40"):
        reset_inputs()
        for cid in ("CMP-101", "CMP-105"):
            st.session_state[f"c_cons_{cid}"] = round(float(E.get_component(BASE, cid)["daily_consumption"]) * 1.4, 4)
        st.session_state.sel = "CMP-101"
        st.session_state.active_tests = ["TEST 1A · CMP-101 ve CMP-105 tüketimi tam %40 arttı (9→12,6 · 7→9,8)"]
        st.rerun()
    if st.button("TEST 1B · Kapasite / rota şoku"):
        reset_inputs()
        st.session_state["k_cap_SUP-02_CMP-101"] = 20
        st.session_state["s_lead_SUP-03"] = 7
        st.session_state.sel = "CMP-101"
        st.session_state.active_tests = ["TEST 1B · SUP-02 kapasitesi 45→20, SUP-03 teslim süresi 4→7 gün"]
        st.rerun()
    if st.button("TEST 1C · Otonom limit 30.000 $"):
        reset_inputs()
        st.session_state.g_auto = 30000
        st.session_state.sel = "CMP-103"
        st.session_state.active_tests = ["TEST 1C · Otonom onay limiti 50.000 $ → 30.000 $"]
        st.rerun()
    if st.button("Jüri sorusu · Limit −%20, tedarikçi +3 gün"):
        d_now, p_now = build_scenario()
        a_now = E.analyze_component(d_now, E.get_component(d_now, st.session_state.sel), p_now)
        lines = a_now["recommended"]["allocations"]
        new_lim = int(round(st.session_state.g_auto * 0.8))
        st.session_state.g_auto = new_lim
        msg = f"Jüri sorusu · Otonom limit −%20 → {money(new_lim)}"
        if lines:
            primary = max(lines, key=lambda l: (l["quantity"], -l["arrival_day"]))["supplier_id"]
            st.session_state[f"s_lead_{primary}"] = int(st.session_state[f"s_lead_{primary}"]) + 3
            msg += f" · {primary} (birincil tedarikçi) teslim süresi +3 gün"
        st.session_state.active_tests.append(msg)
        st.rerun()
    if st.button("↺ Başlangıç verisine dön"):
        reset_inputs()
        st.rerun()

    st.divider()
    sel = st.session_state.sel
    st.markdown(f"**{sel} · {COMP_NAME[sel]}**")
    st.number_input("Mevcut stok (adet)", min_value=0, max_value=100000, step=1, key=f"c_stock_{sel}")
    st.number_input("Günlük tüketim (adet)", min_value=0.1, max_value=1000.0, step=0.1, format="%.2f",
                    key=f"c_cons_{sel}")
    st.slider("Hedef kapsama (gün)", min_value=1, max_value=60, key=f"c_cov_{sel}")

    st.divider()
    st.markdown("**Kriz ve yetki**")
    st.slider("Liman kesinti süresi (gün)", min_value=0, max_value=30, key="x_delay",
              help="Gecikmiş sevkiyatların yeni varış günü = planlanan gün + kesinti süresi.")
    st.number_input("Otonom onay limiti ($)", min_value=0, max_value=1_000_000, step=5000, key="g_auto")
    st.number_input("Toplam acil bütçe ($)", min_value=0, max_value=5_000_000, step=10000, key="g_budget")

    with st.expander("Gelişmiş ayarlar"):
        st.number_input("Yönetici onay limiti ($)", min_value=0, max_value=2_000_000, step=5000, key="g_mgr")
        st.number_input("Otonom risk sınırı", min_value=0.0, max_value=1.0, step=0.01, format="%.2f", key="g_risk")
        st.number_input("Kriz risk eşiği", min_value=0.0, max_value=1.0, step=0.01, format="%.2f", key="g_crit_risk")
        st.number_input("Otonom maliyet primi sınırı (%)", min_value=0.0, max_value=200.0, step=1.0, format="%.1f",
                        key="g_prem")
        st.toggle("Gecikmiş sevkiyatı ihtiyaçtan düş", key="x_credit",
                  help="Kapalı (önerilen): kesintideki tedarikçinin yoldaki malı garanti sayılmaz.")
        st.caption("Tedarikçi fiyat, kapasite ve teslim süreleri: **Teknik ayrıntı** sekmesi.")

# ---------------------------------------------------------------------------
# Hesaplama
# ---------------------------------------------------------------------------
DATA, POLICY = build_scenario()
rules = DATA["governance_rules"]
A, PF = run(DATA, POLICY)
A0, PF0 = run(*_load_base())

# ---------------------------------------------------------------------------
# Başlık
# ---------------------------------------------------------------------------
members = " · ".join(f"{m['name']} ({m['role']})" if m.get("role") else m["name"] for m in TEAM.get("members", []))
team_line = f"Takım {TEAM['team_name']}" if TEAM.get("team_name") else ""
if members:
    team_line += (" — " if team_line else "") + members
st.markdown(f"""
<div class="rk-hero">
  <div class="rk-logo">R</div>
  <div>
    <div class="rk-title">{TEAM.get('product_name', 'Relay KDS')}</div>
    <div class="rk-sub">{TEAM.get('product_long_name', '')}</div>
    <div class="rk-team">{TEAM.get('event', '')}{'<br>' if team_line else ''}{team_line}</div>
  </div>
</div>
""", unsafe_allow_html=True)

ev = DATA["disruption_event"]
st.markdown(
    f'<div class="rk-event">⚠ <b>Aktif kriz:</b> Ana aktarma limanında kesinti — deniz yolu tedarikçileri '
    f'{", ".join(ev["affected_supplier_ids"])} devre dışı, yoldaki sevkiyatlar <b>{ev["expected_delay_days"]} gün</b> gecikmeli. '
    f'Durum tarihi: <b>{tr_date(0)} 2026</b>.</div>', unsafe_allow_html=True)
for t in st.session_state.active_tests:
    st.info("🧪 " + t)

# ---------------------------------------------------------------------------
# 1) Yönetici özeti
# ---------------------------------------------------------------------------
order = sorted(COMP_IDS, key=lambda c: A[c]["metrics"]["days_of_supply"])
urgent = [c for c in COMP_IDS if A[c]["metrics"]["status"] == "KRİTİK"]
first = order[0]
rec_total = sum(A[c]["recommended"]["total_cost"] for c in COMP_IDS)
rec_total0 = sum(A0[c]["recommended"]["total_cost"] for c in COMP_IDS)
noact = sum(A[c]["metrics"]["no_order_penalty"] for c in COMP_IDS)
so_after = sum(1 for c in COMP_IDS if A[c]["recommended"]["stockout_days"] > 1e-6)
lv = [A[c]["recommended"]["approval"]["level"] for c in COMP_IDS if A[c]["recommended"]["quantity"] > 0]
budget = rules["total_emergency_budget_usd"]

k1, k2, k3, k4 = st.columns(4)
k1.metric("Acil bileşen", f"{len(urgent)} / {len(COMP_IDS)}",
          help="Stok ömrü kritik eşiğin (≤ 5 gün) altında olan bileşenler.")
k1.caption(f"İlk tükenen: **{first}** · {tr_date(A[first]['metrics']['days_of_supply'])}")
k2.metric("Hiçbir şey yapılmazsa kayıp", money(noact))
k2.caption(f"Relay planlarıyla hat duruşu: **{so_after} bileşen**")
k3.metric("Önerilen siparişler", money(rec_total),
          delta=(money(rec_total - rec_total0) + " başlangıca göre") if abs(rec_total - rec_total0) > 0.5 else None,
          delta_color="inverse")
k3.caption(("🔴 Bütçeyi " + money(rec_total - budget) + " aşıyor") if rec_total > budget else
           f"🟢 Bütçe içinde ({money(budget)})")
k4.metric("Onay dağılımı", f"{lv.count(0)} otonom · {lv.count(1) + lv.count(2)} insan")
k4.caption(f"Yönetici: **{lv.count(1)}** · Kriz Masası: **{lv.count(2)}**")

# ---------------------------------------------------------------------------
# 2) Karar listesi
# ---------------------------------------------------------------------------
st.markdown("#### Kararlar · aciliyete göre")
for cid in order:
    a = A[cid]
    m, r = a["metrics"], a["recommended"]
    a0 = A0[cid]["recommended"]
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([2.4, 1.5, 2.6, 1.6])
        dot = {"KRİTİK": "#c0392b", "UYARI": "#d98a00", "NORMAL": "#1e8e5a"}[m["status"]]
        c1.markdown(f'<span class="rk-dot" style="background:{dot}"></span>**{cid}** · {COMP_NAME[cid]}'
                    f'<br><span class="rk-muted">{a["component"]["criticality_level"]} · {m["status"]}</span>',
                    unsafe_allow_html=True)
        c2.markdown(f"**{num(m['days_of_supply'])} gün** stok<br><span class='rk-muted'>biter: {tr_date(m['days_of_supply'])}</span>",
                    unsafe_allow_html=True)
        changed = " · <b>değişti</b>" if alloc_short(r) != alloc_short(a0) else ""
        dur = ("hat duruşu yok" if r["stockout_days"] < 1e-6 else f"⚠ {num(r['stockout_days'], 2)} gün duruş")
        c3.markdown(f"**{alloc_short(r)}**<br><span class='rk-muted'>{money(r['total_cost'])} · {dur}{changed}</span>",
                    unsafe_allow_html=True)
        prev = a0["approval"]["level"]
        moved = (f"<br><span class='rk-muted'>önce: {LEVEL_TEXT[prev]}</span>"
                 if r["quantity"] > 0 and a0["quantity"] > 0 and prev != r["approval"]["level"] else "")
        c4.markdown(badge(r) + moved, unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# 3) Seçili bileşen — karar ayrıntısı
# ---------------------------------------------------------------------------
st.markdown("#### Karar ayrıntısı")
st.radio("Bileşen", COMP_IDS, key="sel", horizontal=True, label_visibility="collapsed",
         format_func=lambda c: f"{c} · {COMP_NAME[c].split()[0]} {COMP_NAME[c].split()[1] if len(COMP_NAME[c].split()) > 1 else ''}")
sel = st.session_state.sel
an, an0 = A[sel], A0[sel]
metrics, plans, rec = an["metrics"], an["plans"], an["recommended"]
eco = plans["economic"]
lvl = rec["approval"]["level"]

left, right = st.columns([1.55, 1])
with left:
    st.markdown(f"**{sel} · {COMP_NAME[sel]}**")
    if rec["allocations"]:
        lines_html = "<br>".join(
            f"• <b>{l['quantity']} adet</b> — {l['supplier_id']} {l['supplier_name']} "
            f"({ROUTE_TR.get(l['route_mode'], l['route_mode'])}), {tr_date(l['arrival_day'])} teslim"
            for l in rec["allocations"])
        st.markdown(f'<div class="rk-plan">{lines_html}</div>', unsafe_allow_html=True)
    elif metrics["target_replenishment_qty"] == 0:
        st.success("Bu dönem için ek sipariş gerekmiyor.")
    else:
        st.error("Bu bileşeni sağlayabilecek aktif tedarikçi kalmadı.")

    why = [f"Stok **{num(metrics['days_of_supply'])} gün** sonra ({tr_date(metrics['days_of_supply'])}) bitiyor. "
           f"Hiçbir şey yapılmazsa **{num(metrics['no_order_stockout_days'])} gün** hat duruşu: "
           f"**{money(metrics['no_order_penalty'])}** kayıp."]
    if rec["allocations"]:
        if rec["stockout_days"] < 1e-6:
            why.append(f"Önerilen plan ile stok **hiç sıfıra düşmüyor**. Toplam maliyet **{money(rec['total_cost'])}**.")
        else:
            why.append(f"Mevcut tedarikçilerle **{num(rec['stockout_days'], 2)} gün** duruş kaçınılmaz; plan bunu en aza indiriyor.")
        if eco["allocations"] and alloc_short(eco) != alloc_short(rec):
            saved = eco["expected_impact"] - rec["expected_impact"]
            t = (f"En ucuz seçenekten **{money(rec['total_cost'] - eco['total_cost'])}** pahalı, ama tedarik riskini "
                 f"dağıttığı için beklenen kaybı **{money(saved)}** azaltıyor.")
            if eco["stockout_days"] > 1e-6:
                t += f" En ucuz seçenek kesin olarak **{num(eco['stockout_days'], 1)} gün** duruş yaratırdı."
            why.append(t)
        elif rec["allocations"]:
            why.append("Önerilen plan aynı zamanda en ucuz seçenek.")
        if rec["n_suppliers"] > 1:
            why.append(f"Sipariş **{rec['n_suppliers']} tedarikçiye bölündü**: tek bir rotanın aksaması hattı durdurmasın.")
    for w in why:
        st.markdown("• " + w)

    ctx = an["context"]
    H = metrics["horizon_days"]
    curves = {"Hiçbir şey yapılmazsa": list(ctx.fixed_arrivals), "Relay önerisi": rec["arrivals"]}
    grid = set(np.round(np.arange(0.0, H + 1e-9, 0.1), 4).tolist())
    for arr in curves.values():
        for t, _ in arr:
            if 0 <= t <= H:
                grid.update({round(max(0.0, t - 1e-3), 4), round(t, 4)})
    times = np.array(sorted(grid))
    chart = pd.DataFrame({"Gün": times})
    for name, arr in curves.items():
        chart[name] = [ctx.stock - ctx.daily * t + sum(q for at, q in arr if at <= t + 1e-9) for t in times]
    chart["Güvenlik stoğu"] = ctx.safety
    st.line_chart(chart, x="Gün", y=["Hiçbir şey yapılmazsa", "Relay önerisi", "Güvenlik stoğu"],
                  color=["#c0392b", "#12908f", "#d98a00"], height=260)
    st.caption("Stok seviyesi (adet). Sıfırın altı = üretim hattı malzeme bekliyor.")

with right:
    sub = LEVEL_WHO[lvl] if rec["quantity"] > 0 else "Ek sipariş gerekmiyor"
    color = {0: "#1e8e5a", 1: "#c27300", 2: "#c0392b"}[lvl] if rec["quantity"] > 0 else "#6b7785"
    title = LEVEL_TEXT[lvl] if rec["quantity"] > 0 else "Sipariş gerekmiyor"
    st.markdown(f'<div class="rk-big" style="background:{color}"><b>{title}</b><div>{sub}</div></div>',
                unsafe_allow_html=True)
    prev = an0["recommended"]["approval"]["level"]
    if rec["quantity"] > 0 and an0["recommended"]["quantity"] > 0 and prev != lvl:
        st.warning(f"Yetki seviyesi değişti: {LEVEL_TEXT[prev]} → {LEVEL_TEXT[lvl]}")
    if rec["quantity"] > 0:
        st.markdown("**Neden bu seviye?**")
        for t in friendly_reasons(rec):
            st.markdown("• " + t)

        st.markdown("**Karar**")
        reason_req = bool(rules.get("override_requires_reason", True))
        if lvl == 0:
            if st.button("▶ Otonom siparişi uygula", key="act_auto"):
                log("OTONOM UYGULANDI", sel, rec, rec["label"], "Sistem (Relay KDS)")
                st.success(f"Kayda geçti. Yönetici {POLICY['approval']['override_undo_window_minutes']} dk içinde geri alabilir.")
        else:
            who = st.text_input("Onaylayan", key="act_approver", placeholder="Ad Soyad / Unvan")
            who2 = st.text_input("İkinci onaylayan", key="act_approver2", placeholder="Kriz Masası çift onay") if lvl == 2 else ""
            note = st.text_input("Not / red gerekçesi", key="act_reject_reason")
            b1, b2 = st.columns(2)
            if b1.button("✔ Onayla", key="act_approve"):
                if not who.strip():
                    st.error("Onaylayan adı gerekli.")
                elif lvl == 2 and (not who2.strip() or who2.strip() == who.strip()):
                    st.error("Kriz Masası için iki farklı kişinin onayı gerekli.")
                else:
                    log("ONAYLANDI", sel, rec, rec["label"], who.strip() + (f" + {who2.strip()}" if lvl == 2 else ""), note.strip())
                    st.success("Onay kayda geçti.")
            if b2.button("✖ Reddet", key="act_reject"):
                if reason_req and not note.strip():
                    st.error("Red için gerekçe yazılmalı.")
                else:
                    log("REDDEDİLDİ", sel, rec, rec["label"], who.strip() or "—", note.strip())
                    st.success("Red kayda geçti.")
        with st.expander("Başka bir plan seç (override)"):
            alt_keys = [k for k in E.PLAN_KEYS if k != "recommended"]
            alt = st.selectbox("Plan", alt_keys, key="ovr_plan",
                               format_func=lambda k: f"{E.PLAN_LABELS[k]} · {alloc_short(plans[k])} · {money(plans[k]['total_cost'])}")
            p = plans[alt]
            st.caption(f"{money(p['total_cost'])} · duruş {num(p['stockout_days'], 2)} gün · gereken yetki: "
                       f"{LEVEL_TEXT[p['approval']['level']]}")
            ovr_reason = st.text_area("Gerekçe (zorunlu)", key="ovr_reason", height=70)
            ovr_who = st.text_input("Karar veren", key="ovr_who")
            if st.button("Override'ı kaydet", key="ovr_go"):
                if reason_req and not ovr_reason.strip():
                    st.error("Gerekçe zorunlu.")
                elif not ovr_who.strip():
                    st.error("Karar veren adı gerekli.")
                else:
                    log("OVERRIDE", sel, p, E.PLAN_LABELS[alt], ovr_who.strip(), ovr_reason.strip())
                    st.success("Override kayda geçti.")

# ---------------------------------------------------------------------------
# 4) Alt bölümler
# ---------------------------------------------------------------------------
st.markdown("")
tabs = st.tabs(["💼 Bütçe", "🛡️ Kurallar ve süreç", "🧾 Karar kaydı", "🔬 Teknik ayrıntı"])

with tabs[0]:
    if PF.get("feasible"):
        b1, b2, b3 = st.columns(3)
        b1.metric("Acil durum bütçesi", money(budget))
        b2.metric("Tüm önerilerin toplamı", money(PF["unconstrained_cost"]))
        extra = max(0.0, PF["total_expected_impact"] - PF["unconstrained_expected_impact"])
        b3.metric("Bütçe sınırının bedeli", money(extra), help="Bütçe yetmediği için ortaya çıkan ek beklenen kayıp.")
        if PF["unconstrained_cost"] > budget + 0.5:
            short = [c for c in COMP_IDS if PF["chosen"][c]["stockout_days"] > 1e-6
                     and A[c]["component"]["criticality_level"] == "CRITICAL"]
            st.error(f"Bütçe tüm önerileri karşılamıyor. Bütçeye sığan en iyi dağıtım aşağıda."
                     + (f" Bu dağıtımda **{', '.join(short)}** kritik bileşeninde hat duruşu oluşuyor; bu yüzden karar "
                        f"**Kriz Masası**'na gider. **{money(PF['unconstrained_cost'] - budget)}** ek bütçe, beklenen "
                        f"kaybı **{money(extra)}** azaltır." if short else ""))
        else:
            st.success("Tüm öneriler bütçe içinde.")
        st.dataframe(pd.DataFrame([{
            "Bileşen": f"{c} · {COMP_NAME[c]}", "Bütçe içi plan": alloc_short(PF["chosen"][c]),
            "Harcama": money(PF["chosen"][c]["total_cost"]),
            "Hat duruşu (gün)": num(PF["chosen"][c]["stockout_days"], 2),
            "Bütçe sınırsız olsaydı": f"{alloc_short(A[c]['recommended'])} · {money(A[c]['recommended']['total_cost'])}",
        } for c in COMP_IDS]), hide_index=True)
        cur = pd.DataFrame(PF["curve"], columns=["Harcama ($)", "Beklenen toplam kayıp ($)"])
        cur = cur[cur["Harcama ($)"] <= max(PF["unconstrained_cost"], budget) * 1.05]
        st.line_chart(cur, x="Harcama ($)", y="Beklenen toplam kayıp ($)", color="#12908f", height=240)
        st.caption("Her harcama düzeyinde ulaşılabilecek en düşük beklenen kayıp (satın alma + hat duruşu). "
                   "Eğrinin düzleştiği yerde ek bütçenin getirisi azalır.")
    else:
        st.error("Bu bütçeyle uygun bir dağıtım bulunamadı.")

with tabs[1]:
    ap = POLICY["approval"]
    st.markdown("**Kim neye karar verir?**")
    st.dataframe(pd.DataFrame([
        ["🟢 Otonom", f"≤ {money(rules['auto_approve_budget_limit'])}",
         f"Risk ≤ {num(rules['max_acceptable_risk_for_auto'], 2)}, en ucuza göre en fazla %{num(rules['max_budget_overrun_percent_for_auto'], 0)} pahalı, hat duruşu yok",
         "Sistem", "Anında", f"{ap['override_undo_window_minutes']} dk içinde geri alınabilir"],
        ["🟠 Yönetici", f"{money(rules['auto_approve_budget_limit'] + 1)} – {money(rules['manager_approve_budget_limit'])}",
         f"Risk {num(rules['max_acceptable_risk_for_auto'], 2)}–{num(ap['crisis_risk_threshold'], 2)} veya maliyet primi aşımı",
         "Tedarik / Operasyon Yöneticisi", f"{ap['sla_minutes']['1']} dk", "Gerekçe zorunlu"],
        ["🔴 Kriz Masası", f"> {money(rules['manager_approve_budget_limit'])}",
         f"Risk > {num(ap['crisis_risk_threshold'], 2)} veya kritik bileşende hat duruşu",
         "Kriz Masası / Üst Komuta", f"{ap['sla_minutes']['2']} dk", "Çift onay"],
    ], columns=["Seviye", "Tutar", "Ek koşul", "Karar veren", "Süre", "Denetim"]), hide_index=True)
    st.caption("Birden fazla koşul tetiklenirse en yüksek seviye geçerlidir. Kuralların kod karşılığı (R1–R8): Teknik ayrıntı.")

    st.markdown("**Süreç: eskiden → Relay ile**")
    edge = 'edge [color="#8a96a3", fontcolor="#8a96a3", fontname="Helvetica", fontsize=10];'
    g1, g2 = st.columns(2)
    with g1:
        st.caption(f"Eskiden · ortalama {POLICY['modeling']['as_is_decision_hours']:.0f} saat")
        st.graphviz_chart('digraph { bgcolor="transparent"; rankdir=TB; ' + edge +
                          ' node [shape=box, style="rounded,filled", fillcolor="#f6d5d1", color="#c0392b", fontcolor="#2b1210", fontname="Helvetica", fontsize=11];'
                          ' A [label="Stok düşüşü fark edilir"]; B [label="E-posta / telefonla teyit"];'
                          ' C [label="Excel ile teklif toplama"]; D [label="Çok katmanlı imza"];'
                          ' E [label="Satın alma emri"]; A -> B -> C -> D -> E; }')
    with g2:
        st.caption("Relay KDS ile · hedef 15 dakikanın altı")
        st.graphviz_chart('digraph { bgcolor="transparent"; rankdir=TB; ' + edge +
                          ' node [shape=box, style="rounded,filled", fillcolor="#cdeeea", color="#12908f", fontcolor="#0b2a3c", fontname="Helvetica", fontsize=11];'
                          ' A [label="Anlık darboğaz tespiti"]; B [label="4 alternatif plan + risk"];'
                          ' C [label="Yetki kontrolü", shape=diamond, fillcolor="#fbe7bf", color="#c27300"];'
                          ' D [label="Otonom sipariş", fillcolor="#cfeedd", color="#1e8e5a"];'
                          ' E [label="Yönetici tek tık", fillcolor="#fbe7bf", color="#c27300"];'
                          ' F [label="Kriz Masası", fillcolor="#f6d5d1", color="#c0392b"];'
                          ' A -> B -> C; C -> D; C -> E; C -> F; }')
    st.markdown("**Performans göstergeleri (canlı)**")
    kpis = E.compute_kpis(DATA, POLICY, A, st.session_state.audit)
    st.dataframe(pd.DataFrame(kpis)[["KPI", "Değer", "Hedef", "Durum", "Formül"]], hide_index=True)

with tabs[2]:
    c_run, c_note = st.columns([1, 2])
    if c_run.button("▶ Karar turunu çalıştır", key="cycle"):
        for c in DATA["components"]:
            r = A[c["id"]]["recommended"]
            if r["quantity"] == 0:
                continue
            if r["approval"]["level"] == 0:
                log("OTONOM UYGULANDI", c["id"], r, r["label"], "Sistem (Relay KDS)")
            else:
                log("ONAY BEKLİYOR", c["id"], r, r["label"], LEVEL_TEXT[r["approval"]["level"]])
        st.success("Otonom kararlar uygulandı, diğerleri ilgili onaya gönderildi.")
    c_note.caption("Tüm bileşenleri yetki matrisine göre işler: otonom olanlar uygulanır, diğerleri onay kuyruğuna düşer.")
    autos = [i for i, e in enumerate(st.session_state.audit) if e["Aksiyon"] == "OTONOM UYGULANDI"]
    if autos:
        with st.expander("Otonom bir kararı geri al"):
            window = POLICY["approval"]["override_undo_window_minutes"]
            idx = st.selectbox("Karar", autos[::-1], key="undo_idx",
                               format_func=lambda i: f"{st.session_state.audit[i]['Zaman']} · "
                                                     f"{st.session_state.audit[i]['Bileşen']} · {st.session_state.audit[i]['Tahsis']}")
            undo_reason = st.text_input("Gerekçe (zorunlu)", key="undo_reason")
            undo_who = st.text_input("Geri alan yönetici", key="undo_who")
            if st.button("Geri al", key="undo_go"):
                e0 = st.session_state.audit[idx]
                age = (dt.datetime.now() - dt.datetime.strptime(e0["Zaman"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60
                if age > window:
                    st.error(f"{window} dakikalık geri alma süresi doldu; Kriz Masası kaydı gerekir.")
                elif not undo_reason.strip() or not undo_who.strip():
                    st.error("Gerekçe ve yönetici adı gerekli.")
                else:
                    st.session_state.audit.append({**e0, "Zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                                   "Aksiyon": "GERİ ALINDI", "Rol / Onaylayan": undo_who.strip(),
                                                   "Gerekçe": undo_reason.strip()})
                    st.success("Geri alındı ve kayda geçti.")
    if st.session_state.audit:
        audit_df = pd.DataFrame(st.session_state.audit)
        st.dataframe(audit_df.iloc[::-1], hide_index=True)
        st.download_button("Kaydı indir (CSV)", audit_df.to_csv(index=False).encode("utf-8-sig"),
                           file_name="relay_kds_karar_kaydi.csv", mime="text/csv")
    else:
        st.info("Henüz kayıt yok.")

with tabs[3]:
    st.caption("Bu bölüm teknik ekip ve jüri soruları içindir. Tüm hesaplar karar motorunda arka planda yapılır.")
    with st.expander(f"Plan kıyaslaması · {sel}", expanded=True):
        st.dataframe(pd.DataFrame([{
            "Plan": E.PLAN_LABELS[k], "Tahsis": alloc_short(plans[k]), "Satın alma": money(plans[k]["total_cost"]),
            "Hat duruşu (gün)": num(plans[k]["stockout_days"], 2),
            "Beklenen duruş (gün)": num(plans[k]["expected_stockout_days"], 3),
            "Duruş olasılığı": f"%{num(plans[k]['stockout_probability'] * 100)}",
            "Beklenen toplam etki": money(plans[k]["expected_impact"]),
            "Son teslim (gün)": num(plans[k]["completion_day"], 0), "Azami risk": num(plans[k]["max_risk"], 2),
            "Maliyet primi": f"%{num(plans[k]['cost_premium_pct'])}",
            "Yetki": LEVEL_TEXT[plans[k]["approval"]["level"]] if plans[k]["quantity"] > 0 else "—",
        } for k in E.PLAN_KEYS]), hide_index=True)
        for k in E.PLAN_KEYS:
            st.caption(f"**{E.PLAN_LABELS[k]}:** {E.PLAN_DESCRIPTIONS[k]}")
        for n in an["notes"]:
            st.caption("🔬 " + n)
    with st.expander(f"Yetki kuralı kontrolü (R1–R8) · {sel}"):
        st.dataframe(pd.DataFrame(rec["approval"]["checks"])[["Kod", "Kural", "Plan değeri", "Sınır", "Sonuç"]],
                     hide_index=True)
    with st.expander("Tüm bileşenler · ayrıntılı tablo"):
        st.dataframe(pd.DataFrame([{
            "ID": c, "Stok": A[c]["component"]["current_stock"], "Tüketim/gün": A[c]["component"]["daily_consumption"],
            "Stok ömrü (gün)": round(A[c]["metrics"]["days_of_supply"], 2),
            "Güvenlik stoğuna (gün)": round(A[c]["metrics"]["days_to_safety_stock"], 2),
            "Hedef ihtiyaç": A[c]["metrics"]["target_replenishment_qty"],
            "Aktif kapasite": A[c]["metrics"]["active_capacity"],
            "Beklenen duruş (gün)": round(A[c]["recommended"]["expected_stockout_days"], 3),
            "Kriz primi (%)": round(A[c]["recommended"]["crisis_premium_pct"], 1),
        } for c in COMP_IDS]), hide_index=True)
    with st.expander(f"Tedarikçi seçenekleri · {sel}"):
        dos = metrics["days_of_supply"]
        st.dataframe(pd.DataFrame([{
            "Tedarikçi": f"{s.supplier_id} · {s.supplier_name}", "Rota": ROUTE_TR.get(s.route_mode, s.route_mode),
            "Durum": "Aktif" if s.status == "ACTIVE" else "Kesintide", "Birim fiyat": money(s.unit_cost),
            "Sabit nakliye": money(s.fixed_cost), "Kapasite": s.max_capacity, "Teslim (gün)": s.lead_time_days,
            "Stok bitmeden yetişir mi?": "Evet" if s.arrival <= dos + 1e-9 else f"Hayır ({num(s.arrival - dos, 2)} gün geç)",
            "Güvenilirlik": f"%{s.reliability * 100:.0f}", "Rota riski": num(s.route_risk, 2),
        } for s in an["supplier_options"]]), hide_index=True)
    with st.expander("Tedarikçi parametrelerini değiştir (What-If)"):
        for s in BASE["suppliers"]:
            sid = s["id"]
            st.markdown(f"**{sid} · {s['name']}** · {ROUTE_TR.get(s['route_mode'], s['route_mode'])}")
            a1, a2, a3, a4 = st.columns(4)
            a1.selectbox("Durum", ["ACTIVE", "DISRUPTED"], key=f"s_status_{sid}",
                         format_func=lambda x: "Aktif" if x == "ACTIVE" else "Kesintide")
            a2.number_input("Teslim (gün)", min_value=0, max_value=120, step=1, key=f"s_lead_{sid}")
            a3.number_input("Rota riski", min_value=0.0, max_value=1.0, step=0.01, format="%.2f", key=f"s_risk_{sid}")
            a4.number_input("Sabit nakliye ($)", min_value=0, max_value=1_000_000, step=100, key=f"s_fixed_{sid}")
            for cid in s.get("capabilities", {}):
                b1, b2, b3 = st.columns([1.2, 1, 1])
                b1.caption(f"{cid} · {COMP_NAME[cid]}")
                b2.number_input("Kapasite", min_value=0, max_value=10000, step=1, key=f"k_cap_{sid}_{cid}")
                b3.number_input("Birim fiyat ($)", min_value=1, max_value=10_000_000, step=10, key=f"k_unit_{sid}_{cid}")
    with st.expander("Veri doğrulama ve indirmeler"):
        st.dataframe(pd.DataFrame(E.validate_scenario(BASE)), hide_index=True)
        enriched = E.enrich_scenario(DATA, POLICY, A)
        d1, d2 = st.columns(2)
        d1.download_button("Zenginleştirilmiş analiz (JSON)", json.dumps(enriched, ensure_ascii=False, indent=2).encode("utf-8"),
                           file_name="relay_kds_zenginlestirilmis.json", mime="application/json")
        d2.download_button("Çalışan senaryo (JSON)", json.dumps(DATA, ensure_ascii=False, indent=2).encode("utf-8"),
                           file_name="relay_kds_whatif_senaryo.json", mime="application/json")
    with st.expander("Model özeti"):
        st.markdown(r"""
- **Stok eğrisi:** $I(t) = S - d\,t + \sum_{t_i \le t} q_i$; hat duruşu = $[0,H]$ içinde $I(t)<0$ olan süre (kesin, analitik).
- **Hedef ihtiyaç:** $\lceil H\cdot d - S\rceil$ · **Satın alma:** $\sum (q_i c_i + F_i[q_i>0])$ · **Ceza:** duruş günü × günlük ceza.
- **Risk:** her sevkiyat rota riski olasılığıyla zamanında gelmez; $2^k$ senaryonun tamamı hesaplanır.
- **Planlar:** dinamik programlama ve tüm tahsislerin taranması → kesin optimum. **Portföy:** Pareto cepheleri → bütçe altında kesin optimum.
- **Doğrulama:** `tests/` altında 630 otomatik test, binlerce rastgele senaryoda kaba-kuvvet karşılaştırması.
""")

st.divider()
st.caption(f"{TEAM.get('product_name', 'Relay KDS')} · {TEAM.get('event', '')} · Karar destek prototipidir, gerçek satın alma "
           "emri oluşturmaz. Tüm sonuçlar ham veriden anlık hesaplanır.")
