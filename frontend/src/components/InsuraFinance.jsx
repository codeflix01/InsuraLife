import React, { useEffect, useState } from 'react';
import { Calculator, ExternalLink, RefreshCw, Save, Scale, ShieldCheck } from 'lucide-react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend } from 'recharts';
import { fmt, compact, stamp, request } from '../api';
import IndianPolicyCards from './IndianPolicyCards';

export default function InsuraFinance({ token, dash, onStateChanged }) {
  const [budget, setBudget] = useState(
    dash?.profile?.annual_budget ? String(Math.round(dash.profile.annual_budget / 12)) : '2500'
  );
  const [compare, setCompare] = useState(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [savedNotice, setSavedNotice] = useState('');
  const [savedIds, setSavedIds] = useState(() => new Set((dash?.saved_plans || []).map((p) => p.product_id)));

  // Hospital Bill Out-of-Pocket & 3/5/10-Yr Projection Simulator state
  const [simForm, setSimForm] = useState({
    title: '₹12L Hospitalization Simulation',
    bill_amount: 1200000,
    sum_insured: dash?.policy?.sum_insured || 1000000,
    deductible: dash?.policy?.deductible || 25000,
    copay_pct: dash?.policy?.copay_pct || 10,
    non_payable_items: 45000,
    room_rent_actual: 8000,
    room_rent_limit: 8000,
    sublimit_cap: '',
    restoration_available: false,
    waiting_period_active: false,
    policy_category: 'INDIVIDUAL',
    as_of_date: '',
    base_annual_premium: dash?.policy?.annual_premium || 18000,
    monthly_income: 75000,
    medical_inflation_pct: 12,
    premium_escalation_pct: 8,
  });
  const [simResult, setSimResult] = useState(null);
  const [simBusy, setSimBusy] = useState(false);
  const [simError, setSimError] = useState('');

  const load = async (b = budget) => {
    setLoading(true);
    setLoadError('');
    try {
      const qs = b !== '' && b !== null && b !== undefined ? `?monthly_budget=${encodeURIComponent(b)}` : '';
      const data = await request('/api/policy/compare' + qs, {}, token);
      setCompare(data);
    } catch (e) {
      setLoadError(e.message || 'Unable to load financial comparison data.');
    } finally {
      setLoading(false);
    }
  };

  const runSimulation = async (saveScenario = false) => {
    setSimBusy(true);
    setSimError('');
    setSavedNotice('');
    try {
      const payload = {
        title: simForm.title || 'Hospital Bill Simulation',
        bill_amount: Number(simForm.bill_amount) || 500000,
        sum_insured: Number(simForm.sum_insured) || 1000000,
        deductible: Number(simForm.deductible) || 0,
        copay_pct: Number(simForm.copay_pct) || 0,
        non_payable_items: Number(simForm.non_payable_items) || 0,
        room_rent_actual: Number(simForm.room_rent_actual) || 0,
        room_rent_limit: Number(simForm.room_rent_limit) || 0,
        sublimit_cap: simForm.sublimit_cap === '' ? null : Number(simForm.sublimit_cap),
        restoration_available: Boolean(simForm.restoration_available),
        waiting_period_active: Boolean(simForm.waiting_period_active),
        policy_category: simForm.policy_category,
        as_of_date: simForm.as_of_date ? simForm.as_of_date : null,
        base_annual_premium: Number(simForm.base_annual_premium) || 18000,
        monthly_income: Number(simForm.monthly_income) || 75000,
        medical_inflation_pct: Number(simForm.medical_inflation_pct) || 12,
        premium_escalation_pct: Number(simForm.premium_escalation_pct) || 8,
        save_scenario: saveScenario,
      };
      const out = await request('/api/finance/simulate', { method: 'POST', body: JSON.stringify(payload) }, token);
      setSimResult(out);
      if (saveScenario) {
        setSavedNotice(`Scenario "${payload.title}" saved to your financial history.`);
        await load(budget);
        if (onStateChanged) onStateChanged();
      }
    } catch (e) {
      setSimError(e.message || 'Unable to run simulation.');
    } finally {
      setSimBusy(false);
    }
  };

  const shortlistInsurerPlan = async (prod) => {
    try {
      await request(
        '/api/india/products/save',
        {
          method: 'POST',
          body: JSON.stringify({
            product_id: prod.product_id,
            insurer: prod.insurer,
            product_name: prod.product_name,
            uin: prod.uin,
            status: 'SHORTLISTED',
            note: 'Shortlisted from InsuraFinance comparison',
          }),
        },
        token
      );
      setSavedIds((prev) => new Set([...prev, prod.product_id]));
      setSavedNotice(`Shortlisted ${prod.insurer} — ${prod.product_name} (${prod.uin}).`);
      if (onStateChanged) onStateChanged();
    } catch (e) {
      setLoadError(e.message || 'Could not shortlist plan.');
    }
  };

  useEffect(() => {
    load();
    runSimulation(false);
  }, [
    token,
    dash?.coverage_status,
    dash?.policy?.id,
    dash?.provisional_current?.id,
    dash?.provisional_current?.score,
    dash?.current_risk?.id,
    dash?.provisional_decision?.suggested_coverage,
    dash?.latest_decision?.suggested_coverage,
  ]);

  useEffect(() => {
    if (dash?.policy) {
      setSimForm((prev) => ({
        ...prev,
        sum_insured: dash.policy.sum_insured || prev.sum_insured,
        deductible: dash.policy.deductible ?? prev.deductible,
        copay_pct: dash.policy.copay_pct ?? prev.copay_pct,
        base_annual_premium: dash.policy.annual_premium || prev.base_annual_premium,
      }));
    }
  }, [dash?.policy?.id, dash?.policy?.sum_insured, dash?.policy?.annual_premium]);

  useEffect(() => {
    if (dash?.saved_plans) {
      setSavedIds(new Set(dash.saved_plans.map((p) => p.product_id)));
    }
  }, [dash?.saved_plans?.length]);

  const chartData = (compare?.options || []).map((opt) => ({
    name: opt.name,
    'Out-of-pocket on ₹5L bill': opt.out_of_pocket_scenarios?.[1]?.estimated_out_of_pocket || 0,
    'Out-of-pocket on ₹12L bill': opt.out_of_pocket_scenarios?.[2]?.estimated_out_of_pocket || 0,
  }));

  const gstInfo = simResult?.simulation?.gst_classification || compare?.gst_classification;
  const indiaProducts = compare?.india_insurer_products || [];
  const savedScenarios = compare?.saved_scenarios || [];
  const sim = simResult?.simulation;
  const proj = simResult?.projections;

  return (
    <div className="stack-lg">
      {/* Top Panel: India Regulatory & GST Effective-Date Rule Banner + Budget Filter */}
      <div className="panel card-calm">
        <div className="panelhead" style={{ marginBottom: 6, flexWrap: 'wrap', gap: 8 }}>
          <div>
            <h3 style={{ marginBottom: 4 }}>InsuraFinance — Health Insurance Cost, OOP &amp; India Policy Comparison</h3>
            <p className="small muted">
              Compare coverage tiers, simulate real hospital out-of-pocket costs with deductible/co-pay/non-payables, and inspect sourced Indian insurer product rules.
            </p>
          </div>
          {gstInfo && (
            <span className="badge good">
              GST: {gstInfo.gst_rate_pct}% ({gstInfo.policy_category}) · As of {gstInfo.effective_date_evaluated}
            </span>
          )}
        </div>

        {gstInfo && (
          <div className="hint" style={{ marginBottom: 14 }}>
            <ShieldCheck size={16} />
            <span>
              <b>India Health GST Rule:</b> {gstInfo.note}{' '}
              {gstInfo.source_url && (
                <a href={gstInfo.source_url} target="_blank" rel="noreferrer" style={{ color: '#0e746e', fontWeight: 600 }}>
                  Official DFS Circular <ExternalLink size={12} style={{ verticalAlign: 'middle' }} />
                </a>
              )}
            </span>
          </div>
        )}

        {compare?.coverage_gap_explanation && (
          <div className="hint" style={{ marginBottom: 14, borderLeft: '4px solid #0e746e' }}>
            <ShieldCheck size={16} />
            <span>
              <b>Latest Health-Linked Coverage Guidance (Current Index: {compare.current_health_score}/100 · {compare.current_health_band}):</b>{' '}
              {compare.coverage_gap_explanation}
              {compare.recommended_sum_insured && compare.recommended_sum_insured !== Number(simForm.sum_insured) && (
                <>
                  {' '}
                  <button
                    type="button"
                    className="textbtn"
                    style={{ fontWeight: 700 }}
                    onClick={() => setSimForm((prev) => ({ ...prev, sum_insured: compare.recommended_sum_insured }))}
                  >
                    Simulate with {compact(compare.recommended_sum_insured)} cover
                  </button>
                </>
              )}
            </span>
          </div>
        )}

        <div className="inline-form">
          <div style={{ maxWidth: 260 }}>
            <label style={{ marginTop: 0 }}>Monthly Budget (₹)</label>
            <input type="number" min="0" max="500000" value={budget} onChange={(e) => setBudget(e.target.value)} />
          </div>
          <button className="btn" disabled={loading} onClick={() => load(budget)}>
            <Scale size={16} /> {loading ? 'Updating…' : 'Update Estimate'}
          </button>
        </div>

        {compare?.budget_warning && (
          <div className="notice" style={{ marginTop: 10 }}>
            {compare.budget_warning}
          </div>
        )}
        {loadError && (
          <div className="notice error-box" style={{ marginTop: 10 }}>
            <span>{loadError}</span>
            <button className="btn secondary" onClick={() => load(budget)}>
              <RefreshCw size={14} /> Retry
            </button>
          </div>
        )}
        {savedNotice && (
          <div className="notice ok" style={{ marginTop: 10 }}>
            {savedNotice}
          </div>
        )}

        {chartData.length > 0 && (
          <div style={{ margin: '18px 0' }}>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={chartData} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 6" stroke="#e6edf0" />
                <XAxis dataKey="name" tick={{ fontSize: 12, fill: '#6b7b87' }} />
                <YAxis tick={{ fontSize: 12, fill: '#6b7b87' }} />
                <Tooltip formatter={(v) => fmt(v)} />
                <Legend />
                <Bar dataKey="Out-of-pocket on ₹5L bill" fill="#0b9e93" radius={[6, 6, 0, 0]} />
                <Bar dataKey="Out-of-pocket on ₹12L bill" fill="#f59e0b" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Illustrative Tier</th>
                <th>Coverage</th>
                <th>Monthly Cost</th>
                <th>Deductible</th>
                <th>Co-pay</th>
                <th>Waiting Period</th>
                <th>₹5L Bill OOP</th>
                <th>₹12L Bill OOP</th>
              </tr>
            </thead>
            <tbody>
              {(compare?.options || []).length === 0 ? (
                <tr>
                  <td colSpan={8} className="small muted" style={{ textAlign: 'center', padding: 16 }}>
                    {loading ? 'Loading coverage comparison…' : 'No catalog rows loaded. Click Update Estimate to reload.'}
                  </td>
                </tr>
              ) : (
                (compare?.options || []).map((opt) => (
                  <tr key={opt.product_code} className={opt.is_current_tier ? 'row-active' : ''}>
                    <td>
                      <b>{opt.name}</b>
                      {opt.within_budget === false && <div className="small muted">Above entered budget</div>}
                    </td>
                    <td>{compact(opt.sum_insured)}</td>
                    <td>{fmt(opt.monthly_cost)}/mo</td>
                    <td>{opt.deductible === 0 ? 'Zero' : fmt(opt.deductible)}</td>
                    <td>{opt.copay_pct}%</td>
                    <td>{opt.waiting_period_months} mo</td>
                    <td>{fmt(opt.out_of_pocket_scenarios?.[1]?.estimated_out_of_pocket)}</td>
                    <td>{fmt(opt.out_of_pocket_scenarios?.[2]?.estimated_out_of_pocket)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <p className="small muted" style={{ marginTop: 10 }}>
          Illustrative catalog tiers above show math across sum insured bands. For real Indian insurers (where no live pricing API is connected), see the sourced comparison below.
        </p>
      </div>

      {/* Section B: Deterministic Hospital Bill Out-of-Pocket & 3/5/10-Year Projection Simulator */}
      <div className="panel">
        <div className="panelhead">
          <div>
            <h3 style={{ marginBottom: 4 }}>Hospital Bill Out-of-Pocket &amp; 3/5/10-Year Affordability Simulator</h3>
            <p className="small muted">
              Deterministic rupee arithmetic (non-payables → room-rent proportionate deduction → sub-limit → deductible → co-pay → sum insured + optional restoration).
            </p>
          </div>
          <span className="badge good">DETERMINISTIC DECIMAL ENGINE</span>
        </div>

        <div className="grid-form">
          <div>
            <label>Scenario Title</label>
            <input value={simForm.title} onChange={(e) => setSimForm({ ...simForm, title: e.target.value })} />
          </div>
          <div>
            <label>Hospital Bill (₹)</label>
            <input type="number" min="1000" max="50000000" step="25000" value={simForm.bill_amount} onChange={(e) => setSimForm({ ...simForm, bill_amount: e.target.value })} />
          </div>
          <div>
            <label>Sum Insured (₹)</label>
            <input type="number" min="100000" max="50000000" step="100000" value={simForm.sum_insured} onChange={(e) => setSimForm({ ...simForm, sum_insured: e.target.value })} />
          </div>
          <div>
            <label>Annual Deductible (₹)</label>
            <input type="number" min="0" max="5000000" step="5000" value={simForm.deductible} onChange={(e) => setSimForm({ ...simForm, deductible: e.target.value })} />
          </div>
          <div>
            <label>Co-pay (%)</label>
            <input type="number" min="0" max="80" value={simForm.copay_pct} onChange={(e) => setSimForm({ ...simForm, copay_pct: e.target.value })} />
          </div>
          <div>
            <label>Non-Payable Consumables (₹)</label>
            <input type="number" min="0" max="5000000" step="5000" value={simForm.non_payable_items} onChange={(e) => setSimForm({ ...simForm, non_payable_items: e.target.value })} />
          </div>
          <div>
            <label>Actual Room Rent / Day (₹)</label>
            <input type="number" min="0" max="500000" step="1000" value={simForm.room_rent_actual} onChange={(e) => setSimForm({ ...simForm, room_rent_actual: e.target.value })} />
          </div>
          <div>
            <label>Policy Room Rent Cap / Day (₹)</label>
            <input type="number" min="0" max="500000" step="1000" value={simForm.room_rent_limit} onChange={(e) => setSimForm({ ...simForm, room_rent_limit: e.target.value })} />
          </div>
          <div>
            <label>Policy Category (India GST)</label>
            <select value={simForm.policy_category} onChange={(e) => setSimForm({ ...simForm, policy_category: e.target.value })}>
              <option value="INDIVIDUAL">Individual (0% GST from 22 Sep 2025)</option>
              <option value="FAMILY_FLOATER">Family Floater (0% GST from 22 Sep 2025)</option>
              <option value="GROUP">Group / Employer Health (18% GST)</option>
            </select>
          </div>
          <div>
            <label>Monthly Household Income (₹)</label>
            <input type="number" min="0" max="10000000" value={simForm.monthly_income} onChange={(e) => setSimForm({ ...simForm, monthly_income: e.target.value })} />
          </div>
        </div>

        <div className="btn-row" style={{ marginTop: 12, alignItems: 'center', flexWrap: 'wrap' }}>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0, cursor: 'pointer', fontSize: 13 }}>
            <input
              type="checkbox"
              style={{ width: 'auto', margin: 0 }}
              checked={simForm.restoration_available}
              onChange={(e) => setSimForm({ ...simForm, restoration_available: e.target.checked })}
            />
            Restoration Benefit Active
          </label>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0, cursor: 'pointer', fontSize: 13 }}>
            <input
              type="checkbox"
              style={{ width: 'auto', margin: 0 }}
              checked={simForm.waiting_period_active}
              onChange={(e) => setSimForm({ ...simForm, waiting_period_active: e.target.checked })}
            />
            PED / Specific Waiting Period Active
          </label>
          <button className="btn" disabled={simBusy} onClick={() => runSimulation(false)}>
            <Calculator size={15} /> {simBusy ? 'Simulating…' : 'Run Simulation'}
          </button>
          <button className="btn secondary" disabled={simBusy} onClick={() => runSimulation(true)}>
            <Save size={15} /> Save Scenario
          </button>
        </div>

        {simError && <div className="notice error-box" style={{ marginTop: 10 }}>{simError}</div>}

        {sim && (
          <div className="evidence" style={{ marginTop: 14 }}>
            <div className="dti-strip">
              <div><span>Hospital Bill</span><b>{fmt(sim.inputs?.bill_amount)}</b></div>
              <div><span>Insurer Payable</span><b style={{ color: '#0e746e' }}>{fmt(sim.conditional_insurer_share)}</b></div>
              <div><span>Your Out-of-Pocket</span><b style={{ color: sim.estimated_customer_oop > 0 ? '#b45309' : '#0e746e' }}>{fmt(sim.estimated_customer_oop)}</b></div>
              <div><span>Deductible + Co-pay</span><b>{fmt((sim.breakdown?.deductible_applied || 0) + (sim.breakdown?.copay_amount || 0))}</b></div>
              <div><span>Non-Payables + Room Cap</span><b>{fmt((sim.breakdown?.non_payable_deducted || 0) + (sim.breakdown?.room_rent_proportionate_deduction || 0))}</b></div>
              <div><span>Above SI / Restored</span><b>{fmt(sim.breakdown?.sum_insured_exhausted_shortfall || 0)} / {fmt(sim.breakdown?.restoration_used || 0)}</b></div>
            </div>
            {sim.warnings?.length > 0 && (
              <ul className="checks" style={{ marginTop: 8 }}>
                {sim.warnings.map((w, idx) => <li key={idx}>{w}</li>)}
              </ul>
            )}
            {proj?.horizons?.length > 0 && (
              <div style={{ marginTop: 14 }}>
                <b className="small">
                  3 / 5 / 10-Year Projection (Year 1 Premium incl. {proj.gst_classification?.gst_rate_pct}% GST: {fmt(proj.first_year_annual_premium_with_gst)}/yr · {proj.affordability_note})
                </b>
                <div className="table-wrap" style={{ marginTop: 8 }}>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Horizon</th>
                        <th>Assumed Annual Premium</th>
                        <th>Assumed Monthly</th>
                        <th>Projected Equivalent Hospital Bill</th>
                      </tr>
                    </thead>
                    <tbody>
                      {proj.horizons.map((h) => (
                        <tr key={h.years}>
                          <td><b>Year +{h.years}</b></td>
                          <td>{fmt(h.assumed_annual_premium)}/yr</td>
                          <td>{fmt(h.assumed_monthly_premium)}/mo</td>
                          <td>{fmt(h.projected_hospital_bill_shock)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="small muted" style={{ marginTop: 8 }}>{proj.super_topup_note}</p>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Section C: Sourced Indian Insurer Company-Specific Policy Cards (Shared Registry with Dynamic Decisions) */}
      <IndianPolicyCards
        token={token}
        products={indiaProducts}
        gstInfo={gstInfo}
        savedIds={savedIds}
        onShortlist={shortlistInsurerPlan}
        onPolicyConnected={onStateChanged}
        setNotice={setSavedNotice}
        busy={loading}
        showConnectPolicy={true}
        heading="Indian Health Insurance Company Comparison (Real Insurer Products)"
      />

      {/* Section D: Persisted Saved Financial Scenarios */}
      {savedScenarios.length > 0 && (
        <div className="panel">
          <h3>Saved Financial Scenarios ({savedScenarios.length})</h3>
          <div className="doclist">
            {savedScenarios.map((sc) => (
              <div className="docrow" key={sc.id}>
                <div>
                  <b>{sc.title}</b>
                  <span>
                    Bill {fmt(sc.result?.simulation?.inputs?.bill_amount)} · Insurer {fmt(sc.result?.simulation?.conditional_insurer_share)} · Out-of-Pocket{' '}
                    {fmt(sc.result?.simulation?.estimated_customer_oop)} · Saved {stamp(sc.created_at)}
                  </span>
                </div>
                <span className="badge good">SAVED</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
