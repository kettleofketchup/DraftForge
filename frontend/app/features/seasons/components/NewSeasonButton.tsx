import { Plus } from 'lucide-react';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { PrimaryButton } from '~/components/ui/buttons';
import { SeasonFormDialog } from './SeasonFormDialog';
import { seasonHref } from './SeasonListRow';

interface Props {
  leagueId: number;
  leagueTimezone: string;
}

/** Opens the create form; a new draft season opens on its Manage tab. */
export function NewSeasonButton({ leagueId, leagueTimezone }: Props) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  return (
    <>
      <PrimaryButton
        size="sm"
        onClick={() => setOpen(true)}
        data-testid="season-new"
      >
        <Plus className="mr-1 h-4 w-4" />
        New season
      </PrimaryButton>
      {open && (
        <SeasonFormDialog
          open={open}
          onOpenChange={setOpen}
          mode={{ kind: 'create', leagueId, leagueTimezone }}
          onSaved={(season) =>
            navigate(`${seasonHref(leagueId, season.pk)}/manage`)
          }
        />
      )}
    </>
  );
}
