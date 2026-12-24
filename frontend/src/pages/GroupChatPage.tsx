import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { authFetch } from '../api';
import { useAuth } from '../auth/AuthProvider';
import { API_URL } from '../config';
import '../group-chat.css';

type Connection = 'connecting' | 'online' | 'offline';
type ChatEvent = { type: 'presence' | 'message' | 'error'; id?: string; author?: string; text?: string; at?: string; online?: number };
const MAX_LENGTH = 2000;
const MAX_MESSAGES = 100;

const CLOSE_UNAUTHORIZED = 4401; // group_chat.py: the access token is missing or has expired

function makeWsUrl(): string {
  const url = new URL(API_URL);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  url.pathname = '/ws/group';
  return url.href;
}

export const GroupChatPage: React.FC = () => {
  const { user, accessToken } = useAuth();
  const name = user?.username ?? '';
  const [connection, setConnection] = useState<Connection>('connecting');
  const [count, setCount] = useState(0);
  const [messages, setMessages] = useState<ChatEvent[]>([]);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const socket = useRef<WebSocket | null>(null);
  const bottom = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let stopped = false;
    let attempts = 0;
    let retry: ReturnType<typeof setTimeout> | null = null;
    let active: WebSocket | null = null;
    const connect = () => {
      if (stopped) return;
      setConnection('connecting');
      const ws = new WebSocket(makeWsUrl());
      active = ws;
      socket.current = ws;
      ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', token: accessToken }));
      ws.onmessage = (e: MessageEvent<string>) => {
        try {
          const payload = JSON.parse(e.data) as ChatEvent;
          if (payload.type === 'presence' && typeof payload.online === 'number') {
            attempts = 0; setConnection('online'); setError(''); setCount(payload.online); // the first one means: signed in
          }
          else if (payload.type === 'message' && typeof payload.text === 'string') {
            setMessages(old => [...old, payload].slice(-MAX_MESSAGES));
          } else if (payload.type === 'error') setError(payload.text ?? 'Ошибка отправки');
        } catch { setError('Некорректный ответ сервера'); }
      };
      ws.onerror = () => setError('Не удалось установить соединение');
      ws.onclose = (e: CloseEvent) => {
        if (stopped) return;
        socket.current = null;
        setConnection('offline');
        // Refreshes an expired token (the new one restarts this effect) or sends the user to the login page.
        if (e.code === CLOSE_UNAUTHORIZED) void authFetch('/api/v1/auth/me').catch(() => undefined);
        const delay = Math.min(1000 * 2 ** Math.min(attempts++, 4), 15000);
        retry = setTimeout(connect, delay);
      };
    };
    connect();
    return () => {
      stopped = true;
      if (retry !== null) clearTimeout(retry);
      socket.current = null;
      if (active) {
        active.onopen = null; active.onclose = null; active.onmessage = null; active.onerror = null;
        active.close();
      }
    };
  }, [accessToken]);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth' }); }, [messages.length]);
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const text = draft.trim();
    if (!text || text.length > MAX_LENGTH || connection !== 'online' || socket.current?.readyState !== WebSocket.OPEN) return;
    socket.current.send(JSON.stringify({ type: 'message', text }));
    setDraft('');
  };

  return (
    <div className="container narrow cc-chat-page">
      <header className="cc-chat-heading">
        <div><h1 className="page-title">Общий чат прихода</h1><p className="muted">Общение участников в реальном времени</p></div>
        <Link className="btn btn-secondary btn-sm" to="/chat">ИИ-консультант</Link>
      </header>
      <section className="card chat cc-chat" aria-label="Общий чат">
        <div className="cc-chat-status" role="status">
          <span className={`cc-chat-status-light ${connection}`} />
          <span>{connection === 'online' ? 'Подключено' : connection === 'connecting' ? 'Подключение…' : 'Связь потеряна. Переподключение…'}</span>
          <span className="cc-chat-presence">{connection === 'online' ? `${count} онлайн` : 'Офлайн'}</span>
        </div>
        <div className="chat-messages cc-chat-messages" role="log" aria-live="polite" aria-relevant="additions">
          <p className="cc-chat-hint">Добро пожаловать! Сообщения получат только пользователи, которые сейчас онлайн.</p>
          {messages.map((m, index) => {
            const mine = m.author === name;
            return <div key={m.id || index} className={`bubble ${mine ? 'me' : 'ai'}`}>
              <span className="bubble-label">{mine ? 'Вы' : m.author || 'Участник'} · {m.at ? new Date(m.at).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }) : ''}</span>
              {m.text}
            </div>;
          })}
          <div ref={bottom} />
        </div>
        {error && <p className="cc-chat-error" role="alert">{error}</p>}
        <form className="chat-form cc-chat-form" onSubmit={submit}>
          <input className="input" aria-label="Сообщение для всех участников"
            placeholder={connection === 'online' ? 'Введите сообщение…' : 'Ожидание подключения…'}
            value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={MAX_LENGTH}
            disabled={connection !== 'online'} />
          <button type="submit" className="btn btn-primary" disabled={connection !== 'online' || !draft.trim()}>Отправить</button>
        </form>
      </section>
      <p className="muted small">Вы вошли как {name}. В Sprint 5 доступны только текстовые сообщения для участников онлайн. История не сохраняется.</p>
    </div>
  );
};
