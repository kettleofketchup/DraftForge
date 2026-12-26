// frontend/app/pages/herodraft/HeroDraftPage.tsx
import { useCallback, useEffect } from 'react';
import { useNavigate, useParams } from 'react-router';
import { HeroDraftModal } from '~/components/herodraft/HeroDraftModal';
import { useHeroDraft } from '~/hooks/useHeroDraft';
import { getLogger } from '~/lib/logger';

const log = getLogger('HeroDraftPage');

/**
 * Standalone page for HeroDraft that renders the full HeroDraftModal.
 *
 * This page is used when navigating directly to /herodraft/:id
 * (e.g., from a demo test or direct URL access).
 *
 * Note: Draft state is managed by the WebSocket store. This page only
 * loads the draft over HTTP to validate it exists before opening the modal,
 * and a refetch that fails later must not close a running draft. The modal's
 * WebSocket connection provides real-time state.
 */
export const HeroDraftPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const draftId = id ? parseInt(id, 10) : null;
  const {
    data: draft,
    error,
    isPending,
  } = useHeroDraft(draftId, { retry: false, refetchOnWindowFocus: false });

  useEffect(() => {
    if (!error) return;
    log.error('herodraft_fetch_failed', {
      draft_id: draftId,
      error: error.name,
    });
  }, [draftId, error]);

  const handleClose = useCallback(() => {
    navigate(-1);
  }, [navigate]);

  if (isPending) {
    return (
      <div
        className="min-h-screen bg-background flex items-center justify-center"
        data-testid="herodraft-loading"
      >
        <div className="text-foreground-strong text-lg">Loading draft...</div>
      </div>
    );
  }

  if (!draft) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center">
        <div className="text-error text-lg">
          {error ? 'Failed to load hero draft' : 'Draft not found'}
        </div>
      </div>
    );
  }

  return (
    <HeroDraftModal draftId={draftId!} open={true} onClose={handleClose} />
  );
};

export default HeroDraftPage;
