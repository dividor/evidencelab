import { sectionCheckCounts } from '../components/admin/testing/BriefCheckDetail';
import type { BriefCitationCheckDetail } from '../types/testing';

const detail = (fields: Record<string, unknown>) => fields as unknown as BriefCitationCheckDetail;

describe('BriefCheckDetail: sectionCheckCounts', () => {
  test('counts sections from the progress and the pass, fail and error counts', () => {
    const counts = sectionCheckCounts(detail({
      summary_stats: { progress: { completed: 2, total: 6 }, section_counts: { pass: 3, fail: 2, error: 1 } },
      section_results: [{}, {}],
    }));

    expect(counts).toEqual({ total: 6, passed: 3, failed: 2, errored: 1 });
  });

  test('without progress, the total is the number of section results', () => {
    expect(sectionCheckCounts(detail({ summary_stats: {}, section_results: [{}, {}, {}] })).total).toBe(3);
  });

  test('a check with no statistics yet has no counts', () => {
    expect(sectionCheckCounts(detail({ summary_stats: null }))).toEqual({
      total: undefined,
      passed: undefined,
      failed: undefined,
      errored: undefined,
    });
  });
});
