export const fmt = (n) => '₹' + Number(n || 0).toLocaleString('en-IN');
export const compact = (n) => '₹' + (Number(n || 0) / 100000).toFixed(Number(n || 0) % 100000 === 0 ? 0 : 1) + 'L';
export const stamp = (s) =>
  s
    ? new Date(s).toLocaleString('en-IN', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '—';

export const tag = (v) =>
  ({
    SOURCE_VERIFIED: 'good',
    OFFLINE_CHECKS_PASSED: 'good',
    PROVISIONAL_OFFLINE_BASELINE: 'good',
    VERIFIED_ISSUER_BASELINE: 'good',
    PROVISIONAL_BASELINE_READY: 'good',
    PROVISIONAL_PLAN_COMPARISON_READY: 'good',
    PROVISIONAL_REVIEW_RECOMMENDED: 'warn',
    PRELIMINARY_PRECHECK_NO_ACTIVE_POLICY: 'warn',
    DOCUMENT_PACKET_PREPARED: 'good',
    COVERAGE_NOT_ASSESSED_NO_POLICY: 'warn',
    PRECHECK_COMPLETED_WITH_POLICY: 'good',
    UNTRUSTED_REVIEW_REQUIRED: 'bad',
    DEMO_CALL_SIMULATION: 'warn',
    IN_APP_VOICE: 'good',
    QUOTE_NEEDED_NO_LIVE_FEED: 'neutral',
    SHORTLISTED: 'good',
    SAVED: 'good',
    PASSED: 'good',
    ANALYZED: 'good',
    PATIENT_MATCHED: 'good',
    DEPENDENT_AUTHORIZED: 'good',
    SOURCE_UNVERIFIED: 'warn',
    VERIFICATION_UNAVAILABLE: 'neutral',
    CONTENT_RECOGNIZED_AUTHENTICITY_PENDING: 'warn',
    AUTHENTICITY_PENDING: 'warn',
    PARTIAL_CHECKS: 'warn',
    PARTIAL: 'warn',
    PARTIAL_EXTRACTION: 'warn',
    REVIEW_REQUIRED: 'warn',
    PRELIMINARY: 'warn',
    LIMITED: 'warn',
    ENCRYPTED_NEEDS_PASSWORD: 'warn',
    NO_MEDICAL_EVIDENCE: 'warn',
    SANITIZED_WARNING: 'warn',
    SKIPPED_MISSING_DEPENDENCY: 'warn',
    CHECKS_FAILED: 'bad',
    BLOCKED: 'bad',
    SECURITY_BLOCKED: 'bad',
    MALFORMED_FILE: 'bad',
    EMPTY_DOCUMENT: 'bad',
    UNREADABLE: 'bad',
    NOT_POSSIBLE: 'bad',
    CONTRADICTED: 'bad',
    PATIENT_MISMATCH: 'bad',
    PATIENT_UNRESOLVED: 'neutral',
    NOT_PRESENT: 'neutral',
    NOT_APPLICABLE: 'neutral',
    UNRESOLVED_NOTE: 'neutral',
    DECODED_OFFICIAL_ISSUER: 'good',
    UNTRUSTED_DOMAIN_BLOCKED: 'warn',
    DISCOVERY_ONLY: 'neutral',
    NO_POLICY: 'neutral',
    NOT_ASSESSED: 'neutral',
    HIGH: 'warn',
    LOW: 'warn',
    UNIT_AMBIGUOUS: 'neutral',
    PROVISIONAL_PRELIMINARY_SCREENING: 'warn',
    PENDING_PROVIDER_VERIFICATION: 'warn',
    DECLARED_POLICY_NOT_PROVIDER_VERIFIED: 'warn',
    CUSTOMER_PROVIDED_UNVERIFIED: 'warn',
    CUSTOMER_REPORTED_ACTIVE: 'good',
    INSURER_VERIFIED_ACTIVE: 'good',
    NEEDS_REVIEW: 'warn',
    PRELIMINARY_PRECHECK_CUSTOMER_REPORTED_POLICY: 'good',
    PRECHECK_COMPLETED_WITH_CUSTOMER_REPORTED_POLICY: 'good',
    POLICY_EXPIRED_REVIEW_REQUIRED: 'bad',
    POLICY_NEEDS_REVIEW: 'warn',
    'NO MATERIAL ISSUES IDENTIFIED': 'good',
    'NEEDS MORE DOCUMENTS': 'warn',
    'POTENTIAL COVERAGE ISSUE': 'warn',
    'POSSIBLE EXCLUSION / WAITING-PERIOD CONFLICT': 'bad',
    'INSUFFICIENT POLICY INFORMATION': 'neutral',
    CRITICAL: 'bad',
    MEDIUM: 'warn',
    CONFIRMED: 'bad',
    UNCERTAIN: 'warn',
    POTENTIALLY_ADMISSIBLE: 'good',
    POTENTIALLY_EXCLUDED: 'bad',
    UNKNOWN_POLICY_CONFIRMATION: 'warn',
    PARTIAL_SUBLIMIT: 'warn',
    REQUIRED: 'bad',
    RECOMMENDED: 'neutral',
    POLICYHOLDER_MISMATCH_REVIEW: 'bad',
    DETAILS_EXTRACTED: 'good',
    DRAFT_READY_FOR_CUSTOMER_REVIEW: 'good',
    INCOMPLETE_EVIDENCE_DRAFT: 'warn',
    UNAVAILABLE: 'neutral',
    PATIENT_MISMATCH_REVIEW: 'bad',
    MISMATCH: 'bad',
    LIVE: 'good',
    SANDBOX: 'warn',
    UNCONFIGURED: 'neutral',
    ERROR: 'bad',
    NORMAL: 'good',
    SUSPICIOUS: 'bad',
    UNVERIFIABLE: 'warn',
    INVALID_DOCUMENT: 'bad',
    CONFIRMED_INVALID: 'bad',
    VERIFIED_BY_INVESTIGATOR: 'good',
    MORE_INFO_REQUESTED: 'warn',
    PENDING_INVESTIGATION: 'warn',
    SCHEDULE_FOR_RENEWAL: 'warn',
    MAINTAIN: 'neutral',
    BASELINE_ESTABLISHED: 'good',
    AUTO_CHECKS_PASSED: 'good',
    EXCEPTION_REVIEW: 'warn',
    EVIDENCE_FOLLOW_UP: 'warn',
    UNDERWRITER_REVIEW: 'warn',
    ADDITIONAL_EVIDENCE: 'warn',
    OFFERED: 'good',
    ISSUED: 'good',
    CUSTOMER_ACCEPTED: 'good',
    ACCEPTED: 'good',
    ACTIVATION_PENDING: 'good',
    ACTIVE: 'good',
    CUSTOMER_DECLINED: 'neutral',
    DECLINED: 'neutral',
    DENIED_BY_INSURER: 'bad',
    EXPIRED: 'bad',
    APPEAL: 'warn',
    SUBMITTED: 'warn',
    OVERTURNED_TO_REVIEW: 'good',
    UPHELD_ORIGINAL: 'neutral',
    REQUESTED: 'warn',
    IN_PROGRESS: 'warn',
    RESOLVED: 'good',
    CLOSED: 'neutral',
    CONFIGURED_READY: 'good',
    ACTIVE_LOCAL_INDEX: 'good',
    LOCAL_SYNTHETIC: 'warn',
    SYNTHETIC_DEMO_EVENT: 'warn',
    IMPROVED: 'good',
    DETERIORATED: 'bad',
    STILL_OUT_OF_RANGE: 'warn',
    WITHIN_NORMAL_RANGE: 'neutral',
    UNCHANGED: 'neutral',
    NOT_CONFIGURED: 'neutral',
  }[v] || 'neutral');

export function makeIdemKey(prefix = 'op') {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export async function request(path, opts = {}, token = '') {
  const isForm = opts.body instanceof FormData;
  const res = await fetch(path, {
    ...opts,
    headers: {
      ...(isForm ? {} : { 'Content-Type': 'application/json' }),
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(opts.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({ detail: 'Unable to read server response' }));
  if (!res.ok) {
    let message = 'Something went wrong. Please try again.';
    if (typeof data.detail === 'string' && data.detail.trim()) {
      message = data.detail;
    } else if (Array.isArray(data.detail) && data.detail.length > 0) {
      message = data.detail
        .map((item) => {
          const field = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : '';
          if (field === 'username' && item?.type === 'string_pattern_mismatch') {
            return 'Username can only contain letters, numbers, underscores, dots and hyphens.';
          }
          const raw = String(item?.msg || '').replace(/^Value error,\s*/i, '').trim();
          return raw || `Invalid value for ${field || 'input'}.`;
        })
        .join(' ');
    }
    const err = new Error(message);
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  return data;
}
