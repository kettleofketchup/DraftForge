import * as React from 'react';
import { Button } from '~/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog';
import { ScrollArea } from '~/components/ui/scroll-area';
import { cn } from '~/lib/utils';

export type InfoDialogSize = 'sm' | 'md' | 'lg';

export interface InfoDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onOpenAutoFocus?: React.ComponentProps<
    typeof DialogContent
  >['onOpenAutoFocus'];
  onCloseAutoFocus?: React.ComponentProps<
    typeof DialogContent
  >['onCloseAutoFocus'];
  /** Accepts a node so callers can attach test ids / markup. */
  title: React.ReactNode;
  /** Omitted: a visually hidden "<title> dialog", or "Dialog" for a non-string title. */
  description?: string;
  children: React.ReactNode;
  size?: InfoDialogSize;
  showClose?: boolean;
  closeLabel?: string;
  'data-testid'?: string;
}

const sizeClasses: Record<InfoDialogSize, string> = {
  sm: 'sm:max-w-sm',
  md: 'sm:max-w-md',
  lg: 'sm:max-w-2xl',
};

/**
 * Standardized info dialog for displaying read-only information.
 *
 * @example
 * <InfoDialog
 *   open={showPlayer}
 *   onOpenChange={setShowPlayer}
 *   title="Player Details"
 *   size="md"
 * >
 *   <PlayerDetails player={player} />
 * </InfoDialog>
 */
export const InfoDialog = React.forwardRef<HTMLDivElement, InfoDialogProps>(
  (
    {
      open,
      onOpenChange,
      onOpenAutoFocus,
      onCloseAutoFocus,
      title,
      description,
      children,
      size = 'md',
      showClose = true,
      closeLabel = 'Close',
      'data-testid': testId,
    },
    ref,
  ) => {
    return (
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent
          ref={ref}
          onOpenAutoFocus={onOpenAutoFocus}
          onCloseAutoFocus={onCloseAutoFocus}
          data-testid={testId}
          className={cn('max-w-[calc(100%-2rem)]', sizeClasses[size])}
        >
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription className={description ? '' : 'sr-only'}>
              {description ||
                (typeof title === 'string' ? `${title} dialog` : 'Dialog')}
            </DialogDescription>
          </DialogHeader>

          {/* -m-1 + viewport p-1: a focus-ring gutter that keeps the text in place. */}
          <ScrollArea
            className="-m-1 max-h-[60vh]"
            viewportProps={{ className: 'p-1 pr-5' }}
          >
            {children}
          </ScrollArea>

          {showClose && (
            <DialogFooter>
              <Button variant="outline" onClick={() => onOpenChange(false)}>
                {closeLabel}
              </Button>
            </DialogFooter>
          )}
        </DialogContent>
      </Dialog>
    );
  },
);

InfoDialog.displayName = 'InfoDialog';

export default InfoDialog;
