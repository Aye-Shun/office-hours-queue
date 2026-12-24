import { useEffect, useState } from 'react';
import { send } from './api.js';
import { ErrorText, useAction, useTitle } from './parts.jsx';
import { read, save } from './saved.js';

export default function Home() {
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [hours, setHours] = useState(0);
  const { busy, error, run } = useAction();

  useEffect(() => {
    send('GET', '/about').then((about) => setHours(about.delete_after_hours), () => {});
  }, []);

  useTitle('Office Hours Queue');

  function join(event) {
    event.preventDefault();
    window.location.hash = `#/${code.trim().toUpperCase()}`;
  }

  function start(body) {
    run(async () => {
      const queue = await send('POST', '/queues', { body });
      if (body.sample && !read('helper')) save('helper', 'Demo TA');
      save(`staff:${queue.code}`, queue.staff_key);
      window.location.hash = `#/${queue.code}/staff`;
    });
  }

  function create(event) {
    event.preventDefault();
    start({ name });
  }

  return (
    <main className="page">
      <h1>Office hours, in order</h1>
      <p className="lead">Students join from their own phone or laptop and see their place change as it happens.</p>
      <p>
        <button className="second" disabled={busy} onClick={() => start({ name: 'Sample class', sample: true })}>Try it with sample students</button>
      </p>
      <ErrorText>{error}</ErrorText>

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
        {hours > 0 && <p className="quiet">Queues and names are deleted after {hours} hours without activity.</p>}
      </form>
    </main>
  );
}
