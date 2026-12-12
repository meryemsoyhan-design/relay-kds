"""Relay KDS v3 — yönetici arayüzü (Senaryo 1).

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

ASSETS = BASE_DIR / "assets"
LOGO_PATH = ASSETS / "relay_logo.png"
ICON_PATH = ASSETS / "relay_icon.png"


def _b64(path: Path) -> str:
    import base64
    return base64.b64encode(path.read_bytes()).decode() if path.exists() else ""


LOGO_B64 = _b64(LOGO_PATH)

st.set_page_config(
    page_title=f"{TEAM.get('product_name', 'Relay KDS')} · Kriz Tedarik Karar Destek",
    page_icon=str(ICON_PATH) if ICON_PATH.exists() else "◆",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Görünüm. Kural: renkli her öğe kendi zemin ve yazı rengini birlikte taşır;
# renksiz öğelerde yazı rengi temadan gelir. Böylece açık, koyu ve sistem
# temalarının hepsinde okunur kalır.
# ---------------------------------------------------------------------------
st.markdown("""
<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@500;600;700;800;900&display=swap');
  .stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp td, .stApp th,
  div[data-testid="stMarkdownContainer"], .stApp button p, .rk { font-family: 'Inter', 'Segoe UI', system-ui, sans-serif; }
  div[data-testid="stMarkdownContainer"] p, div[data-testid="stMarkdownContainer"] li, .stApp label p { font-weight: 600; }
  .stApp h1, .stApp h2, .stApp h3, .stApp h4 { font-weight: 800 !important; letter-spacing: -.01em; }
  .block-container { padding-top: 1.1rem; max-width: 1360px; }

  /* Başlık kartı (kendi renkleri) */
  .rk-hero { background: linear-gradient(115deg, #ffffff 0%, #f4f7ff 50%, #e3e9fb 100%); border: 1px solid #d5ddf5;
             border-radius: 22px; padding: 16px 26px; display: flex; align-items: center; gap: 22px;
             box-shadow: 0 8px 28px rgba(36, 51, 107, .10); margin-bottom: 12px; }
  .rk-hero img { height: 78px; width: auto; }
  .rk-hero-main { flex: 1; }
  .rk-kicker { color: #6a7bb6; font-size: .72rem; font-weight: 800; letter-spacing: .14em; text-transform: uppercase; }
  .rk-title { color: #1d2a5c; font-size: 2.15rem; font-weight: 900; line-height: 1.05; letter-spacing: -.02em; }
  .rk-title span { color: #5b74c9; }
  .rk-subtitle { color: #45547d; font-size: .95rem; font-weight: 600; margin-top: 3px; }
  .rk-team { text-align: right; }
  .rk-team-name { color: #1d2a5c; font-weight: 800; font-size: .85rem; margin-bottom: 6px; }
  .rk-member { display: inline-block; background: #ffffff; border: 1px solid #d5ddf5; color: #2b3a6e; border-radius: 999px;
               padding: 3px 10px; margin: 2px 0 2px 4px; font-size: .74rem; font-weight: 700; }

  .rk-crisis { background: #fff3df; border-left: 6px solid #e07b00; color: #5a3500; border-radius: 12px;
               padding: 10px 16px; font-weight: 700; font-size: .92rem; margin-bottom: 12px; }
  .rk-crisis b { color: #3d2400; }

  /* Gösterge kutuları (kendi renkleri) */
  .rk-tiles { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 4px 0 14px 0; }
  .rk-tile { border-radius: 16px; padding: 14px 16px; }
  .rk-tile .lbl { font-size: .74rem; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; opacity: .85; }
  .rk-tile .val { font-size: 1.7rem; font-weight: 900; line-height: 1.15; margin-top: 4px; }
  .rk-tile .sub { font-size: .82rem; font-weight: 700; margin-top: 2px; opacity: .9; }
  .t-red { background: #fde8e6; color: #8c1d18; border: 1px solid #f5c2bd; }
  .t-yel { background: #fff6d6; color: #6b4e00; border: 1px solid #f3dd8a; }
  .t-grn { background: #e3f5eb; color: #135d36; border: 1px solid #b6e2c8; }
  .t-blu { background: #e9eefc; color: #23336d; border: 1px solid #c9d4f5; }

  /* Karar listesi satırı */
  .rk-row { display: grid; grid-template-columns: 2.2fr 1.1fr 3fr 1.3fr; gap: 14px; align-items: center;
            background: rgba(128, 128, 140, .07); border: 1px solid rgba(128, 128, 140, .22); border-radius: 16px;
            padding: 14px 18px; margin-bottom: 10px; }
  .rk-code { font-size: 1.45rem; font-weight: 900; letter-spacing: -.01em; line-height: 1.1; }
  .rk-name { font-size: .9rem; font-weight: 700; opacity: .8; margin: 2px 0 6px 0; }
  .rk-chip { display: inline-block; border-radius: 999px; padding: 3px 10px; font-size: .72rem; font-weight: 800;
             letter-spacing: .03em; margin: 2px 4px 2px 0; white-space: nowrap; }
  .rk-day { display: inline-block; border-radius: 12px; padding: 6px 12px; font-size: 1.15rem; font-weight: 900; }
  .rk-dsub { font-size: .78rem; font-weight: 700; opacity: .75; margin-top: 4px; }
  .rk-ship { display: inline-block; border-radius: 10px; padding: 4px 10px; margin: 2px 6px 3px 0; font-size: .84rem; font-weight: 800; }
  .rk-meta { font-size: .8rem; font-weight: 700; opacity: .8; margin-top: 4px; }
  .rk-badge { display: inline-block; border-radius: 12px; padding: 8px 14px; font-weight: 900; font-size: .9rem; color: #fff; }
  .rk-was { font-size: .74rem; font-weight: 700; opacity: .7; margin-top: 4px; }

  /* Ayrıntı başlığı */
  .rk-dhead { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin: 4px 0 10px 0; }
  .rk-dcode { font-size: 2rem; font-weight: 900; line-height: 1; }
  .rk-dname { font-size: 1rem; font-weight: 700; opacity: .8; margin: 4px 0 6px 0; }

  /* Tablolar (kendi renkleri) */
  .rk-table { width: 100%; border-collapse: separate; border-spacing: 0 6px; }
  .rk-table th { font-size: .72rem; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; opacity: .7; text-align: left; padding: 0 10px; }
  .rk-table td { background: #f4f6fc; color: #1d2a5c; font-weight: 700; font-size: .9rem; padding: 10px; }
  .rk-table td:first-child { border-radius: 10px 0 0 10px; } .rk-table td:last-child { border-radius: 0 10px 10px 0; }
  .rk-table tr.total td { background: #1d2a5c; color: #ffffff; font-weight: 900; }
  .rk-table td.win { background: #e3f5eb; color: #135d36; } .rk-table td.lose { background: #fde8e6; color: #8c1d18; }
  .rk-rank { display: inline-block; width: 26px; height: 26px; border-radius: 50%; background: #5b74c9; color: #fff;
             text-align: center; line-height: 26px; font-weight: 900; }

  /* Zaman çizelgesi */
  .rk-tl { position: relative; height: 128px; margin: 8px 6px 4px 6px; }
  .rk-tl .bar { position: absolute; top: 38px; left: 0; right: 0; height: 12px; border-radius: 6px; }
  .rk-tl .mk { position: absolute; top: 18px; transform: translateX(-50%); text-align: center; font-size: .72rem; font-weight: 800; white-space: nowrap; }
  .rk-tl .mk .pin { width: 4px; height: 34px; margin: 0 auto; border-radius: 2px; }
  .rk-tl .lab { position: absolute; transform: translateX(-50%); font-size: .72rem; font-weight: 800; white-space: nowrap;
                border-radius: 8px; padding: 2px 7px; }
  .rk-tl .tick { position: absolute; top: 54px; transform: translateX(-50%); font-size: .68rem; font-weight: 700; opacity: .6; }

  /* Yetki kontrol listesi */
  .rk-rule { border-radius: 12px; padding: 9px 12px; margin-bottom: 6px; font-size: .86rem; font-weight: 700; }
  .rk-rule .rv { font-weight: 900; }
  .rk-rule .rc { float: right; font-size: .72rem; font-weight: 900; letter-spacing: .04em; }
  .r-ok { background: #e3f5eb; color: #135d36; border-left: 6px solid #1e8e5a; }
  .r-bad { background: #fde8e6; color: #8c1d18; border-left: 6px solid #d93025; }
  .r-na { background: #eef0f4; color: #556070; border-left: 6px solid #9aa3b2; }
  .rk-big { border-radius: 16px; padding: 16px 18px; color: #fff; margin-bottom: 10px; }
  .rk-big b { font-size: 1.35rem; font-weight: 900; } .rk-big div { font-size: .88rem; font-weight: 700; opacity: .95; margin-top: 3px; }
  .rk-side-logo { background: #ffffff; border-radius: 14px; padding: 10px 12px; text-align: center; margin-bottom: 6px; }
  .rk-side-logo img { height: 48px; }
  .rk-side-logo div { color: #1d2a5c; font-weight: 900; font-size: 1rem; letter-spacing: .04em; }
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
    analyses = E.analyze_all(data, policy, with_portfolio=True)
    return analyses, E.optimize_portfolio(data, policy, analyses)


def run(data: dict, policy: dict) -> tuple[dict, dict]:
    try:
        return compute(json.dumps([data, policy], sort_keys=True, ensure_ascii=False))
    except E.InputError as ex:
        st.error("Girilen değerler mantıksal kısıtlarla çelişiyor; sistem yanlış hesap yapmak yerine durdu:")
        for m in ex.errors:
            st.markdown("• " + m)
        st.stop()


PRESETS = {p["id"]: p for p in BASE.get("stress_test_presets", [])}


def preset_state(path: str, value) -> tuple[str, object]:
    """Organizatör JSON'undaki stres testi yolunu ekran girdisine çevirir (değer JSON'dan gelir)."""
    head, *rest = path.split(".")
    if head.startswith("CMP-") and rest == ["daily_consumption"]:
        return f"c_cons_{head}", float(value)
    if head.startswith("CMP-") and rest == ["current_stock"]:
        return f"c_stock_{head}", int(value)
    if head.startswith("CMP-") and rest == ["target_coverage_days"]:
        return f"c_cov_{head}", int(value)
    if head.startswith("SUP-") and rest == ["lead_time_days"]:
        return f"s_lead_{head}", int(value)
    if head.startswith("SUP-") and rest == ["route_disruption_risk"]:
        return f"s_risk_{head}", float(value)
    if head.startswith("SUP-") and rest == ["status"]:
        return f"s_status_{head}", str(value)
    if head.startswith("SUP-") and len(rest) == 3 and rest[0] == "capabilities":
        return (f"k_cap_{head}_{rest[1]}", int(value)) if rest[2] == "max_capacity" else (f"k_unit_{head}_{rest[1]}", int(value))
    if head == "governance_rules":
        key = {"auto_approve_budget_limit": "g_auto", "manager_approve_budget_limit": "g_mgr",
               "total_emergency_budget_usd": "g_budget", "max_acceptable_risk_for_auto": "g_risk",
               "max_budget_overrun_percent_for_auto": "g_prem"}[rest[0]]
        return key, (float(value) if key in ("g_risk", "g_prem") else int(value))
    raise KeyError(f"Desteklenmeyen stres testi alanı: {path}")


def preset_focus(preset: dict) -> str | None:
    for path in preset["changes"]:
        for token in path.split("."):
            if token.startswith("CMP-"):
                return token
    return None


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


# Stok günü renk kuralı (yönetici paleti): < 5 kırmızı · 5–7 (dahil) sarı · > 7 yeşil
DAY_RED, DAY_YELLOW = 5.0, 7.0
PAL = {"red": ("#d93025", "#ffffff"), "yel": ("#f2b705", "#3a2a00"), "grn": ("#1e8e5a", "#ffffff"),
       "blue": ("#5b74c9", "#ffffff"), "grey": ("#6b7785", "#ffffff"), "orange": ("#e8710a", "#ffffff")}
LEVEL_BG = {0: "#1e8e5a", 1: "#d98a00", 2: "#c0392b"}
CRIT_STYLE = {"CRITICAL": ("#8c1d18", "#ffffff", "KRİTİK ÖNEM"), "HIGH": ("#e8710a", "#ffffff", "YÜKSEK ÖNEM"),
              "MEDIUM": ("#5b74c9", "#ffffff", "ORTA ÖNEM"), "LOW": ("#6b7785", "#ffffff", "DÜŞÜK ÖNEM")}
STATUS_STYLE = {"KRİTİK": ("#d93025", "#ffffff", "STOK KRİTİK"), "UYARI": ("#f2b705", "#3a2a00", "STOK UYARI"),
                "NORMAL": ("#1e8e5a", "#ffffff", "STOK NORMAL")}
ROUTE_ICON = {"AIR": "✈️", "ROAD": "🚚", "SEA": "🚢", "MULTIMODAL": "🚆"}
ROUTE_STYLE = {"AIR": ("#dbe8ff", "#16367a"), "ROAD": ("#ddf3e6", "#14522f"), "SEA": ("#e6e1f7", "#3b2a7a"),
               "MULTIMODAL": ("#fbe6d4", "#7a3a0c")}


def day_key(days: float) -> str:
    if days < DAY_RED - 1e-9:
        return "red"
    if days <= DAY_YELLOW + 1e-9:
        return "yel"
    return "grn"


def chip(bg: str, fg: str, text: str) -> str:
    return f'<span class="rk-chip" style="background:{bg};color:{fg}">{text}</span>'


def risk_key(r: float) -> str:
    return "grn" if r <= rules["max_acceptable_risk_for_auto"] + 1e-9 else (
        "yel" if r <= POLICY["approval"]["crisis_risk_threshold"] + 1e-9 else "red")


def ship_chips(plan: dict) -> str:
    if not plan["allocations"]:
        return '<span class="rk-meta">Sipariş yok</span>'
    out = []
    for l in plan["allocations"]:
        bg, fg = ROUTE_STYLE.get(l["route_mode"], ("#eef0f4", "#333"))
        out.append(f'<span class="rk-ship" style="background:{bg};color:{fg}">{ROUTE_ICON.get(l["route_mode"], "📦")} '
                   f'{l["quantity"]} adet · {ROUTE_TR.get(l["route_mode"], l["route_mode"])}</span>')
    return "".join(out)


def alloc_friendly(plan: dict) -> str:
    if not plan["allocations"]:
        return "Sipariş yok"
    return " + ".join(f"{l['quantity']} adet {ROUTE_TR.get(l['route_mode'], l['route_mode'])} ({l['supplier_id']})"
                      for l in plan["allocations"])


def level_badge(plan: dict) -> str:
    if plan["quantity"] == 0:
        return f'<span class="rk-badge" style="background:{PAL["grey"][0]}">Sipariş gerekmiyor</span>'
    lvl = plan["approval"]["level"]
    return f'<span class="rk-badge" style="background:{LEVEL_BG[lvl]}">{LEVEL_TEXT[lvl]}</span>'


def rule_rows(plan: dict, ctx) -> str:
    """Yetki kontrolü: her ölçüt tek satır. Sınır içindeyse yeşil, aşılmışsa kırmızı.

    Tutar (R1–R3) ve tedarikçi riski (R4–R5) birleşik gösterilir: satır, kararı belirleyen sınırı yazar.
    """
    ap = POLICY["approval"]
    chk = {c["Kod"]: c for c in plan["approval"]["checks"]}
    rows = []

    def row(label, value, ok, limit_txt, fail_level=None, na=False):
        if na:
            cls, tail = "r-na", "UYGULANMAZ"
        elif ok:
            cls, tail = "r-ok", "✔ GÜVENDE"
        else:
            cls, tail = "r-bad", f"✖ AŞILDI → {LEVEL_TEXT[fail_level].upper()}"
        rows.append(f'<div class="rk-rule {cls}"><span class="rc">{tail}</span>{label}: <span class="rv">{value}</span>'
                    f' &nbsp;·&nbsp; {limit_txt}</div>')

    cost = money(plan["total_cost"])
    if not chk["R3"]["ok"]:
        row("Sipariş tutarı", cost, False, f"acil bütçe {money(rules['total_emergency_budget_usd'])}", 2)
    elif not chk["R2"]["ok"]:
        row("Sipariş tutarı", cost, False, f"yönetici limiti {money(rules['manager_approve_budget_limit'])}", 2)
    elif not chk["R1"]["ok"]:
        row("Sipariş tutarı", cost, False, f"otonom limit {money(rules['auto_approve_budget_limit'])}", 1)
    else:
        row("Sipariş tutarı", cost, True, f"otonom limit {money(rules['auto_approve_budget_limit'])}")

    na = chk["R4"]["Sonuç"].startswith("—")
    risk = num(plan["max_risk"], 2)
    if not chk["R5"]["ok"]:
        row("En riskli tedarikçi", risk, False, f"Kriz Masası eşiği {num(ap['crisis_risk_threshold'], 2)}", 2)
    elif not chk["R4"]["ok"]:
        row("En riskli tedarikçi", risk, False, f"otonom sınır {num(rules['max_acceptable_risk_for_auto'], 2)}", 1)
    else:
        row("En riskli tedarikçi", risk, True, f"otonom sınır {num(rules['max_acceptable_risk_for_auto'], 2)}", na=na)

    c = chk["R6"]
    row("En ucuz plana göre fark", f"%{num(plan['cost_premium_pct'])}", c["ok"],
        f"sınır %{num(rules['max_budget_overrun_percent_for_auto'], 0)}", c["fail_level"], na=c["Sonuç"].startswith("—"))
    c = chk["R7"]
    row("Karşılanamayan miktar", f"{plan['unfilled_qty']} adet", c["ok"], "sınır 0 adet", c["fail_level"])
    c = chk["R8"]
    row("Hat duruşu", f"{num(plan['stockout_days'], 1)} gün", c["ok"], "sınır 0 gün", c["fail_level"])
    c = chk["R9"]
    crit_tr = {"CRITICAL": "kritik önem", "HIGH": "yüksek önem", "MEDIUM": "orta önem", "LOW": "düşük önem"}[ctx.criticality]
    stat_tr = {"KRİTİK": "stok kritik", "UYARI": "stok uyarıda", "NORMAL": "stok normal"}[ctx.status]
    row("Önem · stok", f"{crit_tr} · {stat_tr}", c["ok"],
        "kritik/yüksek önemli bileşende stok acil olmamalı", c["fail_level"], na=c["Sonuç"].startswith("—"))
    return "".join(rows)


def tile(cls: str, label: str, value: str, sub: str = "", style: str = "") -> str:
    return (f'<div class="rk-tile {cls}" style="{style}"><div class="lbl">{label}</div><div class="val">{value}</div>'
            f'<div class="sub">{sub}</div></div>')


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
            "R4": f"Plandaki en riskli tedarikçinin riski {num(plan['max_risk'], 3)} (otonom sınır {num(rules['max_acceptable_risk_for_auto'], 2)}).",
            "R5": f"Plandaki en riskli tedarikçinin riski {num(plan['max_risk'], 3)}, Kriz Masası eşiğinin ({num(POLICY['approval']['crisis_risk_threshold'], 2)}) üstünde.",
            "R6": f"En ucuz seçeneğe göre %{num(plan['cost_premium_pct'])} pahalı (otonom sınır %{num(rules['max_budget_overrun_percent_for_auto'], 0)}).",
            "R7": f"İhtiyacın {plan['unfilled_qty']} adedi mevcut kapasiteyle karşılanamıyor.",
            "R8": f"Bu planla bile {num(plan['stockout_days'], 2)} gün hat duruşu oluşuyor.",
            "R9": f"Bileşenin önemi ve stok durumu ({c['Plan değeri']}) otonomiye uygun değil: önemli bir bileşende "
                  f"acil durumdaki sipariş insan onayı ister.",
        }[code]
        out.append(text)
    return out or ["Tutar, tedarikçi riski, maliyet sapması ve bileşenin önem/aciliyet durumu otonom sınırların içinde; hat duruşu yok."]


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
    if LOGO_B64:
        st.markdown(f'<div class="rk-side-logo rk"><img src="data:image/png;base64,{LOGO_B64}"><div>RELAY KDS</div></div>',
                    unsafe_allow_html=True)
    else:
        st.markdown(f"### {TEAM.get('product_name', 'Relay KDS')}")
    st.caption("Senaryoyu değiştirin; tüm kararlar anında yeniden hesaplanır.")

    st.markdown("**Hazır stres testleri**")
    for pid, preset in PRESETS.items():
        if st.button(f"{pid} · {preset['name']}", key=f"preset_{pid}"):
            reset_inputs()
            desc = []
            for path, value in preset["changes"].items():
                key, val = preset_state(path, value)
                old = st.session_state[key]
                st.session_state[key] = val
                desc.append(f"{path}: {old:g} → {val:g}" if isinstance(val, (int, float)) else f"{path}: {old} → {val}")
            focus = preset_focus(preset)
            if focus is None:   # eşik testleri: kuralları değişecek ilk siparişli bileşen (otonom limitine en yakın)
                d_now, p_now = build_scenario()
                A_now = E.analyze_all(d_now, p_now)
                focus = min(COMP_IDS, key=lambda c: abs(A_now[c]["recommended"]["total_cost"]
                                                         - d_now["governance_rules"]["auto_approve_budget_limit"]))
            st.session_state.sel = focus
            st.session_state.active_tests = [f"{pid} · {preset['name']} — " + "; ".join(desc)]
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
# Otonom yürütme (YBS Seviye 0: "otomatik aksiyon alır ve loglar").
# Kullanıcı tıklaması beklenmez. Aynı karar yalnızca bir kez uygulanır; veri değişip
# öneri değişirse sistem yeniden planlar ve yeni kararı yine kendisi uygular.
# Seviye 1/2 kararları onay kuyruğuna bir kez yazılır.
# ---------------------------------------------------------------------------
st.session_state.setdefault("auto_done", {})     # bileşen → {"sig", "idx", "undone"}
st.session_state.setdefault("queued", {})        # bileşen → imza


def decision_sig(plan: dict) -> tuple:
    return (alloc_short(plan), round(plan["total_cost"], 2), plan["approval"]["level"])


for _cid in COMP_IDS:
    _r = A[_cid]["recommended"]
    if _r["quantity"] == 0:
        continue
    _sig = decision_sig(_r)
    if _r["approval"]["level"] == 0:
        if st.session_state.auto_done.get(_cid, {}).get("sig") != _sig:
            log("OTONOM UYGULANDI", _cid, _r, _r["label"], "Sistem (Relay KDS)")
            st.session_state.auto_done[_cid] = {"sig": _sig, "idx": len(st.session_state.audit) - 1, "undone": False}
    elif st.session_state.queued.get(_cid) != _sig:
        log("ONAY BEKLİYOR", _cid, _r, _r["label"], LEVEL_TEXT[_r["approval"]["level"]])
        st.session_state.queued[_cid] = _sig


def undo_auto(cid: str, who: str, reason: str) -> str | None:
    """Otonom kararı geri alır; hata varsa mesaj döner."""
    info = st.session_state.auto_done.get(cid)
    if not info or info["undone"]:
        return "Geri alınacak otonom karar yok."
    entry = st.session_state.audit[info["idx"]]
    window = POLICY["approval"]["override_undo_window_minutes"]
    age = (dt.datetime.now() - dt.datetime.strptime(entry["Zaman"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60
    if age > window:
        return f"{window} dakikalık geri alma süresi doldu; işlem Kriz Masası kaydıyla yapılmalı."
    if not who.strip() or not reason.strip():
        return "Gerekçe ve yönetici adı zorunlu."
    st.session_state.audit.append({**entry, "Zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                   "Aksiyon": "GERİ ALINDI", "Rol / Onaylayan": who.strip(), "Gerekçe": reason.strip()})
    info["undone"] = True
    return None

# ---------------------------------------------------------------------------
# Başlık
# ---------------------------------------------------------------------------
members = "".join(f'<span class="rk-member">{m["name"]}</span>' for m in TEAM.get("members", []))
logo_html = f'<img src="data:image/png;base64,{LOGO_B64}" alt="Relay KDS">' if LOGO_B64 else ""
st.markdown(f"""
<div class="rk-hero rk">
  {logo_html}
  <div class="rk-hero-main">
    <div class="rk-kicker">{TEAM.get('event', '')}</div>
    <div class="rk-title">RELAY <span>KDS</span></div>
    <div class="rk-subtitle">{TEAM.get('product_long_name', '')}</div>
  </div>
  <div class="rk-team"><div class="rk-team-name">Takım {TEAM.get('team_name', '')}</div>{members}</div>
</div>
""", unsafe_allow_html=True)

ev = DATA["disruption_event"]
st.markdown(
    f'<div class="rk-crisis rk">⚠ AKTİF KRİZ · Liman kesintisi: deniz yolu ({", ".join(ev["affected_supplier_ids"])}) kapalı, '
    f'yoldaki sevkiyatlar <b>{ev["expected_delay_days"]} gün</b> gecikmeli · Durum tarihi <b>{tr_date(0)} 2026</b></div>',
    unsafe_allow_html=True)
for t in st.session_state.active_tests:
    st.info("🧪 " + t)

# ---------------------------------------------------------------------------
# 1) Yönetici özeti — renk kodlu kutular
# ---------------------------------------------------------------------------
order = sorted(COMP_IDS, key=lambda c: A[c]["metrics"]["days_of_supply"])
first = order[0]
rec_total = sum(A[c]["recommended"]["total_cost"] for c in COMP_IDS)
noact = sum(A[c]["metrics"]["no_order_penalty"] for c in COMP_IDS)
so_after = sum(1 for c in COMP_IDS if A[c]["recommended"]["stockout_days"] > 1e-6)
lv = [A[c]["recommended"]["approval"]["level"] for c in COMP_IDS if A[c]["recommended"]["quantity"] > 0]
budget = rules["total_emergency_budget_usd"]
red_n = sum(1 for c in COMP_IDS if day_key(A[c]["metrics"]["days_of_supply"]) == "red")
yel_n = sum(1 for c in COMP_IDS if day_key(A[c]["metrics"]["days_of_supply"]) == "yel")
dfirst = A[first]["metrics"]["days_of_supply"]
st.markdown('<div class="rk-tiles rk">'
            + tile({"red": "t-red", "yel": "t-yel", "grn": "t-grn"}[day_key(dfirst)], "İlk tükenen",
                   f"{first}", f"{num(dfirst)} gün · {tr_date(dfirst)} · 🔴 {red_n} · 🟡 {yel_n} bileşen")
            + tile("t-red", "Hiçbir şey yapılmazsa kayıp", money(noact), "hat duruşu cezası toplamı")
            + tile("t-red" if rec_total > budget else "t-grn", "Önerilen siparişler", money(rec_total),
                   (f"bütçeyi {money(rec_total - budget)} aşıyor" if rec_total > budget else f"bütçe içinde ({money(budget)})"))
            + tile("t-grn" if so_after == 0 else "t-red", "Relay ile hat duruşu", f"{so_after} bileşen",
                   f"{lv.count(0)} otonom · {lv.count(1)} yönetici · {lv.count(2)} kriz masası")
            + '</div>', unsafe_allow_html=True)

changes = []
for cid in COMP_IDS:
    r, r0 = A[cid]["recommended"], A0[cid]["recommended"]
    parts = []
    if alloc_short(r) != alloc_short(r0):
        parts.append(f"plan değişti → **{alloc_friendly(r)}** ({money(r0['total_cost'])} → {money(r['total_cost'])})")
    lv0, lv1 = r0["approval"]["level"], r["approval"]["level"]
    if lv0 != lv1:
        parts.append(f"yetki {LEVEL_TEXT[lv0]} → **{LEVEL_TEXT[lv1]}**")
    f0 = {c["Kod"] for c in r0["approval"]["checks"] if not c["ok"]}
    f1 = {c["Kod"] for c in r["approval"]["checks"] if not c["ok"]}
    if f1 - f0:
        parts.append("yeni aşılan kural: **" + ", ".join(sorted(f1 - f0)) + "**")
    if f0 - f1:
        parts.append("artık güvende: " + ", ".join(sorted(f0 - f1)))
    d_dos = A[cid]["metrics"]["days_of_supply"] - A0[cid]["metrics"]["days_of_supply"]
    if abs(d_dos) > 1e-9:
        parts.append(f"stok ömrü {num(A0[cid]['metrics']['days_of_supply'])} → **{num(A[cid]['metrics']['days_of_supply'])} gün**")
    if parts:
        changes.append(f"**{cid}** · " + " · ".join(parts))
    if not A[cid]["metrics"]["exact"]:
        st.warning(f"{cid}: arama uzayı çok büyük; bu girdide sonuç yaklaşıktır.")
if changes:
    with st.expander(f"🔄 Başlangıca göre değişenler ({len(changes)} bileşen)", expanded=True):
        for line in changes:
            st.markdown("• " + line)

# ---------------------------------------------------------------------------
# 2) Karar listesi — renk kodlu satırlar
# ---------------------------------------------------------------------------
st.markdown("### Kararlar · aciliyete göre")
rows_html = []
for cid in order:
    a = A[cid]
    m, r = a["metrics"], a["recommended"]
    r0 = A0[cid]["recommended"]
    dk = day_key(m["days_of_supply"])
    dbg, dfg = PAL[dk]
    cbg, cfg, ctext = CRIT_STYLE[m["criticality"]]
    sbg, sfg, stext = STATUS_STYLE[m["status"]]
    dur = ("✔ hat duruşu yok" if r["stockout_days"] < 1e-6 else f"⚠ {num(r['stockout_days'], 1)} gün duruş")
    prev = r0["approval"]["level"]
    was = (f'<div class="rk-was">önce: {LEVEL_TEXT[prev]}</div>'
           if r["quantity"] > 0 and r0["quantity"] > 0 and prev != r["approval"]["level"] else "")
    rows_html.append(f"""
<div class="rk-row rk" style="border-left:10px solid {dbg}">
  <div><div class="rk-code">{cid}</div><div class="rk-name">{COMP_NAME[cid]}</div>
       {chip(cbg, cfg, ctext)}{chip(sbg, sfg, stext)}</div>
  <div><span class="rk-day" style="background:{dbg};color:{dfg}">{num(m['days_of_supply'])} gün</span>
       <div class="rk-dsub">stok {tr_date(m['days_of_supply'])}'de biter</div></div>
  <div>{ship_chips(r)}<div class="rk-meta">{money(r['total_cost'])} · {dur} · duruş riski %{num(r['stockout_probability'] * 100, 0)}</div></div>
  <div>{level_badge(r)}{was}</div>
</div>""")
st.markdown("".join(rows_html), unsafe_allow_html=True)
st.caption("Sol şerit ve gün rengi: 5 günden az kırmızı · 5–7 gün sarı · 7 günden fazla yeşil.")

# ---------------------------------------------------------------------------
# 3) Karar ayrıntısı
# ---------------------------------------------------------------------------
st.markdown("### Karar ayrıntısı")
st.radio("Bileşen", COMP_IDS, key="sel", horizontal=True, label_visibility="collapsed",
         format_func=lambda c: f"{c} · {COMP_NAME[c].split()[0]}")
sel = st.session_state.sel
an, an0 = A[sel], A0[sel]
metrics, plans, rec = an["metrics"], an["plans"], an["recommended"]
eco = plans["economic"]
lvl = rec["approval"]["level"]
ctx = an["context"]
dk = day_key(metrics["days_of_supply"])
cbg, cfg, ctext = CRIT_STYLE[metrics["criticality"]]
sbg, sfg, stext = STATUS_STYLE[metrics["status"]]

st.markdown(f"""
<div class="rk-dhead rk"><div>
  <div class="rk-dcode">{sel}</div><div class="rk-dname">{COMP_NAME[sel]}</div>
  {chip(cbg, cfg, ctext)}{chip(sbg, sfg, stext)}
</div><div>{level_badge(rec)}</div></div>
""", unsafe_allow_html=True)

dbg, dfg = PAL[dk]
plan_ok = rec["stockout_days"] < 1e-6
st.markdown('<div class="rk-tiles rk">'
            + tile("", "Stok biter", f"{num(metrics['days_of_supply'])} gün", f"{tr_date(metrics['days_of_supply'])} · "
                   f"günde {num(ctx.daily, 1)} adet tüketim", style=f"background:{dbg};color:{dfg}")
            + tile("t-red", "Hiçbir şey yapılmazsa duruş", f"{num(metrics['no_order_stockout_days'])} gün",
                   f"{int(metrics['horizon_days'])} günlük dönemde")
            + tile("t-red", "Olası kayıp", money(metrics["no_order_penalty"]), f"günlük {money(metrics['daily_penalty'])} ceza")
            + tile("t-grn" if plan_ok else "t-yel", "Relay önerisiyle", money(rec["total_cost"]),
                   ("✔ hat duruşu yok" if plan_ok else f"⚠ {num(rec['stockout_days'], 1)} gün duruş")
                   + f" · duruş riski %{num(rec['stockout_probability'] * 100, 0)}")
            + '</div>', unsafe_allow_html=True)

left, right = st.columns([1.6, 1], gap="large")
with left:
    st.markdown("#### Önerilen teslimat sırası")
    if rec["allocations"]:
        trs = []
        for i, l in enumerate(rec["allocations"], 1):
            rbg, rfg = PAL[risk_key(l["risk"])]
            route_bg, route_fg = ROUTE_STYLE.get(l["route_mode"], ("#eef0f4", "#333"))
            trs.append(
                f'<tr><td><span class="rk-rank">{i}</span></td>'
                f'<td><span class="rk-ship" style="background:{route_bg};color:{route_fg}">{ROUTE_ICON.get(l["route_mode"], "📦")} '
                f'{ROUTE_TR.get(l["route_mode"], l["route_mode"])}</span></td>'
                f'<td>{l["supplier_name"]}<br><span style="opacity:.65;font-size:.78rem">{l["supplier_id"]}</span></td>'
                f'<td style="font-size:1.1rem;font-weight:900">{l["quantity"]} adet</td>'
                f'<td>{tr_date(l["arrival_day"])}<br><span style="opacity:.65;font-size:.78rem">{num(l["arrival_day"], 0)}. gün</span></td>'
                f'<td>{money(l["line_cost"])}</td>'
                f'<td>{chip(rbg, rfg, "risk " + num(l["risk"], 2))}</td></tr>')
        trs.append(f'<tr class="total"><td></td><td colspan="2">TOPLAM</td><td>{rec["quantity"]} adet</td>'
                   f'<td>{tr_date(rec["completion_day"])}</td><td>{money(rec["total_cost"])}</td><td></td></tr>')
        st.markdown('<table class="rk-table rk"><tr><th>Sıra</th><th>Taşıma</th><th>Tedarikçi</th><th>Miktar</th>'
                    '<th>Teslim</th><th>Tutar</th><th>Risk</th></tr>' + "".join(trs) + '</table>', unsafe_allow_html=True)

        # Zaman çizelgesi: stok bitişi ve teslimatlar
        H = metrics["horizon_days"]
        pos = lambda d: max(0.0, min(100.0, d / H * 100))
        lpos = lambda d: max(7.0, min(93.0, pos(d)))
        dos = metrics["days_of_supply"]
        bar = (f"linear-gradient(90deg, #1e8e5a 0%, #1e8e5a {pos(max(0, dos - 2))}%, #f2b705 {pos(max(0, dos - 2))}%, "
               f"#f2b705 {pos(dos)}%, #d93025 {pos(dos)}%, #d93025 100%)")
        stop_txt = f"siparişsiz stok {num(dos)} günde biter" if dos < H else f"mevcut stok {int(H)} günü karşılıyor"
        marks = [f'<div class="lab" style="left:{lpos(dos)}%;top:4px;background:#d93025;color:#fff">{stop_txt}</div>']
        for i, l in enumerate(rec["allocations"]):
            marks.append(f'<div class="lab" style="left:{lpos(l["arrival_day"])}%;top:{76 + (i % 2) * 24}px;background:#5b74c9;color:#fff">'
                         f'{ROUTE_ICON.get(l["route_mode"], "📦")} +{l["quantity"]} adet · {tr_date(l["arrival_day"])}</div>')
            marks.append(f'<div style="position:absolute;left:{pos(l["arrival_day"])}%;top:32px;width:4px;height:24px;'
                         f'background:#5b74c9;border-radius:2px;transform:translateX(-50%)"></div>')
        ticks = "".join(f'<div class="tick" style="left:{pos(d)}%">{d}</div>' for d in range(0, int(H) + 1, 2))
        st.markdown(f'<div class="rk-tl rk"><div class="bar" style="background:{bar}"></div>{ticks}{"".join(marks)}</div>',
                    unsafe_allow_html=True)
        st.caption("Çizelge, siparişsiz stoğun ne zaman biteceğini (kırmızı bölge) ve Relay teslimatlarının ne zaman geldiğini gösterir.")
    elif metrics["target_replenishment_qty"] == 0:
        st.success("Bu dönem için ek sipariş gerekmiyor.")
    else:
        st.error("Bu bileşeni sağlayabilecek aktif tedarikçi kalmadı.")

    if rec["allocations"] and eco["allocations"] and alloc_short(eco) == alloc_short(rec):
        st.markdown("#### Neden bu plan?")
        st.success("Önerilen plan aynı zamanda en ucuz seçenek; hat duruşu yok ve ek maliyet ödenmiyor.")
    elif rec["allocations"] and eco["allocations"]:
        st.markdown("#### Neden bu plan?")
        same = False
        rows_cmp = [
            ("Satın alma", rec["total_cost"], eco["total_cost"], money),
            ("Kesin hat duruşu", rec["stockout_days"], eco["stockout_days"], lambda x: f"{num(x, 1)} gün"),
            ("Duruş olasılığı", rec["stockout_probability"], eco["stockout_probability"], lambda x: f"%{num(x * 100, 0)}"),
            ("Beklenen toplam maliyet", rec["expected_impact"], eco["expected_impact"], money),
        ]
        trs = []
        for label, rv, ev_, fmt in rows_cmp:
            rc = "" if abs(rv - ev_) < 1e-6 else ("win" if rv < ev_ else "lose")
            ec = "" if abs(rv - ev_) < 1e-6 else ("win" if ev_ < rv else "lose")
            trs.append(f'<tr><td>{label}</td><td class="{rc}">{fmt(rv)}</td><td class="{ec}">{fmt(ev_)}</td></tr>')
        st.markdown('<table class="rk-table rk"><tr><th></th><th>Relay önerisi</th><th>En ucuz seçenek</th></tr>'
                    + "".join(trs) + '</table>', unsafe_allow_html=True)
        if same:
            st.caption("Önerilen plan aynı zamanda en ucuz seçenek.")
        else:
            st.caption(f"En ucuz seçenek: {alloc_friendly(eco)}. Yeşil daha iyi, kırmızı daha kötü. Öneri, beklenen toplam "
                       f"maliyeti en düşük olan planı seçer (satın alma + olası hat duruşu cezası).")

    with st.expander("📈 Stok seviyesi grafiği"):
        H = metrics["horizon_days"]
        curves = {"Hiçbir şey yapılmazsa": list(ctx.fixed_arrivals), "Relay önerisi": rec["arrivals"]}
        grid = set(np.round(np.arange(0.0, H + 1e-9, 0.05), 4).tolist())
        for arr in curves.values():
            t_c, _ = E.inventory_curve(ctx.stock, ctx.daily, H, arr)
            grid.update(np.round(t_c, 4).tolist())
        times = np.array(sorted(grid))
        chart = pd.DataFrame({"Gün": times})
        for name, arr in curves.items():
            chart[name] = E.levels_at(ctx.stock, ctx.daily, arr, times)
        chart["Güvenlik stoğu"] = ctx.safety
        st.line_chart(chart, x="Gün", y=["Hiçbir şey yapılmazsa", "Relay önerisi", "Güvenlik stoğu"],
                      color=["#d93025", "#5b74c9", "#f2b705"], height=250)
        st.caption("Stok eksiye düşmez; sıfırda kaldığı süre üretim hattının durduğu süredir.")

with right:
    title = LEVEL_TEXT[lvl] if rec["quantity"] > 0 else "Sipariş gerekmiyor"
    sub = LEVEL_WHO[lvl] if rec["quantity"] > 0 else "Ek sipariş gerekmiyor"
    color = LEVEL_BG[lvl] if rec["quantity"] > 0 else PAL["grey"][0]
    st.markdown(f'<div class="rk-big rk" style="background:{color}"><b>{title}</b><div>{sub}</div></div>',
                unsafe_allow_html=True)
    prev = an0["recommended"]["approval"]["level"]
    if rec["quantity"] > 0 and an0["recommended"]["quantity"] > 0 and prev != lvl:
        st.warning(f"Yetki seviyesi değişti: {LEVEL_TEXT[prev]} → {LEVEL_TEXT[lvl]}")
    if rec["quantity"] > 0:
        st.markdown("#### Yetki kontrolü")
        st.markdown(f'<div class="rk">{rule_rows(rec, ctx)}</div>', unsafe_allow_html=True)
        st.caption("Yeşil: sınır içinde · Kırmızı: sınır aşıldı. En yüksek aşılan seviye kararı belirler.")

        st.markdown("#### Karar")
        reason_req = bool(rules.get("override_requires_reason", True))
        if lvl == 0:
            info = st.session_state.auto_done.get(sel)
            window = POLICY["approval"]["override_undo_window_minutes"]
            if info and info["undone"]:
                st.warning("Bu otonom sipariş bir yönetici tarafından geri alındı (ayrıntı: Karar kaydı).")
            elif info:
                when = st.session_state.audit[info["idx"]]["Zaman"][11:16]
                st.success(f"✔ Sistem bu siparişi **{when}** itibarıyla kendisi açtı ve karar kaydına yazdı. "
                           f"Onay gerekmez; yönetici {window} dk içinde gerekçe yazarak geri alabilir.")
                with st.expander(f"Geri al (yönetici · {window} dk)"):
                    u_who = st.text_input("Geri alan yönetici", key="undo_who_detail")
                    u_reason = st.text_input("Gerekçe (zorunlu)", key="undo_reason_detail")
                    if st.button("Otonom siparişi geri al", key="undo_detail"):
                        err = undo_auto(sel, u_who, u_reason)
                        if err:
                            st.error(err)
                        else:
                            st.success("Geri alındı ve kayda geçti.")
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
                               format_func=lambda k: f"{E.PLAN_LABELS[k]} · {alloc_friendly(plans[k])} · {money(plans[k]['total_cost'])}")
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
        extra = PF["cost_of_budget_cap"]
        b3.metric("Bütçe sınırının bedeli", money(extra), help="Bütçe yetmediği için ortaya çıkan ek beklenen kayıp.")
        if PF["over_budget"]:
            short = [c for c in COMP_IDS if PF["chosen"][c]["stockout_days"] > 1e-6
                     and A[c]["component"]["criticality_level"] == "CRITICAL"]
            st.error(f"**Portföy kararı: {LEVEL_TEXT[PF['approval_level']]}.** Bütçe tüm önerileri karşılamıyor; bütçeye sığan en iyi dağıtım aşağıda."
                     + (f" Bu dağıtımda **{', '.join(short)}** kritik bileşeninde hat duruşu oluşuyor; bu yüzden karar "
                        f"**Kriz Masası**'na gider. **{money(PF['unconstrained_cost'] - budget)}** ek bütçe, beklenen "
                        f"kaybı **{money(extra)}** azaltır." if short else ""))
        else:
            st.success("Tüm öneriler bütçe içinde.")
        st.dataframe(pd.DataFrame([{
            "Bileşen": f"{c} · {COMP_NAME[c]}", "Bütçe içi plan": alloc_friendly(PF["chosen"][c]),
            "Harcama": money(PF["chosen"][c]["total_cost"]),
            "Hat duruşu (gün)": num(PF["chosen"][c]["stockout_days"], 2),
            "Bütçe sınırsız olsaydı": f"{alloc_friendly(A[c]['recommended'])} · {money(A[c]['recommended']['total_cost'])}",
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
         f"Tedarikçi riski ≤ {num(rules['max_acceptable_risk_for_auto'], 2)}, en ucuza göre en fazla %{num(rules['max_budget_overrun_percent_for_auto'], 0)} pahalı, hat duruşu yok, CRITICAL/HIGH bileşende stok acil değil",
         "Sistem", "Anında", f"{ap['override_undo_window_minutes']} dk içinde geri alınabilir"],
        ["🟠 Yönetici", f"{money(rules['auto_approve_budget_limit'] + 1)} – {money(rules['manager_approve_budget_limit'])}",
         f"Tedarikçi riski {num(rules['max_acceptable_risk_for_auto'], 2)}–{num(ap['crisis_risk_threshold'], 2)}, maliyet sapması aşımı veya CRITICAL/HIGH bileşende stok KRİTİK/UYARI",
         "Tedarik / Operasyon Yöneticisi", f"{ap['sla_minutes']['1']} dk", "Gerekçe zorunlu"],
        ["🔴 Kriz Masası", f"> {money(rules['manager_approve_budget_limit'])}",
         f"Tedarikçi riski > {num(ap['crisis_risk_threshold'], 2)}, CRITICAL bileşende duruş/eksik miktar veya portföy bütçe aşımı",
         "Kriz Masası / Üst Komuta", f"{ap['sla_minutes']['2']} dk", "Çift onay"],
    ], columns=["Seviye", "Tutar", "Ek koşul", "Karar veren", "Süre", "Denetim"]), hide_index=True)
    st.caption("Birden fazla koşul tetiklenirse en yüksek seviye geçerlidir. Tedarikçi riski = 1 − güvenilirlik × (1 − rota riski). "
               "Kuralların kod karşılığı (R1–R9): Teknik ayrıntı.")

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
    st.caption("Otonom (Seviye 0) kararlar sistem tarafından kendiliğinden uygulanır ve buraya yazılır; Yönetici ve "
               "Kriz Masası kararları \"ONAY BEKLİYOR\" olarak kuyruğa düşer. Veri değişip öneri değişirse sistem yeniden planlar.")
    undoable = [c for c, i in st.session_state.auto_done.items() if not i["undone"]]
    if undoable:
        with st.expander("Otonom bir kararı geri al"):
            u_cid = st.selectbox("Bileşen", undoable, key="undo_idx",
                                 format_func=lambda c: f"{c} · {st.session_state.audit[st.session_state.auto_done[c]['idx']]['Tahsis']}")
            undo_reason = st.text_input("Gerekçe (zorunlu)", key="undo_reason")
            undo_who = st.text_input("Geri alan yönetici", key="undo_who")
            if st.button("Geri al", key="undo_go"):
                err = undo_auto(u_cid, undo_who, undo_reason)
                if err:
                    st.error(err)
                else:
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
            "Plan": E.PLAN_LABELS[k], "Dağılım": alloc_friendly(plans[k]), "Satın alma": money(plans[k]["total_cost"]),
            "Hat duruşu (gün)": num(plans[k]["stockout_days"], 2),
            "Beklenen duruş (gün)": num(plans[k]["expected_stockout_days"], 3),
            "Duruş olasılığı": f"%{num(plans[k]['stockout_probability'] * 100)}",
            "Beklenen toplam etki": money(plans[k]["expected_impact"]),
            "Son teslim (gün)": num(plans[k]["completion_day"], 1), "En riskli tedarikçi": num(plans[k]["max_risk"], 3),
            "Maliyet primi": f"%{num(plans[k]['cost_premium_pct'])}",
            "Yetki": LEVEL_TEXT[plans[k]["approval"]["level"]] if plans[k]["quantity"] > 0 else "—",
        } for k in E.PLAN_KEYS]), hide_index=True)
        for k in E.PLAN_KEYS:
            st.caption(f"**{E.PLAN_LABELS[k]}:** {E.PLAN_DESCRIPTIONS[k]}")
        for n in an["notes"]:
            st.caption("🔬 " + n)
    with st.expander(f"Yetki kuralı kontrolü (R1–R9) · {sel}"):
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
            "Birleşik risk": num(s.risk, 3),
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
        st.dataframe(pd.DataFrame(E.data_quality_report(BASE, BASE_POLICY)), hide_index=True)
        enriched = E.enrich_scenario(DATA, POLICY, A)
        d1, d2 = st.columns(2)
        d1.download_button("Zenginleştirilmiş analiz (JSON)", json.dumps(enriched, ensure_ascii=False, indent=2).encode("utf-8"),
                           file_name="relay_kds_zenginlestirilmis.json", mime="application/json")
        d2.download_button("Çalışan senaryo (JSON)", json.dumps(DATA, ensure_ascii=False, indent=2).encode("utf-8"),
                           file_name="relay_kds_whatif_senaryo.json", mime="application/json")
    with st.expander("Model özeti"):
        st.markdown(r"""
- **Stok modeli:** stok eksiye düşmez; stok bitince üretim durur, duruş günleri telafi edilmez. Duruş süresi kapalı formla kesin hesaplanır: $\max(0,\ \max_\tau [d\,\tau - S - \sum_{t_i<\tau} q_i]) / d$.
- **Hedef ihtiyaç:** $\lceil H\cdot d - S\rceil$ · **Satın alma:** $\sum (q_i c_i + F_i[q_i>0])$ · **Ceza:** duruş günü × günlük ceza.
- **Tedarikçi riski:** $1 - \text{güvenilirlik}\times(1-\text{rota riski})$; riskli sevkiyat gerçekleşmezse ufuk içinde hiç gelmez. $2^k$ senaryonun tamamı hesaplanır.
- **Planlar:** tüm tamsayı sipariş dağılımları taranır; dört plan bu listeden leksikografik kurallarla seçilir (kesin optimum).
- **Portföy:** bileşen başına Pareto cepheleri birleştirilir → bütçe altında kesin optimum; bütçe aşımı Kriz Masası'na gider.
- **Doğrulama:** `tests/` altında 481 otomatik test; binlerce rastgele senaryoda bağımsız kaba-kuvvet ve adım adım simülasyon karşılaştırması.
""")

st.divider()
st.caption(f"{TEAM.get('product_name', 'Relay KDS')} · {TEAM.get('event', '')} · Karar destek prototipidir, gerçek satın alma "
           "emri oluşturmaz. Tüm sonuçlar ham veriden anlık hesaplanır.")
