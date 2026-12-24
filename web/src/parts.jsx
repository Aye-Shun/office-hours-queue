import { useEffect, useState } from 'react';

/** Runs one request at a time and keeps its error, so a button can't be pressed twice by accident. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

export function ErrorText({ children }) {
  return <p className="error" role="alert">{children}</p>;
}

export function useTitle(title) {
  useEffect(() => {
    document.title = title;
  }, [title]);
}

export function Connection({ status }) {
  return (
    <p className="connection" role="status">
      {status === 'lost' && 'Connection lost. Trying again. What you see may be out of date.'}
    </p>
  );
}

/** Shown instead of a queue until there is one to show. */
export function NoQueue({ status, code }) {
  useTitle('Office Hours Queue');
  if (status === 'connecting') return <main className="page"><p className="quiet">Connecting…</p></main>;
  return (
    <main className="page">
      <h1>{status === 'refused' ? 'This staff link doesn’t work' : `No queue called ${code}`}</h1>
      <p>
        {status === 'refused'
          ? 'Ask whoever set up the queue to send you the full staff link again.'
          : 'Check the code, or ask for the link again. The queue may have been deleted.'}
      </p>
      <p><a href="#/">Go to the start page</a></p>
    </main>
  );
}
