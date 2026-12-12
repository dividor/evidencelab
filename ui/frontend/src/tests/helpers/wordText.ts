/**
 * The text a Word document shows, read from its XML: the contents of each
 * <w:t> run in order. Reading the text runs, rather than deleting every tag,
 * leaves out field codes and anything else Word doesn't display.
 */
export const wordText = (xml: string): string =>
  Array.from(xml.matchAll(/<w:t(?:\s[^>]*)?>([^<]*)<\/w:t>/g), (m) => m[1]).join('');
