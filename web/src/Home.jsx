import { useState } from 'react';
import { send } from './api.js';
import { ErrorText, useAction, useTitle } from './parts.jsx';
import { save } from './saved.js';

export default function Home() {
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const { busy, error, run } = useAction();
  useTitle('Office Hours Queue');

  function join(event) {
    event.preventDefault();
    window.location.hash = `#/${code.trim().toUpperCase()}`;
  }

  function create(event) {
    event.preventDefault();
    run(async () => {
      const queue = await send('POST', '', { body: { name } });
      save(`staff:${queue.code}`, queue.staff_key);
      window.location.hash = `#/${queue.code}/staff`;
    });
  }

  return (
    <main className="page">
      <h1>Office hours, in order</h1>
      <p className="lead">Students join from their own phone or laptop and see their place change as it happens.</p>

      <form className="block" onSubmit={join}>
        <h2>Join a queue</h2>
        <label htmlFor="code">Code from your TA</label>
        <div className="row">
          <input
            id="code" className="code-input" value={code} onChange={(e) => setCode(e.target.value)} required
            maxLength={12} pattern="\s*[A-Za-z0-9]+\s*" title="Letters and numbers" autoComplete="off"
            autoCapitalize="characters" spellCheck="false"
          />
          <button>Go to queue</button>
        </div>
      </form>

      <form className="block" onSubmit={create}>
        <h2>Start a queue</h2>
        <label htmlFor="name">Course or room</label>
        <div className="row">
          <input id="name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} autoComplete="off" />
          <button className="second" disabled={busy}>Start queue</button>
        </div>
        <ErrorText>{error}</ErrorText>
      </form>
    </main>
  );
}
