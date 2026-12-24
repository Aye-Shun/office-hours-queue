// What this browser remembers: a student's token and a helper's staff key for each queue,
// and the helper's name. Without storage (some private windows) it lasts until the tab closes.

const memory = new Map();

export function read(name) {
  try {
    return localStorage.getItem(`queue:${name}`) ?? memory.get(name) ?? null;
  } catch {
    return memory.get(name) ?? null;
  }
}

export function save(name, value) {
  memory.set(name, value);
  try {
    localStorage.setItem(`queue:${name}`, value);
  } catch {
    // Remembered in memory only.
  }
}

/** Made before the first request, so sending a join twice can't take two places. */
export function studentToken(code) {
  const name = `token:${code}`;
  const known = read(name);
  if (known) return known;
  // crypto.randomUUID() is missing on plain http, which is how a laptop on the same Wi-Fi would serve this.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  const token = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  save(name, token);
  return token;
}
