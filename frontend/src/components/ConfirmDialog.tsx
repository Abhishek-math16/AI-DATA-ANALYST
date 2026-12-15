import { useEffect, useState } from 'react';
import { AlertTriangle } from 'lucide-react';

type Props = {
  title: string;
  description: string;
  confirmLabel: string;
  phrase?: string;
  passwordLabel?: string;
  onClose: () => void;
  onConfirm: (password: string) => Promise<void>;
};

function errorMessage(error: unknown): string {
  if (typeof error === 'object' && error !== null) {
    const candidate = error as { response?: { data?: { detail?: unknown } }; message?: unknown };
    if (typeof candidate.response?.data?.detail === 'string') return candidate.response.data.detail;
    if (typeof candidate.message === 'string') return candidate.message;
  }
  return 'The action could not be completed.';
}

export default function ConfirmDialog({ title, description, confirmLabel, phrase, passwordLabel, onClose, onConfirm }: Props) {
  const [typed, setTyped] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  const confirm = async () => {
    setBusy(true);
    setError('');
    try {
      await onConfirm(password);
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return <div className="confirm-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <section className="confirm-dialog" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-description">
      <div className="confirm-dialog-icon"><AlertTriangle size={19} /></div>
      <h2 id="confirm-title">{title}</h2>
      <p id="confirm-description">{description}</p>
      {phrase && <label className="confirm-phrase-label">Type <strong>{phrase}</strong> to continue<input autoFocus value={typed} onChange={(event) => setTyped(event.target.value)} /></label>}
      {passwordLabel && <label className="confirm-phrase-label">{passwordLabel}<input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} /></label>}
      {error && <p className="inline-error" role="alert">{error}</p>}
      <div className="confirm-dialog-actions">
        <button type="button" className="dialog-button secondary" disabled={busy} onClick={onClose}>Cancel</button>
        <button type="button" className="dialog-button danger" disabled={busy || (phrase !== undefined && typed !== phrase) || (passwordLabel !== undefined && !password)} onClick={confirm}>{busy ? 'Working…' : confirmLabel}</button>
      </div>
    </section>
  </div>;
}
