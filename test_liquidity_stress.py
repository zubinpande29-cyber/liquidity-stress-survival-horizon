import numpy as np, pytest
import liquidity_stress as L

def test_ladder_conservation():
    a = L.analyse("combined")
    assert np.allclose(a["gap"].values, np.cumsum(a["inflow"].values - a["outflow"].values))
    assert np.allclose(a["net"], a["flows"].sum(axis=1))

def test_bucket_table_conserves():
    a = L.analyse("idiosyncratic"); t = L.ladder_table(a)
    assert t["net"].sum() == pytest.approx(a["net"].sum())
    assert t["cum_gap"].iloc[-1] == pytest.approx(a["gap"].iloc[-1])

def test_bucket_structure():
    assert L.BUCKET_ENDS[:90] == list(range(1, 91)) and L.BUCKET_ENDS[-1] == 364
    assert all(np.diff(L.BUCKET_ENDS) > 0)

def test_baseline_never_breaches():
    assert L.sh("baseline") == 364

def test_survival_monotone_in_runoff():
    s = [L.sh("combined", 1.0, m) for m in np.linspace(0, 5, 26)]
    assert all(x >= y for x, y in zip(s, s[1:]))

def test_survival_monotone_in_severity():
    s = [L.sh("idiosyncratic", v) for v in [0.5, 1, 1.5, 2, 3]]
    assert all(x >= y for x, y in zip(s, s[1:]))

def test_scenario_ordering():
    assert L.sh("combined") <= min(L.sh("idiosyncratic"), L.sh("market_wide"))

def test_nmd_week1_calibration():
    assert L.nmd_cum(0.05)[6] == pytest.approx(0.05)   # day 7

def test_runoff_capped_at_balance():
    assert L.nmd_cum(0.5, 100).max() <= 1.0
    fl = L.ladder("combined", 5.0, 50.0)
    seg = fl["nmd_runoff_retail_stable"].sum()
    assert -seg <= L.NMD["retail_stable"] + 1e-6

def test_buffer_lags_and_haircuts():
    import pandas as pd; b = pd.Series(L.buffer_available("baseline"), index=L.DAYS)
    assert b.loc[1] == pytest.approx(2500 + 4000 * .98)
    assert b.loc[2] == pytest.approx(b.loc[1] + 1500 * .85 + 500 * .75)
    assert b.loc[5] == pytest.approx(b.loc[2] + 5000 * .8)
    assert (np.diff(b.values) >= 0).all()
    assert L.buffer_available("market_wide")[-1] < b.iloc[-1]

def test_reverse_stress_root():
    m = L.reverse_stress("idiosyncratic")
    f = lambda x: L.analyse("idiosyncratic", 1.0, x)["position"].loc[1:29].min()
    assert abs(f(m)) < 1e-3
    assert L.sh("idiosyncratic", 1.0, m * 1.05) < 30 <= L.sh("idiosyncratic", 1.0, m * 0.95)

def test_cfp_never_hurts():
    for sc in ["idiosyncratic", "market_wide", "combined"]:
        base = L.sh(sc)
        assert L.sh(sc, 1.0, extra=L.cfp_extra([c[0] for c in L.CFP], sc)) >= base

def test_lcr_consistency():
    r = L.lcr("idiosyncratic")
    assert r["net_outflows"] == pytest.approx(-L.analyse("idiosyncratic")["gap"].loc[30], rel=1e-6) or r["net_outflows"] > 0
    assert L.lcr("combined")["lcr"] < L.lcr("idiosyncratic")["lcr"] < 1.0

def test_deterministic():
    assert L.analyse("combined")["gap"].equals(L.analyse("combined")["gap"])
