import JSZip from 'jszip';

/**
 * The addresses the hyperlinks in one part of a Word file open, one per
 * link, in document order. The part is the body ('document') unless another
 * is named, such as 'footnotes'.
 *
 * A link's address is in the relationships part. The docx package writes the
 * part after "#" (such as "page=26") as the link's w:anchor instead, and Word
 * adds it back, after a "#", when it opens the link (MS-OI29500, "hyperlink").
 * This joins the two the same way.
 */
export const wordLinks = async (zip: JSZip, part = 'document'): Promise<string[]> => {
  const rels = await zip.file(`word/_rels/${part}.xml.rels`)!.async('string');
  const body = await zip.file(`word/${part}.xml`)!.async('string');
  const targets = new Map(
    [...rels.matchAll(/<Relationship\b[^>]*\bId="([^"]+)"[^>]*\bTarget="([^"]*)"/g)].map(
      ([, id, target]) => [id, target],
    ),
  );
  return [...body.matchAll(/<w:hyperlink\b([^>]*)>/g)].flatMap(([, attributes]) => {
    const id = /\br:id="([^"]+)"/.exec(attributes)?.[1];
    if (!id) return [];
    const anchor = /\bw:anchor="([^"]*)"/.exec(attributes)?.[1];
    const target = targets.get(id) ?? '';
    return [anchor ? `${target}#${anchor}` : target];
  });
};
