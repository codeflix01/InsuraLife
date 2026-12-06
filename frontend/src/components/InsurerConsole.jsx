import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  ClipboardCheck,
  Cpu,
  FileSearch2,
  Link2,
  PhoneCall,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { fmt, compact, stamp, tag, request } from '../api';

function Badge({ children, kind = 'neutral' }) {
  return <span className={'badge ' + kind}>{children}</span>;
}

export default function InsurerConsole({ token, queue, busy, run, refresh, setNotice }) {
  const [tab, setTab] = useState('underwriting');
  const [evidenceQueue, setEvidenceQueue] = useState([]);
  const [mlReg, setMlReg] = useState(null);
  const [connectors, setConnectors] = useState(null);
  const [auditCheck, setAuditCheck] = useState(null);
  const [reviewReasons, setReviewReasons] = useState('Verified longitudinal medical evidence reviewed by human underwriter.');
  const [offerPremium, setOfferPremium] = useState('20700');
  const [offerEffDate, setOfferEffDate] = useState('2027-11-12');
  const [evNote, setEvNote] = useState('');
  const [appealNote, setAppealNote] = useState('');
  const [ticketReply, setTicketReply] = useState({});

  const loadExtra = async () => {
    try {
      const [ev, ml, conn, aud] = await Promise.all([
        request('/api/insurer/evidence-queue', {}, token),
        request('/api/ml/registry', {}, token),
        request('/api/connectors/status', {}, token),
        request('/api/audit/verify', {}, token),
      ]);
      setEvidenceQueue(ev.evidence_reviews || []);
      setMlReg(ml);
      setConnectors(conn);
      setAuditCheck(aud);
    } catch {
      // handled cleanly
    }
  };

  useEffect(() => {
    loadExtra();
  }, [queue]);

  const applications = queue?.applications || [];
  const appeals = queue?.appeals || [];
  const claims = queue?.claims || [];
  const tickets = queue?.callback_tickets || [];

  const doUnderwriting = async (app, decision) => {
    const out = await run(() =>
      request(
        `/api/insurer/applications/${app.id}/review`,
        {
          method: 'POST',
          body: JSON.stringify({
            decision,
            reasons: [reviewReasons || 'Reviewed by insurer underwriter'],
            notes: reviewReasons,
            expected_version: app.version,
          }),
        },
        token
      )
    );
    if (out) setNotice(`Underwriting action recorded: ${decision}`);
  };

  const doIssueOffer = async (app) => {
    const out = await run(() =>
      request(
        `/api/insurer/applications/${app.id}/issue-offer`,
        {
          method: 'POST',
          body: JSON.stringify({
            product_code: app.requested_product_code,
            offered_annual_premium: Number(offerPremium) || undefined,
            effective_date: offerEffDate || app.eligible_date,
            expires_in_days: 14,
            authorization_note: reviewReasons,
            expected_version: app.version,
          }),
        },
        token
      )
    );
    if (out) setNotice('Authorized renewal offer issued to customer.');
  };

  const doActivate = async (app) => {
    const out = await run(() =>
      request(
        `/api/insurer/applications/${app.id}/activate`,
        {
          method: 'POST',
          body: JSON.stringify({ expected_version: app.version }),
        },
        token
      )
    );
    if (out) setNotice('Customer-accepted offer activated as new versioned policy.');
  };

  const doResolveAppeal = async (ap, outcome) => {
    const out = await run(() =>
      request(
        `/api/insurer/appeals/${ap.id}/resolve`,
        {
          method: 'POST',
          body: JSON.stringify({
            outcome,
            resolution_note: appealNote || `Appeal resolved as ${outcome} by insurer reviewer.`,
          }),
        },
        token
      )
    );
    if (out) {
      setAppealNote('');
      setNotice(`Appeal resolved: ${outcome}`);
    }
  };

  const doEvidenceAction = async (item, action) => {
    const out = await run(() =>
      request(
        `/api/insurer/evidence-queue/${item.id}/action`,
        {
          method: 'POST',
          body: JSON.stringify({
            action,
            note: evNote || `Investigator marked ${action}`,
            evidence_request_text: action === 'REQUEST_MORE_INFO' ? evNote || 'Please upload a verified lab-issued PDF.' : '',
          }),
        },
        token
      )
    );
    if (out) {
      setEvNote('');
      await loadExtra();
      setNotice(`Evidence review updated: ${action}`);
    }
  };

  const doUpdateTicket = async (t, status) => {
    const out = await run(() =>
      request(
        `/api/insurer/support/${t.id}/update`,
        {
          method: 'POST',
          body: JSON.stringify({
            status,
            assigned_to: 'InsuraLife Specialist Desk',
            note: ticketReply[t.id] || `Status changed to ${status}`,
          }),
        },
        token
      )
    );
    if (out) {
      setTicketReply((m) => ({ ...m, [t.id]: '' }));
      setNotice(`Ticket ${t.id.slice(0, 8)} updated to ${status}`);
    }
  };

  const doRollbackML = async () => {
    const out = await run(() =>
      request('/api/ml/rollback', { method: 'POST', body: JSON.stringify({}) }, token)
    );
    if (out) {
      setMlReg(out);
      setNotice(`ML active version switched to ${out.active_version}`);
    }
  };

  const doRefreshKB = async () => {
    const out = await run(() => request('/api/insurer/kb/refresh', { method: 'POST' }, token));
    if (out) {
      await loadExtra();
      setNotice(`Knowledge base re-indexed (${out.kb_meta?.chunk_count} chunks).`);
    }
  };

  return (
    <>
      <div className="sectionhead">
        <div className="section-icon">
          <ShieldCheck size={21} />
        </div>
        <div>
          <h2>Insurer Underwriting, Evidence &amp; Governance Workbench</h2>
          <p>
            Human-in-the-loop underwriting approvals, authorized offer issuance, evidence investigations, ML model registry,
            and tamper-evident audit verification.
          </p>
        </div>
      </div>

      <div className="stats">
        <div className="statcard">
          <div className="stat-icon">
            <ShieldCheck size={21} />
          </div>
          <div className="muted small">Underwriting Apps</div>
          <div className="statvalue">{applications.length}</div>
          <div className="small muted">Human decision required</div>
        </div>
        <div className="statcard">
          <div className="stat-icon amber">
            <ShieldAlert size={21} />
          </div>
          <div className="muted small">Evidence Review Queue</div>
          <div className="statvalue">{evidenceQueue.length}</div>
          <div className="small muted">Flagged / non-verified docs</div>
        </div>
        <div className="statcard">
          <div className="stat-icon">
            <ClipboardCheck size={21} />
          </div>
          <div className="muted small">Claim Pre-Checks</div>
          <div className="statvalue">{claims.length}</div>
          <div className="small muted">Never auto-settled</div>
        </div>
        <div className="statcard">
          <div className="stat-icon purple">
            <PhoneCall size={21} />
          </div>
          <div className="muted small">Support Tickets</div>
          <div className="statvalue">{tickets.length}</div>
          <div className="small muted">No telephony connected</div>
        </div>
      </div>

      <div className="tab-row">
        {[
          ['underwriting', `Underwriting & Appeals (${applications.length})`],
          ['evidence', `Evidence Queue (${evidenceQueue.length})`],
          ['claims_support', `Claims & Support (${claims.length + tickets.length})`],
          ['governance', 'ML Registry, Audit & Connectors'],
        ].map(([id, label]) => (
          <button key={id} className={'tab-btn ' + (tab === id ? 'active' : '')} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
        <button className="btn secondary" style={{ marginLeft: 'auto' }} onClick={() => { refresh(); loadExtra(); }}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      {tab === 'underwriting' && (
        <div className="panel">
          <h3>Underwriting Inbox &amp; Authorized Offer Issuance</h3>
          <div className="two-cols" style={{ marginBottom: 16 }}>
            <div>
              <label style={{ marginTop: 0 }}>Underwriter decision rationale</label>
              <input value={reviewReasons} onChange={(e) => setReviewReasons(e.target.value)} />
            </div>
            <div className="inline-form">
              <div>
                <label style={{ marginTop: 0 }}>Offer annual premium (₹)</label>
                <input type="number" value={offerPremium} onChange={(e) => setOfferPremium(e.target.value)} />
              </div>
              <div>
                <label style={{ marginTop: 0 }}>Effective date (≥ renewal)</label>
                <input type="date" value={offerEffDate} onChange={(e) => setOfferEffDate(e.target.value)} />
              </div>
            </div>
          </div>

          {!applications.length ? (
            <p className="muted small">No customer coverage review applications yet. Log in as Customer to request a review.</p>
          ) : (
            applications.map((a) => (
              <div key={a.id} className="review-card">
                <div className="panelhead" style={{ marginBottom: 6 }}>
                  <b>
                    App {a.id.slice(0, 8)} · {a.requested_product_name} ({compact(a.requested_sum_insured)} vs current{' '}
                    {compact(a.current_sum_insured)})
                  </b>
                  <Badge kind={tag(a.state)}>{a.state.replaceAll('_', ' ')}</Badge>
                </div>
                <div className="small muted">
                  Version v{a.version} · Eligible Renewal: {a.eligible_date} · Updated {stamp(a.updated_at)}
                </div>
                <p className="small">{a.recommendation_summary}</p>
                {a.customer_note && <p className="small muted">Customer note: “{a.customer_note}”</p>}

                <div className="btn-row">
                  {['UNDERWRITER_REVIEW', 'ADDITIONAL_EVIDENCE'].includes(a.state) && (
                    <>
                      <button className="btn" disabled={busy} onClick={() => doIssueOffer(a)}>
                        <CheckCircle2 size={15} /> Issue Renewal Offer
                      </button>
                      <button className="btn secondary" disabled={busy} onClick={() => doUnderwriting(a, 'REQUEST_MORE_INFO')}>
                        Request More Info / Retest
                      </button>
                      <button className="btn secondary" disabled={busy} onClick={() => doUnderwriting(a, 'DEFER_TO_RENEWAL')}>
                        Defer to Renewal
                      </button>
                      <button className="btn secondary" disabled={busy} onClick={() => doUnderwriting(a, 'DENY')}>
                        <XCircle size={15} /> Deny with Reasons
                      </button>
                    </>
                  )}
                  {a.state === 'ACTIVATION_PENDING' && (
                    <button className="btn" disabled={busy} onClick={() => doActivate(a)}>
                      <ShieldCheck size={15} /> Activate Customer-Accepted Policy
                    </button>
                  )}
                </div>
              </div>
            ))
          )}

          {appeals.length > 0 && (
            <>
              <h3 style={{ marginTop: 22 }}>Customer Appeals</h3>
              <label style={{ marginTop: 0 }}>Resolution note</label>
              <input
                placeholder="Explain appeal outcome..."
                value={appealNote}
                onChange={(e) => setAppealNote(e.target.value)}
                style={{ marginBottom: 12 }}
              />
              {appeals.map((ap) => (
                <div key={ap.id} className="review-item">
                  <div className="panelhead" style={{ marginBottom: 4 }}>
                    <b>Appeal {ap.id.slice(0, 8)}</b>
                    <Badge kind={tag(ap.status)}>{ap.status.replaceAll('_', ' ')}</Badge>
                  </div>
                  <p className="small">{ap.reason}</p>
                  {['SUBMITTED', 'UNDER_REVIEW'].includes(ap.status) && (
                    <div className="btn-row">
                      <button className="btn" disabled={busy} onClick={() => doResolveAppeal(ap, 'OVERTURNED_TO_REVIEW')}>
                        Reopen Underwriting Review
                      </button>
                      <button className="btn secondary" disabled={busy} onClick={() => doResolveAppeal(ap, 'UPHELD_ORIGINAL')}>
                        Uphold Original Decision
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </>
          )}
        </div>
      )}

      {tab === 'evidence' && (
        <div className="panel">
          <h3>Manual Evidence &amp; DTI Investigator Queue</h3>
          <label style={{ marginTop: 0 }}>Investigator note / evidence request message</label>
          <input
            placeholder="e.g., Requesting direct issuing-lab verification or original signed discharge PDF..."
            value={evNote}
            onChange={(e) => setEvNote(e.target.value)}
            style={{ marginBottom: 14 }}
          />
          {!evidenceQueue.length ? (
            <p className="muted small">No non-verified or suspicious documents awaiting investigation.</p>
          ) : (
            evidenceQueue.map((item) => (
              <div key={item.id} className="review-card">
                <div className="panelhead" style={{ marginBottom: 6 }}>
                  <b>
                    {item.filename} ({item.purpose}) — {item.customer_name}
                  </b>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <Badge kind={tag(item.document_status)}>{item.document_status}</Badge>
                    <Badge kind={tag(item.review_status)}>{item.review_status.replaceAll('_', ' ')}</Badge>
                  </div>
                </div>
                <div className="small muted">
                  DTI: <b>{item.dti_score}/100</b> · RAS: <b>{item.ras_score}/100</b> · Uploaded {stamp(item.uploaded_at)}
                </div>
                <p className="small">{(item.signals || []).join(' • ')}</p>
                <div className="btn-row">
                  <button className="btn secondary" disabled={busy} onClick={() => doEvidenceAction(item, 'REQUEST_MORE_INFO')}>
                    Request Evidence
                  </button>
                  <button className="btn" disabled={busy} onClick={() => doEvidenceAction(item, 'MARK_VERIFIED_BY_INVESTIGATOR')}>
                    Mark Investigator Verified
                  </button>
                  <button className="btn secondary" disabled={busy} onClick={() => doEvidenceAction(item, 'CONFIRM_INVALID')}>
                    Confirm Invalid
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {tab === 'claims_support' && (
        <div className="two-cols">
          <div className="panel">
            <h3>Claim Pre-Checks (Exception Queue)</h3>
            {!claims.length ? (
              <p className="muted small">No claim pre-checks yet.</p>
            ) : (
              claims.map((c) => (
                <div className="review-item" key={c.id}>
                  <div className="panelhead" style={{ marginBottom: 4 }}>
                    <b>{fmt(c.amount)}</b>
                    <Badge kind={tag(c.status)}>{c.status}</Badge>
                  </div>
                  <p className="small muted">{c.reasons?.join(' ')}</p>
                </div>
              ))
            )}
          </div>
          <div className="panel">
            <h3>Customer Support &amp; Callback Desk</h3>
            {!tickets.length ? (
              <p className="muted small">No callback tickets yet.</p>
            ) : (
              tickets.map((t) => (
                <div className="review-card" key={t.id}>
                  <div className="panelhead" style={{ marginBottom: 4 }}>
                    <b>
                      Ticket {t.id.slice(0, 8)} · {t.phone}
                    </b>
                    <Badge kind={tag(t.status)}>{t.status}</Badge>
                  </div>
                  <p className="small">{t.message}</p>
                  <div className="small muted">Telephony: {t.telephony_status || 'NOT_CONFIGURED'} (no auto-dialer)</div>
                  <input
                    placeholder="Specialist response note..."
                    value={ticketReply[t.id] || ''}
                    onChange={(e) => setTicketReply((m) => ({ ...m, [t.id]: e.target.value }))}
                    style={{ margin: '8px 0' }}
                  />
                  <div className="btn-row">
                    <button className="btn secondary" disabled={busy} onClick={() => doUpdateTicket(t, 'IN_PROGRESS')}>
                      In Progress
                    </button>
                    <button className="btn" disabled={busy} onClick={() => doUpdateTicket(t, 'RESOLVED')}>
                      Resolve
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {tab === 'governance' && (
        <>
          <div className="two-cols">
            <div className="panel">
              <div className="panelhead">
                <h3>
                  <Cpu size={17} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                  Calibrated Health ML Registry (UCI Heart Disease)
                </h3>
                <Badge kind={mlReg?.available ? 'good' : 'warn'}>
                  {mlReg?.active_version || 'UNAVAILABLE'}
                </Badge>
              </div>
              {mlReg?.active_model_card ? (
                <>
                  <div className="details">
                    <div>
                      <span>Selected Family</span>
                      <strong>{mlReg.active_model_card.selected_model_family}</strong>
                    </div>
                    <div>
                      <span>Full 13-Feature Test ROC-AUC</span>
                      <strong>
                        {mlReg.active_model_card.heldout_test_metrics_full_13_features.roc_auc} (95% CI{' '}
                        {mlReg.active_model_card.heldout_test_metrics_full_13_features.roc_auc_ci95.join('–')})
                      </strong>
                    </div>
                    <div>
                      <span>Full 13-Feature PR-AUC / Brier</span>
                      <strong>
                        {mlReg.active_model_card.heldout_test_metrics_full_13_features.pr_auc} /{' '}
                        {mlReg.active_model_card.heldout_test_metrics_full_13_features.brier_score}
                      </strong>
                    </div>
                    <div>
                      <span>4-Feature Basic Lab Subset AUC</span>
                      <strong>
                        {mlReg.active_model_card.heldout_test_metrics_lab_4_features.roc_auc} (lower — partial inputs flagged)
                      </strong>
                    </div>
                    <div>
                      <span>Dataset Provenance</span>
                      <strong>UCI 4-Cohort (918 clean rows, CC BY 4.0)</strong>
                    </div>
                  </div>
                  <div className="btn-row" style={{ marginTop: 12 }}>
                    <button className="btn secondary" disabled={busy} onClick={doRollbackML}>
                      <RotateCcw size={15} /> Switch / Rollback Model Version
                    </button>
                    <button className="btn secondary" disabled={busy} onClick={doRefreshKB}>
                      <RefreshCw size={15} /> Re-index RAG Policy KB
                    </button>
                  </div>
                </>
              ) : (
                <p className="muted small">No trained model card available.</p>
              )}
            </div>

            <div className="panel">
              <div className="panelhead">
                <h3>Audit Hash-Chain Integrity</h3>
                <Badge kind={auditCheck?.valid ? 'good' : 'bad'}>
                  {auditCheck?.valid ? 'CHAIN VERIFIED' : 'CHECK FAILED'}
                </Badge>
              </div>
              <div className="details">
                <div>
                  <span>Verified Chained Events</span>
                  <strong>{auditCheck?.checked ?? 0}</strong>
                </div>
                <div>
                  <span>Head SHA-256</span>
                  <strong>{auditCheck?.head_hash?.slice(0, 20) || '—'}…</strong>
                </div>
              </div>
              <div className="hint">
                <ShieldCheck size={16} />
                Every upload, underwriting review, offer decision, AI tool call, and rollback is SHA-256 hash-chained in SQLite.
              </div>
            </div>
          </div>

          <div className="panel">
            <div className="panelhead">
              <h3>
                <Link2 size={17} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                External Integration Adapters &amp; Freshness
              </h3>
              <span className="small muted">Honest status — never fabricates live connections</span>
            </div>
            <div className="doclist">
              {(connectors?.connectors || []).map((c) => (
                <div key={c.id} className="docrow">
                  <div className="docicon">
                    <FileSearch2 size={18} />
                  </div>
                  <div>
                    <b>{c.name}</b>
                    <span>
                      {c.source_version} · {c.error || c.note}
                    </span>
                  </div>
                  <Badge kind={tag(c.status)}>{c.status.replaceAll('_', ' ')}</Badge>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </>
  );
}
