"""Relay KDS — Senaryo 1 karar motoru (v3).

Kriz anında alternatif tedarik ve rota kararları üretir, her kararın yetki
seviyesini (Otonom / Yönetici / Kriz Masası) YBS kurallarına göre belirler.
Gerçek satın alma emri oluşturmaz.

MODEL (YBS ile kilitlenen kararlar, relay_policy.json):
  1. Tedarikçi riski (birleşik) = 1 − güvenilirlik × (1 − rota riski).
     Sevkiyat ancak tedarikçi zamanında üretir VE rota aksamazsa gelir.
  2. Stok eksiye düşmez (kayıp-satış): stok bitince üretim durur, duruş günü
     telafi edilmez ve her gün için daily_stockout_penalty_usd işler.
  3. Riskli sevkiyat, gerçekleşmezse hedef ufuk içinde hiç gelmez (temkinli).
  4. Kesintideki (DISRUPTED) tedarikçiden yeni sipariş verilmez.

KESİNLİK: Her bileşen için olası TÜM tamsayı sipariş dağılımları vektörel
olarak taranır; dört plan bu tam listeden leksikografik kurallarla seçilir.
Arama uzayı sınırı aşarsa (yalnızca aşırı What-If girdilerinde) kafes + yerel
iyileştirme kullanılır ve sonuç açıkça "yaklaşık" diye işaretlenir.
"""
from __future__ import annotations

import copy
import datetime as dt
import itertools
import json
import math
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

class InputError(Exception):
    """Karar motoru giriş hatası."""
    pass

TOL = 1e-9
MAX_ROWS = 2_000_000           # kesin taramada izin verilen en fazla dağılım sayısı
CRITICALITY_LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
STATUSES = ("KRİTİK", "UYARI", "NORMAL")
SUPPLIER_STATUSES = ("ACTIVE", "DISRUPTED")

LEVEL_NAMES = {0: "OTONOM ONAY", 1: "YÖNETİCİ ONAYI", 2: "KRİZ MASASI ONAYI"}
LEVEL_SHORT = {0: "Seviye 0 · Otonom", 1: "Seviye 1 · Yönetici", 2: "Seviye 2 · Kriz Masası"}
PLAN_KEYS = ("recommended", "economic", "fastest", "safest")
PLAN_LABELS = {
    "recommended": "Dengeli (Önerilen)",
    "economic": "En ekonomik",
    "fastest": "En hızlı",
    "safest": "En düşük risk",
}
PLAN_DESCRIPTIONS = {
    "recommended": "Risk-ayarlı beklenen toplam maliyeti (satın alma + beklenen hat duruşu cezası) en düşük plan.",
    "economic": "Hedef miktarı en düşük satın alma maliyetiyle karşılayan plan; eşitlikte daha az duruş.",
    "fastest": "Hat duruşunu en aza indiren plan; eşitlikte en erken tamamlanan, sonra en ucuz.",
    "safest": "Kullandığı en riskli tedarikçinin riski en düşük plan; eşitlikte hat duruşu olasılığı en düşük, sonra en ucuz.",
}


class InputError(ValueError):
    """Geçersiz girdi: motor yanlış hesap yapmak yerine açık hata verir."""

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        super().__init__(" | ".join(self.errors))


# ---------------------------------------------------------------------------
# Veri yükleme ve yardımcılar
# ---------------------------------------------------------------------------
def load_json(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_scenario(path: str | Path) -> dict[str, Any]:
    """Ham senaryo verisini okur. Dosya hiçbir zaman değiştirilmez."""
    return load_json(path)


def load_policy(path: str | Path) -> dict[str, Any]:
    return load_json(path)


def clone(obj: Any) -> Any:
    return copy.deepcopy(obj)


def get_component(data: dict[str, Any], component_id: str) -> dict[str, Any]:
    for c in data["components"]:
        if c["id"] == component_id:
            return c
    raise KeyError(f"Bileşen bulunamadı: {component_id}")


def get_supplier(data: dict[str, Any], supplier_id: str) -> dict[str, Any]:
    for s in data["suppliers"]:
        if s["id"] == supplier_id:
            return s
    raise KeyError(f"Tedarikçi bulunamadı: {supplier_id}")


def simulation_date(data: dict[str, Any]) -> dt.date:
    return dt.date.fromisoformat(data["simulation_date"])


def day_to_date(data: dict[str, Any], day: float | None) -> str | None:
    """Simülasyon gününü takvim tarihine çevirir (gün içi kesir aşağı yuvarlanır)."""
    if day is None:
        return None
    return (simulation_date(data) + dt.timedelta(days=math.floor(day + TOL))).isoformat()


def required_quantity(horizon: float, daily: float, stock: float, credited: float = 0.0) -> int:
    """Hedef ek ihtiyaç = ⌈H·d − S − kredilendirilen yoldaki miktar⌉, en az 0.

    Tavan kullanılır (eksik sipariş riski yok). Kayan nokta artığı 9 haneyle temizlenir:
    10 × 0,3 = 2,9999999999999996 → 3.
    """
    raw = round(horizon * daily - stock - credited, 9)
    return max(0, int(math.ceil(raw)))


def _is_int(x: Any) -> bool:
    return isinstance(x, (int, np.integer)) and not isinstance(x, bool) or (
        isinstance(x, float) and float(x).is_integer())


# ---------------------------------------------------------------------------
# Girdi doğrulama (mantıksal kısıtlar)
# ---------------------------------------------------------------------------
def validate_inputs(data: dict[str, Any], policy: dict[str, Any]) -> list[str]:
    """Hesaplamadan önce her mantıksal kısıtı kontrol eder; hata listesi döner (boşsa geçerli)."""
    e: list[str] = []
    comp_ids = [c.get("id") for c in data.get("components", [])]
    sup_ids = [s.get("id") for s in data.get("suppliers", [])]
    if len(set(comp_ids)) != len(comp_ids):
        e.append("Bileşen kimlikleri tekrar ediyor.")
    if len(set(sup_ids)) != len(sup_ids):
        e.append("Tedarikçi kimlikleri tekrar ediyor.")

    for c in data.get("components", []):
        cid = c.get("id")
        if not _is_int(c.get("current_stock")) or c["current_stock"] < 0:
            e.append(f"{cid}: mevcut stok sıfır veya pozitif tam sayı olmalı.")
        if not _is_int(c.get("safety_stock")) or c["safety_stock"] < 0:
            e.append(f"{cid}: güvenlik stoğu sıfır veya pozitif tam sayı olmalı.")
        if not isinstance(c.get("daily_consumption"), (int, float)) or c["daily_consumption"] <= 0:
            e.append(f"{cid}: günlük tüketim sıfırdan büyük olmalı.")
        if not _is_int(c.get("target_coverage_days")) or c["target_coverage_days"] < 1:
            e.append(f"{cid}: hedef kapsama en az 1 gün (tam sayı) olmalı.")
        if c.get("daily_stockout_penalty_usd", 0) < 0:
            e.append(f"{cid}: günlük duruş cezası negatif olamaz.")
        if c.get("criticality_level") not in CRITICALITY_LEVELS:
            e.append(f"{cid}: kritiklik {CRITICALITY_LEVELS} değerlerinden biri olmalı.")
        t = c.get("in_transit_delayed")
        if t:
            if t.get("supplier_id") not in sup_ids:
                e.append(f"{cid}: yoldaki sevkiyat tanımsız tedarikçiye ({t.get('supplier_id')}) bağlı.")
            if not _is_int(t.get("quantity")) or t["quantity"] < 0:
                e.append(f"{cid}: yoldaki sevkiyat miktarı sıfır veya pozitif tam sayı olmalı.")
            if t.get("revised_eta_days", 0) < 0 or t.get("original_eta_days", 0) < 0:
                e.append(f"{cid}: sevkiyat varış günü negatif olamaz.")

    for s in data.get("suppliers", []):
        sid = s.get("id")
        if s.get("status") not in SUPPLIER_STATUSES:
            e.append(f"{sid}: durum ACTIVE veya DISRUPTED olmalı.")
        if not isinstance(s.get("lead_time_days"), (int, float)) or s["lead_time_days"] < 0:
            e.append(f"{sid}: teslim süresi negatif olamaz.")
        for key, label in (("route_disruption_risk", "rota riski"), ("reliability_score", "güvenilirlik")):
            v = s.get(key)
            if not isinstance(v, (int, float)) or not 0 <= v <= 1:
                e.append(f"{sid}: {label} 0 ile 1 arasında olmalı.")
        if s.get("fixed_shipping_cost_usd", 0) < 0:
            e.append(f"{sid}: sabit nakliye bedeli negatif olamaz.")
        for cid, cap in s.get("capabilities", {}).items():
            if not _is_int(cap.get("max_capacity")) or cap["max_capacity"] < 0:
                e.append(f"{sid}/{cid}: kapasite sıfır veya pozitif tam sayı olmalı.")
            if not isinstance(cap.get("unit_cost"), (int, float)) or cap["unit_cost"] <= 0:
                e.append(f"{sid}/{cid}: birim fiyat sıfırdan büyük olmalı.")

    g = data.get("governance_rules", {})
    ap = policy.get("approval", {})
    try:
        if g["auto_approve_budget_limit"] < 0:
            e.append("Otonom onay limiti negatif olamaz.")
        if g["auto_approve_budget_limit"] > g["manager_approve_budget_limit"]:
            e.append("Yetki matrisi çelişkili: otonom limit, yönetici limitinden büyük olamaz.")
        if g["total_emergency_budget_usd"] < 0:
            e.append("Toplam acil bütçe negatif olamaz.")
        if not 0 <= g["max_acceptable_risk_for_auto"] <= 1:
            e.append("Otonom risk sınırı 0 ile 1 arasında olmalı.")
        crisis = ap.get("crisis_risk_threshold", 0.55)
        if not 0 <= crisis <= 1:
            e.append("Kriz risk eşiği 0 ile 1 arasında olmalı.")
        if g["max_acceptable_risk_for_auto"] > crisis:
            e.append("Yetki matrisi çelişkili: otonom risk sınırı, Kriz Masası risk eşiğinden büyük olamaz.")
        if g["critical_days_of_supply_threshold"] > g["warning_days_of_supply_threshold"]:
            e.append("Kritik stok eşiği, uyarı eşiğinden büyük olamaz.")
        if g.get("max_budget_overrun_percent_for_auto", 0) < 0:
            e.append("Otonom maliyet sapma sınırı negatif olamaz.")
    except KeyError as ex:
        e.append(f"governance_rules alanı eksik: {ex}")
    delay = data.get("disruption_event", {}).get("expected_delay_days", 0)
    if delay is not None and delay < 0:
        e.append("Kesinti süresi negatif olamaz.")
    return e


def ensure_valid(data: dict[str, Any], policy: dict[str, Any]) -> None:
    errors = validate_inputs(data, policy)
    if errors:
        raise InputError(errors)


# ---------------------------------------------------------------------------
# Risk modeli
# ---------------------------------------------------------------------------
def supplier_risk(reliability: float, route_risk: float, formula: str = "combined") -> float:
    """Sevkiyatın ufuk içinde gelmeme olasılığı.

    combined: 1 − güvenilirlik × (1 − rota riski)  (YBS kararı)
    route:    yalnızca rota riski
    """
    if formula == "route":
        return float(route_risk)
    return 1.0 - float(reliability) * (1.0 - float(route_risk))


# ---------------------------------------------------------------------------
# Stok modeli: kayıp-satış (stok eksiye düşmez)
# ---------------------------------------------------------------------------
def stockout_days(stock: float, daily: float, horizon: float, arrivals: list[tuple[float, float]]) -> float:
    """[0, H] içinde stoğun sıfır olduğu (üretimin durduğu) toplam süre.

    Kapalı form: kayıp-satış süreci, birikimli (eksiye inebilen) sürecin yansımasıdır.
    Toplam duruş = max(0, en derin açık) / d, en derin açık varışlardan hemen önceki ve
    ufuk sonundaki noktalarda oluşur:  açık(τ) = d·τ − S − Σ_{t_i < τ} q_i.
    """
    pts = sorted({float(t) for t, q in arrivals if q > 0 and 0.0 < t < horizon} | {float(horizon)})
    worst = 0.0
    for tau in pts:
        got = sum(q for t, q in arrivals if q > 0 and t < tau - TOL)
        worst = max(worst, daily * tau - stock - got)
    return worst / daily


def simulate(stock: float, daily: float, horizon: float, arrivals: list[tuple[float, float]],
             safety: float = 0.0) -> dict[str, Any]:
    """Olay tabanlı kesin simülasyon (ekran ve doğrulama için)."""
    events = sorted((max(0.0, float(t)), float(q)) for t, q in arrivals if q > 0)
    cuts = sorted({0.0, float(horizon)} | {t for t, _ in events if 0.0 < t < horizon})
    level = float(stock) + sum(q for t, q in events if t <= 0.0)
    out_days = below_safety = 0.0
    first_out = first_below = None
    for a, b in zip(cuts[:-1], cuts[1:]):
        if a > 0.0:
            level += sum(q for t, q in events if abs(t - a) <= TOL)
        seg = b - a
        # sıfıra iniş
        t_zero = a + level / daily
        if t_zero < b:
            out_days += b - max(a, t_zero)
            if first_out is None:
                first_out = max(a, t_zero)
        # güvenlik stoğunun altı
        if level <= safety + TOL:
            below_safety += seg
            if first_below is None and safety > 0:
                first_below = a
        else:
            t_ss = a + (level - safety) / daily
            if t_ss < b:
                below_safety += b - t_ss
                if first_below is None:
                    first_below = t_ss
        level = max(0.0, level - daily * seg)
    return {
        "stockout_days": out_days,
        "first_stockout_day": first_out,
        "safety_breach_days": below_safety,
        "first_safety_breach_day": first_below,
        "end_inventory": level,
        "lost_units": out_days * daily,
    }


def levels_at(stock: float, daily: float, arrivals: list[tuple[float, float]], times) -> np.ndarray:
    """Verilen anlarda stok seviyesi (kayıp-satış; varış anında sevkiyat dahil)."""
    events = sorted((max(0.0, float(t)), float(q)) for t, q in arrivals if q > 0)
    out = []
    for t in times:
        lv, last = float(stock) + sum(q for at, q in events if at <= 0.0), 0.0
        for at, q in events:
            if 0.0 < at <= t + TOL:
                lv = max(0.0, lv - daily * (at - last)) + q
                last = at
        out.append(max(0.0, lv - daily * (t - last)))
    return np.array(out)


def inventory_curve(stock: float, daily: float, horizon: float, arrivals: list[tuple[float, float]],
                    step: float = 0.05) -> tuple[np.ndarray, np.ndarray]:
    """Grafik için stok eğrisi; stok eksiye düşmez, varış anlarında sıçrama korunur."""
    events = sorted((max(0.0, float(t)), float(q)) for t, q in arrivals if q > 0)
    grid = set(np.round(np.arange(0.0, horizon + step / 2, step), 6).tolist())
    for t, _ in events:
        if 0.0 < t <= horizon:
            grid.update({round(t - 1e-4, 6), round(t, 6)})
    zero_hits = []
    times = sorted(x for x in grid if 0.0 <= x <= horizon)
    # stoğun tam sıfıra indiği anları da ekle (köşeler doğru çizilsin)
    level, last = float(stock) + sum(q for t, q in events if t <= 0.0), 0.0
    for t, q in [e for e in events if e[0] > 0.0] + [(float(horizon), 0.0)]:
        tz = last + level / daily
        if tz < t:
            zero_hits.append(round(tz, 6))
        level = max(0.0, level - daily * (t - last)) + q
        last = t
    times = np.array(sorted(set(times) | set(zero_hits)))
    levels = []
    for t in times:
        lv, last = float(stock) + sum(q for at, q in events if at <= 0.0), 0.0
        for at, q in events:
            if 0.0 < at <= t + TOL:
                lv = max(0.0, lv - daily * (at - last)) + q
                last = at
        levels.append(max(0.0, lv - daily * (t - last)))
    return times, np.array(levels)


# ---------------------------------------------------------------------------
# Tedarik kaynakları ve bileşen bağlamı
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Source:
    supplier_id: str
    supplier_name: str
    region: str
    route_mode: str
    status: str
    lead_time_days: float
    arrival: float
    max_capacity: int
    unit_cost: float
    fixed_cost: float
    route_risk: float
    reliability: float
    risk: float                 # birleşik tedarikçi riski (gelmeme olasılığı)


def supplier_options(data: dict[str, Any], component_id: str, policy: dict[str, Any],
                     decision_delay_days: float = 0.0) -> list[Source]:
    formula = policy.get("risk_model", {}).get("supplier_risk_formula", "combined")
    out = []
    for s in data["suppliers"]:
        cap = s.get("capabilities", {}).get(component_id)
        if not cap:
            continue
        out.append(Source(
            supplier_id=s["id"], supplier_name=s["name"], region=s.get("region", ""),
            route_mode=s["route_mode"], status=s["status"], lead_time_days=float(s["lead_time_days"]),
            arrival=float(decision_delay_days) + float(s["lead_time_days"]),
            max_capacity=int(cap["max_capacity"]), unit_cost=float(cap["unit_cost"]),
            fixed_cost=float(s["fixed_shipping_cost_usd"]), route_risk=float(s["route_disruption_risk"]),
            reliability=float(s["reliability_score"]),
            risk=supplier_risk(s["reliability_score"], s["route_disruption_risk"], formula),
        ))
    return out


@dataclass
class Context:
    component: dict[str, Any]
    stock: float
    daily: float
    horizon: float
    safety: float
    penalty: float
    criticality: str
    status: str
    credited: list[dict[str, Any]] = field(default_factory=list)
    need_low: int = 0
    need_high: int = 0

    @property
    def fixed_arrivals(self) -> list[tuple[float, float]]:
        return [(c["eta"], c["quantity"]) for c in self.credited]


def stock_status(dos: float, rules: dict[str, Any]) -> str:
    if dos <= rules["critical_days_of_supply_threshold"] + TOL:
        return "KRİTİK"
    if dos <= rules["warning_days_of_supply_threshold"] + TOL:
        return "UYARI"
    return "NORMAL"


def build_context(data: dict[str, Any], component: dict[str, Any], policy: dict[str, Any]) -> Context:
    rules = data["governance_rules"]
    formula = policy.get("risk_model", {}).get("supplier_risk_formula", "combined")
    stock = float(component["current_stock"])
    daily = float(component["daily_consumption"])
    horizon = float(component["target_coverage_days"])
    credit_flag = bool(policy.get("modeling", {}).get("credit_delayed_in_transit", False))
    credited = []
    t = component.get("in_transit_delayed")
    if t and t.get("quantity", 0) > 0:
        sup = get_supplier(data, t["supplier_id"])
        eta = float(t["revised_eta_days"])
        # Yoldaki sevkiyat yalnızca (politika izin verir VEYA tedarikçi yeniden ACTIVE) ve ETA ufuk içindeyse sayılır.
        if (credit_flag or sup["status"] == "ACTIVE") and eta <= horizon + TOL:
            credited.append({"supplier_id": t["supplier_id"], "quantity": float(t["quantity"]), "eta": eta,
                             "p_fail": supplier_risk(sup["reliability_score"], sup["route_disruption_risk"], formula)})
    credit_qty = sum(c["quantity"] for c in credited)
    need_low = required_quantity(horizon, daily, stock, credit_qty)
    need_high = max(need_low, required_quantity(horizon, daily, stock, 0.0))
    return Context(component=component, stock=stock, daily=daily, horizon=horizon,
                   safety=float(component["safety_stock"]), penalty=float(component.get("daily_stockout_penalty_usd", 0)),
                   criticality=component["criticality_level"], status=stock_status(stock / daily, rules),
                   credited=credited, need_low=need_low, need_high=need_high)


# ---------------------------------------------------------------------------
# Satın alma maliyeti referansı: her miktar için en düşük maliyet (kesin DP)
# ---------------------------------------------------------------------------
def min_cost_by_q(sources: list[Source], q_max: int) -> np.ndarray:
    """V[Q] = Q adedi verilen kaynaklardan almanın en düşük satın alma maliyeti (yoksa NaN)."""
    n = q_max + 1
    V = np.full(n, np.inf)
    V[0] = 0.0
    for s in sources:
        cap = min(s.max_capacity, q_max)
        if cap <= 0:
            continue
        new = V.copy()
        if cap * n <= 2_000_000:
            for q in range(1, cap + 1):
                cand = np.full(n, np.inf)
                cand[q:] = V[:-q] + s.unit_cost * q + s.fixed_cost
                new = np.minimum(new, cand)
        else:  # O(Q) kayan pencere: min_{Q-cap ≤ j < Q} (V[j] − u·j) + u·Q + f
            dq: deque = deque()
            for Q in range(1, n):
                j = Q - 1
                if np.isfinite(V[j]):
                    kj = V[j] - s.unit_cost * j
                    while dq and V[dq[-1]] - s.unit_cost * dq[-1] >= kj:
                        dq.pop()
                    dq.append(j)
                while dq and dq[0] < Q - cap:
                    dq.popleft()
                if dq:
                    j0 = dq[0]
                    new[Q] = min(new[Q], V[j0] + s.unit_cost * (Q - j0) + s.fixed_cost)
        V = new
    return np.where(np.isfinite(V), V, np.nan)


# ---------------------------------------------------------------------------
# Tüm dağılımların üretimi ve vektörel değerlendirme
# ---------------------------------------------------------------------------
def count_rows(caps: list[int], q_lo: int, q_hi: int) -> int:
    """q_lo ≤ Σq ≤ q_hi, 0 ≤ q_i ≤ cap_i koşulunu sağlayan tamsayı vektörü sayısı (DP ile kesin)."""
    ways = np.zeros(q_hi + 1, dtype=object)
    ways[0] = 1
    for c in caps:
        c = min(c, q_hi)
        pref = np.concatenate([[0], np.cumsum(ways)])
        new = np.zeros(q_hi + 1, dtype=object)
        for Q in range(q_hi + 1):
            new[Q] = pref[Q + 1] - pref[max(0, Q - c)]
        ways = new
    return int(sum(ways[q_lo:q_hi + 1]))


def enumerate_rows(caps: list[int], q_lo: int, q_hi: int, step: int = 1) -> np.ndarray:
    """Tüm dağılımlar (step=1, kesin) veya kafes dağılımları (step>1; son kaynak kalanı tam alır)."""
    k = len(caps)
    caps = [min(c, q_hi) for c in caps]
    rows = np.zeros((1, 0), dtype=np.int64)
    for j in range(k - 1):
        values = sorted(set(range(0, caps[j] + 1, step)) | {caps[j]})
        sums = rows.sum(axis=1)
        parts = []
        for q in values:
            ok = sums + q <= q_hi
            if ok.any():
                parts.append(np.hstack([rows[ok], np.full((int(ok.sum()), 1), q, dtype=np.int64)]))
        rows = np.vstack(parts)
    sums = rows.sum(axis=1)
    parts = []
    for Q in range(q_lo, q_hi + 1):
        last = Q - sums
        ok = (last >= 0) & (last <= caps[-1])
        if ok.any():
            parts.append(np.hstack([rows[ok], last[ok][:, None]]))
    return np.vstack(parts) if parts else np.zeros((0, k), dtype=np.int64)


def evaluate_rows(ctx: Context, sources: list[Source], X: np.ndarray) -> dict[str, np.ndarray]:
    """Her satır (dağılım) için tüm karar ölçütleri — tek geçişte, vektörel ve kesin."""
    N = len(X)
    units = np.array([s.unit_cost for s in sources])
    fixed = np.array([s.fixed_cost for s in sources])
    risks = np.array([s.risk for s in sources])
    arr = np.array([s.arrival for s in sources])
    used = X > 0
    P = X @ units + used @ fixed
    Q = X.sum(axis=1)
    T = np.where(used, arr[None, :], 0.0).max(axis=1) if len(sources) else np.zeros(N)
    R = np.where(used, risks[None, :], 0.0).max(axis=1) if len(sources) else np.zeros(N)
    n_used = used.sum(axis=1)

    # Kalemler: tedarikçi sevkiyatları + kredilendirilen yoldaki sevkiyatlar
    item_t = list(arr) + [c["eta"] for c in ctx.credited]
    item_p = list(risks) + [c["p_fail"] for c in ctx.credited]
    item_q = [X[:, i].astype(float) for i in range(len(sources))] + \
             [np.full(N, c["quantity"]) for c in ctx.credited]
    H, S, d = ctx.horizon, ctx.stock, ctx.daily
    points = sorted({float(t) for t in item_t if 0.0 < t < H} | {float(H)})
    before = [[i for i, t in enumerate(item_t) if t < tau - TOL] for tau in points]

    def deficit_days(alive: tuple[bool, ...]) -> np.ndarray:
        worst = np.zeros(N)
        for tau, idx in zip(points, before):
            got = np.zeros(N)
            for i in idx:
                if alive[i]:
                    got = got + item_q[i]
            worst = np.maximum(worst, d * tau - S - got)
        return worst / d

    D = deficit_days(tuple([True] * len(item_t)))
    ED = np.zeros(N)
    PSO = np.zeros(N)
    for mask in itertools.product((True, False), repeat=len(item_t)):
        prob = 1.0
        for alive, p in zip(mask, item_p):
            prob *= (1.0 - p) if alive else p
        if prob == 0.0:
            continue
        Dm = D if all(mask) else deficit_days(mask)
        ED += prob * Dm
        PSO += prob * (Dm > TOL)
    return {"X": X, "Q": Q, "P": P, "D": D, "T": T, "R": R, "n": n_used, "ED": ED, "PSO": PSO,
            "EI": P + ctx.penalty * ED, "I": P + ctx.penalty * D}


def _lex_min(*keys: np.ndarray) -> int:
    """Leksikografik en küçük satırın indeksi (ilk anahtar birincil)."""
    order = np.lexsort(tuple(reversed(keys)))
    return int(order[0])


def _r(a: np.ndarray, nd: int) -> np.ndarray:
    return np.round(a, nd)


PLAN_RULES = {
    # her plan: (anahtar adları, yuvarlama hanesi) — ilk anahtar birincil
    "economic": (("P", 6), ("D", 9), ("EI", 6)),
    "fastest": (("D", 9), ("T", 9), ("P", 6)),
    "safest": (("R", 12), ("PSO", 12), ("ED", 9), ("P", 6)),
    "recommended": (("EI", 6), ("R", 12), ("n", 0), ("P", 6)),
}


def pick_plans(ev: dict[str, np.ndarray]) -> dict[str, int]:
    return {key: _lex_min(*[_r(ev[name], nd) for name, nd in rule]) for key, rule in PLAN_RULES.items()}


def _local_refine(ctx, sources, start: np.ndarray, rule, q_lo, q_hi) -> np.ndarray:
    """Kafes çözümünü büyükten küçüğe adımlı transferlerle iyileştirir (yalnızca yaklaşık modda).

    Her turda tüm (i, j, ±adım) komşuları tek vektörel değerlendirmede hesaplanır.
    """
    caps = np.array([s.max_capacity for s in sources])
    k = len(sources)
    best = start.astype(np.int64).copy()

    def keys(ev):
        return [_r(ev[name], nd) for name, nd in rule]

    step = max(1, int(caps.max()) // 2)
    while step >= 1:
        while True:
            cands = []
            for i in range(k):
                for j in range(k):
                    for delta in (step, -step):
                        c = best.copy()
                        c[i] += delta
                        if i != j:
                            c[j] -= delta
                        if (c >= 0).all() and (c <= caps).all() and q_lo <= c.sum() <= q_hi:
                            cands.append(c)
            if not cands:
                break
            C = np.vstack([best[None, :]] + cands)
            idx = _lex_min(*keys(evaluate_rows(ctx, sources, C)))
            if idx == 0:
                break
            best = C[idx]
        step //= 2
    return best


# ---------------------------------------------------------------------------
# Plan ayrıntısı (tek dağılım, skaler — ekran ve doğrulama için)
# ---------------------------------------------------------------------------
def evaluate_allocation(ctx: Context, alloc: dict[str, int], by_id: dict[str, Source],
                        econ_ref: np.ndarray | None = None, normal_ref: np.ndarray | None = None) -> dict[str, Any]:
    lines = []
    for sid, q in sorted(alloc.items(), key=lambda kv: (by_id[kv[0]].arrival, kv[0])):
        if q <= 0:
            continue
        s = by_id[sid]
        lines.append({
            "supplier_id": sid, "supplier_name": s.supplier_name, "route_mode": s.route_mode,
            "quantity": int(q), "unit_cost": s.unit_cost, "fixed_cost": s.fixed_cost,
            "line_cost": q * s.unit_cost + s.fixed_cost, "lead_time_days": s.lead_time_days,
            "arrival_day": s.arrival, "route_risk": s.route_risk, "reliability": s.reliability, "risk": s.risk,
        })
    qty = sum(l["quantity"] for l in lines)
    cost = float(sum(l["line_cost"] for l in lines))
    arrivals = [(l["arrival_day"], l["quantity"]) for l in lines] + ctx.fixed_arrivals
    sim = simulate(ctx.stock, ctx.daily, ctx.horizon, arrivals, ctx.safety)

    items = [(l["arrival_day"], l["quantity"], l["risk"]) for l in lines] + \
            [(c["eta"], c["quantity"], c["p_fail"]) for c in ctx.credited]
    exp_d = p_out = 0.0
    for mask in itertools.product((True, False), repeat=len(items)):
        prob = 1.0
        alive_arr = []
        for alive, (t, q, p) in zip(mask, items):
            prob *= (1.0 - p) if alive else p
            if alive:
                alive_arr.append((t, q))
        if prob == 0.0:
            continue
        dd = stockout_days(ctx.stock, ctx.daily, ctx.horizon, alive_arr)
        exp_d += prob * dd
        p_out += prob * (dd > TOL)

    def ref(arr_):
        if arr_ is None or qty >= len(arr_) or np.isnan(arr_[qty]):
            return None
        return float(arr_[qty])

    econ, normal = ref(econ_ref), ref(normal_ref)
    return {
        "allocations": lines,
        "quantity": qty,
        "need": ctx.need_low,
        "unfilled_qty": max(0, ctx.need_low - qty),
        "total_cost": cost,
        "stockout_days": sim["stockout_days"],
        "stockout_penalty": sim["stockout_days"] * ctx.penalty,
        "total_impact": cost + sim["stockout_days"] * ctx.penalty,
        "first_stockout_day": sim["first_stockout_day"],
        "lost_units": sim["lost_units"],
        "safety_breach_days": sim["safety_breach_days"],
        "end_inventory": sim["end_inventory"],
        "expected_stockout_days": exp_d,
        "expected_penalty": exp_d * ctx.penalty,
        "expected_impact": cost + exp_d * ctx.penalty,
        "stockout_probability": p_out,
        "completion_day": max((l["arrival_day"] for l in lines), default=0.0),
        "max_risk": max((l["risk"] for l in lines), default=0.0),
        "max_route_risk": max((l["route_risk"] for l in lines), default=0.0),
        "weighted_risk": (sum(l["risk"] * l["quantity"] for l in lines) / qty) if qty else 0.0,
        "n_suppliers": len(lines),
        "economic_cost_same_qty": econ,
        "cost_premium_pct": ((cost - econ) / econ * 100.0) if econ else 0.0,
        "normal_cost_same_qty": normal,
        "crisis_premium_pct": ((cost - normal) / normal * 100.0) if normal else 0.0,
        "arrivals": arrivals,
    }


# ---------------------------------------------------------------------------
# Yetki matrisi (YBS ↔ kod birebir)
# ---------------------------------------------------------------------------
def determine_approval(plan: dict[str, Any], ctx: Context, rules: dict[str, Any],
                       policy: dict[str, Any]) -> dict[str, Any]:
    """R1–R9 kurallarını uygular; en yüksek tetiklenen seviye geçerlidir."""
    ap = policy.get("approval", {})
    auto_lim = float(rules["auto_approve_budget_limit"])
    mgr_lim = float(rules["manager_approve_budget_limit"])
    budget = float(rules["total_emergency_budget_usd"])
    risk_auto = float(rules["max_acceptable_risk_for_auto"])
    risk_crisis = float(ap.get("crisis_risk_threshold", 0.55))
    prem_lim = float(rules.get("max_budget_overrun_percent_for_auto", 15))
    crit, status = ctx.criticality, ctx.status
    stock_lvl = int(ap.get("stockout_escalation_level", {}).get(crit, 1))
    unf_lvl = int(ap.get("unfilled_escalation_level", {}).get(crit, 1))
    gate_lvl = int(ap.get("criticality_urgency_gate", {}).get(crit, {}).get(status, 0))
    ordering = plan["quantity"] > 0
    cost, risk = plan["total_cost"], plan["max_risk"]
    checks = []

    def add(code, rule, value, limit, ok, fail_level, applies=True):
        ok = ok or not applies
        checks.append({"Kod": code, "Kural": rule, "Plan değeri": value, "Sınır": limit, "ok": ok,
                       "fail_level": fail_level,
                       "Sonuç": ("✔ Sağlanıyor" if ok else f"✖ İhlal → {LEVEL_SHORT[fail_level]}") if applies
                       else "— Uygulanmaz (sipariş yok)"})

    add("R1", "Sipariş tutarı ≤ otonom limit", f"${cost:,.0f}", f"${auto_lim:,.0f}", cost <= auto_lim + TOL, 1)
    add("R2", "Sipariş tutarı ≤ yönetici limiti", f"${cost:,.0f}", f"${mgr_lim:,.0f}", cost <= mgr_lim + TOL, 2)
    add("R3", "Sipariş tutarı ≤ toplam acil bütçe", f"${cost:,.0f}", f"${budget:,.0f}", cost <= budget + TOL, 2)
    add("R4", "En riskli tedarikçinin riski ≤ otonom risk sınırı", f"{risk:.3f}", f"{risk_auto:.2f}",
        risk <= risk_auto + TOL, 1, ordering)
    add("R5", "En riskli tedarikçinin riski ≤ Kriz Masası risk eşiği", f"{risk:.3f}", f"{risk_crisis:.2f}",
        risk <= risk_crisis + TOL, 2, ordering)
    add("R6", "Maliyet sapması (aynı miktarın en ucuz aktif planına göre) ≤ sınır",
        f"%{plan['cost_premium_pct']:.1f}", f"%{prem_lim:g}", plan["cost_premium_pct"] <= prem_lim + 1e-6, 1, ordering)
    add("R7", f"Hedef miktar tam karşılanıyor ({crit})", f"{plan['unfilled_qty']} adet eksik", "0 adet",
        plan["unfilled_qty"] == 0, unf_lvl)
    add("R8", f"Ufuk içinde hat duruşu yok ({crit})", f"{plan['stockout_days']:.2f} gün", "0 gün",
        plan["stockout_days"] <= 1e-9, stock_lvl)
    add("R9", "Kritiklik × stok aciliyeti otonomiye uygun", f"{crit} · {status}",
        "CRITICAL/HIGH bileşende stok KRİTİK/UYARI değil", gate_lvl == 0, max(gate_lvl, 1), ordering)

    failed = [c for c in checks if not c["ok"]]
    level = max((c["fail_level"] for c in failed), default=0)
    reasons = [f"{c['Kod']} · {c['Kural']}: {c['Plan değeri']} (sınır: {c['Sınır']}) → {LEVEL_SHORT[c['fail_level']]}"
               for c in failed]
    if not reasons:
        reasons = ["Tüm otonom onay koşulları (R1–R9) sağlanıyor; sistem siparişi açar ve denetim izine yazar."
                   if ordering else "Sipariş gerekmiyor ve hat duruşu öngörülmüyor."]
    name = LEVEL_NAMES[level] if (ordering or level > 0) else "SİPARİŞ GEREKMİYOR"
    return {"level": level, "level_name": name, "reasons": reasons, "checks": checks,
            "sla_minutes": ap.get("sla_minutes", {}).get(str(level), 0)}


# ---------------------------------------------------------------------------
# Bileşen analizi
# ---------------------------------------------------------------------------
def _lattice_size(caps: list[int], q_lo: int, q_hi: int, step: int) -> int:
    """Kafes dağılım sayısı için üst sınır (önceden, bellek ayırmadan)."""
    est = 1
    for c in caps[:-1]:
        est *= min(c, q_hi) // step + 2
    return est * (min(q_hi, sum(min(c, q_hi) for c in caps)) - q_lo + 1)


def _rows_for(ctx, sources, q_lo, q_hi, limit: int | None = None):
    """Tüm dağılımlar (kesin) ya da sınır aşılırsa kafes dağılımları (yaklaşık).

    En büyük kapasiteli kaynak sona konur; satır sayısı en aza iner.
    """
    limit = MAX_ROWS if limit is None else limit
    order = sorted(range(len(sources)), key=lambda i: sources[i].max_capacity)
    srcs = [sources[i] for i in order]
    caps = [s.max_capacity for s in srcs]
    total = count_rows(caps, q_lo, q_hi)
    if total <= limit:
        return srcs, enumerate_rows(caps, q_lo, q_hi, 1), True, total
    step = 2
    while _lattice_size(caps, q_lo, q_hi, step) > limit and step < max(caps + [1]):
        step *= 2
    if _lattice_size(caps, q_lo, q_hi, step) > limit:   # aralık tek başına çok geniş: miktarı da kafesle
        q_vals = sorted(set(range(q_lo, q_hi + 1, max(1, (q_hi - q_lo) // max(1, limit // 2 ** len(caps))))) | {q_lo, q_hi})
        parts = [enumerate_rows(caps, q, q, step) for q in q_vals]
        return srcs, np.vstack([p for p in parts if len(p)]), False, total
    return srcs, enumerate_rows(caps, q_lo, q_hi, step), False, total


def analyze_component(data: dict[str, Any], component: dict[str, Any], policy: dict[str, Any],
                      with_portfolio: bool = False, decision_delay_days: float = 0.0) -> dict[str, Any]:
    rules = data["governance_rules"]
    ctx = build_context(data, component, policy)
    options = supplier_options(data, component["id"], policy, decision_delay_days)
    by_id = {s.supplier_id: s for s in options}
    active = [s for s in options if s.status == "ACTIVE" and s.max_capacity > 0]
    capable = [s for s in options if s.max_capacity > 0]
    cap_total = sum(s.max_capacity for s in active)
    q_lo, q_hi = min(ctx.need_low, cap_total), min(ctx.need_high, cap_total)
    econ_ref = min_cost_by_q(active, q_hi)
    normal_ref = min_cost_by_q(capable, q_hi)

    notes: list[str] = []
    allocs: dict[str, dict[str, int]] = {}
    exact = True
    if not active or q_hi == 0:
        allocs = {k: {} for k in PLAN_KEYS}
        if ctx.need_low > 0 and not active:
            notes.append("Bu bileşen için aktif tedarikçi yok; ihtiyaç karşılanamıyor.")
        n_rows = 1
    else:
        srcs, X, exact, n_rows = _rows_for(ctx, active, q_lo, q_hi)
        ev = evaluate_rows(ctx, srcs, X)
        picks = pick_plans(ev)
        for key, idx in picks.items():
            row = X[idx]
            if not exact:
                row = _local_refine(ctx, srcs, row, PLAN_RULES[key], q_lo, q_hi)
            allocs[key] = {s.supplier_id: int(q) for s, q in zip(srcs, row) if q > 0}
        n_items = len(active) + len(ctx.credited)
        if exact:
            notes.append(f"{n_rows:,} olası sipariş dağılımının tamamı × {2 ** n_items} teslimat senaryosu "
                         f"tek tek hesaplandı; planlar kesin optimumdur.".replace(",", "."))
        else:
            notes.append(f"Arama uzayı ({n_rows:,} dağılım) sınırı aştı; kafes taraması + yerel iyileştirme "
                         f"kullanıldı. Bu girdide sonuçlar YAKLAŞIKTIR.".replace(",", "."))
        if cap_total < ctx.need_low:
            notes.append(f"Aktif kapasite ({cap_total} adet) ihtiyacın ({ctx.need_low} adet) altında: "
                         f"{ctx.need_low - cap_total} adet karşılanamıyor.")

    plans = {}
    for key in PLAN_KEYS:
        p = evaluate_allocation(ctx, allocs[key], by_id, econ_ref, normal_ref)
        p["approval"] = determine_approval(p, ctx, rules, policy)
        p["label"] = PLAN_LABELS[key]
        p["key"] = key
        plans[key] = p
    no_order = evaluate_allocation(ctx, {}, by_id, econ_ref, normal_ref)
    rec = plans["recommended"]

    as_is_days = float(policy.get("modeling", {}).get("as_is_decision_hours", 48)) / 24.0
    shifted = [(l["arrival_day"] + as_is_days, l["quantity"]) for l in rec["allocations"]] + ctx.fixed_arrivals
    as_is_d = stockout_days(ctx.stock, ctx.daily, ctx.horizon, shifted)
    dos = ctx.stock / ctx.daily
    gate = int(policy.get("approval", {}).get("criticality_urgency_gate", {}).get(ctx.criticality, {}).get(ctx.status, 0))
    metrics = {
        "days_of_supply": dos,
        "stockout_date": day_to_date(data, dos),
        "days_to_safety_stock": max(0.0, (ctx.stock - ctx.safety) / ctx.daily),
        "status": ctx.status,
        "criticality": ctx.criticality,
        "urgency_gate_level": gate,
        "horizon_days": ctx.horizon,
        "target_replenishment_qty": ctx.need_low,
        "target_without_credit": ctx.need_high,
        "credited_in_transit": ctx.credited,
        "active_capacity": cap_total,
        "fastest_arrival": min((s.arrival for s in active), default=None),
        "unavoidable_stockout_days": plans["fastest"]["stockout_days"],
        "no_order_stockout_days": no_order["stockout_days"],
        "no_order_penalty": no_order["stockout_penalty"],
        "as_is_stockout_days": as_is_d,
        "as_is_extra_penalty": max(0.0, as_is_d - rec["stockout_days"]) * ctx.penalty,
        "daily_penalty": ctx.penalty,
        "search_space": n_rows,
        "exact": exact,
    }
    out = {"component": component, "context": ctx, "metrics": metrics, "supplier_options": options,
           "active_sources": active, "sources_by_id": by_id, "plans": plans, "recommended": rec,
           "no_order": no_order, "notes": notes, "econ_ref": econ_ref, "normal_ref": normal_ref}
    if with_portfolio:
        out["portfolio_frontier"] = _component_frontier(ctx, active, by_id, q_hi, econ_ref, normal_ref, plans, no_order)
    return out


def analyze_all(data: dict[str, Any], policy: dict[str, Any], with_portfolio: bool = False) -> dict[str, dict[str, Any]]:
    ensure_valid(data, policy)
    return {c["id"]: analyze_component(data, c, policy, with_portfolio) for c in data["components"]}


# ---------------------------------------------------------------------------
# Portföy optimizasyonu (toplam acil bütçe tavanı)
# ---------------------------------------------------------------------------
def _pareto(points: list[tuple[float, float, Any]]) -> list[tuple[float, float, Any]]:
    pts = sorted(points, key=lambda x: (round(x[0], 6), round(x[1], 6)))
    out, best = [], math.inf
    for c, v, ref in pts:
        if v < best - 1e-6:
            out.append((c, v, ref))
            best = v
    return out


def _component_frontier(ctx, active, by_id, q_hi, econ_ref, normal_ref, plans, no_order) -> dict[str, Any]:
    """(satın alma, beklenen toplam maliyet) Pareto cephesi — 0..hedef arası tüm dağılımlar."""
    pts = [(no_order["total_cost"], no_order["expected_impact"], {})]
    pts += [(p["total_cost"], p["expected_impact"], {l["supplier_id"]: l["quantity"] for l in p["allocations"]})
            for p in plans.values()]
    exact = True
    if active and q_hi > 0:
        srcs, X, exact, _ = _rows_for(ctx, active, 0, q_hi)
        ev = evaluate_rows(ctx, srcs, X)
        order = np.lexsort((ev["EI"], ev["P"]))
        ei = ev["EI"][order]
        prev = np.concatenate([[np.inf], np.minimum.accumulate(ei)[:-1]])
        for idx in order[ei < prev - 1e-6]:
            pts.append((float(ev["P"][idx]), float(ev["EI"][idx]),
                        {s.supplier_id: int(q) for s, q in zip(srcs, X[idx]) if q > 0}))
    return {"points": _pareto(pts), "exact": exact}


def optimize_portfolio(data: dict[str, Any], policy: dict[str, Any], analyses: dict[str, dict[str, Any]],
                       budget: float | None = None) -> dict[str, Any]:
    """Σ satın alma ≤ bütçe iken Σ risk-ayarlı beklenen toplam maliyeti en aza indirir (kesin)."""
    rules = data["governance_rules"]
    if budget is None:
        budget = float(rules["total_emergency_budget_usd"])
    frontier: list[tuple[float, float, tuple]] = [(0.0, 0.0, ())]
    exact = True
    for c in data["components"]:
        fr = analyses[c["id"]].get("portfolio_frontier")
        if fr is None:
            raise ValueError("analyze_all(..., with_portfolio=True) gerekli")
        exact = exact and fr["exact"]
        frontier = _pareto([(c1 + c2, v1 + v2, ch + ((c["id"], a),))
                            for c1, v1, ch in frontier for c2, v2, a in fr["points"]])
    rec_cost = sum(analyses[c["id"]]["recommended"]["total_cost"] for c in data["components"])
    rec_ei = sum(analyses[c["id"]]["recommended"]["expected_impact"] for c in data["components"])
    over = rec_cost > budget + TOL
    lvl = int(policy.get("approval", {}).get("portfolio_over_budget_level", 2)) if over else 0
    result = {"budget": budget, "unconstrained_cost": rec_cost, "unconstrained_expected_impact": rec_ei,
              "over_budget": over, "budget_gap": rec_cost - budget, "exact": exact,
              "curve": [(f[0], f[1]) for f in frontier],
              "approval_level": lvl,
              "approval_reason": (f"Önerilerin toplamı (${rec_cost:,.0f}) acil bütçeyi (${budget:,.0f}) "
                                  f"${rec_cost - budget:,.0f} aşıyor → {LEVEL_SHORT[lvl]}") if over else
                                 "Önerilerin toplamı acil bütçe içinde."}
    within = [f for f in frontier if f[0] <= budget + TOL]
    if not within:
        result["feasible"] = False
        return result
    best = min(within, key=lambda f: (round(f[1], 6), round(f[0], 6)))
    chosen = {}
    for cid, alloc in best[2]:
        an = analyses[cid]
        p = evaluate_allocation(an["context"], alloc, an["sources_by_id"], an["econ_ref"], an["normal_ref"])
        p["approval"] = determine_approval(p, an["context"], rules, policy)
        chosen[cid] = p
    result.update({"feasible": True, "chosen": chosen, "total_cost": best[0], "total_expected_impact": best[1],
                   "cost_of_budget_cap": max(0.0, best[1] - rec_ei)})
    return result


# ---------------------------------------------------------------------------
# What-If yardımcıları
# ---------------------------------------------------------------------------
def apply_disruption_delay(data: dict[str, Any], delay_days: float) -> None:
    """Kesinti süresi: gecikmiş sevkiyatların yeni varışı = planlanan varış + kesinti süresi."""
    data["disruption_event"]["expected_delay_days"] = delay_days
    for c in data["components"]:
        t = c.get("in_transit_delayed")
        if t:
            t["revised_eta_days"] = float(t["original_eta_days"]) + float(delay_days)


def apply_change(data: dict[str, Any], path: str, value: Any) -> None:
    """'CMP-101.daily_consumption', 'SUP-02.capabilities.CMP-101.max_capacity',
    'governance_rules.auto_approve_budget_limit' biçimindeki yolu uygular."""
    head, *rest = path.split(".")
    if head.startswith("CMP-"):
        node = get_component(data, head)
    elif head.startswith("SUP-"):
        node = get_supplier(data, head)
    else:
        node, rest = data, [head] + rest
    for key in rest[:-1]:
        node = node[key]
    if rest[-1] not in node:
        raise KeyError(f"Tanımsız alan: {path}")
    node[rest[-1]] = value


def apply_stress_test(data: dict[str, Any], test_id: str) -> dict[str, Any]:
    """Organizatörün JSON'undaki stress_test_presets kaydını uygular (sabit kod yok)."""
    preset = next((p for p in data.get("stress_test_presets", []) if p["id"] == test_id), None)
    if preset is None:
        raise KeyError(f"Stres testi bulunamadı: {test_id}")
    for path, value in preset["changes"].items():
        apply_change(data, path, value)
    return preset


# ---------------------------------------------------------------------------
# Veri kalitesi raporu, zenginleştirme, KPI
# ---------------------------------------------------------------------------
def data_quality_report(data: dict[str, Any], policy: dict[str, Any]) -> list[dict[str, str]]:
    rows = [{"Seviye": "HATA", "Bulgu": m} for m in validate_inputs(data, policy)]
    ev = data["disruption_event"]
    for c in data["components"]:
        n_alt = sum(1 for s in data["suppliers"] if c["id"] in s.get("capabilities", {}) and s["status"] == "ACTIVE")
        if n_alt < 2:
            rows.append({"Seviye": "UYARI", "Bulgu": f"{c['id']}: yalnızca {n_alt} aktif alternatif var (MVP en az 2 ister)."})
        t = c.get("in_transit_delayed")
        if t and abs(t["revised_eta_days"] - (t["original_eta_days"] + ev["expected_delay_days"])) > TOL:
            rows.append({"Seviye": "UYARI", "Bulgu": f"{c['id']}: revize ETA ≠ planlanan ETA + kesinti süresi."})
    comp_ids = {c["id"] for c in data["components"]}
    for s in data["suppliers"]:
        for cid in s.get("capabilities", {}):
            if cid not in comp_ids:
                rows.append({"Seviye": "UYARI", "Bulgu": f"{s['id']}: listede olmayan bileşen için yetenek kaydı ({cid}); hesaba katılmaz."})
    for sid in ev.get("affected_supplier_ids", []):
        if get_supplier(data, sid)["status"] != "DISRUPTED":
            rows.append({"Seviye": "BİLGİ", "Bulgu": f"{sid} kesintiden etkilenmiş ama şu an ACTIVE işaretli."})
    for p in data.get("stress_test_presets", []):
        for path, val in p["changes"].items():
            if path.endswith("daily_consumption"):
                base = get_component(data, path.split(".")[0])["daily_consumption"]
                rows.append({"Seviye": "BİLGİ", "Bulgu": f"{p['id']}: {path.split('.')[0]} {base:g} → {val:g} "
                             f"(%{(val / base - 1) * 100:.1f} artış; JSON değeri olduğu gibi kullanılır)."})
    if not any(r["Seviye"] in ("HATA", "UYARI") for r in rows):
        rows.append({"Seviye": "BİLGİ", "Bulgu": "Yapısal hata veya tutarsızlık yok."})
    return rows


def enrich_scenario(data: dict[str, Any], policy: dict[str, Any], analyses: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = {"source_scenario_id": data["scenario_id"], "generated_by": "Relay KDS v3",
           "policy_id": policy.get("policy_id"), "simulation_date": data["simulation_date"],
           "supplier_risk": {s["id"]: round(supplier_risk(s["reliability_score"], s["route_disruption_risk"],
                                                          policy.get("risk_model", {}).get("supplier_risk_formula", "combined")), 4)
                             for s in data["suppliers"]},
           "components": []}
    for c in data["components"]:
        an = analyses[c["id"]]
        m, r = an["metrics"], an["recommended"]
        out["components"].append({
            "id": c["id"], "days_of_supply": round(m["days_of_supply"], 4), "stockout_date": m["stockout_date"],
            "status": m["status"], "criticality": m["criticality"], "target_qty": m["target_replenishment_qty"],
            "no_order_stockout_days": round(m["no_order_stockout_days"], 4),
            "no_order_penalty_usd": round(m["no_order_penalty"], 2),
            "recommended": {"allocations": {l["supplier_id"]: l["quantity"] for l in r["allocations"]},
                            "cost_usd": r["total_cost"], "stockout_days": round(r["stockout_days"], 4),
                            "stockout_probability": round(r["stockout_probability"], 4),
                            "expected_total_usd": round(r["expected_impact"], 2),
                            "approval": r["approval"]["level_name"]},
        })
    return out


def compute_kpis(data: dict[str, Any], policy: dict[str, Any], analyses: dict[str, dict[str, Any]],
                 audit_log: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    comps = data["components"]
    n = len(comps)
    recs = [analyses[c["id"]]["recommended"] for c in comps]
    tgt = policy.get("kpi_targets", {})
    sla = policy.get("approval", {}).get("sla_minutes", {})
    so_after = sum(1 for p in recs if p["stockout_days"] > 1e-9)
    so_before = sum(1 for c in comps if analyses[c["id"]]["metrics"]["no_order_stockout_days"] > 1e-9)
    crit = [c for c in comps if c["criticality_level"] == "CRITICAL"]
    crit_ok = sum(1 for c in crit if analyses[c["id"]]["recommended"]["stockout_days"] <= 1e-9)
    times = [float(sla.get(str(p["approval"]["level"]), 0)) for p in recs if p["quantity"] > 0]
    avg_t = sum(times) / len(times) if times else 0.0
    total = sum(p["total_cost"] for p in recs)
    normal = sum(p["normal_cost_same_qty"] or 0.0 for p in recs)
    dev = (total - normal) / normal * 100 if normal > 0 else 0.0
    avoided = sum(analyses[c["id"]]["metrics"]["as_is_extra_penalty"] for c in comps)
    ordered = sum(1 for p in recs if p["quantity"] > 0)
    auto_n = sum(1 for p in recs if p["quantity"] > 0 and p["approval"]["level"] == 0)
    exp_so = sum(p["stockout_probability"] for p in recs if p["quantity"] > 0)
    decisions = [e for e in (audit_log or []) if e.get("Aksiyon") in
                 ("ONAYLANDI", "OTONOM UYGULANDI", "OVERRIDE", "REDDEDİLDİ", "GERİ ALINDI")]
    changed = [e for e in decisions if e["Aksiyon"] in ("OVERRIDE", "REDDEDİLDİ", "GERİ ALINDI")]
    acc = (1 - len(changed) / len(decisions)) * 100 if decisions else None
    as_is_h = float(policy.get("modeling", {}).get("as_is_decision_hours", 48))

    def ok(cond):
        return "✔" if cond else "✖"

    return [
        {"KPI": "Kritik Stok Tükenme Oranı", "Kategori": "Operasyonel",
         "Formül": "(Önerilen planla ufukta hat duruşu olan bileşen / Toplam bileşen) × 100",
         "Değer": f"%{so_after / n * 100:.0f} (aksiyonsuz %{so_before / n * 100:.0f})",
         "Hedef": f"≤ %{tgt.get('stockout_rate_percent_max', 0)}",
         "Durum": ok(so_after / n * 100 <= tgt.get("stockout_rate_percent_max", 0) + 1e-9), "Kaynak": "Karar listesi"},
        {"KPI": "Kritik Görev Koruma Oranı", "Kategori": "Operasyonel",
         "Formül": "(Duruşsuz korunan CRITICAL bileşen / Toplam CRITICAL bileşen) × 100",
         "Değer": f"%{crit_ok / len(crit) * 100:.0f}" if crit else "—", "Hedef": "≥ %95",
         "Durum": ok(not crit or crit_ok / len(crit) >= 0.95), "Kaynak": "Önerilen planlar"},
        {"KPI": "Ortalama Teslimat Riski", "Kategori": "Risk",
         "Formül": "Σ(Önerilen planın duruş olasılığı) / Sipariş verilen bileşen",
         "Değer": f"%{exp_so / ordered * 100:.1f}" if ordered else "—", "Hedef": "Bilgi", "Durum": "—",
         "Kaynak": "Risk modeli (2^k senaryo)"},
        {"KPI": "Ortalama Kriz Karar Süresi", "Kategori": "Süreç",
         "Formül": "Σ(Onay seviyesinin SLA süresi) / Sipariş gerektiren karar",
         "Değer": f"{avg_t:.0f} dk (eskiden {as_is_h:.0f} saat)",
         "Hedef": f"≤ {tgt.get('decision_time_minutes_max', 15)} dk",
         "Durum": ok(avg_t <= tgt.get("decision_time_minutes_max", 15) + 1e-9), "Kaynak": "Yetki matrisi · denetim izi"},
        {"KPI": "Acil Tedarik Maliyet Sapması", "Kategori": "Finansal",
         "Formül": "((Acil plan − Normal dönem en ucuz) / Normal dönem en ucuz) × 100",
         "Değer": f"%{dev:.1f} (${total - normal:,.0f})",
         "Hedef": f"≤ %{tgt.get('emergency_cost_deviation_percent_max', 18)}",
         "Durum": ok(dev <= tgt.get("emergency_cost_deviation_percent_max", 18) + 1e-9), "Kaynak": "Maliyet referansları"},
        {"KPI": "Hızla Önlenen Duruş Maliyeti", "Kategori": "İş değeri",
         "Formül": f"Σ[(Karar {as_is_h:.0f} saat gecikseydi duruş − Relay duruşu) × günlük ceza]",
         "Değer": f"${avoided:,.0f}", "Hedef": "> $0", "Durum": ok(avoided > 0), "Kaynak": "Eskiden / Relay simülasyonu"},
        {"KPI": "Otonom Karar Kapsamı", "Kategori": "Yönetişim",
         "Formül": "(Seviye 0 sipariş / Sipariş gerektiren karar) × 100",
         "Değer": f"%{auto_n / ordered * 100:.0f} ({auto_n}/{ordered})" if ordered else "—",
         "Hedef": "Bilgi", "Durum": "—", "Kaynak": "Yetki matrisi"},
        {"KPI": "Otonom Karar İsabet / Override Oranı", "Kategori": "Yönetişim",
         "Formül": "(İnsanın değiştirmediği öneri / Toplam karar) × 100",
         "Değer": f"%{acc:.0f} ({len(decisions) - len(changed)}/{len(decisions)})" if acc is not None else "Kayıt yok",
         "Hedef": f"≥ %{tgt.get('autonomous_accuracy_percent_min', 85)}",
         "Durum": ok(acc >= tgt.get("autonomous_accuracy_percent_min", 85)) if acc is not None else "—",
         "Kaynak": "Denetim izi"},
    ]
