import { ArrowRight, Briefcase, LockKeyhole, RefreshCw } from 'lucide-react';

type Props = {
  state: 'checking' | 'locked' | 'rejected' | 'offline' | 'open';
  busy: boolean;
  checkAccess: () => Promise<void>;
};

export function WorkspaceAccess({ state, busy, checkAccess }: Props) {
  const hosted = window.location.hostname.endsWith('.onrender.com');
  return (
    <main className="access-screen">
      <section className="access-card" aria-labelledby="access-title">
        <div className="access-brand"><span className="brand-mark"><Briefcase size={19} aria-hidden /></span>CareerOS AI</div>
        {state === 'checking' ? (
          <h1 id="access-title" role="status">Opening your workspace…</h1>
        ) : state === 'offline' ? (
          <>
            <h1 id="access-title">Can’t reach your workspace</h1>
            <p role="alert">Check your connection and try again. A sleeping server may take a minute to start.</p>
            <button className="btn btn-primary" disabled={busy} onClick={checkAccess}>
              <RefreshCw size={18} aria-hidden /> {busy ? 'Connecting…' : 'Retry'}
            </button>
          </>
        ) : (
          <>
            <h1 id="access-title">Unlock your workspace</h1>
            <p>Enter your private access token to see your matches, applications and interviews.</p>
            <form onSubmit={(e) => {
              e.preventDefault();
              const input = e.currentTarget.elements.namedItem('token') as HTMLInputElement;
              const token = input.value.trim();
              if (busy || !token) return;
              input.value = '';
              sessionStorage.setItem('careeros_auth_token', token);
              void checkAccess();
            }}>
              <label htmlFor="access-token">Access token</label>
              <input id="access-token" name="token" type="password" placeholder="Paste your access token"
                autoComplete="off" required pattern=".*\S.*" maxLength={512} spellCheck={false}
                aria-invalid={state === 'rejected'} aria-describedby={state === 'rejected' ? 'access-error' : undefined} />
              {state === 'rejected' && <span id="access-error" role="alert">Token rejected. Check the current token and try again.</span>}
              <button className="btn btn-primary" disabled={busy}>
                {busy ? 'Checking…' : 'Unlock workspace'} <ArrowRight size={18} aria-hidden />
              </button>
            </form>
            <details>
              <summary>Where can I find my token?</summary>
              <p>{hosted ? 'Open your web service in the Render dashboard and select Environment.' : 'Check your server’s environment settings.'} Copy <code>CAREEROS_AUTH_TOKEN</code> and paste it here. Keep it out of chat and screenshots.</p>
            </details>
            <div className="access-note"><LockKeyhole size={15} aria-hidden /> Stored in this tab until you lock it or close it.</div>
          </>
        )}
      </section>
    </main>
  );
}
