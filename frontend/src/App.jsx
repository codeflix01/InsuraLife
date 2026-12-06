import React, { useEffect, useState, useRef } from 'react';
import {
  Activity,
  ArrowRight,
  BarChart3,
  Bell,
  Bot,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  Cpu,
  Download,
  FileCheck2,
  FileSearch2,
  FileUp,
  HeartPulse,
  HelpCircle,
  LayoutDashboard,
  LockKeyhole,
  LogOut,
  PhoneCall,
  RefreshCw,
  ScanText,
  Server,
  ShieldAlert,
  ShieldCheck,
  UploadCloud,
  User,
  UserPlus,
  XCircle,
  AlertTriangle,
} from 'lucide-react';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts';
import { fmt, compact, stamp, tag, request, makeIdemKey } from './api';
import InsuraFinance from './components/InsuraFinance';
import IndianPolicyCards from './components/IndianPolicyCards';
import InsuraAI from './components/InsuraAI';
import PersonalDetails from './components/PersonalDetails';
import ClaimAssessmentPanel from './components/ClaimAssessmentPanel';
import DiagnosticsModal from './components/DiagnosticsModal';
import { SupportDesk } from './components/SupportAndTimeline';

const initialUser = (() => {
  try {
    return JSON.parse(sessionStorage.getItem('iu') || 'null');
  } catch {
    return null;
  }
})();

function Badge({ children, kind = 'neutral' }) {
  return <span className={'badge ' + kind}>{children}</span>;
}

function IconHead({ icon: Icon, label, note }) {
  return (
    <div className="sectionhead">
      <div className="section-icon">
        <Icon size={21} />
      </div>
      <div>
        <h2>{label}</h2>
        <p>{note}</p>
      </div>
    </div>
  );
}

function Mini({ label, value, sub, icon: Icon, color }) {
  return (
    <div className="statcard">
      <div className={'stat-icon ' + (color || 'teal')}>
        <Icon size={21} />
      </div>
      <div className="muted small">{label}</div>
      <div className="statvalue">{value}</div>
      <div className="small muted">{sub}</div>
    </div>
  );
}

function Button({ children, icon: Icon, secondary = false, disabled = false, onClick, type = 'button', className = '' }) {
  return (
    <button type={type} className={(secondary ? 'btn secondary' : 'btn') + ' ' + className} onClick={onClick} disabled={disabled}>
      {Icon && <Icon size={16} />} {children}
    </button>
  );
}

function Empty({ text }) {
  return (
    <div className="empty">
      <FileSearch2 size={30} />
      <p>{text}</p>
    </div>
  );
}

function TrendChart({ history }) {
  const points = history.map((h, i) => {
    const dt = h.report_date || (h.created_at ? String(h.created_at).slice(0, 10) : '');
    const isSyn = Boolean(h.is_synthetic_demo || h.evidence_level === 'SYNTHETIC_DEMO_EVENT');
    const baseLabel =
      h.is_baseline || i === 0
        ? h.is_provisional
          ? 'Original Baseline'
          : 'Original Baseline'
        : isSyn
          ? `Synthetic Demo ${i}`
          : h.is_provisional
            ? `Follow-up ${i}`
            : `Update ${i}`;
    return {
      label: dt ? `${baseLabel} (${dt})` : baseLabel,
      score: h.score,
    };
  });
  if (!points.length) points.push({ label: 'Awaiting baseline', score: 0 });
  return (
    <div className="chartbox">
      <ResponsiveContainer width="100%" height={210}>
        <LineChart data={points} margin={{ top: 10, right: 10, left: -23, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 6" stroke="#e6edf0" />
          <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#6b7b87' }} />
          <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#6b7b87' }} />
          <Tooltip formatter={(v) => [v + ' / 100', 'Screening-concern index (lower = better)']} />
          <Line type="monotone" dataKey="score" stroke="#0b9e93" strokeWidth={3} dot={{ fill: '#0b9e93', r: 6 }} activeDot={{ r: 8 }} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function Evidence({ docId, verification, dependents = [], token, busy, run, setNotice, onReanalyzed }) {
  const [pageFilter, setPageFilter] = useState('ALL');
  const [issueOpen, setIssueOpen] = useState(false);
  const [issueMsg, setIssueMsg] = useState('');
  const [depName, setDepName] = useState('');
  const [depRel, setDepRel] = useState('Parent');

  if (!verification) return null;
  const dti = verification.dti;
  const cs = verification.customer_summary;
  const ov = verification.offline_verification;
  const axes = verification.verification_axes;
  const receipt = verification.local_verification_receipt;
  const cq = verification.content_quality;
  const extracted = verification.extracted_fields || [];
  const unitAmbiguities = verification.unit_ambiguities || [];
  const attempts = verification.verification_attempts || [];
  const qrCodes = verification.qr_decoded?.codes || [];
  const mismatchDetected = Boolean(verification.metadata?.patient_mismatch_detected);
  const pages = [...new Set(extracted.map((f) => f.page))].sort((a, b) => a - b);
  const shown = pageFilter === 'ALL' ? extracted : extracted.filter((f) => String(f.page) === String(pageFilter));
  const localPassed = Boolean(ov?.passed);
  const issuerAuthenticated = Boolean(ov?.issuer_authenticated || verification.status === 'SOURCE_VERIFIED');
  const localBadgeKind = localPassed ? 'good' : tag(ov?.status || axes?.content_usability || verification.status);
  const sourceBadgeKind = issuerAuthenticated ? 'good' : axes?.source_provenance === 'CONTRADICTED' ? 'bad' : 'neutral';

  const downloadReceipt = async () => {
    let payload = receipt;
    if (!payload && docId) {
      const res = await run(() => request(`/api/reports/${docId}/receipt`, {}, token));
      payload = res?.receipt || res;
    }
    if (!payload) return;
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `insuralife-verification-receipt-${(verification.sha256 || 'local').slice(0, 12)}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const addAndAssignDependent = async (e) => {
    e.preventDefault();
    if (!docId || !depName.trim()) return;
    const created = await run(() =>
      request(
        '/api/dependents',
        {
          method: 'POST',
          body: JSON.stringify({ full_name: depName.trim(), relationship: depRel, consent_confirmed: true }),
        },
        token
      )
    );
    if (created?.dependent?.id) {
      const assigned = await run(() =>
        request(
          `/api/reports/${docId}/assign-dependent`,
          { method: 'POST', body: JSON.stringify({ dependent_id: created.dependent.id }) },
          token
        )
      );
      if (assigned) {
        setDepName('');
        setNotice(assigned.notice || 'Report assigned to authorized dependent profile.');
      }
    }
  };

  const reanalyze = async () => {
    if (!docId) return;
    const out = await run(() => request(`/api/reports/${docId}/reanalyze`, { method: 'POST' }, token));
    if (out) {
      if (onReanalyzed) onReanalyzed(out);
      setNotice(out.notice || 'Report re-analyzed with latest extraction & DTI engine.');
    }
  };

  const submitIssue = async (e) => {
    e.preventDefault();
    if (!docId || !issueMsg.trim()) return;
    const out = await run(() =>
      request(
        `/api/reports/${docId}/corrections`,
        {
          method: 'POST',
          body: JSON.stringify({
            field_code: 'REPORT_FEEDBACK',
            page: 1,
            original_value: 'Customer reported issue',
            corrected_value: issueMsg.trim().slice(0, 120),
            reason: issueMsg.trim(),
          }),
        },
        token
      )
    );
    if (out) {
      setIssueMsg('');
      setIssueOpen(false);
      setNotice('Issue note saved while keeping the original report evidence intact.');
    }
  };

  return (
    <div className="evidence">
      <div className="evidence-title">
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <Badge kind={localBadgeKind}>
            {ov?.badge_label || cs?.headline || verification.status.replaceAll('_', ' ')}
          </Badge>
          <Badge kind={sourceBadgeKind}>
            {ov?.source_badge_label || (issuerAuthenticated ? 'Issuer Verified' : 'Issuer Not Independently Verified')}
          </Badge>
          {axes?.medical_analysis && (
            <Badge kind={tag(axes.medical_analysis)}>
              Medical Insights: {axes.medical_analysis.replaceAll('_', ' ')}
            </Badge>
          )}
        </div>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
          <strong>DTI: {dti?.dti_score ?? verification.score}/100</strong>
          <strong>Readability: {verification.report_readability?.score ?? verification.extraction_confidence ?? 0}%</strong>
          {receipt && (
            <button type="button" className="textbtn" onClick={downloadReceipt} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
              <Download size={14} /> Receipt JSON
            </button>
          )}
          {docId && (
            <button type="button" className="textbtn" disabled={busy} onClick={reanalyze} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
              <RefreshCw size={14} /> Reanalyze
            </button>
          )}
        </div>
      </div>

      {/* Explicit scoped subtext: green offline verification vs amber/red actionable error */}
      {ov && (
        <div
          className={localPassed ? 'notice ok' : 'notice error-box'}
          style={{ marginTop: 10, flexDirection: 'column', alignItems: 'flex-start', gap: 4 }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            {localPassed ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}
            <b>{ov.badge_label}</b>
            <span className="small">({ov.checks_passed_count ?? 0}/{ov.checks_total_count ?? 0} local checks passed)</span>
          </div>
          <div className="small">{ov.badge_subtext}</div>
          {!localPassed && ov.next_step && (
            <div className="small" style={{ opacity: 0.92 }}>
              <b>Next step:</b> {ov.next_step}
            </div>
          )}
        </div>
      )}

      {mismatchDetected && (
        <div className="notice error-box" style={{ marginTop: 10, flexDirection: 'column', alignItems: 'stretch', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <AlertTriangle size={16} />
            <span>
              <b>Belongs to another person:</b> Patient name on this report does not match your account profile. Your own health
              baseline was NOT changed. Add an authorized family dependent profile below to keep records separate:
            </span>
          </div>
          {docId && (
            <form onSubmit={addAndAssignDependent} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
              <input
                placeholder="Authorized dependent full name"
                value={depName}
                onChange={(e) => setDepName(e.target.value)}
                required
                style={{ flex: 1, minWidth: 180, margin: 0 }}
              />
              <select value={depRel} onChange={(e) => setDepRel(e.target.value)} style={{ width: 130, margin: 0 }}>
                <option value="Parent">Parent</option>
                <option value="Spouse">Spouse</option>
                <option value="Child">Child</option>
                <option value="Sibling">Sibling</option>
              </select>
              <Button type="submit" secondary disabled={busy}>
                Link as Dependent
              </Button>
            </form>
          )}
        </div>
      )}

      {unitAmbiguities.length > 0 && (
        <div className="hint" style={{ marginTop: 10 }}>
          <HelpCircle size={16} />
          <div>
            <b>Unit scale notice ({unitAmbiguities.length} row{unitAmbiguities.length > 1 ? 's' : ''}): </b>
            Flagged <code>UNIT_AMBIGUOUS</code> where value and reference range scales differed without an explicit compatible unit (never flagged abnormal or forged).
          </div>
        </div>
      )}

      {cs && (
        <p className="small" style={{ margin: '10px 0 6px' }}>
          {ov?.user_safe_summary || cs.friendly_message}
        </p>
      )}

      {/* Six transparent V8.4 trust, readability & provenance dimensions */}
      <div className="dti-strip">
        <div>
          <span>Local Verification</span>
          <b>{ov?.badge_label || 'Checked'}</b>
        </div>
        <div>
          <span>Source Provenance</span>
          <b>{ov?.source_badge_label || verification.issuer_authenticity?.label || 'Not verified'}</b>
        </div>
        <div>
          <span>Readability &amp; Pages</span>
          <b>
            {cq ? `${cq.pages_readable}/${cq.pages_total} page(s)` : 'Checked'} · {verification.structured_extraction_accuracy?.extracted_count ?? extracted.length} obs ({dti?.readability_score ?? 0}%)
          </b>
        </div>
        <div>
          <span>Issuer on Document</span>
          <b>
            {verification.issuer?.display_label ||
              (cs?.lab_name || verification.metadata?.detected_issuer_name || 'Not identified')}
          </b>
        </div>
        <div>
          <span>Patient Binding</span>
          <b>{(axes?.patient_binding || dti?.dimensions?.patient_matching?.status || 'Checked').replaceAll('_', ' ')}</b>
        </div>
        <div>
          <span>Medical Insights / Date</span>
          <b>{(axes?.medical_analysis || 'PRELIMINARY').replaceAll('_', ' ')} · {cs?.report_date || '—'}</b>
        </div>
      </div>

      {/* Persisted Local Verification Receipt (Section A7) */}
      {receipt && (
        <div className="hint" style={{ marginTop: 12, flexDirection: 'column', alignItems: 'stretch', gap: 6 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <ShieldCheck size={15} />
              <b>Local Verification Receipt</b>
              <code style={{ fontSize: 11 }}>{receipt.sha256_short}</code>
            </span>
            <span className="small muted">
              {receipt.file_type?.toUpperCase()} · {stamp(receipt.processed_at)} · {receipt.parser_version}
            </span>
          </div>
          <div className="small muted">
            <b>Structure &amp; Signature:</b> {receipt.structure_and_signature_summary}
          </div>
          {receipt.qr_summary && (
            <div className="small muted">
              <b>QR / Barcode:</b> {receipt.qr_summary}
            </div>
          )}
          <div className="small muted" style={{ fontSize: 11 }}>
            {receipt.sha256_scope_note}
          </div>
          {receipt.checks?.length > 0 && (
            <details style={{ marginTop: 4 }}>
              <summary>Local Verification Checks ({receipt.checks.length} evaluated)</summary>
              <div className="table-wrap" style={{ marginTop: 8 }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Check</th>
                      <th>Status</th>
                      <th>Latency</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {receipt.checks.map((c, idx) => (
                      <tr key={idx}>
                        <td><code>{c.method}</code></td>
                        <td><Badge kind={tag(c.status)}>{c.status}</Badge></td>
                        <td className="small">{c.duration_ms} ms</td>
                        <td className="small muted">{c.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </div>
      )}

      {cs?.important_findings?.length > 0 && (
        <div className="hint" style={{ marginTop: 12 }}>
          <Activity size={16} />
          <div>
            <b>Key health observations (medical note only — never fraud): </b>
            {cs.important_findings.join(' · ')}
          </div>
        </div>
      )}

      <div className="signal-list">
        {(verification.signals || []).map((s, i) => (
          <div key={i} className="signal">
            <span className="small-dot" /> {s}
          </div>
        ))}
      </div>

      {attempts.length > 0 && (
        <details style={{ marginTop: 12 }}>
          <summary>
            Issuer Verification Execution Log ({attempts.length} method{attempts.length === 1 ? '' : 's'} checked ·{' '}
            {verification.provenance_status || verification.status})
          </summary>
          {qrCodes.length > 0 && (
            <div className="hint" style={{ marginTop: 8 }}>
              <ScanText size={15} />
              <span>
                <b>QR/Barcode decoded locally ({qrCodes.length}):</b>{' '}
                {qrCodes.map((c) => `${c.format} (${c.host || c.payload.slice(0, 48)})`).join(' · ')}
              </span>
            </div>
          )}
          <div className="table-wrap" style={{ marginTop: 8 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Verification Method</th>
                  <th>Adapter</th>
                  <th>Outcome</th>
                  <th>Latency</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {attempts.map((a, idx) => (
                  <tr key={idx}>
                    <td><code>{a.method}</code></td>
                    <td className="small">{a.adapter}</td>
                    <td><Badge kind={tag(a.outcome)}>{a.outcome}</Badge></td>
                    <td className="small">{a.duration_ms} ms</td>
                    <td className="small muted">{a.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}

      <details>
        <summary>
          Extracted medical/report fields ({extracted.length || Object.keys(verification.fields || {}).length}) &amp; DTI breakdown
        </summary>
        {dti?.factors && (
          <div className="dti-strip" style={{ marginTop: 10 }}>
            {Object.entries(dti.factors).map(([k, v]) => (
              <div key={k}>
                <span>{k.replaceAll('_', ' ')}</span>
                <b>
                  {v.score}/{v.max}
                </b>
              </div>
            ))}
          </div>
        )}
        {extracted.length > 0 ? (
          <div style={{ marginTop: 12 }}>
            {pages.length > 1 && (
              <div className="radio-row">
                <button className={'radio ' + (pageFilter === 'ALL' ? 'selected' : '')} onClick={() => setPageFilter('ALL')}>
                  All Pages
                </button>
                {pages.map((p) => (
                  <button
                    key={p}
                    className={'radio ' + (String(pageFilter) === String(p) ? 'selected' : '')}
                    onClick={() => setPageFilter(String(p))}
                  >
                    P{p}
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
                    <th>Observed Value</th>
                    <th>Unit</th>
                    <th>Reference Interval</th>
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
          </div>
        ) : (
          <div className="fieldgrid">
            {Object.entries(verification.fields || {})
              .filter(([k]) => k !== 'SIGNATURE')
              .map(([k, v]) => (
                <div key={k}>
                  <span>{k.replaceAll('_', ' ')}</span>
                  <b>{v}</b>
                </div>
              ))}
          </div>
        )}
      </details>

      {docId && (
        <div style={{ marginTop: 12 }}>
          <button className="textbtn" onClick={() => setIssueOpen((v) => !v)}>
            Something looks incorrect? Report an issue.
          </button>
          {issueOpen && (
            <form onSubmit={submitIssue} style={{ marginTop: 8 }}>
              <input
                placeholder="Describe what looks incorrect (e.g., wrong date or value)..."
                value={issueMsg}
                onChange={(e) => setIssueMsg(e.target.value)}
                required
                minLength={3}
              />
              <div className="btn-row">
                <Button type="submit" disabled={busy}>
                  Submit Note
                </Button>
                <Button secondary onClick={() => setIssueOpen(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}

/* Original InsuraLife Login — Customer Only (Insurer Portal Removed) */
function Login({ onLogin }) {
  const [mode, setMode] = useState('login');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [age, setAge] = useState('28');
  const [consentPhi, setConsentPhi] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    const trimmedUsername = name.trim();
    const trimmedDisplay = (displayName || trimmedUsername).trim();
    const trimmedEmail = email.trim();

    if (mode === 'register') {
      if (trimmedUsername.length < 3 || trimmedUsername.length > 40) {
        setError('Username must be between 3 and 40 characters.');
        return;
      }
      if (!/^[A-Za-z0-9_.-]+$/.test(trimmedUsername)) {
        setError('Username can only contain letters, numbers, underscores, dots and hyphens.');
        return;
      }
      if (trimmedDisplay.length < 2) {
        setError('Full name must be at least 2 characters long.');
        return;
      }
      if (trimmedEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
        setError('Please enter a valid email address (for example, name@example.com).');
        return;
      }
      if (password.length < 8) {
        setError('Password must be at least 8 characters long.');
        return;
      }
      const parsedAge = Number(age);
      if (!Number.isInteger(parsedAge) || parsedAge < 18 || parsedAge > 100) {
        setError('Age must be a number between 18 and 100.');
        return;
      }
      if (!consentPhi) {
        setError('Please tick the explicit consent checkbox to allow processing of sensitive health information.');
        return;
      }
    } else if (!trimmedUsername) {
      setError('Please enter your username.');
      return;
    }

    setPending(true);
    try {
      const data =
        mode === 'login'
          ? await request('/api/login', { method: 'POST', body: JSON.stringify({ username: trimmedUsername, password }) })
          : await request('/api/auth/register', {
              method: 'POST',
              body: JSON.stringify({
                username: trimmedUsername,
                password,
                display_name: trimmedDisplay,
                email: trimmedEmail,
                age: Number(age) || 28,
                consent_phi: consentPhi,
              }),
            });
      if (data?.user?.role === 'insurer') {
        throw new Error('This customer portal is for policyholders. Insurer integrations operate via partner APIs.');
      }
      onLogin(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setPending(false);
    }
  };

  return (
    <div className="login-shell">
      <div className="login-left">
        <div className="logo large">
          <span className="logo-icon">
            <HeartPulse size={26} />
          </span>
          <span>
            InsuraLife<span className="logo-sub">AI-Powered Dynamic Health Insurance</span>
          </span>
        </div>
        <div className="hero-visual">
          <div className="hero-circle one" />
          <div className="hero-circle two" />
          <div className="hero-heart">
            <HeartPulse size={75} strokeWidth={1.3} />
          </div>
          <div className="floatbubble top">
            <ShieldCheck size={18} /> Open-world lab intelligence &amp; DTI
          </div>
          <div className="floatbubble bottom">
            <Activity size={18} /> Agentic dynamic risk &amp; coverage
          </div>
        </div>
        <h1>
          Health changes.
          <br />
          <em>Coverage intelligence</em> should too.
        </h1>
        <p>
          Lab-agnostic medical document understanding, permanent health baseline, Data Trust Index (DTI), dynamic coverage
          recommendations, InsuraFinance, and InsuraBot — orchestrated by our central Agentic AI engine.
        </p>
        <div className="login-tags">
          <span>Verified Health Baseline</span>
          <span>Agentic AI Engine</span>
          <span>InsuraFinance</span>
          <span>InsuraBot RAG</span>
        </div>
      </div>
      <div className="login-panel">
        <div className="login-card">
          <div className="kicker">INSURALIFE CUSTOMER PLATFORM</div>
          <h2>{mode === 'login' ? 'Sign in to InsuraLife' : 'Create Customer Account'}</h2>
          <p>
            {mode === 'login'
              ? 'Access your health baseline, DTI reports, dynamic policy recommendations, and InsuraBot.'
              : 'Register a private customer account. Policies become active only after authorized insurer confirmation.'}
          </p>
          <div className="roles" style={{ marginBottom: 10 }}>
            <button type="button" className={mode === 'login' ? 'role selected' : 'role'} onClick={() => { setMode('login'); setError(''); }}>
              <HeartPulse size={17} /> Sign In
            </button>
            <button type="button" className={mode === 'register' ? 'role selected' : 'role'} onClick={() => { setMode('register'); setError(''); }}>
              <UserPlus size={17} /> Register
            </button>
          </div>
          <form onSubmit={submit}>
            <label>Username</label>
            <input value={name} onChange={(e) => setName(e.target.value)} required placeholder="Enter username" />
            {mode === 'register' && (
              <>
                <label>Full Name</label>
                <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} required placeholder="Ananya Sharma" />
                <div className="inline-form" style={{ marginBottom: 0 }}>
                  <div>
                    <label>Email</label>
                    <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="ananya@example.com" />
                  </div>
                  <div>
                    <label>Age</label>
                    <input type="number" min="18" max="100" value={age} onChange={(e) => setAge(e.target.value)} />
                  </div>
                </div>
              </>
            )}
            <label>Password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={mode === 'register' ? 8 : 1}
              placeholder={mode === 'register' ? 'At least 8 characters' : 'Enter password'}
            />
            {mode === 'register' && (
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: 8, marginTop: 10, fontSize: 12.5, lineHeight: 1.4, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={consentPhi}
                  onChange={(e) => setConsentPhi(e.target.checked)}
                  style={{ width: 'auto', marginTop: 2 }}
                />
                <span>
                  I explicitly consent to InsuraLife processing my uploaded medical reports and policy documents for preliminary health screening, coverage comparisons, and claim pre-checks (can be revoked anytime).
                </span>
              </label>
            )}
            {error && <p className="error">{error}</p>}
            <Button type="submit" disabled={pending} icon={ArrowRight} className="full">
              {pending ? 'Working…' : mode === 'login' ? 'Enter dashboard' : 'Create account'}
            </Button>
          </form>
          <div className="demo-note">
            <LockKeyhole size={17} />
            <span>
              InsuraLife automates analysis and application preparation. Binding policy issuance, underwriting, and claim
              settlement require authorized insurer integration.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

function UploadSection({ token, dash, busy, run, setLast, last, setView, setNotice, setError }) {
  const [purpose, setPurpose] = useState('baseline');
  const [file, setFile] = useState(null);
  const [selectedDoc, setSelectedDoc] = useState(null);
  const [syntheticOffer, setSyntheticOffer] = useState(null);
  const [synFile, setSynFile] = useState(null);
  const fileRef = useRef(null);

  const upload = async (picked = file, forPurpose = purpose) => {
    if (!picked) throw new Error('Choose a report file');
    const form = new FormData();
    form.set('purpose', forPurpose);
    form.set('file', picked);
    try {
      return await request('/api/reports/upload', { method: 'POST', body: form }, token);
    } catch (e) {
      if (e?.payload?.synthetic_demo_available) {
        setSyntheticOffer({
          file: picked,
          reason: e.message,
          marker: e.payload.synthetic_marker,
          guidance: e.payload.guidance,
        });
      }
      throw e;
    }
  };

  const submit = async () => {
    setSyntheticOffer(null);
    const out = await run(() => upload());
    if (out) {
      setLast(out);
      setSelectedDoc({ id: out.document_id, name: file?.name || 'Uploaded report', verification: out.verification });
      const ov = out.verification?.offline_verification;
      if (out.duplicate_report_detected) {
        setNotice('Duplicate medical report detected — original baseline and current health assessment remain unchanged.');
      } else if (ov?.passed) {
        setNotice(`${ov.badge_label} — ${ov.badge_subtext}`);
      } else if (ov?.badge_label) {
        setError(`${ov.badge_label}: ${ov.user_safe_summary}`);
      } else {
        setNotice(out.verification?.customer_summary?.headline || 'Report processed: ' + out.verification.status.replaceAll('_', ' '));
      }
      setFile(null);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const runSyntheticDemo = async (targetFile) => {
    if (!targetFile) return;
    const fd = new FormData();
    fd.set('file', targetFile);
    const out = await run(() => request('/api/demo/synthetic-health-event', { method: 'POST', body: fd }, token));
    if (out) {
      setSyntheticOffer(null);
      setSynFile(null);
      setFile(null);
      if (fileRef.current) fileRef.current.value = '';
      setNotice(
        out.duplicate_report_detected
          ? 'Synthetic Demo report matches an earlier assessment — no duplicate point created.'
          : `Synthetic Demo Assessment updated (${out.provisional_snapshot?.score}/100, Not Lab-Verified). Open Dynamic Decisions to inspect medical changes & refreshed recommendations.`
      );
    }
  };

  const readiness = dash?.baseline_readiness;
  const activeInspect = selectedDoc || (last ? { id: last.document_id, name: 'Latest upload', verification: last.verification } : dash?.documents?.[0] || null);

  return (
    <>
      <IconHead
        icon={ScanText}
        label="Baseline verification & medical document intelligence"
        note="Upload PDF, DOCX, JPG, PNG or TIFF reports from any Indian or international laboratory. Our Medical & Trust Intelligence Agents run genuine local OCR, structural forensics, QR/signature checks, and unit-aware extraction."
      />
      <div className="two-cols upload-grid">
        <div className="panel">
          <h3>Upload medical evidence</h3>
          <p className="muted small">
            No manual diagnostic category selection required — one comprehensive lab report (such as CBC + Biochemistry + Urine)
            automatically covers multiple baseline categories.
          </p>
          <label>Report purpose</label>
          <div className="radio-row">
            {[
              ['baseline', 'Baseline report'],
              ['event', 'New health event'],
              ['claim', 'Claim evidence'],
            ].map(([id, label]) => (
              <button key={id} className={'radio ' + (purpose === id ? 'selected' : '')} onClick={() => setPurpose(id)}>
                {label}
              </button>
            ))}
          </div>
          <label className="dropzone">
            <UploadCloud size={34} />
            <strong>{file ? file.name : 'Choose a PDF, DOCX, JPG, PNG or TIFF'}</strong>
            <span>Max 10 MB · Works with ANY Indian or international lab, scanned PDFs, Word reports &amp; sonography narratives</span>
            <input ref={fileRef} type="file" accept=".pdf,.docx,.jpg,.jpeg,.png,.tif,.tiff" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </label>
          <Button className="full" icon={FileUp} disabled={!file || busy} onClick={submit}>
            {busy ? 'AI Agents Analyzing…' : 'Analyze & verify report'}
          </Button>
          {syntheticOffer && (
            <div className="notice" style={{ marginTop: 12, flexDirection: 'column', alignItems: 'flex-start', gap: 6, background: '#fffbeb', borderColor: '#f59e0b' }}>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                <Badge kind="warn">REAL VERIFICATION BLOCKED — SYNTHETIC TEST DATA DETECTED</Badge>
              </div>
              <div className="small">
                <b>Why real verification rejected this PDF:</b> {syntheticOffer.reason}
              </div>
              <div className="small muted">
                Document verification rules were NOT bypassed. Because this file is explicitly marked as fictional test data (<code>{syntheticOffer.marker}</code>), you can evaluate its observations in the isolated <b>Synthetic Demo Assessment</b> pathway (never treated as lab-verified medical evidence).
              </div>
              <Button secondary disabled={busy} onClick={() => runSyntheticDemo(syntheticOffer.file)}>
                Run Isolated Synthetic Demo Assessment (Not Lab-Verified)
              </Button>
            </div>
          )}
          {dash?.demo_mode !== false && dash?.eligibility?.provisional_baseline_unlocked && (
            <details style={{ marginTop: 12, background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 8, padding: '8px 10px' }}>
              <summary style={{ cursor: 'pointer', fontSize: 13, fontWeight: 600 }}>
                Synthetic Demo Health Event (Isolated Fictional Test Pathway — Not Lab-Verified)
              </summary>
              <p className="small muted" style={{ margin: '6px 0 8px' }}>
                For college/industry demos only. Accepts explicitly marked fictional follow-up test PDFs without modifying document verification rules, never claims offline verification passed, and clearly labels results as <b>Synthetic Demo Assessment</b>.
              </p>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                <input type="file" accept=".pdf" onChange={(e) => setSynFile(e.target.files?.[0] || null)} style={{ flex: 1, minWidth: 180, margin: 0 }} />
                <Button secondary disabled={!synFile || busy} onClick={() => runSyntheticDemo(synFile)}>
                  {busy ? 'Evaluating…' : 'Run Synthetic Demo Assessment'}
                </Button>
              </div>
            </details>
          )}
          <div className="hint">
            <ShieldAlert size={16} />
            All available local checks (structure, OCR, QR, signature &amp; units) run offline for every lab. Clean local reports show
            “Offline Verification Passed” while keeping independent issuer authentication separate; blank, black, or invalid files are rejected clearly.
          </div>
        </div>

        <div className="panel">
          <div className="panelhead">
            <h3>Baseline Readiness &amp; DTI Status</h3>
            <Badge
              kind={
                dash?.eligibility?.issuer_authenticated || dash?.eligibility?.provisional_baseline_unlocked
                  ? 'good'
                  : readiness?.content_extracted
                  ? 'warn'
                  : 'neutral'
              }
            >
              {dash?.eligibility?.baseline_status_headline ||
                readiness?.headline ||
                (readiness?.status || 'NOT_ASSESSED').replaceAll('_', ' ')}
            </Badge>
          </div>
          <div className="details">
            <div>
              <span>Offline checks</span>
              <strong style={{ color: dash?.eligibility?.offline_checks_passed ? '#0e746e' : undefined }}>
                {dash?.eligibility?.offline_checks_passed ? 'Passed' : 'Pending valid report'}
              </strong>
            </div>
            <div>
              <span>Medical categories</span>
              <strong>
                {readiness?.categories_satisfied_count || 0} / {readiness?.categories_total || 4}
                {readiness?.covered_categories?.length
                  ? ` (${readiness.covered_categories.map((c) => c.replaceAll('_', ' ')).join(', ')})`
                  : ''}
              </strong>
            </div>
            <div>
              <span>Missing optional category</span>
              <strong>
                {readiness?.missing_categories?.length
                  ? `${readiness.missing_categories.map((c) => c.replaceAll('_', ' ')).join(', ')} (optional — does not block provisional analysis)`
                  : 'None — all configured categories covered'}
              </strong>
            </div>
            <div>
              <span>Issuer authentication</span>
              <strong>
                {dash?.eligibility?.issuer_authenticated
                  ? 'Verified by issuer'
                  : 'Not independently verified'}
              </strong>
            </div>
            <div>
              <span>Baseline access</span>
              <strong style={{ color: dash?.eligibility?.provisional_baseline_unlocked ? '#0e746e' : undefined }}>
                {dash?.eligibility?.baseline_access_label ||
                  (readiness?.provisional_baseline_unlocked
                    ? 'Unlocked for provisional analysis'
                    : 'Locked — upload a readable report')}
              </strong>
            </div>
          </div>
          <div className="hint" style={{ marginTop: 10 }}>
            <HelpCircle size={16} />
            {dash?.eligibility?.baseline_status_message ||
              readiness?.note ||
              'Upload a readable laboratory report to unlock provisional baseline insights.'}
          </div>
          {dash?.eligibility?.provisional_baseline_unlocked && (
            <>
              {dash?.provisional_risk && (
                <div className="evidence" style={{ marginTop: 10 }}>
                  <div className="small" style={{ lineHeight: 1.5 }}>
                    <b>Preliminary Screening-Concern Index: {dash.provisional_risk.score}/100 ({dash.provisional_risk.band} Concern)</b>
                    <br />
                    <span className="muted">
                      <b>Lower score = fewer detected concern signals</b> (0 = minimal concern, 100 = high concern; a low number like 18/100 is good and does <b>not</b> mean low accuracy).
                      Computed from {dash.provisional_risk.observations_reviewed} extracted lab observations. Uploading a new report updates your <i>current</i> score while keeping your original baseline unchanged.
                      Not a clinical diagnosis, not your DTI score, and not an official underwriting decision.
                    </span>
                  </div>
                </div>
              )}
              <div className="btn-row" style={{ marginTop: 10 }}>
                <Button secondary onClick={() => setView('decisions')}>
                  View Risk &amp; Dynamic Decisions
                </Button>
                <Button secondary onClick={() => setView('finance')}>
                  Open InsuraFinance
                </Button>
              </div>
            </>
          )}
        </div>
      </div>

      {activeInspect && (
        <div className="panel">
          <div className="panelhead" style={{ flexWrap: 'wrap', gap: 8 }}>
            <h3 style={{ wordBreak: 'break-word', flex: '1 1 260px' }}>Verification &amp; DTI Result — {activeInspect.name}</h3>
            <span className="small muted">SHA-256: {activeInspect.verification.sha256?.slice(0, 18)}…</span>
          </div>
          <Evidence
            docId={activeInspect.id}
            verification={activeInspect.verification}
            dependents={dash?.dependents || []}
            token={token}
            busy={busy}
            run={run}
            setNotice={setNotice}
            onReanalyzed={(out) => setSelectedDoc({ id: out.document_id, name: activeInspect.name, verification: out.verification })}
          />
          {last?.risk && (
            <div className="result-callout">
              <Activity size={19} />
              <span>
                Risk snapshot updated: <b>{last.risk.score}/100</b>. {last.decision?.reason}
              </span>
              <Button secondary onClick={() => setView('decisions')}>
                See dynamic decision
              </Button>
            </div>
          )}
        </div>
      )}

      <div className="panel">
        <div className="panelhead" style={{ flexWrap: 'wrap', gap: 8 }}>
          <h3>All uploaded medical reports</h3>
          <span className="muted small">Click any report to view its extracted results &amp; verification receipt</span>
        </div>
        {!dash?.documents?.length ? (
          <Empty text="No uploads yet. Upload a baseline diagnostic report above." />
        ) : (
          <div className="doclist">
            {dash.documents.map((d) => {
              const docOv = d.verification?.offline_verification;
              const docBadgeKind = docOv?.passed
                ? 'good'
                : tag(docOv?.status || d.verification?.verification_axes?.content_usability || d.verification.status);
              const docBadgeText = docOv?.badge_label || d.verification?.issuer_authenticity?.label || d.verification.status.replaceAll('_', ' ');
              return (
              <div className="docrow" key={d.id}>
                <div className="docicon">
                  <FileCheck2 size={19} />
                </div>
                <div style={{ cursor: 'pointer', minWidth: 0 }} onClick={() => setSelectedDoc(d)}>
                  <b style={{ wordBreak: 'break-word' }}>{d.name}</b>
                  <span>
                    {d.purpose} · DTI {d.verification?.dti?.dti_score ?? d.verification?.score}/100 ·{' '}
                    {d.verification?.extracted_fields?.length || 0} fields · {stamp(d.uploaded_at)}
                  </span>
                </div>
                <Badge kind={docBadgeKind}>{docBadgeText}</Badge>
                <button className="textbtn" onClick={() => setSelectedDoc(d)}>
                  Inspect
                </button>
                <button
                  className="textbtn"
                  onClick={async () => {
                    const r = await fetch('/api/reports/' + d.id + '/download', { headers: { Authorization: 'Bearer ' + token } });
                    if (!r.ok) return;
                    const url = URL.createObjectURL(await r.blob());
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = d.name;
                    a.click();
                    setTimeout(() => URL.revokeObjectURL(url), 3000);
                  }}
                >
                  View
                </button>
              </div>
              );
            })}
          </div>
        )}
      </div>
    </>
  );
}

function DynamicDecisions({ token, dash, busy, run, setNotice }) {
  const [compare, setCompare] = useState(null);
  const [decisionReason, setDecisionReason] = useState('');
  const [offerConsent, setOfferConsent] = useState(false);
  const [indiaCatalog, setIndiaCatalog] = useState(null);
  const [shortlistedIds, setShortlistedIds] = useState(() => new Set((dash?.saved_plans || []).map((p) => p.product_id)));

  useEffect(() => {
    request('/api/policy/compare', {}, token).then(setCompare).catch(() => {});
    const targetSi =
      dash?.latest_decision?.suggested_coverage ||
      dash?.provisional_decision?.suggested_coverage ||
      dash?.policy?.sum_insured ||
      1000000;
    request(`/api/india/products?target_sum_insured=${encodeURIComponent(targetSi)}`, {}, token)
      .then((res) => {
        setIndiaCatalog(res);
        if (res?.saved_plans) {
          setShortlistedIds(new Set(res.saved_plans.map((p) => p.product_id)));
        }
      })
      .catch(() => {});
  }, [
    token,
    dash?.policy?.id,
    dash?.policy?.version,
    dash?.coverage_status,
    dash?.provisional_baseline?.id,
    dash?.provisional_current?.id,
    dash?.provisional_current?.score,
    dash?.current_risk?.id,
    dash?.latest_decision?.suggested_coverage,
    dash?.provisional_decision?.suggested_coverage,
  ]);

  const shortlistIndiaProduct = async (prod) => {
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
            note: 'Shortlisted from Dynamic Decisions',
          }),
        },
        token
      )
    );
    if (out?.ok) {
      setShortlistedIds((prev) => new Set([...prev, prod.product_id]));
      setNotice(`Shortlisted ${prod.insurer} — ${prod.product_name} (${prod.uin}).`);
    }
  };

  const originalBaseline = dash?.original_baseline || dash?.risk_history?.[0] || dash?.provisional_baseline;
  const latest = dash?.current_risk || dash?.risk_history?.at(-1) || dash?.provisional_current;
  const activeHistory = dash?.risk_history?.length ? dash.risk_history : dash?.provisional_history || [];
  const isProvisionalOnly = !(dash?.risk_history?.length > 0) && Boolean(dash?.provisional_baseline);
  const decision = dash?.latest_decision || dash?.provisional_decision;
  const provComparison = dash?.provisional_comparison;
  const activeOffers = dash?.active_offers || [];
  const applications = dash?.applications || [];
  const policyVersions = dash?.policy_versions || [];
  const plans = (compare?.options || []).filter((o) => [1000000, 1500000, 2000000].includes(o.sum_insured)).slice(0, 3);

  const selectPlan = async (plan) => {
    const out = await run(() =>
      request(
        '/api/agent/apply',
        {
          method: 'POST',
          headers: { 'Idempotency-Key': makeIdemKey('agent-plan') },
          body: JSON.stringify({
            product_code: plan.product_code,
            customer_note: `Selected ${plan.name} (${compact(plan.sum_insured)}) for automated eligibility & proposal.`,
          }),
        },
        token
      )
    );
    if (out) {
      setNotice(out.notice || `InsuraLife AI prepared your ${plan.name} proposal.`);
    }
  };

  const decideOffer = async (offer, choice) => {
    const out = await run(() =>
      request(
        `/api/offers/${offer.id}/decide`,
        {
          method: 'POST',
          headers: { 'Idempotency-Key': makeIdemKey(`offer-${choice}`) },
          body: JSON.stringify({
            choice,
            reason: decisionReason || (choice === 'ACCEPTED' ? 'Customer accepted proposal' : 'Customer declined proposal'),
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
          ? 'Offer accepted and saved. Final binding issuance follows authorized insurer confirmation.'
          : 'Offer declined. Your existing active policy remains completely unchanged.'
      );
    }
  };

  const confirmSandboxIssuance = async (app) => {
    const out = await run(() =>
      request(
        `/api/sandbox/applications/${app.id}/confirm-issuance`,
        {
          method: 'POST',
          body: JSON.stringify({ expected_version: app.version }),
        },
        token
      )
    );
    if (out) {
      setNotice(out.notice || 'Sandbox partner issuance confirmed.');
    }
  };

  return (
    <>
      <IconHead
        icon={Activity}
        label="Dynamic risk analysis & policy recommendations"
        note="Original verified baseline vs. current risk, explainable coverage adequacy review, automated plan eligibility, and accept/decline decisions."
      />
      <div className="panel">
        <div className="panelhead">
          <h3>Insurance Lifecycle Journey</h3>
          <Badge kind={dash?.policy ? 'good' : 'warn'}>{dash?.lifecycle_stage?.label || 'In progress'}</Badge>
        </div>
        <div className="dti-strip">
          {[
            ['1. Profile & Baseline', Boolean(dash?.documents?.length || dash?.profile?.onboarding_completed)],
            ['2. Choose a Plan', Boolean(applications.length || dash?.policy)],
            ['3. Application Submitted', Boolean(applications.length || dash?.policy)],
            ['4. Offer Ready', Boolean(activeOffers.length || applications.some((a) => ['OFFERED', 'ACTIVATION_PENDING', 'ACTIVE'].includes(a.state)) || dash?.policy)],
            ['5. Accept / Decline', Boolean(applications.some((a) => ['ACTIVATION_PENDING', 'ACTIVE', 'CUSTOMER_DECLINED'].includes(a.state)) || dash?.policy)],
            ['6. Activated', Boolean(dash?.policy)],
          ].map(([stepLabel, done]) => (
            <div key={stepLabel}>
              <span>{stepLabel}</span>
              <b style={{ color: done ? '#0e746e' : '#64748b' }}>{done ? 'Completed' : 'Pending'}</b>
            </div>
          ))}
        </div>
      </div>

      {dash?.latest_ineligible_event && (
        <div className="notice error-box">
          <AlertTriangle size={16} />
          <div>
            <b>Latest follow-up upload did not update your current score ({dash.latest_ineligible_event.document_name}):</b>{' '}
            {(dash.latest_ineligible_event.blocking_reasons || []).join(' ') || `Status: ${dash.latest_ineligible_event.status}`}.
          </div>
        </div>
      )}

      {isProvisionalOnly && dash?.provisional_risk && (
        <div className="panel" style={{ borderLeft: `4px solid ${dash.provisional_risk.is_synthetic_demo ? '#d97706' : '#0e746e'}` }}>
          <div className="panelhead" style={{ flexWrap: 'wrap', gap: 8 }}>
            <h3>
              {dash.provisional_risk.is_synthetic_demo
                ? `Synthetic Demo Assessment — ${dash.provisional_risk.document_name}`
                : `Provisional Health Baseline & Current Assessment — ${dash.provisional_risk.document_name}`}
            </h3>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {dash.provisional_risk.is_synthetic_demo ? (
                <Badge kind="warn">SYNTHETIC DEMO ASSESSMENT · NOT LAB-VERIFIED</Badge>
              ) : (
                <Badge kind="good">PROVISIONAL BASELINE UNLOCKED — OFFLINE CHECKS PASSED</Badge>
              )}
            </div>
          </div>
          <p className="small" style={{ marginBottom: 6 }}>
            <b>Preliminary Screening-Concern Index: {dash.provisional_risk.score}/100 ({dash.provisional_risk.band} Concern)</b> across{' '}
            {dash.provisional_risk.observations_reviewed} extracted observations ({dash.provisional_risk.report_date || 'date on file'} · Source:{' '}
            {dash.provisional_risk.issuer_detected} · <b>not independently verified</b>).
          </p>
          <p className="small muted" style={{ marginBottom: 8 }}>
            <b>How to read this score:</b> 0–100 screening-concern scale where a <b>lower number means fewer detected concern signals</b> (better — never a sign of low accuracy) and a higher number indicates more abnormal findings. Uploading a follow-up report recalculates your <i>current</i> score while preserving your original baseline forever. Not a clinical diagnosis, not your DTI score, and not an official insurer underwriting decision.
          </p>
          {dash?.eligibility?.missing_optional_categories?.length > 0 && (
            <p className="small muted" style={{ marginBottom: 8 }}>
              Optional categories not present in baseline verification:{' '}
              <b>{dash.eligibility.missing_optional_categories.map((c) => c.replaceAll('_', ' ')).join(', ')}</b>{' '}
              (never invented; does not block provisional analysis).
            </p>
          )}
          <div className="factorlist">
            {(dash.provisional_risk.factors || []).map((f, i) => (
              <div key={i}>
                <span className="small-dot" />
                {f}
              </div>
            ))}
          </div>
          {decision?.coverage_gap_explanation && (
            <div className="evidence" style={{ marginTop: 10 }}>
              <div className="small" style={{ lineHeight: 1.5 }}>
                <b>{decision.recommendation_changed ? 'Coverage Recommendations Refreshed:' : 'Coverage Adequacy Check:'}</b>{' '}
                {decision.coverage_gap_explanation}
              </div>
            </div>
          )}
          <p className="small muted" style={{ marginTop: 8 }}>
            {dash.provisional_risk.limitations || dash.provisional_risk.disclaimer}
          </p>
        </div>
      )}

      {provComparison && (
        <div className="panel" style={{ borderLeft: '4px solid #d97706' }}>
          <div className="panelhead" style={{ flexWrap: 'wrap', gap: 8 }}>
            <h3>
              Original Baseline ({provComparison.baseline_report_date || 'Baseline'}) vs. Current Follow-Up ({provComparison.current_report_date || 'Follow-Up'})
            </h3>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {provComparison.is_synthetic_demo && <Badge kind="warn">SYNTHETIC DEMO ASSESSMENT</Badge>}
              <Badge kind={provComparison.score_delta >= 15 ? 'bad' : provComparison.score_delta < 0 ? 'good' : 'neutral'}>
                DELTA {provComparison.score_delta >= 0 ? '+' : ''}
                {provComparison.score_delta} PTS
              </Badge>
            </div>
          </div>
          <p className="small" style={{ marginBottom: 10 }}>
            {provComparison.longitudinal_summary}
          </p>

          {provComparison.unchanged_score_reason && (
            <div className="evidence" style={{ marginBottom: 10 }}>
              <div className="small"><b>Why the screening index stayed the same:</b> {provComparison.unchanged_score_reason}</div>
            </div>
          )}

          {provComparison.improvements?.length > 0 && (
            <div style={{ marginBottom: 12, background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 8, padding: '8px 12px' }}>
              <b className="small" style={{ color: '#15803d' }}>Improvements Detected ({provComparison.improvements.length}):</b>
              <ul className="checks" style={{ margin: '4px 0 0' }}>
                {provComparison.improvements.map((imp, idx) => (
                  <li key={idx}>
                    <b>{imp.canonical_name}:</b> {imp.baseline_value} ({imp.baseline_flag}) → <b>{imp.current_value} {imp.unit}</b> ({imp.current_flag})
                  </li>
                ))}
              </ul>
            </div>
          )}

          {provComparison.newly_observed_concerns?.length > 0 && (
            <div style={{ marginBottom: 12, background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 8, padding: '8px 12px' }}>
              <b className="small" style={{ color: '#b91c1c' }}>
                Newly Observed Out-of-Range Findings ({provComparison.newly_observed_concerns.length} — Not Available in Baseline, Never Compared Against Zero):
              </b>
              <div className="table-wrap" style={{ marginTop: 6 }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Observation</th>
                      <th>Original Baseline</th>
                      <th>Follow-Up Value</th>
                      <th>Unit</th>
                      <th>Reference</th>
                      <th>Flag</th>
                    </tr>
                  </thead>
                  <tbody>
                    {provComparison.newly_observed_concerns.map((n, idx) => (
                      <tr key={idx}>
                        <td><b>{n.canonical_name}</b></td>
                        <td className="muted">Not available</td>
                        <td><b>{n.value}</b></td>
                        <td>{n.unit || '—'}</td>
                        <td className="small muted">{n.reference_interval || '—'}</td>
                        <td><Badge kind={tag(n.abnormal_flag)}>{n.abnormal_flag}</Badge></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {provComparison.matched_biomarker_changes?.length > 0 && (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Matched Observation</th>
                    <th>Original Baseline</th>
                    <th>Current Follow-Up</th>
                    <th>Unit</th>
                    <th>Change</th>
                    <th>Assessment</th>
                  </tr>
                </thead>
                <tbody>
                  {provComparison.matched_biomarker_changes.map((m, idx) => (
                    <tr key={idx}>
                      <td><b>{m.canonical_name}</b></td>
                      <td>{m.baseline_value} <span className="small muted">({m.baseline_flag})</span></td>
                      <td><b>{m.current_value}</b> <span className="small muted">({m.current_flag})</span></td>
                      <td>{m.unit || '—'}</td>
                      <td>
                        {m.delta !== null && m.delta !== undefined
                          ? `${m.delta > 0 ? '+' : ''}${m.delta}`
                          : m.direction}
                      </td>
                      <td>
                        <Badge kind={tag(m.clinical_change || m.current_flag)}>
                          {(m.clinical_change || m.current_flag).replaceAll('_', ' ')}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {provComparison.missing_from_event?.length > 0 && (
            <p className="small muted" style={{ marginTop: 8 }}>
              Not present in follow-up report (kept as unknown — never fabricated):{' '}
              {provComparison.missing_from_event.slice(0, 6).map((x) => x.canonical_name).join(', ')}
            </p>
          )}
        </div>
      )}

      <div className="stats">
        <Mini
          icon={BarChart3}
          label={isProvisionalOnly ? 'Original provisional baseline' : 'Original baseline risk'}
          value={originalBaseline ? originalBaseline.score + '/100' : 'Not assessed'}
          sub={originalBaseline?.report_date ? `Preserved · ${originalBaseline.report_date}` : 'Permanently preserved'}
        />
        <Mini
          icon={HeartPulse}
          label={latest?.is_synthetic_demo ? 'Current (Synthetic Demo)' : isProvisionalOnly ? 'Current provisional health' : 'Current risk index'}
          value={latest ? latest.score + '/100' : 'Not assessed'}
          sub={
            latest
              ? `${latest.band} concern · ${latest.is_synthetic_demo ? 'Synthetic Demo (Not Lab-Verified)' : isProvisionalOnly ? 'Provisional' : 'Verified'}`
              : 'Upload readable report'
          }
          color="purple"
        />
        <Mini
          icon={Activity}
          label="Change from baseline"
          value={originalBaseline && latest ? `${latest.score - originalBaseline.score >= 0 ? '+' : ''}${latest.score - originalBaseline.score}` : '—'}
          sub={isProvisionalOnly ? 'Provisional longitudinal delta' : 'Longitudinal delta'}
          color="amber"
        />
        <Mini
          icon={ShieldCheck}
          label="Recommended cover"
          value={decision?.suggested_coverage ? compact(decision.suggested_coverage) : dash?.policy ? compact(dash.policy.sum_insured) : '—'}
          sub="Subject to insurer terms"
        />
      </div>

      <div className="two-cols">
        <div className="panel">
          <h3>{isProvisionalOnly ? 'Provisional health risk trajectory' : 'Evidence-driven health risk trajectory'}</h3>
          <TrendChart history={activeHistory} />
          {latest && (
            <div className="factorlist">
              {latest.factors?.map((x, i) => (
                <div key={i}>
                  <span className="small-dot" />
                  {x}
                </div>
              ))}
            </div>
          )}
          {latest?.ml_supplementary && (
            <div className="hint">
              <Cpu size={16} />
              <span>
                <b>Calibrated ML Research Reference ({latest.ml_supplementary.model_version}):</b>{' '}
                {latest.ml_supplementary.probability != null
                  ? `${(latest.ml_supplementary.probability * 100).toFixed(1)}% (${latest.ml_supplementary.risk_band})`
                  : latest.ml_supplementary.status}
                . {latest.ml_supplementary.disclaimer}
              </span>
            </div>
          )}
        </div>

        <div className="panel">
          <h3>AI policy recommendation</h3>
          {decision ? (
            <>
              <div className="decision-big">
                <Badge kind={tag(decision.status)}>{decision.status.replaceAll('_', ' ')}</Badge>
                <h2>{decision.suggested_coverage ? compact(decision.suggested_coverage) : '—'}</h2>
                <p className="muted small">Explainable coverage proposal — active policy never changes automatically</p>
              </div>
              <p>{decision.reason}</p>
              {decision.coverage_uplift_band && (
                <div className="tier">
                  <b>+{decision.coverage_uplift_band}%</b>
                  <span>InsuraLife coverage advisory tier (not an IRDAI percentage or automatic premium hike)</span>
                </div>
              )}
              {decision.eligible_date && (
                <p className="small" style={{ marginTop: 10 }}>
                  <b>Earliest renewal review date: </b>
                  {decision.eligible_date}
                </p>
              )}
              {decision.conditions && (
                <ul className="checks">
                  {decision.conditions.map((v, i) => (
                    <li key={i}>{v}</li>
                  ))}
                </ul>
              )}
            </>
          ) : (
            <Empty text="Upload verified baseline and follow-up reports to generate a dynamic coverage recommendation, or choose an illustrative plan below." />
          )}
        </div>
      </div>

      {/* Active Offers — Working Accept / Decline */}
      {activeOffers.length > 0 && (
        <div className="panel highlight-panel">
          <div className="panelhead">
            <h3>Available Proposal / Offer Ready for Your Decision</h3>
            <Badge kind="good">ACCEPT OR DECLINE</Badge>
          </div>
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
                  <span className="small muted">Illustrative Premium</span>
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
                  <span className="small muted">Expires</span>
                  <strong>{stamp(offer.expires_at)}</strong>
                </div>
              </div>
              <p className="small muted">{offer.waiting_period_note}</p>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, cursor: 'pointer', fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={offerConsent}
                  onChange={(e) => setOfferConsent(e.target.checked)}
                  style={{ width: 'auto', margin: 0 }}
                />
                <span>
                  I confirm I have reviewed the waiting periods, exclusions, deductible, co-pay, and non-retroactive coverage rules
                  for Offer v{offer.offer_version}.
                </span>
              </label>
              <input
                placeholder="Optional note with your decision…"
                value={decisionReason}
                onChange={(e) => setDecisionReason(e.target.value)}
                style={{ marginTop: 8 }}
              />
              <div className="btn-row">
                <Button icon={CheckCircle2} disabled={busy || !offerConsent} onClick={() => decideOffer(offer, 'ACCEPTED')}>
                  Accept Proposal
                </Button>
                <Button secondary icon={XCircle} disabled={busy} onClick={() => decideOffer(offer, 'DECLINED')}>
                  Decline (Keep Existing Policy)
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* REAL Indian Health Insurance Plans FIRST — Responsive Cards & Verified Official Quote Handoff */}
      {indiaCatalog?.products?.length > 0 && (
        <IndianPolicyCards
          token={token}
          products={indiaCatalog.products}
          gstInfo={indiaCatalog.gst_classification}
          savedIds={shortlistedIds}
          onShortlist={shortlistIndiaProduct}
          onPolicyConnected={() => run(() => Promise.resolve(true))}
          setNotice={setNotice}
          busy={busy}
          showConnectPolicy={true}
          heading="Real Indian Health Insurance Plans (Compare & Get Official Quote)"
        />
      )}

      {/* Separated Fictional Sandbox Plans — Demo/Development Practice Mode ONLY (hidden in production!) */}
      {dash?.demo_mode !== false && (
        <details className="sandbox-demo-box">
          <summary>
            <span>Demo / Sandbox Practice Mode — Fictional Sample Plans (Not Real Insurers)</span>
            <Badge kind="warn">FICTIONAL DEMO ONLY · NOT PURCHASABLE</Badge>
          </summary>
          <p className="small muted" style={{ margin: '10px 0 12px' }}>
            These synthetic tiers (Care Plus, Care Advance, Care Secure) exist strictly for practicing the application/offer state machine inside this demo. They are NOT real Indian insurers and their sample monthly figures are NOT live market premiums. To buy real insurance, use the named Indian insurer cards above.
          </p>
          <div className="plan-cards-3">
            {plans.map((p) => (
              <div key={p.product_code} className="step" style={{ display: 'flex', flexDirection: 'column', gap: 6, background: '#fff' }}>
                <div className="panelhead" style={{ marginBottom: 4 }}>
                  <b>{p.name} (Demo)</b>
                  {p.is_current_tier && <Badge kind="good">CURRENT</Badge>}
                </div>
                <div style={{ fontSize: 22, fontWeight: 800, color: '#0e746e' }}>{compact(p.sum_insured)}</div>
                <div className="small muted">
                  Sample: {fmt(p.annual_premium)} / yr ({fmt(p.monthly_cost)}/mo) · {p.waiting_period_months} mo waiting
                </div>
                <div className="small muted" style={{ flex: 1 }}>
                  Deductible: {p.deductible === 0 ? 'Zero' : fmt(p.deductible)} · Co-pay: {p.copay_pct}%
                </div>
                <Button secondary disabled={busy || p.is_current_tier} onClick={() => selectPlan(p)} className="full" style={{ marginTop: 8 }}>
                  {p.is_current_tier ? 'Active Demo Tier' : 'Practice Demo Inquiry'}
                </Button>
              </div>
            ))}
          </div>
        </details>
      )}

      {/* Persistent Application & Policy History */}
      <div className="two-cols">
        <div className="panel">
          <h3>Application &amp; Decision History ({applications.length})</h3>
          {!applications.length ? (
            <p className="muted small">No plan applications submitted yet.</p>
          ) : (
            applications.map((a) => (
              <div key={a.id} className="review-item">
                <div className="panelhead" style={{ marginBottom: 4 }}>
                  <b>
                    {a.requested_product_name} ({compact(a.requested_sum_insured)})
                  </b>
                  <Badge kind={tag(a.state)}>{a.state.replaceAll('_', ' ')}</Badge>
                </div>
                <p className="small muted">{a.recommendation_summary}</p>
                <span className="small muted">Updated {stamp(a.updated_at)}</span>
                {a.state === 'ACTIVATION_PENDING' && dash?.sandbox_provider_enabled && (
                  <div className="btn-row" style={{ marginTop: 8 }}>
                    <Button secondary icon={ShieldCheck} disabled={busy} onClick={() => confirmSandboxIssuance(a)}>
                      Simulate Sandbox Partner Confirmation
                    </Button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>
        <div className="panel">
          <h3>Policy Version History ({policyVersions.length})</h3>
          {!policyVersions.length ? (
            <p className="muted small">No issued active policy yet (`NO_POLICY`). Policies activate after insurer confirmation.</p>
          ) : (
            policyVersions.map((v) => (
              <div key={v.id} className="review-item">
                <div className="panelhead" style={{ marginBottom: 4 }}>
                  <b>
                    v{v.version} — {v.product_name}
                  </b>
                  <Badge kind={tag(v.status)}>{v.status}</Badge>
                </div>
                <div className="small muted">
                  Cover: {fmt(v.sum_insured)} · Premium: {fmt(v.annual_premium)}/yr · Effective: {v.effective_from}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </>
  );
}

function Claims({ token, dash, busy, run }) {
  const [selectedEvidence, setSelectedEvidence] = useState('');
  const [amount, setAmount] = useState(350000);
  const [result, setResult] = useState(null);
  const [claimError, setClaimError] = useState('');
  const [billFile, setBillFile] = useState(null);
  const [claimType, setClaimType] = useState('REIMBURSEMENT');
  const [packet, setPacket] = useState(null);
  const [submitKey, setSubmitKey] = useState(() => makeIdemKey('claim'));
  const docs = dash?.documents?.filter((d) => ['event', 'claim', 'baseline'].includes(d.purpose)) || [];
  const savedPackets = dash?.claim_packets || [];

  // Build unified evidence options: saved claim packets FIRST, plus uploaded medical event/claim documents
  const evidenceOptions = [
    ...savedPackets.map((pkt) => ({
      value: `packet:${pkt.id}`,
      evidence_type: 'claim_packet',
      id: pkt.id,
      label: `[Claim Packet] ${pkt.filename} — ${fmt(pkt.documented_bill_total)} (${pkt.packet_status.replaceAll('_', ' ')})`,
      documented_bill_total: pkt.documented_bill_total,
    })),
    ...docs.map((d) => ({
      value: `doc:${d.id}`,
      evidence_type: 'document',
      id: d.id,
      label: `[Uploaded Report] ${d.name} — ${d.verification.status}`,
      documented_bill_total: null,
    })),
  ];

  // Include newly extracted packet optimistically if dashboard refresh hasn't painted yet
  if (packet && (packet.id || packet.packet_id)) {
    const pid = packet.id || packet.packet_id;
    const pVal = `packet:${pid}`;
    if (!evidenceOptions.some((o) => o.value === pVal)) {
      evidenceOptions.unshift({
        value: pVal,
        evidence_type: 'claim_packet',
        id: pid,
        label: `[Claim Packet] ${packet.filename || packet.hospital_name} — ${fmt(packet.documented_bill_total)} (${packet.packet_status.replaceAll('_', ' ')})`,
        documented_bill_total: packet.documented_bill_total,
      });
    }
  }

  // Keep selected evidence valid & restore latest saved claim validation result after page reload
  useEffect(() => {
    if (!selectedEvidence && evidenceOptions.length > 0) {
      setSelectedEvidence(evidenceOptions[0].value);
      if (evidenceOptions[0].documented_bill_total > 0) {
        setAmount(Math.round(evidenceOptions[0].documented_bill_total));
      }
    } else if (selectedEvidence && evidenceOptions.length > 0 && !evidenceOptions.some((o) => o.value === selectedEvidence)) {
      setSelectedEvidence(evidenceOptions[0].value);
    }
  }, [savedPackets.length, docs.length]);

  useEffect(() => {
    if (!result && dash?.claims?.length > 0) {
      setResult(dash.claims[0]);
    }
  }, [dash?.claims?.length]);

  const onSelectEvidence = (val) => {
    setSelectedEvidence(val);
    setClaimError('');
    setSubmitKey(makeIdemKey('claim'));
    const chosen = evidenceOptions.find((o) => o.value === val);
    if (chosen?.documented_bill_total > 0) {
      setAmount(Math.round(chosen.documented_bill_total));
    }
  };

  const extractBill = async () => {
    if (!billFile) return;
    setClaimError('');
    const fd = new FormData();
    fd.set('file', billFile);
    fd.set('claim_type', claimType);
    try {
      const out = await run(() =>
        request('/api/claims/extract-packet', { method: 'POST', body: fd }, token || sessionStorage.getItem('it'))
      );
      if (out?.packet) {
        const pid = out.packet_id || out.packet.id;
        setPacket({ ...out.packet, id: pid, filename: out.packet.filename || billFile.name });
        if (pid) {
          setSelectedEvidence(`packet:${pid}`);
          setSubmitKey(makeIdemKey('claim'));
        }
        if (out.packet.documented_bill_total > 0) {
          setAmount(Math.round(out.packet.documented_bill_total));
        }
      }
    } catch (e) {
      setClaimError(e.message || 'Unable to extract hospital bill. Please upload a clear PDF, DOCX, or image.');
    }
  };

  const exportPacketJson = async (pktId, filename) => {
    try {
      const data = await request(`/api/claims/packets/${pktId}/export`, {}, token || sessionStorage.getItem('it'));
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = window.document.createElement('a');
      a.href = url;
      a.download = `insuralife_claim_packet_${(filename || pktId).replace(/[^a-zA-Z0-9._-]+/g, '_')}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {}
  };

  const submit = async () => {
    setClaimError('');
    if (!selectedEvidence) {
      setClaimError('Please select a prepared claim packet or uploaded hospital report first.');
      return;
    }
    const isPacket = selectedEvidence.startsWith('packet:');
    const evId = selectedEvidence.replace(/^(packet:|doc:)/, '');
    const payload = isPacket
      ? { evidence_type: 'claim_packet', claim_packet_id: evId, amount: Number(amount) }
      : { evidence_type: 'document', document_id: evId, amount: Number(amount) };

    const r = await run(() =>
      request(
        '/api/claims',
        {
          method: 'POST',
          headers: { 'Idempotency-Key': submitKey },
          body: JSON.stringify(payload),
        },
        token || sessionStorage.getItem('it')
      )
    );
    if (r) {
      setResult(r);
    }
  };

  return (
    <>
      <IconHead
        icon={ClipboardCheck}
        label="AI-powered claim pre-check & packet preparation"
        note="Claims Agent extracts hospital bills & discharge details, verifies document trust & completeness even without an active policy, and prepares downloadable claim packets — never auto-settling or denying real claims."
      />
      {!dash?.policy && (
        <div className="notice">
          <AlertTriangle size={16} /> No active coverage on file (<code>{dash?.coverage_status || 'NO_POLICY'}</code>). You can still upload hospital bills or discharge summaries below to prepare a structured claim packet and run preliminary checks.
        </div>
      )}
      {claimError && (
        <div className="notice error-box">
          <AlertTriangle size={16} /> {claimError}
        </div>
      )}
      <div className="panel">
        <div className="panelhead">
          <h3>Auto-Extract Hospital Bill / Discharge Summary (Claims Agent)</h3>
          <Badge kind="good">AI PACKET PREPARATION</Badge>
        </div>
        <div className="inline-form" style={{ alignItems: 'center', flexWrap: 'wrap' }}>
          <select value={claimType} onChange={(e) => setClaimType(e.target.value)} style={{ maxWidth: 200 }}>
            <option value="REIMBURSEMENT">Reimbursement Claim</option>
            <option value="CASHLESS">Cashless Pre-Auth</option>
          </select>
          <input type="file" accept=".pdf,.docx,.png,.jpg,.jpeg" onChange={(e) => setBillFile(e.target.files?.[0] || null)} />
          <Button secondary icon={FileUp} disabled={!billFile || busy} onClick={extractBill}>
            {busy ? 'Extracting…' : 'Extract Bill & Prepare Packet'}
          </Button>
        </div>
        {packet && (
          <div className="evidence" style={{ marginTop: 12 }}>
            <div className="panelhead" style={{ marginBottom: 6, flexWrap: 'wrap', gap: 6 }}>
              <b>{packet.hospital_name} — {packet.diagnosis_summary}</b>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {packet.is_sample_test_document && (
                  <Badge kind="warn">FICTIONAL TEST DOCUMENT</Badge>
                )}
                <Badge kind={tag(packet.packet_status)}>{packet.packet_status.replaceAll('_', ' ')}</Badge>
                {packet.coverage_status && (
                  <Badge kind={tag(packet.coverage_status)}>{packet.coverage_status.replaceAll('_', ' ')}</Badge>
                )}
                {packet.trust_status && (
                  <Badge kind={tag(packet.trust_status)}>{packet.trust_status.replaceAll('_', ' ')}</Badge>
                )}
              </div>
            </div>
            <div className="dti-strip">
              <div><span>Documented Bill Total</span><b>{fmt(packet.documented_bill_total)}</b></div>
              <div><span>Advance Paid</span><b>{fmt(packet.advance_paid || 0)}</b></div>
              <div><span>Outstanding Balance</span><b>{fmt(packet.outstanding_balance ?? packet.documented_bill_total)}</b></div>
              <div><span>Patient Match</span><b>{(packet.patient_match_status || 'UNRESOLVED').replaceAll('_', ' ')}</b></div>
              <div><span>Admission / Discharge</span><b>{packet.admission_date || '—'} / {packet.discharge_date || '—'}</b></div>
            </div>
            {packet.itemized_charges?.length > 0 && (
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Itemized Charge</th>
                      <th>Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {packet.itemized_charges.map((row, idx) => (
                      <tr key={idx}>
                        <td>{row.item}</td>
                        <td><b>{fmt(row.amount)}</b></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {packet.duplicate_invoice_detected && (
              <div className="notice error-box" style={{ marginTop: 8 }}>
                <AlertTriangle size={15} /> Duplicate invoice detected: this exact file hash matches an earlier uploaded claim packet.
              </div>
            )}
            {packet.trust_warnings?.length > 0 && (
              <div className="notice error-box" style={{ marginTop: 8 }}>
                <AlertTriangle size={15} />
                <div>
                  <b>Document Trust / Integrity Warnings:</b>
                  <ul className="checks" style={{ marginTop: 4 }}>
                    {packet.trust_warnings.map((w, i) => <li key={i}>{w}</li>)}
                  </ul>
                </div>
              </div>
            )}
            {packet.missing_items?.length > 0 && (
              <div style={{ marginTop: 8 }}>
                <b className="small">Missing / Required Checklist Items ({packet.claim_type || claimType}):</b>
                <ul className="checks" style={{ marginTop: 4 }}>
                  {packet.missing_items.map((m, i) => <li key={i}>{m}</li>)}
                </ul>
              </div>
            )}
            <div className="btn-row" style={{ marginTop: 10 }}>
              {(packet.id || packet.packet_id) && (
                <Button secondary onClick={() => exportPacketJson(packet.id || packet.packet_id, packet.filename)}>
                  Export Claim Packet (JSON)
                </Button>
              )}
            </div>
            <p className="small muted" style={{ marginTop: 6 }}>{packet.notice}</p>
          </div>
        )}
      </div>

      {savedPackets.length > 0 && (
        <div className="panel">
          <h3>Prepared Claim Packets ({savedPackets.length})</h3>
          <div className="doclist">
            {savedPackets.map((pkt) => (
              <div className="docrow" key={pkt.id}>
                <div className="docicon">
                  <ClipboardCheck size={19} />
                </div>
                <div>
                  <b>{pkt.filename} ({pkt.claim_type}) — {fmt(pkt.documented_bill_total)}</b>
                  <span>
                    {stamp(pkt.created_at)}
                    {pkt.packet?.is_sample_test_document ? ' · Fictional Test Document' : ''}
                    {pkt.packet?.duplicate_invoice_detected ? ' · Duplicate SHA-256 flagged' : ''}
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                  <Badge kind={tag(pkt.packet_status)}>{pkt.packet_status.replaceAll('_', ' ')}</Badge>
                  <Badge kind={tag(pkt.coverage_status)}>{pkt.coverage_status.replaceAll('_', ' ')}</Badge>
                  <button className="textbtn" onClick={() => onSelectEvidence(`packet:${pkt.id}`)}>
                    Use for Pre-Check
                  </button>
                  <button className="textbtn" onClick={() => exportPacketJson(pkt.id, pkt.filename)}>
                    Export JSON
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="panel">
        <h3>Start a claim pre-check</h3>
        <div className="two-cols" style={{ alignItems: 'end' }}>
          <div>
            <label>Hospital / event evidence (Claim Packet or Medical Report)</label>
            <select value={selectedEvidence} onChange={(e) => onSelectEvidence(e.target.value)}>
              <option value="">Select prepared claim packet or uploaded report</option>
              {evidenceOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label>Claimed amount (₹) — Total Hospital Bill</label>
            <input
              type="number"
              min="1"
              max="100000000"
              value={amount}
              onChange={(e) => {
                setAmount(e.target.value);
                setSubmitKey(makeIdemKey('claim'));
              }}
            />
          </div>
        </div>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', marginTop: 12 }}>
          <Button icon={ShieldCheck} disabled={!selectedEvidence || busy} onClick={submit}>
            {busy ? 'Checking…' : 'Run automated checks'}
          </Button>
          <span className="small muted" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <HelpCircle size={15} />
            Preliminary document &amp; policy eligibility pre-check only. Final authorization and payment remain insurer responsibilities.
          </span>
        </div>
      </div>

      <div className="panel">
        <h3>Claim Eligibility &amp; Rejection-Risk Assessment</h3>
        {result ? (
          <ClaimAssessmentPanel result={result} token={token} />
        ) : (
          <Empty text="Extract a hospital bill above or select an uploaded report, then run automated checks to see rejection risks, missing documents, and itemized expense review." />
        )}
      </div>
      <div className="panel">
        <h3>Claim history</h3>
        {!dash?.claims?.length ? (
          <p className="muted small">No submitted claim pre-checks yet.</p>
        ) : (
          <div className="doclist">
            {dash.claims.map((c) => {
              const histOutcome = c.screening_outcome || c.assessment?.screening_outcome || c.status;
              return (
              <div className="docrow" key={c.id} style={{ cursor: 'pointer' }} onClick={() => setResult(c)}>
                <div className="docicon">
                  <ClipboardCheck size={19} />
                </div>
                <div>
                  <b>{fmt(c.amount)}{c.evidence_name ? ` — ${c.evidence_name}` : ''}</b>
                  <span>
                    {stamp(c.created_at)}
                    {c.is_sample_test_document ? ' · Fictional Test Document' : ''}
                  </span>
                </div>
                <Badge kind={tag(histOutcome)}>{String(histOutcome).replaceAll('_', ' ')}</Badge>
              </div>
              );
            })}
          </div>
        )}
      </div>
    </>
  );
}

export default function App() {
  const [session, setSession] = useState(() => sessionStorage.getItem('it') || '');
  const [identity, setIdentity] = useState(initialUser);
  const [view, setView] = useState('overview');
  const [dash, setDash] = useState(null);
  const [agentStatus, setAgentStatus] = useState(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [lastUpload, setLastUpload] = useState(null);
  const [busy, setBusy] = useState(false);
  const [showNotifs, setShowNotifs] = useState(false);
  const [showProfile, setShowProfile] = useState(false);
  const [showDiagnostics, setShowDiagnostics] = useState(false);
  const [profForm, setProfForm] = useState({ dob: '', city: '', pin_code: '', annual_budget: 24000, insurance_intent: 'NEW_POLICY' });

  const refresh = async (token = session) => {
    if (!token) return;
    try {
      const [data, ag] = await Promise.all([
        request('/api/dashboard', {}, token),
        request('/api/agent/status', {}, token).catch(() => null),
      ]);
      setDash(data);
      setAgentStatus(ag);
      if (data?.profile) {
        setProfForm({
          dob: data.profile.dob || '',
          city: data.profile.city || '',
          pin_code: data.profile.pin_code || '',
          annual_budget: data.profile.annual_budget || 24000,
          insurance_intent: data.profile.insurance_intent || 'NEW_POLICY',
        });
      }
    } catch (e) {
      setError(e.message);
    }
  };

  useEffect(() => {
    if (session) refresh();
  }, [session]);

  const login = (data) => {
    sessionStorage.setItem('it', data.token);
    sessionStorage.setItem('iu', JSON.stringify(data.user));
    setIdentity(data.user);
    setSession(data.token);
    setView('overview');
  };

  const logout = () => {
    sessionStorage.removeItem('it');
    sessionStorage.removeItem('iu');
    setSession('');
    setIdentity(null);
    setDash(null);
  };

  const run = async (fn) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const out = await fn();
      await refresh();
      return out;
    } catch (e) {
      setError(e.message);
      return null;
    } finally {
      setBusy(false);
    }
  };

  if (!session) return <Login onLogin={login} />;

  // Original InsuraLife Sidebar Navigation + Explicit Personal Details & InsuraFinance (NO Insurer Portal!)
  const menus = [
    ['overview', LayoutDashboard, 'Overview'],
    ['personal', User, 'Personal Details'],
    ['documents', FileSearch2, 'Document verification'],
    ['decisions', Activity, 'Dynamic decisions'],
    ['finance', BarChart3, 'InsuraFinance'],
    ['claims', ClipboardCheck, 'Claims pre-check'],
    ['assistant', Bot, 'InsuraBot'],
    ['support', PhoneCall, 'Support'],
  ];

  const latest = dash?.current_risk || dash?.risk_history?.at(-1);
  const latestDoc = dash?.documents?.[0] || null;
  const latestDti = latestDoc?.verification?.dti?.dti_score ?? latestDoc?.verification?.score ?? null;
  const latestDocSourceLabel =
    latestDoc?.verification?.offline_verification?.passed
      ? latestDoc.verification.offline_verification.issuer_authenticated
        ? 'Offline Passed · Issuer Verified'
        : 'Offline Verification Passed · Issuer unverified'
      : latestDoc?.verification?.offline_verification?.badge_label ||
        latestDoc?.verification?.issuer_authenticity?.label ||
        (latestDoc ? latestDoc.verification.status.replaceAll('_', ' ') : 'Upload baseline report');
  const decision = dash?.latest_decision || dash?.provisional_decision;
  const unread = dash?.unread_notifications || 0;

  const saveProfile = async (e) => {
    e.preventDefault();
    const res = await run(() =>
      request(
        '/api/profile',
        {
          method: 'PUT',
          body: JSON.stringify({
            ...profForm,
            annual_budget: Number(profForm.annual_budget) || 0,
            onboarding_step: 3,
            onboarding_completed: true,
          }),
        },
        session
      )
    );
    if (res) {
      setShowProfile(false);
      setNotice('Customer profile saved.');
    }
  };

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="logo">
          <span className="logo-icon">
            <HeartPulse size={22} />
          </span>
          <span>
            InsuraLife<span className="logo-sub">POLICY INTELLIGENCE</span>
          </span>
        </div>
        <div className="menu-label">WORKSPACE</div>
        <nav>
          {menus.map(([id, Icon, label]) => (
            <button
              key={id}
              className={'navbtn ' + (view === id ? 'active' : '')}
              onClick={() => {
                setView(id);
                setError('');
                setNotice('');
              }}
            >
              <Icon size={19} />
              <span>{label}</span>
              {view === id && <ChevronRight size={16} className="push" />}
            </button>
          ))}
        </nav>
        <div className="side-lower">
          <div className="assurance">
            <ShieldCheck size={20} />
            <b>Agentic AI Engine</b>
            <p>8 coordinated agents automate extraction, DTI, baseline, risk, finance &amp; support. Zero fake insurer approvals.</p>
          </div>
          <button className="navbtn" onClick={logout}>
            <LogOut size={19} /> Log out
          </button>
        </div>
      </aside>

      <div className="mainarea">
        <header className="topbar">
          <div>
            <span className="small muted">InsuraLife / {menus.find((x) => x[0] === view)?.[2] || 'Dashboard'}</span>
            <h1>{view === 'overview' ? 'Good to see you!' : menus.find((x) => x[0] === view)?.[2]}</h1>
          </div>
          <div className="topright">
            <Badge kind={dash?.policy ? 'good' : 'warn'}>{dash?.lifecycle_stage?.label || (dash?.policy ? 'Policy active' : 'No policy yet')}</Badge>
            <button className="icon-btn" onClick={() => { setShowNotifs((s) => !s); setShowProfile(false); }} title="Notifications">
              <Bell size={18} />
              {unread > 0 && <span className="notif-dot">{unread}</span>}
            </button>
            <button className="icon-btn" onClick={() => { setView('personal'); setShowNotifs(false); setShowProfile(false); }} title="Personal Details">
              <User size={18} />
            </button>
            <div className="avatar">{identity?.name?.[0] || 'I'}</div>
            <div className="userlabel">
              <b>{identity?.name}</b>
              <span>Customer · {identity?.patient_id || '—'}</span>
            </div>
          </div>
        </header>

        <main className="page">
          {error && (
            <div className="notice error-box">
              <AlertTriangle size={17} />
              {error}
              <button onClick={() => setError('')}>×</button>
            </div>
          )}
          {notice && (
            <div className="notice ok">
              <CheckCircle2 size={17} />
              {notice}
              <button onClick={() => setNotice('')}>×</button>
            </div>
          )}

          {showNotifs && (
            <div className="panel">
              <div className="panelhead">
                <h3>Notifications ({unread} unread)</h3>
                <div className="btn-row" style={{ marginTop: 0 }}>
                  {unread > 0 && (
                    <button className="textbtn" onClick={() => run(() => request('/api/notifications/read-all', { method: 'POST' }, session))}>
                      Mark all read
                    </button>
                  )}
                  <button className="textbtn" onClick={() => setShowNotifs(false)}>
                    Close
                  </button>
                </div>
              </div>
              {!(dash?.notifications || []).length ? (
                <p className="small muted">No notifications yet.</p>
              ) : (
                (dash.notifications || []).slice(0, 6).map((n) => (
                  <div key={n.id} className="review-item">
                    <b>{n.title}</b>
                    <p className="small muted">{n.body}</p>
                  </div>
                ))
              )}
            </div>
          )}

          {showProfile && (
            <form className="panel" onSubmit={saveProfile}>
              <div className="panelhead">
                <h3>Customer Profile</h3>
                <button type="button" className="textbtn" onClick={() => setShowProfile(false)}>
                  Close
                </button>
              </div>
              <div className="inline-form">
                <div>
                  <label style={{ marginTop: 0 }}>Date of Birth</label>
                  <input type="date" value={profForm.dob} onChange={(e) => setProfForm({ ...profForm, dob: e.target.value })} />
                </div>
                <div>
                  <label style={{ marginTop: 0 }}>City</label>
                  <input value={profForm.city} onChange={(e) => setProfForm({ ...profForm, city: e.target.value })} placeholder="Pune / Mumbai" />
                </div>
                <div>
                  <label style={{ marginTop: 0 }}>Annual Budget (₹)</label>
                  <input type="number" value={profForm.annual_budget} onChange={(e) => setProfForm({ ...profForm, annual_budget: e.target.value })} />
                </div>
                <div>
                  <label style={{ marginTop: 0 }}>Insurance Intent</label>
                  <select value={profForm.insurance_intent} onChange={(e) => setProfForm({ ...profForm, insurance_intent: e.target.value })}>
                    <option value="NEW_POLICY">New Policy</option>
                    <option value="EXISTING_POLICYHOLDER">Existing Policyholder</option>
                    <option value="RENEWAL_REVIEW">Renewal Review</option>
                  </select>
                </div>
              </div>
              <Button type="submit" disabled={busy}>
                Save Profile
              </Button>
            </form>
          )}

          {view === 'overview' && (
            <>
              <div className="welcome">
                <div>
                  <span className="kicker">AI-POWERED DYNAMIC HEALTH INSURANCE</span>
                  <h2>Adaptive cover. Evidence-backed decisions.</h2>
                  <p>
                    Medical events can change your health profile. InsuraLife’s Agentic AI reads real lab reports, maintains your
                    permanent health baseline, reassesses changing risks, and recommends suitable coverage without altering your
                    active policy automatically.
                  </p>
                  <div className="welcome-actions">
                    <Button icon={UploadCloud} onClick={() => setView('documents')}>
                      Upload a report
                    </Button>
                    <Button secondary icon={Bot} onClick={() => setView('assistant')}>
                      Ask InsuraBot
                    </Button>
                    <Button secondary icon={BarChart3} onClick={() => setView('finance')}>
                      InsuraFinance
                    </Button>
                  </div>
                </div>
                <div className="welcome-art">
                  <div className="orbital">
                    <HeartPulse size={70} />
                  </div>
                  <div className="orbital small">
                    <ShieldCheck size={25} />
                  </div>
                </div>
              </div>

              <div className="stats">
                <Mini
                  icon={ShieldCheck}
                  label="Current sum insured"
                  value={dash?.policy ? compact(dash.policy.sum_insured) : 'No Policy'}
                  sub={dash?.policy ? 'Existing policy preserved' : 'Apply after insurer confirmation'}
                />
                <Mini
                  icon={HeartPulse}
                  label="Screening-concern index"
                  value={
                    latest
                      ? latest.score + '/100'
                      : dash?.provisional_risk
                      ? dash.provisional_risk.score + '/100*'
                      : 'Not assessed'
                  }
                  sub={
                    latest
                      ? `${latest.band} concern (lower = better) · Verified`
                      : dash?.provisional_risk
                      ? `${dash.provisional_risk.band} concern (lower = better) · Provisional`
                      : 'Awaiting baseline report'
                  }
                  color="purple"
                />
                <Mini
                  icon={FileCheck2}
                  label="Latest DTI & Source Status"
                  value={latestDti !== null ? `${latestDti}/100` : `${dash?.documents?.length || 0} reports`}
                  sub={latestDocSourceLabel}
                />
                <Mini
                  icon={Activity}
                  label="Coverage decision"
                  value={decision?.status?.replaceAll('_', ' ') || 'Ready to explore'}
                  sub="No automatic policy change"
                  color="amber"
                />
              </div>

              <div className="two-cols">
                <div className="panel">
                  <div className="panelhead">
                    <h3>Longitudinal risk analysis</h3>
                    <Badge kind={dash?.eligibility?.provisional_baseline_unlocked ? 'good' : 'neutral'}>
                      {dash?.risk_history?.length
                        ? 'Original baseline preserved'
                        : dash?.provisional_history?.length
                        ? 'Provisional baseline preserved'
                        : 'Awaiting baseline'}
                    </Badge>
                  </div>
                  <TrendChart history={dash?.risk_history?.length ? dash.risk_history : dash?.provisional_history || []} />
                  <p className="small muted">
                    {dash?.risk_history?.length
                      ? 'Shows your immutable original verified baseline compared against subsequent verified health events. Lower score = fewer detected concern signals (not a clinical diagnosis or DTI score).'
                      : dash?.provisional_history?.length
                      ? 'Preliminary Screening-Concern Index (0–100; lower = fewer detected concern signals, NOT low accuracy). Compares your preserved original baseline against follow-up reports — not a medical diagnosis, DTI score, or official underwriting decision.'
                      : 'Shows your immutable original baseline compared against subsequent health events (0–100 screening-concern scale; lower = less detected concern).'}
                  </p>
                </div>
                <div className="panel">
                  <div className="panelhead">
                    <h3>Current policy</h3>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      <Badge kind={tag(dash?.coverage_status || (dash?.policy ? 'ACTIVE' : 'NO_POLICY'))}>
                        {(dash?.coverage_status || (dash?.policy ? 'ACTIVE POLICY' : 'NO POLICY')).replaceAll('_', ' ')}
                      </Badge>
                      {dash?.policy?.is_sample_test_document && (
                        <Badge kind="warn">SAMPLE TEST DOCUMENT</Badge>
                      )}
                    </div>
                  </div>
                  {dash?.policy ? (
                    <>
                      <div className="details">
                        <div>
                          <span>Plan</span>
                          <strong>{dash.policy.product_name}</strong>
                        </div>
                        {dash.policy.policyholder_name && (
                          <div>
                            <span>Policyholder</span>
                            <strong>{dash.policy.policyholder_name}</strong>
                          </div>
                        )}
                        <div>
                          <span>Coverage</span>
                          <strong>{fmt(dash.policy.sum_insured)}</strong>
                        </div>
                        <div>
                          <span>Policy Period</span>
                          <strong>{dash.policy.starts_on} – {dash.policy.ends_on}</strong>
                        </div>
                        <div>
                          <span>{dash.policy.is_customer_reported ? 'Declared Premium' : 'Annual Premium'}</span>
                          <strong>
                            {fmt(dash.policy.annual_premium)}
                            {dash.policy.payment_frequency ? ` (${dash.policy.payment_frequency})` : ''}
                          </strong>
                        </div>
                        <div>
                          <span>Issuer Verification</span>
                          <strong>
                            {dash.policy.issuer_authenticated
                              ? 'Insurer verified'
                              : dash.policy.is_sample_test_document
                              ? 'Test sample (not insurer-issued)'
                              : 'Customer reported (unverified)'}
                          </strong>
                        </div>
                      </div>
                      {dash.policy.is_customer_reported && (
                        <p className="small muted" style={{ marginTop: 10 }}>
                          {dash.policy.status_note}
                        </p>
                      )}
                    </>
                  ) : (
                    <div className="empty" style={{ padding: '18px 10px' }}>
                      <ShieldCheck size={28} />
                      {dash?.coverage_context?.status_note && (
                        <p className="small muted" style={{ marginTop: 8 }}>{dash.coverage_context.status_note}</p>
                      )}
                      <p>No active policy issued yet. Upload your baseline report and compare plans under Dynamic decisions or InsuraFinance.</p>
                      <Button secondary onClick={() => setView('decisions')}>
                        Explore Coverage Options
                      </Button>
                    </div>
                  )}
                  <div className="hint">
                    <HelpCircle size={17} />
                    Catalog pricing is illustrative until an authorized insurer confirms a binding offer.
                  </div>
                </div>
              </div>

              {dash?.provisional_risk && !latest && (
                <div className="panel" style={{ borderLeft: '4px solid #0e746e' }}>
                  <div className="panelhead" style={{ gap: 10, flexWrap: 'wrap' }}>
                    <h3 style={{ wordBreak: 'break-word', flex: '1 1 280px' }}>
                      Provisional Health Baseline — {dash.provisional_risk.document_name}
                    </h3>
                    <Badge kind={dash?.eligibility?.provisional_baseline_unlocked ? 'good' : 'warn'}>
                      {dash?.eligibility?.provisional_baseline_unlocked
                        ? 'PROVISIONAL BASELINE UNLOCKED — OFFLINE CHECKS PASSED'
                        : 'PROVISIONAL — NOT VERIFIED BASELINE'}
                    </Badge>
                  </div>
                  <p className="small" style={{ marginBottom: 6 }}>
                    <b>Provisional health index: {dash.provisional_risk.score}/100 ({dash.provisional_risk.band})</b> across{' '}
                    {dash.provisional_risk.observations_reviewed} extracted lab observations. Issuer on document:{' '}
                    <b>{dash.provisional_risk.issuer_detected}</b> (not independently verified).
                  </p>
                  {dash?.eligibility?.missing_optional_categories?.length > 0 && (
                    <p className="small muted" style={{ marginBottom: 6 }}>
                      Categories covered: <b>{dash.eligibility.categories_satisfied_count}/{dash.eligibility.categories_total}</b> · Missing optional:{' '}
                      <b>{dash.eligibility.missing_optional_categories.map((c) => c.replaceAll('_', ' ')).join(', ')}</b> (does not block provisional analysis).
                    </p>
                  )}
                  <div className="factorlist">
                    {(dash.provisional_risk.factors || []).slice(0, 4).map((f, i) => (
                      <div key={i}>
                        <span className="small-dot" />
                        {f}
                      </div>
                    ))}
                  </div>
                  <p className="small muted" style={{ marginTop: 6 }}>
                    {dash?.eligibility?.baseline_status_message || dash.provisional_risk.disclaimer}
                  </p>
                </div>
              )}

              {/* Central Agentic AI Orchestration Live Status */}
              {agentStatus?.agents?.length > 0 && (
                <div className="panel">
                  <div className="panelhead">
                    <h3>InsuraLife Agentic AI Engine ({agentStatus.agents.length} Coordinated Agents)</h3>
                    <Badge kind="good">DETERMINISTIC ORCHESTRATOR</Badge>
                  </div>
                  <div className="agent-grid">
                    {agentStatus.agents.map((ag) => (
                      <div key={ag.name} className="agent-chip">
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                          <b>{ag.name}</b>
                          <span className="small muted">{ag.executions || 0} run{(ag.executions || 0) === 1 ? '' : 's'}</span>
                        </div>
                        <span>{ag.detail}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="panel">
                <div className="panelhead">
                  <h3>How InsuraLife works</h3>
                  <span className="muted small">Verified baseline → Longitudinal risk → Dynamic coverage</span>
                </div>
                <div className="steps">
                  {[
                    ['01', FileSearch2, 'Baseline medical reports', 'Upload lab PDFs/DOCX/scans from any lab; AI extracts values and evaluates DTI automatically.'],
                    ['02', Activity, 'A new health event', 'Reassess current risk when a new verified report arrives without overwriting your original baseline.'],
                    ['03', ShieldCheck, 'Agentic coverage guidance', 'Compare plans, check financial impact in InsuraFinance, and accept or decline authorized offers.'],
                  ].map(([i, I, h, p]) => (
                    <div className="step" key={i}>
                      <div className="stepno">{i}</div>
                      <I size={22} />
                      <b>{h}</b>
                      <p>{p}</p>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}

          {view === 'personal' && (
            <PersonalDetails token={session} dash={dash} busy={busy} run={run} setNotice={setNotice} setView={setView} />
          )}
          {view === 'documents' && (
            <UploadSection token={session} dash={dash} busy={busy} run={run} setLast={setLastUpload} last={lastUpload} setView={setView} setNotice={setNotice} setError={setError} />
          )}
          {view === 'decisions' && <DynamicDecisions token={session} dash={dash} busy={busy} run={run} setNotice={setNotice} />}
          {view === 'finance' && <InsuraFinance token={session} dash={dash} onStateChanged={() => refresh()} />}
          {view === 'claims' && <Claims token={session} dash={dash} busy={busy} run={run} />}
          {view === 'assistant' && <InsuraAI token={session} busy={busy} run={run} setNotice={setNotice} onStateChanged={() => refresh()} />}
          {view === 'support' && <SupportDesk token={session} busy={busy} run={run} setNotice={setNotice} />}

          {showDiagnostics && (
            <DiagnosticsModal token={session} agentStatus={agentStatus} onClose={() => setShowDiagnostics(false)} />
          )}

          <footer className="foot" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
            <span>
              InsuraLife ({dash?.system_mode || 'PUBLIC_DEMO'}) • AI-Powered Dynamic Health Insurance Intelligence • Binding underwriting, quotes, policy issuance, and
              claim settlement require authorized insurer integration.
            </span>
            <button
              type="button"
              className="textbtn"
              onClick={() => setShowDiagnostics((v) => !v)}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}
            >
              <Server size={14} /> {showDiagnostics ? 'Hide System Diagnostics' : 'Connector & Agent Diagnostics'}
            </button>
          </footer>
        </main>
      </div>
    </div>
  );
}
