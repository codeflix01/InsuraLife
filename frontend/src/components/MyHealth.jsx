import React, { useRef, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  Clock,
  FileCheck2,
  HeartPulse,
  ShieldCheck,
  UploadCloud,
} from 'lucide-react';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts';
import { request, stamp, tag } from '../api';

function Badge({ children, kind = 'neutral' }) {
  return <span className={'badge ' + kind}>{children}</span>;
}

function SimpleReportSummary({ doc, token, busy, run, setNotice }) {
  const [showIssueForm, setShowIssueForm] = useState(false);
  const [issueText, setIssueText] = useState('');
  const [pageFilter, setPageFilter] = useState('ALL');

  const ver = doc.verification || {};
  const cs = ver.customer_summary || {
    headline: ver.status === 'SOURCE_VERIFIED' ? 'Report verified' : 'Report read — verification pending',
    friendly_message:
      "We've read your medical report and extracted the available test results. We're checking the report's source. No action is needed from you right now.",
    lab_name: ver.issuer?.name || ver.metadata?.detected_issuer_name || 'Laboratory not identified',
    report_date: ver.metadata?.primary_report_date || 'Date not found',
    results_extracted_count: ver.extracted_fields?.length || 0,
    important_findings: [],
    authenticity_pending: ver.status !== 'SOURCE_VERIFIED',
    what_happens_next: 'Your health profile is updated automatically once verification completes.',
  };

  const pRead = ver.report_readability;
  const pAuth = ver.document_authenticity;
  const pReady = ver.baseline_readiness_pillar;
  const extracted = ver.extracted_fields || [];
  const pages = [...new Set(extracted.map((f) => f.page))].sort((a, b) => a - b);
  const shown = pageFilter === 'ALL' ? extracted : extracted.filter((f) => String(f.page) === String(pageFilter));

  const submitIssue = async (e) => {
    e.preventDefault();
    if (!issueText.trim()) return;
    const out = await run(() =>
      request(
        `/api/reports/${doc.id}/corrections`,
        {
          method: 'POST',
          body: JSON.stringify({
            field_code: 'GENERAL_REPORT_ISSUE',
            page: 1,
            original_value: 'Customer flagged report issue',
            corrected_value: issueText.trim().slice(0, 120),
            reason: issueText.trim(),
          }),
        },
        token
      )
    );
    if (out) {
      setIssueText('');
      setShowIssueForm(false);
      setNotice('Thanks — we logged your note for review while keeping your original report safely intact.');
    }
  };

  const isError = ver.status === 'INVALID_DOCUMENT';
  const isVerified = ver.status === 'SOURCE_VERIFIED';

  return (
    <div className="panel card-calm">
      <div className="report-hero">
        <div className={'report-hero-icon ' + (isError ? 'bad' : isVerified ? 'good' : 'pending')}>
          {isError ? <AlertCircle size={24} /> : isVerified ? <CheckCircle2 size={24} /> : <Clock size={24} />}
        </div>
        <div style={{ flex: 1 }}>
          <div className="panelhead" style={{ marginBottom: 4 }}>
            <h3 style={{ margin: 0 }}>{cs.headline}</h3>
            <span className="small muted">{doc.name}</span>
          </div>
          <p className="muted" style={{ margin: 0 }}>
            {cs.friendly_message}
          </p>
        </div>
      </div>

      {/* Three clear, separate customer-friendly concepts */}
      <div className="pillar-grid">
        <div className="pillar-card">
          <span className="small muted">Report Readability</span>
          <b>{pRead?.label || (isError ? 'Could not read' : 'Report read cleanly')}</b>
          <span className="small muted">{pRead?.summary || `${cs.results_extracted_count} results extracted`}</span>
        </div>
        <div className="pillar-card">
          <span className="small muted">Document Authenticity</span>
          <b>{pAuth?.label || (isVerified ? 'Source verified' : 'Verification pending')}</b>
          <span className="small muted">{pAuth?.summary || 'Independent lab verification status'}</span>
        </div>
        <div className="pillar-card">
          <span className="small muted">Baseline Readiness</span>
          <b>{pReady?.label || 'In progress'}</b>
          <span className="small muted">{pReady?.summary || cs.what_happens_next}</span>
        </div>
      </div>

      {/* Plain-English key facts */}
      <div className="meta-strip">
        <div>
          <span className="small muted">Laboratory</span>
          <strong>{cs.lab_name}</strong>
        </div>
        <div>
          <span className="small muted">Report Date</span>
          <strong>{cs.report_date}</strong>
        </div>
        <div>
          <span className="small muted">Results Extracted</span>
          <strong>{cs.results_extracted_count}</strong>
        </div>
        <div>
          <span className="small muted">Next Step</span>
          <strong>{cs.authenticity_pending ? 'No action needed now' : 'Complete'}</strong>
        </div>
      </div>

      {cs.important_findings?.length > 0 && (
        <div className="findings-box">
          <b>Key Health Highlights</b>
          <p className="small muted" style={{ margin: '2px 0 8px' }}>
            These values were outside standard reference intervals in your report (for your awareness only — not a medical diagnosis).
          </p>
          <ul>
            {cs.important_findings.map((h, i) => (
              <li key={i}>{h}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Single subtle optional issue report link + collapsible technical details */}
      <div className="report-footer-actions">
        <button className="textbtn" onClick={() => setShowIssueForm((v) => !v)}>
          Something looks incorrect? Report an issue.
        </button>
        <button
          className="textbtn"
          onClick={async () => {
            const r = await fetch('/api/reports/' + doc.id + '/download', { headers: { Authorization: 'Bearer ' + token } });
            if (!r.ok) return;
            const url = URL.createObjectURL(await r.blob());
            const a = document.createElement('a');
            a.href = url;
            a.download = doc.name;
            a.click();
            setTimeout(() => URL.revokeObjectURL(url), 3000);
          }}
        >
          Download original file
        </button>
      </div>

      {showIssueForm && (
        <form className="subbox" onSubmit={submitIssue} style={{ marginTop: 12 }}>
          <label style={{ marginTop: 0 }}>Tell us what looks wrong (e.g., wrong value, date, or lab name)</label>
          <textarea
            rows={2}
            required
            minLength={3}
            placeholder="Describe what looks incorrect..."
            value={issueText}
            onChange={(e) => setIssueText(e.target.value)}
          />
          <div className="btn-row">
            <button type="submit" className="btn" disabled={busy}>
              Submit Issue
            </button>
            <button type="button" className="btn secondary" onClick={() => setShowIssueForm(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      <details className="details-drawer">
        <summary>
          <ChevronDown size={16} /> View Report Details (Extracted values &amp; verification breakdown)
        </summary>
        <div className="details-body">
          {ver.dti && (
            <div className="dti-grid" style={{ marginBottom: 14 }}>
              <div className="dti-pill">
                <span>Readability Score</span>
                <b>{ver.dti.readability_score ?? ver.extraction_confidence}%</b>
              </div>
              <div className="dti-pill">
                <span>Internal DTI</span>
                <b>{ver.dti.dti_score}/100</b>
              </div>
              {Object.entries(ver.dti.factors || {}).map(([k, v]) => (
                <div key={k} className="dti-pill">
                  <span>{k.replaceAll('_', ' ')}</span>
                  <b>
                    {v.score}/{v.max}
                  </b>
                </div>
              ))}
            </div>
          )}

          {extracted.length > 0 ? (
            <>
              {pages.length > 1 && (
                <div className="tab-row" style={{ marginBottom: 10 }}>
                  <button className={'tab-btn ' + (pageFilter === 'ALL' ? 'active' : '')} onClick={() => setPageFilter('ALL')}>
                    All Pages ({extracted.length})
                  </button>
                  {pages.map((p) => (
                    <button
                      key={p}
                      className={'tab-btn ' + (String(pageFilter) === String(p) ? 'active' : '')}
                      onClick={() => setPageFilter(String(p))}
                    >
                      Page {p}
                    </button>
                  ))}
                </div>
              )}
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Page</th>
                      <th>Test</th>
                      <th>Result</th>
                      <th>Unit</th>
                      <th>Reference Range</th>
                      <th>Flag</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((f, i) => (
                      <tr key={i}>
                        <td>P{f.page}</td>
                        <td>
                          <b>{f.canonical_name}</b>
                        </td>
                        <td>{f.value}</td>
                        <td>{f.source_unit || f.normalized_unit || '—'}</td>
                        <td>{f.reference_interval || '—'}</td>
                        <td>
                          <Badge kind={tag(f.abnormal_flag)}>{f.abnormal_flag}</Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <p className="small muted">No structured test rows extracted from this file.</p>
          )}
        </div>
      </details>
    </div>
  );
}

export default function MyHealth({ token, dash, busy, run, setNotice, onGoCoverage }) {
  const [purpose, setPurpose] = useState('baseline');
  const [selectedDocId, setSelectedDocId] = useState(null);
  const fileRef = useRef(null);

  const docs = dash?.documents || [];
  const hasAnyBaseline = Boolean(dash?.eligibility?.provisional_baseline_unlocked || dash?.eligibility?.issuer_authenticated);
  const activeDoc = docs.find((d) => d.id === selectedDocId) || docs[0] || null;

  const originalBaseline = dash?.original_baseline || dash?.risk_history?.[0] || dash?.provisional_baseline;
  const currentRisk = dash?.current_risk || dash?.risk_history?.at(-1) || dash?.provisional_current;
  const isProvisionalOnly = !(dash?.risk_history?.length > 0) && Boolean(dash?.provisional_baseline);
  const delta = originalBaseline && currentRisk ? currentRisk.score - originalBaseline.score : null;
  const activeHistory = dash?.risk_history?.length ? dash.risk_history : dash?.provisional_history || [];
  const historyPoints = activeHistory.map((h, i) => ({
    label: h.is_provisional
      ? h.is_baseline || i === 0
        ? 'Provisional Baseline'
        : `Provisional Update ${i}`
      : h.is_baseline || i === 0
      ? 'Original Baseline'
      : `Update ${i}`,
    score: h.score,
  }));

  const handleUpload = async (file) => {
    if (!file) return;
    const out = await run(async () => {
      const form = new FormData();
      form.set('purpose', purpose);
      form.set('file', file);
      return await request('/api/reports/upload', { method: 'POST', body: form }, token);
    });
    if (out) {
      setSelectedDocId(out.document_id);
      setNotice(out.verification?.offline_verification?.badge_label || out.verification?.customer_summary?.headline || 'Report uploaded and analyzed.');
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  return (
    <div className="stack-lg">
      {/* 1. Upload Medical Report */}
      <div className="panel card-calm">
        <div className="panelhead">
          <div>
            <h2 style={{ margin: 0 }}>Upload a Medical Report</h2>
            <p className="muted small" style={{ margin: '4px 0 0' }}>
              Upload a lab PDF, Word document, or clear photo. We read the test results automatically.
            </p>
          </div>
          {hasAnyBaseline && (
            <div className="segmented">
              <button className={purpose === 'baseline' ? 'active' : ''} onClick={() => setPurpose('baseline')}>
                Baseline Checkup
              </button>
              <button className={purpose === 'event' ? 'active' : ''} onClick={() => setPurpose('event')}>
                New Health Event
              </button>
            </div>
          )}
        </div>

        <label className="dropzone dropzone-calm" style={{ marginBottom: 0 }}>
          <UploadCloud size={32} />
          <strong>{busy ? 'Reading your medical report…' : 'Click to choose a report or drop it here'}</strong>
          <span>PDF, DOCX, JPG or PNG · Up to 10 MB · Works with laboratories worldwide</span>
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.docx,.jpg,.jpeg,.png"
            disabled={busy}
            onChange={(e) => handleUpload(e.target.files?.[0])}
          />
        </label>
      </div>

      {/* 2. Latest / Selected Report Friendly Summary */}
      {activeDoc && <SimpleReportSummary doc={activeDoc} token={token} busy={busy} run={run} setNotice={setNotice} />}

      {/* 3. Simplified Health Risk Summary (Original Baseline vs Current) */}
      <div className="panel card-calm">
        <div className="panelhead">
          <div>
            <h3 style={{ margin: 0 }}>Your Health Risk Overview</h3>
            <p className="small muted" style={{ margin: '4px 0 0' }}>
              Your original verified baseline stays locked so you can clearly see how your health changes over time.
            </p>
          </div>
          {dash?.latest_decision?.suggested_coverage > (dash?.policy?.sum_insured || 0) && (
            <button className="btn secondary" onClick={onGoCoverage}>
              Review Coverage Options
            </button>
          )}
        </div>

        {originalBaseline ? (
          <>
            <div className="risk-trio">
              <div className="risk-tile">
                <span className="small muted">Original Baseline Risk</span>
                <strong>{originalBaseline.score} / 100</strong>
                <span className="small muted">{originalBaseline.band} · Unchanged</span>
              </div>
              <div className="risk-tile">
                <span className="small muted">Current Risk</span>
                <strong>{currentRisk.score} / 100</strong>
                <span className="small muted">{currentRisk.band}</span>
              </div>
              <div className="risk-tile">
                <span className="small muted">Change Since Baseline</span>
                <strong>{delta === 0 ? 'No change' : `${delta > 0 ? '+' : ''}${delta} pts`}</strong>
                <span className="small muted">{delta > 0 ? 'Higher coverage review suggested' : 'Stable'}</span>
              </div>
            </div>

            {currentRisk?.factors?.length > 0 && (
              <p className="small" style={{ marginTop: 14 }}>
                <b>What changed: </b>
                {currentRisk.factors[currentRisk.factors.length - 1]}
              </p>
            )}

            <div className="chartbox" style={{ marginTop: 10 }}>
              <ResponsiveContainer width="100%" height={190}>
                <LineChart data={historyPoints} margin={{ top: 10, right: 16, left: -20, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 6" stroke="#e6edf0" />
                  <XAxis dataKey="label" tick={{ fontSize: 12, fill: '#6b7b87' }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 12, fill: '#6b7b87' }} />
                  <Tooltip formatter={(v) => [`${v} / 100`, 'Health risk indicator']} />
                  <Line type="monotone" dataKey="score" stroke="#0b9e93" strokeWidth={3} dot={{ fill: '#0b9e93', r: 5 }} />
                </LineChart>
              </ResponsiveContainer>
            </div>

            <details className="details-drawer">
              <summary>View Advanced Assessment Details</summary>
              <div className="details-body">
                <p className="small muted">{currentRisk.disclaimer}</p>
                {currentRisk.ml_supplementary && (
                  <p className="small">
                    <b>Research ML Reference ({currentRisk.ml_supplementary.model_version}):</b>{' '}
                    {currentRisk.ml_supplementary.probability != null
                      ? `${(currentRisk.ml_supplementary.probability * 100).toFixed(1)}% (${currentRisk.ml_supplementary.risk_band})`
                      : currentRisk.ml_supplementary.status}{' '}
                    — {currentRisk.ml_supplementary.disclaimer}
                  </p>
                )}
              </div>
            </details>
          </>
        ) : (
          <div className="empty-calm">
            <HeartPulse size={30} />
            <b>No verified baseline risk yet</b>
            <p className="small muted">
              {docs.length
                ? "We've read your uploaded report and are checking its source. Your health risk overview updates once source verification completes."
                : 'Upload your first medical report above to establish your health baseline.'}
            </p>
          </div>
        )}
      </div>

      {/* 4. Report History */}
      {docs.length > 0 && (
        <div className="panel card-calm">
          <h3>Your Uploaded Reports ({docs.length})</h3>
          <div className="doclist">
            {docs.map((d) => (
              <div
                key={d.id}
                className={'docrow clickable ' + (activeDoc?.id === d.id ? 'docrow-selected' : '')}
                onClick={() => setSelectedDocId(d.id)}
              >
                <div className="docicon">
                  <FileCheck2 size={18} />
                </div>
                <div>
                  <b>{d.name}</b>
                  <span>
                    {d.verification?.customer_summary?.lab_name || 'Medical Report'} ·{' '}
                    {d.verification?.extracted_fields?.length || 0} results · {stamp(d.uploaded_at)}
                  </span>
                </div>
                <Badge kind={tag(d.verification?.status)}>
                  {d.verification?.document_authenticity?.label ||
                    (d.verification?.status === 'SOURCE_VERIFIED' ? 'Verified' : 'Verification pending')}
                </Badge>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
