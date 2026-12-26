import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import { brandButtonVariants, brandToxic } from './styles';

export interface EditButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** When true, shows "Done Editing" text; when false, shows children or "Edit" */
  editMode?: boolean;
  /** Whether to apply the soft-shadow lift (default: true) */
  depth?: boolean;
}

/**
 * An edit button with the theme's edit surface and a soft-shadow lift.
 * Can toggle between "Edit" and "Done Editing" states.
 *
 * @example
 * ```tsx
 * <EditButton editMode={isEditing} onClick={toggleEditMode}>
 *   Edit Settings
 * </EditButton>
 * ```
 */
const EditButton = React.forwardRef<HTMLButtonElement, EditButtonProps>(
  (
    { editMode, children, className, depth = true, touch = true, ...props },
    ref,
  ) => {
    return (
      <Button
        ref={ref}
        touch={touch}
        className={cn(depth ? brandButtonVariants.edit : brandToxic, className)}
        {...props}
      >
        {editMode !== undefined
          ? editMode
            ? 'Done Editing'
            : children || 'Edit'
          : children}
      </Button>
    );
  },
);

EditButton.displayName = 'EditButton';

export { EditButton };
