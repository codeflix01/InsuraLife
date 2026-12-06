import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  HelpCircle,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { fmt, compact, stamp, tag, request, makeIdemKey } from '../api';
import InsuraFinance from './InsuraFinance';
import IndianPolicyCards from './IndianPolicyCards';

function Badge({ children, kind = 'neutral' }) {
  return <span className={'badge ' + kind}>{children}</span>;
}

export default function PolicyHub({ token, dash, busy, run, setNotice }) {
  const [sub, setSub] = useState('plans');
  const [compare, setCompare] = useState(null);
  const [expandedPlan, setExpandedPlan] = useState(null);
  const [decisionReason, setDecisionReason] = useState('');
  const [claimDoc, setClaimDoc] = useState('');
  const [claimAmt, setClaimAmt] = useState('350000');
  const [claimRes, setClaimRes] = useState(null);
  const [appealText, setAppealText] = useState('');
  const [appealAppId, setAppealAppId] = useState('');

  const monthlyBudget = dash?.profile?.annual_budget ? Math.round(dash.profile.annual_budget / 12) : 2500;

  useEffect(() => {
    request(`/api/policy/compare?monthly_budget=${monthlyBudget}`, {}, token)
      .then(setCompare)
      .catch(() => {});
  }, [dash?.policy?.version, monthlyBudget]);

  const policy = dash?.policy;
  const applications = dash?.applications || [];
  const activeOffers = dash?.active_offers || [];
  const decision = dash?.latest_decision;
  const claimDocs = (dash?.documents || []).filter((d) => ['event', 'claim', 'baseline'].includes(d.purpose));

  useEffect(() => {
    if (!claimDocs.some((d) => d.id === claimDoc)) setClaimDoc(claimDocs[0]?.id || '');
  }, [claimDocs.length]);

  // Select 3 clear matched plans for customer cards
  const allOptions = compare?.options || [];
  const suggestedPlans =
    allOptions.length > 3
      ? allOptions.filter((o) => [1000000, 1500000, 2000000].includes(o.sum_insured)).slice(0, 3)
      : allOptions;

  const choosePlan = async (plan) => {
    const out = await run(() =>
      request(
        '/api/applications/request-review',
        {
          method: 'POST',
          headers: { 'Idempotency-Key': makeIdemKey('plan') },
          body: JSON.stringify({
            requested_product_code: plan.product_code,
            customer_note: `Selected ${plan.name} (${compact(plan.sum_insured)}) from My Coverage.`,
          }),
        },
        token
      )
    );
    if (out) {
      setNotice(`Application inquiry for ${plan.name} submitted. Track status under Offers & Applications.`);
      setSub('offers');
    }
  };

  const handleOfferDecision = async (offer, choice) => {
    const out = await run(() =>
      request(
        `/api/offers/${offer.id}/decide`,
        {
          method: 'POST',
          headers: { 'Idempotency-Key': makeIdemKey(`offer-${choice}`) },
          body: JSON.stringify({
            choice,
            reason: decisionReason || (choice === 'ACCEPTED' ? 'Customer accepted offer' : 'Customer declined offer'),
            expected_offer_version: offer.offer_version,
          }),
        },
        token
      )
    );
    if (out) {
      setDecisionReason('');
      setNotice(
        choice === 'ACCEPTED'
          ? 'You accepted the offer. Final policy activation happens after insurer confirmation.'
          : 'Offer declined. Your existing active policy remains completely unchanged.'
      );
    }
  };

  const runClaimCheck = async () => {
    if (!claimDoc) return;
    const r = await run(() =>
      request('/api/claims', { method: 'POST', body: JSON.stringify({ document_id: claimDoc, amount: Number(claimAmt) }) }, token)
    );
    if (r) setClaimRes(r);
  };

  const submitAppeal = async (e) => {
    e.preventDefault();
    if (!appealAppId || appealText.trim().length < 5) return;
    const out = await run(() =>
      request(`/api/applications/${appealAppId}/appeal`, { method: 'POST', body: JSON.stringify({ reason: appealText }) }, token)
    );
    if (out) {
      setAppealText('');
      setAppealAppId('');
      setNotice('Appeal submitted for review.');
    }
  };

  const appealable = applications.filter((a) => ['DENIED_BY_INSURER', 'CUSTOMER_DECLINED', 'ADDITIONAL_EVIDENCE', 'OFFERED'].includes(a.state));

  return (
    <div className="stack-lg">
      <div className="segmented-bar">
        {[
          ['plans', 'Plans & Current Policy'],
          ['offers', `Offers & Applications${activeOffers.length ? ` (${activeOffers.length})` : ''}`],
          ['finance', 'Cost Estimator (InsuraFinance)'],
          ['claims', 'Claims Help'],
        ].map(([id, label]) => (
          <button key={id} className={sub === id ? 'active' : ''} onClick={() => setSub(id)}>
            {label}
          </button>
        ))}
      </div>

      {sub === 'plans' && (
        <>
          {/* Current Policy Summary */}
          <div className="panel card-calm">
            <div className="panelhead">
              <div>
                <h3 style={{ margin: 0 }}>Your Current Policy</h3>
                <p className="small muted" style={{ margin: '4px 0 0' }}>
                  {policy ? 'Your active policy stays protected and never changes without your consent.' : 'No active policy has been issued yet.'}
                </p>
              </div>
              <Badge kind={policy ? 'good' : 'neutral'}>{policy ? 'ACTIVE' : 'NO POLICY'}</Badge>
            </div>
            {policy ? (
              <div className="meta-strip">
                <div>
                  <span className="small muted">Plan</span>
                  <strong>{policy.product_name}</strong>
                </div>
                <div>
                  <span className="small muted">Coverage</span>
                  <strong>{fmt(policy.sum_insured)}</strong>
                </div>
                <div>
                  <span className="small muted">Annual Premium</span>
                  <strong>{fmt(policy.annual_premium)}</strong>
                </div>
                <div>
                  <span className="small muted">Renewal Date</span>
                  <strong>{policy.ends_on}</strong>
                </div>
              </div>
            ) : (
              <p className="muted small" style={{ margin: 0 }}>
                Explore illustrative plans below and choose one to submit an inquiry. A policy becomes active only after an
                authorized insurer confirms issuance.
              </p>
            )}
          </div>

          {/* Coverage Recommendation banner if health changed */}
          {decision && decision.suggested_coverage > (policy?.sum_insured || 0) && (
            <div className="calm-callout">
              <ShieldCheck size={22} />
              <div>
                <b>Coverage Review Suggested: Consider {compact(decision.suggested_coverage)} at renewal</b>
                <p className="small" style={{ margin: '4px 0 0' }}>
                  {decision.reason}
                </p>
              </div>
            </div>
          )}

          {/* Real Indian Insurer Plans FIRST */}
          {(compare?.india_insurer_products || []).length > 0 && (
            <IndianPolicyCards
              token={token}
              products={compare.india_insurer_products}
              gstInfo={compare.gst_classification}
              savedIds={new Set((dash?.saved_plans || []).map((p) => p.product_id))}
              onShortlist={async (prod) => {
                const out = await run(() =>
                  request(
                    '/api/india/products/save',
                    {
                      method: 'POST',
                      body: JSON.stringify({
                        product_id: prod.product_id,
                        insurer: prod.insurer,
                        product_name: prod.product_name,
                        uin: prod.uin,
                        status: 'SHORTLISTED',
                        note: 'Saved from Policy Hub',
                      }),
                    },
                    token
                  )
                );
                if (out?.ok && setNotice) setNotice(`Saved ${prod.insurer} — ${prod.product_name}.`);
              }}
              setNotice={setNotice}
              busy={busy}
              showConnectPolicy={true}
            />
          )}

          {/* Separated Fictional Demo / Sandbox Plans (hidden in production) */}
          {dash?.demo_mode !== false && (
            <details className="sandbox-demo-box">
              <summary>
                <span>Demo / Sandbox Practice Mode — Fictional Sample Plans (Not Real Insurers)</span>
                <Badge kind="warn">FICTIONAL DEMO ONLY</Badge>
              </summary>
              <p className="small muted" style={{ margin: '10px 0 12px' }}>
                Illustrative sandbox catalog plans for practicing the demo offer workflow only. Not live insurer quotes.
              </p>
              <div className="plan-cards-3">
                {suggestedPlans.map((plan) => {
                  const isOpen = expandedPlan === plan.product_code;
                  return (
                    <div key={plan.product_code} className={'panel plan-card ' + (plan.is_current_tier ? 'current' : '')}>
                      <div className="panelhead" style={{ marginBottom: 6 }}>
                        <h3 style={{ margin: 0 }}>{plan.name} (Demo)</h3>
                        {plan.is_current_tier && <Badge kind="good">Current</Badge>}
                      </div>
                      <div className="plan-big-cover">{compact(plan.sum_insured)}</div>
                      <div className="plan-price">
                        <b>{fmt(plan.monthly_cost)}</b>
                        <span> / month sample ({fmt(plan.annual_premium)} / yr)</span>
                      </div>

                      <ul className="plan-benefits">
                        <li>{plan.deductible === 0 ? 'Zero deductible' : `${fmt(plan.deductible)} deductible`}</li>
                        <li>{plan.copay_pct === 0 ? 'No co-pay on eligible bills' : `${plan.copay_pct}% co-pay`}</li>
                        <li>{plan.waiting_period_months}-month waiting period on pre-existing conditions</li>
                      </ul>

                      {isOpen && (
                        <div className="subbox" style={{ marginBottom: 12 }}>
                          <p className="small" style={{ margin: '0 0 6px' }}>
                            <b>Room &amp; Limits:</b> {plan.sublimits}
                          </p>
                          <ul className="checks" style={{ margin: 0 }}>
                            {(plan.exclusions || []).map((ex, i) => (
                              <li key={i}>{ex}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      <div className="plan-actions">
                        <button className="btn secondary" onClick={() => setExpandedPlan(isOpen ? null : plan.product_code)}>
                          {isOpen ? 'Hide Details' : 'View Details'}
                        </button>
                        <button className="btn secondary" disabled={busy || plan.is_current_tier} onClick={() => choosePlan(plan)}>
                          {plan.is_current_tier ? 'Current Demo Tier' : 'Practice Demo Inquiry'}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </details>
          )}
        </>
      )}

      {sub === 'offers' && (
        <>
          {activeOffers.length > 0 ? (
            <div className="panel card-calm highlight-panel">
              <h3>Authorized Offer Waiting for Your Decision</h3>
              {activeOffers.map((offer) => (
                <div key={offer.id} className="offer-card">
                  <div className="offer-grid">
                    <div>
                      <span className="small muted">Plan</span>
                      <strong>{offer.product_name}</strong>
                    </div>
                    <div>
                      <span className="small muted">Coverage</span>
                      <strong>{compact(offer.offered_sum_insured)}</strong>
                    </div>
                    <div>
                      <span className="small muted">Annual Premium</span>
                      <strong>{fmt(offer.offered_annual_premium)} / yr</strong>
                    </div>
                    <div>
                      <span className="small muted">Effective Date</span>
                      <strong>{offer.effective_date}</strong>
                    </div>
                    <div>
                      <span className="small muted">Deductible / Co-pay</span>
                      <strong>
                        {fmt(offer.deductible)} / {offer.copay_pct}%
                      </strong>
                    </div>
                    <div>
                      <span className="small muted">Valid Until</span>
                      <strong>{stamp(offer.expires_at)}</strong>
                    </div>
                  </div>
                  <p className="small muted">{offer.waiting_period_note}</p>
                  <input
                    placeholder="Optional note with your decision…"
                    value={decisionReason}
                    onChange={(e) => setDecisionReason(e.target.value)}
                    style={{ marginTop: 8 }}
                  />
                  <div className="btn-row">
                    <button className="btn" disabled={busy} onClick={() => handleOfferDecision(offer, 'ACCEPTED')}>
                      <CheckCircle2 size={16} /> Accept Offer
                    </button>
                    <button className="btn secondary" disabled={busy} onClick={() => handleOfferDecision(offer, 'DECLINED')}>
                      <XCircle size={16} /> Decline Offer
                    </button>
                  </div>
                  <p className="small muted" style={{ marginTop: 10 }}>
                    Declining never cancels or changes your existing active policy.
                  </p>
                </div>
              ))}
            </div>
          ) : (
            <div className="panel card-calm">
              <h3>No Verified Insurer Offer Available Yet</h3>
              <p className="muted small" style={{ margin: 0 }}>
                When an authorized insurer reviews your application and issues an offer, it will appear here for you to Accept
                or Decline.
              </p>
            </div>
          )}

          <div className="panel card-calm">
            <h3>Your Applications ({applications.length})</h3>
            {!applications.length ? (
              <p className="muted small">You haven't submitted a plan inquiry yet. Pick a plan under Plans &amp; Current Policy.</p>
            ) : (
              applications.map((a) => (
                <div key={a.id} className="review-item">
                  <div className="panelhead" style={{ marginBottom: 4 }}>
                    <b>
                      {a.requested_product_name} ({compact(a.requested_sum_insured)})
                    </b>
                    <Badge kind={tag(a.state)}>{a.state.replaceAll('_', ' ')}</Badge>
                  </div>
                  <div className="small muted">Updated {stamp(a.updated_at)}</div>
                  <p className="small" style={{ margin: '6px 0 0' }}>
                    {a.recommendation_summary}
                  </p>
                </div>
              ))
            )}
          </div>

          {appealable.length > 0 && (
            <form className="panel card-calm" onSubmit={submitAppeal}>
              <h3>Request a Review / Appeal</h3>
              <label style={{ marginTop: 0 }}>Application</label>
              <select value={appealAppId} onChange={(e) => setAppealAppId(e.target.value)} required>
                <option value="">Select application</option>
                {appealable.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.requested_product_name} ({a.state.replaceAll('_', ' ')})
                  </option>
                ))}
              </select>
              <label>Reason for appeal</label>
              <textarea rows={3} required minLength={5} value={appealText} onChange={(e) => setAppealText(e.target.value)} />
              <button className="btn" style={{ marginTop: 12 }} type="submit" disabled={busy}>
                Submit Appeal
              </button>
            </form>
          )}
        </>
      )}

      {sub === 'finance' && <InsuraFinance token={token} dash={dash} />}

      {sub === 'claims' && (
        <div className="panel card-calm">
          <h3>Claims Paperwork Check</h3>
          <p className="small muted">
            We check whether your hospital document and policy dates are complete before you file with your insurer. InsuraLife
            never approves, pays, or denies claims on behalf of an insurer.
          </p>
          {!policy && (
            <div className="notice" style={{ marginBottom: 14 }}>
              <AlertTriangle size={16} /> You need an active issued policy before running a claim pre-check.
            </div>
          )}
          <div className="form-grid-2">
            <div>
              <label style={{ marginTop: 0 }}>Hospital / Event Document</label>
              <select value={claimDoc} onChange={(e) => setClaimDoc(e.target.value)}>
                <option value="">Select uploaded document</option>
                {claimDocs.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label style={{ marginTop: 0 }}>Estimated Hospital Bill (₹)</label>
              <input type="number" min="1" value={claimAmt} onChange={(e) => setClaimAmt(e.target.value)} />
            </div>
          </div>
          <button className="btn" style={{ marginTop: 14 }} disabled={!policy || !claimDoc || busy} onClick={runClaimCheck}>
            <ClipboardCheck size={16} /> Check Claim Paperwork
          </button>
          {claimRes && (
            <div className="subbox" style={{ marginTop: 16 }}>
              <Badge kind={tag(claimRes.status)}>{claimRes.status.replaceAll('_', ' ')}</Badge>
              <ul className="checks" style={{ marginTop: 8 }}>
                {(claimRes.reasons || []).map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
              <p className="small muted" style={{ margin: 0 }}>
                {claimRes.notice}
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
