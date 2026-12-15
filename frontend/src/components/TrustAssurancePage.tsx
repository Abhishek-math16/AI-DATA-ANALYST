import { useEffect, useState, type ReactNode } from 'react';
import { Activity, CheckCircle2, ChevronRight, CircleAlert, ClipboardCheck, Download, FileText, Filter, LayoutDashboard, Menu, RefreshCw, ShieldCheck } from 'lucide-react';
import { downloadTrustReport, getTrustReport, getTrustSection, type TrustFilters, type TrustSection } from '../api';

type Props = {
  section: TrustSection;
  onOpenNavigation: () => void;
  onNavigate: (section: TrustSection) => void;
};

type TrustRow = Record<string, unknown>;
type TrustData = {
  summary?: Record<string, number | string>;
  latest_activity?: TrustRow[];
  controls?: TrustRow[];
  evaluations?: TrustRow[];
  reports?: TrustRow[];
  activity?: TrustRow[];
  policy_version?: string;
  kill_switch_active?: boolean;
};

const sections: { id: TrustSection; label: string; icon: typeof ShieldCheck }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'safety', label: 'AI Safety', icon: ShieldCheck },
  { id: 'evaluations', label: 'AI Evaluations', icon: ClipboardCheck },
  { id: 'governance', label: 'AI Governance', icon: CheckCircle2 },
  { id: 'reporting', label: 'AI Reporting', icon: FileText },
];

function Status({ value }: { value?: string }) {
  const status = value || 'NOT_EVALUATED';
  const tone = status === 'PASSED' || status === 'GENERATED' || status === 'COMPLETED' ? 'good' : status === 'WARNING' || status === 'NOT_EVALUATED' || status === 'NOT_APPLICABLE' ? 'warn' : 'bad';
  return <span className={`trust-status ${tone}`}>{status.replaceAll('_', ' ')}</span>;
}

function MetricCard({ label, value, detail }: { label: string; value: string | number; detail?: string }) {
  return <article className="trust-metric-card"><span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</article>;
}

export default function TrustAssurancePage({ section, onOpenNavigation, onNavigate }: Props) {
  const [data, setData] = useState<TrustData | null>(null);
  const [detail, setDetail] = useState<TrustRow | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [downloadStatus, setDownloadStatus] = useState('');
  const [downloading, setDownloading] = useState<string | null>(null);
  const [filters, setFilters] = useState<TrustFilters>({});
  const [reload, setReload] = useState(0);

  const statusOptions = section === 'overview' || section === 'reporting'
    ? ['completed', 'blocked', 'error']
    : ['passed', 'failed', 'blocked', 'warning', 'not_applicable', 'not_evaluated', 'error'];

  useEffect(() => {
    let current = true;
    getTrustSection(section, filters)
      .then((result) => { if (current) setData(result as TrustData); })
      .catch((err: unknown) => {
        const message = typeof err === 'object' && err !== null && 'response' in err
          ? String((err as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'Unable to load assurance evidence.')
          : 'Unable to load assurance evidence.';
        if (current) { setData(null); setError(message); }
      })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [section, filters, reload]);

  const openReport = async (reportId: string) => {
    try { setDetail(await getTrustReport(reportId) as TrustRow); setError(''); }
    catch { setError('Unable to load this report.'); }
  };

  const downloadReportFile = async (reportId: string, format: 'json' | 'pdf' | 'docx' | 'csv' | 'html') => {
    setDownloading(`${reportId}:${format}`);
    setDownloadStatus(`Preparing ${format.toUpperCase()} report…`);
    try { await downloadTrustReport(reportId, format); setError(''); setDownloadStatus(`${format.toUpperCase()} report downloaded.`); }
    catch { setError(`Could not download the ${format.toUpperCase()} report. Please try again.`); setDownloadStatus(''); }
    finally { setDownloading(null); }
  };

  const setFilter = (key: keyof TrustFilters, value: string) => {
    setLoading(true); setError('');
    setFilters((current) => ({ ...current, [key]: value || undefined }));
  };

  const navigateSection = (nextSection: TrustSection) => {
    setLoading(true);
    setError('');
    setDetail(null);
    onNavigate(nextSection);
  };

  return <main className="trust-main">
      <header className="trust-header">
        <button className="app-mobile-menu" onClick={onOpenNavigation} aria-label="Open navigation"><Menu size={18} /></button><div className="trust-header-actions"><button className="trust-refresh" onClick={() => { setError(''); setDetail(null); setDownloadStatus(''); setLoading(true); setReload((value) => value + 1); }} disabled={loading}><RefreshCw size={15} className={loading ? 'animate-spin' : ''} /> Refresh</button></div>
      </header>

      <section className="trust-content">
        <div className="trust-page-intro"><div><h2>{section === 'overview' ? 'Current analysis evidence' : section === 'safety' ? 'Guardrail execution evidence' : section === 'evaluations' ? 'Evaluation results and thresholds' : section === 'governance' ? 'Policy and access evidence' : 'Current assurance report'}</h2><p>Showing evidence from your latest analysis since the backend started.</p></div><div className="trust-assurance-badge"><Activity size={15} /> Current run</div></div>

        <div className="trust-filter-bar">
          <label><Filter size={15} /><select aria-label="Execution status" value={filters.status || ''} onChange={(event) => setFilter('status', event.target.value)}><option value="">All statuses</option>{statusOptions.map((value) => <option key={value} value={value}>{value.replaceAll('_', ' ')}</option>)}</select></label>
          {section === 'safety' && <label><ShieldCheck size={15} /><input aria-label="Search guardrail" placeholder="Control or guardrail" value={filters.control || ''} onChange={(event) => setFilter('control', event.target.value)} /></label>}
          {section === 'evaluations' && <label><ClipboardCheck size={15} /><input aria-label="Search metric" placeholder="Metric name" value={filters.metric || ''} onChange={(event) => setFilter('metric', event.target.value)} /></label>}
        </div>

        {error && <div className="trust-error" role="alert"><CircleAlert size={17} />{error}</div>}
        {downloadStatus && <p className="trust-download-status" role="status" aria-live="polite">{downloadStatus}</p>}
        {loading ? <div className="trust-empty">Loading current analysis evidence…</div> : !error && data && <>
          {section === 'overview' && <>
            <div className="trust-metrics-grid">
              <MetricCard label="Analysis requests" value={data.summary?.analysis_requests ?? 0} />
              <MetricCard label="Safety checks" value={data.summary?.safety_checks ?? 0} detail={`${data.summary?.safety_failures ?? 0} failed, blocked, or errored`} />
              <MetricCard label="Blocked requests" value={data.summary?.blocked_requests ?? 0} />
              <MetricCard label="Evaluation records" value={data.summary?.evaluation_records ?? 0} detail={`${data.summary?.evaluation_failures ?? 0} failed`} />
              <MetricCard label="Governance results" value={data.summary?.governance_controls ?? 0} />
              <MetricCard label="Reports generated" value={data.summary?.reports_generated ?? 0} detail={`${data.summary?.report_errors ?? 0} report errors`} />
              <MetricCard label="LLM evaluator runs" value={data.summary?.evaluator_executions ?? 0} detail="Completed configured-provider evaluations" />
              <MetricCard label="Assurance status" value={data.summary?.assurance_status || 'NO_EVIDENCE'} />
            </div>
            {data.summary?.evaluator_executions === 0 && <p className="trust-note">No completed LLM evaluator runs are recorded yet. Evaluations use the configured analysis provider and require a successful query, generated answer, and available provider.</p>}
            <div className="trust-section-links">{sections.filter((item) => item.id !== 'overview').map((item) => <button key={item.id} onClick={() => navigateSection(item.id)}><span>{item.label}</span><ChevronRight size={16} /></button>)}</div>
            <RecordTable title="Latest activity" rows={data.latest_activity || []} columns={['timestamp', 'trace_id', 'dataset_name', 'status', 'report_id']} onSelect={(row) => typeof row.report_id === 'string' && openReport(row.report_id)} />
          </>}

          {section === 'safety' && <>
            <p className="trust-note">Search for Azure to find Azure AI Content Safety checks. Select a row to see the category scores and blocking threshold when available.</p>
            <RecordTable title="Guardrail executions" rows={data.controls || []} columns={['timestamp', 'guardrail_id', 'name', 'status', 'result', 'trace_id', 'dataset_name']} onSelect={setDetail} />
          </>}
          {section === 'evaluations' && <><p className="trust-note">Numerical faithfulness is the existing G13 verification against query/KPI/forecast evidence. LLM judge metrics run through the configured provider and are marked NOT_EVALUATED if the question, answer, successful query evidence, or provider is unavailable.</p><RecordTable title="Evaluation results" rows={data.evaluations || []} columns={['timestamp', 'name', 'status', 'score_pct', 'threshold_pct', 'explanation', 'evaluator_status', 'trace_id']} onSelect={setDetail} /></>}
          {section === 'governance' && <><div className="trust-policy-banner"><strong>Policy {data.policy_version}</strong><span>AI Kill Switch: <Status value={data.kill_switch_active ? 'BLOCKED' : 'PASSED'} /></span></div><RecordTable title="Governance control evidence" rows={data.controls || []} columns={['timestamp', 'name', 'status', 'evidence', 'trace_id', 'dataset_name']} onSelect={setDetail} /><RecordTable title="Governance activity" rows={data.activity || []} columns={['timestamp', 'trace_id', 'dataset_name', 'status', 'report_id']} onSelect={(row) => typeof row.report_id === 'string' && openReport(row.report_id)} /></>}
          {section === 'reporting' && <RecordTable title="Assurance reports" rows={data.reports || []} columns={['timestamp', 'report_id', 'trace_id', 'dataset_name', 'status', 'report_status']} onSelect={(row) => typeof row.report_id === 'string' && openReport(row.report_id)} renderActions={(row) => typeof row.report_id === 'string' && <div className="trust-row-actions"><button onClick={() => openReport(row.report_id as string)}>Details</button>{(['pdf', 'docx', 'csv', 'json', 'html'] as const).map((format) => <button key={format} disabled={Boolean(downloading)} onClick={() => downloadReportFile(row.report_id as string, format)}><Download size={13} />{downloading === `${row.report_id}:${format}` ? 'Preparing…' : format.toUpperCase()}</button>)}</div>} />}
          {detail && <div className="trust-detail-panel"><div><h3>Trace evidence · {String(detail.trace_id || '')}</h3><button onClick={() => setDetail(null)} aria-label="Close evidence details">Close</button></div>{Boolean(detail.integrity_sha256) && <p>Integrity SHA-256: <code>{String(detail.integrity_sha256)}</code></p>}<pre>{JSON.stringify(detail, null, 2)}</pre></div>}
        </>}
      </section>
    </main>;
}

function RecordTable({ title, rows, columns, onSelect, renderActions }: { title: string; rows: TrustRow[]; columns: string[]; onSelect?: (row: TrustRow) => void; renderActions?: (row: TrustRow) => ReactNode }) {
  return <section className="trust-table-section"><h3>{title} <span>{rows.length}</span></h3>{rows.length === 0 ? <div className="trust-empty">No matching evidence for the current run.</div> : <div className="trust-table-wrap"><table><thead><tr>{columns.map((key) => <th key={key}>{key.replaceAll('_', ' ')}</th>)}{renderActions && <th>Downloads</th>}</tr></thead><tbody>{rows.map((row, index) => <tr key={`${String(row.trace_id || row.report_id || index)}-${String(row.guardrail_id || row.name || '')}`} onClick={() => onSelect?.(row)} onKeyDown={(event) => { if (onSelect && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); onSelect(row); } }} tabIndex={onSelect ? 0 : undefined} className={onSelect ? 'trust-clickable-row' : ''}>{columns.map((key) => <td key={key}>{key === 'status' || key === 'report_status' || key === 'evaluator_status' ? <Status value={String(row[key] || 'NOT_EVALUATED')} /> : key === 'timestamp' ? (typeof row[key] === 'string' ? new Date(row[key]).toLocaleString() : '—') : row[key] && typeof row[key] === 'object' ? JSON.stringify(row[key]) : String(row[key] ?? '—')}</td>)}{renderActions && <td onClick={(event) => event.stopPropagation()}>{renderActions(row)}</td>}</tr>)}</tbody></table></div>}</section>;
}
