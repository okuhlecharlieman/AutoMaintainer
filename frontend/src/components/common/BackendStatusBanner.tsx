'use client';

import { useEffect, useState } from 'react';
import { api, HealthStatus } from '@/lib/api';
import { AlertTriangle, Loader2, WifiOff } from 'lucide-react';

type BannerState = 'ok' | 'waking' | 'unreachable' | 'config';

export default function BackendStatusBanner() {
  const [state, setState] = useState<BannerState>('ok');
  const [health, setHealth] = useState<HealthStatus | null>(null);

  useEffect(() => {
    let cancelled = false;

    const check = async () => {
      try {
        const data = await api.getHealth();
        if (cancelled) return;
        setHealth(data);
        setState(data.missing?.length ? 'config' : 'ok');
      } catch {
        if (!cancelled) setState('unreachable');
      }
    };

    const onWaking = () => setState('waking');
    window.addEventListener('automaintainer-backend-waking', onWaking);
    check();
    const interval = setInterval(check, 15000);
    return () => {
      cancelled = true;
      window.removeEventListener('automaintainer-backend-waking', onWaking);
      clearInterval(interval);
    };
  }, []);

  if (state === 'ok') return null;

  const copy = {
    waking: {
      icon: Loader2,
      text: 'Render backend is waking up from sleep. Retrying automatically…',
      className: 'bg-amber-900/40 border-amber-500/30 text-amber-100',
    },
    unreachable: {
      icon: WifiOff,
      text: 'Backend is unreachable. Check that the Render service is running, then refresh.',
      className: 'bg-red-900/40 border-red-500/30 text-red-100',
    },
    config: {
      icon: AlertTriangle,
      text: `Backend is missing required config: ${(health?.missing || []).join(', ') || 'unknown'}. Values are hidden.`,
      className: 'bg-amber-900/40 border-amber-500/30 text-amber-100',
    },
  }[state];

  const Icon = copy.icon;
  return (
    <div className={`fixed top-0 inset-x-0 z-[70] border-b px-4 py-2 text-sm flex items-center justify-center gap-2 ${copy.className}`}>
      <Icon size={16} className={state === 'waking' ? 'animate-spin' : ''} />
      <span>{copy.text}</span>
    </div>
  );
}
