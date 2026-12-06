import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Bookmark,
  BookmarkCheck,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileUp,
  Info,
  Scale,
  ShieldCheck,
  X,
} from 'lucide-react';
import { compact, fmt, request } from '../api';

const BUYING_STEPS = [
  'Choose covered members and your city/location',
  'Complete the insurer’s official quote and proposal form',
  'Disclose your medical history accurately',
  'Review the Customer Information Sheet (CIS) and policy wording',
  'Pay the insurer directly only if you accept their official offer',
  'Download the issued policy PDF and connect it back to InsuraLife',
];

export default function IndianPolicyCards({
  token,
  products = [],
  gstInfo = null,
  savedIds = new Set(),
  onShortlist,
  onPolicyConnected,
  setNotice,
  busy = false,
  showConnectPolicy = true,
  heading = 'Real Indian Health Insurance Plans',
}) {
  const [expandedId, setExpandedId] = useState(null);
  const [compareIds, setCompareIds] = useState([]);
  const [handoffPlan, setHandoffPlan] = useState(null);
  const [handoffBusy, setHandoffBusy] = useState(false);
  const [handoffResult, setHandoffResult] = useState(null);
  const [handoffError, setHandoffError] = useState('');

  // "I already bought a policy / Connect my policy" state
  const [showConnect, setShowConnect] = useState(false);
  const [policyFile, setPolicyFile] = useState(null);
  const [connectBusy, setConnectBusy] = useState(false);
  const [connectedOut, setConnectedOut] = useState(null);
  const [connectErr, setConnectErr] = useState('');

  const comparedProducts = useMemo(
    () => products.filter((p) => compareIds.includes(p.product_id)),
    [products, compareIds]
  );

  const toggleCompare = (productId) => {
    setCompareIds((prev) => {
      if (prev.includes(productId)) return prev.filter((id) => id !== productId);
      if (prev.length >= 3) return [...prev.slice(1), productId];
      return [...prev, productId];
    });
  };

  const confirmOfficialQuoteHandoff = async (plan) => {
    setHandoffBusy(true);
    setHandoffError('');
    try {
      const res = await request(
        '/api/india/products/quote-handoff',
        {
          method: 'POST',
          body: JSON.stringify({
            product_id: plan.product_id,
            confirmed_leaving_insuralife: true,
          }),
        },
        token
      );
      setHandoffResult(res);
      if (res?.destination_url) {
        window.open(res.destination_url, '_blank', 'noopener,noreferrer');
      }
      if (setNotice) {
        setNotice(
          `Opened official ${plan.insurer} portal (${res.destination_host}). Quote handoff recorded — your policy status remains unchanged until you buy and upload your issued policy.`
        );
      }
    } catch (e) {
      setHandoffError(e.message || 'Unable to verify official insurer link.');
    } finally {
      setHandoffBusy(false);
    }
  };

  const uploadBoughtPolicy = async () => {
    if (!policyFile) return;
    setConnectBusy(true);
    setConnectErr('');
    try {
      const fd = new FormData();
      fd.set('file', policyFile);
      const out = await request('/api/policy/extract-document', { method: 'POST', body: fd }, token);
      setConnectedOut(out);
      setPolicyFile(null);
      if (onPolicyConnected) onPolicyConnected();
      if (setNotice) {
        setNotice(
          'Issued policy details extracted and saved as CUSTOMER_PROVIDED_UNVERIFIED (not marked ACTIVE_ISSUED until confirmed).'
        );
      }
    } catch (e) {
      setConnectErr(e.message || 'Could not extract uploaded policy PDF.');
    } finally {
      setConnectBusy(false);
    }
  };

  return (
    <div className="stack-lg">
      <div className="panel">
        <div className="panelhead" style={{ marginBottom: 8 }}>
          <div>
            <h3 style={{ marginBottom: 4 }}>{heading}</h3>
            <p className="small muted" style={{ margin: 0, maxWidth: '72ch' }}>
              Compare real Indian insurers side by side, save favourites, then open the insurer’s official website for your live quote and application.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            <span className="badge neutral">OFFICIAL QUOTE NEEDED</span>
            {gstInfo && (
              <span className="badge good">
                {gstInfo.gst_rate_pct}% GST ({gstInfo.policy_category})
              </span>
            )}
          </div>
        </div>

        {/* Simple 4-step journey strip */}
        <div className="journey-strip" aria-label="How to buy a real policy">
          <span><b>1.</b> Compare real plans</span>
          <span><b>2.</b> Save favourites</span>
          <span><b>3.</b> Get Official Quote on insurer site</span>
          <span><b>4.</b> Upload issued policy back here</span>
        </div>

        {/* Side-by-side comparison tray when 2+ plans selected */}
        {comparedProducts.length >= 2 && (
          <div className="compare-tray">
            <div className="panelhead" style={{ marginBottom: 10 }}>
              <b>
                <Scale size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                Side-by-Side Comparison ({comparedProducts.length} selected)
              </b>
              <button className="textbtn" onClick={() => setCompareIds([])}>
                Clear comparison
              </button>
            </div>
            <div className="compare-cols">
              {comparedProducts.map((p) => (
                <div key={p.product_id} className="compare-col">
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 6 }}>
                    <div>
                      <b style={{ fontSize: 13 }}>{p.insurer}</b>
                      <div className="small muted">{p.product_name}</div>
                    </div>
                    <button
                      type="button"
                      className="icon-del"
                      aria-label={`Remove ${p.product_name} from comparison`}
                      onClick={() => toggleCompare(p.product_id)}
                    >
                      <X size={14} />
                    </button>
                  </div>
                  <div className="compare-kv"><span>Pricing</span><b>Official quote needed</b></div>
                  <div className="compare-kv"><span>Room Rent</span><b>{p.room_rent_limit}</b></div>
                  <div className="compare-kv"><span>Restoration</span><b>{p.restoration}</b></div>
                  <div className="compare-kv"><span>PED Wait</span><b>{p.ped_waiting_months} months</b></div>
                  <div className="compare-kv"><span>Base Co-pay</span><b>{p.copay_pct}%</b></div>
                  <button
                    type="button"
                    className="btn full"
                    style={{ marginTop: 8 }}
                    onClick={() => {
                      setHandoffResult(null);
                      setHandoffError('');
                      setHandoffPlan(p);
                    }}
                  >
                    {p.quote_cta_label || 'Get Official Quote'} <ExternalLink size={13} />
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Responsive Indian Insurer Policy Cards */}
        <div className="insurer-grid">
          {products.map((p) => {
            const isSaved = savedIds.has(p.product_id);
            const isCompared = compareIds.includes(p.product_id);
            const isExpanded = expandedId === p.product_id;
            const minSi = p.sum_insured_options?.length ? Math.min(...p.sum_insured_options) : p.default_sum_insured;
            const maxSi = p.sum_insured_options?.length ? Math.max(...p.sum_insured_options) : p.default_sum_insured;
            const ctaText = p.quote_cta_label || (p.quote_link_scope === 'insurer_general' ? 'Visit insurer to get a quote' : 'Get Official Quote');

            return (
              <article key={p.product_id} className="insurer-card" data-product-id={p.product_id}>
                <div className="insurer-card-head">
                  <div style={{ minWidth: 0 }}>
                    <div className="insurer-name">{p.insurer}</div>
                    <h4 className="plan-title">{p.product_name}</h4>
                  </div>
                  <div className="card-badges">
                    <span className="badge good">{p.fit_label || 'Educational fit check'}</span>
                    <span className="badge neutral">Official quote needed</span>
                  </div>
                </div>

                {p.needs_site_confirmation && (
                  <div className="stale-pill">
                    <AlertTriangle size={13} />
                    <span>{p.staleness_notice || 'Confirm current offering on insurer website.'}</span>
                  </div>
                )}

                <p className="card-price-note">
                  Live premium is not shown here — get your exact age &amp; city quote directly on{' '}
                  <b>{p.quote_destination_host || 'the insurer website'}</b>.
                </p>

                <div className="card-facts-grid">
                  <div>
                    <span>Sum Insured Range</span>
                    <b>{compact(minSi)} – {compact(maxSi)}</b>
                  </div>
                  <div>
                    <span>PED Waiting Period</span>
                    <b>{p.ped_waiting_months} months</b>
                  </div>
                  <div>
                    <span>Standard Co-pay</span>
                    <b>{p.copay_pct === 0 ? '0% (base)' : `${p.copay_pct}%`}</b>
                  </div>
                  <div>
                    <span>Deductible Options</span>
                    <b>{p.deductible_options?.length > 1 ? `₹0 to ${fmt(Math.max(...p.deductible_options))}` : 'Standard ₹0'}</b>
                  </div>
                </div>

                <div className="card-feature-list">
                  <div><b>Room rent:</b> {p.room_rent_limit}</div>
                  <div><b>Restoration:</b> {p.restoration}</div>
                  {p.why_matched?.[0] && (
                    <div className="card-fit-why">
                      <CheckCircle2 size={13} /> <span>{p.why_matched.slice(0, 2).join(' ')}</span>
                    </div>
                  )}
                </div>

                <div className="card-actions">
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setHandoffResult(null);
                      setHandoffError('');
                      setHandoffPlan(p);
                    }}
                  >
                    {ctaText} <ExternalLink size={14} />
                  </button>
                  <button
                    type="button"
                    className="btn secondary"
                    disabled={busy}
                    onClick={() => onShortlist && onShortlist(p)}
                  >
                    {isSaved ? <BookmarkCheck size={14} /> : <Bookmark size={14} />}
                    {isSaved ? 'Saved' : 'Save for Later'}
                  </button>
                  <button
                    type="button"
                    className={'btn secondary ' + (isCompared ? 'active-outline' : '')}
                    onClick={() => toggleCompare(p.product_id)}
                  >
                    <Scale size={14} /> {isCompared ? 'Comparing' : 'Compare'}
                  </button>
                  <button
                    type="button"
                    className="textbtn"
                    aria-expanded={isExpanded}
                    onClick={() => setExpandedId(isExpanded ? null : p.product_id)}
                    style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 4 }}
                  >
                    {isExpanded ? 'Hide Policy Details' : 'Read Policy Details'}
                    {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  </button>
                </div>

                {isExpanded && (
                  <div className="card-details-drawer">
                    <div className="detail-row">
                      <span>IRDAI UIN</span>
                      <code className="uin-code">{p.uin}</code>
                    </div>
                    <div className="detail-row">
                      <span>Wording &amp; Version</span>
                      <span>{p.wording_version} (Effective {p.effective_date})</span>
                    </div>
                    <div className="detail-row">
                      <span>Pre / Post Hospitalization</span>
                      <span>{p.pre_post_hospitalization_days}</span>
                    </div>
                    <div className="detail-row">
                      <span>Day Care &amp; AYUSH</span>
                      <span>{p.day_care} · {p.ayush_cover}</span>
                    </div>
                    <div className="detail-row">
                      <span>Key Exclusions</span>
                      <span>{(p.exclusions_summary || []).join(' · ')}</span>
                    </div>
                    <div className="detail-row">
                      <span>Source &amp; Last Checked</span>
                      <span>
                        {p.data_provenance} (Checked {(p.last_checked_at || '').slice(0, 10)})
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 8 }}>
                      <a
                        href={p.official_cis_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="textbtn"
                        style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}
                      >
                        Official CIS / Policy Wording <ExternalLink size={12} />
                      </a>
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>

        {/* Official Quote Handoff Modal / Confirmation Panel */}
        {handoffPlan && (
          <div className="handoff-backdrop" role="dialog" aria-modal="true" aria-labelledby="handoff-title">
            <div className="handoff-modal">
              <div className="panelhead" style={{ marginBottom: 8 }}>
                <h3 id="handoff-title" style={{ margin: 0 }}>
                  Leaving InsuraLife for {handoffPlan.insurer}
                </h3>
                <button
                  type="button"
                  className="icon-del"
                  aria-label="Close quote handoff dialog"
                  onClick={() => setHandoffPlan(null)}
                >
                  <X size={18} />
                </button>
              </div>

              <div className="notice" style={{ marginBottom: 12 }}>
                <Info size={16} />
                <span>
                  <b>You are leaving InsuraLife and applying directly with the insurer.</b> InsuraLife does not issue policies, collect premiums, or mark this plan as purchased when you click this link.
                </span>
              </div>

              <div className="subbox" style={{ marginBottom: 12 }}>
                <div><b>Plan:</b> {handoffPlan.insurer} — {handoffPlan.product_name}</div>
                <div className="small muted" style={{ marginTop: 4 }}>
                  <b>Official Destination:</b> <code className="uin-code">{handoffPlan.official_quote_url}</code>
                </div>
                <div className="small muted" style={{ marginTop: 4 }}>
                  <b>IRDAI UIN Reference:</b> <code className="uin-code">{handoffPlan.uin}</code> · No personal health data is sent in this link.
                </div>
              </div>

              <b className="small" style={{ display: 'block', marginBottom: 6 }}>What to expect on the insurer’s website:</b>
              <ol className="checks" style={{ margin: '0 0 14px', paddingLeft: 18 }}>
                {BUYING_STEPS.map((st, idx) => (
                  <li key={idx}>{st}</li>
                ))}
              </ol>

              {handoffError && <div className="notice error-box" style={{ marginBottom: 10 }}>{handoffError}</div>}

              {handoffResult && (
                <div className="notice ok" style={{ marginBottom: 10 }}>
                  <CheckCircle2 size={15} />
                  <span>
                    Official insurer portal opened ({handoffResult.destination_host}). Audit reference recorded (<code>QUOTE_HANDOFF_STARTED</code>). Once purchased, upload your issued policy PDF below.
                  </span>
                </div>
              )}

              <div className="btn-row" style={{ marginTop: 8 }}>
                <button
                  type="button"
                  className="btn"
                  disabled={handoffBusy}
                  onClick={() => confirmOfficialQuoteHandoff(handoffPlan)}
                >
                  <ExternalLink size={15} /> {handoffBusy ? 'Opening…' : 'Continue to Official Insurer Website'}
                </button>
                <a
                  href={handoffPlan.official_cis_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn secondary"
                >
                  Read Official CIS / Wording <ExternalLink size={13} />
                </a>
                <button type="button" className="btn secondary" onClick={() => setHandoffPlan(null)}>
                  Close
                </button>
              </div>
            </div>
          </div>
        )}

        {/* "I already bought a policy / Connect my policy" drawer */}
        {showConnectPolicy && (
          <div className="connect-policy-box">
            <div className="panelhead" style={{ marginBottom: showConnect ? 10 : 0 }}>
              <div>
                <b style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <ShieldCheck size={16} color="#0b988d" />
                  Already bought a policy from an insurer? Connect your issued policy
                </b>
                <span className="small muted">
                  Upload your issued policy schedule PDF/DOCX to extract insurer, UIN, sum insured, validity dates, and waiting periods.
                </span>
              </div>
              <button
                type="button"
                className="btn secondary"
                onClick={() => setShowConnect((s) => !s)}
              >
                {showConnect ? 'Hide Upload' : 'I already bought a policy'}
              </button>
            </div>

            {showConnect && (
              <div style={{ marginTop: 10 }}>
                <div className="inline-form" style={{ alignItems: 'center', marginBottom: 8 }}>
                  <input
                    type="file"
                    accept=".pdf,.docx"
                    onChange={(e) => setPolicyFile(e.target.files?.[0] || null)}
                  />
                  <button
                    type="button"
                    className="btn"
                    disabled={!policyFile || connectBusy}
                    onClick={uploadBoughtPolicy}
                  >
                    <FileUp size={15} /> {connectBusy ? 'Extracting…' : 'Extract & Connect Policy'}
                  </button>
                </div>
                <p className="small muted" style={{ margin: 0 }}>
                  Uploaded schedules are checked for policyholder name alignment and saved as <code>CUSTOMER_PROVIDED_UNVERIFIED</code> — InsuraLife never silently marks an uploaded PDF as <code>ACTIVE_ISSUED</code>.
                </p>
                {connectErr && <div className="notice error-box" style={{ marginTop: 8 }}>{connectErr}</div>}
                {connectedOut?.extracted && (
                  <div className="evidence" style={{ marginTop: 10 }}>
                    <div className="panelhead" style={{ marginBottom: 6 }}>
                      <b>
                        {connectedOut.extracted.insurer_name || 'Insurer detected'} — {connectedOut.extracted.plan_name || 'Policy Schedule'}
                      </b>
                      <span className="badge warn">
                        {connectedOut.extracted.policy_record_status || 'CUSTOMER_PROVIDED_UNVERIFIED'}
                      </span>
                    </div>
                    <div className="dti-strip">
                      <div><span>Policy Number</span><b>{connectedOut.extracted.policy_number || '—'}</b></div>
                      <div><span>UIN</span><b className="uin-code">{connectedOut.extracted.uin || '—'}</b></div>
                      <div><span>Sum Insured</span><b>{connectedOut.extracted.sum_insured ? fmt(connectedOut.extracted.sum_insured) : '—'}</b></div>
                      <div><span>Renewal Date</span><b>{connectedOut.extracted.renewal_date || '—'}</b></div>
                      <div><span>Holder Match</span><b>{connectedOut.extracted.policyholder_match_status || 'UNRESOLVED'}</b></div>
                    </div>
                    {connectedOut.extracted.policyholder_mismatch_detected && (
                      <div className="notice error-box" style={{ marginTop: 8 }}>
                        <AlertTriangle size={15} /> Policyholder name on the schedule ({connectedOut.extracted.policyholder_name}) does not match your account name. Please review before relying on this policy.
                      </div>
                    )}
                    <p className="small muted" style={{ marginTop: 6 }}>{connectedOut.extracted.issuer_verification_note}</p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
