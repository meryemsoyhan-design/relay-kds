"""Relay KDS — Senaryo 1 karar motoru (v2).

Kriz anında otonom tedarik ve alternatif rota kararları için şeffaf, kesin
(exact) hesaplama yapan motor. Gerçek satın alma emri oluşturmaz; karar
desteği, alternatif planlar ve onay seviyesi üretir.

Temel model (README'de ayrıntılı):
  * Stok sürekli zamanda azalır:  I(t) = S - d*t + sum(q_i | varış_i <= t)
    (S: mevcut stok, d: günlük tüketim). Ufuk H = hedef kapsama günü.
  * Stok kesintisi süresi D = [0, H] aralığında I(t) < 0 olan toplam süre (gün).
    Eksik talep birikir (backorder); gelen sevkiyat önce birikmiş açığı kapatır.
  * Kesinti cezası = D * daily_stockout_penalty_usd.
  * Satın alma maliyeti = sum(q_i * birim fiyat_i + sabit nakliye_i * [q_i > 0]).
  * Tahsis, tedarikçiler varış zamanına göre sıralanıp kümülatif miktar
    üzerinden dinamik programlama (DP) ile KESİN olarak optimize edilir
    (tüm tamsayı tahsisler örtük olarak taranır; sezgisel değildir).
  * route_disruption_risk, sevkiyatın ufuk içinde teslim edilememe olasılığı
    olarak yorumlanır; beklenen kesinti tüm başarısızlık kombinasyonları
    (2^k senaryo) tek tek hesaplanarak bulunur.
"""
from __future__ import annotations

import copy
import datetime as dt
import itertools
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

TOL = 1e-9
MAX_SUBSET_SUPPLIERS = 10  # 2^10 alt küme; veri setinde bileşen başına en fazla 4 tedarikçi var

LEVEL_NAMES = {0: "OTONOM ONAY", 1: "YÖNETİCİ ONAYI", 2: "KRİZ MASASI ONAYI"}
LEVEL_SHORT = {0: "Seviye 0 · Otonom", 1: "Seviye 1 · Yönetici", 2: "Seviye 2 · Kriz Masası"}
LEVEL_COLORS = {0: "success", 1: "warning", 2: "danger"}
PLAN_KEYS = ("recommended", "economic", "fastest", "safest")
PLAN_LABELS = {
    "recommended": "Dengeli (Önerilen)",
    "economic": "En ekonomik",
    "fastest": "En hızlı",
    "safest": "En düşük risk",
}
PLAN_DESCRIPTIONS = {
    "recommended": "Risk-ayarlı beklenen toplam etkisi (satın alma + beklenen kesinti cezası) en düşük plan.",
    "economic": "Hedef miktarı en düşük satın alma maliyetiyle karşılayan plan (eşitlikte daha az kesinti).",
    "fastest": "Stok kesintisini en aza indiren; eşitlikte en erken tamamlanan, sonra en ucuz plan.",
    "safest": "Kullanılan en yüksek rota riski en düşük olan; bu sınırda toplam etkisi en düşük plan.",
}


# ---------------------------------------------------------------------------
# Veri yükleme ve yardımcılar
# ---------------------------------------------------------------------------
def load_json(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def load_scenario(path: str | Path) -> dict[str, Any]:
    """JSON senaryo dosyasını okur (dosya hiçbir zaman değiştirilmez)."""
    return load_json(path)


def load_policy(path: str | Path) -> dict[str, Any]:
    return load_json(path)


def clone(data: Any) -> Any:
    return copy.deepcopy(data)


def get_component(data: dict[str, Any], component_id: str) -> dict[str, Any]:
    for component in data["components"]:
        if component["id"] == component_id:
            return component
    raise KeyError(f"Bileşen bulunamadı: {component_id}")


def get_supplier(data: dict[str, Any], supplier_id: str) -> dict[str, Any]:
    for supplier in data["suppliers"]:
        if supplier["id"] == supplier_id:
            return supplier
    raise KeyError(f"Tedarikçi bulunamadı: {supplier_id}")


def simulation_date(data: dict[str, Any]) -> dt.date:
    return dt.date.fromisoformat(data["simulation_date"])


def day_to_date(data: dict[str, Any], day: float | None) -> str | None:
    """Simülasyon başlangıcından itibaren `day` gün sonrası (gün içi kesir aşağı yuvarlanır)."""
    if day is None:
        return None
    return (simulation_date(data) + dt.timedelta(days=math.floor(day + TOL))).isoformat()


def required_quantity(horizon_days: float, daily: float, stock: float, credited: float = 0.0) -> int:
    """Hedef ek ihtiyaç = ceil(H*d - S - kredilendirilen yoldaki miktar), alt sınır 0.

    Orijinal sürüm Python round() kullanıyordu; bu bankacı yuvarlaması yapar
    (round(2.5) == 2) ve kesirli tüketimde hedefi 1 adet EKSİK bırakabilir.
    Tavan (ceil) kullanılır; kayan nokta artığı (ör. 90.0000000001) 9 hane
    yuvarlamayla temizlenir.
    """
    raw = round(horizon_days * daily - stock - credited, 9)
    return max(0, int(math.ceil(raw)))


# ---------------------------------------------------------------------------
# Stok zaman çizelgesi (kesin, sürekli zaman)
# ---------------------------------------------------------------------------
def time_below(stock: float, daily: float, horizon: float, arrivals: list[tuple[float, float]],
               threshold: float = 0.0) -> float:
    """[0, H] içinde I(t) < threshold olan toplam süre (gün). Kesin, analitik."""
    pts = [(max(0.0, float(t)), float(q)) for t, q in arrivals if q > 0]
    cuts = sorted({0.0, float(horizon)} | {t for t, _ in pts if 0.0 < t < horizon})
    total = 0.0
    for a, b in zip(cuts[:-1], cuts[1:]):
        cum = sum(q for t, q in pts if t <= a + TOL)
        level = stock - daily * a + cum - threshold
        seg = b - a
        total += min(seg, max(0.0, seg - max(level, 0.0) / daily))
    return total


def first_time_below(stock: float, daily: float, horizon: float, arrivals: list[tuple[float, float]],
                     threshold: float = 0.0) -> float | None:
    """Stoğun ilk kez eşiğin altına indiği an (gün); ufuk içinde olmuyorsa None."""
    pts = [(max(0.0, float(t)), float(q)) for t, q in arrivals if q > 0]
    cuts = sorted({0.0, float(horizon)} | {t for t, _ in pts if 0.0 < t < horizon})
    for a, b in zip(cuts[:-1], cuts[1:]):
        cum = sum(q for t, q in pts if t <= a + TOL)
        level = stock - daily * a + cum - threshold
        if level <= TOL:
            return a
        cross = a + level / daily
        if cross < b - TOL:
            return cross
    return None


def inventory_curve(stock: float, daily: float, horizon: float, arrivals: list[tuple[float, float]],
                    step: float = 0.05) -> tuple[np.ndarray, np.ndarray]:
    """Grafik için stok eğrisi (varış anlarında dikey sıçrama korunur)."""
    pts = sorted((max(0.0, float(t)), float(q)) for t, q in arrivals if q > 0)
    grid = set(np.round(np.arange(0.0, horizon + step / 2, step), 6).tolist())
    for t, _ in pts:
        if t <= horizon:
            grid.add(round(t - 1e-4, 6))
            grid.add(round(t, 6))
    times = np.array(sorted(x for x in grid if 0.0 <= x <= horizon))
    levels = np.array([stock - daily * t + sum(q for at, q in pts if at <= t + TOL) for t in times])
    return times, levels


# ---------------------------------------------------------------------------
# Tedarik kaynakları
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Source:
    supplier_id: str
    supplier_name: str
    region: str
    route_mode: str
    status: str
    lead_time_days: float
    arrival: float          # karar gecikmesi + teslim süresi
    max_capacity: int
    unit_cost: float
    fixed_cost: float
    route_risk: float
    reliability: float


def supplier_options(data: dict[str, Any], component_id: str, decision_delay_days: float = 0.0,
                     include_inactive: bool = True) -> list[Source]:
    """Bileşeni sağlayabilen tedarikçiler (kesintililer dahil, görüntüleme için)."""
    out: list[Source] = []
    for s in data["suppliers"]:
        cap = s.get("capabilities", {}).get(component_id)
        if not cap:
            continue
        if not include_inactive and s["status"] != "ACTIVE":
            continue
        out.append(Source(
            supplier_id=s["id"], supplier_name=s["name"], region=s.get("region", ""),
            route_mode=s["route_mode"], status=s["status"],
            lead_time_days=float(s["lead_time_days"]),
            arrival=float(decision_delay_days) + float(s["lead_time_days"]),
            max_capacity=int(cap["max_capacity"]), unit_cost=float(cap["unit_cost"]),
            fixed_cost=float(s["fixed_shipping_cost_usd"]),
            route_risk=float(s["route_disruption_risk"]),
            reliability=float(s["reliability_score"]),
        ))
    return out


# ---------------------------------------------------------------------------
# Bileşen bağlamı
# ---------------------------------------------------------------------------
@dataclass
class Context:
    component: dict[str, Any]
    stock: float
    daily: float
    horizon: float
    safety: float
    penalty: float
    criticality: str
    credited: list[dict[str, Any]]          # kredilendirilen yoldaki sevkiyatlar
    fixed_arrivals: list[tuple[float, float]]
    need_low: int                            # kredili hedef ek ihtiyaç (alt sınır)
    need_high: int                           # kredisiz hedef ek ihtiyaç (üst sınır)


def build_context(data: dict[str, Any], component: dict[str, Any], policy: dict[str, Any]) -> Context:
    daily = float(component["daily_consumption"])
    if daily <= 0:
        raise ValueError(f"{component['id']}: günlük tüketim sıfırdan büyük olmalıdır.")
    stock = float(component["current_stock"])
    horizon = float(component["target_coverage_days"])
    if horizon <= 0:
        raise ValueError(f"{component['id']}: hedef kapsama günü sıfırdan büyük olmalıdır.")
    credit_flag = bool(policy.get("modeling", {}).get("credit_delayed_in_transit", False))

    credited: list[dict[str, Any]] = []
    transit = component.get("in_transit_delayed")
    if transit:
        try:
            sup = get_supplier(data, transit["supplier_id"])
            sup_active = sup["status"] == "ACTIVE"
            p_fail = float(sup["route_disruption_risk"])
        except KeyError:
            sup_active, p_fail = False, 1.0
        eta = float(transit["revised_eta_days"])
        # Kural: yoldaki sevkiyat ancak (a) politika izin veriyorsa veya (b) tedarikçisi
        # yeniden ACTIVE işaretlendiyse ve ETA hedef ufuk içindeyse hesaba katılır.
        if (credit_flag or sup_active) and eta <= horizon + TOL:
            credited.append({"supplier_id": transit["supplier_id"], "quantity": float(transit["quantity"]),
                             "eta": eta, "p_fail": p_fail})
    credit_qty = sum(c["quantity"] for c in credited)
    need_low = required_quantity(horizon, daily, stock, credit_qty)
    need_high = required_quantity(horizon, daily, stock, 0.0)
    return Context(
        component=component, stock=stock, daily=daily, horizon=horizon,
        safety=float(component["safety_stock"]),
        penalty=float(component.get("daily_stockout_penalty_usd", 0.0)),
        criticality=str(component.get("criticality_level", "MEDIUM")),
        credited=credited, fixed_arrivals=[(c["eta"], c["quantity"]) for c in credited],
        need_low=need_low, need_high=max(need_low, need_high),
    )


# ---------------------------------------------------------------------------
# Kesin tahsis: dinamik programlama
# ---------------------------------------------------------------------------
class DPResult:
    def __init__(self, sources: list[Source], feas: np.ndarray, P: np.ndarray, D: np.ndarray,
                 choices: list[np.ndarray]):
        self.sources = sources
        self.feas = feas
        self.P = P
        self.D = D
        self.choices = choices

    def allocation(self, Q: int) -> dict[str, int]:
        if Q < 0 or Q >= len(self.feas) or not self.feas[Q]:
            raise ValueError(f"Q={Q} için uygun tahsis yok")
        alloc: dict[str, int] = {}
        for src, ch in zip(reversed(self.sources), reversed(self.choices)):
            q = int(ch[Q])
            if q > 0:
                alloc[src.supplier_id] = q
            Q -= q
        assert Q == 0
        return alloc


def _segment_shortage(ctx: Context, a: float, b: float, Q: np.ndarray, threshold: float = 0.0) -> np.ndarray:
    """[a, b) ∩ [0, H] aralığında, kümülatif sipariş varışı Q iken kesinti süresi (vektörel)."""
    a = max(a, 0.0)
    b = min(b, ctx.horizon)
    out = np.zeros_like(Q, dtype=float)
    if b <= a + TOL:
        return out
    cuts = sorted({a, b} | {t for t, _ in ctx.fixed_arrivals if a < t < b})
    for x, y in zip(cuts[:-1], cuts[1:]):
        fixed = sum(q for t, q in ctx.fixed_arrivals if t <= x + TOL)
        level = ctx.stock - ctx.daily * x + fixed + Q - threshold
        seg = y - x
        out += np.minimum(seg, np.maximum(0.0, seg - np.maximum(level, 0.0) / ctx.daily))
    return out


def _lex_better(k1c, k2c, k1n, k2n) -> bool:
    t1 = 1e-9 * (1.0 + abs(k1n))
    if k1c < k1n - t1:
        return True
    return abs(k1c - k1n) <= t1 and k2c < k2n - 1e-9 * (1.0 + abs(k2n))


def _transition_window(feas, P, D, cap, u, f, key1, key2):
    """Aynı geçiş, O(Q) kayan-pencere (monoton deque) ile: büyük kapasitelerde kullanılır.

    Q durumuna j = Q - q durumundan gelinir (1 ≤ q ≤ cap). Geçiş maliyeti u*q + f olduğundan
    j'ye bağlı kısım  K(j) = alpha*(P[j] - u*j) + beta*D[j]  olur; pencere minimumu deque ile bulunur.
    """
    from collections import deque
    n = len(feas)
    a1, b1 = key1
    a2, b2 = key2
    nf, nP, nD = feas.copy(), P.copy(), D.copy()
    ch = np.zeros(n, dtype=np.int64)

    def key(j):
        base = P[j] - u * j
        return a1 * base + b1 * D[j], a2 * base + b2 * D[j]

    dq: deque = deque()
    for Q in range(1, n):
        j = Q - 1
        if feas[j]:
            kj = key(j)
            while dq and not _lex_better(*key(dq[-1]), *kj):
                dq.pop()
            dq.append(j)
        while dq and dq[0] < Q - cap:
            dq.popleft()
        if not dq:
            continue
        j0 = dq[0]
        q = Q - j0
        cP = P[j0] + u * q + f
        cD = D[j0]
        k1c, k2c = a1 * cP + b1 * cD, a2 * cP + b2 * cD
        if not nf[Q] or _lex_better(k1c, k2c, a1 * nP[Q] + b1 * nD[Q], a2 * nP[Q] + b2 * nD[Q]):
            nf[Q], nP[Q], nD[Q], ch[Q] = True, cP, cD, q
    return nf, nP, nD, ch


WINDOW_THRESHOLD = 2_000_000  # kapasite × durum sayısı bunu aşarsa O(Q) yöntem


def solve_dp(ctx: Context, sources: list[Source], q_max: int,
             key1: tuple[float, float], key2: tuple[float, float], method: str = "auto") -> DPResult:
    """Leksikografik (key1, key2) amaçla kesin tamsayı tahsis.

    key = (alpha, beta) → alpha*SatınAlma + beta*KesintiSüresi. Her iki anahtar
    aşamalar boyunca toplamsaldır; durum = o ana kadar varmış kümülatif miktar.
    Bellman ilkesi leksikografik toplamsal sıralamada geçerlidir → sonuç kesin optimumdur.
    """
    srcs = sorted(sources, key=lambda s: (s.arrival, s.supplier_id))
    n = q_max + 1
    Qarr = np.arange(n, dtype=float)
    feas = np.zeros(n, dtype=bool)
    feas[0] = True
    P = np.zeros(n)
    first_arrival = srcs[0].arrival if srcs else ctx.horizon
    D = np.zeros(n)
    D[0] = float(_segment_shortage(ctx, 0.0, first_arrival, np.zeros(1))[0])
    a1, b1 = key1
    a2, b2 = key2
    choices: list[np.ndarray] = []
    for k, s in enumerate(srcs):
        cap_eff = min(s.max_capacity, q_max)
        use_window = method == "window" or (method == "auto" and cap_eff * n > WINDOW_THRESHOLD)
        nf, nP, nD = feas.copy(), P.copy(), D.copy()
        ch = np.zeros(n, dtype=np.int64)
        if use_window and cap_eff > 0:
            nf, nP, nD, ch = _transition_window(feas, P, D, cap_eff, s.unit_cost, s.fixed_cost, key1, key2)
        for q in (range(0) if use_window else range(1, cap_eff + 1)):
            cf = np.zeros(n, dtype=bool)
            cf[q:] = feas[:-q]
            if not cf.any():
                continue
            cP = np.zeros(n)
            cP[q:] = P[:-q] + s.unit_cost * q + s.fixed_cost
            cD = np.zeros(n)
            cD[q:] = D[:-q]
            k1c, k1n = a1 * cP + b1 * cD, a1 * nP + b1 * nD
            k2c, k2n = a2 * cP + b2 * cD, a2 * nP + b2 * nD
            tol1 = 1e-9 * (1.0 + np.abs(k1n))
            tol2 = 1e-9 * (1.0 + np.abs(k2n))
            better = cf & (~nf | (k1c < k1n - tol1) | ((np.abs(k1c - k1n) <= tol1) & (k2c < k2n - tol2)))
            if better.any():
                nf = nf | better
                nP = np.where(better, cP, nP)
                nD = np.where(better, cD, nD)
                ch = np.where(better, q, ch)
        nxt = srcs[k + 1].arrival if k + 1 < len(srcs) else ctx.horizon
        nD = nD + np.where(nf, _segment_shortage(ctx, s.arrival, nxt, Qarr), 0.0)
        feas, P, D = nf, nP, nD
        choices.append(ch)
    return DPResult(srcs, feas, P, D, choices)


def _best_q(res: DPResult, q_lo: int, q_hi: int, key1: tuple[float, float], key2: tuple[float, float]) -> int | None:
    best, best_k = None, None
    for Q in range(q_lo, q_hi + 1):
        if Q >= len(res.feas) or not res.feas[Q]:
            continue
        k = (key1[0] * res.P[Q] + key1[1] * res.D[Q], key2[0] * res.P[Q] + key2[1] * res.D[Q])
        if best_k is None or k[0] < best_k[0] - 1e-9 * (1 + abs(best_k[0])) or (
                abs(k[0] - best_k[0]) <= 1e-9 * (1 + abs(best_k[0])) and k[1] < best_k[1] - 1e-9 * (1 + abs(best_k[1]))):
            best, best_k = Q, k
    return best


# ---------------------------------------------------------------------------
# Plan değerlendirme
# ---------------------------------------------------------------------------
def evaluate_allocation(ctx: Context, alloc: dict[str, int], sources: dict[str, Source],
                        econ_cost_by_q: np.ndarray | None = None,
                        normal_cost_by_q: np.ndarray | None = None) -> dict[str, Any]:
    lines = []
    for sid, q in sorted(alloc.items(), key=lambda kv: (sources[kv[0]].arrival, kv[0])):
        if q <= 0:
            continue
        s = sources[sid]
        lines.append({
            "supplier_id": sid, "supplier_name": s.supplier_name, "route_mode": s.route_mode,
            "quantity": int(q), "unit_cost": s.unit_cost, "fixed_cost": s.fixed_cost,
            "line_cost": q * s.unit_cost + s.fixed_cost, "lead_time_days": s.lead_time_days,
            "arrival_day": s.arrival, "route_risk": s.route_risk, "reliability": s.reliability,
        })
    qty = sum(l["quantity"] for l in lines)
    cost = float(sum(l["line_cost"] for l in lines))
    arrivals = [(l["arrival_day"], l["quantity"]) for l in lines] + list(ctx.fixed_arrivals)
    D = time_below(ctx.stock, ctx.daily, ctx.horizon, arrivals)
    safety_breach = time_below(ctx.stock, ctx.daily, ctx.horizon, arrivals, threshold=ctx.safety)

    # Risk-ayarlı beklenen kesinti: tüm başarısızlık kombinasyonları (bağımsız)
    items = [(l["arrival_day"], l["quantity"], l["route_risk"]) for l in lines] + \
            [(c["eta"], c["quantity"], c["p_fail"]) for c in ctx.credited]
    exp_D = 0.0
    p_any = 0.0
    for mask in itertools.product((False, True), repeat=len(items)):
        prob = 1.0
        arr = []
        for failed, (t, q, p) in zip(mask, items):
            prob *= p if failed else (1.0 - p)
            if not failed:
                arr.append((t, q))
        if prob == 0.0:
            continue
        d_s = time_below(ctx.stock, ctx.daily, ctx.horizon, arr)
        exp_D += prob * d_s
        if d_s > TOL:
            p_any += prob

    max_risk = max((l["route_risk"] for l in lines), default=0.0)
    w_risk = (sum(l["route_risk"] * l["quantity"] for l in lines) / qty) if qty else 0.0
    w_rel = (sum(l["reliability"] * l["quantity"] for l in lines) / qty) if qty else 0.0
    econ = float(econ_cost_by_q[qty]) if econ_cost_by_q is not None and qty < len(econ_cost_by_q) else None
    normal = float(normal_cost_by_q[qty]) if normal_cost_by_q is not None and qty < len(normal_cost_by_q) else None
    premium_pct = ((cost - econ) / econ * 100.0) if econ and econ > 0 else 0.0
    crisis_premium_pct = ((cost - normal) / normal * 100.0) if normal and normal > 0 else 0.0
    return {
        "allocations": lines,
        "quantity": qty,
        "need": ctx.need_low,
        "unfilled_qty": max(0, ctx.need_low - qty),
        "total_cost": cost,
        "stockout_days": D,
        "stockout_penalty": D * ctx.penalty,
        "total_impact": cost + D * ctx.penalty,
        "expected_stockout_days": exp_D,
        "expected_penalty": exp_D * ctx.penalty,
        "expected_impact": cost + exp_D * ctx.penalty,
        "stockout_probability": p_any,
        "first_stockout_day": first_time_below(ctx.stock, ctx.daily, ctx.horizon, arrivals),
        "safety_breach_days": safety_breach,
        "completion_day": max((l["arrival_day"] for l in lines), default=0.0),
        "max_lead_time": max((l["lead_time_days"] for l in lines), default=0.0),
        "max_risk": max_risk,
        "weighted_risk": w_risk,
        "weighted_reliability": w_rel,
        "n_suppliers": len(lines),
        "economic_cost_same_qty": econ,
        "cost_premium_pct": premium_pct,
        "normal_cost_same_qty": normal,
        "crisis_premium_pct": crisis_premium_pct,
        "arrivals": arrivals,
        "end_inventory": ctx.stock + sum(q for _, q in arrivals) - ctx.daily * ctx.horizon,
    }


MAX_ENUM_ROWS = 1_500_000


def _enumerate_rows(sources: list[Source], q_lo: int, q_hi: int, limit: int = MAX_ENUM_ROWS) -> np.ndarray | None:
    """q_lo ≤ Σq ≤ q_hi ve 0 ≤ q_i ≤ kapasite_i olan TÜM tamsayı vektörleri (satır = tahsis).

    Satır sayısı `limit`i aşacaksa None döner (önceden kesin sayılır).
    """
    k = len(sources)
    caps = [min(s.max_capacity, q_hi) for s in sources]
    rows = np.zeros((1, 0), dtype=np.int64)
    for j in range(k - 1):
        sums = rows.sum(axis=1)
        parts = []
        for q in range(caps[j] + 1):
            ok = sums + q <= q_hi
            if not ok.any():
                break
            sub = rows[ok]
            parts.append(np.hstack([sub, np.full((len(sub), 1), q, dtype=np.int64)]))
        rows = np.vstack(parts)
        if len(rows) > limit:
            return None
    sums = rows.sum(axis=1)
    lo = np.maximum(0, q_lo - sums)
    hi = np.minimum(caps[-1], q_hi - sums)
    if int(np.maximum(0, hi - lo + 1).sum()) > limit:
        return None
    parts = []
    for Q in range(q_lo, q_hi + 1):
        last = Q - sums
        ok = (last >= 0) & (last <= caps[-1])
        if ok.any():
            parts.append(np.hstack([rows[ok], last[ok][:, None]]))
    if not parts:
        return np.zeros((0, k), dtype=np.int64)
    return np.vstack(parts)


def enumerate_expected(ctx: Context, sources: list[Source], q_lo: int, q_hi: int,
                       limit: int = MAX_ENUM_ROWS) -> dict[str, Any] | None:
    """Risk-ayarlı beklenen toplam etkiyi tüm tahsisler üzerinde KESİN minimize eder.

    Sıralama: (beklenen etki, kullanılan azami risk, tedarikçi sayısı, satın alma) — leksikografik.
    Arama uzayı `limit`i aşarsa None döner (çağıran taraf aday-tabanlı yönteme düşer).
    """
    if not sources:
        return None
    X = _enumerate_rows(sources, q_lo, q_hi, limit)
    if X is None or len(X) == 0:
        return None
    units = np.array([s.unit_cost for s in sources])
    fixed = np.array([s.fixed_cost for s in sources])
    risks = np.array([s.route_risk for s in sources])
    arr = np.array([s.arrival for s in sources])
    used = X > 0
    P = X @ units + used @ fixed
    items_t = list(arr) + [c["eta"] for c in ctx.credited]
    items_p = list(risks) + [c["p_fail"] for c in ctx.credited]
    fixed_q = [c["quantity"] for c in ctx.credited]
    H, S, d = ctx.horizon, ctx.stock, ctx.daily
    cuts = sorted({0.0, H} | {float(t) for t in items_t if 0.0 < t < H})
    n_items = len(items_t)
    ED = np.zeros(len(X))
    D_det = None
    n_scen = 0
    for mask in itertools.product((False, True), repeat=n_items):
        prob = 1.0
        for failed, p in zip(mask, items_p):
            prob *= p if failed else (1.0 - p)
        n_scen += 1
        if prob == 0.0 and any(mask):
            continue
        Dm = np.zeros(len(X))
        for a, b in zip(cuts[:-1], cuts[1:]):
            cum = np.zeros(len(X))
            for i in range(len(sources)):
                if not mask[i] and arr[i] <= a + TOL:
                    cum += X[:, i]
            for j, q in enumerate(fixed_q):
                if not mask[len(sources) + j] and items_t[len(sources) + j] <= a + TOL:
                    cum += q
            level = S - d * a + cum
            seg = b - a
            Dm += np.minimum(seg, np.maximum(0.0, seg - np.maximum(level, 0.0) / d))
        ED += prob * Dm
        if not any(mask):
            D_det = Dm
    EI = P + ctx.penalty * ED
    max_r = np.where(used, risks[None, :], 0.0).max(axis=1)
    n_used = used.sum(axis=1)
    order = np.lexsort((np.round(P, 4), n_used, np.round(max_r, 9), np.round(EI, 4)))
    best = order[0]
    alloc = {s.supplier_id: int(X[best, i]) for i, s in enumerate(sources) if X[best, i] > 0}
    return {"allocation": alloc, "n_allocations": int(len(X)), "n_scenarios": n_scen,
            "expected_impact": float(EI[best]), "X": X, "P": P, "ED": ED, "D": D_det, "EI": EI,
            "max_risk": max_r, "n_used": n_used}


def _alloc_key(alloc: dict[str, int]) -> tuple:
    return tuple(sorted((k, v) for k, v in alloc.items() if v > 0))


# ---------------------------------------------------------------------------
# Yetki / onay kuralları (YBS yetki matrisi ↔ kod birebir)
# ---------------------------------------------------------------------------
def determine_approval(plan: dict[str, Any], ctx: Context, rules: dict[str, Any],
                       policy: dict[str, Any]) -> dict[str, Any]:
    ap = policy.get("approval", {})
    auto_lim = float(rules["auto_approve_budget_limit"])
    mgr_lim = float(rules["manager_approve_budget_limit"])
    budget = float(rules["total_emergency_budget_usd"])
    risk_auto = float(rules["max_acceptable_risk_for_auto"])
    risk_crisis = float(ap.get("crisis_risk_threshold", 0.55))
    prem_lim = float(rules.get("max_budget_overrun_percent_for_auto", 15))
    crit = ctx.criticality
    stock_lvl = int(ap.get("stockout_escalation_level", {}).get(crit, 1))
    unf_lvl = int(ap.get("unfilled_escalation_level", {}).get(crit, 1))
    cost, risk = plan["total_cost"], plan["max_risk"]

    checks = []

    def add(code: str, rule: str, value: str, limit: str, ok: bool, fail_level: int) -> None:
        checks.append({"Kod": code, "Kural": rule, "Plan değeri": value, "Sınır": limit,
                       "Sonuç": "✔ Sağlanıyor" if ok else f"✖ İhlal → {LEVEL_SHORT[fail_level]}",
                       "ok": ok, "fail_level": fail_level})

    add("R1", "Sipariş tutarı ≤ otonom limit", f"${cost:,.0f}", f"${auto_lim:,.0f}", cost <= auto_lim + TOL, 1)
    add("R2", "Sipariş tutarı ≤ yönetici limiti", f"${cost:,.0f}", f"${mgr_lim:,.0f}", cost <= mgr_lim + TOL, 2)
    add("R3", "Sipariş tutarı ≤ toplam acil bütçe", f"${cost:,.0f}", f"${budget:,.0f}", cost <= budget + TOL, 2)
    add("R4", "Azami rota riski ≤ otonom risk sınırı", f"{risk:.2f}", f"{risk_auto:.2f}", risk <= risk_auto + TOL, 1)
    add("R5", "Azami rota riski ≤ kriz risk eşiği", f"{risk:.2f}", f"{risk_crisis:.2f}", risk <= risk_crisis + TOL, 2)
    add("R6", "Maliyet primi (aynı miktarın en ekonomik planına göre) ≤ sınır",
        f"%{plan['cost_premium_pct']:.1f}", f"%{prem_lim:.0f}", plan["cost_premium_pct"] <= prem_lim + 1e-6, 1)
    add("R7", f"Hedef miktar tam karşılanıyor (kritiklik: {crit})", f"{plan['unfilled_qty']} adet eksik", "0 adet",
        plan["unfilled_qty"] == 0, unf_lvl)
    add("R8", f"Ufuk içinde öngörülen stok kesintisi yok (kritiklik: {crit})",
        f"{plan['stockout_days']:.2f} gün", "0 gün", plan["stockout_days"] <= 1e-6, stock_lvl)

    failed = [c for c in checks if not c["ok"]]
    level = max((c["fail_level"] for c in failed), default=0)
    reasons = []
    for c in failed:
        reasons.append(f"{c['Kod']} · {c['Kural']}: {c['Plan değeri']} (sınır {c['Sınır']}) → {LEVEL_SHORT[c['fail_level']]}")
    no_order = plan["quantity"] == 0
    if not reasons:
        reasons.append("Tüm otonom onay koşulları (R1–R8) sağlanıyor; sistem siparişi açar ve denetim izine yazar.")
    sla = ap.get("sla_minutes", {}).get(str(level), 0)
    return {
        "level": level,
        "level_name": "SİPARİŞ GEREKMİYOR" if (no_order and level == 0) else LEVEL_NAMES[level],
        "color": LEVEL_COLORS[level],
        "reasons": reasons,
        "checks": checks,
        "sla_minutes": sla,
        "within_emergency_budget": cost <= budget + TOL,
    }


# ---------------------------------------------------------------------------
# Bileşen analizi: 4 plan + öneri
# ---------------------------------------------------------------------------
def _plan_from(ctx: Context, res: DPResult, Q: int, by_id: dict[str, Source],
               econ_by_q: np.ndarray, normal_by_q: np.ndarray) -> tuple[dict[str, int], dict[str, Any]]:
    alloc = res.allocation(Q)
    return alloc, evaluate_allocation(ctx, alloc, by_id, econ_by_q, normal_by_q)


def analyze_component(data: dict[str, Any], component: dict[str, Any], policy: dict[str, Any],
                      decision_delay_days: float = 0.0, with_candidates: bool = False) -> dict[str, Any]:
    rules = data["governance_rules"]
    ctx = build_context(data, component, policy)
    all_opts = supplier_options(data, component["id"], decision_delay_days)
    active = [s for s in all_opts if s.status == "ACTIVE" and s.max_capacity > 0]
    by_id = {s.supplier_id: s for s in all_opts}
    total_cap = sum(s.max_capacity for s in active)
    q_lo = min(ctx.need_low, total_cap)
    q_hi = min(ctx.need_high, total_cap)
    pen = ctx.penalty
    K_COST, K_DAYS, K_IMPACT = (1.0, 0.0), (0.0, 1.0), (1.0, pen)

    # Ekonomik referans (aynı miktar için en düşük satın alma) ve normal dönem referansı
    econ_res = solve_dp(ctx, active, q_hi, K_COST, K_DAYS)
    econ_by_q = np.where(econ_res.feas, econ_res.P, np.nan)
    all_capable = [s for s in all_opts if s.max_capacity > 0]
    normal_q = min(q_hi, sum(s.max_capacity for s in all_capable))
    normal_res = solve_dp(ctx, all_capable, normal_q, K_COST, K_DAYS)
    normal_by_q = np.full(q_hi + 1, np.nan)
    normal_by_q[: normal_q + 1] = np.where(normal_res.feas, normal_res.P, np.nan)

    no_order = evaluate_allocation(ctx, {}, by_id, econ_by_q, normal_by_q)
    plans: dict[str, dict[str, Any]] = {}
    allocs: dict[str, dict[str, int]] = {}
    notes: list[str] = []

    if not active or q_hi == 0:
        for key in PLAN_KEYS:
            allocs[key], plans[key] = {}, clone(no_order)
        if not active and ctx.need_low > 0:
            notes.append("Bu bileşen için ACTIVE durumda tedarikçi yok; hedef miktar karşılanamıyor.")
    else:
        # 1) En ekonomik
        Q = _best_q(econ_res, q_lo, q_hi, K_COST, K_DAYS)
        allocs["economic"], plans["economic"] = _plan_from(ctx, econ_res, Q, by_id, econ_by_q, normal_by_q)

        # 2) En hızlı: min kesinti → min tamamlanma → min maliyet
        fast_all = solve_dp(ctx, active, q_hi, K_DAYS, K_COST)
        Qf = _best_q(fast_all, q_lo, q_hi, K_DAYS, K_COST)
        d_min = fast_all.D[Qf]
        thresholds = ([-1.0] if q_lo == 0 else []) + sorted({s.arrival for s in active})
        for T in thresholds:  # T = -1 → hiç sipariş vermeme seçeneği (ihtiyaç 0 ise)
            sub = [s for s in active if s.arrival <= T + TOL]
            if sum(s.max_capacity for s in sub) < q_lo:
                continue
            r = solve_dp(ctx, sub, min(q_hi, sum(s.max_capacity for s in sub)), K_DAYS, K_COST)
            Qt = _best_q(r, q_lo, min(q_hi, len(r.feas) - 1), K_DAYS, K_COST)
            if Qt is not None and r.D[Qt] <= d_min + 1e-9:
                allocs["fastest"], plans["fastest"] = _plan_from(ctx, r, Qt, by_id, econ_by_q, normal_by_q)
                break

        # 3) En düşük risk: kullanılan azami risk en düşük → toplam etki en düşük
        risk_levels = ([-1.0] if q_lo == 0 else []) + sorted({s.route_risk for s in active})
        for rk in risk_levels:  # rk = -1 → hiç sipariş vermeme seçeneği (ihtiyaç 0 ise)
            sub = [s for s in active if s.route_risk <= rk + TOL]
            cap = sum(s.max_capacity for s in sub)
            if cap < q_lo:
                continue
            r = solve_dp(ctx, sub, min(q_hi, cap), K_IMPACT, K_DAYS)
            Qr = _best_q(r, q_lo, min(q_hi, cap), K_IMPACT, K_DAYS)
            if Qr is not None:
                allocs["safest"], plans["safest"] = _plan_from(ctx, r, Qr, by_id, econ_by_q, normal_by_q)
                break

        # 4) Dengeli / Önerilen: risk-ayarlı beklenen toplam etki (satın alma + beklenen kesinti cezası)
        #    TÜM tamsayı tahsisler vektörel olarak taranarak kesin minimize edilir.
        enum = enumerate_expected(ctx, active, q_lo, q_hi)
        if enum is not None:
            a = enum["allocation"]
            allocs["recommended"] = a
            plans["recommended"] = evaluate_allocation(ctx, a, by_id, econ_by_q, normal_by_q)
            notes.append(f"Önerilen plan için {enum['n_allocations']:,} farklı tamsayı tahsis × "
                         f"{enum['n_scenarios']} başarısızlık senaryosu tek tek hesaplandı (kesin optimum).")
        else:
            # Çok büyük arama uzayı: her tedarikçi kombinasyonunun kesin DP planı arasından seçim.
            cand: dict[tuple, tuple[dict[str, int], dict[str, Any]]] = {}
            for key in ("economic", "fastest", "safest"):
                cand[_alloc_key(allocs[key])] = (allocs[key], plans[key])
            pool = sorted(active, key=lambda s: s.route_risk)[:MAX_SUBSET_SUPPLIERS]
            for r_size in range(1, len(pool) + 1):
                for subset in itertools.combinations(pool, r_size):
                    cap = sum(s.max_capacity for s in subset)
                    if cap < q_lo:
                        continue
                    r = solve_dp(ctx, list(subset), min(q_hi, cap), K_IMPACT, K_DAYS)
                    Qb = _best_q(r, q_lo, min(q_hi, cap), K_IMPACT, K_DAYS)
                    if Qb is None:
                        continue
                    a = r.allocation(Qb)
                    k = _alloc_key(a)
                    if k not in cand:
                        cand[k] = (a, evaluate_allocation(ctx, a, by_id, econ_by_q, normal_by_q))

            def rank(item):
                _, p = item
                return (round(p["expected_impact"], 4), round(p["max_risk"], 9), p["n_suppliers"],
                        round(p["total_cost"], 4))

            allocs["recommended"], plans["recommended"] = min(cand.values(), key=rank)
            notes.append(f"Arama uzayı çok büyük olduğundan {len(cand)} kesin-optimal aday plan "
                         f"(her tedarikçi kombinasyonu için) risk-ayarlı olarak karşılaştırıldı.")
        if total_cap < ctx.need_low:
            notes.append(f"Aktif kapasite ({total_cap} adet) hedef ihtiyacın ({ctx.need_low} adet) altında; "
                         f"{ctx.need_low - total_cap} adet karşılanamıyor.")

    for key in PLAN_KEYS:
        plans[key]["approval"] = determine_approval(plans[key], ctx, rules, policy)
        plans[key]["label"] = PLAN_LABELS[key]

    # Mevcut durum (As-Is) karşılaştırması: aynı öneri, karar 48 saat geç verilseydi
    as_is_days = float(policy.get("modeling", {}).get("as_is_decision_hours", 48)) / 24.0
    rec = plans["recommended"]
    shifted = [(t + as_is_days, q) for t, q in
               [(l["arrival_day"], l["quantity"]) for l in rec["allocations"]]] + list(ctx.fixed_arrivals)
    as_is_D = time_below(ctx.stock, ctx.daily, ctx.horizon, shifted)

    dos = ctx.stock / ctx.daily
    th = rules
    if dos <= th["critical_days_of_supply_threshold"] + TOL:
        status = "KRİTİK"
    elif dos <= th["warning_days_of_supply_threshold"] + TOL:
        status = "UYARI"
    else:
        status = "NORMAL"
    min_D = plans["fastest"]["stockout_days"]
    metrics = {
        "days_of_supply": dos,
        "days_to_safety_stock": max(0.0, (ctx.stock - ctx.safety) / ctx.daily),
        "stockout_day": dos,
        "stockout_date": day_to_date(data, dos),
        "target_replenishment_qty": ctx.need_low,
        "target_without_credit": ctx.need_high,
        "credited_in_transit": ctx.credited,
        "horizon_days": ctx.horizon,
        "status": status,
        "criticality": ctx.criticality,
        "active_capacity": total_cap,
        "fastest_arrival": min((s.arrival for s in active), default=None),
        "unavoidable_stockout_days": min_D,
        "no_order_stockout_days": no_order["stockout_days"],
        "no_order_penalty": no_order["stockout_penalty"],
        "as_is_stockout_days": as_is_D,
        "as_is_penalty": as_is_D * ctx.penalty,
        "as_is_extra_penalty": max(0.0, as_is_D - rec["stockout_days"]) * ctx.penalty,
        "daily_penalty": ctx.penalty,
    }
    out = {
        "component": component,
        "context": ctx,
        "metrics": metrics,
        "supplier_options": all_opts,
        "plans": plans,
        "allocations": allocs,
        "recommended_key": "recommended",
        "recommended": plans["recommended"],
        "notes": notes,
        "econ_by_q": econ_by_q,
        "normal_by_q": normal_by_q,
        "sources_by_id": by_id,
        "active_sources": active,
    }
    if with_candidates:
        out["portfolio_candidates"] = _portfolio_candidates(ctx, active, by_id, q_hi, econ_by_q, normal_by_q,
                                                            allocs, plans)
    return out


# ---------------------------------------------------------------------------
# Portföy optimizasyonu (toplam acil bütçe tavanı altında)
# ---------------------------------------------------------------------------
def _portfolio_candidates(ctx, active, by_id, q_hi, econ_by_q, normal_by_q, allocs, plans) -> dict[str, Any]:
    """Portföy için (satın alma, beklenen etki) Pareto cephesi.

    Arama uzayı uygunsa 0..hedef arası TÜM tamsayı tahsisler taranır → cephe kesindir.
    Aksi halde her miktar için kesin DP planları (en ucuz / en düşük etki) aday alınır.
    """
    cands: dict[tuple, dict[str, Any]] = {(): evaluate_allocation(ctx, {}, by_id, econ_by_q, normal_by_q)}
    for key in PLAN_KEYS:
        cands.setdefault(_alloc_key(allocs[key]), plans[key])
    exact = True
    if active and q_hi > 0:
        enum = enumerate_expected(ctx, active, 0, q_hi)
        if enum is not None:
            P, EI, X = enum["P"], enum["EI"], enum["X"]
            order = np.lexsort((EI, P))
            ei_sorted = EI[order]
            prev_min = np.concatenate([[np.inf], np.minimum.accumulate(ei_sorted)[:-1]])
            keep = order[ei_sorted < prev_min - 1e-6]
            for idx in keep:
                a = {s.supplier_id: int(X[idx, i]) for i, s in enumerate(active) if X[idx, i] > 0}
                k = _alloc_key(a)
                if k not in cands:
                    cands[k] = evaluate_allocation(ctx, a, by_id, econ_by_q, normal_by_q)
        else:
            exact = False
            for k1, k2 in (((1.0, 0.0), (0.0, 1.0)), ((1.0, ctx.penalty), (0.0, 1.0))):
                r = solve_dp(ctx, active, q_hi, k1, k2)
                step = max(1, q_hi // 400)
                for Q in sorted(set(range(0, q_hi + 1, step)) | {ctx.need_low if ctx.need_low <= q_hi else q_hi, q_hi}):
                    if not r.feas[Q]:
                        continue
                    a = r.allocation(Q)
                    k = _alloc_key(a)
                    if k not in cands:
                        cands[k] = evaluate_allocation(ctx, a, by_id, econ_by_q, normal_by_q)
    return {"plans": list(cands.values()), "exact": exact}


def _pareto(points: list[tuple[float, float, Any]]) -> list[tuple[float, float, Any]]:
    """(maliyet, amaç) çiftlerinde baskın olmayanları tutar (ikisi de küçük iyi)."""
    pts = sorted(points, key=lambda x: (round(x[0], 6), round(x[1], 6)))
    out: list[tuple[float, float, Any]] = []
    best = math.inf
    for c, v, ref in pts:
        if v < best - 1e-6:
            out.append((c, v, ref))
            best = v
    return out


def optimize_portfolio(data: dict[str, Any], policy: dict[str, Any], budget: float | None = None,
                       analyses: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Çoklu-seçim sırt çantası: Σ satın alma ≤ bütçe iken Σ risk-ayarlı beklenen etki minimize edilir.

    Her bileşen için aday kümesi: sipariş yok, 4 adlandırılmış plan ve 0..hedef arası HER miktar
    için kesin en ucuz ve kesin en düşük etkili tahsis. Aday kümeleri Pareto cephesine indirgenir
    ve cepheler birleştirilerek aday kümesi üzerinde KESİN optimum bulunur.
    """
    if budget is None:
        budget = float(data["governance_rules"]["total_emergency_budget_usd"])
    if analyses is None:
        analyses = {c["id"]: analyze_component(data, c, policy, with_candidates=True) for c in data["components"]}
    frontier: list[tuple[float, float, tuple]] = [(0.0, 0.0, ())]
    all_exact = True
    for comp in data["components"]:
        an = analyses[comp["id"]]
        pc = an.get("portfolio_candidates") or {"plans": [an["recommended"]], "exact": False}
        cands = pc["plans"]
        all_exact = all_exact and pc["exact"]
        pts = _pareto([(p["total_cost"], p["expected_impact"], p) for p in cands])
        merged = [(c1 + c2, v1 + v2, ch + ((comp["id"], p),))
                  for c1, v1, ch in frontier for c2, v2, p in pts]
        frontier = _pareto(merged)
    within = [f for f in frontier if f[0] <= budget + TOL]
    curve = [(f[0], f[1]) for f in frontier]
    if not within:
        return {"feasible": False, "budget": budget, "curve": curve}
    best = min(within, key=lambda x: (round(x[1], 4), round(x[0], 4)))
    chosen = dict(best[2])
    rec_total = sum(analyses[c["id"]]["recommended"]["total_cost"] for c in data["components"])
    rec_impact = sum(analyses[c["id"]]["recommended"]["expected_impact"] for c in data["components"])
    return {
        "feasible": True,
        "budget": budget,
        "chosen": chosen,
        "total_cost": best[0],
        "total_expected_impact": best[1],
        "unconstrained_cost": rec_total,
        "unconstrained_expected_impact": rec_impact,
        "budget_gap_unconstrained": rec_total - budget,
        "frontier_size": len(frontier),
        "exact": all_exact,
        "curve": curve,
    }


# ---------------------------------------------------------------------------
# Senaryo üzerinde değişiklikler (What-If) — veri dosyası değişmez
# ---------------------------------------------------------------------------
def apply_disruption_delay(data: dict[str, Any], delay_days: float) -> None:
    """Liman kesinti süresini değiştirir: gecikmiş sevkiyatların revize ETA'sı = orijinal ETA + kesinti."""
    data["disruption_event"]["expected_delay_days"] = delay_days
    for c in data["components"]:
        t = c.get("in_transit_delayed")
        if t:
            t["revised_eta_days"] = float(t["original_eta_days"]) + float(delay_days)


# ---------------------------------------------------------------------------
# Veri kalitesi doğrulaması ve zenginleştirme
# ---------------------------------------------------------------------------
def validate_scenario(data: dict[str, Any]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []

    def add(level: str, field: str, msg: str) -> None:
        issues.append({"Seviye": level, "Alan": field, "Bulgu": msg})

    comp_ids = [c["id"] for c in data["components"]]
    sup_ids = [s["id"] for s in data["suppliers"]]
    if len(set(comp_ids)) != len(comp_ids):
        add("HATA", "components.id", "Tekrarlanan bileşen kimliği var.")
    if len(set(sup_ids)) != len(sup_ids):
        add("HATA", "suppliers.id", "Tekrarlanan tedarikçi kimliği var.")
    g = data["governance_rules"]
    if not g["auto_approve_budget_limit"] < g["manager_approve_budget_limit"] <= g["total_emergency_budget_usd"]:
        add("HATA", "governance_rules", "Limit sıralaması otonom < yönetici ≤ acil bütçe olmalı.")
    if not g["critical_days_of_supply_threshold"] < g["warning_days_of_supply_threshold"]:
        add("HATA", "governance_rules", "Kritik eşik uyarı eşiğinden küçük olmalı.")
    if not 0 <= g["max_acceptable_risk_for_auto"] <= 1:
        add("HATA", "governance_rules.max_acceptable_risk_for_auto", "Risk eşiği 0–1 aralığında olmalı.")

    delay = data["disruption_event"].get("expected_delay_days")
    for c in data["components"]:
        p = f"components[{c['id']}]"
        if c["daily_consumption"] <= 0:
            add("HATA", p, "Günlük tüketim > 0 olmalı.")
        if c["current_stock"] < 0 or c["safety_stock"] < 0:
            add("HATA", p, "Stok değerleri negatif olamaz.")
        if c["current_stock"] < c["safety_stock"]:
            add("UYARI", p, "Mevcut stok zaten güvenlik stoğunun altında.")
        n_alt = sum(1 for s in data["suppliers"] if c["id"] in s.get("capabilities", {}) and s["status"] == "ACTIVE")
        if n_alt < 2:
            add("UYARI", p, f"Yalnızca {n_alt} aktif alternatif tedarikçi var (MVP en az 2 ister).")
        t = c.get("in_transit_delayed")
        if t:
            if t["supplier_id"] not in sup_ids:
                add("HATA", f"{p}.in_transit_delayed", "Tanımsız tedarikçiye referans.")
            elif c["id"] not in get_supplier(data, t["supplier_id"]).get("capabilities", {}):
                add("UYARI", f"{p}.in_transit_delayed", "Sevkiyatın tedarikçisi bu bileşeni sağlayamıyor görünüyor.")
            if delay is not None and abs(t["revised_eta_days"] - (t["original_eta_days"] + delay)) > TOL:
                add("UYARI", f"{p}.in_transit_delayed",
                    f"Revize ETA ({t['revised_eta_days']}) ≠ orijinal ETA + kesinti ({t['original_eta_days']} + {delay}).")
    for s in data["suppliers"]:
        p = f"suppliers[{s['id']}]"
        if not 0 <= s["route_disruption_risk"] <= 1 or not 0 <= s["reliability_score"] <= 1:
            add("HATA", p, "Risk ve güvenilirlik 0–1 aralığında olmalı.")
        if s["lead_time_days"] < 0 or s["fixed_shipping_cost_usd"] < 0:
            add("HATA", p, "Teslim süresi ve sabit nakliye negatif olamaz.")
        for cid, cap in s.get("capabilities", {}).items():
            if cid not in comp_ids:
                add("HATA", f"{p}.capabilities", f"Tanımsız bileşen: {cid}")
            if cap["unit_cost"] <= 0 or cap["max_capacity"] < 0:
                add("HATA", f"{p}.capabilities.{cid}", "Birim fiyat > 0 ve kapasite ≥ 0 olmalı.")
    ev = data["disruption_event"]
    for sid in ev.get("affected_supplier_ids", []):
        if sid not in sup_ids:
            add("HATA", "disruption_event", f"Tanımsız tedarikçi: {sid}")
            continue
        s = get_supplier(data, sid)
        if s["status"] != "DISRUPTED":
            add("UYARI", "disruption_event", f"{sid} kesintiden etkilenmiş ama durumu {s['status']}.")
        if s["route_mode"] not in ev.get("affected_route_modes", []):
            add("UYARI", "disruption_event", f"{sid} rotası ({s['route_mode']}) etkilenen modlarda değil.")
    for preset in data.get("stress_test_presets", []):
        for path, val in preset.get("changes", {}).items():
            if path.endswith("daily_consumption"):
                cid = path.split(".")[0]
                if cid in comp_ids:
                    base = get_component(data, cid)["daily_consumption"]
                    pct = (val / base - 1) * 100
                    if abs(pct - 40) > 0.5:
                        add("BİLGİ", f"stress_test_presets[{preset['id']}]",
                            f"{cid}: {base} → {val} = %{pct:.1f} artış (tam %40 = {base * 1.4:g}).")
    if "max_budget_overrun_percent_for_auto" in g:
        add("BİLGİ", "governance_rules.max_budget_overrun_percent_for_auto",
            f"Kural R6 olarak uygulanıyor: otonom onayda plan, aynı miktarın en ekonomik aktif planından "
            f"en fazla %{g['max_budget_overrun_percent_for_auto']} pahalı olabilir.")
    if g.get("override_requires_reason"):
        add("BİLGİ", "governance_rules.override_requires_reason", "Override ve red işlemlerinde gerekçe zorunlu tutuluyor.")
    if not any(i["Seviye"] in ("HATA", "UYARI") for i in issues):
        add("BİLGİ", "genel", "Yapısal hata veya tutarsızlık bulunmadı.")
    return issues


def enrich_scenario(data: dict[str, Any], policy: dict[str, Any],
                    analyses: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Ham veriyi değiştirmeden türetilmiş analitik alanlar ekler (ayrı çıktı)."""
    if analyses is None:
        analyses = {c["id"]: analyze_component(data, c, policy) for c in data["components"]}
    out = {"source_scenario_id": data["scenario_id"], "generated_by": "Relay KDS v2",
           "simulation_date": data["simulation_date"], "policy_id": policy.get("policy_id"), "components": []}
    for c in data["components"]:
        an = analyses[c["id"]]
        m, rec = an["metrics"], an["recommended"]
        out["components"].append({
            "id": c["id"], "name": c["name"],
            "days_of_supply": round(m["days_of_supply"], 4),
            "stockout_date_without_action": m["stockout_date"],
            "status": m["status"],
            "target_replenishment_qty": m["target_replenishment_qty"],
            "active_alternative_count": sum(1 for s in an["supplier_options"] if s.status == "ACTIVE"),
            "active_capacity": m["active_capacity"],
            "no_order_stockout_days": round(m["no_order_stockout_days"], 4),
            "no_order_penalty_usd": round(m["no_order_penalty"], 2),
            "unavoidable_stockout_days": round(m["unavoidable_stockout_days"], 4),
            "recommended_plan": {
                "allocations": [{"supplier_id": l["supplier_id"], "quantity": l["quantity"],
                                 "arrival_day": l["arrival_day"], "line_cost_usd": l["line_cost"]}
                                for l in rec["allocations"]],
                "total_cost_usd": rec["total_cost"],
                "stockout_days": round(rec["stockout_days"], 4),
                "expected_stockout_days": round(rec["expected_stockout_days"], 4),
                "expected_impact_usd": round(rec["expected_impact"], 2),
                "approval_level": rec["approval"]["level_name"],
            },
        })
    return out


# ---------------------------------------------------------------------------
# KPI'lar
# ---------------------------------------------------------------------------
def compute_kpis(data: dict[str, Any], policy: dict[str, Any], analyses: dict[str, dict[str, Any]],
                 audit_log: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    comps = data["components"]
    n = len(comps)
    recs = [analyses[c["id"]]["recommended"] for c in comps]
    so_after = sum(1 for p in recs if p["stockout_days"] > 1e-6)
    so_before = sum(1 for c in comps if analyses[c["id"]]["metrics"]["no_order_stockout_days"] > 1e-6)
    crit = [c for c in comps if c.get("criticality_level") == "CRITICAL"]
    crit_so = sum(1 for c in crit if analyses[c["id"]]["recommended"]["stockout_days"] > 1e-6)
    tgt = policy.get("kpi_targets", {})
    sla = policy.get("approval", {}).get("sla_minutes", {})
    times = [float(sla.get(str(p["approval"]["level"]), 0)) for p in recs if p["quantity"] > 0]
    avg_t = sum(times) / len(times) if times else 0.0
    as_is_h = float(policy.get("modeling", {}).get("as_is_decision_hours", 48))
    total = sum(p["total_cost"] for p in recs)
    normal = sum((p["normal_cost_same_qty"] or 0.0) for p in recs)
    econ = sum((p["economic_cost_same_qty"] or 0.0) for p in recs)
    dev = (total - normal) / normal * 100 if normal > 0 else 0.0
    avoided = sum(analyses[c["id"]]["metrics"]["as_is_extra_penalty"] for c in comps)
    auto_n = sum(1 for p in recs if p["approval"]["level"] == 0 and p["quantity"] > 0)
    ordered = sum(1 for p in recs if p["quantity"] > 0)
    decisions = [e for e in (audit_log or []) if e.get("Aksiyon") in ("ONAYLANDI", "OTONOM UYGULANDI", "OVERRIDE", "REDDEDİLDİ", "GERİ ALINDI")]
    overrides = [e for e in decisions if e["Aksiyon"] in ("OVERRIDE", "REDDEDİLDİ", "GERİ ALINDI")]
    acc = (1 - len(overrides) / len(decisions)) * 100 if decisions else None
    return [
        {"KPI": "Kritik Stok Tükenme Oranı", "Kategori": "Operasyonel",
         "Formül": "(Öneri sonrası ufukta kesinti yaşayan bileşen / Toplam bileşen) × 100",
         "Değer": f"%{so_after / n * 100:.0f}  (aksiyonsuz: %{so_before / n * 100:.0f})",
         "Hedef": f"≤ %{tgt.get('stockout_rate_percent_max', 0)}",
         "Durum": "✔" if so_after / n * 100 <= tgt.get("stockout_rate_percent_max", 0) + 1e-9 else "✖",
         "Kaynak": "Bileşen kararı · stok zaman çizelgesi"},
        {"KPI": "Kritik Görev Koruma Oranı", "Kategori": "Operasyonel",
         "Formül": "(Kesintisiz korunan CRITICAL bileşen / Toplam CRITICAL bileşen) × 100",
         "Değer": f"%{(len(crit) - crit_so) / len(crit) * 100:.0f}" if crit else "—",
         "Hedef": "≥ %95", "Durum": "✔" if (not crit or (len(crit) - crit_so) / len(crit) >= 0.95) else "✖",
         "Kaynak": "Önerilen planlar"},
        {"KPI": "Ortalama Kriz Karar Süresi", "Kategori": "Süreç",
         "Formül": "Σ(Onay seviyesinin SLA süresi) / Sipariş gerektiren karar sayısı",
         "Değer": f"{avg_t:.0f} dk  (As-Is: {as_is_h:.0f} saat)",
         "Hedef": f"≤ {tgt.get('decision_time_minutes_max', 15)} dk",
         "Durum": "✔" if avg_t <= tgt.get("decision_time_minutes_max", 15) + 1e-9 else "✖",
         "Kaynak": "Yetki matrisi SLA · denetim izi"},
        {"KPI": "Acil Tedarik Maliyet Sapması", "Kategori": "Finansal",
         "Formül": "((Acil plan maliyeti − Normal dönem en ucuz maliyet) / Normal dönem maliyet) × 100",
         "Değer": f"%{dev:.1f}  (${total - normal:,.0f})",
         "Hedef": f"≤ %{tgt.get('emergency_cost_deviation_percent_max', 18)}",
         "Durum": "✔" if dev <= tgt.get("emergency_cost_deviation_percent_max", 18) + 1e-9 else "✖",
         "Kaynak": "Maliyet karşılaştırma paneli"},
        {"KPI": "Hızla Önlenen Kesinti Maliyeti", "Kategori": "İş değeri",
         "Formül": f"Σ[(Karar {as_is_h:.0f} saat gecikseydi kesinti − Relay kesinti) × Günlük ceza]",
         "Değer": f"${avoided:,.0f}", "Hedef": "> $0", "Durum": "✔" if avoided > 0 else "—",
         "Kaynak": "As-Is / To-Be simülasyonu"},
        {"KPI": "Otonom Karar Kapsamı", "Kategori": "Yönetişim",
         "Formül": "(Seviye 0 onaylı sipariş / Sipariş gerektiren karar) × 100",
         "Değer": f"%{auto_n / ordered * 100:.0f}  ({auto_n}/{ordered})" if ordered else "—",
         "Hedef": "Bilgi amaçlı", "Durum": "—", "Kaynak": "Yetki matrisi"},
        {"KPI": "Otonom Karar İsabet / Override Oranı", "Kategori": "Yönetişim",
         "Formül": "(İnsan tarafından değiştirilmeyen öneri / Toplam karar) × 100",
         "Değer": (f"%{acc:.0f}  ({len(decisions) - len(overrides)}/{len(decisions)})" if acc is not None
                   else "Henüz karar kaydı yok"),
         "Hedef": f"≥ %{tgt.get('autonomous_accuracy_percent_min', 85)}",
         "Durum": ("✔" if acc >= tgt.get("autonomous_accuracy_percent_min", 85) else "✖") if acc is not None else "—",
         "Kaynak": "Denetim izi (audit log)"},
    ]


def analyze_all(data: dict[str, Any], policy: dict[str, Any], with_candidates: bool = False) -> dict[str, dict[str, Any]]:
    return {c["id"]: analyze_component(data, c, policy, with_candidates=with_candidates) for c in data["components"]}
