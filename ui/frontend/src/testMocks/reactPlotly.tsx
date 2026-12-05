import React from 'react';

// Test stand-in for the charts' <Plot> (src/components/charts/Plot.tsx).
// plotly.js draws with browser features jsdom doesn't have, so any test that
// renders a chart would crash. src/setupTests.ts puts this in place for every
// test; tests that need to assert on the plotted data mock the module
// themselves with a prop-capturing factory.
const Plot: React.FC = () => <div data-testid="plot" />;

export default Plot;
