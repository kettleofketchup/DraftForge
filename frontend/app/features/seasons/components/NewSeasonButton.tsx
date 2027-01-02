import { Plus } from 'lucide-react';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { PrimaryButton } from '~/components/ui/buttons';
import { useSeasonTemplates } from '../queries';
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
  // Loaded ahead so the default template is there when the form opens.
  useSeasonTemplates(leagueId);
  return (
    <>
      <PrimaryButton
        size="sm"
        onClick={() => setOpen(true)}
        data-testid="season-new"
      >
        <Plus aria-hidden />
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
