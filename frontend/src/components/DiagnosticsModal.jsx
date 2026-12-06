import React, { useEffect, useState } from 'react';
import { Cpu, RefreshCw, Server, XCircle } from 'lucide-react';
import { request, stamp, tag } from '../api';

export default function DiagnosticsModal({ token, agentStatus, onClose }) {
  const [connectors, setConnectors] = useState(null);
  const [workflows, setWorkflows] = useState(null);
  const [loading, setLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const [c, w] = await Promise.all([
        request('/api/connectors/status', {}, token),
        request('/api/workflows/runs', {}, token).catch(() => null),
      ]);
      setConnectors(c);
      setWorkflows(w);
    } catch {
      setConnectors({ error: 'Unable to fetch connector diagnostics.' });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="panel" style={{ border: '2px solid #0e746e', marginBottom: 18 }}>
      <div className="panelhead">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Server size={18} />
          <h3>System, Connector &amp; Agent Diagnostics (Developer View)</h3>
        </div>
        <div className="btn-row" style={{ marginTop: 0 }}>
          <button type="button" className="textbtn" onClick={load} disabled={loading}>
            <RefreshCw size={14} /> Refresh
          </button>
          <button type="button" className="textbtn" onClick={onClose}>
            <XCircle size={14} /> Close
          </button>
        </div>
      </div>

      {connectors && (
        <>
          <div className="dti-strip" style={{ marginBottom: 12 }}>
            <div>
              <span>System Mode</span>
              <b>{connectors.mode || 'PUBLIC_DEMO'}</b>
            </div>
            <div>
              <span>Environment</span>
              <b>{connectors.environment || 'demo'}</b>
            </div>
            <div>
              <span>Checked At</span>
              <b>{stamp(connectors.checked_at)}</b>
            </div>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Connector</th>
                  <th>Status</th>
                  <th>Source Version</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {(connectors.connectors || []).map((c) => (
                  <tr key={c.id}>
                    <td><b>{c.name}</b></td>
                    <td>
                      <span className={'badge ' + tag(c.diagnostic_status || c.status)}>
                        {c.diagnostic_status || c.status}
                      </span>
                    </td>
                    <td><code>{c.source_version}</code></td>
                    <td className="small muted">{c.error || c.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {workflows?.workflow_runs?.length > 0 && (
        <div style={{ marginTop: 14 }}>
          <h4 style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
            <Cpu size={16} /> Persisted V6 Durable DocumentAgent Runs ({workflows.workflow_runs.length})
          </h4>
          {workflows.workflow_runs.slice(0, 5).map((run) => (
            <div key={run.id} className="review-item">
              <div className="panelhead" style={{ marginBottom: 2 }}>
                <b>
                  {run.workflow_type} · Scope: {run.assessment_scope || 'PENDING'}
                </b>
                <span className={'badge ' + tag(run.state === 'COMPLETED' ? 'ACTIVE' : 'REQUESTED')}>{run.state}</span>
              </div>
              <div className="small muted">
                Authenticity: {run.authenticity_status || '—'} · Next: {run.next_action || '—'} · {stamp(run.created_at)}
              </div>
              {run.steps?.length > 0 && (
                <div className="small muted" style={{ marginTop: 2 }}>
                  Steps: {run.steps.map((s) => `${s.agent_role} (${s.status})`).join(' → ')}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {agentStatus?.recent_traces?.length > 0 && (
        <div style={{ marginTop: 14 }}>
          <h4 style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
            <Cpu size={16} /> Recent Executed Agent Traces ({agentStatus.recent_traces.length})
          </h4>
          {agentStatus.recent_traces.slice(0, 5).map((tr) => (
            <div key={tr.id} className="review-item">
              <div className="panelhead" style={{ marginBottom: 2 }}>
                <b>{tr.trigger_event}</b>
                <span className={'badge ' + tag(tr.status === 'COMPLETED' ? 'ACTIVE' : 'REQUESTED')}>{tr.status}</span>
              </div>
              <div className="small muted">
                Steps executed: {(tr.steps || []).map((s) => s.name).join(' → ')} · {stamp(tr.created_at)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
