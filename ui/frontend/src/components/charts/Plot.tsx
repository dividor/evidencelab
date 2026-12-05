import Plotly from 'plotly.js/lib/core';
import bar from 'plotly.js/lib/bar';
import sankey from 'plotly.js/lib/sankey';
import createPlotlyComponent from 'react-plotly.js/factory';

// The charts' <Plot> component, built from only the chart types the app draws
// (plotly.js's documented custom bundle). Scatter comes with the core.
//
// react-plotly.js's default export loads every chart type plotly.js has. That
// is about 7 MB of script, including the map charts' maplibre-gl, whose
// worker code calls eval. The site's Content-Security-Policy forbids eval, and
// the app has no maps. Register another chart type here before using it.
Plotly.register([bar, sankey]);

const Plot = createPlotlyComponent(Plotly);

export default Plot;
