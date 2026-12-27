import type { FormEvent } from 'react';
import React, { useEffect, useState } from 'react';
import type { GameType } from '~/index';
import { getLogger } from '~/lib/logger';
const log = getLogger('GameCard');

import { motion } from 'framer-motion';
import { BarChart3 } from 'lucide-react';
import { useNavigate } from 'react-router';
import { DotaMatchStatsModal } from '~/components/bracket/modals';
import { refreshTournamentHook } from '~/components/teamdraft/hooks/refreshTournamentHook';
import { Input } from '~/components/ui/input';
import { DisplayName } from '~/components/user/avatar';
import { useUserStore } from '~/store/userStore';
import { Button } from '../../ui/button';
import { EditButton, SubmitButton } from '../../ui/buttons';
import { updateGameHook } from '../hooks/updateGameHook';
import { GameRemoveButton } from './deleteButton';
interface Props {
  game: GameType;
  edit?: boolean;
  saveFunc?: string;
  onEditModeChange?: (isEditing: boolean) => void;
}

export const GameCard: React.FC<Props> = ({
  game,
  edit,
  saveFunc,
  onEditModeChange,
}) => {
  const navigate = useNavigate();
  const [editMode, setEditMode] = useState(edit || false);
  const [form, setForm] = useState<GameType>(game ?? ({} as GameType));
  const [isSaving, setIsSaving] = useState(false);
  const setTournament = useUserStore((state) => state.setTournament);
  const [error, setError] = useState(false);
  const [showStatsModal, setShowStatsModal] = useState(false);
  const [errorMessage, setErrorMessage] = useState<
    Partial<Record<keyof GameType, string>>
  >({});
  const tournament = useUserStore((state) => state.tournament);

  const currentUser = useUserStore((state) => state.currentUser);
  const [saveCallback, setSaveCallBack] = useState(saveFunc || 'save');

  const handleChange = (field: keyof GameType, value: any) => {
    setForm((prev: any) => ({ ...prev, [field]: value }));
  };

  const handleSave = async (e: FormEvent) => {
    e.stopPropagation();
    setErrorMessage({}); // clear old errors
    const payload: Partial<GameType> = {
      pk: game.pk,
      ...form,
    };
    setIsSaving(true);
    await updateGameHook({ game });
    await refreshTournamentHook({ tournament, setTournament });
    setIsSaving(false);
  };

  useEffect(() => {}, [game, isSaving]);
  useEffect(() => {}, [tournament]);

  useEffect(() => {
    log.debug('reset form', game);
    setForm(game);
  }, [game]);

  useEffect(() => {
    if (onEditModeChange) {
      onEditModeChange(editMode);
    }
  }, [editMode, onEditModeChange]);
  log.debug('Gamecard after use effects');
  const GameHeader = () => {
    if (editMode) return null;
    return (
      <div className="flex flex-col">
        <h2 className="w-full text-xl font-semibold leading-snug">Game</h2>
      </div>
    );
  };
  const editModeView = () => {
    return (
      <>
        <div>
          <label className="font-semibold">Round:</label>
          <Input
            type="text"
            value={form.round ?? ''}
            onChange={(e) => handleChange('round', e.target.value)}
            aria-invalid={!!errorMessage.name}
            className="mt-1"
          />
          {errorMessage.name && (
            <p className="text-error text-sm mt-1">{errorMessage.round}</p>
          )}
        </div>
        <div>
          <label className="font-semibold" htmlFor="state-select">
            gameid:
          </label>
        </div>

        <SubmitButton
          onClick={handleSave}
          className="mt-3"
          size="sm"
          loading={isSaving}
          loadingText="Saving..."
        >
          {saveCallback === 'create' ? 'Create Tournament' : 'Save Changes'}
        </SubmitButton>
      </>
    );
  };
  const viewMode = () => {
    return (
      <>
        {game.round !== undefined && (
          <div>
            <span className="font-semibold">Played:</span> {game.round}
          </div>
        )}
        {game.gameid && (
          <div>
            <span className="font-semibold">gameid: </span>
            {game.gameid}
          </div>
        )}
        {game.lineup?.available && game.lineup.radiant ? (
          <div data-team-view="pinned">
            <span className="font-semibold">Radiant:</span>{' '}
            {game.lineup.radiant.name} (recorded lineup v{game.lineup.version})
          </div>
        ) : (
          game.radiant_team && (
            <div>
              <span className="font-semibold">Radiant:</span>{' '}
              {game.radiant_team.captain
                ? `${DisplayName(game.radiant_team.captain)}'s Team`
                : game.radiant_team.name}
            </div>
          )
        )}
        {game.lineup?.available && game.lineup.dire ? (
          <div data-team-view="pinned">
            <span className="font-semibold">Dire:</span> {game.lineup.dire.name}{' '}
            (recorded lineup v{game.lineup.version})
          </div>
        ) : (
          game.dire_team && (
            <div>
              <span className="font-semibold">Dire:</span>{' '}
              {game.dire_team.captain
                ? `${DisplayName(game.dire_team.captain)}'s Team`
                : game.dire_team.name}
            </div>
          )
        )}
      </>
    );
  };

  const editBtn = () => {
    if (!currentUser || !currentUser.is_staff) return null;
    if (saveCallback === 'create') {
      return null;
    }

    return (
      <EditButton
        className="w-20 ml-0"
        onClick={() => setEditMode(!editMode)}
        editMode={editMode}
      />
    );
  };

  const headerButtons = () => {
    return (
      <div className="flex self-start flex flex-col w-full align-top items-end justify-end gap-2 lg:flex-row lg:justify-end">
        {editBtn()}
        {game.gameid && (
          <Button
            variant={'secondary'}
            className="w-24"
            onClick={() => setShowStatsModal(true)}
            data-testid="view-stats-btn"
          >
            <BarChart3 className="w-4 h-4 mr-1" />
            Stats
          </Button>
        )}
      </div>
    );
  };
  log.debug('game Card');
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.2 }}
      className={
        'flex items-center justify-center p-4 gap-6 content-center w-full h-full'
      }
      whileHover={{ scale: 1.02 }}
    >
      <div
        className="w-full h-full bg-base-300 shadow-elevated card-edge rounded-section p-8
            max-w-sm hover:bg-base-200 shadow-hover focus:outline-2
            focus:outline-offset-2 focus:outline-primary
            active:bg-base-200
            transition-all duration-300 ease-in-out"
      >
        <div className="flex flex-row items-center gap-2">
          {GameHeader()}
          {headerButtons()}
        </div>

        <div className="mt-4 space-y-2 text-sm">
          {editMode ? editModeView() : viewMode()}
        </div>
        <div className="flex flex-row mt-5 justify-end h-full items-end">
          <GameRemoveButton game={game} />
        </div>
      </div>

      {/* Match Stats Modal */}
      <DotaMatchStatsModal
        open={showStatsModal}
        onClose={() => setShowStatsModal(false)}
        matchId={game.gameid}
      />
    </motion.div>
  );
};
