/** Real components with fixed props, for the states seeded pages cannot reach. Loaded by theme-parity.spec.ts. */
import {
  focusManager,
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { Position, ReactFlow, type Edge, type Node } from '@xyflow/react';
import { Bold, Italic, Plus, TriangleAlert, Trophy } from 'lucide-react';
import { createRef, type ReactElement, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { useForm } from 'react-hook-form';
import { MemoryRouter } from 'react-router';
import { toast } from 'sonner';
import type { EventRepeaterListItem } from '~/components/api/api';
import { BracketBadge } from '~/components/bracket/BracketBadge';
import { BracketEdge } from '~/components/bracket/edges/BracketEdge';
import { DiscordComponents } from '~/components/discord/DiscordComponents';
import { DiscordMarkdown } from '~/components/discord/DiscordMarkdown';
import { RepeatersList } from '~/components/events/RepeatersList';
import { GameCard } from '~/components/game/gameCard/gameCard';
import type { GameType } from '~/components/game/types';
import { ChatComposer } from '~/components/herodraft/chat/ChatComposer';
import { ChatMessageRow } from '~/components/herodraft/chat/ChatMessageRow';
import { ChatPreview } from '~/components/herodraft/chat/ChatPreview';
import { HeroSuggestMenu } from '~/components/herodraft/chat/HeroSuggestMenu';
import { HeroDraftPresetDetails } from '~/components/herodraft/configuration/HeroDraftPresetDetails';
import type { SupportedPreset } from '~/components/herodraft/configuration/schemas.generated';
import { HeroActionToast } from '~/components/herodraft/DraftToasts';
import {
  HeroDraftPresentationProvider,
  type HeroDraftPresentation,
} from '~/components/herodraft/presentation';
import type { ChatMessage } from '~/components/herodraft/types';
import { LeaguePopover } from '~/components/league/LeaguePopover';
import type { LeagueType } from '~/components/league/schemas';
import { NavItem } from '~/components/navbar/NavItem';
import { OrganizationPopover } from '~/components/organization/OrganizationPopover';
import type { OrganizationType } from '~/components/organization/schemas';
import { ClaimCard } from '~/components/organization/tabs/ClaimCard';
import { DotaProfileCard } from '~/components/player/DotaProfileCard';
import { AdminOnlyButton } from '~/components/reusable/adminButton';
import { TeamCard } from '~/components/team/teamCard';
import { TeamModal } from '~/components/team/TeamModal';
import { TeamPopoverContent } from '~/components/team/TeamPopoverContent';
import { TeamTable } from '~/components/team/teamTable/teamTable';
import { InitDraftButton } from '~/components/teamdraft/buttons/initDraftDialog';
import { LiveAutoButtons } from '~/components/teamdraft/liveView';
import { DraftTable } from '~/components/teamdraft/roundView/draftTable';
import { TeamPositionCoverageRow } from '~/components/teamdraft/TeamPositionCoverage';
import { TieRollPopup } from '~/components/teamdraft/TieRollPopup';
import {
  DraftClockBar,
  type DraftClockBarProps,
} from '~/components/teamdraft/timer/DraftClockBar';
import { PickOrderReserve } from '~/components/teamdraft/timer/PickOrderReserve';
import { CaptainTable } from '~/components/tournament/captains/captainTable';
import { DiscordTournamentConfigSection } from '~/components/tournament/create/DiscordTournamentConfigSection';
import type {
  CreateTournamentInput,
  DiscordTournamentLogEntry,
} from '~/components/tournament/schemas';
import { DiscordActivityLog } from '~/components/tournament/settings/DiscordActivityLog';
import type { TeamType } from '~/components/tournament/types';
import { Alert, AlertDescription, AlertTitle } from '~/components/ui/alert';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '~/components/ui/alert-dialog';
import { Badge } from '~/components/ui/badge';
import { BaseHandle } from '~/components/ui/base-handle';
import { BrandDropdownMenu } from '~/components/ui/brand-dropdown-menu';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
} from '~/components/ui/brand-select';
import { Button } from '~/components/ui/button';
import {
  AddDiscordBotButton,
  CancelButton,
  ChevronNavButton,
  ConfirmButton,
  DestructiveButton,
  DotabuffButton,
  DotabuffIconButton,
  EditButton,
  EditIconButton,
  HighlightButton,
  HistoryButton,
  NavButton,
  PlusIconButton,
  PrimaryButton,
  RemoveIconButton,
  SecondaryButton,
  SendIconButton,
  SubmitButton,
  TrashIconButton,
  ViewIconButton,
  WarningButton,
  ZoomIconButton,
} from '~/components/ui/buttons';
import { Calendar } from '~/components/ui/calendar';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '~/components/ui/card';
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '~/components/ui/command';
import { ScrollFrame } from '~/components/ui/data-table';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog';
import {
  ConfirmDialog,
  DeleteDialog,
  FormDialog,
  InfoDialog,
} from '~/components/ui/dialogs';
import { Form } from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemTitle,
} from '~/components/ui/item';
import { Kbd } from '~/components/ui/kbd';
import { MobileActionsDropdown } from '~/components/ui/mobile-actions-dropdown';
import { MobileNavDropdown } from '~/components/ui/mobile-nav-dropdown';
import { NodeStatusIndicator } from '~/components/ui/node-status-indicator';
import { Progress } from '~/components/ui/progress';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import { ScrollArea } from '~/components/ui/scroll-area';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '~/components/ui/sheet';
import { Slider } from '~/components/ui/slider';
import { Switch } from '~/components/ui/switch';
import { Tabs, TabsList, TabsTrigger } from '~/components/ui/tabs';
import { Textarea } from '~/components/ui/textarea';
import { Toggle } from '~/components/ui/toggle';
import { TooltipProvider } from '~/components/ui/tooltip';
import { UserPicker } from '~/components/user/search/UserPicker';
import { SteamVerificationBadge } from '~/components/user/SteamVerificationBadge';
import type { UserType } from '~/components/user/types';
import { UserCard } from '~/components/user/userCard';
import { UserEventStrip } from '~/components/user/UserEventStrip';
import { UserPopover } from '~/components/user/UserPopover';
import { UserStrip } from '~/components/user/UserStrip';
import type { ProfileClaimRequest } from '~/features/claims/schemas';
import { MmrRequestCard } from '~/features/mmr-requests/MmrRequestCard';
import type { MmrChangeRequest } from '~/features/mmr-requests/schemas';
import { ScreenshotInput } from '~/features/mmr-requests/ScreenshotInput';
import HeroDraftPage from '~/pages/herodraft/HeroDraftPage';
import MediaTab from '~/pages/tournament/tabs/MediaTab';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';

const noop = () => {};
const resolved = async () => {};
const AT = '2026-01-15T18:00:00Z';

function player(pk: number, name: string, mmr: number, rank = 1): UserType {
  return {
    pk,
    username: name.toLowerCase(),
    nickname: name,
    avatar: null,
    avatarUrl: null,
    discordId: null,
    is_staff: pk % 2 === 1,
    is_superuser: pk % 2 === 0,
    mmr,
    league_mmr: mmr - 250,
    steam_account_id: 100000 + pk,
    positions: {
      carry: rank,
      mid: 2,
      offlane: 3,
      soft_support: 4,
      hard_support: 5,
    },
  };
}

const PLAYERS = [
  player(990001, 'Anchor', 6100, 1),
  player(990002, 'Beacon', 5400, 2),
  player(990003, 'Cinder', 4800, 3),
  player(990004, 'Drift', 4200, 4),
  player(990005, 'Ember', 3600, 5),
];

const TEAM: TeamType = {
  pk: 990100,
  name: 'Parity Team',
  date: null,
  members: PLAYERS,
  captain: PLAYERS[0],
  deputy_captain: null,
  dropin_members: [],
  left_members: [],
  draft_order: 1,
  tournament: null,
  current_points: 0,
  members_ids: PLAYERS.map((p) => p.pk!),
  dropin_member_ids: [],
  left_member_ids: [],
  captain_id: PLAYERS[0].pk!,
};

const GAME: GameType = {
  pk: 990200,
  tournament: null,
  round: 2,
  date_played: AT,
  radiant_team: TEAM,
  radiant_team_id: TEAM.pk,
  dire_team: TEAM,
  dire_team_id: TEAM.pk,
  winning_team: null,
  winning_team_id: null,
  gameid: 7000000001,
};

const LEAGUE = {
  pk: 990300,
  name: 'Parity League',
  description: 'A league with fixed props.',
  steam_league_id: 4242,
  tournament_count: 3,
} as LeagueType;

const ORG = {
  pk: 990400,
  name: 'Parity Org',
  description: 'An organization with fixed props.',
  logo: '',
  league_count: 2,
  tournament_count: 5,
} as OrganizationType;

const DOTA_PROFILE = {
  id: 1,
  org_user_id: 1,
  rank_status: 'active',
  rank_medal: 'Ancient 3',
  rank_date: null,
  battle_cup_tier: 5,
  mmr: 4100,
  rank_screenshot: '#rank',
  battlecup_screenshot: '#cup',
  steam_account_id: 100001,
  pos_1: true,
  pos_2: false,
  pos_3: true,
  pos_4: false,
  pos_5: false,
};

const CLAIM = {
  id: 1,
  claimer: 990001,
  claimer_username: 'anchor',
  claimer_discord_id: null,
  claimer_avatar: null,
  target_user: 990002,
  target_nickname: 'Beacon',
  target_username: 'beacon',
  target_steamid: 100002,
  target_mmr: 5400,
  organization: 990400,
  organization_name: 'Parity Org',
  status: 'pending',
  reviewed_by: null,
  created_at: AT,
} as unknown as ProfileClaimRequest;

const MMR_REQUEST: MmrChangeRequest = {
  id: 1,
  target: 'org',
  game_type: 1,
  status: 'pending',
  source: 'member',
  requested_mmr: 5600,
  approved_mmr: null,
  previous_mmr: 5400,
  previous_verified: true,
  note: 'Fixed note',
  rejection_reason: '',
  reviewed_at: null,
  reviewed_by_username: null,
  created_at: AT,
  subject: {
    pk: 990002,
    username: 'beacon',
    nickname: 'Beacon',
    avatarUrl: null,
  },
  requester_username: 'beacon',
  organization: { pk: 990400, name: 'Parity Org' },
  league: null,
  current_mmr: 5400,
  current_verified: true,
  has_screenshot: false,
  screenshot_url: null,
  screenshot_purged_at: null,
  can_review: true,
};

const HEROES = [1, 2].map((id) => ({
  id,
  name: `Hero ${id}`,
  iconUrl: null,
  portraitUrl: null,
  groupId: 'all',
}));

const SIDE = {
  label: 'Side',
  textClassName: '',
  surfaceClassName: '',
  borderClassName: '',
  ringClassName: '',
  pickBorderClassName: '',
};

const PRESENTATION: HeroDraftPresentation = {
  catalog: {
    key: 'parity',
    heroes: HEROES,
    groups: [],
    getHero: (id) => HEROES.find((h) => h.id === id),
    matchesSearch: () => true,
  },
  sides: { radiant: SIDE, dire: SIDE },
  rosterDisplayLimit: 5,
  gameType: 1,
};

const chat = (n: number, over: Partial<ChatMessage>): ChatMessage => ({
  id: `00000000-0000-4000-8000-00000000000${n}`,
  channel: 'team',
  team_id: 1,
  kind: 'text',
  hero_id: null,
  body: 'A fixed line',
  created_at: AT,
  sender: {
    pk: 990001,
    username: 'anchor',
    nickname: 'Anchor',
    avatar: null,
  } as ChatMessage['sender'],
  ...over,
});

const MESSAGES = [
  chat(1, {}),
  chat(2, { channel: 'all' }),
  chat(3, { kind: 'suggest_pick', hero_id: 1 }),
  chat(4, { kind: 'suggest_ban', hero_id: 2 }),
  chat(5, { kind: 'unsuggest_pick', hero_id: 1 }),
  chat(6, { kind: 'unsuggest_ban', hero_id: 2 }),
];

const PRESET: SupportedPreset = {
  key: 'parity',
  version: '1',
  catalog_key: 'parity',
  catalog_version: '1',
  sequence_digest: '0'.repeat(64),
  team_size: 5,
  action_count: 24,
  provenance: [
    {
      id: 'parity',
      order_key: 'parity',
      order_version: '1',
      competition: 'Fixed Cup',
      season: '1',
      stage: 'Main',
      rulebook_version: '1',
      source_url: 'https://example.com/rules',
      section: '1',
      retrieved_at: '2026-01-15',
      source_digest: null,
      limitations: ['Fixed limitation'],
      verified: true,
    },
  ],
  side_labels: ['First', 'Second'],
  eligible_count: 120,
  eligibility_mode: 'current_pool',
};

const CLOCK: DraftClockBarProps = {
  countdown: {
    kind: 'armed',
    graceRemainingMs: 20_000,
    reserveByTeamId: { 1: 60_000, 2: 30_000 },
    resumingRemainingMs: 0,
    expired: false,
  },
  timerEnabled: true,
  clockArmed: true,
  draftStatus: 'drafting',
  activeTeamPk: 1,
  teams: [
    { teamPk: 1, teamName: 'One', captain: PLAYERS[0], isConnected: true },
    { teamPk: 2, teamName: 'Two', captain: PLAYERS[1], isConnected: false },
  ],
  isMyTurn: true,
  canControl: true,
  isStaff: true,
  reserveTotalMs: 120_000,
  onPause: resolved,
  onStartClock: resolved,
};

function Row({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-6 p-4">{children}</div>
  );
}

const ACTIONS = (
  ['default', 'primary', 'edit', 'success', 'destructive'] as const
).map((variant) => ({
  key: variant,
  icon: <Trophy />,
  label: variant,
  onClick: noop,
  variant,
}));

function Buttons() {
  return (
    <Row>
      <PrimaryButton>Primary</PrimaryButton>
      <PrimaryButton depth={false}>Primary flat</PrimaryButton>
      {(['green', 'blue', 'yellow'] as const).map((c) => (
        <PrimaryButton key={c} color={c}>
          <Plus /> {c}
        </PrimaryButton>
      ))}
      <SecondaryButton>Secondary</SecondaryButton>
      <SecondaryButton depth>Secondary depth</SecondaryButton>
      {(
        [
          'green',
          'blue',
          'purple',
          'orange',
          'red',
          'sky',
          'cyan',
          'emerald',
        ] as const
      ).map((c) => (
        <SecondaryButton key={c} color={c}>
          <Plus /> {c}
        </SecondaryButton>
      ))}
      <NavButton direction="prev" />
      <NavButton direction="next" depth={false} />
      <NavButton direction="latest" />
      <SubmitButton>Submit</SubmitButton>
      <SubmitButton depth={false}>Submit flat</SubmitButton>
      {(['default', 'destructive', 'warning', 'success'] as const).flatMap(
        (v) => [
          <ConfirmButton key={v} variant={v}>
            <Plus /> Confirm {v}
          </ConfirmButton>,
          <ConfirmButton key={`${v}-flat`} variant={v} depth={false}>
            Confirm {v} flat
          </ConfirmButton>,
        ],
      )}
      {(['default', 'success', 'destructive'] as const).flatMap((v) => [
        <CancelButton key={v} variant={v}>
          Cancel {v}
        </CancelButton>,
        <CancelButton key={`${v}-flat`} variant={v} depth={false}>
          Cancel {v} flat
        </CancelButton>,
      ])}
      <EditButton>
        <Plus /> Edit
      </EditButton>
      <EditButton depth={false}>Edit flat</EditButton>
      <WarningButton>
        <Plus /> Warning
      </WarningButton>
      <WarningButton depth={false}>Warning flat</WarningButton>
      <DestructiveButton>
        <Plus /> Destructive
      </DestructiveButton>
      <DestructiveButton depth={false}>Destructive flat</DestructiveButton>
      <HighlightButton avatarUrl="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'/%3E">
        Highlight
      </HighlightButton>
      <HistoryButton eventCount={3} />
      <HistoryButton eventCount={3} hasNewEvent />
      <AdminOnlyButton buttonTxt="Admin" />
      <AddDiscordBotButton compact />
      <DotabuffButton steamAccountId={1} />
      <DotabuffIconButton steamAccountId={1} />
      <ChevronNavButton direction="left" />
      <ChevronNavButton direction="right" />
      <EditIconButton />
      <PlusIconButton />
      <RemoveIconButton label="Remove" />
      <SendIconButton />
      <TrashIconButton />
      <ViewIconButton />
      {(['in', 'out', 'fit', 'reset'] as const).map((a) => (
        <ZoomIconButton key={a} action={a} />
      ))}
      {(
        [
          'default',
          'destructive',
          'outline',
          'secondary',
          'ghost',
          'link',
        ] as const
      ).map((v) => (
        <Button key={v} variant={v}>
          Base {v}
        </Button>
      ))}
      {(['xs', 'sm', 'lg'] as const).map((s) => (
        <Button key={s} size={s}>
          Size {s}
        </Button>
      ))}
      {(['primary', 'secondary', 'admin'] as const).map((v) => (
        <BrandDropdownMenu
          key={v}
          variant={v}
          label={`Menu ${v}`}
          icon={<Plus />}
          actions={ACTIONS}
          data-testid={`parity-menu-${v}`}
        />
      ))}
    </Row>
  );
}

function Controls({ off = false }: { off?: boolean }) {
  return (
    <div className="grid gap-4 p-4 md:grid-cols-2">
      <Input placeholder="Placeholder" />
      <Input defaultValue="Value" />
      <Input defaultValue="Invalid" aria-invalid />
      <Textarea placeholder="Placeholder" />
      <Textarea defaultValue="Value" />
      <Select>
        <SelectTrigger>
          <SelectValue placeholder="Placeholder" />
        </SelectTrigger>
      </Select>
      <Select disabled={off}>
        <SelectTrigger aria-invalid>
          <SelectValue placeholder="Invalid" />
        </SelectTrigger>
      </Select>
      <BrandSelect disabled={off}>
        <BrandSelectTrigger>
          <SelectValue placeholder="Brand" />
        </BrandSelectTrigger>
      </BrandSelect>
      <Row>
        <Switch disabled={off} aria-label="off" />
        <Switch disabled={off} defaultChecked aria-label="on" />
        <Toggle disabled={off} aria-label="Bold">
          <Bold />
        </Toggle>
        <Toggle disabled={off} defaultPressed aria-label="Italic">
          <Italic />
        </Toggle>
        <Toggle disabled={off} variant="outline" aria-label="Outline">
          <Bold />
        </Toggle>
      </Row>
      <RadioGroup defaultValue="b" disabled={off}>
        <RadioGroupItem value="a" aria-label="a" />
        <RadioGroupItem value="b" aria-label="b" />
      </RadioGroup>
      <Slider defaultValue={[40]} disabled={off} />
      <Progress value={40} />
      <Tabs defaultValue="one">
        <TabsList>
          <TabsTrigger value="one">
            <Trophy /> One
          </TabsTrigger>
          <TabsTrigger value="two">Two</TabsTrigger>
          <TabsTrigger value="three" disabled={off}>
            Three
          </TabsTrigger>
        </TabsList>
      </Tabs>
      <Row>
        <Kbd>K</Kbd>
        {(['default', 'secondary', 'destructive', 'outline'] as const).map(
          (v) => (
            <Badge key={v} variant={v}>
              {v}
            </Badge>
          ),
        )}
        {(['default', 'secondary', 'destructive', 'outline'] as const).map(
          (v) => (
            <Badge key={v} variant={v} asChild>
              <a href="#badge">{v} link</a>
            </Badge>
          ),
        )}
      </Row>
      <MobileNavDropdown
        label="Navigate to"
        value="one"
        onValueChange={noop}
        options={[
          { value: 'one', label: 'One' },
          { value: 'two', label: 'Two' },
        ]}
        triggerTestId="parity-nav-primary"
      />
      <MobileNavDropdown
        variant="secondary"
        value="one"
        onValueChange={noop}
        options={[{ value: 'one', label: 'One' }]}
      />
      <Calendar
        mode="single"
        defaultMonth={new Date(2026, 0, 1)}
        today={new Date(2026, 0, 15)}
        selected={new Date(2026, 0, 20)}
        disabled={[new Date(2026, 0, 22)]}
      />
      <Calendar
        mode="single"
        captionLayout="dropdown"
        defaultMonth={new Date(2026, 0, 1)}
        startMonth={new Date(2025, 0, 1)}
        endMonth={new Date(2027, 11, 1)}
        today={new Date(2026, 0, 15)}
      />
      <UserPicker
        query=""
        onQueryChange={noop}
        results={PLAYERS}
        onSelect={noop}
        isDisabled={(u) => u.pk === 990005}
      />
    </div>
  );
}

function Surfaces() {
  return (
    <div className="grid gap-4 p-4 md:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Card title</CardTitle>
          <CardDescription>Card description</CardDescription>
        </CardHeader>
        <CardContent>
          <h1>Heading 1</h1>
          <h2>Heading 2</h2>
          <h3 className="font-semibold">Heading 3</h3>
        </CardContent>
      </Card>
      {(['default', 'outline', 'muted'] as const).map((v) => (
        <Item key={v} variant={v} asChild>
          <a href="#item">
            <ItemContent>
              <ItemTitle>Item {v}</ItemTitle>
              <ItemDescription>Description</ItemDescription>
            </ItemContent>
          </a>
        </Item>
      ))}
      <Item>
        <ItemContent>
          <ItemDescription>
            Text with a <a href="#text">link</a>
          </ItemDescription>
        </ItemContent>
      </Item>
      <Alert>
        <TriangleAlert className="size-4" />
        <AlertTitle>Default alert</AlertTitle>
        <AlertDescription>Description</AlertDescription>
      </Alert>
      <Alert variant="destructive">
        <TriangleAlert className="size-4" />
        <AlertTitle>Destructive alert</AlertTitle>
        <AlertDescription>Description</AlertDescription>
      </Alert>
      {(['success', 'error', 'initial'] as const).map((status) => (
        <div key={status} className="relative p-4">
          <NodeStatusIndicator status={status}>
            <span>{status}</span>
          </NodeStatusIndicator>
        </div>
      ))}
      <div className="relative p-4">
        <NodeStatusIndicator status="loading" variant="border">
          <span>loading</span>
        </NodeStatusIndicator>
      </div>
      <Command>
        <CommandInput placeholder="Search" />
        <CommandList>
          <CommandGroup heading="Group">
            <CommandItem>First</CommandItem>
            <CommandItem>Second</CommandItem>
          </CommandGroup>
        </CommandList>
      </Command>
    </div>
  );
}

const FLOW_NODES: Node[] = [0, 1, 2].flatMap((row) => [
  {
    id: `s${row}`,
    type: 'parity',
    position: { x: 0, y: row * 60 },
    data: {},
  },
  {
    id: `t${row}`,
    type: 'parity',
    position: { x: 200, y: row * 60 + 30 },
    data: {},
  },
]);

const FLOW_EDGES: Edge[] = [
  { isWinnerPath: true },
  { isLoserPath: true },
  {},
].map((data, row) => ({
  id: `e${row}`,
  type: 'bracket',
  source: `s${row}`,
  target: `t${row}`,
  data,
}));

const NODE_TYPES = {
  parity: () => (
    <div className="p-2">
      <BaseHandle type="target" position={Position.Left} />
      <BaseHandle type="source" position={Position.Right} />
      node
    </div>
  ),
};
const EDGE_TYPES = { bracket: BracketEdge };

function Bracket() {
  return (
    <div className="p-4">
      <Row>
        {['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'].map((letter) => (
          <div key={letter} className="relative size-8">
            <BracketBadge letter={letter} position="right" />
          </div>
        ))}
      </Row>
      <div className="h-64 w-80">
        <ReactFlow
          nodes={FLOW_NODES}
          edges={FLOW_EDGES}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          proOptions={{ hideAttribution: true }}
        />
      </div>
    </div>
  );
}

function Strips() {
  return (
    <div className="flex flex-col gap-4 p-4">
      <UserStrip user={PLAYERS[0]} />
      <UserStrip user={PLAYERS[1]} compact />
      <UserEventStrip user={PLAYERS[2]} />
      <TeamTable team={TEAM} />
      <TeamTable team={TEAM} useStrips />
      <TeamPopoverContent
        team={TEAM}
        onPlayerHover={noop}
        onPlayerLeave={noop}
        onPlayerClick={noop}
      />
      <TeamPositionCoverageRow team={TEAM} teamName="Parity Team" />
      <TeamPositionCoverageRow team={TEAM} teamName="Parity" showFullTable />
    </div>
  );
}

function Tables() {
  return (
    <div className="flex flex-col gap-4 p-4">
      <CaptainTable />
      <DraftTable />
      <InitDraftButton />
      <MediaTab tournament={useUserStore.getState().tournament} />
    </div>
  );
}

function Domain() {
  return (
    <div className="flex flex-col gap-4 p-4">
      {MESSAGES.map((m) => (
        <ChatMessageRow key={m.id} message={m} />
      ))}
      <ChatPreview
        now={0}
        lines={MESSAGES.slice(0, 4).map((message) => ({
          key: message.id,
          message,
          count: 2,
          expiresAt: 1e12,
        }))}
      />
      <ChatComposer
        inputRef={createRef()}
        value=""
        onValueChange={noop}
        onSubmit={noop}
        state={{ inputDisabled: true, sendDisabled: true, placeholder: 'Off' }}
        target="team"
      />
      {(['picked', 'banned'] as const).map((action) => (
        <HeroActionToast
          key={action}
          captain={null}
          action={action}
          heroName="Hero 1"
          heroId={1}
          hero={HEROES[0]}
        />
      ))}
      <HeroDraftPresetDetails preset={PRESET} />
      <DiscordMarkdown
        text={
          '**Bold** <@1> [link](https://example.com) `code`\n> quote\n# Heading'
        }
      />
      <DiscordComponents
        components={[
          {
            type: 1,
            components: ([1, 2, 3, 4] as const).map((style) => ({
              type: 2 as const,
              style,
              label: `Style ${style}`,
              custom_id: `s${style}`,
            })),
          },
        ]}
      />
      <DraftClockBar {...CLOCK} />
      <DraftClockBar
        {...CLOCK}
        clockArmed={false}
        countdown={{ kind: 'unarmed' }}
      />
      <ScreenshotInput value={null} onChange={noop} error="Too large" />
      <Row>
        {[60_000, 10_000, 0].flatMap((ms) =>
          [true, false].map((isCurrent) => (
            <PickOrderReserve
              key={`${ms}-${isCurrent}`}
              teamPk={1}
              isCurrent={isCurrent}
              draftStatus="drafting"
              reserveTotalMs={120_000}
              countdown={{
                kind: 'armed',
                graceRemainingMs: 0,
                reserveByTeamId: { 1: ms },
                resumingRemainingMs: 0,
                expired: false,
              }}
            />
          )),
        )}
      </Row>
    </div>
  );
}

const DISCORD_LOGS: DiscordTournamentLogEntry[] = [true, false].map(
  (success, i) => ({
    id: i + 1,
    category: 'tournament',
    notification_type: success ? 'draft_link' : 'herodraft_link',
    message: 'A fixed message',
    recipient_count: 10,
    success,
    created_at: AT,
  }),
);

function TournamentDiscord() {
  const form = useForm<CreateTournamentInput>({
    defaultValues: {
      discord_send_draft_link: true,
      discord_send_herodraft_link: false,
      discord_send_lobby_info: false,
      dota_lobby_mode: 'off',
    },
  });
  return (
    <div className="flex flex-col gap-4 p-4">
      <Form {...form}>
        <DiscordTournamentConfigSection control={form.control} />
      </Form>
      <DiscordActivityLog tournamentId={990500} />
      <DiscordActivityLog tournamentId={990501} />
    </div>
  );
}

const REPEATERS = [true, false].map(
  (is_subscribed, i): EventRepeaterListItem =>
    ({
      id: i + 1,
      name: `Parity Weekly ${i + 1}`,
      frequency: 'weekly',
      day_of_week: 2,
      time_of_day: '19:00:00',
      is_active: true,
      subscriber_count: 3,
      discord_notify_new_events: true,
      is_subscribed,
    }) as EventRepeaterListItem,
);

/** Status colours on buttons and menu items, whose own states set another colour. */
function StatusText() {
  return (
    <div className="flex flex-col gap-4 p-4">
      <LiveAutoButtons isPolling />
      <RepeatersList repeaters={REPEATERS} loading={false} />
      <Row>
        <SteamVerificationBadge
          userPk={990001}
          steamAccountId={100001}
          verified
          existsChecked
          canVerify
        />
        <MobileActionsDropdown
          actions={(['default', 'primary', 'destructive'] as const).map(
            (variant) => ({
              key: variant,
              icon: <Trophy />,
              label: variant,
              onClick: noop,
              variant,
            }),
          )}
          data-testid="parity-mobile-actions"
        />
      </Row>
    </div>
  );
}

function Reserve() {
  return (
    <DraftClockBar
      {...CLOCK}
      countdown={{
        kind: 'armed',
        graceRemainingMs: 0,
        reserveByTeamId: { 1: 60_000, 2: 30_000 },
        resumingRemainingMs: 0,
        expired: false,
      }}
    />
  );
}

/** `data-start` takes focus from script; one or more Tab presses then reach the subject. */
function Focus({ id, children }: { id: string; children: ReactNode }) {
  return (
    <div data-focus={id} className="p-4">
      <span data-start tabIndex={-1} />
      {children}
    </div>
  );
}

function FocusSubjects() {
  return (
    <div className="grid gap-2 md:grid-cols-2">
      <Focus id="button">
        <Button>Button</Button>
      </Focus>
      <Focus id="button-destructive">
        <Button variant="destructive">Destructive</Button>
      </Focus>
      <Focus id="primary-button">
        <PrimaryButton>Primary</PrimaryButton>
      </Focus>
      <Focus id="secondary-button">
        <SecondaryButton>Secondary</SecondaryButton>
      </Focus>
      <Focus id="badge">
        <Badge asChild>
          <a href="#badge">Badge link</a>
        </Badge>
      </Focus>
      <Focus id="badge-destructive">
        <Badge asChild variant="destructive">
          <a href="#badge">Badge link</a>
        </Badge>
      </Focus>
      <Focus id="input">
        <Input />
      </Focus>
      <Focus id="input-invalid">
        <Input aria-invalid />
      </Focus>
      <Focus id="textarea">
        <Textarea />
      </Focus>
      <Focus id="select">
        <Select>
          <SelectTrigger>
            <SelectValue placeholder="Select" />
          </SelectTrigger>
        </Select>
      </Focus>
      <Focus id="brand-select">
        <BrandSelect>
          <BrandSelectTrigger>
            <SelectValue placeholder="Brand select" />
          </BrandSelectTrigger>
        </BrandSelect>
      </Focus>
      <Focus id="calendar">
        <Calendar
          mode="single"
          defaultMonth={new Date(2026, 0, 1)}
          today={new Date(2026, 0, 15)}
        />
      </Focus>
      <Focus id="calendar-dropdown">
        <Calendar
          mode="single"
          captionLayout="dropdown"
          defaultMonth={new Date(2026, 0, 1)}
          startMonth={new Date(2025, 0, 1)}
          endMonth={new Date(2027, 11, 1)}
          today={new Date(2026, 0, 15)}
        />
      </Focus>
      <Focus id="radio">
        <RadioGroup defaultValue="a">
          <RadioGroupItem value="a" aria-label="a" />
        </RadioGroup>
      </Focus>
      <Focus id="switch">
        <Switch aria-label="switch" />
      </Focus>
      <Focus id="tabs">
        <Tabs defaultValue="one">
          <TabsList>
            <TabsTrigger value="one">One</TabsTrigger>
          </TabsList>
        </Tabs>
      </Focus>
      <Focus id="toggle">
        <Toggle aria-label="toggle">
          <Bold />
        </Toggle>
      </Focus>
      <Focus id="slider">
        <Slider defaultValue={[40]} />
      </Focus>
      <Focus id="item">
        <Item asChild variant="outline">
          <a href="#item">Item</a>
        </Item>
      </Focus>
      <Focus id="scroll-area">
        <ScrollArea className="h-20 w-40" viewportProps={{ tabIndex: 0 }}>
          <div className="h-60">Scroll area</div>
        </ScrollArea>
      </Focus>
      <Focus id="scroll-frame">
        <ScrollFrame label="Scroll frame">
          <div className="h-10 w-40">Scroll frame</div>
        </ScrollFrame>
      </Focus>
      <Focus id="screenshot-input">
        <ScreenshotInput value={null} onChange={noop} />
      </Focus>
      <Focus id="nav-item">
        <NavItem tier="main" icon={<Trophy />} title="Nav item" to="/about" />
      </Focus>
      <Focus id="chat-composer">
        <ChatComposer
          inputRef={createRef()}
          value=""
          onValueChange={noop}
          onSubmit={noop}
          state={{
            inputDisabled: false,
            sendDisabled: false,
            placeholder: 'Message',
          }}
          target="all"
          enterHint
        />
      </Focus>
      <Focus id="plain">
        <a href="#plain">Plain link</a>
      </Focus>
      <Focus id="plain-button">
        <button type="button">Plain button</button>
      </Focus>
    </div>
  );
}

function Cards() {
  return (
    <div className="grid gap-4 p-4 md:grid-cols-2">
      <div data-card="user">
        <UserCard user={PLAYERS[0] as never} saveFunc="save" />
      </div>
      <div data-card="claim">
        <ClaimCard claim={CLAIM} index={0} onApprove={noop} onReject={noop} />
      </div>
      <div data-card="mmr-request">
        <MmrRequestCard request={MMR_REQUEST} scope={{ org: 990400 }} />
      </div>
      <div data-card="game">
        <GameCard game={GAME} />
      </div>
      <div data-card="team">
        <TeamCard team={TEAM} />
      </div>
    </div>
  );
}

const OPTIONS = ['one', 'two', 'three'];

const SECTIONS: Record<string, () => ReactElement> = {
  buttons: () => <Buttons />,
  'buttons-disabled': () => (
    <fieldset disabled>
      <Buttons />
    </fieldset>
  ),
  hotkeys: () => (
    <Row>
      <PrimaryButton hotkey="R">Primary</PrimaryButton>
      <SecondaryButton hotkey="↵">Secondary</SecondaryButton>
      <PrimaryButton hotkey="R" disabled>
        Disabled
      </PrimaryButton>
    </Row>
  ),
  controls: () => <Controls />,
  'controls-disabled': () => (
    <fieldset disabled>
      <Controls off />
    </fieldset>
  ),
  surfaces: () => <Surfaces />,
  bracket: () => <Bracket />,
  strips: () => <Strips />,
  tables: () => <Tables />,
  domain: () => <Domain />,
  'tournament-discord': () => <TournamentDiscord />,
  'status-text': () => <StatusText />,
  'status-text-disabled': () => (
    <fieldset disabled>
      <StatusText />
    </fieldset>
  ),
  // Without a draft id in the route the page stays on its loading text.
  'hero-draft-loading': () => <HeroDraftPage />,
  'dota-profile': () => (
    <DotaProfileCard orgId={990400} userPk={990001} isStaff />
  ),
  reserve: () => <Reserve />,
  focus: () => <FocusSubjects />,
  cards: () => <Cards />,
  'select-open': () => (
    <Select defaultOpen defaultValue="one">
      <SelectTrigger>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {OPTIONS.map((o) => (
          <SelectItem key={o} value={o} disabled={o === 'three'}>
            {o}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  ),
  'brand-select-open': () => (
    <BrandSelect defaultOpen defaultValue="one">
      <BrandSelectTrigger>
        <SelectValue />
      </BrandSelectTrigger>
      <BrandSelectContent>
        {OPTIONS.map((o) => (
          <BrandSelectItem key={o} value={o} disabled={o === 'three'}>
            {o}
          </BrandSelectItem>
        ))}
      </BrandSelectContent>
    </BrandSelect>
  ),
  'confirm-default': () => <Confirm variant="default" />,
  'confirm-warning': () => <Confirm variant="warning" />,
  'confirm-destructive': () => <Confirm variant="destructive" />,
  'alert-dialog': () => (
    <AlertDialog open>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Alert dialog</AlertDialogTitle>
          <AlertDialogDescription>Description</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction>Continue</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  ),
  'delete-dialog': () => (
    <DeleteDialog
      open
      onOpenChange={noop}
      entityKind="League"
      entityName="Parity League"
      onConfirm={noop}
      inputTestId="parity-delete-input"
    />
  ),
  'form-dialog': () => (
    <FormDialog open onOpenChange={noop} title="Form dialog" onSubmit={noop}>
      <Input defaultValue="Value" />
    </FormDialog>
  ),
  'info-dialog': () => (
    <InfoDialog open onOpenChange={noop} title="Info dialog">
      <p>Fixed body</p>
    </InfoDialog>
  ),
  dialog: () => (
    <Dialog open>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Dialog</DialogTitle>
          <DialogDescription>Description</DialogDescription>
        </DialogHeader>
      </DialogContent>
    </Dialog>
  ),
  sheet: () => (
    <Sheet open>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Sheet</SheetTitle>
          <SheetDescription>Description</SheetDescription>
        </SheetHeader>
      </SheetContent>
    </Sheet>
  ),
  'team-modal': () => <TeamModal team={TEAM} open onOpenChange={noop} />,
  'league-popover': () => (
    <LeaguePopover league={LEAGUE}>
      <span data-trigger>League</span>
    </LeaguePopover>
  ),
  'organization-popover': () => (
    <OrganizationPopover organization={ORG}>
      <span data-trigger>Organization</span>
    </OrganizationPopover>
  ),
  'user-popover': () => (
    <UserPopover userId={990001} username="anchor" nickname="Anchor">
      <span data-trigger>Anchor</span>
    </UserPopover>
  ),
  'tie-roll': () => <TieRoll />,
  'suggest-menu': () => (
    <HeroSuggestMenu
      enabled
      onSuggest={noop}
      onUnsuggest={noop}
      ownSuggestions={() => ({ pick: true, ban: false })}
    >
      <div className="p-8">
        <span data-trigger data-hero-id="1" data-hero-available="true">
          Hero 1
        </span>
      </div>
    </HeroSuggestMenu>
  ),
};

function Confirm({
  variant,
}: {
  variant: 'default' | 'warning' | 'destructive';
}) {
  return (
    <ConfirmDialog
      open
      onOpenChange={noop}
      variant={variant}
      title={`Confirm ${variant}`}
      description="Fixed description"
      onConfirm={noop}
    />
  );
}

let ticks = 0;
/** 0 when the popup mounts, then a time after the winner shows and before it closes. */
const tieClock = () => (ticks++ === 0 ? 0 : 4000);

function TieRoll() {
  return (
    <TieRollPopup
      tie={{
        pick_number: 3,
        tied_teams: [
          { id: 1, name: 'Parity One', mmr: 9000 },
          { id: 2, name: 'Parity Two', mmr: 9000 },
          { id: 3, name: 'Parity Three', mmr: 9000 },
        ],
        roll_rounds: [
          [
            { team_id: 1, roll: 5 },
            { team_id: 2, roll: 5 },
            { team_id: 3, roll: 2 },
          ],
          [
            { team_id: 1, roll: 6 },
            { team_id: 2, roll: 3 },
          ],
        ],
        winner_id: 1,
        hold_ms: 5000,
        hold_until: '2026-01-15T18:00:05Z',
      }}
      teams={[
        { id: 1, captain: PLAYERS[0] },
        { id: 2, captain: PLAYERS[1] },
        { id: 3, captain: PLAYERS[2] },
      ]}
      onDone={noop}
      clockHeld
      now={tieClock}
      serverNow={() => Date.parse(AT)}
    />
  );
}

/** Renders the section named by `el.dataset.section`. */
export function mount(el: HTMLElement): void {
  const name = el.dataset.section ?? '';
  const section = SECTIONS[name];
  if (!section) throw new Error(`parityGallery: no section "${name}"`);
  if (name === 'tables') {
    useUserStore.setState({
      tournament: {
        pk: null,
        name: 'Parity Cup',
        users: PLAYERS,
        captains: [PLAYERS[0]],
        teams: [TEAM],
        draft: { users_remaining: PLAYERS.slice(1), draft_style: 'shuffle' },
      } as never,
      draft: {
        users_remaining: PLAYERS.slice(1),
        draft_style: 'shuffle',
      } as never,
      curDraftRound: { captain: PLAYERS[0] } as never,
    });
  }
  if (name.startsWith('status-text'))
    useTournamentStore.setState({ autoAdvance: true });
  // Stops the polling of the logs seeded below.
  if (name === 'tournament-discord') focusManager.setFocused(false);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(['dota-profile', 990400, 990001], DOTA_PROFILE);
  client.setQueryData(['tournament', 990500, 'discord-logs'], DISCORD_LOGS);
  client.setQueryData(['tournament', 990501, 'discord-logs'], []);
  createRoot(el).render(
    <MemoryRouter initialEntries={['/parity']}>
      <QueryClientProvider client={client}>
        <TooltipProvider delayDuration={0}>
          <SharedPopoverProvider>
            <HeroDraftPresentationProvider value={PRESENTATION}>
              {section()}
              <i data-mounted hidden />
            </HeroDraftPresentationProvider>
          </SharedPopoverProvider>
        </TooltipProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

export type ToastKind = 'plain' | 'success' | 'error' | 'warning' | 'info';

/** Shows one toast in the app's own Toaster. */
export function showToast(kind: ToastKind): void {
  const options = { description: 'Fixed description', duration: Infinity };
  const text = `Toast ${kind}`;
  if (kind === 'plain') toast(text, options);
  else toast[kind](text, options);
}
