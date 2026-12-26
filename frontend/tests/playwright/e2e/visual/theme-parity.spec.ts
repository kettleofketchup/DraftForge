import type { BrowserContext, Locator, Page, Request } from '@playwright/test';

import {
  expect,
  getTournamentByKey,
  loginAdmin,
  loginAsUser,
  loginStaff,
  test,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { getHeroDraftByKey } from '../../fixtures/herodraft';
import { getOrgFeaturesData } from '../../fixtures/org-features';
import {
  getSignupHistoryData,
  type SignupHistoryData,
} from '../../fixtures/signup-history';
import {
  getTeamHistory,
  type TeamHistoryData,
} from '../../fixtures/team-history';
import { openDraftModal, resetTimerTournament } from '../../fixtures/teamdraft';
import { resolveAuditSeed, type AuditSeed } from '../../helpers/audit-routes';
import type { ToastKind } from './parityGallery';

/**
 * Pixel compare of the current tree against snapshots recorded from another commit by
 * scripts/theme-parity.sh. Snapshots are never committed: seeded data moves with the date.
 */
test.skip(
  !process.env.THEME_PARITY,
  'local gate: run frontend/scripts/theme-parity.sh',
);
test.describe.configure({ retries: 0 });
// Partial and threaded raster round anti-aliased edges differently from run to run.
test.use({
  launchOptions: {
    executablePath:
      process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
    args: [
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      '--disable-setuid-sandbox',
      '--disable-partial-raster',
      '--disable-skia-runtime-opts',
      '--num-raster-threads=1',
      '--force-color-profile=srgb',
    ],
  },
});

type State =
  | 'rest'
  | 'hover'
  | 'active'
  | 'focus'
  | 'disabled'
  | 'open'
  | 'checked';

const UI = 'app/components/ui';
const TD = 'app/components/teamdraft';
const HD = 'app/components/herodraft';

const BUTTON_FILES = [
  `${UI}/button.tsx`,
  `${UI}/buttons/styles.ts`,
  `${UI}/buttons/AddDiscordBotButton.tsx`,
  `${UI}/buttons/CancelButton.tsx`,
  `${UI}/buttons/ConfirmButton.tsx`,
  `${UI}/buttons/DestructiveButton.tsx`,
  `${UI}/buttons/EditButton.tsx`,
  `${UI}/buttons/HighlightButton.tsx`,
  `${UI}/buttons/HistoryButton.tsx`,
  `${UI}/buttons/NavButton.tsx`,
  `${UI}/buttons/PrimaryButton.tsx`,
  `${UI}/buttons/SecondaryButton.tsx`,
  `${UI}/buttons/SubmitButton.tsx`,
  `${UI}/buttons/WarningButton.tsx`,
  `${UI}/buttons/icons/ChevronNavButton.tsx`,
  `${UI}/buttons/icons/EditIconButton.tsx`,
  `${UI}/buttons/icons/PlusIconButton.tsx`,
  `${UI}/buttons/icons/RemoveIconButton.tsx`,
  `${UI}/buttons/icons/SendIconButton.tsx`,
  `${UI}/buttons/icons/TrashIconButton.tsx`,
  `${UI}/buttons/icons/ViewIconButton.tsx`,
  `${UI}/buttons/icons/ZoomIconButton.tsx`,
  `${UI}/brand-dropdown-menu.tsx`,
  'app/components/reusable/adminButton.tsx',
];
const CONTROL_FILES = [
  `${UI}/input.tsx`,
  `${UI}/textarea.tsx`,
  `${UI}/select.tsx`,
  `${UI}/brand-select.tsx`,
  `${UI}/switch.tsx`,
  `${UI}/toggle.tsx`,
  `${UI}/radio-group.tsx`,
  `${UI}/slider.tsx`,
  `${UI}/progress.tsx`,
  `${UI}/tabs.tsx`,
  `${UI}/kbd.tsx`,
  `${UI}/badge.tsx`,
  `${UI}/calendar.tsx`,
  `${UI}/mobile-nav-dropdown.tsx`,
  'app/components/user/search/UserPicker.tsx',
];
const SURFACE_FILES = [
  `${UI}/card.tsx`,
  `${UI}/item.tsx`,
  `${UI}/alert.tsx`,
  `${UI}/command.tsx`,
  `${UI}/node-status-indicator.tsx`,
];
const STRIP_FILES = [
  'app/components/user/UserStrip.tsx',
  'app/components/user/UserEventStrip.tsx',
  'app/components/user/positions/index.tsx',
  'app/components/team/teamTable/teamTable.tsx',
  'app/components/team/TeamPopoverContent.tsx',
  `${TD}/TeamPositionCoverage.tsx`,
];
const TABLE_FILES = [
  'app/components/tournament/captains/captainTable.tsx',
  `${TD}/roundView/draftTable.tsx`,
  `${TD}/buttons/initDraftDialog.tsx`,
  'app/pages/tournament/tabs/MediaTab.tsx',
];

const DOMAIN_FILES = [
  `${HD}/chat/ChatMessageRow.tsx`,
  `${HD}/chat/ChatPreview.tsx`,
  `${HD}/chat/ChatComposer.tsx`,
  `${HD}/DraftToasts.tsx`,
  `${HD}/configuration/HeroDraftPresetDetails.tsx`,
  'app/components/discord/DiscordMarkdown.tsx',
  'app/components/discord/DiscordComponents.tsx',
  `${TD}/timer/DraftClockBar.tsx`,
  `${TD}/timer/PickOrderReserve.tsx`,
  'app/features/mmr-requests/ScreenshotInput.tsx',
];
const TOURNAMENT_DISCORD_FILES = [
  'app/components/tournament/create/DiscordTournamentConfigSection.tsx',
  'app/components/tournament/settings/DiscordActivityLog.tsx',
];
const STATUS_TEXT_FILES = [
  `${TD}/liveView.tsx`,
  'app/components/events/RepeatersList.tsx',
];
const STATUS_MENU_FILES = [
  'app/components/user/SteamVerificationBadge.tsx',
  `${UI}/mobile-actions-dropdown.tsx`,
];
const NAVBAR_FILES = [
  'app/components/navbar/navbar.tsx',
  'app/components/navbar/NavItem.tsx',
  'app/components/navbar/login.tsx',
];

const FOCUS: Record<string, { file: string; subject: string }> = {
  button: { file: `${UI}/button.tsx`, subject: 'button' },
  'button-destructive': { file: `${UI}/button.tsx`, subject: 'button' },
  'primary-button': {
    file: `${UI}/buttons/PrimaryButton.tsx`,
    subject: 'button',
  },
  'secondary-button': {
    file: `${UI}/buttons/SecondaryButton.tsx`,
    subject: 'button',
  },
  badge: { file: `${UI}/badge.tsx`, subject: 'a' },
  'badge-destructive': { file: `${UI}/badge.tsx`, subject: 'a' },
  input: { file: `${UI}/input.tsx`, subject: 'input' },
  'input-invalid': { file: `${UI}/input.tsx`, subject: 'input' },
  textarea: { file: `${UI}/textarea.tsx`, subject: 'textarea' },
  select: { file: `${UI}/select.tsx`, subject: '[role=combobox]' },
  'brand-select': {
    file: `${UI}/brand-select.tsx`,
    subject: '[role=combobox]',
  },
  calendar: {
    file: `${UI}/calendar.tsx`,
    subject: 'button[tabindex="0"][data-day]',
  },
  'calendar-dropdown': { file: `${UI}/calendar.tsx`, subject: 'select' },
  radio: { file: `${UI}/radio-group.tsx`, subject: '[role=radio]' },
  switch: { file: `${UI}/switch.tsx`, subject: '[role=switch]' },
  tabs: { file: `${UI}/tabs.tsx`, subject: '[role=tab]' },
  toggle: { file: `${UI}/toggle.tsx`, subject: '[data-slot=toggle]' },
  slider: { file: `${UI}/slider.tsx`, subject: '[role=slider]' },
  item: { file: `${UI}/item.tsx`, subject: '[data-slot=item]' },
  'scroll-area': {
    file: `${UI}/scroll-area.tsx`,
    subject: '[data-slot=scroll-area-viewport]',
  },
  'scroll-frame': {
    file: `${UI}/data-table/ScrollFrame.tsx`,
    subject: '[role=region]',
  },
  'screenshot-input': {
    file: 'app/features/mmr-requests/ScreenshotInput.tsx',
    subject: 'input[type=file]',
  },
  'nav-item': { file: 'app/components/navbar/NavItem.tsx', subject: 'a' },
  'chat-composer': { file: `${HD}/chat/ChatComposer.tsx`, subject: 'input' },
  plain: { file: 'app/app.css', subject: 'a' },
  'plain-button': { file: 'app/app.css', subject: 'button' },
};

const CARDS: Record<string, { file: string; surface: string }> = {
  user: { file: 'app/components/user/userCard.tsx', surface: '.card-3d' },
  claim: {
    file: 'app/components/organization/tabs/ClaimCard.tsx',
    surface: '.card-3d',
  },
  'mmr-request': {
    file: 'app/features/mmr-requests/MmrRequestCard.tsx',
    surface: '.card-3d',
  },
  game: {
    file: 'app/components/game/gameCard/gameCard.tsx',
    surface: '.shadow-elevated',
  },
  team: {
    file: 'app/components/team/teamCard.tsx',
    surface: '.shadow-elevated',
  },
};

const TOASTS: readonly ToastKind[] = [
  'plain',
  'success',
  'error',
  'warning',
  'info',
];

/** What each capture shows. Editing a class with a state variant needs a capture in that state. */
export const COVERS: Record<string, { files: string[]; states: State[] }> = {
  buttons: { files: BUTTON_FILES, states: ['rest'] },
  'buttons-hover': { files: BUTTON_FILES, states: ['hover'] },
  'buttons-active': { files: BUTTON_FILES, states: ['active'] },
  'buttons-disabled': { files: BUTTON_FILES, states: ['disabled'] },
  hotkeys: { files: [`${UI}/button.tsx`], states: ['rest', 'disabled'] },
  controls: { files: CONTROL_FILES, states: ['rest', 'checked'] },
  'controls-hover': { files: CONTROL_FILES, states: ['hover'] },
  'controls-disabled': { files: CONTROL_FILES, states: ['disabled'] },
  surfaces: { files: SURFACE_FILES, states: ['rest'] },
  'surfaces-hover': { files: SURFACE_FILES, states: ['hover'] },
  bracket: {
    files: [
      'app/components/bracket/BracketBadge.tsx',
      'app/components/bracket/edges/BracketEdge.tsx',
      `${UI}/base-handle.tsx`,
    ],
    states: ['rest'],
  },
  strips: { files: STRIP_FILES, states: ['rest'] },
  'strips-hover': { files: STRIP_FILES, states: ['hover'] },
  tables: { files: TABLE_FILES, states: ['rest'] },
  'tables-hover': { files: TABLE_FILES, states: ['hover'] },
  domain: { files: DOMAIN_FILES, states: ['rest', 'disabled'] },
  'domain-hover': { files: DOMAIN_FILES, states: ['hover'] },
  'tournament-discord': { files: TOURNAMENT_DISCORD_FILES, states: ['rest'] },
  'tournament-discord-hover': {
    files: TOURNAMENT_DISCORD_FILES,
    states: ['hover'],
  },
  'status-text': { files: STATUS_TEXT_FILES, states: ['rest'] },
  'status-text-hover': { files: STATUS_TEXT_FILES, states: ['hover'] },
  'status-text-disabled': { files: STATUS_TEXT_FILES, states: ['disabled'] },
  ...Object.fromEntries(
    ['steam-menu', 'mobile-actions-menu'].flatMap((name, i) => [
      [name, { files: [STATUS_MENU_FILES[i]], states: ['open'] as State[] }],
      [
        `${name}-hover`,
        {
          files: [STATUS_MENU_FILES[i]],
          states: ['open', 'hover', 'focus'] as State[],
        },
      ],
    ]),
  ),
  'dota-profile': {
    files: ['app/components/player/DotaProfileCard.tsx'],
    states: ['rest'],
  },
  'dota-profile-hover': {
    files: ['app/components/player/DotaProfileCard.tsx'],
    states: ['hover'],
  },
  reserve: { files: [`${TD}/timer/DraftClockBar.tsx`], states: ['rest'] },
  'select-open': {
    files: [`${UI}/select.tsx`],
    states: ['open', 'checked', 'disabled'],
  },
  'brand-select-open': {
    files: [`${UI}/brand-select.tsx`],
    states: ['open', 'checked', 'focus', 'disabled'],
  },
  'brand-select-item-focus': {
    files: [`${UI}/brand-select.tsx`],
    states: ['open', 'checked', 'focus'],
  },
  'select-item-focus': {
    files: [`${UI}/select.tsx`],
    states: ['open', 'focus'],
  },
  'mobile-nav-dropdown-open': {
    files: [`${UI}/mobile-nav-dropdown.tsx`],
    states: ['open', 'checked'],
  },
  'menu-open': {
    files: [`${UI}/brand-dropdown-menu.tsx`, `${UI}/dropdown-menu.tsx`],
    states: ['open'],
  },
  'menu-open-hover': {
    files: [`${UI}/brand-dropdown-menu.tsx`, `${UI}/dropdown-menu.tsx`],
    states: ['open', 'hover', 'focus'],
  },
  ...Object.fromEntries(
    (['default', 'warning', 'destructive'] as const).map((v) => [
      `confirm-${v}`,
      {
        files: [
          `${UI}/dialogs/ConfirmDialog.tsx`,
          `${UI}/alert-dialog.tsx`,
          `${UI}/buttons/styles.ts`,
        ],
        states: ['open'] as State[],
      },
    ]),
  ),
  'alert-dialog': { files: [`${UI}/alert-dialog.tsx`], states: ['open'] },
  'alert-dialog-hover': {
    files: [`${UI}/alert-dialog.tsx`],
    states: ['open', 'hover'],
  },
  'delete-dialog': {
    files: [`${UI}/dialogs/DeleteDialog.tsx`, `${UI}/alert-dialog.tsx`],
    states: ['open', 'disabled'],
  },
  'form-dialog': {
    files: [`${UI}/dialogs/FormDialog.tsx`, `${UI}/dialog.tsx`],
    states: ['open'],
  },
  'info-dialog': {
    files: [`${UI}/dialogs/InfoDialog.tsx`, `${UI}/dialog.tsx`],
    states: ['open'],
  },
  dialog: { files: [`${UI}/dialog.tsx`], states: ['open'] },
  'dialog-close-hover': {
    files: [`${UI}/dialog.tsx`],
    states: ['open', 'hover'],
  },
  'dialog-close-focus': {
    files: [`${UI}/dialog.tsx`, 'app/app.css'],
    states: ['open', 'focus'],
  },
  sheet: { files: [`${UI}/sheet.tsx`], states: ['open'] },
  'sheet-close-hover': {
    files: [`${UI}/sheet.tsx`],
    states: ['open', 'hover'],
  },
  'team-modal': {
    files: ['app/components/team/TeamModal.tsx'],
    states: ['open'],
  },
  'team-modal-hover': {
    files: ['app/components/team/TeamModal.tsx'],
    states: ['open', 'hover'],
  },
  'league-popover': {
    files: ['app/components/league/LeaguePopover.tsx', `${UI}/popover.tsx`],
    states: ['open'],
  },
  'league-popover-hover': {
    files: ['app/components/league/LeaguePopover.tsx'],
    states: ['open', 'hover'],
  },
  'organization-popover': {
    files: ['app/components/organization/OrganizationPopover.tsx'],
    states: ['open'],
  },
  'organization-popover-hover': {
    files: ['app/components/organization/OrganizationPopover.tsx'],
    states: ['open', 'hover'],
  },
  'user-popover': {
    files: ['app/components/user/UserPopover.tsx'],
    states: ['open'],
  },
  'suggest-menu': {
    files: [`${HD}/chat/HeroSuggestMenu.tsx`, `${UI}/context-menu.tsx`],
    states: ['open'],
  },
  'suggest-menu-hover': {
    files: [`${HD}/chat/HeroSuggestMenu.tsx`, `${UI}/context-menu.tsx`],
    states: ['open', 'hover', 'focus'],
  },
  ...Object.fromEntries(
    TOASTS.map((kind) => [
      `toast-${kind}`,
      { files: [`${UI}/sonner.tsx`], states: ['open'] as State[] },
    ]),
  ),
  'toast-close-hover': {
    files: [`${UI}/sonner.tsx`],
    states: ['open', 'hover'],
  },
  ...Object.fromEntries(
    Object.entries(FOCUS).map(([id, { file }]) => [
      `focus-${id}`,
      { files: [file, 'app/app.css'], states: ['focus'] as State[] },
    ]),
  ),
  ...Object.fromEntries(
    Object.entries(CARDS).flatMap(([id, { file }]) =>
      (['rest', 'hover', 'active'] as const).map((state) => [
        `card-${id}-${state}`,
        { files: [file, 'app/app.css'], states: [state] as State[] },
      ]),
    ),
  ),
  home: {
    files: [
      'app/pages/home/home.tsx',
      'app/components/feature/FeatureCard.tsx',
      'app/components/navbar/navbar.tsx',
    ],
    states: ['rest'],
  },
  about: {
    files: [
      'app/pages/about/sections/AboutHero.tsx',
      'app/pages/about/sections/TechnologyStack.tsx',
      'app/pages/about/sections/MaintainerSection.tsx',
      'app/pages/about/sections/HistorySection.tsx',
    ],
    states: ['rest'],
  },
  'about-hover': {
    files: [
      'app/pages/about/sections/AboutHero.tsx',
      'app/pages/about/sections/TechnologyStack.tsx',
      'app/pages/about/sections/MaintainerSection.tsx',
      'app/pages/about/sections/HistorySection.tsx',
    ],
    states: ['hover'],
  },
  navbar: { files: NAVBAR_FILES, states: ['rest'] },
  'navbar-hover': { files: NAVBAR_FILES, states: ['hover'] },
  'home-hover': {
    files: [
      'app/pages/home/home.tsx',
      'app/components/feature/FeatureCard.tsx',
    ],
    states: ['hover'],
  },
  tournaments: {
    files: ['app/components/tournament/card/TournamentCard.tsx'],
    states: ['rest'],
  },
  'tournaments-hover': {
    files: ['app/components/tournament/card/TournamentCard.tsx'],
    states: ['hover'],
  },
  'create-tournament': {
    files: [
      'app/components/tournament/create/createModal.tsx',
      'app/components/tournament/create/editForm.tsx',
      `${UI}/dialogs/FormDialog.tsx`,
    ],
    states: ['open'],
  },
  'tournament-players': {
    files: ['app/pages/tournament/tabs/PlayersTab.tsx'],
    states: ['rest'],
  },
  'tournament-teams': {
    files: [
      'app/pages/tournament/tabs/TeamsTab.tsx',
      'app/components/user/UserStripLeagueStats.tsx',
      'app/features/league-stats/format.ts',
    ],
    states: ['rest'],
  },
  'tournament-issues': {
    files: ['app/pages/tournament/hasErrors.tsx'],
    states: ['open'],
  },
  'tournament-bracket': {
    files: [
      'app/components/bracket/nodes/MatchNode.tsx',
      'app/components/bracket/BracketBadge.tsx',
      'app/components/bracket/edges/BracketEdge.tsx',
    ],
    states: ['rest'],
  },
  'match-details': {
    files: [
      'app/components/bracket/modals/MatchStatsModal.tsx',
      'app/components/team/teamCard.tsx',
    ],
    states: ['open'],
  },
  organization: { files: ['app/routes/organization.tsx'], states: ['rest'] },
  'organization-promotion': {
    files: ['app/features/promotion/ComposePanel.tsx'],
    states: ['open'],
  },
  'org-settings-general': {
    files: [
      'app/components/organization/OrgSettingsDialog.tsx',
      'app/components/patterns/SectionSidebarLayout.tsx',
    ],
    states: ['open', 'checked'],
  },
  'org-settings-search': {
    files: ['app/components/patterns/SectionSidebarLayout.tsx'],
    states: ['open', 'focus'],
  },
  'org-settings-discord': {
    files: ['app/features/discord-connect/DiscordConnectionCard.tsx'],
    states: ['open'],
  },
  'org-settings-admins': {
    files: ['app/components/admin-team/AdminTeamSection.tsx'],
    states: ['open'],
  },
  'roster-config': {
    files: ['app/components/events/RosterConfigSection.tsx', `${UI}/alert.tsx`],
    states: ['open', 'checked'],
  },
  'add-user-modal': {
    files: ['app/components/user/AddUserModal/AddUserModal.tsx'],
    states: ['open'],
  },
  event: { files: ['app/routes/event.tsx'], states: ['rest'] },
  'event-signups': {
    files: ['app/components/user/UserEventStrip.tsx'],
    states: ['rest'],
  },
  'event-discord': {
    files: ['app/components/events/DiscordLogSection.tsx'],
    states: ['rest'],
  },
  'event-discord-hover': {
    files: ['app/components/events/DiscordLogSection.tsx'],
    states: ['hover'],
  },
  'player-card': {
    files: [`${UI}/shared-popover-renderer.tsx`],
    states: ['open'],
  },
  'player-modal': {
    files: ['app/components/player/PlayerModal.tsx'],
    states: ['open'],
  },
  events: { files: ['app/routes/events.tsx'], states: ['rest'] },
  'events-filtered': { files: ['app/routes/events.tsx'], states: ['checked'] },
  series: { files: ['app/routes/series.tsx'], states: ['rest'] },
  'series-hover': { files: ['app/routes/series.tsx'], states: ['hover'] },
  leaderboard: {
    files: [
      'app/features/leaderboard/LeaderboardPage.tsx',
      'app/features/leaderboard/LeaderboardTable.tsx',
      'app/features/league-stats/format.ts',
    ],
    states: ['rest'],
  },
  'leaderboard-hover': {
    files: ['app/features/leaderboard/LeaderboardTable.tsx'],
    states: ['hover'],
  },
  'league-matches': { files: ['app/routes/league.tsx'], states: ['rest'] },
  'user-profile': {
    files: ['app/pages/user/UserProfilePage.tsx'],
    states: ['rest'],
  },
  'org-mmr': {
    files: ['app/features/mmr-requests/OrgsMmrTab.tsx'],
    states: ['rest'],
  },
  'org-mmr-hover': {
    files: ['app/features/mmr-requests/OrgsMmrTab.tsx'],
    states: ['hover'],
  },
  'account-menu': {
    files: ['app/components/navbar/login.tsx', `${UI}/dropdown-menu.tsx`],
    states: ['open'],
  },
  'account-menu-hover': {
    files: ['app/components/navbar/login.tsx', `${UI}/dropdown-menu.tsx`],
    states: ['open', 'hover', 'focus'],
  },
  'docs-menu': {
    files: ['app/components/navbar/DocsDropdown.tsx'],
    states: ['open'],
  },
  'docs-menu-hover': {
    files: ['app/components/navbar/DocsDropdown.tsx'],
    states: ['open', 'hover'],
  },
  'mobile-nav': {
    files: ['app/components/navbar/MobileNav.tsx', `${UI}/sheet.tsx`],
    states: ['open'],
  },
  'mobile-nav-hover': {
    files: ['app/components/navbar/MobileNav.tsx'],
    states: ['open', 'hover'],
  },
  'active-draft-banner': {
    files: [`${TD}/ActiveDraftBanner.tsx`, `${TD}/FloatingDraftIndicator.tsx`],
    states: ['rest'],
  },
  'active-draft-banner-hover': {
    files: [`${TD}/ActiveDraftBanner.tsx`, `${TD}/FloatingDraftIndicator.tsx`],
    states: ['hover'],
  },
  'team-draft': {
    files: [`${TD}/sections/AvailablePlayersSection.tsx`],
    states: ['open'],
  },
  'team-draft-shuffle': {
    files: [`${TD}/sections/AvailablePlayersSection.tsx`],
    states: ['open'],
  },
  'draft-moderation-menu': {
    files: [`${TD}/buttons/DraftModerationDropdown.tsx`],
    states: ['open'],
  },
  'draft-style-dialog': {
    files: [`${TD}/buttons/draftStyleModal.tsx`],
    states: ['open'],
  },
  'team-draft-completed': {
    files: [`${TD}/CompletedTeamDraftView.tsx`],
    states: ['open'],
  },
  'team-draft-positions': {
    files: [
      `${TD}/CompletedTeamDraftView.tsx`,
      `${TD}/TeamPositionCoverage.tsx`,
    ],
    states: ['open'],
  },
  'tie-roll': { files: [`${TD}/TieRollPopup.tsx`], states: ['open'] },
  'tie-roll-hover': {
    files: [`${TD}/TieRollPopup.tsx`],
    states: ['open', 'hover'],
  },
  'draft-history': {
    files: ['app/features/draft-history/DraftHistoryNavigation.tsx'],
    states: ['open'],
  },
  'draft-history-focus': {
    files: ['app/features/draft-history/DraftHistoryNavigation.tsx'],
    states: ['open', 'focus'],
  },
  'hero-draft': {
    files: [
      `${HD}/HeroDraftModal.tsx`,
      `${HD}/HeroDraftContent.tsx`,
      `${HD}/DraftTopBar.tsx`,
      `${HD}/DraftPanel.tsx`,
      `${HD}/HeroGrid.tsx`,
    ],
    states: ['open'],
  },
  'hero-draft-loading': {
    files: ['app/pages/herodraft/HeroDraftPage.tsx'],
    states: ['rest'],
  },
  'hero-draft-completed': {
    files: [`${HD}/CompletedDraftView.tsx`],
    states: ['open'],
  },
  'hero-draft-history': {
    files: [`${HD}/HeroDraftHistoryModal.tsx`],
    states: ['open'],
  },
  'hero-draft-full': {
    files: [`${HD}/DraftPanel.tsx`, `${HD}/DraftTopBar.tsx`],
    states: ['open'],
  },
};

const VIEWPORTS = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const;
type Vp = keyof typeof VIEWPORTS;

const GALLERY_URL = '/tests/playwright/e2e/visual/parityGallery.tsx';
const OUTLET = '#outlet_root > [data-slot="scroll-area-viewport"]';

/**
 * framer-motion drives the badge pulse inline, so neither reduced motion nor `animations` stops
 * it. A transition that ends inside a capture leaves its layer rastered at the wrong scale.
 */
const FREEZE = `*, *::before, *::after { transition: none !important; }
[data-testid="draft-notification-badge"] {
  transform: none !important;
  opacity: 1 !important;
}`;

/** The seed has no league stats: one row per win-rate tone and MMR direction. */
const LEADERBOARD = {
  count: 3,
  next: null,
  previous: null,
  results: [0.7, 0.5, 0.3].map((win_rate, i) => ({
    user_id: 990001 + i,
    username: `parity_${i + 1}`,
    avatar: null,
    base_mmr: 4000,
    league_mmr: 4100 - i * 100,
    mmr_adjustment: 100 - i * 100,
    games_played: 10,
    win_rate,
    avg_kills: 5,
    avg_deaths: 4,
    avg_assists: 9,
    avg_kda: 3.5 - i,
    avg_gpm: 450,
    avg_xpm: 500,
  })),
};

let seed: AuditSeed;
let signups: SignupHistoryData;
let history: TeamHistoryData;
let promotion: { org: number; event: number };
let captain: number;
let heroDraft: number;
const draftPks: Record<string, number> = {};

/** Noon UTC today: both sides of a run share it, and seeded events keep their buckets. */
function frozenNow(): Date {
  const now = new Date();
  now.setUTCHours(12, 0, 0, 0);
  return now;
}

const inFlight = new WeakMap<Page, { open: Set<Request>; last: number }>();

function trackRequests(page: Page): void {
  const state = { open: new Set<Request>(), last: Date.now() };
  inFlight.set(page, state);
  page.on('request', (r) => {
    state.open.add(r);
    state.last = Date.now();
  });
  const done = (r: Request) => {
    state.open.delete(r);
    state.last = Date.now();
  };
  page.on('requestfinished', done);
  page.on('requestfailed', done);
}

/** Waits for a quiet network at any time; `networkidle` only covers the last page load. */
async function settle(page: Page): Promise<void> {
  const state = inFlight.get(page)!;
  await expect
    .poll(() => state.open.size === 0 && Date.now() - state.last > 400, {
      intervals: [50],
      timeout: 20_000,
    })
    .toBe(true);
  await page.addStyleTag({ content: FREEZE });
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(
      [...document.images].map((img) => {
        img.loading = 'eager';
        return img.complete ? null : img.decode().catch(() => null);
      }),
    );
  });
}

async function park(page: Page): Promise<void> {
  const size = page.viewportSize()!;
  await page.mouse.move(size.width - 1, size.height - 1);
}

/**
 * Tailwind registers its gradient stops as `<color>`, so a stop reaches the gradient
 * rounded to six digits; the same stop read from a theme token does not, and single pixels
 * land one step (1/255) apart. A script registration beats `@property`, so this drops the
 * rounding from both runs.
 */
async function keepGradientPrecision(page: Page): Promise<void> {
  await page.addInitScript(() => {
    for (const stop of ['from', 'via', 'to'])
      CSS.registerProperty({
        name: `--tw-gradient-${stop}`,
        syntax: '*',
        inherits: false,
        initialValue: '#0000',
      });
  });
}

/** A viewer without a profile gets a 404, whose retry outlasts `settle`; sign-up waits for it. */
const signupEnabled = (page: Page) =>
  expect(page.getByTestId('event-signup-btn')).toBeEnabled({ timeout: 20_000 });

async function visit(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await expect(
    page.locator('nav, [data-testid="nav-root"]').first(),
  ).toBeVisible({
    timeout: 30_000,
  });
  await page.waitForLoadState('networkidle');
}

async function capture(
  target: Page | Locator,
  name: string,
  vp: Vp,
): Promise<void> {
  if (!(name in COVERS)) throw new Error(`${name} is not in COVERS`);
  const page = 'page' in target ? target.page() : target;
  await settle(page);
  await expect(target).toHaveScreenshot(`${name}-${vp}.png`, {
    threshold: 0,
    maxDiffPixels: 0,
    animations: 'disabled',
    timeout: 20_000,
  });
}

/** Grows the viewport to the page's height: the app scrolls inside #outlet_root, not the document. */
async function growToContent(page: Page, vp: Vp): Promise<void> {
  const extra = await page
    .locator(OUTLET)
    .evaluate((el) => el.scrollHeight - el.clientHeight);
  const { width, height } = VIEWPORTS[vp];
  await page.setViewportSize({
    width,
    height: Math.min(height + Math.max(0, extra), 8_000),
  });
  await park(page);
}

async function mountGallery(page: Page, section: string): Promise<Locator> {
  await visit(page, '/about');
  // The admin has a draft to pick in; its pill would cover the section on phones.
  await page.addStyleTag({
    content:
      '[data-testid="floating-draft-indicator"] { display: none !important; }',
  });
  await page.evaluate(
    async ([url, name]) => {
      const gallery = (await import(
        /* @vite-ignore */ url
      )) as typeof import('./parityGallery');
      const el = document.body.appendChild(document.createElement('div'));
      el.id = 'parity-gallery';
      el.dataset.section = name;
      gallery.mount(el);
    },
    [GALLERY_URL, section] as const,
  );
  const root = page.locator('#parity-gallery');
  await expect(root.locator('[data-mounted]')).toBeAttached();
  await park(page);
  return root;
}

/** Forces pseudo-classes on every element under `selector`; one capture then shows a whole grid. */
async function force(
  page: Page,
  selector: string,
  states: ('hover' | 'active' | 'focus')[],
): Promise<void> {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('DOM.enable');
  await cdp.send('CSS.enable');
  const { root } = await cdp.send('DOM.getDocument', { depth: 0 });
  const { nodeIds } = await cdp.send('DOM.querySelectorAll', {
    nodeId: root.nodeId,
    selector: `${selector}, ${selector} *`,
  });
  expect(nodeIds.length, `${selector} matches nothing`).toBeGreaterThan(0);
  for (const nodeId of nodeIds) {
    await cdp.send('CSS.forcePseudoState', {
      nodeId,
      forcedPseudoClasses: states,
    });
  }
  await page
    .locator(`${selector} [data-slot="button"]`)
    .evaluateAll((els) =>
      els.forEach((el) =>
        el.dispatchEvent(
          new CustomEvent('btn-surface:size', { bubbles: true }),
        ),
      ),
    );
}

async function tabTo(page: Page, subject: Locator): Promise<void> {
  await expect(async () => {
    await page.keyboard.press('Tab');
    expect(await subject.evaluate((el) => el.matches(':focus-visible'))).toBe(
      true,
    );
  }).toPass({ timeout: 10_000, intervals: [0] });
}

async function activeDraftCaptain(ctx: BrowserContext): Promise<number> {
  const t = await getTournamentByKey(ctx, 'draft_captain_turn');
  if (!t) throw new Error('draft_captain_turn missing');
  for (const { captain } of t.teams ?? []) {
    await loginAsUser(ctx, captain);
    const res = await ctx.request.get(`${API_URL}/current_user`);
    const body = (await res.json()) as { active_drafts?: unknown[] };
    if (body.active_drafts?.length) return captain;
  }
  throw new Error('No draft_captain_turn captain has a pending pick');
}

type HeroDraftTeamFrame = {
  id: number;
  team_name: string;
  is_first_pick: boolean;
  is_radiant: boolean;
};

type HeroDraftFrame = {
  state: string;
  current_round: number | null;
  draft_config: { eligible_hero_ids: number[] };
  roll_winner: HeroDraftTeamFrame;
  draft_teams: HeroDraftTeamFrame[];
  rounds: {
    draft_team: number;
    team_name: string;
    hero_id: number | null;
    state: string;
    started_at: string | null;
    completed_at: string | null;
  }[];
};

/** Serves the draft socket from a fixed state: real rounds carry server time and random heroes. */
async function mockHeroDraft(page: Page, rounds: number): Promise<void> {
  const res = await page.request.get(`${API_URL}/herodraft/${heroDraft}/`);
  const state = (await res.json()) as HeroDraftFrame;
  const at = frozenNow().toISOString();
  const pool = state.draft_config.eligible_hero_ids;
  // Which team picks first can change when the seed rebuilds the draft.
  const firstId = state.draft_teams.find((t) => t.is_first_pick)!.id;
  const teams = state.draft_teams.sort((x, y) =>
    x.team_name < y.team_name ? -1 : 1,
  );
  teams.forEach((team, i) =>
    Object.assign(team, {
      id: i + 1,
      is_first_pick: i === 0,
      is_radiant: i === 1,
    }),
  );
  state.roll_winner = teams[0];
  const done = rounds >= state.rounds.length;
  state.rounds.forEach((round, i) => {
    const team = teams[round.draft_team === firstId ? 0 : 1];
    round.draft_team = team.id;
    round.team_name = team.team_name;
    round.state =
      i < rounds ? 'completed' : i === rounds ? 'active' : 'planned';
    round.hero_id = i < rounds ? pool[i] : null;
    round.started_at = i <= rounds ? at : null;
    round.completed_at = i < rounds ? at : null;
  });
  state.state = done ? 'completed' : 'drafting';
  state.current_round = done ? null : rounds;
  await page.routeWebSocket(/\/api\/herodraft\/\d+\//, (ws) => {
    ws.send(
      JSON.stringify({
        type: 'initial_state',
        draft_state: state,
        server_time: at,
      }),
    );
    if (done) return;
    ws.send(
      JSON.stringify({
        type: 'herodraft_tick',
        draft_state: 'drafting',
        server_time: at,
        current_round: rounds,
        active_team_id: state.rounds[rounds].draft_team,
        round_started_at: at,
        round_grace_time_ms: 30_000,
        team_a_id: 1,
        team_a_reserve_ms: 90_000,
        team_b_id: 2,
        team_b_reserve_ms: 45_000,
        timer_enabled: true,
      }),
    );
  });
  await page.goto(`/herodraft/${heroDraft}`);
}

test.beforeAll(async ({ browser }) => {
  test.setTimeout(180_000);
  seed = await resolveAuditSeed(browser);
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  signups = await getSignupHistoryData(ctx);
  history = await getTeamHistory(ctx);
  // Only the recording run resets: a reset shuffles pick order, so the compare run must reuse it.
  const recording = process.env.THEME_PARITY === 'record';
  for (const key of [
    'draft_in_progress',
    'shuffle_draft_in_progress',
    'draft_completed',
  ])
    draftPks[key] = recording
      ? (await resetTimerTournament(ctx, key)).pk
      : (await getTournamentByKey(ctx, key))!.pk;
  heroDraft = (await getHeroDraftByKey(ctx, 'drafting_phase'))!.pk;
  const orgs = await getOrgFeaturesData(ctx.request);
  promotion = { org: orgs.orgs.features.pk, event: orgs.events.upcoming.pk };
  captain = await activeDraftCaptain(ctx);
  // Vite bundles the gallery's own dependencies on first import and reloads the page.
  const page = await ctx.newPage();
  await expect(async () => {
    await mountGallery(page, 'hotkeys');
    await page.waitForTimeout(3_000);
    await expect(page.locator('#parity-gallery button').first()).toBeVisible({
      timeout: 1_000,
    });
  }).toPass({ timeout: 150_000 });
  await ctx.close();
});

for (const vp of Object.keys(VIEWPORTS) as Vp[]) {
  test.describe(`theme parity ${vp}`, () => {
    test.use({
      viewport: VIEWPORTS[vp],
      contextOptions: { reducedMotion: 'reduce' },
    });

    test.beforeEach(async ({ page, context }) => {
      test.setTimeout(120_000);
      trackRequests(page);
      await keepGradientPrecision(page);
      // "Closest" is measured from the backend's clock, which is not frozen.
      await page.route(/[?&]ordering=closest\b/, (route) =>
        route.continue({
          url: route
            .request()
            .url()
            .replace('ordering=closest', 'ordering=scheduled_at'),
        }),
      );
      await page.clock.setFixedTime(frozenNow());
      await loginAdmin(context);
    });

    test('buttons', async ({ page }) => {
      const root = await mountGallery(page, 'buttons');
      await capture(root, 'buttons', vp);
      await force(page, '#parity-gallery', ['hover']);
      await capture(root, 'buttons-hover', vp);
      await force(page, '#parity-gallery', ['hover', 'active']);
      await capture(root, 'buttons-active', vp);
    });

    test('disabled buttons and hotkeys', async ({ page }) => {
      await capture(
        await mountGallery(page, 'buttons-disabled'),
        'buttons-disabled',
        vp,
      );
      await capture(await mountGallery(page, 'hotkeys'), 'hotkeys', vp);
    });

    for (const section of [
      'controls',
      'surfaces',
      'strips',
      'tables',
      'domain',
      'tournament-discord',
      'status-text',
      'dota-profile',
    ]) {
      test(section, async ({ page }) => {
        const root = await mountGallery(page, section);
        await capture(root, section, vp);
        await force(page, '#parity-gallery', ['hover']);
        await capture(root, `${section}-hover`, vp);
      });
    }

    test('disabled controls and bracket parts', async ({ page }) => {
      await capture(
        await mountGallery(page, 'controls-disabled'),
        'controls-disabled',
        vp,
      );
      await capture(await mountGallery(page, 'bracket'), 'bracket', vp);
    });

    test('status text in controls', async ({ page }) => {
      await capture(
        await mountGallery(page, 'status-text-disabled'),
        'status-text-disabled',
        vp,
      );
      for (const [name, trigger, items] of [
        ['steam-menu', 'steam-verification-menu', 1],
        ['mobile-actions-menu', 'parity-mobile-actions', 3],
      ] as const) {
        await mountGallery(page, 'status-text');
        await page.locator('#parity-gallery').getByTestId(trigger).click();
        await expect(page.getByRole('menuitem')).toHaveCount(items);
        await park(page);
        await capture(page, name, vp);
        await force(page, '[role="menu"]', ['hover', 'focus']);
        await capture(page, `${name}-hover`, vp);
      }
    });

    test('reserve clock', async ({ page }) => {
      await mountGallery(page, 'reserve');
      await capture(page, 'reserve', vp);
    });

    test('open menus', async ({ page }) => {
      for (const kind of ['select', 'brand-select']) {
        await mountGallery(page, `${kind}-open`);
        const items = page.getByRole('option');
        await expect(items).toHaveCount(3);
        await capture(page, `${kind}-open`, vp);
        await items.nth(1).hover();
        await expect(items.nth(1)).toBeFocused();
        await capture(page, `${kind}-item-focus`, vp);
      }

      await mountGallery(page, 'controls');
      await page.getByTestId('parity-nav-primary').click();
      await expect(page.getByRole('option')).toHaveCount(2);
      await capture(page, 'mobile-nav-dropdown-open', vp);

      await mountGallery(page, 'buttons');
      await page.getByTestId('parity-menu-primary').click();
      await expect(page.getByRole('menuitem')).toHaveCount(5);
      await capture(page, 'menu-open', vp);
      await force(page, '[role="menu"]', ['hover', 'focus']);
      await capture(page, 'menu-open-hover', vp);

      await mountGallery(page, 'suggest-menu');
      await page.locator('[data-trigger]').click({ button: 'right' });
      await expect(page.getByRole('menuitem')).toHaveCount(2);
      await capture(page, 'suggest-menu', vp);
      await force(page, '[role="menu"]', ['hover', 'focus']);
      await capture(page, 'suggest-menu-hover', vp);
    });

    test('dialogs', async ({ page }) => {
      for (const name of [
        'confirm-default',
        'confirm-warning',
        'confirm-destructive',
        'delete-dialog',
        'form-dialog',
        'info-dialog',
      ]) {
        await mountGallery(page, name);
        await expect(
          page.locator('[role=dialog], [role=alertdialog]'),
        ).toBeVisible();
        await capture(page, name, vp);
      }

      await mountGallery(page, 'alert-dialog');
      await capture(page, 'alert-dialog', vp);
      await force(page, '[role="alertdialog"]', ['hover']);
      await capture(page, 'alert-dialog-hover', vp);

      await mountGallery(page, 'dialog');
      await capture(page, 'dialog', vp);
      const close = page.getByTestId('dialog-close-button');
      await close.hover();
      await capture(page, 'dialog-close-hover', vp);
      await park(page);
      await close.evaluate((el: HTMLElement) => el.blur());
      await tabTo(page, close);
      await capture(page, 'dialog-close-focus', vp);

      await mountGallery(page, 'sheet');
      await capture(page, 'sheet', vp);
      await page.getByTestId('sheet-close-button').hover();
      await capture(page, 'sheet-close-hover', vp);
    });

    test('team modal and popovers', async ({ page }) => {
      await mountGallery(page, 'team-modal');
      await capture(page, 'team-modal', vp);
      await force(page, '[role="dialog"]', ['hover']);
      await capture(page, 'team-modal-hover', vp);

      for (const kind of ['league', 'organization']) {
        await mountGallery(page, `${kind}-popover`);
        await page.locator('[data-trigger]').hover();
        const card = page.locator('[data-slot="popover-content"]');
        await expect(card).toBeVisible();
        await capture(page, `${kind}-popover`, vp);
        await force(page, '[data-slot="popover-content"]', ['hover']);
        await capture(page, `${kind}-popover-hover`, vp);
      }
      await mountGallery(page, 'user-popover');
      await page.locator('[data-trigger]').hover();
      await expect(page.getByText('Anchor').nth(1)).toBeVisible();
      await capture(page, 'user-popover', vp);
    });

    test('toasts', async ({ page }) => {
      for (const kind of TOASTS) {
        await visit(page, '/about');
        await page.evaluate(
          async ([url, k]) => {
            const gallery = (await import(
              /* @vite-ignore */ url
            )) as typeof import('./parityGallery');
            gallery.showToast(k);
          },
          [GALLERY_URL, kind] as const,
        );
        await expect(page.locator('[data-sonner-toast]')).toHaveCount(1);
        await park(page);
        await capture(page, `toast-${kind}`, vp);
      }
      await page.locator('[data-close-button]').hover();
      await capture(page, 'toast-close-hover', vp);
    });

    test('keyboard focus', async ({ page }) => {
      await mountGallery(page, 'focus');
      for (const [id, { subject }] of Object.entries(FOCUS)) {
        const box = page.locator(`[data-focus="${id}"]`);
        await box
          .locator('[data-start]')
          .evaluate((el: HTMLElement) => el.focus());
        await tabTo(page, box.locator(subject).first());
        await capture(box, `focus-${id}`, vp);
      }
    });

    test('cards', async ({ page }) => {
      await mountGallery(page, 'cards');
      for (const [id, { surface }] of Object.entries(CARDS)) {
        const box = page.locator(`[data-card="${id}"]`);
        const card = box.locator(surface).first();
        await card.scrollIntoViewIfNeeded();
        await park(page);
        await capture(box, `card-${id}-rest`, vp);
        await card.hover({ position: { x: 6, y: 24 } });
        await capture(box, `card-${id}-hover`, vp);
        await page.mouse.down();
        await capture(box, `card-${id}-active`, vp);
        await page.mouse.up();
      }
    });

    const PAGES: {
      name: string;
      path: () => string;
      ready: string;
      hover?: boolean;
      settled?: (page: Page) => Promise<void>;
    }[] = [
      { name: 'home', path: () => '/', ready: 'h1', hover: true },
      { name: 'about', path: () => '/about', ready: 'h1', hover: true },
      {
        name: 'tournaments',
        path: () => '/tournaments',
        ready: '[data-testid="tournament-card-state"]',
        hover: true,
      },
      {
        name: 'tournament-players',
        path: () => `/tournament/${seed.tournamentPk}/players`,
        ready: '[data-testid="playersTabContent"]',
      },
      {
        name: 'tournament-teams',
        path: () => `/tournament/${seed.tournamentPk}/teams`,
        ready: '[data-testid="team-card-name"]',
      },
      {
        name: 'organization',
        path: () => `/organizations/${signups.org_pk}`,
        ready: '[data-testid="org-page-content"]',
      },
      {
        name: 'event',
        path: () => `/events/${signups.event_pk}`,
        ready: 'h1',
        settled: signupEnabled,
      },
      {
        name: 'event-signups',
        path: () => `/events/${signups.event_pk}/signups`,
        ready: '[data-testid^="event-signup-row-"]',
        settled: signupEnabled,
      },
      {
        name: 'event-discord',
        path: () => `/events/${seed.eventPk}/discord`,
        ready: '[role="tabpanel"] table',
        hover: true,
      },
      {
        name: 'events',
        path: () => '/events',
        ready: '[data-testid="event-card-name"]',
      },
      {
        name: 'series',
        path: () => `/event-series/${seed.repeaterId}`,
        ready: 'h1',
        hover: true,
      },
      {
        name: 'league-matches',
        path: () => '/leagues/1/matches',
        ready: '[data-testid^="league-match-card-"]',
      },
      {
        name: 'user-profile',
        path: () => '/user/1003',
        ready: '[data-testid="user-card-nickname"]',
      },
      {
        name: 'org-mmr',
        path: () => '/user/1003?tab=leagues',
        ready: '[data-testid^="mmr-org-block-"]',
        hover: true,
      },
    ];
    for (const p of PAGES) {
      test(`page ${p.name}`, async ({ page }) => {
        await visit(page, p.path());
        await expect(page.locator(p.ready).first()).toBeVisible({
          timeout: 20_000,
        });
        await p.settled?.(page);
        await growToContent(page, vp);
        await capture(page, p.name, vp);
        if (p.hover) {
          await force(page, '#outlet_root', ['hover']);
          await capture(page, `${p.name}-hover`, vp);
        }
      });
    }

    test('tie roll', async ({ page }) => {
      await mountGallery(page, 'tie-roll');
      await expect(page.locator('[data-winner="true"]')).toBeVisible();
      await capture(page, 'tie-roll', vp);
      await page.getByTestId('tie-roll-close').hover();
      await capture(page, 'tie-roll-hover', vp);
    });

    test('navbar', async ({ page }) => {
      await page.route('https://api.github.com/repos/**', (route) =>
        route.fulfill({
          json: { stargazers_count: 42 },
          headers: { 'access-control-allow-origin': '*' },
        }),
      );
      // Titles and subtitles of every item show from 1920px.
      if (vp === 'desktop')
        await page.setViewportSize({ width: 1920, height: 900 });
      await visit(page, '/about');
      const nav = page.getByTestId('nav-root');
      if (vp === 'desktop') await expect(nav.getByText('42')).toBeVisible();
      await park(page);
      await capture(nav, 'navbar', vp);
      await force(page, '[data-testid="nav-root"]', ['hover']);
      await capture(nav, 'navbar-hover', vp);
    });

    test('navigation menus', async ({ page }) => {
      await visit(page, '/about');
      await page
        .locator('button:has([data-testid="user-avatar"]):visible')
        .first()
        .click();
      await expect(page.getByTestId('navbarLogoutButton')).toBeVisible();
      await capture(page, 'account-menu', vp);
      await force(page, '[role="menu"]', ['hover', 'focus']);
      await capture(page, 'account-menu-hover', vp);

      await visit(page, '/about');
      if (vp === 'desktop') {
        await page.getByTestId('nav-docs-trigger').click();
        await expect(page.getByTestId('nav-docs-panel')).toBeVisible();
        await park(page);
        await capture(page, 'docs-menu', vp);
        await force(page, '[data-testid="nav-docs-panel"]', ['hover']);
        await capture(page, 'docs-menu-hover', vp);
        return;
      }
      await page.getByTestId('mobileNavToggle').click();
      await page.getByTestId('mobile-nav-docs-trigger').click();
      await park(page);
      await capture(page, 'mobile-nav', vp);
      await force(page, '[role="dialog"]', ['hover']);
      await capture(page, 'mobile-nav-hover', vp);
    });

    test('active draft banner', async ({ page, context }) => {
      await loginAsUser(context, captain);
      await visit(page, '/about');
      const banner = page.getByTestId(
        vp === 'desktop' ? 'active-draft-banner' : 'floating-draft-indicator',
      );
      await expect(banner).toBeVisible();
      await park(page);
      await capture(page, 'active-draft-banner', vp);
      await force(
        page,
        `[data-testid="${vp === 'desktop' ? 'active-draft-banner' : 'floating-draft-indicator'}"]`,
        ['hover'],
      );
      await capture(page, 'active-draft-banner-hover', vp);
    });

    test('tournament dialogs', async ({ page }) => {
      await visit(page, '/tournaments');
      await page.getByTestId('tournament-create-button').first().click();
      await expect(page.getByRole('dialog')).toBeVisible();
      await park(page);
      await capture(page, 'create-tournament', vp);

      await visit(page, `/tournament/${seed.tournamentPk}/players`);
      const toggle = page.getByTestId('incomplete-profiles-toggle');
      await expect(toggle).toBeVisible();
      if ((await toggle.getAttribute('data-state')) !== 'open')
        await toggle.click();
      await expect(toggle).toHaveAttribute('data-state', 'open');
      await park(page);
      await capture(
        page.getByTestId('incomplete-profiles-banner'),
        'tournament-issues',
        vp,
      );

      await visit(page, `/tournament/${seed.tournamentPk}/games`);
      const node = page.getByTestId('bracket-match-node').first();
      await expect(node).toBeVisible({ timeout: 20_000 });
      await capture(page, 'tournament-bracket', vp);
      await node.click();
      await expect(page.getByTestId('matchStatsModal')).toBeVisible();
      await park(page);
      await capture(page, 'match-details', vp);
    });

    test('organization dialogs', async ({ page }) => {
      const open = async (section: string) => {
        await visit(
          page,
          `/organizations/${signups.org_pk}?settings=${section}`,
        );
        await expect(page.getByTestId('org-settings-modal')).toBeVisible();
        await park(page);
      };
      for (const section of ['general', 'discord', 'admins']) {
        await open(section);
        await capture(page, `org-settings-${section}`, vp);
      }
      await open('general');
      const search = page.locator(
        '[data-testid="org-settings-search"]:visible',
      );
      if (vp === 'phone' && !(await search.count()))
        await page.getByTestId('org-settings-nav-toggle').click();
      await search.fill('logo');
      await expect(
        page.locator('[data-testid="org-settings-search-hit"]').first(),
      ).toBeVisible();
      await capture(page, 'org-settings-search', vp);

      await visit(page, `/event-series/${seed.repeaterId}`);
      await page.getByTestId('edit-series-btn').click();
      if (vp === 'phone')
        await page.getByTestId('edit-series-nav-toggle').click();
      await page.getByTestId('edit-series-tab-rosters').click();
      await page.getByTestId('roster-mode-custom').click();
      await expect(page.getByTestId('roster-sync-warning')).toBeVisible();
      await park(page);
      await capture(page, 'roster-config', vp);

      await visit(page, `/organizations/${signups.org_pk}?tab=users`);
      await page.locator('[data-testid="org-add-member-btn"]:visible').click();
      const modal = page.getByTestId('add-user-modal');
      await modal.getByTestId('add-user-search').fill('ket');
      await expect(
        modal.locator('[data-testid^="site-user-result-"]').first(),
      ).toBeVisible();
      await park(page);
      await capture(page, 'add-user-modal', vp);
    });

    test('promotion message', async ({ page }) => {
      await visit(
        page,
        `/organizations/${promotion.org}?tab=promotion&event=${promotion.event}`,
      );
      const message = page.locator('[data-testid^="promo-candidate-message-"]');
      if (vp === 'phone')
        await page
          .getByRole('button', { name: /^Actions for/ })
          .first()
          .click();
      await message
        .and(page.locator(':enabled, [role=menuitem]'))
        .first()
        .click();
      await expect(page.getByTestId('promo-compose-panel')).toBeVisible();
      await park(page);
      await capture(page, 'organization-promotion', vp);
    });

    test('player card', async ({ page }) => {
      await visit(page, `/events/${signups.event_pk}/signups`);
      await signupEnabled(page);
      const trigger = page
        .locator('[role=button][aria-label^="View profile for"]:visible')
        .first();
      await trigger.hover();
      await expect(page.getByRole('tooltip')).toBeVisible();
      await capture(page, 'player-card', vp);
      await trigger.click();
      await expect(page.getByRole('dialog')).toBeVisible();
      await park(page);
      await capture(page, 'player-modal', vp);
    });

    test('leaderboard', async ({ page }) => {
      await page.route('**/api/steam/leaderboard/**', (route) =>
        route.fulfill({ json: LEADERBOARD }),
      );
      await visit(page, '/leaderboard');
      await expect(page.locator('tbody tr')).toHaveCount(3);
      await park(page);
      await capture(page, 'leaderboard', vp);
      await force(page, 'tbody', ['hover']);
      await capture(page, 'leaderboard-hover', vp);
    });

    test('events with a filter', async ({ page }) => {
      await visit(page, '/events');
      if (vp === 'phone') await page.getByTestId('events-filter-btn').click();
      await page.locator('[data-testid="events-state-filter"]:visible').click();
      await page
        .locator('[role=switch][data-testid^="events-state-"]')
        .first()
        .click();
      await park(page);
      await capture(page, 'events-filtered', vp);
    });

    test('team draft', async ({ page, context }) => {
      // The admin captains these drafts, and a captain's connection adds to the event count shown.
      await loginStaff(context);
      await openDraftModal(page, draftPks.draft_in_progress);
      await expect(page.getByTestId('upcoming-pick-0')).toBeVisible();
      await park(page);
      await capture(page, 'team-draft', vp);
      await page
        .locator('[role=dialog] button:has(svg.lucide-shield-alert):visible')
        .click();
      await expect(page.getByRole('menu')).toBeVisible();
      await capture(page, 'draft-moderation-menu', vp);
      await page.getByTestId('change-draft-style-option').click();
      await expect(page.getByRole('menu')).toBeHidden();
      await expect(page.getByRole('dialog').last()).toBeVisible();
      await park(page);
      await capture(page, 'draft-style-dialog', vp);

      await openDraftModal(page, draftPks.shuffle_draft_in_progress);
      await expect(page.getByTestId('pick-order-captain-0')).toBeVisible();
      await park(page);
      await capture(page, 'team-draft-shuffle', vp);

      await openDraftModal(page, draftPks.draft_completed);
      await expect(page.getByTestId('completed-team-draft-view')).toBeVisible();
      await park(page);
      await capture(page, 'team-draft-completed', vp);
      await page
        .getByTestId('completed-team-draft-view')
        .getByRole('tab', { name: 'Guessed Positions' })
        .first()
        .click();
      await park(page);
      await capture(page, 'team-draft-positions', vp);
    });

    test('draft history', async ({ page }) => {
      await visit(
        page,
        `/tournament/${history.tournament_pk}/teams/draft?history_run=${history.run_id}&checkpoint=${history.checkpoints.pick_3}`,
      );
      await expect(page.getByTestId('draft-history-navigation')).toBeVisible();
      await park(page);
      await capture(page, 'draft-history', vp);
      await tabTo(page, page.getByTestId('draft-history-checkpoint'));
      await capture(page, 'draft-history-focus', vp);
    });

    test('hero draft', async ({ page }) => {
      await mockHeroDraft(page, 12);
      await expect(
        page.getByTestId(
          vp === 'desktop'
            ? 'herodraft-main-area'
            : 'herodraft-small-screen-message',
        ),
      ).toBeVisible();
      await park(page);
      await capture(page, 'hero-draft', vp);

      const loading = await mountGallery(page, 'hero-draft-loading');
      await expect(loading.getByTestId('herodraft-loading')).toBeVisible();
      await capture(loading, 'hero-draft-loading', vp);
    });

    test('completed hero draft', async ({ page }) => {
      await mockHeroDraft(page, 24);
      await expect(page.getByTestId('completed-draft-view')).toBeVisible();
      await park(page);
      await capture(page, 'hero-draft-completed', vp);
      await page.getByTestId('herodraft-history-btn').click();
      await expect(
        page.getByRole('dialog', { name: 'Draft History' }),
      ).toBeVisible();
      await park(page);
      await capture(page, 'hero-draft-history', vp);
      if (vp === 'phone') return; // the full draft is hidden below sm
      await page.keyboard.press('Escape');
      await page.getByTestId('completed-draft-view-full').click();
      await expect(page.getByTestId('herodraft-main-area')).toBeVisible();
      await park(page);
      await capture(page, 'hero-draft-full', vp);
    });
  });
}
