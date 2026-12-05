import { BriefListItem } from './briefTypes';

const searchWords = (search: string): string[] => search.toLowerCase().split(/\s+/).filter(Boolean);

// True when the fields, read together, contain every word typed.
const containsAll = (fields: Array<string | null | undefined>, words: string[]): boolean => {
  const haystack = fields.filter(Boolean).join(' ').toLowerCase();
  return words.every((w) => haystack.includes(w));
};

/**
 * Filter briefs by the words typed into the library search: a brief matches
 * when its name or its owner's name or email contains every word typed,
 * ignoring case. An empty search matches everything.
 */
export const filterBriefs = (briefs: BriefListItem[], search: string, includeOwner = true): BriefListItem[] => {
  const words = searchWords(search);
  if (!words.length) return briefs;
  return briefs.filter((b) => containsAll(includeOwner ? [b.title, b.owner_name, b.owner_email] : [b.title], words));
};

/**
 * Filter the administrators' list of templates or voice & tone profiles the
 * same way: by the item's name or its owner's name or email.
 */
export const filterLibraryItems = <T extends { name: string; owner_name: string | null; owner_email: string | null }>(
  items: T[],
  search: string,
): T[] => {
  const words = searchWords(search);
  if (!words.length) return items;
  return items.filter((item) => containsAll([item.name, item.owner_name, item.owner_email], words));
};
