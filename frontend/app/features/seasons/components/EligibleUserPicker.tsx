import { useEffect, useState, type KeyboardEvent } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import { UserPicker } from '~/components/user/search';
import { USER_SEARCH_MIN_LENGTH } from '~/lib/userSearch';
import { useEligibleUsers, type EligibleUsersMode } from '../queries';
import { toMemberRef, type EligibleUserOut, type MemberRef } from '../schemas';

export const EXACT_MODE_HINT = 'Enter the exact Discord username';

interface Props {
  seasonId: number;
  enabled: boolean;
  onSelect: (user: EligibleUserOut, ref: MemberRef) => void;
  /** Users already on the roster being built; shown but not selectable. */
  excludePks?: readonly number[];
  testIdPrefix?: string;
}

/**
 * Roster picker over `eligible-users`. Starts in search mode; when the server
 * answers in exact mode (private member list) it switches to Enter-to-look-up.
 */
export function EligibleUserPicker({
  seasonId,
  enabled,
  onSelect,
  excludePks = [],
  testIdPrefix = 'season-picker',
}: Props) {
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState<EligibleUsersMode>('search');
  const search = useEligibleUsers(seasonId, query, { mode, enabled });

  useEffect(() => {
    if (search.mode !== mode) setMode(search.mode);
  }, [search.mode, mode]);

  const exact = mode === 'exact';
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (exact && event.key === 'Enter') {
      event.preventDefault();
      search.lookup();
    }
  };
  const pick = (user: EligibleUserOut) => {
    onSelect(user, toMemberRef(user, mode));
    setQuery('');
  };

  return (
    <div
      className="flex flex-col gap-2"
      onKeyDown={onKeyDown}
      data-testid={testIdPrefix}
      data-mode={mode}
    >
      {exact && (
        <p
          className="text-sm text-muted-foreground"
          data-testid={`${testIdPrefix}-exact-hint`}
        >
          {EXACT_MODE_HINT}, then press Enter.
        </p>
      )}
      <UserPicker
        query={query}
        onQueryChange={setQuery}
        results={search.results}
        status={search.status}
        onSelect={pick}
        isDisabled={(u) => excludePks.includes(u.pk)}
        renderBadge={(u) =>
          u.league_mmr !== null ? (
            <span className="text-xs tabular-nums text-muted-foreground">
              {u.league_mmr} MMR
            </span>
          ) : null
        }
        placeholder={exact ? EXACT_MODE_HINT : 'Search members…'}
        ariaLabel={exact ? EXACT_MODE_HINT : 'Search members'}
        emptyMessage={
          exact && search.term !== query.trim()
            ? 'Press Enter to look up this username.'
            : 'No eligible members found'
        }
        listClassName="max-h-48"
        testIds={{
          input: `${testIdPrefix}-input`,
          results: `${testIdPrefix}-results`,
          option: (u) => `${testIdPrefix}-option-${u.pk}`,
          hint: `${testIdPrefix}-too-short`,
          empty: `${testIdPrefix}-empty`,
        }}
        footer={
          exact ? (
            <div className="flex justify-end p-2">
              <SecondaryButton
                type="button"
                size="sm"
                disabled={query.trim().length < USER_SEARCH_MIN_LENGTH}
                onClick={search.lookup}
                data-testid={`${testIdPrefix}-lookup`}
              >
                Look up
              </SecondaryButton>
            </div>
          ) : undefined
        }
      />
    </div>
  );
}
