import {
  useFormState,
  useWatch,
  type Control,
  type FieldValues,
} from 'react-hook-form';
import { HeroDraftPresetField } from '~/components/herodraft/configuration/HeroDraftPresetField';
import type { ConfigurationStatus } from '~/components/herodraft/configuration/schemas.generated';
import {
  DRAFT_TYPE_DESCRIPTION,
  DraftSettingsSection,
} from '~/components/teamdraft/DraftSettingsSection';
import { DraftTypeField } from '~/components/teamdraft/DraftTypeField';
import type { DraftSettingsFormInput } from '~/components/teamdraft/schemas';
import { BracketTypeField } from '../fields/BracketTypeField';
import { GameAndTeamsRow } from '../fields/GameAndTeamsRow';
import type { GameTypeFields } from '../fields/GameTypeField';
import { LeagueField } from '../fields/LeagueField';
import type { TeamSizeFieldValues } from '../fields/TeamSizeFields';
import { TournamentNameField } from '../fields/TournamentNameField';
import type { HeroDraftPresetDefault } from '../heroDraftPresetDefaults';
import type { EventFieldTestIds } from '../testIds';

type TournamentFields = GameTypeFields &
  TeamSizeFieldValues & {
    tournament_name: string;
    tournament_league?: number | null;
    tournament_type: string;
    draft_type: string;
  };

interface Props<T extends FieldValues & TournamentFields> {
  control: Control<T>;
  testIds: EventFieldTestIds;
  /** Omit for forms without a league. */
  league?: { organizationId: number | undefined };
  tournamentName?: {
    label?: string;
    placeholder?: string;
    description?: string;
  };
  /** Overrides the draft type select's testid. */
  draftTypeTestId?: string;
  /** Only false for forms whose schema lacks the draft timer fields. */
  draftSettings?: boolean;
  resetLobbyLeague?: boolean;
  heroDraft?: HeroDraftPresetProps;
}

export interface HeroDraftPresetProps {
  /** Stored owner status; hidden once the user changes the field. */
  status?: ConfigurationStatus | null;
  presetDefault?: HeroDraftPresetDefault;
  onUserPick?: () => void;
  onPresetReset?: (picked: boolean) => void;
}

const NO_PRESET_DEFAULT: HeroDraftPresetDefault = () => null;

/** The Tournament tab: name, league, game, team sizes, bracket and draft. */
export function EventTournamentFields<
  T extends FieldValues & TournamentFields,
>({
  control,
  testIds,
  league,
  tournamentName,
  draftTypeTestId,
  draftSettings = true,
  resetLobbyLeague = true,
  heroDraft,
}: Props<T>) {
  const name = (
    <TournamentNameField
      control={control}
      testId={testIds.tournamentName}
      {...tournamentName}
    />
  );
  return (
    <>
      {league ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {name}
          <LeagueField
            control={control}
            organizationId={league.organizationId}
            testIds={testIds.league}
          />
        </div>
      ) : (
        name
      )}
      <GameAndTeamsRow
        control={control}
        testIds={testIds}
        resetLobbyLeague={resetLobbyLeague}
        heroDraftPresetDefault={
          draftSettings
            ? (heroDraft?.presetDefault ?? NO_PRESET_DEFAULT)
            : undefined
        }
        onHeroDraftPresetReset={heroDraft?.onPresetReset}
      />
      <BracketTypeField control={control} triggerTestId={testIds.bracket} />
      {draftSettings ? (
        <DraftSettingsSection
          control={
            control as unknown as Control<
              DraftSettingsFormInput & { draft_type: string }
            >
          }
          draftTypeTestId={draftTypeTestId}
        />
      ) : (
        <DraftTypeField
          control={control}
          label="Draft type"
          description={DRAFT_TYPE_DESCRIPTION}
          testId={draftTypeTestId}
        />
      )}
      {draftSettings && (
        <OwnerHeroDraftPresetField
          control={control as unknown as Control<FieldValues>}
          {...heroDraft}
        />
      )}
    </>
  );
}

/** The preset picker for event-shaped forms, fed by the form's own game and team size. */
export function OwnerHeroDraftPresetField({
  control,
  status,
  onUserPick,
}: HeroDraftPresetProps & { control: Control<FieldValues> }) {
  const [gameType, peoplePerTeam, autoCreate] = useWatch({
    control,
    name: ['game_type', 'people_per_team', 'auto_create_hero_drafts'],
  }) as [number | undefined, number | undefined, boolean | undefined];
  const { dirtyFields } = useFormState({ control, name: 'hero_draft_config' });
  return (
    <HeroDraftPresetField
      name="hero_draft_config"
      gameType={gameType ?? 1}
      status={dirtyFields.hero_draft_config ? null : status}
      peoplePerTeam={peoplePerTeam}
      autoCreate={autoCreate}
      onUserPick={onUserPick}
    />
  );
}
