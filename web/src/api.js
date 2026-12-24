export async function send(method, path, { body, staffKey, token } = {}) {
  const headers = {};
  if (body) headers['Content-Type'] = 'application/json';
  if (staffKey) headers['X-Staff-Key'] = staffKey;
  if (token) headers['X-Ticket-Token'] = token;
  let reply;
  try {
    reply = await fetch(`/api/queues${path}`, { method, headers, body: body && JSON.stringify(body) });
  } catch {
    throw new Error("Couldn't reach the server. Check your connection and try again.");
  }
  if (reply.ok) return reply.status === 204 ? null : reply.json();
  const problem = await reply.json().catch(() => null);
  throw new Error(
    typeof problem?.detail === 'string' ? problem.detail : 'That didn’t work. Check what you typed and try again.',
  );
}
