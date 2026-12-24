import { useEffect, useState } from 'react';
import Home from './Home.jsx';
import Staff from './Staff.jsx';
import Student from './Student.jsx';
import { read, save } from './saved.js';

/**
 * Three addresses: #/ is the start page, #/CODE is for students and #/CODE/staff/KEY for helpers.
 * The key is after the #, a part browsers never send, and it is taken out of the address bar
 * straight away because helpers share their screens.
 */
function readAddress() {
  const [code = '', page, key] = window.location.hash.replace(/^#\/?/, '').split('/');
  const queue = code.toUpperCase();
  if (page === 'staff') {
    if (key) {
      save(`staff:${queue}`, key);
      window.history.replaceState(null, '', `#/${queue}/staff`);
    }
    return { page: 'staff', code: queue, staffKey: read(`staff:${queue}`) };
  }
  return { page: queue ? 'student' : 'home', code: queue };
}

export default function App() {
  const [address, setAddress] = useState(readAddress);

  useEffect(() => {
    const follow = () => setAddress(readAddress());
    window.addEventListener('hashchange', follow);
    return () => window.removeEventListener('hashchange', follow);
  }, []);

  if (address.page === 'home') return <Home />;
  if (address.page === 'staff') {
    return <Staff key={address.code} code={address.code} staffKey={address.staffKey ?? 'missing'} />;
  }
  return <Student key={address.code} code={address.code} />;
}
