import React, { useEffect, useRef, useState } from 'react';
import {
  ArrowRight,
  Bot,
  Brain,
  CheckCircle2,
  ExternalLink,
  FileUp,
  Headphones,
  MessageSquarePlus,
  Mic,
  MicOff,
  PhoneCall,
  Plus,
  RefreshCw,
  Square,
  Trash2,
  Volume2,
} from 'lucide-react';
import { request, stamp, makeIdemKey } from '../api';
import { SupportDesk } from './SupportAndTimeline';

const ALLOWED_LINK_HOSTS = new Set([
  'www.hdfcergo.com',
  'hdfcergo.com',
  'www.nivabupa.com',
  'nivabupa.com',
  'www.careinsurance.com',
  'careinsurance.com',
  'www.starhealth.in',
  'starhealth.in',
  'www.adityabirlacapital.com',
  'adityabirlacapital.com',
  'www.adityabirlahealthinsurance.com',
  'adityabirlahealthinsurance.com',
  'www.icicilombard.com',
  'icicilombard.com',
  'www.tataaig.com',
  'tataaig.com',
  'www.manipalcigna.com',
  'manipalcigna.com',
  'financialservices.gov.in',
  'irdai.gov.in',
  'bimabharosa.irdai.gov.in',
  'www.meity.gov.in',
]);

function renderInlineWithSafeLinks(text) {
  const parts = String(text || '').split(/(https:\/\/[^\s)]+)/g);
  return parts.map((seg, idx) => {
    if (seg.startsWith('https://')) {
      const cleanUrl = seg.replace(/[.,;:]+$/, '');
      const trailing = seg.slice(cleanUrl.length);
      try {
        const parsed = new URL(cleanUrl);
        if (ALLOWED_LINK_HOSTS.has(parsed.hostname.toLowerCase())) {
          return (
            <React.Fragment key={idx}>
              <a href={cleanUrl} target="_blank" rel="noopener noreferrer" className="chat-link">
                {parsed.hostname}
              </a>
              {trailing}
            </React.Fragment>
          );
        }
      } catch {}
    }
    return <React.Fragment key={idx}>{seg}</React.Fragment>;
  });
}

function FormattedMessage({ text }) {
  const blocks = String(text || '')
    .split(/\n{2,}/)
    .map((b) => b.trim())
    .filter(Boolean);

  return (
    <div className="chat-prose">
      {blocks.map((block, bIdx) => {
        const lines = block.split('\n').map((l) => l.trim()).filter(Boolean);
        const bulletLines = lines.filter((l) => /^([•\-*]|\d+\.)\s+/.test(l));
        if (bulletLines.length > 0 && bulletLines.length === lines.length) {
          return (
            <ul key={bIdx}>
              {lines.map((ln, lIdx) => (
                <li key={lIdx}>{renderInlineWithSafeLinks(ln.replace(/^([•\-*]|\d+\.)\s+/, ''))}</li>
              ))}
            </ul>
          );
        }
        if (bulletLines.length > 0) {
          const intro = lines.filter((l) => !/^([•\-*]|\d+\.)\s+/.test(l));
          return (
            <React.Fragment key={bIdx}>
              {intro.map((ln, iIdx) => (
                <p key={`p-${iIdx}`}>{renderInlineWithSafeLinks(ln)}</p>
              ))}
              <ul>
                {bulletLines.map((ln, lIdx) => (
                  <li key={`li-${lIdx}`}>{renderInlineWithSafeLinks(ln.replace(/^([•\-*]|\d+\.)\s+/, ''))}</li>
                ))}
              </ul>
            </React.Fragment>
          );
        }
        return <p key={bIdx}>{renderInlineWithSafeLinks(lines.join(' '))}</p>;
      })}
    </div>
  );
}

export default function InsuraAI({ token, busy, run, setNotice, onStateChanged, initialPrompt = '' }) {
  const [sub, setSub] = useState('chat');
  const [conversations, setConversations] = useState([]);
  const [activeConvId, setActiveConvId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState(initialPrompt);
  const [language, setLanguage] = useState('en');
  const [thinking, setThinking] = useState(false);
  const [lastFailedPrompt, setLastFailedPrompt] = useState('');
  const [pendingAction, setPendingAction] = useState(null);
  const [listening, setListening] = useState(false);
  const [voiceDraft, setVoiceDraft] = useState('');
  const [voiceStatus, setVoiceStatus] = useState('');
  const [speaking, setSpeaking] = useState(false);
  const [expandedMore, setExpandedMore] = useState({});

  // Per-user consented memory facts
  const [memoryFacts, setMemoryFacts] = useState([]);
  const [memKey, setMemKey] = useState('');
  const [memVal, setMemVal] = useState('');
  const [memBusy, setMemBusy] = useState(false);

  // Talk to InsuraLife (In-App Voice & Demo Call Simulation)
  const [callMode, setCallMode] = useState('DEMO_CALL_SIMULATION');
  const [callUtterance, setCallUtterance] = useState('');
  const [callEscalate, setCallEscalate] = useState(false);
  const [callPhone, setCallPhone] = useState('+91 98200 12345');
  const [callBusy, setCallBusy] = useState(false);
  const [activeCallResult, setActiveCallResult] = useState(null);
  const [callSessions, setCallSessions] = useState([]);

  const recRef = useRef(null);
  const pdfInputRef = useRef(null);
  const scroll = useRef(null);

  const loadConversations = async () => {
    try {
      const data = await request('/api/chat/conversations', {}, token);
      setConversations(data.conversations || []);
      if (!activeConvId && data.conversations?.length) {
        await openConversation(data.conversations[0].id);
      }
    } catch {}
  };

  const loadMemory = async () => {
    try {
      const data = await request('/api/memory', {}, token);
      setMemoryFacts(data.facts || []);
    } catch {}
  };

  const loadCallSessions = async () => {
    try {
      const data = await request('/api/voice/call-sessions', {}, token);
      setCallSessions(data.sessions || []);
    } catch {}
  };

  const openConversation = async (convId) => {
    try {
      const data = await request(`/api/chat/conversations/${convId}`, {}, token);
      setActiveConvId(convId);
      setMessages(data.messages || []);
      setPendingAction(null);
    } catch {}
  };

  useEffect(() => {
    loadConversations();
    loadMemory();
    loadCallSessions();
    return () => {
      try {
        recRef.current?.stop();
        window.speechSynthesis?.cancel();
      } catch {}
    };
  }, [token]);

  useEffect(() => {
    scroll.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, thinking]);

  const startNewChat = () => {
    setActiveConvId(null);
    setMessages([]);
    setPendingAction(null);
    setLastFailedPrompt('');
  };

  const deleteConv = async (convId, e) => {
    e.stopPropagation();
    await request(`/api/chat/conversations/${convId}`, { method: 'DELETE' }, token);
    if (activeConvId === convId) startNewChat();
    loadConversations();
  };

  const saveMemoryFact = async (e) => {
    e.preventDefault();
    if (!memKey.trim() || !memVal.trim()) return;
    setMemBusy(true);
    try {
      const res = await request(
        '/api/memory',
        {
          method: 'POST',
          body: JSON.stringify({ fact_key: memKey.trim(), fact_value: memVal.trim(), consent_retained: true }),
        },
        token
      );
      setMemoryFacts(res.facts || []);
      setMemKey('');
      setMemVal('');
      if (setNotice) setNotice('Preference saved to your InsuraBot memory.');
      if (onStateChanged) onStateChanged();
    } catch (err) {
      setVoiceStatus('Could not save memory: ' + err.message);
    } finally {
      setMemBusy(false);
    }
  };

  const deleteMemoryFact = async (factKey) => {
    try {
      await request(`/api/memory/${encodeURIComponent(factKey)}`, { method: 'DELETE' }, token);
      setMemoryFacts((prev) => prev.filter((f) => f.fact_key !== factKey));
      if (onStateChanged) onStateChanged();
    } catch {}
  };

  const ask = async (msg = input, confirmAction = null) => {
    const q = (msg || '').trim();
    if (q.length < 1) return;
    setInput('');
    setVoiceDraft('');
    setPendingAction(null);
    setLastFailedPrompt('');
    setMessages((m) => [...m, { role: 'user', content: q }, { role: 'assistant', content: '', streaming: true }]);
    setThinking(true);

    try {
      const res = await fetch('/api/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
          ...(confirmAction ? { 'Idempotency-Key': makeIdemKey('ai-act') } : {}),
        },
        body: JSON.stringify({
          question: q,
          conversation_id: activeConvId,
          confirm_action: confirmAction,
          language,
        }),
      });
      if (!res.ok) {
        const errObj = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
        throw new Error(typeof errObj.detail === 'string' ? errObj.detail : JSON.stringify(errObj.detail));
      }

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      let finalPayload = null;
      let streamedText = '';

      if (reader) {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const frames = buf.split('\n\n');
          buf = frames.pop() || '';
          for (const frame of frames) {
            const line = frame.trim();
            if (!line.startsWith('data:')) continue;
            try {
              const evt = JSON.parse(line.slice(5).trim());
              if (evt.type === 'token') {
                streamedText += evt.text;
                setMessages((prev) => {
                  const copy = [...prev];
                  copy[copy.length - 1] = { role: 'assistant', content: streamedText, streaming: true };
                  return copy;
                });
              } else if (evt.type === 'done') {
                finalPayload = evt.payload;
              }
            } catch {}
          }
        }
      }

      if (finalPayload) {
        setActiveConvId(finalPayload.conversation_id);
        setMessages((prev) => {
          const copy = [...prev];
          copy[copy.length - 1] = {
            role: 'assistant',
            content: finalPayload.answer,
            more_details: finalPayload.more_details || null,
            sources: finalPayload.sources || [],
          };
          return copy;
        });
        if (finalPayload.proposed_action) {
          setPendingAction({ question: q, ...finalPayload.proposed_action });
        }
        if (finalPayload.executed_action && onStateChanged) onStateChanged();
        loadConversations();
      }
    } catch (e) {
      setLastFailedPrompt(q);
      setMessages((prev) => {
        const copy = [...prev];
        copy[copy.length - 1] = {
          role: 'assistant',
          content: 'Unable to connect right now: ' + e.message,
          error: true,
        };
        return copy;
      });
    } finally {
      setThinking(false);
    }
  };

  const runVoiceCallTurn = async (promptOverride = null) => {
    const utt = (promptOverride ?? callUtterance).trim();
    if (utt.length < 2) return;
    setCallBusy(true);
    setVoiceStatus('');
    try {
      const res = await request(
        '/api/voice/call-session',
        {
          method: 'POST',
          body: JSON.stringify({
            mode: callMode,
            utterance: utt,
            language,
            confirm_escalation: callEscalate,
            phone: callEscalate ? callPhone : '',
          }),
        },
        token
      );
      setActiveCallResult(res);
      setCallUtterance('');
      setCallEscalate(false);
      await loadCallSessions();
      if (res.support_ticket_id && setNotice) {
        setNotice(`Escalation callback ticket ${res.support_ticket_id.slice(0, 8)} created (no outbound phone call placed).`);
      }
      if (onStateChanged) onStateChanged();
    } catch (e) {
      setVoiceStatus('Voice session error: ' + e.message);
    } finally {
      setCallBusy(false);
    }
  };

  const uploadPdfInChat = async (file) => {
    if (!file) return;
    setThinking(true);
    try {
      const form = new FormData();
      form.set('purpose', 'baseline');
      form.set('file', file);
      await request('/api/reports/upload', { method: 'POST', body: form }, token);
      if (onStateChanged) onStateChanged();
      await ask(`Why is my report pending and what did you read from ${file.name}?`);
    } catch (e) {
      setMessages((m) => [...m, { role: 'assistant', content: 'Could not upload file: ' + e.message, error: true }]);
    } finally {
      setThinking(false);
      if (pdfInputRef.current) pdfInputRef.current.value = '';
    }
  };

  const startVoiceInput = async (target = 'chat') => {
    setVoiceStatus('');
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      setVoiceStatus('Browser SpeechRecognition is unavailable here. Type your spoken question or use Demo Call Simulation.');
      return;
    }
    try {
      if (navigator.mediaDevices?.getUserMedia) {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        stream.getTracks().forEach((t) => t.stop());
      }
    } catch {
      setVoiceStatus('Microphone access was blocked or no microphone is available. Type your question below.');
      return;
    }
    const langMap = { en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN' };
    const rec = new SpeechRec();
    recRef.current = rec;
    rec.lang = langMap[language] || 'en-IN';
    rec.interimResults = true;
    rec.onstart = () => {
      setListening(true);
      setVoiceStatus('Listening… click Stop when finished.');
    };
    rec.onresult = (evt) => {
      const transcript = Array.from(evt.results)
        .map((r) => r[0]?.transcript || '')
        .join(' ')
        .trim();
      if (target === 'voice') setCallUtterance(transcript);
      else setVoiceDraft(transcript);
    };
    rec.onerror = (evt) => {
      setListening(false);
      setVoiceStatus(`Voice capture could not complete (${evt.error}). Type your prompt below.`);
    };
    rec.onend = () => setListening(false);
    rec.start();
  };

  const stopVoiceInput = () => {
    try {
      recRef.current?.stop();
    } catch {}
    setListening(false);
  };

  const speakText = (text) => {
    if (!window.speechSynthesis) {
      setVoiceStatus('Voice playback (Web Speech Synthesis) is not supported in this browser.');
      return;
    }
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(text.slice(0, 600));
    utt.lang = { en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN' }[language] || 'en-IN';
    utt.onstart = () => setSpeaking(true);
    utt.onend = () => setSpeaking(false);
    utt.onerror = () => setSpeaking(false);
    window.speechSynthesis.speak(utt);
  };

  const quickChips = [
    'How can I buy a new health insurance policy?',
    'Compare HDFC ERGO vs Niva Bupa',
    'Estimate a ₹12 lakh hospital bill',
    'What is the GST rate on health insurance?',
    'What should I do next?',
    'How do I file a claim?',
  ];

  const voiceQuickPrompts = [
    'My claim is pending. What do I do?',
    'Explain my baseline and DTI score',
    'Estimate a ₹12 lakh hospital bill',
    'What is the GST on individual health insurance?',
  ];

  return (
    <div className="stack-lg">
      <div className="segmented-bar">
        <button className={sub === 'chat' ? 'active' : ''} onClick={() => setSub('chat')}>
          <Bot size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
          Ask InsuraBot
        </button>
        <button className={sub === 'voice' ? 'active' : ''} onClick={() => setSub('voice')}>
          <Headphones size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
          Talk to InsuraLife
        </button>
        <button className={sub === 'support' ? 'active' : ''} onClick={() => setSub('support')}>
          <PhoneCall size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
          Human Support &amp; Callbacks
        </button>
      </div>

      {sub === 'chat' && (
        <div className="chat-2col">
          <div className="stack-lg" style={{ gap: 14 }}>
            <div className="panel chat-sidebar">
              <div className="panelhead" style={{ marginBottom: 10 }}>
                <h3 style={{ margin: 0 }}>Recent Chats</h3>
                <button className="textbtn" onClick={startNewChat} title="New chat">
                  <MessageSquarePlus size={17} />
                </button>
              </div>
              {!conversations.length ? (
                <p className="small muted">Your conversations are saved automatically.</p>
              ) : (
                <div className="conv-list">
                  {conversations.map((c) => (
                    <div
                      key={c.id}
                      className={'conv-item ' + (activeConvId === c.id ? 'active' : '')}
                      onClick={() => openConversation(c.id)}
                    >
                      <div>
                        <b>{c.title}</b>
                        <span>{stamp(c.updated_at)}</span>
                      </div>
                      <button className="icon-del" onClick={(e) => deleteConv(c.id, e)} title="Delete">
                        <Trash2 size={14} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Customer-Controlled InsuraBot Memory */}
            <div className="panel chat-sidebar">
              <div className="panelhead" style={{ marginBottom: 8 }}>
                <h3 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Brain size={16} /> My Memory ({memoryFacts.length})
                </h3>
              </div>
              <p className="small muted" style={{ marginBottom: 8 }}>
                Inspect, save, or delete preferences InsuraBot remembers across sessions.
              </p>
              {memoryFacts.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 10 }}>
                  {memoryFacts.map((f) => (
                    <div
                      key={f.fact_key}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        padding: '6px 8px',
                        borderRadius: 8,
                        background: '#f8fafc',
                        border: '1px solid #e2e8f0',
                        fontSize: 12,
                      }}
                    >
                      <div>
                        <b>{f.fact_key}:</b> {f.fact_value}
                      </div>
                      <button className="icon-del" onClick={() => deleteMemoryFact(f.fact_key)} title="Forget">
                        <Trash2 size={13} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
              <form onSubmit={saveMemoryFact} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <input
                  placeholder="Key (e.g. preferred_city)"
                  value={memKey}
                  onChange={(e) => setMemKey(e.target.value)}
                  style={{ fontSize: 12, padding: '6px 8px' }}
                />
                <input
                  placeholder="Value (e.g. Pune)"
                  value={memVal}
                  onChange={(e) => setMemVal(e.target.value)}
                  style={{ fontSize: 12, padding: '6px 8px' }}
                />
                <button className="btn secondary" type="submit" disabled={memBusy || !memKey.trim() || !memVal.trim()} style={{ fontSize: 12, padding: '6px 10px' }}>
                  <Plus size={13} /> Remember Preference
                </button>
              </form>
            </div>
          </div>

          <div className="panel chatpanel">
            <div className="chattop">
              <span className="bot-icon">
                <Bot size={22} />
              </span>
              <div>
                <b>InsuraBot</b>
                <p className="small muted">Grounded in your reports, India rules &amp; deterministic tools</p>
              </div>
              <select
                aria-label="Language"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                style={{ width: 'auto', padding: '6px 10px', marginLeft: 'auto', fontSize: 12 }}
              >
                <option value="en">English</option>
                <option value="hi">हिन्दी</option>
                <option value="mr">मराठी</option>
              </select>
            </div>

            <div className="messages">
              {messages.length === 0 && (
                <div className="chat-welcome">
                  <p style={{ marginBottom: 12 }}>
                    <b>Hi! How can I help with your reports, Indian policies, GST rules, or hospital bill estimates?</b>
                  </p>
                  <div className="chip-grid">
                    {quickChips.map((q) => (
                      <button key={q} className="chip-btn" onClick={() => ask(q)}>
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((m, i) => (
                <div key={i} className={'bubble ' + m.role}>
                  {m.streaming && !m.content ? (
                    <div>Thinking…</div>
                  ) : (
                    <FormattedMessage text={m.content} />
                  )}

                  {m.role === 'assistant' && !m.streaming && m.more_details && (
                    <div style={{ marginTop: 8 }}>
                      <button
                        type="button"
                        className="textbtn"
                        onClick={() => setExpandedMore((prev) => ({ ...prev, [i]: !prev[i] }))}
                      >
                        {expandedMore[i] ? 'Show less' : 'Explain more'}
                      </button>
                      {expandedMore[i] && (
                        <div className="more-details-box">
                          <FormattedMessage text={m.more_details} />
                        </div>
                      )}
                    </div>
                  )}

                  {m.role === 'assistant' && !m.streaming && m.sources?.length > 0 && (
                    <details className="sources-drawer">
                      <summary>Sources and policy documents ({m.sources.length})</summary>
                      <div className="sources-list">
                        {m.sources.map((src, sIdx) => (
                          <div key={sIdx} className="source-item">
                            <div className="source-item-head">
                              <b>{src.title || 'Policy Reference'}</b>
                              <span className="small muted">
                                {src.source_type || 'Reference'}
                                {src.as_of ? ` · ${src.as_of}` : ''}
                              </span>
                            </div>
                            {src.excerpt && (
                              <p className="small muted" style={{ margin: '4px 0 0' }}>
                                {src.excerpt}
                              </p>
                            )}
                            {src.source_url && (
                              <a
                                href={src.source_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="textbtn"
                                style={{ display: 'inline-flex', alignItems: 'center', gap: 4, marginTop: 4 }}
                              >
                                Visit official source <ExternalLink size={11} />
                              </a>
                            )}
                          </div>
                        ))}
                      </div>
                    </details>
                  )}

                  {m.role === 'assistant' && !m.streaming && (
                    <div className="msg-meta">
                      <span>{m.sources?.length ? `${m.sources.length} source(s) available` : 'Personal guidance'}</span>
                      <div style={{ display: 'flex', gap: 10 }}>
                        {m.error && lastFailedPrompt && (
                          <button className="textbtn" onClick={() => ask(lastFailedPrompt)}>
                            <RefreshCw size={12} /> Retry
                          </button>
                        )}
                        {speaking ? (
                          <button className="textbtn" onClick={() => { window.speechSynthesis?.cancel(); setSpeaking(false); }}>
                            <Square size={12} /> Stop
                          </button>
                        ) : (
                          <button className="textbtn" onClick={() => speakText(m.content)}>
                            <Volume2 size={13} /> Listen
                          </button>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              ))}

              {pendingAction && (
                <div className="confirm-card">
                  <b>Confirm Action</b>
                  <p className="small">{pendingAction.summary}</p>
                  <div className="btn-row">
                    <button
                      className="btn"
                      disabled={thinking}
                      onClick={() =>
                        ask(pendingAction.question, {
                          action_type: pendingAction.action_type,
                          payload: pendingAction.suggested_payload,
                        })
                      }
                    >
                      <CheckCircle2 size={15} /> Confirm
                    </button>
                    <button className="btn secondary" onClick={() => setPendingAction(null)}>
                      Cancel
                    </button>
                  </div>
                </div>
              )}
              <div ref={scroll} />
            </div>

            {voiceDraft && (
              <div className="confirm-card" style={{ margin: '0 14px 8px' }}>
                <div className="small">
                  <b>Heard:</b> “{voiceDraft}”
                </div>
                <div className="btn-row" style={{ marginTop: 6 }}>
                  <button className="btn" onClick={() => ask(voiceDraft)}>
                    Send
                  </button>
                  <button className="btn secondary" onClick={() => { setInput(voiceDraft); setVoiceDraft(''); }}>
                    Edit
                  </button>
                  <button className="btn secondary" onClick={() => setVoiceDraft('')}>
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {voiceStatus && (
              <div className="small muted" style={{ padding: '4px 16px' }}>
                {voiceStatus}
              </div>
            )}

            <form
              className="chatinput"
              onSubmit={(e) => {
                e.preventDefault();
                ask();
              }}
            >
              <input
                ref={pdfInputRef}
                type="file"
                accept=".pdf,.docx,.png,.jpg,.jpeg"
                style={{ display: 'none' }}
                onChange={(e) => uploadPdfInChat(e.target.files?.[0])}
              />
              <button
                type="button"
                className="btn secondary"
                onClick={() => pdfInputRef.current?.click()}
                disabled={thinking}
                title="Upload a medical report"
              >
                <FileUp size={16} />
              </button>
              {listening ? (
                <button type="button" className="btn" onClick={stopVoiceInput} title="Stop voice">
                  <MicOff size={16} />
                </button>
              ) : (
                <button type="button" className="btn secondary" onClick={() => startVoiceInput('chat')} title="Voice input">
                  <Mic size={16} />
                </button>
              )}
              <input
                placeholder="Ask anything — e.g., 'Estimate a ₹12 lakh hospital bill' or 'What should I do next?'"
                value={input}
                onChange={(e) => setInput(e.target.value)}
              />
              <button className="btn" type="submit" disabled={thinking || input.trim().length < 1}>
                Send <ArrowRight size={15} />
              </button>
            </form>
          </div>
        </div>
      )}

      {sub === 'voice' && (
        <div className="stack-lg">
          <div className="panel">
            <div className="panelhead" style={{ flexWrap: 'wrap', gap: 10 }}>
              <div>
                <h3 style={{ marginBottom: 4 }}>Talk to InsuraLife — In-App Voice &amp; Demo Call Simulation</h3>
                <p className="small muted">
                  Real browser speech recognition &amp; playback plus an interactive AI call simulator connected to your actual InsuraLife backend records.
                </p>
              </div>
              <span className={callMode === 'DEMO_CALL_SIMULATION' ? 'badge warn' : 'badge good'}>
                {callMode === 'DEMO_CALL_SIMULATION'
                  ? 'DEMO CALL SIMULATION — NO ACTUAL PHONE CONNECTION'
                  : 'IN-APP BROWSER VOICE'}
              </span>
            </div>

            <div className="notice" style={{ marginBottom: 12 }}>
              <b>Transparency Notice:</b>{' '}
              {callMode === 'DEMO_CALL_SIMULATION'
                ? 'Demo call simulation — no actual phone connection. Responses are generated by the live InsuraLife AI backend using your real reports, baseline, claims, and India policy rules.'
                : 'In-app browser voice uses your browser microphone (Web Speech API) and speaker playback. No PSTN telephone call is placed unless a licensed carrier is configured.'}
            </div>

            <div className="inline-form" style={{ marginBottom: 12, flexWrap: 'wrap' }}>
              <div>
                <label style={{ marginTop: 0 }}>Mode</label>
                <select value={callMode} onChange={(e) => setCallMode(e.target.value)}>
                  <option value="DEMO_CALL_SIMULATION">Demo Call Simulation (No Phone Connection)</option>
                  <option value="IN_APP_VOICE">In-App Voice (Browser Mic &amp; Speaker)</option>
                </select>
              </div>
              <div>
                <label style={{ marginTop: 0 }}>Language</label>
                <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                  <option value="en">English (en-IN)</option>
                  <option value="hi">हिन्दी (hi-IN)</option>
                  <option value="mr">मराठी (mr-IN)</option>
                </select>
              </div>
            </div>

            <div className="chip-grid" style={{ marginBottom: 12 }}>
              {voiceQuickPrompts.map((p) => (
                <button key={p} className="chip-btn" disabled={callBusy} onClick={() => runVoiceCallTurn(p)}>
                  {p}
                </button>
              ))}
            </div>

            <div className="inline-form" style={{ alignItems: 'center' }}>
              {listening ? (
                <button type="button" className="btn" onClick={stopVoiceInput}>
                  <MicOff size={15} /> Stop Mic
                </button>
              ) : (
                <button type="button" className="btn secondary" onClick={() => startVoiceInput('voice')}>
                  <Mic size={15} /> Speak
                </button>
              )}
              <input
                placeholder="Speak or type what you want to ask InsuraLife on this call…"
                value={callUtterance}
                onChange={(e) => setCallUtterance(e.target.value)}
              />
              <button className="btn" disabled={callBusy || callUtterance.trim().length < 2} onClick={() => runVoiceCallTurn()}>
                <Headphones size={15} /> {callBusy ? 'Responding…' : 'Send to Call AI'}
              </button>
            </div>

            <div style={{ marginTop: 10, display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0, cursor: 'pointer', fontSize: 13 }}>
                <input
                  type="checkbox"
                  style={{ width: 'auto', margin: 0 }}
                  checked={callEscalate}
                  onChange={(e) => setCallEscalate(e.target.checked)}
                />
                Confirm human escalation (create persisted callback ticket)
              </label>
              {callEscalate && (
                <input
                  style={{ maxWidth: 200 }}
                  value={callPhone}
                  onChange={(e) => setCallPhone(e.target.value)}
                  placeholder="Callback phone"
                />
              )}
            </div>

            {voiceStatus && <p className="small muted" style={{ marginTop: 8 }}>{voiceStatus}</p>}

            {activeCallResult && (
              <div className="evidence" style={{ marginTop: 14 }}>
                <div className="panelhead" style={{ marginBottom: 6 }}>
                  <b>{activeCallResult.mode_disclosure}</b>
                  <button className="textbtn" onClick={() => speakText(activeCallResult.answer)}>
                    <Volume2 size={14} /> Play Reply Audio
                  </button>
                </div>
                <div style={{ whiteSpace: 'pre-wrap', fontSize: 14, lineHeight: 1.55 }}>
                  {activeCallResult.answer}
                </div>
                {activeCallResult.support_ticket_id && (
                  <p className="small" style={{ color: '#0e746e', marginTop: 8 }}>
                    <b>Escalation Ticket Saved:</b> {activeCallResult.support_ticket_id} (Status: REQUESTED · No outbound call placed)
                  </p>
                )}
              </div>
            )}
          </div>

          <div className="panel">
            <h3>Persisted Voice &amp; Call Simulation Summaries ({callSessions.length})</h3>
            {!callSessions.length ? (
              <p className="small muted">No voice or simulated call sessions saved yet.</p>
            ) : (
              <div className="doclist">
                {callSessions.map((s) => (
                  <div className="docrow" key={s.id}>
                    <div>
                      <b>{s.summary}</b>
                      <span>
                        {s.mode === 'DEMO_CALL_SIMULATION' ? 'Demo call simulation — no phone connection' : 'In-app browser voice'} ·{' '}
                        {stamp(s.created_at)}
                        {s.support_ticket_id ? ` · Escalated ticket ${s.support_ticket_id.slice(0, 8)}` : ''}
                      </span>
                    </div>
                    <span className={s.mode === 'DEMO_CALL_SIMULATION' ? 'badge warn' : 'badge good'}>
                      {s.mode.replaceAll('_', ' ')}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {sub === 'support' && (
        <SupportDesk token={token} busy={busy} run={run} setNotice={setNotice} />
      )}
    </div>
  );
}
