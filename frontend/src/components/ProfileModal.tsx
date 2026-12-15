import { useEffect, useState } from 'react';
import { KeyRound, LockKeyhole, Menu, ShieldCheck, Trash2, UserRound, X } from 'lucide-react';
import {
  changePassword,
  deleteAccount,
  getActiveSessions,
  getCurrentProfile,
  revokeSession,
  updateProfile,
  type ActiveSession,
  type AuthUser,
} from '../api';
import ConfirmDialog from './ConfirmDialog';

type Props = {
  user: AuthUser;
  onOpenNavigation: () => void;
  onClose: () => void;
  onUpdate: (user: AuthUser) => void;
  onDeleted: () => void;
};

function accountErrorMessage(error: unknown, fallback: string): string {
  if (typeof error === 'object' && error !== null) {
    const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
    if (typeof detail === 'string') return detail;
  }
  return fallback;
}

export default function ProfileModal({ user, onOpenNavigation, onClose, onUpdate, onDeleted }: Props) {
  const [name, setName] = useState(user.full_name);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [profile, setProfile] = useState<AuthUser & { recovery_codes_remaining?: number }>(user);
  const [sessions, setSessions] = useState<ActiveSession[]>([]);
  const [confirmRevoke, setConfirmRevoke] = useState<ActiveSession | null>(null);

  const loadSecurityInfo = async () => {
    const [current, active] = await Promise.all([getCurrentProfile(), getActiveSessions()]);
    setProfile(current);
    setSessions(active);
    setName(current.full_name);
  };

  useEffect(() => {
    let active = true;
    Promise.all([getCurrentProfile(), getActiveSessions()])
      .then(([current, activeSessions]) => {
        if (!active) return;
        setProfile(current);
        setSessions(activeSessions);
        setName(current.full_name);
      })
      .catch((err: unknown) => { if (active) setError(accountErrorMessage(err, 'Could not load account security information.')); });
    return () => { active = false; };
  }, []);

  const saveName = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(''); setNotice(''); setBusy(true);
    try {
      const updated = await updateProfile(name.trim());
      setProfile((current) => ({ ...current, ...updated }));
      onUpdate(updated);
      setName(updated.full_name);
      setNotice('Profile information saved.');
    } catch (err: unknown) { setError(accountErrorMessage(err, 'Could not update your profile.')); }
    finally { setBusy(false); }
  };

  const savePassword = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(''); setNotice('');
    if (newPassword !== confirmPassword) { setError('The new password entries do not match.'); return; }
    setBusy(true);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword(''); setNewPassword(''); setConfirmPassword('');
      setNotice('Password updated. Other active sessions were revoked.');
      await loadSecurityInfo();
    } catch (err: unknown) { setError(accountErrorMessage(err, 'Could not change your password.')); }
    finally { setBusy(false); }
  };

  return <div className="profile-page-backdrop">
    <main className="profile-page" aria-labelledby="profile-page-title">
      <header className="profile-page-header">
        <button className="app-mobile-menu" onClick={onOpenNavigation} aria-label="Open navigation"><Menu size={18} /></button><div><p className="profile-eyebrow">ACCOUNT</p><h1 id="profile-page-title">Profile & security</h1><p>Manage your identity, sign-in credentials, and active sessions.</p></div>
        <button className="profile-close" onClick={onClose} aria-label="Close profile settings"><X size={18} /><span>Close</span></button>
      </header>

      {(error || notice) && <p className={error ? 'profile-message error' : 'profile-message success'} role={error ? 'alert' : 'status'}>{error || notice}</p>}

      <div className="profile-page-grid">
        <section className="profile-section">
          <div className="profile-section-heading"><span className="profile-section-icon"><UserRound size={17} /></span><div><h2>Personal information</h2><p>Update the name shown in your workspace.</p></div></div>
          <form onSubmit={saveName} className="profile-form">
            <label>Full name<input value={name} minLength={2} maxLength={100} required autoComplete="name" onChange={(event) => setName(event.target.value)} /></label>
            <button className="profile-primary-button" disabled={busy || name.trim() === profile.full_name}>Save changes</button>
          </form>
        </section>

        <section className="profile-section">
          <div className="profile-section-heading"><span className="profile-section-icon"><LockKeyhole size={17} /></span><div><h2>Account information</h2><p>Identity and access details for this account.</p></div></div>
          <dl className="profile-account-details"><div><dt>Email</dt><dd>{profile.email}</dd></div><div><dt>Authenticator MFA</dt><dd><span className={`profile-status ${profile.mfa_enabled ? 'enabled' : 'disabled'}`}>{profile.mfa_enabled ? 'Enabled' : 'Not enabled'}</span></dd></div><div><dt>Recovery codes remaining</dt><dd>{profile.recovery_codes_remaining ?? 'Unavailable'}</dd></div></dl>
        </section>

        <section className="profile-section">
          <div className="profile-section-heading"><span className="profile-section-icon"><KeyRound size={17} /></span><div><h2>Password management</h2><p>Confirm your current password before setting a new one.</p></div></div>
          <form onSubmit={savePassword} className="profile-form">
            <label>Current password<input type="password" autoComplete="current-password" required value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} /></label>
            <div className="profile-form-two"><label>New password<input type="password" autoComplete="new-password" required minLength={8} value={newPassword} onChange={(event) => setNewPassword(event.target.value)} /></label><label>Confirm new password<input type="password" autoComplete="new-password" required minLength={8} value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} /></label></div>
            <button className="profile-secondary-button" disabled={busy}>Update password</button>
          </form>
        </section>

        <section className="profile-section">
          <div className="profile-section-heading"><span className="profile-section-icon"><ShieldCheck size={17} /></span><div><h2>Multi-factor authentication</h2><p>Authenticator status reported by your account.</p></div></div>
          <div className="profile-security-status"><ShieldCheck size={18} /><div><strong>{profile.mfa_enabled ? 'Authenticator is active' : 'Authenticator is not enabled'}</strong><p>{profile.mfa_enabled ? 'Sign-ins require an authenticator code or a recovery code.' : 'Set up MFA at your next sign-in to protect this account.'}</p></div></div>
        </section>

        <section className="profile-section profile-sessions-section">
          <div className="profile-section-heading"><span className="profile-section-icon"><LockKeyhole size={17} /></span><div><h2>Active sessions</h2><p>Revoke sessions you no longer recognize. Device and location details are not collected.</p></div></div>
          {sessions.length === 0 ? <p className="profile-empty">No active sessions were returned.</p> : <ul className="profile-session-list">{sessions.map((session) => <li key={session.session_id}><div><strong>{session.current ? 'This session' : 'Other session'}</strong><small>{session.created_at ? `Started ${new Date(session.created_at).toLocaleString()}` : 'Start time unavailable'} · {session.session_id.slice(0, 13)}…</small></div>{!session.current && <button className="profile-revoke-button" onClick={() => setConfirmRevoke(session)}>Revoke</button>}</li>)}</ul>}
        </section>
      </div>

      <section className="profile-danger-section"><div><h2>Delete account</h2><p>Permanently delete this account, its sessions, conversation history, saved dataset history, and associated monitoring records.</p></div><button className="profile-danger-button" onClick={() => setDeleteOpen(true)}><Trash2 size={15} /> Delete account</button></section>
    </main>

    {confirmRevoke && <ConfirmDialog title="Revoke this session?" description="This session will no longer be able to access the account. The current session remains active." confirmLabel="Revoke session" onClose={() => setConfirmRevoke(null)} onConfirm={async () => { await revokeSession(confirmRevoke.session_id); await loadSecurityInfo(); setNotice('Session revoked.'); }} />}
    {deleteOpen && <ConfirmDialog title="Delete account permanently?" description="This removes your account and associated conversation and session records. This action cannot be undone." confirmLabel="Delete account" phrase="DELETE ACCOUNT" passwordLabel="Current password" onClose={() => setDeleteOpen(false)} onConfirm={async (password) => { await deleteAccount(password); onDeleted(); }} />}
  </div>;
}
