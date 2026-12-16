import { createContext, useContext, useLayoutEffect, useMemo, useRef, useState, type ComponentProps, type ReactNode } from 'react';
import { dismissOnScreenKeyboard } from '@artemis-os/on-screen-keyboard';
import { ArrowDown, ArrowDownUp, ArrowLeft, ArrowRight, ArrowUp, Check, Search } from 'lucide-react';

export const FileLibraryTitleContext = createContext<(title: string) => void>(() => {});

const libraries = [
  { page: 'storage', label: 'Archives' },
  { page: 'nam', label: 'NAM' },
  { page: 'ir', label: 'IR' },
  { page: 'recordings', label: 'Tracks' },
] as const;
export type LibraryPage = (typeof libraries)[number]['page'];
export const FileLibraryNavigationContext = createContext<((page: LibraryPage) => void) | null>(null);


type SortKey = 'name' | 'date';
type LibrarySort = { key: SortKey; ascending: boolean };
type SortControls = { sort: LibrarySort; changeSort: (key: SortKey) => void };

const collator = new Intl.Collator(undefined, { sensitivity: 'base', numeric: true });
const sortLabels = { name: 'Sort by Name', date: 'Sort by Date Added' };
const shortDate = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' });

export function formatLibraryDay(entry: { addedAt?: string; modifiedAt: string }) {
  const time = libraryTime(entry);
  return Number.isFinite(time) ? shortDate.format(time) : '';
}

function libraryTime(entry: { addedAt?: string; modifiedAt: string }) {
  const addedTime = Date.parse(entry.addedAt ?? '');
  return Number.isFinite(addedTime) ? addedTime : Date.parse(entry.modifiedAt);
}

export function useLibrarySort<T extends { name: string; addedAt?: string; modifiedAt: string }>(
  entries: T[],
  initialKey: SortKey,
  getName: (entry: T) => string,
) {
  const [sort, setSort] = useState<LibrarySort>({ key: initialKey, ascending: initialKey === 'name' });
  const changeSort = (key: SortKey) => setSort(current => ({
    key,
    ascending: current.key === key ? !current.ascending : key === 'name',
  }));
  const sorted = useMemo(() => {
    const direction = sort.ascending ? 1 : -1;
    return entries.map(entry => {
      const time = libraryTime(entry);
      return { entry, name: getName(entry), time: Number.isFinite(time) ? time : -Infinity };
    }).sort((a, b) => {
      if (sort.key === 'date' && a.time !== b.time) return (a.time < b.time ? -1 : 1) * direction;
      return collator.compare(a.name, b.name) * (sort.key === 'name' ? direction : 1);
    }).map(({ entry }) => entry);
  }, [entries, getName, sort]);
  return { sorted, sortControls: { sort, changeSort } };
}

export function FileLibrary({ page, title, placeholder, query, onSearch, searchDisabled, sortControls, loading, error, children, actions, dialog }: {
  page: LibraryPage;
  title: string;
  placeholder: string;
  query: string;
  onSearch: (query: string) => void;
  searchDisabled?: boolean;
  sortControls: SortControls;
  loading: boolean;
  error?: string;
  children: ReactNode;
  actions: ReactNode;
  dialog: ReactNode;
}) {
  const setTitle = useContext(FileLibraryTitleContext);
  const navigate = useContext(FileLibraryNavigationContext);
  const gridRef = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    setTitle(title);
    return () => setTitle('');
  }, [setTitle, title]);

  const { sort, changeSort } = sortControls;
  const index = libraries.findIndex(library => library.page === page);
  const previous = libraries[(index + libraries.length - 1) % libraries.length];
  const next = libraries[(index + 1) % libraries.length];
  const openLibrary = (destination: LibraryPage) => {
    dismissOnScreenKeyboard();
    navigate?.(destination);
  };


  return <main className="media-page file-library" aria-label={title}>
    <div className="library-search-row">
      <button type="button" className="library-search-button library-page-button" disabled={!navigate}
        aria-label={`Previous library: ${previous.label}`} onClick={() => openLibrary(previous.page)}>
        <ArrowLeft aria-hidden="true" />{previous.label}
      </button>
      <label className="library-search" data-osk-layout="overlay">
        <Search aria-hidden="true" />
        <input type="search" aria-label={`Search ${title.toLowerCase()}`} placeholder={placeholder} value={query}
          disabled={searchDisabled} onChange={event => onSearch(event.target.value)} />
      </label>
      {(['name', 'date'] as const).map(key => {
        const active = sort.key === key;
        const Icon = active ? sort.ascending ? ArrowUp : ArrowDown : ArrowDownUp;
        const direction = sort.ascending ? 'ascending' : 'descending';
        return <button key={key} type="button" className="library-search-button library-sort-button" aria-pressed={active}
          aria-label={sortLabels[key]} aria-description={active ? direction : undefined} title={sortLabels[key]}
          disabled={searchDisabled} onClick={() => {
            changeSort(key);
            if (gridRef.current) gridRef.current.scrollTop = 0;
          }}>
          {key === 'name' ? 'Name' : 'Date'}<Icon aria-hidden="true" />
        </button>;
      })}
      <button type="button" className="library-search-button library-page-button" disabled={!navigate}
        aria-label={`Next library: ${next.label}`} onClick={() => openLibrary(next.page)}>
        {next.label}<ArrowRight aria-hidden="true" />
      </button>
    </div>
    <section ref={gridRef} className="library-grid" aria-label={`${title} entries`} aria-busy={loading} tabIndex={0}>
      {error ? <p className="media-error" role="alert">{error}</p> : null}
      {children}
    </section>
    <nav className="secondary-nav library-actions" aria-label={`${title} actions`}>{actions}</nav>
    {dialog}
  </main>;
}

export function LibraryAction({ icon, children, count, className = '', ...props }: ComponentProps<'button'> & { icon?: ReactNode; count?: number }) {
  return <button type="button" className={`secondary-nav-button ${className}`} {...props}>
    {icon}<span>{children}{count ? <small> ({count})</small> : null}</span>
  </button>;
}

export function LibraryEntry({ name, description, icon, selection }: {
  name: string;
  description: string;
  icon: ReactNode;
  selection?: { label: string; checked: boolean; disabled: boolean; onChange: () => void };
}) {
  const content = <>
    <span className="library-entry-icon" aria-hidden="true">{selection?.checked ? <Check /> : icon}</span>
    <span className="library-entry-info">
      <strong title={name}>{name}</strong>
      <small title={description}>{description}</small>
    </span>
  </>;

  return <article className={`library-entry${selection?.checked ? ' library-entry--selected' : ''}`}>
    {selection ? <button type="button" className="library-entry-content" role="checkbox"
        aria-label={selection.label} aria-checked={selection.checked}
        disabled={selection.disabled} onClick={() => {
          dismissOnScreenKeyboard();
          selection.onChange();
        }}>
      {content}
    </button> : <div className="library-entry-content">{content}</div>}
  </article>;
}
