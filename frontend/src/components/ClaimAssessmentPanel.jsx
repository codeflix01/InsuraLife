import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  HelpCircle,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { fmt, tag } from '../api';

function Badge({ kind = 'neutral', children }) {
  return <span className={`badge b-${kind}`}>{children}</span>;
}

export default function ClaimAssessmentPanel({ result, token }) {
  const [downloading, setDownloading] = useState(false);
  const [dlError, setDlError] = useState('');

  if (!result) return null;

  const asm = result.assessment || null;
  const claimId = result.claim_id || result.id;
  const outcome = asm?.screening_outcome || result.screening_outcome || result.status?.replaceAll('_', ' ') || 'PRELIMINARY PRE-CHECK';
  const pol = asm?.policy_context || {};
  const wp = asm?.waiting_period_analysis || {};
  const exp = asm?.expense_review || null;
  const concerns = asm?.concerns || [];
  const passed = asm?.checks_passed || [];
  const missingDocs = asm?.missing_documents || [];
  const clauses = asm?.relevant_clauses || [];
  const actions = asm?.suggested_actions || [];

  const downloadPdf = async () => {
    if (!claimId) return;
    setDownloading(true);
    setDlError('');
    try {
      const r = await fetch(`/api/claims/${claimId}/report.pdf`, {
        headers: { Authorization: 'Bearer ' + (token || sessionStorage.getItem('it') || '') },
      });
      if (!r.ok) {
        const msg = await r.text().catch(() => '');
        throw new Error(msg || 'Could not download Pre-Check PDF report.');
      }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = window.document.createElement('a');
      a.href = url;
      a.download = `insuralife_claim_precheck_${String(claimId).slice(0, 10)}.pdf`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
    } catch (e) {
      setDlError(e.message || 'Unable to generate PDF report right now.');
    } finally {
      setDownloading(false);
    }
  };

  const oopLabel =
    exp && exp.possible_customer_oop_min !== null && exp.possible_customer_oop_min !== undefined
      ? exp.possible_customer_oop_min === exp.possible_customer_oop_max
        ? fmt(exp.possible_customer_oop_min)
        : `${fmt(exp.possible_customer_oop_min)} – ${fmt(exp.possible_customer_oop_max)}`
      : 'Needs active policy';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {/* 1. Overall Preliminary Screening Banner + PDF Download */}
      <div
        className="evidence"
        style={{
          borderLeft: `4px solid ${
            tag(outcome) === 'good' ? '#15803d' : tag(outcome) === 'bad' ? '#b91c1c' : '#d97706'
          }`,
        }}
      >
        <div className="panelhead" style={{ flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
            <Badge kind={tag(outcome)}>{outcome}</Badge>
            {(result.is_sample_test_document || pol.is_sample_test_document) && (
              <Badge kind="warn">FICTIONAL TEST DOCUMENT</Badge>
            )}
            {pol.is_customer_reported && !pol.issuer_authenticated && (
              <Badge kind="neutral">CUSTOMER-REPORTED POLICY</Badge>
            )}
            {result.duplicate_prevented && <Badge kind="neutral">DUPLICATE RETRY PREVENTED</Badge>}
          </div>
          {claimId && (
            <button
              type="button"
              className="btn secondary"
              disabled={downloading}
              onClick={downloadPdf}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 12px', fontSize: 13 }}
            >
              <Download size={15} />
              {downloading ? 'Preparing PDF…' : 'Download Pre-Check Report'}
            </button>
          )}
        </div>
        <p style={{ margin: '0 0 6px', fontSize: 14, lineHeight: 1.5 }}>
          {asm?.screening_summary || result.screening_summary || result.notice}
        </p>
        <p className="small muted" style={{ margin: 0 }}>
          Preliminary AI screening ONLY — not an insurer approval, rejection, authorization, or settlement decision.
        </p>
        {dlError && (
          <div className="notice error-box" style={{ marginTop: 8 }}>
            <AlertTriangle size={14} /> {dlError}
          </div>
        )}
      </div>

      {/* Waiting-Period & Policy Timing Strip (when policy & admission dates available) */}
      {wp?.admission_date && (
        <div className="dti-strip">
          <div>
            <span>Policy Period</span>
            <b>{pol.starts_on ? `${pol.starts_on} → ${pol.ends_on}` : 'No active policy'}</b>
          </div>
          <div>
            <span>Hospitalization</span>
            <b>
              {wp.admission_date}
              {wp.days_since_policy_start !== null && wp.days_since_policy_start !== undefined
                ? ` (Day ${wp.days_since_policy_start + 1})`
                : ''}
            </b>
          </div>
          <div>
            <span>Initial {wp.initial_wait_days || 30}-Day Wait</span>
            <b>
              {wp.inside_initial_wait
                ? wp.accident_documented
                  ? 'Accident Exception (Needs Proof)'
                  : 'Waiting-Period Risk'
                : wp.days_since_policy_start !== null && wp.days_since_policy_start !== undefined
                  ? 'Cleared'
                  : 'Unverified'}
            </b>
          </div>
          <div>
            <span>PED ({wp.ped_wait_months || 36}m) Wait</span>
            <b>{wp.ped_triggered ? 'Possible Conflict' : 'Not Triggered'}</b>
          </div>
        </div>
      )}

      {/* 2. Checks Passed */}
      {passed.length > 0 && (
        <div>
          <h4 style={{ margin: '0 0 6px', fontSize: 14, display: 'flex', alignItems: 'center', gap: 6 }}>
            <CheckCircle2 size={16} color="#15803d" /> Checks Passed ({passed.length})
          </h4>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {passed.map((p, idx) => (
              <div
                key={idx}
                style={{
                  background: '#f0fdf4',
                  border: '1px solid #bbf7d0',
                  borderRadius: 8,
                  padding: '8px 10px',
                  fontSize: 13,
                }}
              >
                <b>{p.check}:</b> {p.detail}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 3. Potential Rejection / Coverage Concerns */}
      <div>
        <h4 style={{ margin: '0 0 6px', fontSize: 14, display: 'flex', alignItems: 'center', gap: 6 }}>
          <ShieldAlert size={16} color="#b45309" /> Potential Rejection &amp; Coverage Concerns ({concerns.length})
        </h4>
        {concerns.length === 0 ? (
          <p className="small muted" style={{ margin: 0 }}>
            No material rejection or coverage concerns identified from currently available records.
          </p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {concerns.map((c, idx) => (
              <div
                key={c.id || idx}
                style={{
                  background: c.severity === 'CRITICAL' ? '#fef2f2' : c.severity === 'HIGH' ? '#fffbeb' : '#f8fafc',
                  border: `1px solid ${
                    c.severity === 'CRITICAL' ? '#fecaca' : c.severity === 'HIGH' ? '#fde68a' : '#e2e8f0'
                  }`,
                  borderRadius: 10,
                  padding: '10px 12px',
                  fontSize: 13,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 6, marginBottom: 4 }}>
                  <b>{c.title}</b>
                  <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                    <Badge kind={tag(c.severity)}>{c.severity}</Badge>
                    <Badge kind={c.status === 'CONFIRMED' ? 'bad' : 'warn'}>
                      {c.status === 'CONFIRMED' ? 'Confirmed Issue' : 'Uncertain — Verify'}
                    </Badge>
                  </div>
                </div>
                <p style={{ margin: '4px 0', lineHeight: 1.45 }}>{c.explanation}</p>
                <div className="small muted" style={{ marginTop: 4 }}>
                  <div><b>Triggered by:</b> {c.evidence}</div>
                  <div><b>Policy clause:</b> {c.policy_clause}</div>
                </div>
                <div style={{ marginTop: 6, paddingTop: 6, borderTop: '1px dashed #cbd5e1' }}>
                  <b>What you can do next:</b> {c.next_step}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 4. Missing Evidence Checklist */}
      {missingDocs.length > 0 && (
        <div>
          <h4 style={{ margin: '0 0 6px', fontSize: 14, display: 'flex', alignItems: 'center', gap: 6 }}>
            <FileText size={16} color="#1d4ed8" /> Missing Evidence &amp; Submission Checklist ({missingDocs.length})
          </h4>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {missingDocs.map((m, idx) => (
              <div
                key={idx}
                style={{
                  background: '#f8fafc',
                  border: '1px solid #e2e8f0',
                  borderRadius: 8,
                  padding: '8px 10px',
                  fontSize: 13,
                }}
              >
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap', marginBottom: 2 }}>
                  <Badge kind={tag(m.priority)}>{m.priority}</Badge>
                  <b>{m.document}</b>
                </div>
                <div className="small muted">{m.reason}</div>
                <div className="small" style={{ marginTop: 2 }}><b>Action:</b> {m.action}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 5. Real Claim Expense Assessment */}
      {exp && (
        <div>
          <h4 style={{ margin: '0 0 6px', fontSize: 14, display: 'flex', alignItems: 'center', gap: 6 }}>
            <ShieldCheck size={16} color="#0f766e" /> Itemized Claim Expense Assessment
          </h4>
          <div className="dti-strip" style={{ marginBottom: 8 }}>
            <div><span>Total Hospital Bill</span><b>{fmt(exp.total_hospital_bill)}</b></div>
            <div><span>Advance Paid</span><b>{fmt(exp.advance_paid)}</b></div>
            <div><span>Outstanding Balance</span><b>{fmt(exp.outstanding_balance)}</b></div>
            <div>
              <span>Potentially Admissible</span>
              <b>{exp.potentially_admissible_charges !== null && exp.potentially_admissible_charges !== undefined ? fmt(exp.potentially_admissible_charges) : 'Needs policy'}</b>
            </div>
            <div><span>Potentially Excluded</span><b>{fmt(exp.potentially_excluded_charges)}</b></div>
            <div><span>Unknown (Confirm Policy)</span><b>{fmt(exp.unknown_amounts_requiring_policy_confirmation)}</b></div>
            <div>
              <span>Deductible / Co-pay</span>
              <b>{exp.deductible !== null && exp.deductible !== undefined ? `${fmt(exp.deductible)} / ${exp.copay_pct ?? 0}%` : 'Unknown'}</b>
            </div>
            <div><span>Possible Out-of-Pocket</span><b>{oopLabel}</b></div>
          </div>
          <p className="small" style={{ margin: '0 0 8px', lineHeight: 1.45 }}>{exp.calculation_note}</p>

          {exp.itemized_breakdown?.length > 0 && (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Expense Item</th>
                    <th>Billed</th>
                    <th>Assessment</th>
                    <th>Policy Rule &amp; Notes</th>
                  </tr>
                </thead>
                <tbody>
                  {exp.itemized_breakdown.map((row, idx) => (
                    <tr key={idx}>
                      <td><b>{row.item}</b></td>
                      <td>{fmt(row.amount)}</td>
                      <td>
                        <Badge kind={tag(row.status)}>
                          {row.status === 'POTENTIALLY_ADMISSIBLE'
                            ? 'Potentially Admissible'
                            : row.status === 'POTENTIALLY_EXCLUDED'
                              ? 'Potentially Excluded'
                              : row.status === 'PARTIAL_SUBLIMIT'
                                ? 'Sublimit Cap'
                                : 'Needs Policy Check'}
                        </Badge>
                      </td>
                      <td className="small">{row.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* 6. Relevant Insurer Policy Clauses */}
      {clauses.length > 0 && (
        <div>
          <h4 style={{ margin: '0 0 6px', fontSize: 14 }}>Relevant Insurer Policy Clauses &amp; Regulatory Rules</h4>
          <ul className="checks" style={{ margin: 0 }}>
            {clauses.map((cl, idx) => (
              <li key={idx}>
                <b>{cl.title}</b> <span className="muted">({cl.source})</span>: {cl.summary}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* 7. Suggested Actions Before Submission */}
      {actions.length > 0 && (
        <div style={{ background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: 10, padding: '10px 12px' }}>
          <h4 style={{ margin: '0 0 6px', fontSize: 14 }}>Suggested Actions Before Submitting Your Claim</h4>
          <ol style={{ margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.55 }}>
            {actions.map((step, idx) => (
              <li key={idx}>{step}</li>
            ))}
          </ol>
        </div>
      )}

      {/* 8. Expandable Technical Evidence & Limitations */}
      <details style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 12px' }}>
        <summary style={{ cursor: 'pointer', fontSize: 13, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6 }}>
          <HelpCircle size={14} /> Technical Evidence, Policy Provenance &amp; Limitations
        </summary>
        <div className="small muted" style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div><b>Machine Status Code:</b> <code>{result.status}</code> · <b>Evidence Type:</b> <code>{result.evidence_type || 'claim_packet'}</code> · <b>Policy Wording Source:</b> <code>{pol.policy_wording_source || 'N/A'}</code></div>
          {pol.unknown_policy_terms?.length > 0 && (
            <div>
              <b>Policy terms not verifiable from uploaded document alone:</b> {pol.unknown_policy_terms.join('; ')}.
            </div>
          )}
          {result.reasons?.length > 0 && (
            <ul className="checks" style={{ margin: '4px 0' }}>
              {result.reasons.map((r, i) => <li key={i}>{r}</li>)}
            </ul>
          )}
          <div>{asm?.disclaimer || result.notice}</div>
        </div>
      </details>
    </div>
  );
}
