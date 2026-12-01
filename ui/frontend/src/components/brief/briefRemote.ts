import {
  BRIEF_CITATIONS_VERSION,
  BRIEF_HISTORY_KEY,
  BRIEF_MIGRATED_KEY,
  BriefContentRead,
  BriefListItem,
  RemoteBrief,
  SavedBrief,
} from './briefTypes';
import { createBrief } from './briefCentralApi';

/**
 * Mapping helpers between the server brief models and the local SavedBrief
 * shape the Brief UI already uses, plus the one-time localStorage migration.
 */

// A compact server row as a SavedBrief "stub": everything the history rail
// needs; `sections` stays empty until the full brief is fetched on open.
export const listItemToStub = (item: BriefListItem): SavedBrief => ({
  id: item.id,
  title: item.title,
  query: item.query || '',
  date: Date.parse(item.updated_at) || Date.now(),
  sectionCount: item.section_count,
  sourceCount: item.source_count,
  sections: [],
  voiceId: item.voice_profile_id,
});

// The server returns the brief as the API renders it (renumbered sections and
// References); re-stamp the server id so local state and server rows stay
// keyed identically.
export const remoteToRead = (remote: RemoteBrief): BriefContentRead => ({
  ...remote.content,
  id: remote.id,
  title: remote.title,
  query: remote.query || remote.content.query || '',
  voiceId: remote.voice_profile_id,
  versionCount: remote.version_count,
  sourceFilterInfo: {
    labels: remote.source_filter_labels ?? [],
    problems: remote.source_filter_problems ?? [],
    otherSources: remote.sections_with_other_sources ?? [],
    searchSettings: remote.search_settings ?? null,
    settingLabels: remote.search_setting_labels ?? [],
  },
});

/**
 * One-time migration: upload any briefs from the user's localStorage bucket to
 * the server, then mark the bucket migrated (per user) so this never repeats.
 * Returns the number of briefs uploaded.
 */
export const migrateLocalBriefs = async (
  userKey: string,
  dataSource: string | null,
): Promise<number> => {
  const migratedKey = `${BRIEF_MIGRATED_KEY}_u_${userKey}`;
  try {
    if (localStorage.getItem(migratedKey)) return 0;
  } catch {
    return 0;
  }
  const bucketKey = `${BRIEF_HISTORY_KEY}_u_${userKey}`;
  let entries: SavedBrief[] = [];
  try {
    const raw = localStorage.getItem(bucketKey);
    entries = raw ? (JSON.parse(raw) as SavedBrief[]) : [];
  } catch {
    entries = [];
  }
  let uploaded = 0;
  for (const entry of entries) {
    if (!entry.sections?.length) continue;
    // A brief saved before citation format 2 is converted by the server on
    // the way in — explicitly, never read as it is.
    await createBrief({
      title: entry.title,
      query: entry.query || null,
      dataSource,
      voiceProfileId: entry.voiceId ?? null,
      content: entry,
      convert: entry.citationsVersion !== BRIEF_CITATIONS_VERSION,
    });
    uploaded += 1;
  }
  try {
    localStorage.setItem(migratedKey, String(Date.now()));
  } catch {
    /* storage may be unavailable; migration simply reruns next session */
  }
  return uploaded;
};
