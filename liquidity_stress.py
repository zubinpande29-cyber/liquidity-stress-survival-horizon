"""Liquidity stress test: cash-flow ladder, survival horizon, reverse stress, CFP, LCR cross-check.
STYLIZED bank (USD mn), NOT real data. Run: python3 liquidity_stress.py  (deterministic, seed=7)."""
import json, os, numpy as np, pandas as pd
from scipy.optimize import brentq

HERE = os.path.dirname(os.path.abspath(__file__))
H = 364                                   # horizon in days (daily internally)
DAYS = np.arange(1, H + 1)
# Ladder buckets: days 1..90 daily, then 7-day buckets to day 363 (39 weeks) + final day
BUCKET_ENDS = list(range(1, 91)) + list(range(97, 364, 7)) + [364]

# ---- Stylized balance sheet (USD mn) ----
LOANS = 60000.0
NON_BUFFER_SEC = 5000.0
UNDRAWN = 10000.0
NMD = {"retail_stable": 25000.0, "retail_less_stable": 15000.0,
       "operational_corp": 8000.0, "nonop_wholesale_dep": 6000.0}
TERM_DEP = 12000.0
WHOLESALE = 15000.0
# Buffer: class -> (market value, base haircut, monetization lag days)
BUFFER = {"L1_cash": (2500.0, 0.00, 0), "L1_securities": (4000.0, 0.02, 0),
          "L2A": (1500.0, 0.15, 2), "L2B": (500.0, 0.25, 2),
          "loans_CB_window": (5000.0, 0.20, 5)}
HC_SHOCK_MARKET = {"L1_cash": 0.0, "L1_securities": 0.03, "L2A": 0.10, "L2B": 0.15, "loans_CB_window": 0.10}

# w1 = share of segment balance lost in week 1; tau = decay days of the run-off curve
NMD_W1 = {  # scenario -> segment -> week-1 run-off
    "baseline": {k: 0.0 for k in NMD},
    "idiosyncratic": {"retail_stable": 0.03, "retail_less_stable": 0.07, "operational_corp": 0.05, "nonop_wholesale_dep": 0.30},
    "market_wide": {"retail_stable": 0.01, "retail_less_stable": 0.02, "operational_corp": 0.02, "nonop_wholesale_dep": 0.12},
    "combined": {"retail_stable": 0.04, "retail_less_stable": 0.09, "operational_corp": 0.07, "nonop_wholesale_dep": 0.35},
}
SCEN = {  # rollover of maturing TD/wholesale, undrawn draw (cum, tau), margin, hc shock on/off, loan inflow factor
    "baseline":      dict(td_roll=1.00, ws_roll=1.00, draw=0.00, cp_call=0.0,    vm_daily=0.0,  vm_days=0,  hc=0.0, loan_in=1.00),
    "idiosyncratic": dict(td_roll=0.90, ws_roll=0.50, draw=0.05, cp_call=1200.0, vm_daily=0.0,  vm_days=0,  hc=0.0, loan_in=0.75),
    "market_wide":   dict(td_roll=0.97, ws_roll=0.75, draw=0.03, cp_call=0.0,    vm_daily=60.0, vm_days=10, hc=1.0, loan_in=0.75),
    "combined":      dict(td_roll=0.88, ws_roll=0.30, draw=0.08, cp_call=1200.0, vm_daily=60.0, vm_days=10, hc=1.0, loan_in=0.60),
}
TAU = 15.0

def _lump(rng, n=H):
    x = rng.lognormal(0, 0.5, n); return x / x.mean()

def contractual(seed=7):
    """Gross contractual flows by product, no rollover assumptions (USD mn/day)."""
    rng = np.random.default_rng(seed)
    # front-loaded hazards for wholesale/TD (short-tenor concentration)
    ws_haz = np.where(DAYS <= 30, 0.0050, np.where(DAYS <= 90, 0.0030, 0.0015))
    td_haz = np.where(DAYS <= 90, 0.0020, 0.0015)
    f = {
        "loan_repayments": LOANS * (1 / (3.5 * 365) + 0.05 / 365) * _lump(rng),   # principal (3.5y WAM) + interest
        "securities_maturities": NON_BUFFER_SEC / (2.5 * 365) * _lump(rng),
        "td_maturities": TERM_DEP * td_haz * _lump(rng),
        "wholesale_maturities": WHOLESALE * ws_haz * _lump(rng),
    }
    f["td_maturities"] *= min(1.0, 1.0)
    return f

def nmd_cum(w1, m=1.0):
    """Cumulative run-off fraction curve: min(1, m*Rinf*(1-exp(-t/tau))), Rinf s.t. week-1 = w1."""
    rinf = w1 / (1 - np.exp(-7 / TAU))
    return np.minimum(1.0, m * rinf * (1 - np.exp(-DAYS / TAU)))

def haircuts(sc, sev):
    add = SCEN[sc]["hc"] * sev
    return {k: min(0.95, BUFFER[k][1] + add * HC_SHOCK_MARKET[k]) for k in BUFFER}

def buffer_available(sc, sev=1.0, extra=None):
    """Cash-equivalent buffer available by day t (post-haircut, after monetization lag)."""
    hc = haircuts(sc, sev)
    avail = np.zeros(H)
    items = [(BUFFER[k][0], hc[k], BUFFER[k][2]) for k in BUFFER]
    if extra: items += extra
    for mv, h, lag in items:
        avail += np.where(DAYS >= lag, mv * (1 - h), 0.0)
    return avail

def ladder(sc, sev=1.0, m=1.0, seed=7):
    """Daily flows (USD mn, +in/-out) by product for scenario sc, severity sev, extra NMD run-off multiplier m."""
    p = SCEN[sc]; c = contractual(seed)
    S = lambda x: min(1.0, x * sev)
    rows = {}
    rows["loan_repayments"] = c["loan_repayments"] * (1 - min(0.5, (1 - p["loan_in"]) * sev))
    rows["securities_maturities"] = c["securities_maturities"]
    rows["td_maturities_out"] = -c["td_maturities"]
    rows["td_rollover_in"] = c["td_maturities"] * (1 - S(1 - p["td_roll"]))
    rows["wholesale_maturities_out"] = -c["wholesale_maturities"]
    rows["wholesale_rollover_in"] = c["wholesale_maturities"] * (1 - S(1 - p["ws_roll"]))
    for seg, bal in NMD.items():
        cum = nmd_cum(min(1.0, NMD_W1[sc][seg] * sev), m)
        rows[f"nmd_runoff_{seg}"] = -bal * np.diff(np.concatenate([[0.0], cum]))
    dcum = np.diff(np.concatenate([[0.0], np.minimum(1.0, S(p["draw"]) * (1 - np.exp(-DAYS / TAU)) / (1 - np.exp(-30 / TAU)))]))
    rows["undrawn_commitment_draws"] = -UNDRAWN * dcum
    marg = np.zeros(H); marg[0] += p["cp_call"] * sev
    marg[:p["vm_days"]] += p["vm_daily"] * sev
    rows["derivatives_margin"] = -marg
    return pd.DataFrame(rows, index=DAYS)

def analyse(sc, sev=1.0, m=1.0, extra=None, seed=7):
    fl = ladder(sc, sev, m, seed)
    infl = fl.clip(lower=0).sum(axis=1); outfl = -fl.clip(upper=0).sum(axis=1)
    net = infl - outfl
    gap = net.cumsum()
    buf = pd.Series(buffer_available(sc, sev, extra), index=DAYS)
    pos = gap + buf
    return dict(flows=fl, inflow=infl, outflow=outfl, net=net, gap=gap, buffer=buf, position=pos)

def survival_horizon(pos):
    """First ladder-bucket end (day) where buffer-adjusted position < 0; H if never (censored)."""
    for d in BUCKET_ENDS:
        if pos.loc[d] < 0: return d
    return H

def sh(sc, sev=1.0, m=1.0, extra=None):
    return survival_horizon(analyse(sc, sev, m, extra)["position"])

def min_headroom(pos): return float(pos.min())

def reverse_stress(sc="combined", sev=1.0, horizon=30):
    """Smallest NMD run-off multiplier m at which the position turns negative on or before day horizon-1
    (=> SH < horizon). Continuous f(m)=min_{t<horizon} position(t); brentq root of f=0."""
    f = lambda m: float(analyse(sc, sev, m)["position"].loc[1:horizon - 1].min())
    lo, hi = 0.0, 1.0
    if f(lo) < 0: return 0.0
    while f(hi) > 0 and hi < 64: hi *= 2
    if f(hi) > 0: return float("nan")
    return brentq(f, lo, hi, xtol=1e-6)

# ---- Contingency funding plan (capacity beyond the counted buffer) ----
CFP = [  # name, capacity (MV), haircut, lag days
    ("Repo Level-1 (investment-book govts)", 3000.0, 0.03, 1),
    ("Sell Level-2 (trading-book covered/corp bonds)", 1500.0, 0.20, 2),
    ("Central-bank borrowing vs extra loan collateral", 4000.0, 0.25, 3),
]
def cfp_extra(names, sc, sev=1.0):
    add = SCEN[sc]["hc"] * sev * 0.05   # secured funding tightens: +5pp haircut per unit market severity
    return [(mv, min(0.95, h + add), lag) for n, mv, h, lag in CFP if n in names]

def cfp_table(sev=1.0):
    rows = []
    for sc in ["idiosyncratic", "market_wide", "combined"]:
        base = analyse(sc, sev)["position"]; r = {"scenario": sc, "no_action": survival_horizon(base)}
        acc = []
        for n, *_ in CFP:
            acc.append(n); r[f"+ {n.split(' (')[0].split(' vs')[0]}"] = survival_horizon(analyse(sc, sev, extra=cfp_extra(acc, sc, sev))["position"])
        r["min_headroom_all_actions"] = round(min_headroom(analyse(sc, sev, extra=cfp_extra(acc, sc, sev))["position"]), 0)
        rows.append(r)
    return pd.DataFrame(rows)

# ---- LCR (30-day) from the same ladder ----
def lcr(sc, sev=1.0):
    """LCR = HQLA / net 30d outflows, inflows capped at 75% of outflows. HQLA excludes the loan-pledge line,
    L2 capped at 40% of HQLA, L2B at 15% (simplified Basel). Outflows/inflows from the SAME ladder (days 1-30)."""
    hc = haircuts(sc, sev)
    l1 = sum(BUFFER[k][0] * (1 - hc[k]) for k in ["L1_cash", "L1_securities"])
    l2a = BUFFER["L2A"][0] * (1 - hc["L2A"]); l2b = BUFFER["L2B"][0] * (1 - hc["L2B"])
    l2b = min(l2b, 0.15 / 0.85 * (l1 + l2a)); l2 = min(l2a + l2b, 2 / 3 * l1)
    hqla = l1 + l2
    a = analyse(sc, sev); fl = a["flows"].loc[1:30]
    # exclude rollover lines from inflows for LCR (rolled funding is not a new inflow: net it against maturities)
    out = -(fl["td_maturities_out"] + fl["td_rollover_in"]).clip(upper=0).sum() \
          - (fl["wholesale_maturities_out"] + fl["wholesale_rollover_in"]).clip(upper=0).sum()
    out += -fl[[c for c in fl if c.startswith("nmd_")] + ["undrawn_commitment_draws", "derivatives_margin"]].sum().sum()
    inn = fl[["loan_repayments", "securities_maturities"]].sum().sum()
    net = out - min(inn, 0.75 * out)
    return dict(hqla=hqla, outflows_30d=out, inflows_30d=inn, net_outflows=net, lcr=hqla / net if net > 0 else float("inf"))

EWI = pd.DataFrame([
    ("Wholesale funding rollover rate (7d)", "<90%", "<70%", "Treasury daily"),
    ("Retail less-stable deposit net outflow (5d)", ">1.5% of segment", ">4%", "Deposit ops"),
    ("Non-operational corporate deposit outflow (3d)", ">5%", ">15%", "Deposit ops"),
    ("Unsecured funding spread vs peers (5y CDS / bond)", "+50bp", "+150bp", "Market data"),
    ("Rating outlook change / trigger proximity", "Negative outlook", "Downgrade", "Risk"),
    ("Derivatives VM/IM calls vs 10d avg", ">2x", ">5x", "Collateral mgmt"),
    ("Undrawn commitment utilisation", ">+2pp in 1w", ">+5pp", "Credit ops"),
    ("HQLA haircut change / L2 market bid-ask", ">+5pp", ">+15pp", "Treasury"),
    ("Internal 30d survival horizon (stress model)", "<90d", "<45d", "ALM"),
], columns=["Indicator", "Amber trigger", "Red trigger", "Owner"])
EWI["Thresholds"] = "illustrative, not calibrated"

def ladder_table(a):
    df = a["flows"].copy(); df["inflow"] = a["inflow"]; df["outflow"] = a["outflow"]; df["net"] = a["net"]
    df["cum_gap"] = a["gap"]; df["buffer_avail"] = a["buffer"]; df["position"] = a["position"]
    rows, prev = [], 0
    for e in BUCKET_ENDS:
        seg = df.loc[prev + 1:e]; r = seg.sum(numeric_only=True)
        r["cum_gap"] = df.loc[e, "cum_gap"]; r["buffer_avail"] = df.loc[e, "buffer_avail"]; r["position"] = df.loc[e, "position"]
        r["bucket_end_day"] = e; rows.append(r); prev = e
    return pd.DataFrame(rows).set_index("bucket_end_day")

def main():
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    out = {}; sev_rows = []
    res = {sc: analyse(sc) for sc in SCEN}
    for sc, a in res.items():
        out[sc] = dict(survival_horizon_days=survival_horizon(a["position"]), min_headroom=min_headroom(a["position"]),
                       gap_day30=float(a["gap"].loc[30]), gap_day90=float(a["gap"].loc[90]), buffer_full=float(a["buffer"].iloc[-1]),
                       lcr=lcr(sc))
        ladder_table(a).round(1).to_csv(os.path.join(HERE, f"ladder_{sc}.csv"))
    for sc in ["idiosyncratic", "market_wide", "combined"]:
        for s in [0.5, 1.0, 1.5, 2.0]:
            sev_rows.append(dict(scenario=sc, severity=s, survival_days=sh(sc, s), min_headroom=round(min_headroom(analyse(sc, s)["position"]), 0)))
    sev = pd.DataFrame(sev_rows)
    rs = {sc: reverse_stress(sc) for sc in ["idiosyncratic", "market_wide", "combined"]}
    cfp = cfp_table(); cfp_tot = sum(c[1] for c in CFP)
    out["reverse_stress_multiplier_SH_lt_30d"] = rs
    out["buffer_raw_mv"] = sum(v[0] for v in BUFFER.values()); out["cfp_capacity_mv"] = cfp_tot
    # charts
    cols = {"baseline": "#7f7f7f", "idiosyncratic": "#d95f02", "market_wide": "#1b9e77", "combined": "#7570b3"}
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.8))
    for sc, a in res.items():
        ax[0].plot(a["gap"].index, a["gap"], color=cols[sc], label=sc)
        ax[1].plot(a["position"].index, a["position"], color=cols[sc], label=sc)
    ax[1].plot(res["combined"]["buffer"].index, res["combined"]["buffer"], "--", color="k", lw=1, label="buffer avail. (combined haircuts)")
    ax[1].axhline(0, color="r", lw=1); ax[0].axhline(0, color="k", lw=.5)
    for a_, t in zip(ax, ["Cumulative net funding gap (USD mn)", "Buffer-adjusted liquidity position (USD mn)"]):
        a_.set_title(t); a_.set_xlabel("day"); a_.set_xlim(0, 180); a_.grid(alpha=.3); a_.legend(fontsize=8)
    fig.suptitle("STYLIZED bank: cash-flow ladder by scenario (severity 1.0)"); fig.tight_layout()
    fig.savefig(os.path.join(HERE, "chart_gap_buffer.png"), dpi=130); plt.close(fig)
    ms = np.linspace(0, 6, 61); fig, ax = plt.subplots(figsize=(7.5, 4.8))
    for sc in ["idiosyncratic", "market_wide", "combined"]:
        ax.plot(ms, [sh(sc, 1.0, m) for m in ms], color=cols[sc], label=sc, drawstyle="steps-post")
        if not np.isnan(rs[sc]): ax.axvline(rs[sc], color=cols[sc], ls=":", lw=1)
    ax.axhline(30, color="r", lw=1); ax.set_xlabel("extra NMD run-off multiplier m"); ax.set_ylabel("survival horizon (days, capped 364)")
    ax.set_title("Survival horizon vs deposit run-off multiplier\n(dotted: reverse-stress m* where SH<30d)"); ax.grid(alpha=.3); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(HERE, "chart_survival_vs_runoff.png"), dpi=130); plt.close(fig)
    json.dump(out, open(os.path.join(HERE, "results.json"), "w"), indent=1, default=float)
    sev.to_csv(os.path.join(HERE, "severity_table.csv"), index=False); cfp.to_csv(os.path.join(HERE, "cfp_effect.csv"), index=False)
    EWI.to_csv(os.path.join(HERE, "early_warning_indicators.csv"), index=False)
    print(json.dumps(out, indent=1, default=float)); print(sev.to_string(index=False)); print(cfp.to_string(index=False))

if __name__ == "__main__":
    main()
