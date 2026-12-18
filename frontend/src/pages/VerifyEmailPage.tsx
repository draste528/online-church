import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AuthError, authRequest, checked, jsonBody } from '../auth/client';
import { useI18n } from '../i18n';

// The link of the letter is /verify-email#<token>: the fragment is not sent to any server by the browser.
export function VerifyEmailPage() {
  const { m } = useI18n();
  const [result, setResult] = useState<'loading' | 'verify_ok' | 'verify_failed' | 'rate' | 'network'>('loading');
  useEffect(() => {
    let active = true;
    authRequest('/verify-email', jsonBody({ token: window.location.hash.slice(1) })).then(checked<void>)
      .then(() => 'verify_ok' as const)
      .catch(error => !(error instanceof AuthError) || error.status >= 500 ? 'network' as const : error.status === 429 ? 'rate' as const : 'verify_failed' as const)
      .then(value => { if (active) setResult(value); });
    return () => { active = false; };
  }, []);
  return <section className="auth-page"><h1>{m.auth.verify_title}</h1>
    <p role={result === 'loading' || result === 'verify_ok' ? 'status' : 'alert'}>{m.auth[result]}</p>
    {result !== 'loading' && <Link to="/cabinet">{m.auth.cabinet}</Link>}
  </section>;
}
