import { motion, useReducedMotion } from 'framer-motion';
import { ClipboardPen } from 'lucide-react';
import { Link, useLocation } from 'react-router';
import type { ActiveDraftType } from '~/components/user';
import { useUserStore } from '~/store/userStore';
import { getDraftUrl, offscreenDrafts } from './utils';

const MotionLink = motion.create(Link);

function useFloatingDrafts(): ActiveDraftType[] | null {
  const { pathname } = useLocation();
  const activeDrafts = useUserStore(
    (state) => state.currentUser?.active_drafts,
  );
  const drafts = offscreenDrafts(activeDrafts, pathname);
  return drafts.length ? drafts : null;
}

/**
 * Ends the main scroll area with room for the fixed indicator (bottom-6 plus its height),
 * so scrolling to the end lifts every control clear of it.
 */
export const FloatingDraftSpacer: React.FC = () =>
  useFloatingDrafts() ? (
    <div
      aria-hidden
      data-testid="floating-draft-spacer"
      className="h-24 md:hidden"
    />
  ) : null;

/**
 * Floating indicator shown at bottom-right of screen when user has active drafts.
 * For mobile usage - provides a prominent, always-visible notification.
 * Hidden on desktop (md breakpoint and above) where ActiveDraftBanner is shown instead.
 * Skips the draft already on screen. FloatingDraftSpacer reserves its room in the main
 * scroll area.
 */
export const FloatingDraftIndicator: React.FC = () => {
  const activeDrafts = useFloatingDrafts();
  const reduceMotion = useReducedMotion();
  if (!activeDrafts) return null;

  // Show first draft for mobile floating indicator
  const firstDraft = activeDrafts[0];
  const draftLabel =
    firstDraft.type === 'team_draft' ? 'Team Draft' : 'Hero Draft';

  return (
    <MotionLink
      data-testid="floating-draft-indicator"
      to={getDraftUrl(firstDraft)}
      className="fixed bottom-6 right-6 z-50 bg-destructive-fill hover:bg-destructive-fill/90
                 text-fill-foreground px-4 py-3 rounded-full shadow-lg
                 flex items-center gap-2 cursor-pointer
                 transition-colors duration-200 md:hidden"
      animate={reduceMotion ? undefined : { scale: [1, 1.05, 1] }}
      transition={
        reduceMotion
          ? undefined
          : { duration: 1.5, repeat: Infinity, ease: 'easeInOut' }
      }
      aria-label={`Active ${draftLabel}`}
      role="alert"
    >
      <ClipboardPen className="w-5 h-5" />
      <span className="font-medium">
        {activeDrafts.length > 1
          ? `${activeDrafts.length} Active Drafts`
          : `Active ${draftLabel}`}
      </span>
    </MotionLink>
  );
};
