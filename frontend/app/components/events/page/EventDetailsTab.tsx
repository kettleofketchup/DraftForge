import type { ReactNode } from 'react';
import type { EventType } from '~/components/events/schemas';
import { EventState, rollCallLabel } from '~/components/events/schemas';
import { rollCallSummary } from '~/components/events/signupRules';
import { GAME_LABEL, isGameType } from '~/components/game/constants';
import { EventLobbyPassword } from '~/components/lobby/EventLobbyPassword';
import { Card, CardContent, CardHeader } from '~/components/ui/card';

/** Stat row inside a card: tiny uppercase label above bold value. */
function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 py-1.5 border-b border-border/40 last:border-b-0">
      <span className="text-[10px] uppercase tracking-wider text-muted-foreground font-medium">
        {label}
      </span>
      <span className="text-sm font-semibold text-foreground">{value}</span>
    </div>
  );
}

/** Details tab — Tournament Info + Signup Rules + optional Description cards. */
export function EventDetailsTab({
  event,
  signedIn,
  staff,
}: {
  event: EventType;
  signedIn: boolean;
  staff: ReactNode;
}) {
  return (
    <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
      <EventLobbyPassword
        eventId={event.id}
        lobbiesEnabled={
          event.game_type === 1 && event.dota_lobby_mode !== 'off'
        }
        signedIn={signedIn}
      />
      <Card>
        <CardHeader>
          <h3 className="font-semibold">Tournament Info</h3>
        </CardHeader>
        <CardContent className="space-y-0">
          {event.tournament_name && (
            <Stat label="Tournament" value={event.tournament_name} />
          )}
          <Stat
            label="Type"
            value={
              <span className="capitalize">
                {event.tournament_type.replace(/_/g, ' ')}
              </span>
            }
          />
          <Stat
            label="Draft"
            value={<span className="capitalize">{event.draft_type}</span>}
          />
          <Stat
            label="Teams"
            value={`${event.number_of_teams ?? 'No limit'} × ${event.people_per_team}`}
          />
          <Stat
            label="Game"
            value={
              isGameType(event.game_type)
                ? GAME_LABEL[event.game_type]
                : 'Unknown'
            }
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <h3 className="font-semibold">Signup Rules</h3>
        </CardHeader>
        <CardContent className="space-y-0">
          <Stat
            label="Players"
            value={`${event.min_players ?? '?'} – ${event.max_players ?? '?'}`}
          />
          <Stat
            label="Auto Approve"
            value={event.auto_approve ? 'Yes' : 'No'}
          />
          <Stat
            label="Auto Confirm"
            value={event.auto_confirm ? 'Yes' : 'No'}
          />
          <Stat
            label="Roll call"
            value={
              event.roll_call_enabled && event.state !== EventState.ROLL_CALL
                ? `${rollCallSummary(event)} (${rollCallLabel(true, event.roll_call_mode)})`
                : rollCallSummary(event)
            }
          />
        </CardContent>
      </Card>

      {staff}

      {event.description && (
        <Card className="md:col-span-2 lg:col-span-1">
          <CardHeader>
            <h3 className="font-semibold">Description</h3>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-muted-foreground whitespace-pre-wrap">
              {event.description}
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
