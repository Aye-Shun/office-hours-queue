import { useEffect, useState } from 'react';
import { send } from './api.js';
import { Connection, ErrorText, NoQueue, useAction, useTitle } from './parts.jsx';
import { studentToken } from './saved.js';
import { useLive } from './useLive.js';

const people = (n) => (n === 1 ? '1 person' : `${n} people`);

export default function Student({ code }) {
  const [news, setNews] = useState('');
  return (
    <>
      {/* Read out by screen readers. It stays on the page, because one that appears with its text is often skipped. */}
      <p className="unseen" role="status">{news}</p>
      <Screen code={code} onNews={setNews} />
    </>
  );
}

function Screen({ code, onNews }) {
  const [token] = useState(() => studentToken(code));
  const { view, status } = useLive(code, { token });
  const { busy, error, run } = useAction();
  const me = view?.me;

  // The tab's title is all most students see while they work on something else.
  useTitle(
    !view ? 'Office Hours Queue'
      : me?.state === 'helping' ? `Your turn · ${view.name}`
        : me?.state === 'waiting' ? `#${me.ahead + 1} in line · ${view.name}`
          : view.name,
  );

  const news = me?.state === 'helping' ? `Your turn. ${me.helper} is ready for you.`
    : me?.state === 'waiting' ? `You are number ${me.ahead + 1} in line.` : '';
  useEffect(() => onNews(news), [news, onNews]);

  if (!view) return <NoQueue status={status} code={code} />;

  if (me?.state === 'helping') {
    return (
      <main className="page called">
        <p className="queue-name">{view.name}</p>
        <h1 className="big">Your turn. {me.helper} is ready for you.</h1>
        <Connection status={status} />
      </main>
    );
  }

  if (me?.state === 'waiting') {
    return (
      <main className="page">
        <p className="queue-name">{view.name}</p>
        <h1 className="place">
          <span className="number">{me.ahead + 1}</span>
          <span>{me.ahead === 0 ? 'You’re next' : `${people(me.ahead)} ahead of you`}</span>
        </h1>
        {me.minutes && <p>About {me.minutes} min, going by how long people have taken today.</p>}
        <p className="quiet">Keep this tab open. Its title changes when it’s your turn.</p>
        <button className="second" disabled={busy} onClick={() => run(() => send('DELETE', `/queues/${code}/tickets/mine`, { token }))}>
          Leave the line
        </button>
        <ErrorText>{error}</ErrorText>
        <Connection status={status} />
      </main>
    );
  }

  return (
    <main className="page">
      <p className="queue-name">{view.name}</p>
      <h1>{view.waiting === 0 ? 'Nobody is waiting' : `${people(view.waiting)} waiting`}</h1>
      {me?.state === 'done' && <p>You’ve been helped. You can join again if something else comes up.</p>}
      {me?.state === 'left' && <p>You left the line.</p>}
      {view.open
        ? <JoinForm busy={busy} onJoin={(body) => run(() => send('POST', `/queues/${code}/tickets`, { token, body }))} />
        : <p className="notice">This queue is closed, so nobody new can join.</p>}
      <ErrorText>{error}</ErrorText>
      <Connection status={status} />
    </main>
  );
}

function JoinForm({ busy, onJoin }) {
  const [student, setStudent] = useState('');
  const [topic, setTopic] = useState('');
  return (
    <form className="block" onSubmit={(event) => { event.preventDefault(); onJoin({ student, topic }); }}>
      <label htmlFor="student">Your name</label>
      <input id="student" value={student} onChange={(e) => setStudent(e.target.value)} required maxLength={60} autoComplete="name" />
      <label htmlFor="topic">What do you need help with? <span className="quiet">Optional</span></label>
      <input id="topic" value={topic} onChange={(e) => setTopic(e.target.value)} maxLength={200} autoComplete="off" />
      <p className="quiet">Only the staff can see these.</p>
      <button disabled={busy}>Join the line</button>
    </form>
  );
}
