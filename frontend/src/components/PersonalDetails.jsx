import React, { useEffect, useRef, useState } from 'react';
import { CheckCircle2, FileSearch2, FileUp, Link2, ShieldCheck, Sparkles, UploadCloud, User } from 'lucide-react';
import { fmt, request, stamp, tag } from '../api';

export default function PersonalDetails({ token, dash, busy, run, setNotice, setView }) {
  const prof = dash?.profile || {};
  const patient = dash?.patient || {};
  const latestDocMeta = dash?.documents?.[0]?.verification?.metadata || null;
  const linkRequests = dash?.policy_link_requests || [];
  const extractedPolicies = dash?.extracted_policies || [];
  const polFileRef = useRef(null);
  const [policyFile, setPolicyFile] = useState(null);
  const [lastExtractedPol, setLastExtractedPol] = useState(null);
  const [lastExtractedId, setLastExtractedId] = useState('');
  const [confirmChecked, setConfirmChecked] = useState(false);
  const [confirmForm, setConfirmForm] = useState({
    insurer_name: '',
    plan_name: '',
    policy_number: '',
    uin: '',
    policyholder_name: '',
    sum_insured: 0,
    annual_premium: 0,
    payment_frequency: '',
    deductible: 0,
    copay_pct: 0,
    starts_on: '',
    ends_on: '',
    waiting_period_months: '',
    nominee_name: '',
    nominee_relationship: '',
    is_sample_test_document: false,
  });

  const [form, setForm] = useState({
    dob: '',
    sex: '',
    city: '',
    state: '',
    pin_code: '',
    occupation: '',
    dependents_count: 0,
    annual_budget: 24000,
    nominee_name: '',
    insurance_intent: 'NEW_POLICY',
    declared_conditions_text: '',
  });

  const [linkForm, setLinkForm] = useState({
    insurer_name: '',
    policy_number: '',
    renewal_date: '',
    declared_sum_insured: 1000000,
  });

  useEffect(() => {
    setForm({
      dob: prof.dob || '',
      sex: prof.sex || '',
      city: prof.city || '',
      state: prof.state || '',
      pin_code: prof.pin_code || '',
      occupation: prof.occupation || '',
      dependents_count: prof.dependents_count ?? 0,
      annual_budget: prof.annual_budget || 24000,
      nominee_name: prof.nominee_name || '',
      insurance_intent: prof.insurance_intent || 'NEW_POLICY',
      declared_conditions_text: (prof.declared_conditions || []).join(', '),
    });
  }, [prof.updated_at, patient.user_id]);

  const prefillFromReport = () => {
    if (!latestDocMeta?.age_gender_detected) return;
    const raw = latestDocMeta.age_gender_detected;
    const sexMatch = raw.match(/\b(Male|Female|Other|M|F)\b/i);
    const parsedSex = sexMatch
      ? sexMatch[1].toUpperCase().startsWith('M')
        ? 'Male'
        : sexMatch[1].toUpperCase().startsWith('F')
        ? 'Female'
        : 'Other'
      : form.sex;
    setForm((f) => ({ ...f, sex: parsedSex || f.sex }));
    setNotice(`Pre-filled detected demographic hints (${raw}) from your latest uploaded report. Review and click Save Details.`);
  };

  const saveProfile = async (e) => {
    e.preventDefault();
    const conds = form.declared_conditions_text
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const out = await run(() =>
      request(
        '/api/profile',
        {
          method: 'PUT',
          body: JSON.stringify({
            dob: form.dob,
            sex: form.sex,
            city: form.city,
            state: form.state,
            pin_code: form.pin_code,
            occupation: form.occupation,
            dependents_count: Number(form.dependents_count) || 0,
            annual_budget: Number(form.annual_budget) || 0,
            nominee_name: form.nominee_name,
            insurance_intent: form.insurance_intent,
            declared_conditions: conds,
            onboarding_step: 3,
            onboarding_completed: true,
          }),
        },
        token
      )
    );
    if (out) {
      setNotice('Personal details saved to your account profile.');
    }
  };

  const extractPolicyPdf = async () => {
    if (!policyFile) return;
    const fd = new FormData();
    fd.set('file', policyFile);
    const out = await run(() => request('/api/policy/extract-document', { method: 'POST', body: fd }, token));
    if (out) {
      const ex = out.extracted || {};
      setLastExtractedPol(ex);
      setLastExtractedId(out.extracted_policy_id || '');
      setConfirmChecked(false);
      setConfirmForm({
        insurer_name: ex.insurer_name || '',
        plan_name: ex.plan_name || '',
        policy_number: ex.policy_number || '',
        uin: ex.uin || '',
        policyholder_name: ex.policyholder_name || '',
        sum_insured: ex.sum_insured || 0,
        annual_premium: ex.annual_premium || 0,
        payment_frequency: ex.payment_frequency || '',
        deductible: ex.deductible || 0,
        copay_pct: ex.copay_pct || 0,
        starts_on: ex.starts_on || '',
        ends_on: ex.renewal_date || '',
        waiting_period_months: ex.waiting_period_months ?? '',
        nominee_name: ex.nominee_name || '',
        nominee_relationship: ex.nominee_relationship || '',
        is_sample_test_document: Boolean(ex.is_sample_test_document),
      });
      setLinkForm({
        insurer_name: ex.insurer_name || '',
        policy_number: ex.policy_number || '',
        renewal_date: ex.renewal_date || '',
        declared_sum_insured: ex.sum_insured || 1000000,
      });
      setPolicyFile(null);
      if (polFileRef.current) polFileRef.current.value = '';
      setNotice('Policy details extracted. Review any fields below and click Confirm & Activate Imported Coverage to connect it across InsuraLife.');
    }
  };

  const confirmImportedPolicy = async (e) => {
    e.preventDefault();
    if (!confirmChecked) return;
    const out = await run(() =>
      request(
        '/api/policy/confirm-import',
        {
          method: 'POST',
          body: JSON.stringify({
            extracted_policy_id: lastExtractedId,
            insurer_name: confirmForm.insurer_name,
            plan_name: confirmForm.plan_name,
            policy_number: confirmForm.policy_number,
            uin: confirmForm.uin,
            policyholder_name: confirmForm.policyholder_name,
            insured_members: lastExtractedPol?.insured_members || [],
            sum_insured: Number(confirmForm.sum_insured) || 0,
            annual_premium: Number(confirmForm.annual_premium) || 0,
            payment_frequency: confirmForm.payment_frequency,
            deductible: Number(confirmForm.deductible) || 0,
            copay_pct: Number(confirmForm.copay_pct) || 0,
            starts_on: confirmForm.starts_on,
            ends_on: confirmForm.ends_on,
            waiting_period_months: confirmForm.waiting_period_months === '' ? null : Number(confirmForm.waiting_period_months),
            waiting_periods: lastExtractedPol?.waiting_periods || {},
            exclusions: lastExtractedPol?.exclusions || [],
            nominee_name: confirmForm.nominee_name,
            nominee_relationship: confirmForm.nominee_relationship,
            is_sample_test_document: Boolean(confirmForm.is_sample_test_document),
            customer_confirmed: true,
          }),
        },
        token
      )
    );
    if (out) {
      setNotice(
        `Coverage saved with status ${out.coverage_status.replaceAll('_', ' ')}: ${out.notice}`
      );
    }
  };

  const submitPolicyLink = async (e) => {
    e.preventDefault();
    if (!linkForm.insurer_name.trim() || !linkForm.policy_number.trim()) return;
    const out = await run(() =>
      request(
        '/api/policy/link-request',
        {
          method: 'POST',
          body: JSON.stringify({
            insurer_name: linkForm.insurer_name.trim(),
            policy_number: linkForm.policy_number.trim(),
            renewal_date: linkForm.renewal_date,
            declared_sum_insured: Number(linkForm.declared_sum_insured) || 0,
          }),
        },
        token
      )
    );
    if (out) {
      setLinkForm({ insurer_name: '', policy_number: '', renewal_date: '', declared_sum_insured: 1000000 });
      setNotice(out.notice || 'Existing policy link submitted — status: PENDING_PROVIDER_VERIFICATION.');
    }
  };

  return (
    <>
      <div className="sectionhead">
        <div className="section-icon">
          <User size={21} />
        </div>
        <div>
          <h2>Personal Details &amp; Onboarding Profile</h2>
          <p>
            Manage your customer profile, coverage goal, and budget. No manual diagnostic category selection is needed — uploading
            your lab report lets InsuraLife detect health categories automatically.
          </p>
        </div>
      </div>

      <div className="two-cols">
        <form className="panel" onSubmit={saveProfile}>
          <div className="panelhead">
            <h3>Customer Profile &amp; Coverage Goal</h3>
            <span className={'badge ' + (prof.onboarding_completed ? 'good' : 'warn')}>
              {prof.onboarding_completed ? 'PROFILE SAVED' : 'INCOMPLETE'}
            </span>
          </div>

          <div className="dti-strip" style={{ marginBottom: 12 }}>
            <div>
              <span>Account Name</span>
              <b>{patient.name || '—'}</b>
            </div>
            <div>
              <span>Patient ID</span>
              <b>{patient.id || '—'}</b>
            </div>
            <div>
              <span>Account Stage</span>
              <b>{dash?.lifecycle_stage?.label || 'In progress'}</b>
            </div>
          </div>

          {latestDocMeta?.age_gender_detected && (
            <div className="hint" style={{ marginBottom: 12, justifyContent: 'space-between', alignItems: 'center' }}>
              <span>
                <Sparkles size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                Detected from uploaded report: <b>{latestDocMeta.age_gender_detected}</b>
              </span>
              <button type="button" className="textbtn" onClick={prefillFromReport}>
                Pre-fill Sex
              </button>
            </div>
          )}

          <div className="inline-form">
            <div>
              <label style={{ marginTop: 0 }}>Date of Birth</label>
              <input type="date" value={form.dob} onChange={(e) => setForm({ ...form, dob: e.target.value })} />
            </div>
            <div>
              <label style={{ marginTop: 0 }}>Sex / Gender</label>
              <select value={form.sex} onChange={(e) => setForm({ ...form, sex: e.target.value })}>
                <option value="">Select</option>
                <option value="Female">Female</option>
                <option value="Male">Male</option>
                <option value="Other">Other</option>
              </select>
            </div>
            <div>
              <label style={{ marginTop: 0 }}>City</label>
              <input value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} placeholder="Pune / Mumbai" />
            </div>
            <div>
              <label style={{ marginTop: 0 }}>State</label>
              <input value={form.state} onChange={(e) => setForm({ ...form, state: e.target.value })} placeholder="Maharashtra" />
            </div>
            <div>
              <label style={{ marginTop: 0 }}>PIN Code</label>
              <input value={form.pin_code} onChange={(e) => setForm({ ...form, pin_code: e.target.value })} placeholder="411001" />
            </div>
            <div>
              <label style={{ marginTop: 0 }}>Occupation</label>
              <input value={form.occupation} onChange={(e) => setForm({ ...form, occupation: e.target.value })} placeholder="Software Engineer" />
            </div>
            <div>
              <label style={{ marginTop: 0 }}>Dependents Count</label>
              <input
                type="number"
                min="0"
                max="12"
                value={form.dependents_count}
                onChange={(e) => setForm({ ...form, dependents_count: e.target.value })}
              />
            </div>
            <div>
              <label style={{ marginTop: 0 }}>Annual Health Insurance Budget (₹)</label>
              <input
                type="number"
                min="0"
                step="1000"
                value={form.annual_budget}
                onChange={(e) => setForm({ ...form, annual_budget: e.target.value })}
              />
            </div>
            <div>
              <label style={{ marginTop: 0 }}>Insurance Goal</label>
              <select value={form.insurance_intent} onChange={(e) => setForm({ ...form, insurance_intent: e.target.value })}>
                <option value="NEW_POLICY">Looking for a new policy</option>
                <option value="EXISTING_POLICYHOLDER">Already have an existing policy</option>
                <option value="RENEWAL_REVIEW">Reviewing upcoming renewal</option>
              </select>
            </div>
            <div>
              <label style={{ marginTop: 0 }}>Nominee Name</label>
              <input value={form.nominee_name} onChange={(e) => setForm({ ...form, nominee_name: e.target.value })} placeholder="Nominee full name" />
            </div>
          </div>

          <label>Known Medical Conditions (optional, comma-separated)</label>
          <input
            value={form.declared_conditions_text}
            onChange={(e) => setForm({ ...form, declared_conditions_text: e.target.value })}
            placeholder="e.g., Hypertension, Thyroid (leave blank if none)"
          />

          <div className="btn-row">
            <button type="submit" className="btn" disabled={busy}>
              <CheckCircle2 size={16} /> {busy ? 'Saving…' : 'Save Personal Details'}
            </button>
            <button type="button" className="btn secondary" onClick={() => setView('documents')}>
              <FileSearch2 size={16} /> Next: Upload Medical Report
            </button>
          </div>
        </form>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="panel">
            <div className="panelhead">
              <h3>Do You Already Have Health Insurance?</h3>
              <span className="badge good">AI POLICY EXTRACTION</span>
            </div>
            <p className="small muted">
              Upload your existing policy PDF or DOCX — our Policy Agent automatically extracts insurer, policy number, sum
              insured, premium, renewal date, waiting periods, and exclusions. Issuer authenticity is checked separately and shown
              honestly as <b>Declared — Provider Verification Pending</b> until confirmed.
            </p>
            <label className="dropzone" style={{ marginTop: 10, padding: '16px 12px' }}>
              <UploadCloud size={26} />
              <strong>{policyFile ? policyFile.name : 'Upload Existing Policy Schedule (PDF or DOCX)'}</strong>
              <span>Max 10 MB · Zero manual typing required</span>
              <input
                ref={polFileRef}
                type="file"
                accept=".pdf,.docx"
                onChange={(e) => setPolicyFile(e.target.files?.[0] || null)}
              />
            </label>
            <div className="btn-row">
              <button type="button" className="btn" disabled={!policyFile || busy} onClick={extractPolicyPdf}>
                <FileUp size={16} /> {busy ? 'Extracting Policy…' : 'Auto-Extract Existing Policy'}
              </button>
            </div>

            {dash?.coverage_context && dash.coverage_status && dash.coverage_status !== 'NO_POLICY' && (
              <div className="evidence" style={{ marginTop: 12 }}>
                <div className="panelhead" style={{ marginBottom: 6 }}>
                  <b>Current Connected Coverage</b>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <span className={'badge ' + tag(dash.coverage_status)}>
                      {dash.coverage_status.replaceAll('_', ' ')}
                    </span>
                    {dash.coverage_context.is_sample_test_document && (
                      <span className="badge warn">SAMPLE TEST DOCUMENT</span>
                    )}
                  </div>
                </div>
                {dash.coverage_context.latest_policy_record && (
                  <div className="dti-strip">
                    <div><span>Insurer &amp; Plan</span><b>{dash.coverage_context.latest_policy_record.product_name}</b></div>
                    <div><span>Sum Insured</span><b>{fmt(dash.coverage_context.latest_policy_record.sum_insured)}</b></div>
                    <div><span>Period</span><b>{dash.coverage_context.latest_policy_record.starts_on} – {dash.coverage_context.latest_policy_record.ends_on}</b></div>
                    <div><span>Issuer Auth</span><b>{dash.coverage_context.issuer_authenticated ? 'Insurer Verified' : 'Unverified (Customer Reported)'}</b></div>
                  </div>
                )}
                <p className="small muted" style={{ margin: '6px 0 0' }}>{dash.coverage_context.status_note}</p>
              </div>
            )}

            {lastExtractedPol && (
              <form className="evidence" style={{ marginTop: 12 }} onSubmit={confirmImportedPolicy}>
                <div className="panelhead" style={{ marginBottom: 6 }}>
                  <b>Review &amp; Confirm Extracted Policy</b>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {lastExtractedPol.is_sample_test_document && (
                      <span className="badge warn">TEST SAMPLE · NOT INSURER-ISSUED</span>
                    )}
                    <span className={'badge ' + tag(lastExtractedPol.policyholder_mismatch_detected ? 'POLICYHOLDER_MISMATCH_REVIEW' : lastExtractedPol.verification_status)}>
                      {lastExtractedPol.policyholder_mismatch_detected ? 'POLICYHOLDER MISMATCH' : 'REVIEW & CONFIRM'}
                    </span>
                  </div>
                </div>

                {lastExtractedPol.is_sample_test_document && (
                  <div className="notice" style={{ marginBottom: 10 }}>
                    Sample / fictional test policy detected. You can confirm it to test InsuraLife’s coverage workflows, and it will remain visibly marked as a test document (never insurer-authenticated).
                  </div>
                )}

                {lastExtractedPol.policyholder_mismatch_detected && (
                  <div className="notice error-box" style={{ marginBottom: 10 }}>
                    Policyholder name on the document (<b>{lastExtractedPol.policyholder_name}</b>) does not match your account name (<b>{patient.name}</b>). Confirming a mismatched policy will hold it in <code>NEEDS_REVIEW</code> rather than activating coverage.
                  </div>
                )}

                <div className="grid-form">
                  <div>
                    <label style={{ marginTop: 0 }}>Insurance Company</label>
                    <input value={confirmForm.insurer_name} onChange={(e) => setConfirmForm({ ...confirmForm, insurer_name: e.target.value })} required />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Plan / Product Name</label>
                    <input value={confirmForm.plan_name} onChange={(e) => setConfirmForm({ ...confirmForm, plan_name: e.target.value })} />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Policy Number</label>
                    <input value={confirmForm.policy_number} onChange={(e) => setConfirmForm({ ...confirmForm, policy_number: e.target.value })} />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Policyholder Name</label>
                    <input value={confirmForm.policyholder_name} onChange={(e) => setConfirmForm({ ...confirmForm, policyholder_name: e.target.value })} />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Sum Insured (₹)</label>
                    <input type="number" min="0" value={confirmForm.sum_insured} onChange={(e) => setConfirmForm({ ...confirmForm, sum_insured: e.target.value })} required />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Annual Premium (₹)</label>
                    <input type="number" min="0" value={confirmForm.annual_premium} onChange={(e) => setConfirmForm({ ...confirmForm, annual_premium: e.target.value })} />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Policy Start Date</label>
                    <input type="date" value={confirmForm.starts_on} onChange={(e) => setConfirmForm({ ...confirmForm, starts_on: e.target.value })} required />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Policy Expiry / Renewal Date</label>
                    <input type="date" value={confirmForm.ends_on} onChange={(e) => setConfirmForm({ ...confirmForm, ends_on: e.target.value })} required />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Payment Frequency</label>
                    <input value={confirmForm.payment_frequency} onChange={(e) => setConfirmForm({ ...confirmForm, payment_frequency: e.target.value })} placeholder="Annual / Monthly" />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Deductible (₹)</label>
                    <input type="number" min="0" value={confirmForm.deductible} onChange={(e) => setConfirmForm({ ...confirmForm, deductible: e.target.value })} />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Co-pay (%)</label>
                    <input type="number" min="0" max="80" value={confirmForm.copay_pct} onChange={(e) => setConfirmForm({ ...confirmForm, copay_pct: e.target.value })} />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>PED Waiting Period (months)</label>
                    <input type="number" min="0" max="120" value={confirmForm.waiting_period_months} onChange={(e) => setConfirmForm({ ...confirmForm, waiting_period_months: e.target.value })} />
                  </div>
                  <div>
                    <label style={{ marginTop: 0 }}>Nominee Name</label>
                    <input value={confirmForm.nominee_name} onChange={(e) => setConfirmForm({ ...confirmForm, nominee_name: e.target.value })} />
                  </div>
                </div>

                {lastExtractedPol.insured_members?.length > 0 && (
                  <p className="small muted" style={{ marginTop: 8 }}>
                    <b>Insured Members Detected:</b>{' '}
                    {lastExtractedPol.insured_members.map((m) => `${m.name}${m.relationship ? ` (${m.relationship})` : ''}`).join(', ')}
                  </p>
                )}

                <label style={{ display: 'flex', alignItems: 'flex-start', gap: 8, marginTop: 10, cursor: 'pointer', fontSize: 12.5 }}>
                  <input
                    type="checkbox"
                    style={{ width: 'auto', margin: '2px 0 0' }}
                    checked={confirmChecked}
                    onChange={(e) => setConfirmChecked(e.target.checked)}
                  />
                  <span>
                    I confirm these extracted policy details match my document and want to use them as my customer-reported coverage context across InsuraLife (independent insurer verification remains separate).
                  </span>
                </label>

                <div className="btn-row">
                  <button type="submit" className="btn" disabled={!confirmChecked || busy}>
                    <CheckCircle2 size={16} /> {busy ? 'Confirming…' : 'Confirm & Connect Coverage'}
                  </button>
                </div>
                <p className="small muted" style={{ marginTop: 8 }}>{lastExtractedPol.issuer_verification_note}</p>
              </form>
            )}

            <details style={{ marginTop: 12 }}>
              <summary className="small">Or enter / correct existing policy details manually</summary>
              <form onSubmit={submitPolicyLink} style={{ marginTop: 8 }}>
                <label>Insurer Name</label>
                <input
                  value={linkForm.insurer_name}
                  onChange={(e) => setLinkForm({ ...linkForm, insurer_name: e.target.value })}
                  placeholder="e.g., HDFC ERGO / Star Health / ICICI Lombard"
                  required
                />
                <div className="inline-form" style={{ marginBottom: 0 }}>
                  <div>
                    <label>Policy Number</label>
                    <input
                      value={linkForm.policy_number}
                      onChange={(e) => setLinkForm({ ...linkForm, policy_number: e.target.value })}
                      placeholder="POL-2026-XXXXXX"
                      required
                    />
                  </div>
                  <div>
                    <label>Renewal Date</label>
                    <input
                      type="date"
                      value={linkForm.renewal_date}
                      onChange={(e) => setLinkForm({ ...linkForm, renewal_date: e.target.value })}
                    />
                  </div>
                </div>
                <label>Declared Sum Insured (₹)</label>
                <input
                  type="number"
                  min="0"
                  step="50000"
                  value={linkForm.declared_sum_insured}
                  onChange={(e) => setLinkForm({ ...linkForm, declared_sum_insured: e.target.value })}
                />
                <div className="btn-row">
                  <button type="submit" className="btn secondary" disabled={busy}>
                    <Link2 size={16} /> Submit Manual Policy Link
                  </button>
                </div>
              </form>
            </details>
          </div>

          <div className="panel">
            <div className="panelhead">
              <h3>Extracted &amp; Linked Existing Policies ({linkRequests.length + extractedPolicies.length})</h3>
              <ShieldCheck size={18} />
            </div>
            {!linkRequests.length && !extractedPolicies.length ? (
              <p className="small muted">No existing policy documents extracted or linked yet.</p>
            ) : (
              <>
                {extractedPolicies.map((ep) => (
                  <div key={ep.id} className="review-item">
                    <div className="panelhead" style={{ marginBottom: 4 }}>
                      <b>{ep.extracted?.insurer_name || ep.filename} · {ep.extracted?.policy_number || 'Parsed PDF'}</b>
                      <span className={'badge ' + tag(ep.verification_status)}>DETAILS EXTRACTED · UNVERIFIED</span>
                    </div>
                    <div className="small muted">
                      Sum Insured: {ep.extracted?.sum_insured ? fmt(ep.extracted.sum_insured) : '—'} · Renewal: {ep.extracted?.renewal_date || '—'} · {stamp(ep.created_at)}
                    </div>
                  </div>
                ))}
                {linkRequests.map((lr) => (
                  <div key={lr.id} className="review-item">
                    <div className="panelhead" style={{ marginBottom: 4 }}>
                      <b>
                        {lr.insurer_name} · {lr.policy_number}
                      </b>
                      <span className={'badge ' + tag(lr.status)}>{lr.status.replaceAll('_', ' ')}</span>
                    </div>
                    <div className="small muted">
                      Declared cover: {fmt(lr.declared_sum_insured)} · Renewal: {lr.renewal_date || '—'} · Submitted {stamp(lr.created_at)}
                    </div>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
