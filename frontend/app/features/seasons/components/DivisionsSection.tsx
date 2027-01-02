import { useState } from 'react';
import { toast } from 'sonner';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { Card } from '~/components/ui/card';
import { FormDialog } from '~/components/ui/dialogs';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import {
  toastSeasonError,
  useAssignDivision,
  useDivisionMutations,
} from '../mutations';
import type {
  DivisionOut,
  DivisionUpdate,
  SeasonDetail,
  SeasonTeamOut,
} from '../schemas';
import { SeasonStatusBadge } from './SeasonStatusBadge';

export const DIVISION_NAME_MAX = 64;

const EDITABLE: readonly SeasonDetail['status'][] = [
  'draft',
  'registration_open',
  'registration_closed',
];

const CAPS_EDITABLE: readonly SeasonDetail['status'][] = [
  'draft',
  'registration_open',
];

/** Divisions are fixed once the schedule exists (the regular season has started). */
export function divisionsEditable(season: Pick<SeasonDetail, 'status'>) {
  return EDITABLE.includes(season.status);
}

type CapField = 'team_mmr_total_cap' | 'player_mmr_cap';

const CAPS: readonly {
  field: CapField;
  label: string;
  short: string;
  max: number;
}[] = [
  {
    field: 'team_mmr_total_cap',
    label: 'Team MMR total cap',
    short: 'Total cap',
    max: 500000,
  },
  {
    field: 'player_mmr_cap',
    label: 'Maximum player MMR',
    short: 'Player cap',
    max: 20000,
  },
];

type CapDrafts = Record<CapField, string>;

const capDraft = (value: number | null) =>
  value === null ? '' : String(value);

function parseCap(raw: string, max: number): number | null | undefined {
  const trimmed = raw.trim();
  if (trimmed === '') return null;
  const value = Number(trimmed);
  return Number.isInteger(value) && value >= 1 && value <= max
    ? value
    : undefined;
}

/** "Total cap 24000 · Player cap inherited (6500)", or null without overrides. */
export function divisionCapSummary(
  division: Pick<DivisionOut, CapField>,
  season: Pick<SeasonDetail, CapField>,
): string | null {
  if (CAPS.every(({ field }) => division[field] === null)) return null;
  return CAPS.map(({ field, short }) => {
    const own = division[field];
    if (own !== null) return `${short} ${own}`;
    return `${short} inherited (${season[field] ?? 'no cap'})`;
  }).join(' · ');
}

interface Props {
  season: SeasonDetail;
  teams: SeasonTeamOut[];
}

type Editing = { kind: 'create' } | { kind: 'edit'; division: DivisionOut };

export function DivisionsSection({ season, teams }: Props) {
  const editable = divisionsEditable(season);
  const capsEditable = CAPS_EDITABLE.includes(season.status);
  const { create, update } = useDivisionMutations(season);
  const assign = useAssignDivision(season);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [name, setName] = useState('');
  const [caps, setCaps] = useState<CapDrafts>({
    team_mmr_total_cap: '',
    player_mmr_cap: '',
  });
  const [error, setError] = useState<string | null>(null);
  const assignable = teams.filter(
    (t) => t.status === 'pending' || t.status === 'approved',
  );

  const open = (next: Editing) => {
    const division = next.kind === 'edit' ? next.division : null;
    setName(division?.name ?? '');
    setCaps({
      team_mmr_total_cap: capDraft(division?.team_mmr_total_cap ?? null),
      player_mmr_cap: capDraft(division?.player_mmr_cap ?? null),
    });
    setError(null);
    setEditing(next);
  };

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed) return setError('Name is required');
    if (trimmed.length > DIVISION_NAME_MAX)
      return setError(`Name must be at most ${DIVISION_NAME_MAX} characters`);
    try {
      if (editing?.kind === 'edit') {
        const { division } = editing;
        const body: Partial<DivisionUpdate> = {};
        if (trimmed !== division.name) body.name = trimmed;
        if (capsEditable) {
          for (const { field, label, max } of CAPS) {
            const value = parseCap(caps[field], max);
            if (value === undefined)
              return setError(`${label} must be between 1 and ${max}`);
            if (value !== division[field]) body[field] = value;
          }
        }
        if (Object.keys(body).length > 0)
          await update.mutateAsync({ divisionId: division.pk, body });
        toast.success('Division saved');
      } else {
        await create.mutateAsync({
          name: trimmed,
          order: null,
          team_mmr_total_cap: null,
          player_mmr_cap: null,
        });
        toast.success('Division added');
      }
      setEditing(null);
    } catch (err) {
      toastSeasonError(err, 'Could not save the division');
    }
  };

  const onAssign = async (team: SeasonTeamOut, divisionId: number) => {
    try {
      await assign.mutateAsync({ teamId: team.pk, divisionId });
      toast.success(`${team.name} moved`);
    } catch (err) {
      toastSeasonError(err, 'Could not move the team');
    }
  };

  return (
    <section className="flex flex-col gap-3" data-testid="season-divisions">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-base font-semibold">Divisions</h3>
        <PrimaryButton
          size="sm"
          disabled={!editable}
          onClick={() => open({ kind: 'create' })}
          data-testid="season-division-add"
        >
          Add division
        </PrimaryButton>
      </div>
      {!editable && (
        <p className="text-sm text-muted-foreground">
          Divisions are fixed once the schedule exists.
        </p>
      )}
      <div className="flex flex-col gap-2">
        {season.divisions.map((d) => {
          const capSummary = divisionCapSummary(d, season);
          return (
            <Card
              key={d.pk}
              className="flex flex-row items-center justify-between gap-2 p-3"
              data-testid={`season-division-${d.pk}`}
            >
              <span className="flex min-w-0 flex-col gap-1">
                <span className="flex min-w-0 items-center gap-2">
                  <span className="font-medium wrap-anywhere">{d.name}</span>
                  {d.is_default && (
                    <SeasonStatusBadge kind="role" status="default_division" />
                  )}
                </span>
                {capSummary && (
                  <span
                    className="text-sm text-muted-foreground"
                    data-testid={`season-division-caps-${d.pk}`}
                  >
                    {capSummary}
                  </span>
                )}
              </span>
              <SecondaryButton
                size="sm"
                disabled={!editable}
                onClick={() => open({ kind: 'edit', division: d })}
                data-testid={`division-edit-${d.pk}`}
              >
                Edit
              </SecondaryButton>
            </Card>
          );
        })}
      </div>
      {season.divisions.length > 1 && assignable.length > 0 && (
        <div
          className="flex flex-col gap-2"
          data-testid="season-division-assign"
        >
          <h4 className="text-sm font-semibold">Team divisions</h4>
          {assignable.map((t) => (
            <div
              key={t.pk}
              className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between"
            >
              <span className="text-sm wrap-anywhere">{t.name}</span>
              <BrandSelect
                value={
                  t.division_id !== null ? String(t.division_id) : undefined
                }
                onValueChange={(v) => void onAssign(t, Number(v))}
                disabled={!editable || assign.isPending}
              >
                <BrandSelectTrigger
                  className="w-full sm:w-48"
                  aria-label={`Division for ${t.name}`}
                  data-testid={`season-division-assign-${t.pk}`}
                >
                  <SelectValue placeholder="Division" />
                </BrandSelectTrigger>
                <BrandSelectContent>
                  {season.divisions.map((d) => (
                    <BrandSelectItem key={d.pk} value={String(d.pk)}>
                      {d.name}
                    </BrandSelectItem>
                  ))}
                </BrandSelectContent>
              </BrandSelect>
            </div>
          ))}
        </div>
      )}
      {editing && (
        <FormDialog
          open
          onOpenChange={(o) => {
            if (!o) setEditing(null);
          }}
          title={editing.kind === 'edit' ? 'Edit division' : 'Add division'}
          submitLabel={editing.kind === 'edit' ? 'Save' : 'Add'}
          isSubmitting={create.isPending || update.isPending}
          onSubmit={save}
          size="sm"
          data-testid="season-division-dialog"
          submitTestId="season-division-submit"
        >
          <div className="flex flex-col gap-2">
            <Label htmlFor="season-division-name">Name</Label>
            <Input
              id="season-division-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              aria-invalid={!!error}
              data-testid="season-division-name"
            />
            {editing.kind === 'edit' && (
              <>
                {CAPS.map(({ field, label }) => (
                  <div key={field} className="flex flex-col gap-2">
                    <Label htmlFor={`division-form-${field}`}>{label}</Label>
                    <Input
                      id={`division-form-${field}`}
                      type="number"
                      inputMode="numeric"
                      value={caps[field]}
                      placeholder={`Season: ${season[field] ?? 'no cap'}`}
                      disabled={!capsEditable}
                      onChange={(e) =>
                        setCaps((prev) => ({
                          ...prev,
                          [field]: e.target.value,
                        }))
                      }
                      data-testid={`division-form-${field}`}
                    />
                  </div>
                ))}
                <p className="text-sm text-muted-foreground">
                  {capsEditable
                    ? 'Leave a cap blank to use the season value.'
                    : 'Division caps are fixed once registration closes.'}
                </p>
              </>
            )}
            {error && (
              <p className="text-sm text-error" role="alert">
                {error}
              </p>
            )}
          </div>
        </FormDialog>
      )}
    </section>
  );
}
