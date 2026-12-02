import React, { useMemo, useState } from 'react';
import { LibraryKind, recordTemplateUse } from './briefCentralApi';
import {
  BriefNewModal,
  BriefVoiceModal,
  NewBriefSubmit,
  VoiceDraft,
  numberHeadings,
} from './BriefCentralModals';
import { IconCopy, IconEdit, IconPlus, IconShare } from './BriefIcons';
import { BriefShareModal, LibraryShareModal } from './BriefShareDialog';
import {
  BriefTemplateModal,
  TemplateDraft,
  draftFromTemplate,
  draftToPayload,
  emptyTemplateDraft,
} from './BriefTemplateModal';
import { filterBriefs, filterLibraryItems } from './briefSearch';
import { BriefListItem, BriefSearchSettingsValues, BriefTemplate, VoiceProfile } from './briefTypes';
import { CentralTab, UseBriefCentralReturn } from './useBriefCentral';
import { WanderingSpinner } from '../WanderingSpinner';
import { SourceSelection } from './briefSources';

/**
 * Brief Central — the Brief tab's landing page. Four tabs: the user's briefs,
 * briefs shared with them (viewer-only), and the templates and voice & tone
 * profiles the user owns or was given. Shared templates and voices are
 * use-only: they can be used or copied, and only their owner edits them.
 */

const formatWhen = (iso: string): string => {
  try {
    const d = new Date(iso);
    return `${d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })} · ${d.toLocaleTimeString(
      undefined,
      { hour: 'numeric', minute: '2-digit' },
    )}`;
  } catch {
    return '';
  }
};

const COPY_FAILED = 'Could not copy';
// The secondary text of a card: a description, a brief's question, a preview.
const CARD_TEXT = 'bc-card-query';

const TAB_LABELS: Record<CentralTab, (c: UseBriefCentralReturn) => string> = {
  mine: (c) => `Saved Briefs (${c.myBriefs.length})`,
  shared: (c) => `Shared with me (${c.sharedBriefs.length})`,
  templates: (c) => `Templates (${c.templates.length})`,
  voices: (c) => `Voice & tone (${c.voices.length})`,
  all: () => 'All Briefs (Admin)',
  allTemplates: () => 'All Templates (Admin)',
  allVoices: () => 'All Voice & Tone (Admin)',
};

// The tabs only administrators see: every brief, template and voice & tone
// profile in the system.
const ADMIN_TABS: CentralTab[] = ['all', 'allTemplates', 'allVoices'];

interface CardAction {
  label: string;
  title: string;
  onClick: () => void;
  icon?: React.ReactNode;
  danger?: boolean;
}

// The footer every Brief Central card shares: a left-aligned details line,
// then the card's main action as a full-width filled button, then the
// smaller actions in one row of equal-width buttons beneath it.
const CardFoot: React.FC<{
  meta: string;
  primary?: CardAction;
  actions: CardAction[];
}> = ({ meta, primary, actions }) => (
  <div className="bc-card-foot bc-lib-foot">
    <div className="bc-lib-meta">{meta}</div>
    <div className="bc-lib-actions">
      {primary && (
        <button className="brief-btn brief-btn-primary bc-use-btn" title={primary.title} onClick={primary.onClick}>
          {primary.icon} {primary.label}
        </button>
      )}
      {actions.length > 0 && (
        <div className="bc-lib-secondary">
          {actions.map((a) => (
            <button
              key={a.label}
              className={`bc-card-act${a.danger ? ' bc-card-act-danger' : ''}`}
              title={a.title}
              onClick={a.onClick}
            >
              {a.icon} {a.label}
            </button>
          ))}
        </div>
      )}
    </div>
  </div>
);

const briefMeta = (brief: BriefListItem, voiceName: string | null, shared: boolean): string => {
  const access = shared
    ? `Shared by ${brief.owner_name}`
    : brief.share_count
      ? `Shared with ${brief.share_count}`
      : 'Private';
  return [access, shared ? null : voiceName, formatWhen(brief.updated_at)].filter(Boolean).join(' · ');
};

// One card for every brief list: Saved Briefs (Share, Delete), Shared with me
// and All Briefs (Copy into your own Saved Briefs).
const BriefCard: React.FC<{
  brief: BriefListItem;
  meta: string;
  openTitle?: string;
  onOpen: () => void;
  onCopy?: () => void;
  onShare?: () => void;
  onDelete?: () => void;
}> = ({ brief, meta, openTitle = 'Open this brief', onOpen, onCopy, onShare, onDelete }) => {
  const actions: CardAction[] = [];
  if (onCopy) {
    actions.push({
      label: 'Copy',
      title: 'Copy this brief into your own Saved Briefs',
      icon: <IconCopy size={12} />,
      onClick: onCopy,
    });
  }
  if (onShare) actions.push({ label: 'Share', title: 'Share this brief', icon: <IconShare size={12} />, onClick: onShare });
  if (onDelete) actions.push({ label: 'Delete', title: 'Delete this brief', danger: true, onClick: onDelete });
  return (
    <div className="bc-card">
      <button className="bc-card-main" onClick={onOpen}>
        <div className="bc-card-title">{brief.title}</div>
        {brief.query && <div className={CARD_TEXT}>{brief.query}</div>}
        <div className="bc-card-meta">
          {brief.section_count} sections · {brief.source_count} sources
        </div>
      </button>
      <CardFoot meta={meta} primary={{ label: 'Open Brief', title: openTitle, onClick: onOpen }} actions={actions} />
    </div>
  );
};

// What an administrators' list says about an item's owner and last change.
interface Owned {
  owner_name: string | null;
  owner_email?: string | null;
  updated_at: string;
}

const ownerText = (item: Owned): string => {
  const name = item.owner_name || 'Unknown owner';
  return item.owner_email && item.owner_email !== name ? `${name} (${item.owner_email})` : name;
};

const adminMeta = (item: Owned): string => `Owner: ${ownerText(item)} · ${formatWhen(item.updated_at)}`;

/** Copy a brief into the user's Saved Briefs, then say so. */
const useBriefCopy = (central: UseBriefCentralReturn) => {
  const [notice, setNotice] = useState<string | null>(null);
  const copy = (brief: BriefListItem) => {
    setNotice(null);
    central
      .copyBrief(brief.id)
      .then((created) => setNotice(`Copied to your Saved Briefs as “${created.title}”.`))
      .catch((e) => central.setError(e instanceof Error ? `${COPY_FAILED}: ${e.message}` : COPY_FAILED));
  };
  return { notice, copy };
};

const CopyNotice: React.FC<{ notice: string | null }> = ({ notice }) =>
  notice ? (
    <div className="bc-notice" role="status">
      {notice}
    </div>
  ) : null;

// Briefs shared with the user: Open (read-only) and Copy into their own.
const SharedBriefsPanel: React.FC<{
  central: UseBriefCentralReturn;
  onOpenBrief: (id: string) => void;
}> = ({ central, onOpenBrief }) => {
  const { notice, copy } = useBriefCopy(central);
  return (
    <>
      <CopyNotice notice={notice} />
      <div className="bc-grid">
        {central.sharedBriefs.map((b) => (
          <BriefCard
            key={b.id}
            brief={b}
            meta={briefMeta(b, null, true)}
            openTitle="Open this brief (read-only)"
            onOpen={() => onOpenBrief(b.id)}
            onCopy={() => copy(b)}
          />
        ))}
      </div>
    </>
  );
};

// A search box over a grid of cards, with a count such as "3 of 12 briefs".
interface SearchableCardsProps<T> {
  items: T[];
  filter: (items: T[], search: string) => T[];
  searchLabel: string;
  placeholder: string;
  // What the cards are, in the plural: "briefs", "templates".
  noun: string;
  empty: string;
  children: (item: T) => React.ReactNode;
}

function SearchableCards<T>({
  items,
  filter,
  searchLabel,
  placeholder,
  noun,
  empty,
  children,
}: SearchableCardsProps<T>) {
  const [search, setSearch] = useState('');
  const shown = useMemo(() => filter(items, search), [items, search, filter]);
  return (
    <>
      <div className="bc-admin-bar">
        <input
          type="search"
          className="bc-input bc-admin-search"
          aria-label={searchLabel}
          placeholder={placeholder}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <span className="bc-admin-count">{shown.length} of {items.length} {noun}</span>
      </div>
      <div className="bc-grid">{shown.map(children)}</div>
      {shown.length === 0 && <div className="bc-empty">{items.length ? `No ${noun} match your search.` : empty}</div>}
    </>
  );
}

const briefsByNameOrOwner = (briefs: BriefListItem[], search: string) => filterBriefs(briefs, search, true);
const briefsByName = (briefs: BriefListItem[], search: string) => filterBriefs(briefs, search, false);

const SearchableBriefs: React.FC<{
  briefs: BriefListItem[];
  includeOwner?: boolean;
  empty: string;
  children: (brief: BriefListItem) => React.ReactNode;
}> = ({ briefs, includeOwner = false, empty, children }) => (
  <SearchableCards
    items={briefs}
    filter={includeOwner ? briefsByNameOrOwner : briefsByName}
    searchLabel={includeOwner ? 'Search all briefs by name or user' : 'Search saved briefs'}
    placeholder={includeOwner ? 'Search by brief name or user' : 'Search by brief name'}
    noun="briefs"
    empty={empty}
  >
    {children}
  </SearchableCards>
);

// The administrators' All Briefs tab: every brief in the system, searchable
// by brief name or owner. Opening someone else's brief is read-only; Copy puts
// a copy in the admin's own Saved Briefs.
const AllBriefsPanel: React.FC<{
  central: UseBriefCentralReturn;
  onOpenBrief: (id: string) => void;
}> = ({ central, onOpenBrief }) => {
  const { notice, copy } = useBriefCopy(central);
  return (
    <>
      <CopyNotice notice={notice} />
      <SearchableBriefs briefs={central.allBriefs} includeOwner empty="There are no briefs yet.">
        {(b) => (
          <BriefCard
            key={b.id}
            brief={b}
            meta={adminMeta(b)}
            openTitle="Open this brief (read-only unless it is yours)"
            onOpen={() => onOpenBrief(b.id)}
            onCopy={() => copy(b)}
          />
        )}
      </SearchableBriefs>
    </>
  );
};

/** Copy a template or voice & tone profile into the user's own, then say so. */
const useLibraryCopy = (
  central: UseBriefCentralReturn,
  copyItem: (id: string) => Promise<{ name: string }>,
  place: string,
) => {
  const [notice, setNotice] = useState<string | null>(null);
  const copy = (id: string) => {
    setNotice(null);
    copyItem(id)
      .then((created) => setNotice(`Copied to your ${place} as “${created.name}”.`))
      .catch((e) => central.setError(e instanceof Error ? `${COPY_FAILED}: ${e.message}` : COPY_FAILED));
  };
  return { notice, copy };
};

// A card in an administrators' library list: the item, who owns it, and Copy.
// Editing, sharing and deleting stay with the owner, so they are not offered.
const AdminLibraryCard: React.FC<{
  name: string;
  description: string | null;
  meta: string;
  copyTitle: string;
  onCopy: () => void;
  children: React.ReactNode;
}> = ({ name, description, meta, copyTitle, onCopy, children }) => (
  <div className="bc-card">
    <div className="bc-card-main bc-card-static">
      <div className="bc-card-title">{name}</div>
      {description && <div className={CARD_TEXT}>{description}</div>}
      {children}
    </div>
    <CardFoot
      meta={meta}
      actions={[{ label: 'Copy', title: copyTitle, icon: <IconCopy size={12} />, onClick: onCopy }]}
    />
  </div>
);

// The administrators' All Templates tab: every template in the system,
// searchable by template name or owner. Copy puts a copy in the admin's own
// Templates, with copies of the voices it uses that the admin was never given.
const AllTemplatesPanel: React.FC<{ central: UseBriefCentralReturn }> = ({ central }) => {
  const { notice, copy } = useLibraryCopy(
    central,
    async (id) => {
      const created = await central.copyTemplate(id);
      // The copy may have brought voices with it.
      void central.refreshVoices();
      return created;
    },
    'Templates',
  );
  return (
    <>
      <CopyNotice notice={notice} />
      <SearchableCards
        items={central.allTemplates}
        filter={filterLibraryItems}
        searchLabel="Search all templates by name or user"
        placeholder="Search by template name or user"
        noun="templates"
        empty="There are no templates yet."
      >
        {(t) => (
          <AdminLibraryCard
            key={t.id}
            name={t.name}
            description={t.description}
            meta={adminMeta(t)}
            copyTitle="Copy this template into your own Templates"
            onCopy={() => copy(t.id)}
          >
            <div className="bc-template-headings">
              {t.headings.map((h, i) => (
                <div key={i} className={`bc-heading-row${h.sub ? ' bc-heading-sub' : ''}`}>
                  <span className="bc-heading-num">{h.num}</span>
                  <span>{h.title}</span>
                  {h.has_prompt && <span className="bc-prompt-mark">prompt</span>}
                </div>
              ))}
            </div>
            <div className={CARD_TEXT}>{t.note}</div>
          </AdminLibraryCard>
        )}
      </SearchableCards>
    </>
  );
};

// The administrators' All Voice & Tone tab: every profile in the system,
// searchable by profile name or owner. Copy puts a copy in the admin's own.
const AllVoicesPanel: React.FC<{ central: UseBriefCentralReturn }> = ({ central }) => {
  const { notice, copy } = useLibraryCopy(central, central.copyVoice, 'Voice & tone profiles');
  return (
    <>
      <CopyNotice notice={notice} />
      <SearchableCards
        items={central.allVoices}
        filter={filterLibraryItems}
        searchLabel="Search all voice & tone profiles by name or user"
        placeholder="Search by profile name or user"
        noun="profiles"
        empty="There are no voice & tone profiles yet."
      >
        {(v) => (
          <AdminLibraryCard
            key={v.id}
            name={v.name}
            description={v.description}
            meta={adminMeta(v)}
            copyTitle="Copy this profile into your own Voice & tone profiles"
            onCopy={() => copy(v.id)}
          >
            <div className="bc-inline-panel">
              <div className="bc-kicker">Style instructions</div>
              <div className={CARD_TEXT}>{v.instructions_opening}</div>
            </div>
          </AdminLibraryCard>
        )}
      </SearchableCards>
    </>
  );
};

// The body under the tab bar: an admin panel for the "All …" tabs, else a card grid.
const CentralTabBody: React.FC<{
  central: UseBriefCentralReturn;
  onOpenBrief: (id: string) => void;
  grid: (tab: CentralTab) => React.ReactNode;
}> = ({ central, onOpenBrief, grid }) => {
  if (central.loading) return <WanderingSpinner />;
  if (central.tab === 'all') return <AllBriefsPanel central={central} onOpenBrief={onOpenBrief} />;
  if (central.tab === 'allTemplates') return <AllTemplatesPanel central={central} />;
  if (central.tab === 'allVoices') return <AllVoicesPanel central={central} />;
  if (central.tab === 'shared') return <SharedBriefsPanel central={central} onOpenBrief={onOpenBrief} />;
  return <div className="bc-grid">{grid(central.tab)}</div>;
};

// Footer of a template or voice card: Use Template (templates only), then the
// owner's Edit / Share / Copy / Delete. Recipients of a shared item only get Copy.
const LibraryFoot: React.FC<{
  item: { can_edit: boolean; owner_name: string | null; share_count: number };
  note?: string;
  noun: string;
  onUse?: () => void;
  onCopy: () => void;
  onEdit: () => void;
  onShare: () => void;
  onDelete: () => void;
}> = ({ item, note, noun, onUse, onCopy, onEdit, onShare, onDelete }) => {
  const access = item.can_edit
    ? item.share_count
      ? `Shared with ${item.share_count}`
      : 'Private'
    : `Shared by ${item.owner_name}`;
  const copy: CardAction = {
    label: 'Copy',
    title: `Make your own copy of this ${noun}`,
    icon: <IconCopy size={12} />,
    onClick: onCopy,
  };
  const actions: CardAction[] = item.can_edit
    ? [
        { label: 'Edit', title: `Edit this ${noun}`, icon: <IconEdit size={12} />, onClick: onEdit },
        { label: 'Share', title: `Share this ${noun}`, icon: <IconShare size={12} />, onClick: onShare },
        copy,
        { label: 'Delete', title: `Delete this ${noun}`, danger: true, onClick: onDelete },
      ]
    : [copy];
  return (
    <CardFoot
      meta={[access, note].filter(Boolean).join(' · ')}
      primary={
        onUse
          ? { label: 'Use Template', title: `Use this ${noun}`, icon: <IconPlus size={13} />, onClick: onUse }
          : undefined
      }
      actions={actions}
    />
  );
};

const templateNote = (template: BriefTemplate): string => {
  const prompts = template.headings.filter((h) => h.prompt).length + (template.prompt ? 1 : 0);
  return [
    `${template.headings.length} heading${template.headings.length === 1 ? '' : 's'}`,
    prompts ? `${prompts} prompt${prompts === 1 ? '' : 's'}` : '',
    template.with_text ? 'includes text' : '',
    template.use_count ? `used ${template.use_count} times` : '',
  ]
    .filter(Boolean)
    .join(' · ');
};

interface LibraryActions {
  onUse?: () => void;
  onCopy: () => void;
  onEdit: () => void;
  onShare: () => void;
  onDelete: () => void;
}

const TemplateCard: React.FC<{ template: BriefTemplate } & LibraryActions> = ({
  template,
  ...actions
}) => (
  <div className="bc-card">
    <div className="bc-card-main bc-card-static">
      <div className="bc-card-title">{template.name}</div>
      {template.description && <div className={CARD_TEXT}>{template.description}</div>}
      <div className="bc-template-headings">
        {numberHeadings(template.headings).map((h, i) => (
          <div key={i} className={`bc-heading-row${h.sub ? ' bc-heading-sub' : ''}`}>
            <span className="bc-heading-num">{h.num}</span>
            <span>{h.title}</span>
            {h.hasPrompt && <span className="bc-prompt-mark">prompt</span>}
          </div>
        ))}
      </div>
    </div>
    <LibraryFoot item={template} note={templateNote(template)} noun="template" {...actions} />
  </div>
);

const VoiceCard: React.FC<{ voice: VoiceProfile } & LibraryActions> = ({ voice, ...actions }) => (
  <div className="bc-card">
    <div className="bc-card-main bc-card-static">
      <div className="bc-card-title">{voice.name}</div>
      {voice.description && <div className={CARD_TEXT}>{voice.description}</div>}
      <div className="bc-inline-panel">
        <div className="bc-kicker">Style instructions</div>
        <div className={CARD_TEXT}>
          {voice.instructions.length > 180
            ? `${voice.instructions.slice(0, 180)}…`
            : voice.instructions}
        </div>
      </div>
    </div>
    <LibraryFoot item={voice} noun="profile" {...actions} />
  </div>
);

interface BriefCentralProps {
  central: UseBriefCentralReturn;
  onOpenBrief: (id: string) => void;
  onCreateBrief: (args: NewBriefSubmit) => void;
  // The team's default section length for a new brief (null = no target).
  defaultTargetWords?: number | null;
  // The library a new brief's sources filter (signed-in briefs only).
  sourcesDataSource?: string | null;
  // The filters set on the Search page, offered for a new brief's sources.
  searchSelection?: SourceSelection | null;
  // The Search page's settings: a new brief starts from them.
  searchPageSettings?: BriefSearchSettingsValues | null;
}

export const BriefCentral: React.FC<BriefCentralProps> = ({
  central,
  onOpenBrief,
  onCreateBrief,
  defaultTargetWords,
  sourcesDataSource,
  searchSelection,
  searchPageSettings,
}) => {
  const [modal, setModal] = useState<'new' | 'template' | 'voice' | 'share' | 'library-share' | null>(
    null,
  );
  const [newTemplateId, setNewTemplateId] = useState<string | null>(null);
  const [templateDraft, setTemplateDraft] = useState<TemplateDraft | null>(null);
  const [voiceDraft, setVoiceDraft] = useState<VoiceDraft | null>(null);
  const [shareBrief, setShareBrief] = useState<BriefListItem | null>(null);
  const [libraryShare, setLibraryShare] = useState<{
    kind: LibraryKind;
    id: string;
    name: string;
  } | null>(null);

  const report = (e: unknown, what: string) =>
    central.setError(e instanceof Error ? `${what}: ${e.message}` : what);
  const openTemplate = (draft: TemplateDraft) => {
    setTemplateDraft(draft);
    setModal('template');
  };
  const openLibraryShare = (kind: LibraryKind, id: string, name: string) => {
    setLibraryShare({ kind, id, name });
    setModal('library-share');
  };

  const submitNew = (args: NewBriefSubmit) => {
    setModal(null);
    if (args.template) void recordTemplateUse(args.template.id).catch(() => undefined);
    onCreateBrief(args);
  };

  const gridFor = (tab: CentralTab): React.ReactNode => {
    if (tab === 'templates') {
      return (
        <>
          <button className="bc-add-card" onClick={() => openTemplate(emptyTemplateDraft())}>
            <IconPlus size={15} /> New template
          </button>
          {central.templates.map((t) => (
            <TemplateCard
              key={t.id}
              template={t}
              onUse={() => {
                setNewTemplateId(t.id);
                setModal('new');
              }}
              onCopy={() => void central.copyTemplate(t.id).catch((e) => report(e, COPY_FAILED))}
              onEdit={() => openTemplate(draftFromTemplate(t))}
              onShare={() => openLibraryShare('template', t.id, t.name)}
              onDelete={() => void central.removeTemplate(t.id).catch(() => undefined)}
            />
          ))}
        </>
      );
    }
    return (
      <>
        <button
          className="bc-add-card"
          onClick={() => {
            setVoiceDraft({ id: null, name: '', description: '', instructions: '' });
            setModal('voice');
          }}
        >
          <IconPlus size={15} /> New voice &amp; tone profile
        </button>
        {central.voices.map((v) => (
          <VoiceCard
            key={v.id}
            voice={v}
            onCopy={() => void central.copyVoice(v.id).catch((e) => report(e, COPY_FAILED))}
            onEdit={() => {
              setVoiceDraft({
                id: v.id,
                name: v.name,
                description: v.description || '',
                instructions: v.instructions,
              });
              setModal('voice');
            }}
            onShare={() => openLibraryShare('voice', v.id, v.name)}
            onDelete={() => void central.removeVoice(v.id).catch(() => undefined)}
          />
        ))}
      </>
    );
  };

  return (
    <div className="bc-page">
      <div className="bc-header">
        <div>
          <div className="brief-eyebrow">Brief Central</div>
          <h2 className="bc-title">Turn a topic into a structured, evidence-backed brief</h2>
        </div>
        <button
          className="brief-btn brief-btn-primary bc-new-btn"
          onClick={() => {
            setNewTemplateId(null);
            setModal('new');
          }}
        >
          <IconPlus /> New brief
        </button>
      </div>

      {central.error && <div className="brief-error brief-error-banner">{central.error}</div>}

      <div className="bc-tabs" role="tablist">
        {(Object.keys(TAB_LABELS) as CentralTab[])
          .filter((t) => central.isAdmin || !ADMIN_TABS.includes(t))
          .map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={central.tab === t}
            className={`bc-tab${central.tab === t ? ' bc-tab-on' : ''}`}
            onClick={() => central.setTab(t)}
          >
            {TAB_LABELS[t](central)}
          </button>
        ))}
      </div>

      {!central.loading && central.tab === 'mine' ? (
        <SearchableBriefs briefs={central.myBriefs} empty="No briefs yet — create your first with “New brief”.">
          {(b) => (
            <BriefCard
              key={b.id}
              brief={b}
              meta={briefMeta(b, central.voiceById(b.voice_profile_id)?.name || null, false)}
              onOpen={() => onOpenBrief(b.id)}
              onShare={() => {
                setShareBrief(b);
                setModal('share');
              }}
              onDelete={() => void central.removeBrief(b.id).catch(() => undefined)}
            />
          )}
        </SearchableBriefs>
      ) : (
        <CentralTabBody central={central} onOpenBrief={onOpenBrief} grid={gridFor} />
      )}
      {!central.loading && central.tab === 'shared' && central.sharedBriefs.length === 0 && (
        <div className="bc-empty">Nothing has been shared with you yet.</div>
      )}

      {modal === 'new' && (
        <BriefNewModal
          templates={central.templates}
          voices={central.voices}
          initialTemplateId={newTemplateId}
          defaultTargetWords={defaultTargetWords}
          sourcesDataSource={sourcesDataSource}
          searchSelection={searchSelection}
          searchPageSettings={searchPageSettings}
          onSubmit={submitNew}
          onClose={() => setModal(null)}
        />
      )}
      {modal === 'template' && templateDraft && (
        <BriefTemplateModal
          draft={templateDraft}
          voices={central.voices}
          onSave={async (d) => {
            await central.saveTemplate(d.id, draftToPayload(d));
            setModal(null);
          }}
          onClose={() => setModal(null)}
        />
      )}
      {modal === 'voice' && voiceDraft && (
        <BriefVoiceModal
          draft={voiceDraft}
          onSave={async (d) => {
            await central.saveVoice({
              id: d.id,
              name: d.name,
              description: d.description || null,
              instructions: d.instructions,
            });
            setModal(null);
          }}
          onDelete={async (id) => {
            await central.removeVoice(id);
            setModal(null);
          }}
          onClose={() => setModal(null)}
        />
      )}
      {modal === 'share' && shareBrief && (
        <BriefShareModal
          briefId={shareBrief.id}
          briefTitle={shareBrief.title}
          onChanged={() => void central.refresh()}
          onClose={() => setModal(null)}
        />
      )}
      {modal === 'library-share' && libraryShare && (
        <LibraryShareModal
          kind={libraryShare.kind}
          itemId={libraryShare.id}
          itemName={libraryShare.name}
          onChanged={(count) => {
            if (libraryShare.kind === 'voice') {
              central.setVoiceShareCount(libraryShare.id, count);
              return;
            }
            central.setTemplateShareCount(libraryShare.id, count);
            void central.refreshVoices();
          }}
          onClose={() => setModal(null)}
        />
      )}
    </div>
  );
};
