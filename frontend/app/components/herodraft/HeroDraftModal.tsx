import { ArrowLeft } from 'lucide-react';
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useNavigate } from 'react-router';
import { toast } from 'sonner';
import { Button } from '~/components/ui/button';
import { PrimaryButton } from '~/components/ui/buttons';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '~/components/ui/dialog';
import { VisuallyHidden } from '~/components/ui/visually-hidden';
import { cn } from '~/lib/utils';
import { useActivityViewStore } from '~/store/activityViewStore';
import { heroDraftSelectors, useHeroDraftStore } from '~/store/heroDraftStore';
import { useUserStore } from '~/store/userStore';
import { HeroDraftContent } from './HeroDraftContent';
import { presentationForConfiguration } from './presentation';
import { UnsupportedDraft } from './UnsupportedDraft';
export function KickedOverlay({
  embedded,
  onClose,
}: {
  embedded: boolean;
  onClose: () => void;
}) {
  if (embedded) {
    return (
      <div
        className="absolute inset-0 z-50 flex items-center justify-center bg-black/80"
        data-testid="herodraft-kicked-overlay"
      >
        <div className="flex max-w-md flex-col items-center gap-4 px-6 text-center">
          <h2
            className="text-2xl font-bold text-warning"
            data-testid="herodraft-kicked-title"
          >
            This draft was opened in another window
          </h2>
          <PrimaryButton
            onClick={() =>
              useActivityViewStore.getState().remount('kicked_recover')
            }
            data-testid="herodraft-kicked-recover-btn"
          >
            Take control back
          </PrimaryButton>
        </div>
      </div>
    );
  }
  return (
    <div
      className="absolute inset-0 bg-black/80 flex items-center justify-center z-50"
      data-testid="herodraft-kicked-overlay"
    >
      <div className="text-center space-y-4 max-w-md px-6">
        <h2
          className="text-2xl font-bold text-warning"
          data-testid="herodraft-kicked-title"
        >
          Session Replaced
        </h2>
        <p
          className="text-text-secondary"
          data-testid="herodraft-kicked-message"
        >
          Another browser tab has taken over this draft session. Refresh this
          page to take control back.
        </p>
        <div className="flex flex-col gap-2 items-center pt-2">
          <Button
            variant="default"
            onClick={() => window.location.reload()}
            className="bg-warning hover:bg-warning/90 text-warning-foreground"
            data-testid="herodraft-kicked-refresh-btn"
          >
            Refresh Page
          </Button>
          <PrimaryButton
            size="sm"
            onClick={onClose}
            data-testid="herodraft-kicked-close-btn"
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            Back to Bracket
          </PrimaryButton>
        </div>
      </div>
    </div>
  );
}

interface HeroDraftModalProps {
  draftId: number;
  open: boolean;
  onClose: () => void;
  /** Inside a Discord Activity there is no website to return to. */
  embedded?: boolean;
  activityHeader?: ReactNode;
}

export function HeroDraftModal({
  draftId,
  open,
  onClose,
  embedded = false,
  activityHeader,
}: HeroDraftModalProps) {
  const navigate = useNavigate();
  const { currentUser, currentUserStatus } = useUserStore();
  const showActivityHeader = embedded && activityHeader != null;
  const draft = useHeroDraftStore((state) => state.draft);
  const compatibility = useHeroDraftStore((state) => state.compatibility);
  const acceptanceGeneration = useHeroDraftStore(
    (state) => state.acceptanceGeneration,
  );
  const recoveryRequested = useHeroDraftStore(
    (state) => state.recoveryRequested,
  );
  const wsConnect = useHeroDraftStore((state) => state.connect);
  const wsReset = useHeroDraftStore((state) => state.reset);
  const reconnect = useHeroDraftStore((state) => state.reconnect);
  const startHeartbeat = useHeroDraftStore((state) => state.startHeartbeat);
  const isConnected = useHeroDraftStore(heroDraftSelectors.isConnected);
  const connectionError = useHeroDraftStore((state) => state.error);
  const wasKicked = useHeroDraftStore((state) => state.wasKicked);
  useHeroDraftStore((state) => state.connectionGeneration);
  const token = useHeroDraftStore.getState().captureDispatchToken();
  const presentation = useMemo(
    () =>
      compatibility.status === 'supported'
        ? presentationForConfiguration(compatibility.config)
        : null,
    [compatibility],
  );
  // Checked synchronously so a switched draft never mounts before its connect effect runs.
  const supported =
    open && draft?.id === draftId && presentation !== null && token !== null;
  const [returnTarget, setReturnTarget] = useState<{
    draftId: number;
    path: string | null;
  } | null>(null);
  const acceptedReturnPath =
    draft?.id === draftId && draft.tournament_id && draft.game
      ? `/tournament/${draft.tournament_id}/bracket/match/${draft.game}`
      : null;
  if (
    draft?.id === draftId &&
    (returnTarget?.draftId !== draftId ||
      returnTarget.path !== acceptedReturnPath)
  ) {
    setReturnTarget({ draftId, path: acceptedReturnPath });
  }
  const returnPath =
    returnTarget?.draftId === draftId ? returnTarget.path : null;

  const handleClose = useCallback(() => {
    // Leaving /activity drops the Activity credential and strands the iframe
    // on website routes that need cookie login.
    if (embedded) return;
    if (returnPath) {
      navigate(returnPath);
    } else {
      onClose();
    }
  }, [embedded, returnPath, navigate, onClose]);

  useEffect(() => {
    if (!open || !draftId) return;

    wsConnect(draftId);

    return () => {
      wsReset();
    };
  }, [open, draftId, wsConnect, wsReset]);

  // The socket identity is fixed at the handshake; a login or logout without a
  // reload must reconnect so the server resolves the new chat viewer. The
  // store's first resolve is not a login: the cookie already authenticated the
  // socket, and a needless reconnect would pause the draft for a captain.
  const currentUserKey = currentUser?.pk || null;
  const userBaselineRef = useRef<{ key: number | null } | null>(
    currentUserStatus === 'resolved' || currentUserKey !== null
      ? { key: currentUserKey }
      : null,
  );
  useEffect(() => {
    const baseline = userBaselineRef.current;
    if (baseline === null) {
      if (currentUserStatus === 'resolved') {
        userBaselineRef.current = { key: currentUserKey };
      }
      return;
    }
    if (baseline.key === currentUserKey) return;
    baseline.key = currentUserKey;
    if (!open || !draftId) return;
    wsReset();
    wsConnect(draftId);
  }, [currentUserKey, currentUserStatus, open, draftId, wsConnect, wsReset]);

  // Note: isCaptain check requires draft to be loaded, so we check both
  const isCaptainForHeartbeat = draft?.draft_teams.some(
    (t) => t.captain?.pk === currentUser?.pk,
  );
  useEffect(() => {
    if (supported && isConnected && isCaptainForHeartbeat) {
      startHeartbeat();
    }
  }, [supported, isConnected, isCaptainForHeartbeat, startHeartbeat]);

  useEffect(() => {
    if (wasKicked) {
      toast.error('Connection replaced - you opened this draft in another tab');
    }
  }, [wasKicked]);

  return (
    <>
      <Dialog open={open} onOpenChange={(o) => !o && handleClose()}>
        <DialogContent
          className={cn(
            '!fixed !inset-0 !translate-x-0 !translate-y-0 !top-0 !left-0 !max-w-none !w-full !h-full !p-0 !gap-0 !rounded-none !border-0 bg-background overflow-hidden',
            showActivityHeader && 'flex flex-col',
          )}
          showCloseButton={false}
          data-testid="herodraft-modal"
          // Prevent closing from backdrop clicks or escape key - only close via the Close button
          // This prevents issues with AlertDialog interactions triggering Dialog close
          onInteractOutside={(e) => e.preventDefault()}
          onEscapeKeyDown={(e) => e.preventDefault()}
        >
          <VisuallyHidden>
            <DialogTitle>Hero Draft</DialogTitle>
            <DialogDescription>
              Captain's Mode hero draft interface
            </DialogDescription>
          </VisuallyHidden>
          {showActivityHeader && activityHeader}
          <div
            className={cn(
              'relative w-full min-h-0 overflow-hidden',
              showActivityHeader ? 'flex-1 min-h-0' : 'h-full',
            )}
            data-testid="herodraft-shell-region"
          >
            {supported ? (
              <HeroDraftContent
                key={`${draftId}:${acceptanceGeneration}:${token.configuration_revision}`}
                draftId={draftId}
                token={token}
                embedded={embedded}
                onClose={handleClose}
                onReconnect={reconnect}
                presentation={presentation}
              />
            ) : (
              !wasKicked && (
                <UnsupportedDraft
                  embedded={embedded}
                  connected={isConnected}
                  reason={
                    compatibility.status === 'unsupported'
                      ? compatibility.reason
                      : draft?.id === draftId
                        ? 'unsupported_presentation'
                        : 'draft_identity_mismatch'
                  }
                  recoveryRequested={recoveryRequested}
                  onReconnect={reconnect}
                  onClose={handleClose}
                />
              )
            )}
            {wasKicked && (
              <KickedOverlay embedded={embedded} onClose={handleClose} />
            )}

            {/* Connection status */}
            {!isConnected && !wasKicked && (
              <div
                className="absolute top-2 right-2 bg-destructive/80 text-white px-3 py-2 rounded text-sm flex items-center gap-2"
                data-testid="herodraft-reconnecting"
              >
                <span>{connectionError || 'Reconnecting...'}</span>
                <Button
                  variant="ghost"
                  size="xs"
                  onClick={reconnect}
                  className="hover:bg-destructive"
                  data-testid="herodraft-reconnect-inline-btn"
                >
                  Retry
                </Button>
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
