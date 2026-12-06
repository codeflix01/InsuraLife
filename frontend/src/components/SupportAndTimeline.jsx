import React, { useEffect, useState } from 'react';
import { Bell, CheckCircle2, HelpCircle, History, PhoneCall, Send, ShieldCheck } from 'lucide-react';
import { request, stamp, tag } from '../api';

function Badge({ children, kind = 'neutral' }) {
  return <span className={'badge ' + kind}>{children}</span>;
}

export function SupportDesk({ token, busy, run, setNotice }) {
  const [phone, setPhone] = useState('');
  const [message, setMessage] = useState('I would like an explanation of my policy decision.');
  const [tickets, setTickets] = useState([]);
  const [selected, setSelected] = useState(null);
  const [reply, setReply] = useState('');

  const loadTickets = async () => {
    try {
      const data = await request('/api/support', {}, token);
      setTickets(data.tickets || []);
    } catch {
      // ignore
    }
  };

  const openTicket = async (id) => {
    try {
      const data = await request(`/api/support/${id}`, {}, token);
      setSelected(data);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadTickets();
  }, [token]);

  const submit = async (e) => {
    e.preventDefault();
    const res = await run(() =>
      request('/api/support', { method: 'POST', body: JSON.stringify({ phone, message }) }, token)
    );
    if (res) {
      setNotice(`Callback requested (ticket ${res.ticket_id.slice(0, 8)} saved; no phone call placed).`);
      setPhone('');
      await loadTickets();
      await openTicket(res.ticket_id);
    }
  };

  const sendReply = async (e) => {
    e.preventDefault();
    if (!selected || !reply.trim()) return;
    await run(() =>
      request(`/api/support/${selected.ticket.id}/messages`, { method: 'POST', body: JSON.stringify({ message: reply }) }, token)
    );
    setReply('');
    await openTicket(selected.ticket.id);
  };

  return (
    <>
      <div className="sectionhead">
        <div className="section-icon">
          <PhoneCall size={21} />
        </div>
        <div>
          <h2>Support, Callback Tickets &amp; Messaging</h2>
          <p>
            Create persisted support tickets and exchange messages with insurer specialists. No outbound phone call is placed
            without a configured telephony provider.
          </p>
        </div>
      </div>

      <div className="two-cols">
        <div className="panel">
          <h3>Request a Callback</h3>
          <form onSubmit={submit}>
            <label>Your contact number</label>
            <input placeholder="+91 9000000000" value={phone} onChange={(e) => setPhone(e.target.value)} required />
            <label>What do you need help with?</label>
            <textarea rows={4} value={message} onChange={(e) => setMessage(e.target.value)} required />
            <button className="btn full" style={{ marginTop: 14 }} type="submit" disabled={busy}>
              <PhoneCall size={16} /> Create Callback Ticket
            </button>
          </form>
          <div className="hint">
            <HelpCircle size={17} />
            Telephony provider status: NOT CONFIGURED. Submitting saves a persisted “Callback requested” ticket — never claims
            “Call connected”.
          </div>
        </div>

        <div className="panel">
          <h3>My Support Tickets ({tickets.length})</h3>
          {!tickets.length ? (
            <p className="muted small">No support tickets raised yet.</p>
          ) : (
            <div className="doclist">
              {tickets.map((t) => (
                <div
                  key={t.id}
                  className="docrow"
                  style={{ cursor: 'pointer' }}
                  onClick={() => openTicket(t.id)}
                >
                  <div className="docicon">
                    <PhoneCall size={18} />
                  </div>
                  <div>
                    <b>
                      Ticket {t.id.slice(0, 8)} · {t.phone}
                    </b>
                    <span>
                      {t.message.slice(0, 70)} · {stamp(t.created_at)}
                    </span>
                  </div>
                  <Badge kind={tag(t.status)}>{t.status}</Badge>
                </div>
              ))}
            </div>
          )}

          {selected && (
            <div className="subbox" style={{ marginTop: 16 }}>
              <div className="panelhead" style={{ marginBottom: 8 }}>
                <b>Thread #{selected.ticket.id.slice(0, 8)}</b>
                <Badge kind={tag(selected.ticket.status)}>{selected.ticket.status}</Badge>
              </div>
              <div className="thread">
                {(selected.messages || []).map((m) => (
                  <div key={m.id} className="thread-msg">
                    <b className="small">{m.sender_role.toUpperCase()}</b>{' '}
                    <span className="small muted">{stamp(m.created_at)}</span>
                    <div>{m.message}</div>
                  </div>
                ))}
              </div>
              <form className="chatinput" style={{ padding: '8px 0 0', borderTop: 0 }} onSubmit={sendReply}>
                <input placeholder="Add follow-up message..." value={reply} onChange={(e) => setReply(e.target.value)} />
                <button className="btn" type="submit" disabled={busy || !reply.trim()}>
                  <Send size={14} /> Send
                </button>
              </form>
            </div>
          )}
        </div>
      </div>
    </>
  );
}

export function TimelineAndNotifications({ token, dash, run }) {
  const [timeline, setTimeline] = useState(null);
  const [traces, setTraces] = useState([]);

  const load = async () => {
    try {
      const [tl, tr] = await Promise.all([
        request('/api/audit/timeline', {}, token),
        request('/api/orchestrator/traces', {}, token),
      ]);
      setTimeline(tl);
      setTraces(tr.traces || []);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    load();
  }, [dash?.notifications?.length]);

  const markRead = async (id) => {
    await run(() => request(`/api/notifications/${id}/read`, { method: 'POST' }, token));
  };

  const markAllRead = async () => {
    await run(() => request('/api/notifications/read-all', { method: 'POST' }, token));
  };

  const notifs = dash?.notifications || [];

  return (
    <>
      <div className="sectionhead">
        <div className="section-icon">
          <History size={21} />
        </div>
        <div>
          <h2>Notifications, Audit Timeline &amp; Orchestration Traces</h2>
          <p>
            Tamper-evident SHA-256 hash-chained decision history, deterministic orchestrator traces, and persisted notifications.
          </p>
        </div>
      </div>

      <div className="two-cols">
        <div className="panel">
          <div className="panelhead">
            <h3>
              <Bell size={17} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              Notifications ({dash?.unread_notifications || 0} unread)
            </h3>
            {dash?.unread_notifications > 0 && (
              <button className="textbtn" onClick={markAllRead}>
                Mark all read
              </button>
            )}
          </div>
          {!notifs.length ? (
            <p className="muted small">No notifications yet.</p>
          ) : (
            notifs.map((n) => (
              <div key={n.id} className={'review-item ' + (n.delivery_status !== 'READ' ? 'unread-row' : '')}>
                <div className="panelhead" style={{ marginBottom: 4 }}>
                  <b>{n.title}</b>
                  <Badge kind={n.delivery_status === 'READ' ? 'neutral' : 'good'}>{n.delivery_status}</Badge>
                </div>
                <p className="small">{n.body}</p>
                <div className="small muted" style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>{stamp(n.created_at)}</span>
                  {n.delivery_status !== 'READ' && (
                    <button className="textbtn" onClick={() => markRead(n.id)}>
                      <CheckCircle2 size={13} /> Mark read
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>

        <div className="panel">
          <div className="panelhead">
            <h3>Tamper-Evident Audit Timeline</h3>
            <Badge kind={timeline?.chain_integrity?.valid ? 'good' : 'warn'}>
              <ShieldCheck size={12} style={{ marginRight: 4 }} />
              {timeline?.chain_integrity?.valid ? 'SHA-256 VERIFIED' : 'PENDING'}
            </Badge>
          </div>
          <div className="audit-scroll">
            {(timeline?.events || []).map((ev) => (
              <div key={ev.id} className="review-item">
                <div className="panelhead" style={{ marginBottom: 2 }}>
                  <b>{ev.action}</b>
                  <span className="small muted">{stamp(ev.created_at)}</span>
                </div>
                <div className="small muted">
                  Actor: {ev.username} ({ev.role}) · Hash: {ev.entry_hash || 'legacy'}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {traces.length > 0 && (
        <div className="panel">
          <h3>Deterministic Agent Orchestration Traces</h3>
          {traces.slice(0, 8).map((tr) => (
            <div key={tr.id} className="review-item">
              <div className="panelhead" style={{ marginBottom: 4 }}>
                <b>{tr.trigger_event}</b>
                <Badge kind={tr.status === 'COMPLETED' ? 'good' : 'warn'}>{tr.status}</Badge>
              </div>
              <div className="tool-pills">
                {(tr.steps || []).map((st, i) => (
                  <span key={i} className="tool-pill">
                    {st.name}: {st.status} ({st.duration_ms}ms)
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
