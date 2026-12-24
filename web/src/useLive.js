import { useEffect, useState } from 'react';

// The server pings every 25 seconds. After this long without a word the connection is dead,
// even if the browser hasn't noticed, which is normal after a laptop wakes up.
const SILENCE_MS = 60_000;
const FINAL = { 4403: 'refused', 4404: 'gone' };

/** This person's view of the queue, kept up to date. `status` is connecting, live, lost, refused or gone. */
export function useLive(code, { staffKey, token }) {
  const [state, setState] = useState({ view: null, status: 'connecting' });

  useEffect(() => {
    let socket;
    let retry;
    let silence;
    let attempts = 0;
    let stopped = false;

    function connect() {
      clearTimeout(retry);
      const address = new URL(`/api/queues/${encodeURIComponent(code)}/live`, window.location.href);
      address.protocol = address.protocol.replace('http', 'ws');
      const mine = new WebSocket(address);
      socket = mine;

      const heard = () => {
        clearTimeout(silence);
        silence = setTimeout(() => lost(mine), SILENCE_MS);
      };
      mine.onopen = () => {
        heard();
        mine.send(JSON.stringify({ staff_key: staffKey, token }));
      };
      mine.onmessage = (event) => {
        heard();
        attempts = 0;
        const view = JSON.parse(event.data);
        if (!view.ping) setState({ view, status: 'live' });
      };
      mine.onclose = (event) => lost(mine, FINAL[event.code]);
    }

    function lost(which, final) {
      // An old connection can close after a new one has taken over.
      if (stopped || which !== socket) return;
      socket = null;
      which.close();
      clearTimeout(silence);
      if (final) {
        setState({ view: null, status: final });
        return;
      }
      setState((before) => ({ ...before, status: before.view ? 'lost' : 'connecting' }));
      // Spread out, so a class doesn't come back all at once after a restart.
      const wait = Math.min(1000 * 2 ** attempts, 15_000) * (0.5 + Math.random() / 2);
      attempts += 1;
      retry = setTimeout(connect, wait);
      waiting = true;
    }

    let waiting = false;
    function comeBack() {
      if (document.visibilityState === 'visible' && waiting && !socket) {
        waiting = false;
        connect();
      }
    }

    connect();
    document.addEventListener('visibilitychange', comeBack);
    window.addEventListener('online', comeBack);
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearTimeout(silence);
      document.removeEventListener('visibilitychange', comeBack);
      window.removeEventListener('online', comeBack);
      socket?.close();
    };
  }, [code, staffKey, token]);

  return state;
}
