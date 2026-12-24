import { useEffect, useState } from 'react';
import { send } from './api.js';
import { Connection, ErrorText, NoQueue, useAction, useTitle } from './parts.jsx';
import { read, save } from './saved.js';
import { useLive } from './useLive.js';

function useNow() {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

function minutesSince(time, now) {
  const minutes = Math.max(0, Math.floor((now - new Date(time)) / 60_000));
  return minutes < 1 ? 'under 1 min' : `${minutes} min`;
}

export default function Staff({ code, staffKey }) {
  const { view, status } = useLive(code, { staffKey });
  const [helper, setHelper] = useState(() => read('helper') ?? '');
  const { busy, error, run } = useAction();
  const now = useNow();
  useTitle(view ? `${view.waiting} waiting · ${view.name}` : 'Office Hours Queue');

  if (!view) return <NoQueue status={status} code={code} />;
  if (!helper) return <HelperName name={view.name} onSave={(name) => { save('helper', name); setHelper(name); }} />;

  const act = (method, path, body) => run(() => send(method, `/queues/${code}${path}`, { staffKey, body }));
  const waiting = view.tickets.filter((ticket) => ticket.state === 'waiting');
  const mine = view.tickets.find((ticket) => ticket.state === 'helping' && ticket.helper === helper);
  const others = view.tickets.filter((ticket) => ticket.state === 'helping' && ticket !== mine);

  return (
    <main className="page staff">
      <header className="staff-top">
        <div>
          <h1>{view.name}</h1>
          <p className="quiet">You’re {helper}. <button className="link" onClick={() => setHelper('')}>Change name</button></p>
        </div>
        <p className="code"><span className="quiet">Students join with</span> {code}</p>
      </header>

      <section className="now" aria-live="polite">
        {mine ? (
          <>
            <p className="quiet">With you for {minutesSince(mine.called_at, now)}</p>
            <h2 className="with">{mine.student}</h2>
            {mine.topic && <p>{mine.topic}</p>}
          </>
        ) : <h2 className="with quiet">You’re free</h2>}
        <div className="row">
          <button
            disabled={busy || (!mine && !waiting.length)}
            onClick={() => act('POST', '/next', { helper, finishing: mine?.id ?? null })}
          >
            {!mine ? 'Call next student' : waiting.length ? 'Done, call next' : 'Done'}
          </button>
          {mine && waiting.length > 0 && (
            <button className="second" disabled={busy} onClick={() => act('POST', `/tickets/${mine.id}/done`)}>Done, call nobody</button>
          )}
          {mine && (
            <button className="second" disabled={busy} onClick={() => act('POST', `/tickets/${mine.id}/not-here`)}>Not here, move to end</button>
          )}
        </div>
        <ErrorText>{error}</ErrorText>
        <Connection status={status} />
      </section>

      <section>
        <h2>{waiting.length === 0 ? 'Nobody is waiting' : `${waiting.length} waiting`}</h2>
        <ol className="line">
          {waiting.map((ticket) => (
            <li key={ticket.id}>
              <span className="student">{ticket.student}</span>
              <span className="topic">{ticket.topic}</span>
              <span className="quiet">{minutesSince(ticket.joined_at, now)}</span>
            </li>
          ))}
        </ol>
      </section>

      {others.length > 0 && (
        <section>
          <h2>Being helped</h2>
          <ul className="line">
            {others.map((ticket) => (
              <li key={ticket.id}>
                <span className="student">{ticket.student}</span>
                <span className="topic">with {ticket.helper}</span>
                <button className="link" disabled={busy} onClick={() => act('POST', `/tickets/${ticket.id}/done`)}>
                  Done<span className="unseen"> with {ticket.student}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <Settings code={code} staffKey={staffKey} open={view.open} busy={busy} act={act} />
    </main>
  );
}

function HelperName({ name, onSave }) {
  const [value, setValue] = useState('');
  return (
    <main className="page">
      <p className="queue-name">{name}</p>
      <h1>Who’s helping?</h1>
      <form className="block" onSubmit={(event) => { event.preventDefault(); if (value.trim()) onSave(value.trim()); }}>
        <label htmlFor="helper">Your name, as students will see it</label>
        <div className="row">
          <input id="helper" value={value} onChange={(e) => setValue(e.target.value)} required maxLength={60} autoComplete="given-name" />
          <button>Start helping</button>
        </div>
      </form>
    </main>
  );
}

function Settings({ code, staffKey, open, busy, act }) {
  const [copied, setCopied] = useState('');
  const start = window.location.href.split('#')[0];

  async function copy(what, link) {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(`${what} copied.`);
    } catch {
      setCopied(`Copy it from here: ${link}`);
    }
  }

  return (
    <section className="settings">
      <p><a href={`#/${code}`} target="_blank" rel="noreferrer">Open the student page in a new tab</a> to see their side.</p>
      <div className="row">
        <button className="second" onClick={() => copy('Student link', `${start}#/${code}`)}>Copy student link</button>
        <button className="second" onClick={() => copy('Staff link', `${start}#/${code}/staff/${staffKey}`)}>Copy staff link</button>
        <button className="second" disabled={busy} onClick={() => act('PATCH', '', { open: !open })}>
          {open ? 'Stop new students joining' : 'Let students join again'}
        </button>
        <button
          className="second danger" disabled={busy}
          onClick={() => window.confirm('Delete this queue and everyone in it? This can’t be undone.') && act('DELETE', '')}
        >
          Delete queue
        </button>
      </div>
      <p className="quiet" role="status">{copied || (open ? '' : 'Closed. Students already in line keep their place.')}</p>
    </section>
  );
}
