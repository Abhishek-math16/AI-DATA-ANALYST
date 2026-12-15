import { lazy, Suspense } from 'react';
import type { PlotParams } from 'react-plotly.js';

const Plot = lazy(() => import('./Plot'));

export default function Chart(props: PlotParams) {
  return (
    <Suspense fallback={<div role="status" className="grid place-items-center text-xs text-stone-500" style={props.style}>Loading chart…</div>}>
      <Plot {...props} />
    </Suspense>
  );
}
