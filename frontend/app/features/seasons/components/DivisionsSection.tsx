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
import type { DivisionOut, SeasonDetail, SeasonTeamOut } from '../schemas';
import { SeasonStatusBadge } from './SeasonStatusBadge';

export const DIVISION_NAME_MAX = 64;

const EDITABLE: readonly SeasonDetail['status'][] = [
  'draft',
  'registration_open',
  'registration_closed',
];

/** Divisions are fixed once the schedule exists (the regular season has started). */
export function divisionsEditable(season: Pick<SeasonDetail, 'status'>) {
  return EDITABLE.includes(season.status);
}

interface Props {
  season: SeasonDetail;
  teams: SeasonTeamOut[];
}

type Editing = { kind: 'create' } | { kind: 'rename'; division: DivisionOut };

export function DivisionsSection({ season, teams }: Props) {
  const editable = divisionsEditable(season);
  const { create, update } = useDivisionMutations(season);
  const assign = useAssignDivision(season);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const assignable = teams.filter(
    (t) => t.status === 'pending' || t.status === 'approved',
  );

  const open = (next: Editing) => {
    setName(next.kind === 'rename' ? next.division.name : '');
    setError(null);
    setEditing(next);
  };

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed) return setError('Name is required');
    if (trimmed.length > DIVISION_NAME_MAX)
      return setError(`Name must be at most ${DIVISION_NAME_MAX} characters`);
    try {
      if (editing?.kind === 'rename') {
        await update.mutateAsync({
          divisionId: editing.division.pk,
          body: { name: trimmed },
        });
        toast.success('Division renamed');
      } else {
        await create.mutateAsync({ name: trimmed, order: null, mmr_cap: null });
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
        {season.divisions.map((d) => (
          <Card
            key={d.pk}
            className="flex flex-row items-center justify-between gap-2 p-3"
            data-testid={`season-division-${d.pk}`}
          >
            <span className="flex min-w-0 items-center gap-2">
              <span className="font-medium wrap-anywhere">{d.name}</span>
              {d.is_default && (
                <SeasonStatusBadge kind="role" status="default_division" />
              )}
            </span>
            <SecondaryButton
              size="sm"
              disabled={!editable}
              onClick={() => open({ kind: 'rename', division: d })}
              data-testid={`season-division-rename-${d.pk}`}
            >
              Rename
            </SecondaryButton>
          </Card>
        ))}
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
          title={editing.kind === 'rename' ? 'Rename division' : 'Add division'}
          submitLabel={editing.kind === 'rename' ? 'Save' : 'Add'}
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
            {error && (
              <p className="text-sm text-destructive" role="alert">
                {error}
              </p>
            )}
          </div>
        </FormDialog>
      )}
    </section>
  );
}
