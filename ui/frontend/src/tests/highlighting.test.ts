/**
 * Unit tests for semantic highlighting functionality
 */

import type { Mock } from 'vitest';
import { findSemanticMatches } from '../utils/textHighlighting';

// Mock fetch for testing
global.fetch = vi.fn();

describe('Semantic Highlighting', () => {
  beforeEach(() => {
    (fetch as Mock).mockClear();
  });

  test('findSemanticMatches returns highlights from API', async () => {
    const phrase = 'The project used satellite data from GEMS.';
    const mockResponse = {
      matches: [
        {
          text: phrase
        }
      ]
    };

    (fetch as Mock).mockResolvedValueOnce({
      ok: true,
      json: async () => mockResponse
    });

    const text = 'Background text here. The project used satellite data from GEMS. More text follows.';
    const query = 'satellite';
    const threshold = 0.4;

    const result = await findSemanticMatches(text, query, threshold);

    expect(result).toHaveLength(1);
    expect(result[0].start).toBe(text.indexOf(phrase));
    expect(result[0].end).toBe(text.indexOf(phrase) + phrase.length);
    expect(result[0].matchedText).toBe(phrase);
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/highlight'),
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({ 'Content-Type': 'application/json' })
      })
    );
    const sentBody = JSON.parse((fetch as Mock).mock.calls[0][1].body);
    expect(sentBody).toMatchObject({
      query: query,
      text: text,
      highlight_type: 'semantic',
      semantic_threshold: threshold
    });
    // The session id rides along so the API can add this call's token usage
    // to the visitor's total for the day. No search id is sent: a highlight
    // call is not logged as activity of its own.
    expect(typeof sentBody.session_id).toBe('string');
    expect(sentBody).not.toHaveProperty('search_id');
  });

  test('findSemanticMatches handles empty response', async () => {
    (fetch as Mock).mockResolvedValueOnce({
      ok: true,
      json: async () => ({ matches: [] })
    });

    const result = await findSemanticMatches('Some text', 'query', 0.4);
    expect(result).toHaveLength(0);
  });

  test('findSemanticMatches handles API error gracefully', async () => {
    (fetch as Mock).mockResolvedValueOnce({
      ok: false,
      statusText: 'Internal Server Error'
    });

    const result = await findSemanticMatches('Some text', 'query', 0.4);
    expect(result).toHaveLength(0);
  });

  test('findSemanticMatches handles network error gracefully', async () => {
    (fetch as Mock).mockRejectedValueOnce(new Error('Network error'));

    const result = await findSemanticMatches('Some text', 'query', 0.4);
    expect(result).toHaveLength(0);
  });

  test('findSemanticMatches returns empty array for empty query', async () => {
    const result = await findSemanticMatches('Some text', '', 0.4);
    expect(result).toHaveLength(0);
    expect(fetch).not.toHaveBeenCalled();
  });

  test('findSemanticMatches returns empty array for empty text', async () => {
    const result = await findSemanticMatches('', 'query', 0.4);
    expect(result).toHaveLength(0);
    expect(fetch).not.toHaveBeenCalled();
  });
});
