import { UserPlus } from 'lucide-react';
import React, { memo, useEffect } from 'react';
import {
  GAME_LABEL,
  GAME_SLUG,
  GAME_TYPES,
  showsLeagueMmr,
  toGameType,
  type GameTypeValue,
} from '~/components/game/constants';
import { parseGameMmrs, type GameMmrs } from '~/components/game/gameMmrs';
import { Badge } from '~/components/ui/badge';
import {
  DotabuffButton,
  PrimaryButton,
  ViewIconButton,
} from '~/components/ui/buttons';
import {
  CardAction,
  CardDescription,
  CardHeader,
  CardTitle,
} from '~/components/ui/card';
import { Item, ItemContent, ItemTitle } from '~/components/ui/item';
import { useSharedPopoverActions } from '~/components/ui/shared-popover-context';
import { DisplayName } from '~/components/user/avatar';
import type { UserClassType, UserType } from '~/components/user/types';
import { User } from '~/components/user/user';
import { UserAvatar } from '~/components/user/UserAvatar';
import { RsvpRestrictionControl } from '~/features/rsvp-restrictions';
import { useGameType } from '~/hooks/useGameType';
import { usePlayerPositions } from '~/hooks/usePlayerPositions';
import { getLogger } from '~/lib/logger';
import { PlayerRemoveButton } from '~/pages/tournament/tabs/players/playerRemoveButton';
import { useLeagueStore } from '~/store/leagueStore';
import { useOrgStore } from '~/store/orgStore';
import { selectOrgMmr } from '~/store/selectOrgMmr';
import { useUserCacheStore } from '~/store/userCacheStore';
import { isUserEntry } from '~/store/userCacheTypes';
import { useUserStore } from '~/store/userStore';
import { RolePositions } from './positions';
import { hasAnyPosition } from './positions/hasAnyPosition';
import { SteamVerificationBadge } from './SteamVerificationBadge';
import { UserRemoveButton } from './userCard/deleteButton';
import UserEditModal from './userCard/editModal';
import {
  resolveEditScope,
  resolveOrgUserLink,
  type EditUserScope,
} from './userCard/editUserSchema';
import { LoginAsUserButton } from './userCard/LoginAsUserButton';

const log = getLogger('UserCard');

interface Props {
  user: UserClassType;
  saveFunc?: string;
  compact?: boolean;
  deleteButtonType?: 'tournament' | 'normal';
  /** Animation delay index for staggered loading */
  animationIndex?: number;
  /** Optional league ID for context-specific stats in mini profile */
  leagueId?: number;
  /** Optional organization ID for context-specific stats in mini profile */
  organizationId?: number;
  /** Admin view: badge the Friend ID with its verification state. */
  showSteamVerification?: boolean;
  /** Org staff view: RSVP restriction badge and dialog (needs organizationId). */
  showRsvpRestrictions?: boolean;
  /** Badge click; defaults to opening the player modal. */
  onSteamBadgeClick?: (pk: number) => void;
}

export const UserCard: React.FC<Props> = memo(
  ({
    user,
    saveFunc = 'save',
    compact,
    deleteButtonType,
    animationIndex = 0,
    leagueId,
    organizationId,
    showSteamVerification = false,
    showRsvpRestrictions = false,
    onSteamBadgeClick,
  }) => {
    // The page's game only; null (org and global pages) shows every game.
    const gameType = useGameType() ?? undefined;
    const currentUser: UserType = useUserStore((state) => state.currentUser);
    // gameType-aware positions over the list-populated entity adapter; fall back
    // to the passed user.positions off-Dota / pre-cache so display is unchanged.
    const positions = usePlayerPositions(user.pk ?? -1) ?? user.positions;
    const currentOrg = useOrgStore((state) => state.currentOrg);
    const currentLeague = useLeagueStore((state) => state.currentLeague);
    // Actions-only subscription: openPlayerModal is referentially stable, and
    // this hook does NOT re-render UserCard when the popover/modal state
    // transitions. Avoids cascading every grid card on hover.
    const { openPlayerModal } = useSharedPopoverActions();

    // Live cache entry: plain users (hydrated tournament players) carry no
    // orgData, and an entry prop can be a pre-save snapshot.
    const cachedEntry = useUserCacheStore((s) =>
      organizationId && user.pk != null ? s.entities[user.pk] : undefined,
    );
    const orgSource = cachedEntry ?? (isUserEntry(user) ? user : undefined);
    // Raw payloads: flat `mmr` is for its `mmr_game_type`, else the context game.
    const payloadMmrs: GameMmrs = isUserEntry(user)
      ? {}
      : {
          ...(user.mmr != null
            ? { [toGameType(user.mmr_game_type ?? gameType)]: user.mmr }
            : {}),
          ...parseGameMmrs(user.game_mmrs),
        };
    const mmrFor = (g: GameTypeValue): number | undefined =>
      selectOrgMmr(orgSource, organizationId, g) ?? payloadMmrs[g];
    const tileGames: GameTypeValue[] =
      gameType != null ? [gameType] : [...GAME_TYPES];
    const missingMmr = !!organizationId && tileGames.every((g) => !mmrFor(g));
    const cachedOrgMmr = gameType != null ? mmrFor(gameType) : undefined;
    // Same resolution as UserStrip: scoped map for cache entries, flat field
    // for raw payloads.
    const leagueMmr = !showsLeagueMmr(gameType)
      ? undefined
      : isUserEntry(user)
        ? leagueId
          ? user.leagueData[leagueId]?.mmr
          : undefined
        : (user as UserType & { league_mmr?: number | null }).league_mmr;

    // Shared resolver (same as the incomplete-profiles card). Gates on the
    // player's OrgUser link (flat orgUserPk on raw payloads, orgData/leagueData
    // on cache entries); league scope carries a deterministic orgId. The same
    // link feeds editUser, so a scoped edit always carries its orgUserPk.
    // Object deps: a same-pk store refresh (e.g. new staff_ids) must re-gate.
    const linkPk =
      resolveOrgUserLink(orgSource ?? user, { organizationId, leagueId }) ??
      resolveOrgUserLink(user, { organizationId, leagueId });
    const editScope = React.useMemo<EditUserScope>(
      () =>
        resolveEditScope(
          { orgUserPk: linkPk },
          {
            organizationId,
            leagueId,
            currentOrg,
            currentLeague,
            gameType,
          },
        ),
      [linkPk, organizationId, leagueId, currentOrg, currentLeague, gameType],
    );

    // Construct the User instance ONCE per stable input set. Inline
    // (`user={new User(...)}`) makes a fresh reference on every UserCard
    // render, re-running UserEditModal → onSubmit useCallback →
    // submitHandler useMemo → FormDialog and the entire Radix Tooltip
    // subtree under every button. React Compiler doesn't memoize class
    // instantiations, so this useMemo is required even with the compiler.
    const editUser = React.useMemo(
      () =>
        new User(
          linkPk != null
            ? {
                ...user,
                mmr: cachedOrgMmr ?? user.mmr,
                orgUserPk: linkPk,
              }
            : user,
        ),
      [user, linkPk, cachedOrgMmr],
    );

    const handleViewProfile = () => {
      openPlayerModal(user, {
        organizationId: currentOrg?.pk,
        leagueId,
      });
    };

    useEffect(() => {
      if (!user.pk) {
        log.error('User does not have a primary key (pk)', {
          username: user.username,
        });
      }
    }, [user.pk, user.username]);

    const hasError = () => {
      return missingMmr;
    };
    const avatar = () => {
      return (
        <div className="relative">
          {hasError() && (
            <span className="absolute -top-1 -right-1 flex size-3 z-10">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-error opacity-75" />
              <span className="relative inline-flex size-3 rounded-full bg-error" />
            </span>
          )}
          <UserAvatar user={user} size="xl" border="primary" />
        </div>
      );
    };

    const userDotabuff = () => (
      // Reusable DotabuffButton handles the missing-steamAccountId no-op,
      // the icon-only collapse on mobile, the asChild external-link wiring,
      // and the native-title hover hint.
      <DotabuffButton steamAccountId={user.steam_account_id} />
    );

    // Show "Claim Profile" button when:
    // - Target user HAS Friend ID (manually added profile with steam identifier)
    // - Target user has NO Discord ID (manually added, can't log in)
    // - Current user HAS Discord ID (logged in, can claim)
    // - Current user either has NO Friend ID or has the SAME Friend ID as target
    // - Current user is not this user
    // Note: steam_account_id is unique in the database. Claiming merges the profile.
    const canClaimProfile =
      user.steam_account_id &&
      !user.discordId &&
      currentUser?.discordId &&
      (!currentUser?.steam_account_id ||
        currentUser.steam_account_id === user.steam_account_id) &&
      currentUser?.pk !== user.pk;

    const claimProfileButton = () => {
      if (!canClaimProfile) return null;
      return (
        <PrimaryButton
          size="sm"
          onClick={handleViewProfile}
          title="Link your Steam account to this profile"
          data-testid={`claim-profile-btn-${user.pk}`}
        >
          <UserPlus />
          <span>Claim</span>
        </PrimaryButton>
      );
    };
    const getKeyName = () => {
      let result = '';
      if (user.username) {
        result += user.username;
      }
      if (user.pk) {
        result += user.pk.toString();
      }
      return result;
    };

    const errorInfo = () => {
      return (
        <div className="flex flex-col items-end">
          {missingMmr && (
            <span className="font-semibold text-error">MMR: Not added</span>
          )}
          {!positions && (
            <span className="font-semibold text-error">
              Position: Not added
            </span>
          )}
        </div>
      );
    };
    // PlayersTab supplies 'tournament' only to roster editors. Account deletion
    // remains a separate site staff action.
    const showDeleteButton =
      saveFunc === 'save' &&
      (deleteButtonType === 'tournament' ||
        (deleteButtonType === 'normal' && currentUser?.is_staff));

    return (
      <div
        key={`usercard:${getKeyName()} base`}
        data-testid={`usercard-${user.username}`}
        // min-w-0 is the critical fix for grid overflow: by default a grid
        // item's min-width is `auto` (= intrinsic content width), so when
        // children have content wider than the 1fr track, the cell EXPANDS
        // past the grid's column width and pushes neighbors / overflows.
        // min-w-0 forces the cell to respect 1fr, letting overflow-hidden
        // on the inner card actually clip overflow.
        // overflow-visible lets the inner card's hover scale: 1.02 paint
        // beyond the wrapper's box without being clipped.
        // [contain:layout_style] is CSS containment WITHOUT `paint` or
        // `size` — the browser isolates this card's layout/style work
        // (so hover repaints don't ripple through neighbors), without
        // clipping the hover-scale paint. Replaces the older
        // [content-visibility:auto] which clipped the transform.
        className="flex w-full min-w-0 py-2 items-stretch overflow-visible
          [contain:layout_style]"
      >
        <div
          key={`usercard:${getKeyName()} basediv`}
          // Pure CSS hover scale (no Framer Motion). transform-gpu promotes
          // to its own compositor layer so scroll-time hover scaling doesn't
          // reflow neighbors. duration-300 matches the button hover feel —
          // a deliberate ease, not an instant snap. Replaces the previous
          // motion.div which paid the full Framer animation-pipeline tax
          // for every visible card on every scroll-triggered remount.
          className="flex flex-col gap-2 bg-base-300 card-3d px-4 py-2 rounded-card
            w-full min-w-0 overflow-hidden transform-gpu
            transition-transform duration-300 hover:scale-[1.02]
            hover:bg-base-200 focus:outline-2
            focus:outline-offset-2 focus:outline-primary
            active:bg-base-200"
        >
          {/* Header: 2-col layout with name/badges left, actions right */}
          <CardHeader className="p-0 gap-0.5">
            <CardTitle
              className="text-base truncate"
              data-testid="usercard-name"
            >
              {DisplayName(user)}
            </CardTitle>
            {!compact && (user.is_staff || user.is_superuser) && (
              <CardDescription className="flex gap-1">
                {user.is_staff && (
                  <Badge className="bg-role-staff text-on-media text-[10px] px-1.5 py-0">
                    Staff
                  </Badge>
                )}
                {user.is_superuser && (
                  <Badge className="bg-role-admin text-on-media text-[10px] px-1.5 py-0">
                    Admin
                  </Badge>
                )}
              </CardDescription>
            )}
            <CardAction className="flex items-center gap-1">
              {showRsvpRestrictions && organizationId && user.pk != null && (
                <RsvpRestrictionControl
                  orgId={organizationId}
                  user={{ ...user, pk: user.pk }}
                />
              )}
              <LoginAsUserButton user={user} />
              {/* UserEditModal performs its own scope-aware permission check
                  via useScopedEditPermission and renders null when the current
                  user lacks edit rights for the resolved scope. */}
              <UserEditModal user={editUser} scope={editScope} />
              <ViewIconButton
                onClick={handleViewProfile}
                tooltip="View Profile"
              />
            </CardAction>
          </CardHeader>

          {/* 2-column layout: Avatar left, Positions right */}
          <div className="grid grid-cols-[auto_1fr] gap-2 items-center">
            {/* Left column - Avatar centered */}
            <div className="flex items-center justify-center">{avatar()}</div>

            {/* Right column - Positions and MMR */}
            <div className="flex flex-col gap-1 w-full">
              {hasAnyPosition(positions) && (
                <Item size="sm" variant="muted" className="!p-1.5 w-full">
                  <ItemContent className="!gap-1 items-center w-full">
                    <ItemTitle className="!text-xs text-muted-foreground">
                      Positions
                    </ItemTitle>
                    <RolePositions user={user} compact />
                  </ItemContent>
                </Item>
              )}
              {/* Org/league context only; the global /users grid has no MMR.
                  flex-wrap lets the tiles share the full width. */}
              {(organizationId || leagueId) && (
                <div className="flex flex-wrap gap-1 w-full">
                  {organizationId &&
                    tileGames.map((g) => (
                      <Item
                        key={g}
                        size="sm"
                        variant="muted"
                        className="!p-1 flex-1 min-w-0"
                        data-testid={`usercard-org-mmr-${GAME_SLUG[g]}`}
                      >
                        <ItemContent className="!gap-0 items-center min-w-0">
                          <ItemTitle className="!text-xs text-muted-foreground">
                            {GAME_LABEL[g]} MMR
                          </ItemTitle>
                          <span className="text-sm font-semibold">
                            {mmrFor(g) || '\u2014'}
                          </span>
                        </ItemContent>
                      </Item>
                    ))}
                  {leagueId && leagueMmr != null && (
                    <Item
                      size="sm"
                      variant="muted"
                      className="!p-1 flex-1 min-w-0"
                    >
                      <ItemContent className="!gap-0 items-center min-w-0">
                        <ItemTitle className="!text-xs text-muted-foreground">
                          League MMR
                        </ItemTitle>
                        <span className="text-sm font-semibold">
                          {leagueMmr}
                        </span>
                      </ItemContent>
                    </Item>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* User info row — flex-wrap so each tile takes a fair share of
              the card width: alone it spans full width, two share, three
              wrap to two rows. flex-1 + min-w-0 lets the inner text
              truncate cleanly when the card is narrow. */}
          <div className="flex flex-wrap gap-1">
            {user.username && (
              <Item
                size="sm"
                variant="muted"
                className="!p-1 flex-1 min-w-0 basis-[calc(50%-0.125rem)]"
              >
                <ItemContent className="!gap-0 min-w-0">
                  <ItemTitle className="!text-xs text-muted-foreground">
                    Username
                  </ItemTitle>
                  {/* eslint-disable-next-line draftforge/use-display-name -- labelled Username field shows the account handle */}
                  <span className="text-sm truncate">{user.username}</span>
                </ItemContent>
              </Item>
            )}
            {user.nickname && user.nickname !== user.username && (
              <Item
                size="sm"
                variant="muted"
                className="!p-1 flex-1 min-w-0 basis-[calc(50%-0.125rem)]"
              >
                <ItemContent className="!gap-0 min-w-0">
                  <ItemTitle className="!text-xs text-muted-foreground">
                    Nickname
                  </ItemTitle>
                  {/* eslint-disable-next-line draftforge/use-display-name -- labelled Nickname field shows the site nickname itself */}
                  <span className="text-sm truncate">{user.nickname}</span>
                </ItemContent>
              </Item>
            )}
            {user.steam_account_id && (
              <Item
                size="sm"
                variant="muted"
                className="!p-1 flex-1 min-w-0 basis-[calc(50%-0.125rem)]"
              >
                <ItemContent className="!gap-0 min-w-0">
                  <ItemTitle className="!text-xs text-muted-foreground">
                    Friend ID
                  </ItemTitle>
                  <span className="flex items-center gap-1 min-w-0">
                    <span className="text-sm truncate">
                      {user.steam_account_id}
                    </span>
                    {showSteamVerification && user.pk != null && (
                      <SteamVerificationBadge
                        userPk={user.pk}
                        steamAccountId={user.steam_account_id}
                        verified={user.steam_account_verified ?? false}
                        verifiedAt={user.steam_account_verified_at}
                        existsChecked={
                          user.steam_account_exists_checked ?? false
                        }
                        canVerify={false}
                        staffView
                        onClick={() =>
                          onSteamBadgeClick
                            ? onSteamBadgeClick(user.pk!)
                            : handleViewProfile()
                        }
                      />
                    )}
                  </span>
                </ItemContent>
              </Item>
            )}
          </div>

          {/* Error info row */}
          {(missingMmr || !positions) && (
            <div className="flex justify-end">{errorInfo()}</div>
          )}

          {/* Card Footer */}
          <div className="flex items-center justify-between gap-2 mt-auto">
            {/* Dotabuff / Claim - bottom left */}
            <div className="flex gap-1 flex-shrink-0">
              {userDotabuff()}
              {claimProfileButton()}
            </div>

            {/* Delete button - bottom right */}
            {showDeleteButton && (
              <div className="flex-shrink-0">
                {deleteButtonType === 'normal' && (
                  <UserRemoveButton user={user} />
                )}
                {deleteButtonType === 'tournament' && (
                  <PlayerRemoveButton user={user} />
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  },
);
