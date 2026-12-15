import type { ComponentType } from 'react';
import Plotly from 'plotly.js-dist-min';
import createPlotlyComponent from 'react-plotly.js/factory';
import type { PlotParams } from 'react-plotly.js';

const createPlot = (createPlotlyComponent as any).default || createPlotlyComponent;
export default createPlot(Plotly) as ComponentType<PlotParams>;
