'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '@/lib/auth';
import { api } from '@/lib/api';
import { ArrowRight, Github, ShieldCheck } from 'lucide-react';

export default function WelcomePage() {
  const { demoLogin } = useAuth();
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function tryDemo() {
    setLoading(true);
    setError(null);
    try {
      await demoLogin();
      const result = await api.startDemoPipeline();
      router.push(`/pipelines/${result.pipeline_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start the demo');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-am-dark text-gray-200 flex items-center justify-center px-6">
      <div className="max-w-3xl w-full text-center space-y-8">
        <div className="w-16 h-16 mx-auto rounded-2xl bg-gradient-to-br from-am-accent to-purple-600 flex items-center justify-center text-2xl font-bold text-white">
          A
        </div>
        <div className="space-y-3">
          <h1 className="text-4xl md:text-5xl font-bold text-white">AutoMaintainer</h1>
          <p className="text-lg text-am-muted">
            Turns a GitHub issue into a reviewed code change and a draft pull request, with a human approval step.
          </p>
        </div>
        <div className="flex flex-col sm:flex-row gap-3 justify-center">
          <button
            onClick={tryDemo}
            disabled={loading}
            className="px-6 py-3 rounded-lg bg-gradient-to-r from-am-accent to-purple-600 text-white font-medium disabled:opacity-50 inline-flex items-center justify-center gap-2"
          >
            {loading ? 'Starting demo…' : 'Try the demo'}
            <ArrowRight size={16} />
          </button>
          <a
            href="/login"
            className="px-6 py-3 rounded-lg border border-am-border text-gray-200 inline-flex items-center justify-center gap-2"
          >
            <Github size={16} />
            Sign in
          </a>
        </div>
        {error && <p className="text-sm text-red-300">{error}</p>}
        <p className="text-xs text-am-muted inline-flex items-center gap-2 justify-center">
          <ShieldCheck size={14} />
          The recruiter demo uses sample data and does not write to GitHub.
        </p>
      </div>
    </div>
  );
}
