import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthProvider';
import { safeNext } from '../auth/redirect';
import { AuthError } from '../auth/client';
import { passwordIssue, usernameIssue } from '../auth/validation';
import { useI18n } from '../i18n';
import { AUTH_MOCK } from '../config';
import { authErrorKey, DemographicFields, Field, PasswordField } from '../components/AuthFields';

type Issue = 'username_rule' | 'email_rule' | 'password_rule' | 'identity_rule' | 'mismatch' | 'invalid';

/** Every rule the form can check before sending: the browser's own (required, maxLength, min/max) plus ours. */
function formIssues(form: HTMLFormElement): Record<string, Issue> {
  const data = new FormData(form);
  const get = (key: string) => String(data.get(key) ?? '');
  const email = get('email').trim(), username = get('username').trim();
  const issues: Record<string, Issue> = {};
  for (const element of Array.from(form.elements)) {
    if (element instanceof HTMLInputElement && element.name && !element.validity.valid) issues[element.name] = 'invalid';
  }
  const usernameProblem = usernameIssue(username);
  if (usernameProblem) issues.username = usernameProblem;
  if (issues.email) issues.email = 'email_rule';
  const passwordProblem = passwordIssue(get('password'), email, username);
  if (passwordProblem) issues.password = passwordProblem;
  if (get('password') !== get('confirm')) issues.confirm = 'mismatch';
  else delete issues.confirm;  // an empty confirmation only matters once there is a password to repeat
  return issues;
}

export function RegisterPage() {
  const { register, status } = useAuth();
  const { m } = useI18n();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const [error, setError] = useState<ReturnType<typeof authErrorKey> | 'fix_fields' | null>(null);
  const [serverErrors, setServerErrors] = useState<Record<string, Issue>>({});
  const [issues, setIssues] = useState<Record<string, Issue>>({ username: 'username_rule' });
  const [touched, setTouched] = useState<Set<string> | 'all'>(new Set());  // a field turns red once it is left
  const formRef = useRef<HTMLFormElement>(null);
  useEffect(() => { if (formRef.current) setIssues(formIssues(formRef.current)); }, []);
  const next = safeNext(params.get('next') ?? '/cabinet');
  if (status === 'authenticated') return <Navigate to={next} replace />;
  const fieldName = (target: EventTarget) => (target as HTMLInputElement).name;
  function edited(form: HTMLFormElement, name: string) {
    setIssues(formIssues(form));
    setServerErrors(({ [name]: _, ...rest }) => rest);
    if (error === 'fix_fields' || error === 'invalid') setError(null);
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const get = (key: string) => String(data.get(key) ?? '');
    const email = get('email').trim(), username = get('username').trim();
    const found = formIssues(form);
    setIssues(found); setTouched('all'); setServerErrors({}); setError(null);
    if (Object.keys(found).length) {
      setError('fix_fields');
      (Array.from(form.elements).find(element => fieldName(element) in found) as HTMLElement | undefined)?.focus();
      return;
    }
    pending.current = true; setBusy(true);
    const consent = data.has('analytics_consent');
    try {
      await register({ username, email, password: get('password'), first_name: get('first_name').trim(), last_name: get('last_name').trim(), analytics_consent: consent,
        ...(consent ? { ...(get('birth_year') ? { birth_year: Number(get('birth_year')) } : {}), ...(get('city').trim() ? { city: get('city').trim() } : {}), ...(get('acquisition_source') ? { acquisition_source: get('acquisition_source') } : {}), preferred_language: get('preferred_language') } : {}),
      });
      navigate(next, { replace: true });
    } catch (failure) {
      setError(authErrorKey(failure));
      if (failure instanceof AuthError) setServerErrors(Object.fromEntries(Object.keys(failure.fields).map(key => [key, 'invalid'])));
    } finally {
      for (const name of ['password','confirm']) { data.delete(name); (form.elements.namedItem(name) as HTMLInputElement).value = ''; }
      setIssues(formIssues(form)); setTouched(new Set());  // the cleared passwords are not the user's mistake
      pending.current = false; setBusy(false);
    }
  }
  const shown = { ...Object.fromEntries(Object.entries(issues).filter(([key]) => touched === 'all' || touched.has(key))), ...serverErrors };
  const translated = Object.fromEntries(Object.entries(shown).map(([key, value]) => [key, m.auth[value]]));
  const ready = !Object.keys(issues).length && !Object.keys(serverErrors).length;
  return <section className="auth-page auth-page-wide"><h1>{m.auth.register}</h1>{AUTH_MOCK && <p className="auth-notice">{m.auth.mock}</p>}<form ref={formRef} className="auth-form" onSubmit={submit} aria-busy={busy} noValidate
    onChange={event => edited(event.currentTarget, fieldName(event.target))}
    onBlur={event => { const name = fieldName(event.target); if (name && touched !== 'all') setTouched(new Set(touched).add(name)); }}>
    <div className="auth-grid"><Field name="username" label={m.auth.username} autoComplete="username" required minLength={3} maxLength={30} error={translated.username} /><Field name="email" label={m.auth.email} type="email" autoComplete="email" required maxLength={255} error={translated.email} />
    <Field name="first_name" label={m.auth.first_name} autoComplete="given-name" maxLength={100} error={translated.first_name} /><Field name="last_name" label={m.auth.last_name} autoComplete="family-name" maxLength={100} error={translated.last_name} /></div>
    <PasswordField name="password" label={m.auth.password} autoComplete="new-password" required strength error={translated.password} />
    <PasswordField name="confirm" label={m.auth.confirm} autoComplete="new-password" required error={translated.confirm} />
    <fieldset><legend>{m.auth.optional}</legend><DemographicFields errors={translated} registration /><label className="auth-consent"><input name="analytics_consent" type="checkbox" />{m.auth.analytics_consent}</label></fieldset>
    {error && <p className="field-error" role="alert">{m.auth[error]}</p>}<button className={ready ? 'btn btn-ready' : 'btn'} disabled={busy || status === 'loading'}>{busy ? m.auth.loading : m.auth.register}</button><Link to="/login">{m.auth.login}</Link>
  </form></section>;
}
