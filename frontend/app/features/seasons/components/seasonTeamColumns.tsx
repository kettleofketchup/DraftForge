import { Badge } from '~/components/ui/badge';
import {
  DataTableColumnHeader,
  DataTableRowActions,
  type AppColumnDef,
  type DataTableRowAction,
} from '~/components/ui/data-table';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { TEAM_STATUS_LABELS, TEAM_STATUS_VARIANT } from '../format';
import type { SeasonTeamOut } from '../schemas';
import { DELETED_USER } from './RosterList';

export type SeasonTeamColumnId =
  | 'team'
  | 'captain'
  | 'players'
  | 'average_mmr'
  | 'division'
  | 'status'
  | 'approval'
  | 'actions';

export const DEFAULT_SEASON_TEAM_COLUMNS: readonly SeasonTeamColumnId[] = [
  'team',
  'captain',
  'players',
  'average_mmr',
  'division',
  'status',
];

export interface SeasonTeamAction {
  key: string;
  label: string;
  onSelect: (team: SeasonTeamOut) => void;
  visible?: (team: SeasonTeamOut) => boolean;
  disabled?: (team: SeasonTeamOut) => boolean;
  hint?: string;
  destructive?: boolean;
}

export interface MakeSeasonTeamColumnsOptions {
  testIdPrefix: string;
  columns?: readonly SeasonTeamColumnId[];
  divisionNames?: Record<number, string>;
  /** False drops the Avg MMR column: the payload carries no MMR for this viewer. */
  showAverageMmr?: boolean;
  actions?: readonly SeasonTeamAction[];
  pending?: boolean;
}

export function playerCount(team: SeasonTeamOut): number | null {
  if (team.members === null) return null;
  return team.members.filter((m) => m.role === 'player').length;
}

/** Members the approval would add to the league (staff-only payload field). */
export function newLeagueMembers(team: SeasonTeamOut): string[] {
  return (team.members ?? [])
    .filter((m) => m.is_league_member === false)
    .map((m) => (m.user ? DisplayName(m.user) : DELETED_USER));
}

function captainName(team: SeasonTeamOut): string {
  return team.captain ? DisplayName(team.captain) : DELETED_USER;
}

function rowActions(
  team: SeasonTeamOut,
  actions: readonly SeasonTeamAction[],
  testIdPrefix: string,
): DataTableRowAction[] {
  return actions
    .filter((a) => a.visible?.(team) ?? true)
    .map((a) => ({
      key: a.key,
      label: a.label,
      destructive: a.destructive,
      disabled: a.disabled?.(team),
      hint: a.hint,
      testId: `${testIdPrefix}-${a.key}-${team.pk}`,
      onSelect: () => a.onSelect(team),
    }));
}

/**
 * Column defs for SeasonTeamsTable. Phones show the team (captain, players and
 * status stacked under it); the other columns appear from `sm`/`md`.
 */
export function makeSeasonTeamColumns({
  testIdPrefix,
  columns = DEFAULT_SEASON_TEAM_COLUMNS,
  divisionNames = {},
  showAverageMmr = true,
  actions = [],
  pending = false,
}: MakeSeasonTeamColumnsOptions): AppColumnDef<SeasonTeamOut>[] {
  const all: Record<SeasonTeamColumnId, AppColumnDef<SeasonTeamOut> | null> = {
    team: {
      id: 'team',
      accessorFn: (t) => t.name,
      header: ({ column }) => (
        <DataTableColumnHeader column={column} title="Team" />
      ),
      cell: ({ row }) => {
        const t = row.original;
        const players = playerCount(t);
        return (
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="font-medium wrap-anywhere">{t.name}</span>
            <span
              className="text-xs text-muted-foreground md:hidden"
              data-testid={`${testIdPrefix}-mobile-${t.pk}`}
            >
              <span className="sm:hidden">{captainName(t)} · </span>
              {players === null ? 'Roster private' : `${players} players`}
              {' · '}
              {TEAM_STATUS_LABELS[t.status]}
            </span>
          </div>
        );
      },
    },
    captain: {
      id: 'captain',
      accessorFn: captainName,
      enableSorting: false,
      header: 'Captain',
      cell: ({ row }) => {
        const captain = row.original.captain;
        return (
          <span className="flex min-w-0 items-center gap-2">
            <UserAvatar
              user={captain ?? undefined}
              size="sm"
              border="captain"
              fallbackName={captain ? undefined : DELETED_USER}
            />
            <span className="truncate">{captainName(row.original)}</span>
          </span>
        );
      },
      meta: {
        headClassName: 'hidden w-44 sm:table-cell',
        cellClassName: 'hidden w-44 sm:table-cell',
      },
    },
    players: {
      id: 'players',
      accessorFn: (t) => playerCount(t) ?? -1,
      enableSorting: false,
      header: 'Players',
      cell: ({ row }) => playerCount(row.original) ?? '—',
      meta: {
        headClassName: 'hidden w-20 text-right md:table-cell',
        cellClassName: 'hidden w-20 text-right tabular-nums md:table-cell',
      },
    },
    average_mmr: showAverageMmr
      ? {
          id: 'average_mmr',
          accessorFn: (t) => t.average_mmr ?? -1,
          enableSorting: false,
          header: 'Avg MMR',
          cell: ({ row }) => row.original.average_mmr ?? '—',
          meta: {
            headClassName: 'hidden w-24 text-right md:table-cell',
            cellClassName:
              'hidden w-24 text-right tabular-nums text-muted-foreground md:table-cell',
          },
        }
      : null,
    division: {
      id: 'division',
      accessorFn: (t) =>
        t.division_id !== null ? (divisionNames[t.division_id] ?? '') : '',
      enableSorting: false,
      header: 'Division',
      cell: ({ row }) => {
        const id = row.original.division_id;
        return id !== null ? (divisionNames[id] ?? '—') : '—';
      },
      meta: {
        headClassName: 'hidden w-28 lg:table-cell',
        cellClassName: 'hidden w-28 text-muted-foreground lg:table-cell',
      },
    },
    status: {
      id: 'status',
      accessorFn: (t) => TEAM_STATUS_LABELS[t.status],
      enableSorting: false,
      header: 'Status',
      cell: ({ row }) => (
        <Badge variant={TEAM_STATUS_VARIANT[row.original.status]}>
          {TEAM_STATUS_LABELS[row.original.status]}
        </Badge>
      ),
      meta: {
        headClassName: 'hidden w-28 md:table-cell',
        cellClassName: 'hidden w-28 md:table-cell',
      },
    },
    approval: {
      id: 'approval',
      enableSorting: false,
      header: 'Review',
      cell: ({ row }) => {
        const t = row.original;
        const joining = newLeagueMembers(t);
        return (
          <div
            className="flex min-w-0 flex-col gap-0.5 text-xs"
            data-testid={`${testIdPrefix}-approval-${t.pk}`}
          >
            <span data-testid={`${testIdPrefix}-mmr-${t.pk}`}>
              Avg MMR {t.average_mmr ?? '—'}
              {' / '}
              {t.effective_mmr_cap === null
                ? 'no cap'
                : `cap ${t.effective_mmr_cap}`}
            </span>
            {joining.length > 0 && (
              <span
                className="text-muted-foreground wrap-anywhere"
                data-testid={`${testIdPrefix}-joining-${t.pk}`}
              >
                Will become league members: {joining.join(', ')}
              </span>
            )}
          </div>
        );
      },
    },
    actions:
      actions.length > 0
        ? {
            id: 'actions',
            enableSorting: false,
            header: () => <span className="sr-only">Actions</span>,
            cell: ({ row }) => (
              <DataTableRowActions
                label={`Actions for ${row.original.name}`}
                actions={rowActions(row.original, actions, testIdPrefix)}
                disabled={pending}
                inlineFrom="md"
                data-testid={`${testIdPrefix}-actions-${row.original.pk}`}
              />
            ),
            meta: {
              headClassName: 'w-16 sm:w-14 md:w-56',
              cellClassName: 'w-16 text-right sm:w-14 md:w-56',
            },
          }
        : null,
  };
  const ids =
    actions.length > 0 && !columns.includes('actions')
      ? [...columns, 'actions' as const]
      : columns;
  return ids
    .map((id) => all[id])
    .filter((c): c is AppColumnDef<SeasonTeamOut> => c !== null);
}
