import { useEffect, useState } from 'react';
import Plot from './Chart';
import {
  Activity,
  X,
  RefreshCw,
  ShieldAlert,
  ExternalLink,
  Download,
  Cpu,
  DollarSign,
  Clock,
  CheckCircle2,
  AlertTriangle,
  Power,
} from 'lucide-react';
import { getMonitorOverview, toggleKillSwitch } from '../api';

interface AIMonitorModalProps {
  open: boolean;
  onClose: () => void;
  canManageKillSwitch: boolean;
}

export default function AIMonitorModal({ open, onClose, canManageKillSwitch }: AIMonitorModalProps) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [selectedTraceId, setSelectedTraceId] = useState<string | null>(null);

  const loadData = async () => {
    setLoading(true);
    try {
      const res = await getMonitorOverview(50);
      setData(res);
      if (res.traces?.length > 0 && !selectedTraceId) {
        setSelectedTraceId(res.traces[0].trace_id);
      }
    } catch {
      // ignore transient errors
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) loadData();
  }, [open]);

  if (!open) return null;

  const summary = data?.summary || {};
  const traces = data?.traces || [];
  const selectedTrace = traces.find((t: any) => t.trace_id === selectedTraceId) || traces[0] || null;
  const byProvider = data?.by_provider || [];
  const byCallType = data?.by_call_type || [];

  const handleToggleKill = async () => {
    const nextState = !data?.kill_switch_active;
    const res = await toggleKillSwitch(nextState);
    setData((prev: any) => (prev ? { ...prev, kill_switch_active: res.kill_switch_active } : prev));
  };

  const handleDownloadAudit = () => {
    if (!data) return;
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `ai_monitor_audit_${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-[2px] flex items-center justify-center p-4">
      <div className="bg-[#F6F6F4] border border-stone-200 rounded-2xl w-full max-w-6xl h-[90vh] flex flex-col shadow-2xl overflow-hidden">
        {/* TOP HEADER */}
        <div className="bg-white border-b border-stone-200 px-6 py-4 flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-[#176B63] text-white flex items-center justify-center">
              <Activity className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-stone-900">
                AI Observability & Token Monitor
              </h2>
              <p className="text-[11px] text-stone-500">
                Real-time per-call token accounting, USD cost tracking, guardrails & Langfuse telemetry
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* Langfuse Status Pill */}
            <a
              href={data?.langfuse_url || 'https://cloud.langfuse.com'}
              target="_blank"
              rel="noreferrer"
              className={`inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg border transition ${
                data?.langfuse_enabled
                  ? 'bg-[#E6F2F0] border-[#176B63]/30 text-[#176B63]'
                  : 'bg-stone-50 border-stone-200 text-stone-600'
              }`}
            >
              <span
                className={`w-2 h-2 rounded-full ${
                  data?.langfuse_enabled ? 'bg-[#176B63]' : 'bg-amber-500'
                }`}
              />
              {data?.langfuse_enabled ? 'Langfuse Connected' : 'Local SQLite Mode (Add Langfuse keys)'}
              <ExternalLink className="w-3 h-3" />
            </a>

            {/* Kill Switch */}
            {canManageKillSwitch && <button
              onClick={handleToggleKill}
              className={`inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg border transition cursor-pointer ${
                data?.kill_switch_active
                  ? 'bg-red-600 text-white border-red-700'
                  : 'bg-white hover:bg-red-50 text-red-600 border-red-200'
              }`}
            >
              <Power className="w-3.5 h-3.5" />
              {data?.kill_switch_active ? 'AI Paused (Resume)' : 'Kill Switch'}
            </button>}

            <button
              onClick={handleDownloadAudit}
              className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg bg-white hover:bg-stone-50 border border-stone-200 text-stone-700 cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              Audit JSON
            </button>

            <button
              onClick={loadData}
              className="p-2 rounded-lg bg-white hover:bg-stone-100 border border-stone-200 text-stone-600 cursor-pointer"
              title="Refresh"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>

            <button
              onClick={onClose}
              className="p-2 rounded-lg bg-white hover:bg-stone-100 border border-stone-200 text-stone-600 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* BODY */}
        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {/* KPI STRIP */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            <div className="bg-white border border-stone-200 rounded-xl p-3.5">
              <p className="text-[11px] text-stone-500 flex items-center gap-1">
                <Activity className="w-3 h-3 text-[#176B63]" /> Total Traces
              </p>
              <p className="text-xl font-semibold text-stone-900 mt-1">{summary.total_runs ?? 0}</p>
            </div>
            <div className="bg-white border border-stone-200 rounded-xl p-3.5">
              <p className="text-[11px] text-stone-500 flex items-center gap-1">
                <Cpu className="w-3 h-3 text-[#176B63]" /> Total Tokens
              </p>
              <p className="text-xl font-semibold text-stone-900 mt-1">
                {(summary.total_tokens ?? 0).toLocaleString()}
              </p>
              <p className="text-[10px] text-stone-400">
                In {(summary.total_input_tokens ?? 0).toLocaleString()} · Out{' '}
                {(summary.total_output_tokens ?? 0).toLocaleString()}
              </p>
            </div>
            <div className="bg-white border border-stone-200 rounded-xl p-3.5">
              <p className="text-[11px] text-stone-500 flex items-center gap-1">
                <DollarSign className="w-3 h-3 text-[#176B63]" /> Est. Cost
              </p>
              <p className="text-xl font-semibold text-stone-900 mt-1">
                ${(summary.total_cost_usd ?? 0).toFixed(5)}
              </p>
            </div>
            <div className="bg-white border border-stone-200 rounded-xl p-3.5">
              <p className="text-[11px] text-stone-500 flex items-center gap-1">
                <Clock className="w-3 h-3 text-[#176B63]" /> Avg Latency
              </p>
              <p className="text-xl font-semibold text-stone-900 mt-1">
                {((summary.avg_latency_ms ?? 0) / 1000).toFixed(2)}s
              </p>
            </div>
            <div className="bg-white border border-stone-200 rounded-xl p-3.5">
              <p className="text-[11px] text-stone-500 flex items-center gap-1">
                <ShieldAlert className="w-3 h-3 text-amber-600" /> Guardrail Blocks
              </p>
              <p className="text-xl font-semibold text-stone-900 mt-1">
                {summary.blocked_runs ?? 0}{' '}
                <span className="text-xs font-normal text-stone-400">
                  ({summary.block_rate_pct ?? 0}%)
                </span>
              </p>
            </div>
            <div className="bg-white border border-stone-200 rounded-xl p-3.5">
              <p className="text-[11px] text-stone-500 flex items-center gap-1">
                <CheckCircle2 className="w-3 h-3 text-[#176B63]" /> Faithfulness
              </p>
              <p className="text-xl font-semibold text-[#176B63] mt-1">
                {summary.avg_faithfulness_pct ?? 100}%
              </p>
            </div>
          </div>

          {/* ANALYTICS CHARTS: Tokens by Call Type + Provider Split */}
          <div className="grid md:grid-cols-2 gap-4">
            <div className="bg-white border border-stone-200 rounded-2xl p-4">
              <p className="text-xs font-semibold text-stone-800 mb-2">
                Tokens by Agent Call (Input vs Output)
              </p>
              {byCallType.length === 0 ? (
                <p className="text-xs text-stone-400 py-10 text-center">No LLM calls logged yet.</p>
              ) : (
                <Plot
                  data={[
                    {
                      type: 'bar',
                      name: 'Input Tokens',
                      x: byCallType.map((c: any) => c.call_name),
                      y: byCallType.map((c: any) => c.input_tokens),
                      marker: { color: '#176B63' },
                    },
                    {
                      type: 'bar',
                      name: 'Output Tokens',
                      x: byCallType.map((c: any) => c.call_name),
                      y: byCallType.map((c: any) => c.output_tokens),
                      marker: { color: '#2A9D8F' },
                    },
                  ]}
                  layout={{
                    barmode: 'stack',
                    autosize: true,
                    margin: { t: 10, l: 45, r: 15, b: 35 },
                    legend: { orientation: 'h', y: -0.25 },
                    paper_bgcolor: '#ffffff',
                    plot_bgcolor: '#ffffff',
                  }}
                  useResizeHandler
                  style={{ width: '100%', height: '210px' }}
                  config={{ responsive: true, displayModeBar: false }}
                />
              )}
            </div>

            <div className="bg-white border border-stone-200 rounded-2xl p-4">
              <p className="text-xs font-semibold text-stone-800 mb-2">
                Tokens & Cost by Provider / Model
              </p>
              {byProvider.length === 0 ? (
                <p className="text-xs text-stone-400 py-10 text-center">No provider usage yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left border-collapse">
                    <thead>
                      <tr className="border-b border-stone-200 text-stone-500">
                        <th className="py-2">Provider (Model)</th>
                        <th className="py-2 text-right">Calls</th>
                        <th className="py-2 text-right">Tokens</th>
                        <th className="py-2 text-right">Cost ($)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {byProvider.map((p: any) => (
                        <tr key={p.name} className="border-b border-stone-100">
                          <td className="py-2 font-medium text-stone-800">{p.name}</td>
                          <td className="py-2 text-right">{p.calls}</td>
                          <td className="py-2 text-right">{p.tokens.toLocaleString()}</td>
                          <td className="py-2 text-right font-mono text-[#176B63]">
                            ${p.cost_usd.toFixed(6)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {/* TRACE EXPLORER + PER-CALL INSPECTOR */}
          <div className="grid lg:grid-cols-12 gap-4">
            {/* Left: Trace List */}
            <div className="lg:col-span-5 bg-white border border-stone-200 rounded-2xl overflow-hidden flex flex-col max-h-[420px]">
              <div className="px-4 py-3 border-b border-stone-200 bg-stone-50 text-xs font-semibold text-stone-700">
                Recent Traces ({traces.length})
              </div>
              <div className="overflow-y-auto divide-y divide-stone-100">
                {traces.length === 0 ? (
                  <p className="p-6 text-xs text-stone-400 text-center">
                    Run an analysis to populate traces here.
                  </p>
                ) : (
                  traces.map((t: any) => {
                    const active = selectedTrace?.trace_id === t.trace_id;
                    return (
                      <button
                        key={t.trace_id}
                        onClick={() => setSelectedTraceId(t.trace_id)}
                        className={`w-full text-left px-4 py-3 transition cursor-pointer ${
                          active ? 'bg-[#E6F2F0]/70' : 'hover:bg-stone-50'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-medium text-stone-900 truncate">
                            {t.question}
                          </span>
                          <span
                            className={`text-[10px] font-medium px-2 py-0.5 rounded-full shrink-0 ${
                              t.guardrail_blocked
                                ? 'bg-red-100 text-red-700'
                                : 'bg-[#E6F2F0] text-[#176B63]'
                            }`}
                          >
                            {t.status}
                          </span>
                        </div>
                        <div className="flex items-center justify-between text-[11px] text-stone-500 mt-1">
                          <span>
                            {t.total_tokens.toLocaleString()} tok · ${t.cost_usd.toFixed(5)}
                          </span>
                          <span>{(t.latency_ms / 1000).toFixed(2)}s</span>
                        </div>
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            {/* Right: Selected Trace Per-Call Breakdown */}
            <div className="lg:col-span-7 bg-white border border-stone-200 rounded-2xl p-4 space-y-4 max-h-[420px] overflow-y-auto">
              {!selectedTrace ? (
                <p className="text-xs text-stone-400 text-center py-12">
                  Select a trace on the left to inspect every LLM call, token count, and cost.
                </p>
              ) : (
                <>
                  <div className="flex flex-wrap items-start justify-between gap-2 border-b border-stone-100 pb-3">
                    <div>
                      <p className="text-xs font-semibold text-stone-900">{selectedTrace.question}</p>
                      <p className="text-[11px] text-stone-500 mt-0.5">
                        Trace ID: <code className="font-mono">{selectedTrace.trace_id.slice(0, 12)}</code> ·
                        Intent: <strong>{selectedTrace.intent_mode}</strong> · Dataset:{' '}
                        {selectedTrace.dataset_name}
                      </p>
                    </div>
                    {selectedTrace.langfuse_synced && (
                      <span className="text-[10px] font-medium px-2 py-0.5 rounded-full bg-[#E6F2F0] text-[#176B63]">
                        Synced to Langfuse
                      </span>
                    )}
                  </div>

                  {/* Per-Call Token & Cost Table */}
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-400 mb-2">
                      Per-Call LLM Breakdown ({selectedTrace.llm_calls.length} calls)
                    </p>
                    {selectedTrace.llm_calls.length === 0 ? (
                      <p className="text-xs text-stone-500 bg-stone-50 p-3 rounded-xl">
                        Executed 100% locally (0 external LLM tokens used — $0.000000).
                      </p>
                    ) : (
                      <div className="overflow-x-auto border border-stone-200 rounded-xl">
                        <table className="w-full text-xs text-left border-collapse">
                          <thead>
                            <tr className="bg-stone-50 border-b border-stone-200 text-stone-500">
                              <th className="py-2 px-3">Call</th>
                              <th className="py-2 px-3">Provider / Model</th>
                              <th className="py-2 px-3 text-right">In</th>
                              <th className="py-2 px-3 text-right">Out</th>
                              <th className="py-2 px-3 text-right">Cost ($)</th>
                              <th className="py-2 px-3 text-right">Latency</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedTrace.llm_calls.map((c: any) => (
                              <tr key={c.id} className="border-b border-stone-100">
                                <td className="py-2 px-3 font-medium text-stone-800">{c.call_name}</td>
                                <td className="py-2 px-3 text-stone-600">
                                  {c.provider} / <span className="font-mono text-[11px]">{c.model_name}</span>
                                  {c.status !== 'success' && (
                                    <span className="ml-1.5 text-[10px] text-red-600 font-semibold">
                                      (fallback)
                                    </span>
                                  )}
                                </td>
                                <td className="py-2 px-3 text-right">{c.input_tokens.toLocaleString()}</td>
                                <td className="py-2 px-3 text-right">{c.output_tokens.toLocaleString()}</td>
                                <td className="py-2 px-3 text-right font-mono text-[#176B63]">
                                  ${c.cost_usd.toFixed(6)}
                                </td>
                                <td className="py-2 px-3 text-right">{c.latency_ms} ms</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>

                  {/* Pipeline Steps */}
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-400 mb-2">
                      Agent Execution Steps
                    </p>
                    <ul className="space-y-1.5">
                      {(selectedTrace.execution_steps || []).map((s: any, i: number) => (
                        <li
                          key={i}
                          className="flex items-center justify-between text-xs bg-stone-50 rounded-lg px-3 py-2"
                        >
                          <span className="flex items-center gap-2 text-stone-700">
                            {s.status === 'completed' ? (
                              <CheckCircle2 className="w-3.5 h-3.5 text-[#176B63]" />
                            ) : (
                              <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                            )}
                            <strong>{s.step}:</strong> {s.detail}
                          </span>
                          <span className="text-[11px] text-stone-400 shrink-0">{s.duration_ms} ms</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
