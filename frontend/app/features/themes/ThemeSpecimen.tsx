import { ReactFlow } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { CircleCheck, Swords, TriangleAlert, Trophy } from 'lucide-react';
import {
  useId,
  useState,
  type CSSProperties,
  type JSX,
  type ReactNode,
} from 'react';
import { toast } from 'sonner';

import { BracketEdge } from '~/components/bracket/edges/BracketEdge';
import { MatchNode } from '~/components/bracket/nodes/MatchNode';
import { DraftPanel } from '~/components/herodraft/DraftPanel';
import { HeroDraftPresentationProvider } from '~/components/herodraft/presentation';
import { DraftClockBar } from '~/components/teamdraft/timer/DraftClockBar';
import { TOURNAMENT_CARD_SURFACE } from '~/components/tournament/card/cardStyles';
import { Alert, AlertDescription, AlertTitle } from '~/components/ui/alert';
import { Badge } from '~/components/ui/badge';
import { BrandDropdownMenu } from '~/components/ui/brand-dropdown-menu';
import {
  DestructiveButton,
  EditButton,
  NavButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '~/components/ui/card';
import { DataTable, type AppColumnDef } from '~/components/ui/data-table';
import { FormDialog } from '~/components/ui/dialogs';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { PortalContainerContext } from '~/components/ui/portal-container';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { Switch } from '~/components/ui/switch';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs';
import { DisplayName } from '~/components/user/avatar';
import { RolePositions } from '~/components/user/positions';
import type { UserType } from '~/components/user/types';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useDialogOpener } from '~/hooks/useDialogOpener';
import { cn } from '~/lib/utils';
import { DEFAULT_THEME_ID, type ThemeId } from '~/theme/registry';
import type { ThemeVars } from '~/theme/types';
import { SITE_DEFAULT, useViewerTheme } from '~/theme/useViewerTheme';
import {
  BRACKET_EDGES,
  BRACKET_NODES,
  CLOCK,
  HERO_DRAFT,
  PLAYERS,
  PRESENTATION,
} from './specimenData';

export interface ThemeSpecimenProps {
  theme: ThemeId;
  vars?: ThemeVars;
  /** A picture of the theme: nothing in it takes focus. */
  compact?: boolean;
}

const noop = () => {};

/** Real components with sample data, drawn in `theme` whatever theme the page has. */
export function ThemeSpecimen({
  theme,
  vars,
  compact = false,
}: ThemeSpecimenProps): JSX.Element {
  const [portal, setPortal] = useState<HTMLElement | null>(null);
  return (
    <PortalContainerContext value={portal}>
      <div
        data-theme={theme}
        data-testid={`theme-specimen-${theme}`}
        className={cn(
          'dark bg-background text-foreground',
          !compact && 'rounded-section border p-4 sm:p-6',
        )}
        style={vars as CSSProperties | undefined}
      >
        {compact ? <CompactSample /> : <FullSample theme={theme} />}
        <div ref={setPortal} />
      </div>
    </PortalContainerContext>
  );
}

function CompactSample() {
  return (
    <div inert className="flex flex-col gap-3">
      <div className={cn(TOURNAMENT_CARD_SURFACE, 'h-auto gap-2')}>
        <div className="flex items-start justify-between gap-2">
          <h4 className="text-base leading-tight font-semibold">Spring Cup</h4>
          <Badge className="bg-live text-on-media">LIVE</Badge>
        </div>
        <p className="text-sm text-muted-foreground">
          16 teams, <span className="text-primary">round 2</span>
        </p>
        <div className="flex gap-2">
          <Badge className="bg-pick-surface text-pick">Pick</Badge>
          <Badge className="bg-ban-surface text-ban-ink">Ban</Badge>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <PrimaryButton size="sm">Join</PrimaryButton>
        <SecondaryButton size="sm">Details</SecondaryButton>
      </div>
    </div>
  );
}

function FullSample({ theme }: { theme: ThemeId }) {
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="flex min-w-0 flex-col gap-6">
        <Buttons />
        <Overlays theme={theme} />
      </div>
      <Status />
      <SampleTabs />
      <Cards />
      <Section title="Players">
        <DataTable
          columns={PLAYER_COLUMNS}
          data={PLAYERS}
          getRowId={(user) => user.pk!}
        />
      </Section>
      <Fields />
      <div className="min-w-0 lg:col-span-2">
        <Section title="Team draft">
          <DraftClockBar {...CLOCK} />
        </Section>
      </div>
      <Section title="Hero draft">
        <HeroDraftPresentationProvider value={PRESENTATION}>
          <div className="h-80 overflow-hidden rounded-lg border">
            <DraftPanel draft={HERO_DRAFT} currentRound={null} />
          </div>
        </HeroDraftPresentationProvider>
      </Section>
      <Section title="Bracket">
        <Bracket />
      </Section>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3">
      <h3 className="text-lg font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Buttons() {
  return (
    <Section title="Buttons">
      <div className="flex flex-wrap items-center gap-3">
        <PrimaryButton hotkey="J">Join</PrimaryButton>
        <SecondaryButton>Details</SecondaryButton>
        <EditButton>Edit</EditButton>
        <DestructiveButton>Remove</DestructiveButton>
        <PrimaryButton disabled>Closed</PrimaryButton>
        <NavButton direction="next" disabled />
        <BrandDropdownMenu
          label="More"
          actions={[
            {
              key: 'teams',
              icon: <Swords />,
              label: 'Shuffle teams',
              onClick: noop,
            },
            {
              key: 'finish',
              icon: <Trophy />,
              label: 'Finish cup',
              onClick: noop,
              variant: 'success',
            },
          ]}
        />
      </div>
    </Section>
  );
}

function Status() {
  return (
    <Section title="Badges and messages">
      <div className="flex flex-wrap gap-2">
        <Badge>Default</Badge>
        <Badge variant="secondary">Secondary</Badge>
        <Badge variant="outline">Outline</Badge>
        <Badge variant="destructive">Failed</Badge>
        <Badge className="border-success/20 bg-success/10 text-success">
          Won
        </Badge>
        <Badge className="border-warning/20 bg-warning/10 text-warning">
          Paused
        </Badge>
        <Badge className="border-info/20 bg-info/10 text-info">New</Badge>
        <Badge className="bg-live text-on-media">LIVE</Badge>
      </div>
      <Alert role="note">
        <CircleCheck className="size-4" />
        <AlertTitle>Check-in is open</AlertTitle>
        <AlertDescription>
          It closes when the first draft starts.
        </AlertDescription>
      </Alert>
      <Alert role="note" variant="destructive">
        <TriangleAlert className="size-4" />
        <AlertTitle>Result not saved</AlertTitle>
        <AlertDescription>The match has no winner yet.</AlertDescription>
      </Alert>
    </Section>
  );
}

function SampleTabs() {
  return (
    <Section title="Tabs">
      <Tabs defaultValue="teams">
        <TabsList
          aria-label="Sample tabs"
          className="h-auto flex-wrap justify-start"
        >
          <TabsTrigger value="teams">Teams</TabsTrigger>
          <TabsTrigger value="games">Games</TabsTrigger>
          <TabsTrigger value="rules" disabled>
            Rules
          </TabsTrigger>
        </TabsList>
        <TabsContent value="teams" className="text-sm text-muted-foreground">
          Teams are drawn when the draft ends.
        </TabsContent>
        <TabsContent value="games" className="text-sm text-muted-foreground">
          Games appear after the first round starts.
        </TabsContent>
      </Tabs>
    </Section>
  );
}

function Cards() {
  return (
    <Section title="Cards">
      <div className="grid gap-4 sm:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Spring Cup</CardTitle>
            <CardDescription>Double elimination</CardDescription>
          </CardHeader>
          <CardContent className="text-sm">
            Run by{' '}
            <span className="text-primary [text-decoration-line:var(--link-cue)]">
              Paper Lanterns
            </span>
          </CardContent>
        </Card>
        <div className={cn(TOURNAMENT_CARD_SURFACE, 'gap-2')}>
          <h4 className="text-base font-semibold">Raised card</h4>
          <p className="text-sm text-text-secondary">It lifts on hover.</p>
          <p className="text-sm text-muted-foreground">8 of 16 teams</p>
        </div>
      </div>
    </Section>
  );
}

const PLAYER_COLUMNS: AppColumnDef<UserType>[] = [
  {
    id: 'player',
    header: 'Player',
    enableSorting: false,
    cell: ({ row: { original: user } }) => (
      <div className="flex items-center gap-2">
        <UserAvatar user={user} size="md" />
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="font-medium wrap-anywhere">{DisplayName(user)}</div>
          <RolePositions user={user} compact disableTooltips />
        </div>
      </div>
    ),
  },
  {
    id: 'mmr',
    header: 'MMR',
    enableSorting: false,
    // A fixed locale: the server and the browser must print the same text.
    cell: ({ row }) => row.original.mmr?.toLocaleString('en-US'),
    meta: {
      headClassName: 'w-20 text-right',
      cellClassName: 'w-20 text-right tabular-nums',
    },
  },
];

function SideSelect() {
  const id = useId();
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>Side</Label>
      <Select defaultValue="radiant">
        <SelectTrigger id={id} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="radiant">Radiant</SelectItem>
          <SelectItem value="dire">Dire</SelectItem>
        </SelectContent>
      </Select>
    </div>
  );
}

function Fields() {
  const id = useId();
  return (
    <Section title="Form fields">
      <div className="flex flex-col gap-2">
        <Label htmlFor={`${id}-team`}>Team name</Label>
        <Input id={`${id}-team`} placeholder="Choose a name" />
      </div>
      <SideSelect />
      <div className="flex flex-col gap-2">
        <Label htmlFor={`${id}-code`}>Invite code</Label>
        <Input id={`${id}-code`} defaultValue="LANTERN" disabled />
      </div>
      <Label htmlFor={`${id}-notify`}>
        <Switch id={`${id}-notify`} defaultChecked />
        Notify the captain
      </Label>
    </Section>
  );
}

function Overlays({ theme }: { theme: ThemeId }) {
  const id = useId();
  const choice = useViewerTheme();
  const applied = choice === SITE_DEFAULT ? DEFAULT_THEME_ID : choice;
  const [open, setOpen] = useState(false);
  const opener = useDialogOpener(open);
  const close = () => setOpen(false);
  return (
    <Section title="Dialog and toast">
      <div className="flex flex-wrap gap-3">
        <SecondaryButton {...opener()} onClick={() => setOpen(true)}>
          Open dialog
        </SecondaryButton>
        {/* Toasts always have the applied theme. */}
        {applied === theme && (
          <SecondaryButton
            onClick={() =>
              toast.success('Result saved', {
                description: 'Paper Lanterns move on.',
              })
            }
          >
            Show toast
          </SecondaryButton>
        )}
      </div>
      <FormDialog
        open={open}
        onOpenChange={setOpen}
        title="Report result"
        description="Both captains see this result."
        submitLabel="Report"
        onSubmit={close}
      >
        <div className="flex flex-col gap-2">
          <Label htmlFor={`${id}-match`}>Match</Label>
          <Input id={`${id}-match`} defaultValue="Round 2, game 1" />
        </div>
        <SideSelect />
      </FormDialog>
    </Section>
  );
}

const NODE_TYPES = { match: MatchNode };
const EDGE_TYPES = { bracket: BracketEdge };

function Bracket() {
  return (
    <div className="h-80 overflow-hidden rounded-lg border">
      <ReactFlow
        nodes={BRACKET_NODES}
        edges={BRACKET_EDGES}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        fitView
        minZoom={0.3}
        maxZoom={1}
        nodesDraggable={false}
        nodesConnectable={false}
        nodesFocusable={false}
        edgesFocusable={false}
        elementsSelectable={false}
        panOnDrag={false}
        zoomOnScroll={false}
        zoomOnPinch={false}
        zoomOnDoubleClick={false}
        preventScrolling={false}
        proOptions={{ hideAttribution: true }}
      />
    </div>
  );
}
