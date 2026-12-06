import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, CheckCircle2, FileCheck2, HeartPulse, ShieldCheck, UploadCloud } from 'lucide-react';
import { compact, fmt, request } from '../api';

export default function OnboardingProfile({ token, dash, busy, run, setNotice, onDone }) {
  const prof = dash?.profile || {};
  const [stage, setStage] = useState(1);
  const [dob, setDob] = useState(prof.dob || '');
  const [city, setCity] = useState(prof.city || '');
  const [pinCode, setPinCode] = useState(prof.pin_code || '');
  const [hasInsurance, setHasInsurance] = useState(prof.insurance_intent !== 'NEW_POLICY');
  const [existingInsurer, setExistingInsurer] = useState(prof.existing_insurer || '');
  const [renewalDate, setRenewalDate] = useState(prof.existing_renewal_date || '');
  const [monthlyBudget, setMonthlyBudget] = useState(
    prof.annual_budget ? String(Math.round(prof.annual_budget / 12)) : '2000'
  );
  const [dependents, setDependents] = useState(String(prof.dependents_count || 0));
  const [lastUpload, setLastUpload] = useState(null);
  const [plans, setPlans] = useState([]);
  const fileRef = useRef(null);

  const saveProgress = async (nextStage, completed = false) => {
    const payload = {
      dob,
      city,
      pin_code: pinCode,
      insurance_intent: hasInsurance ? 'EXISTING_POLICYHOLDER' : 'NEW_POLICY',
      existing_insurer: hasInsurance ? existingInsurer : '',
      existing_renewal_date: hasInsurance ? renewalDate : '',
      annual_budget: (Number(monthlyBudget) || 2000) * 12,
      dependents_count: Number(dependents) || 0,
      onboarding_step: nextStage,
      onboarding_completed: completed,
    };
    const res = await run(() => request('/api/profile', { method: 'PUT', body: JSON.stringify(payload) }, token));
    if (res) {
      if (completed) {
        setNotice('Your profile is ready.');
        if (onDone) onDone();
      } else {
        setStage(nextStage);
      }
    }
  };

  useEffect(() => {
    if (stage === 3) {
      request(`/api/policy/compare?monthly_budget=${encodeURIComponent(monthlyBudget || 2000)}`, {}, token)
        .then((d) => setPlans((d.options || []).slice(0, 3)))
        .catch(() => {});
    }
  }, [stage, monthlyBudget]);

  const handleFileUpload = async (file) => {
    if (!file) return;
    const out = await run(async () => {
      const form = new FormData();
      form.set('purpose', 'baseline');
      form.set('file', file);
      return await request('/api/reports/upload', { method: 'POST', body: form }, token);
    });
    if (out) {
      setLastUpload(out);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const readiness = dash?.baseline_readiness;
  const stages = [
    [1, 'About You'],
    [2, 'Your Health'],
    [3, 'Your Coverage'],
  ];

  return (
    <div className="guided-wrap">
      <div className="stepper">
        {stages.map(([num, label]) => (
          <div key={num} className={'stepper-item ' + (stage === num ? 'active' : stage > num ? 'done' : '')}>
            <span className="stepper-dot">{stage > num ? '✓' : num}</span>
            <span>{label}</span>
          </div>
        ))}
      </div>

      {stage === 1 && (
        <div className="panel card-calm">
          <div className="kicker">STEP 1 OF 3 · ABOUT YOU</div>
          <h2>Tell us a little about yourself</h2>
          <p className="muted">We use these basics to personalize your health summary and coverage options.</p>

          <div className="form-grid-2">
            <div>
              <label>Date of Birth</label>
              <input type="date" value={dob} onChange={(e) => setDob(e.target.value)} />
            </div>
            <div>
              <label>City</label>
              <input placeholder="e.g., Pune, Mumbai, Bengaluru" value={city} onChange={(e) => setCity(e.target.value)} />
            </div>
          </div>

          <label>PIN Code</label>
          <input placeholder="e.g., 411001" value={pinCode} onChange={(e) => setPinCode(e.target.value)} style={{ maxWidth: 220 }} />

          <label>Do you already have health insurance?</label>
          <div className="choice-grid">
            <button
              type="button"
              className={'choice-card ' + (!hasInsurance ? 'selected' : '')}
              onClick={() => setHasInsurance(false)}
            >
              <ShieldCheck size={20} />
              <b>No, I'm looking for a new plan</b>
              <span>Compare options tailored to your health and budget</span>
            </button>
            <button
              type="button"
              className={'choice-card ' + (hasInsurance ? 'selected' : '')}
              onClick={() => setHasInsurance(true)}
            >
              <HeartPulse size={20} />
              <b>Yes, I have an existing policy</b>
              <span>Track health changes and review coverage before renewal</span>
            </button>
          </div>

          {hasInsurance && (
            <div className="form-grid-2" style={{ marginTop: 10 }}>
              <div>
                <label>Current Insurer (optional)</label>
                <input placeholder="e.g., HDFC ERGO, Star Health" value={existingInsurer} onChange={(e) => setExistingInsurer(e.target.value)} />
              </div>
              <div>
                <label>Next Renewal Date (optional)</label>
                <input type="date" value={renewalDate} onChange={(e) => setRenewalDate(e.target.value)} />
              </div>
            </div>
          )}

          <div className="step-actions">
            <span className="small muted">Saved automatically when you continue</span>
            <button className="btn btn-lg" disabled={busy} onClick={() => saveProgress(2, false)}>
              Continue <ArrowRight size={16} />
            </button>
          </div>
        </div>
      )}

      {stage === 2 && (
        <div className="panel card-calm">
          <div className="kicker">STEP 2 OF 3 · YOUR HEALTH</div>
          <h2>Upload your recent medical reports</h2>
          <p className="muted">
            Just upload any lab PDF or clear photo you already have. Our AI automatically detects your test results—you don't
            need to choose categories manually.
          </p>

          <label className="dropzone dropzone-calm">
            <UploadCloud size={36} />
            <strong>{busy ? 'Reading your report…' : 'Drop a lab report PDF, Word file, or photo here'}</strong>
            <span>One comprehensive lab report often covers multiple health areas at once</span>
            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.docx,.jpg,.jpeg,.png"
              disabled={busy}
              onChange={(e) => handleFileUpload(e.target.files?.[0])}
            />
          </label>

          {lastUpload?.verification?.customer_summary && (
            <div className="calm-callout">
              <CheckCircle2 size={20} />
              <div>
                <b>{lastUpload.verification.customer_summary.headline}</b>
                <p className="small" style={{ margin: '4px 0 0' }}>
                  {lastUpload.verification.customer_summary.friendly_message}
                </p>
              </div>
            </div>
          )}

          {dash?.documents?.length > 0 && (
            <div className="subbox" style={{ marginTop: 14 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <FileCheck2 size={17} color="#0b988d" />
                <b>
                  {dash.documents.length} report(s) uploaded · {readiness?.categories_satisfied_count || 0} health areas
                  automatically recognized
                </b>
              </div>
              {readiness?.missing_categories?.length > 0 && (
                <p className="small muted" style={{ margin: '6px 0 0' }}>
                  Optional: uploading a report with{' '}
                  {readiness.missing_categories
                    .slice(0, 2)
                    .map((c) => c.toLowerCase().replaceAll('_', ' '))
                    .join(' or ')}{' '}
                  can make your baseline even more complete. You can also add this later.
                </p>
              )}
            </div>
          )}

          <div className="step-actions">
            <button className="btn secondary" onClick={() => setStage(1)}>
              <ArrowLeft size={15} /> Back
            </button>
            <button className="btn btn-lg" disabled={busy} onClick={() => saveProgress(3, false)}>
              Continue <ArrowRight size={16} />
            </button>
          </div>
        </div>
      )}

      {stage === 3 && (
        <div className="panel card-calm">
          <div className="kicker">STEP 3 OF 3 · YOUR COVERAGE</div>
          <h2>Set your comfort budget</h2>
          <p className="muted">Tell us roughly what feels comfortable per month so we can highlight relevant plans.</p>

          <div className="form-grid-2">
            <div>
              <label>Monthly Budget (₹)</label>
              <input
                type="number"
                min="500"
                max="100000"
                step="250"
                value={monthlyBudget}
                onChange={(e) => setMonthlyBudget(e.target.value)}
              />
            </div>
            <div>
              <label>Additional Family Members to Cover</label>
              <input type="number" min="0" max="10" value={dependents} onChange={(e) => setDependents(e.target.value)} />
            </div>
          </div>

          {plans.length > 0 && (
            <div style={{ marginTop: 20 }}>
              <h3 style={{ marginBottom: 10 }}>Illustrative plans near your budget</h3>
              <div className="plan-grid">
                {plans.map((p) => (
                  <div key={p.product_code} className="plan-card-mini">
                    <b>{p.name}</b>
                    <div className="plan-cover">{compact(p.sum_insured)} cover</div>
                    <div className="small muted">{fmt(p.monthly_cost)} / month (illustrative)</div>
                  </div>
                ))}
              </div>
              <p className="small muted" style={{ marginTop: 10 }}>
                Note: Live licensed insurer quotes are not connected yet. Final premiums depend on an authorized insurer offer.
              </p>
            </div>
          )}

          <div className="step-actions">
            <button className="btn secondary" onClick={() => setStage(2)}>
              <ArrowLeft size={15} /> Back
            </button>
            <button className="btn btn-lg" disabled={busy} onClick={() => saveProgress(3, true)}>
              Finish Setup <CheckCircle2 size={16} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
