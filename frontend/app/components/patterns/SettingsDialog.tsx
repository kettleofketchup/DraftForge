import * as React from 'react';
import {
  useSectionSidebarLayout,
  type SettingsDialogHandle,
  type SettingsSection,
} from '~/components/patterns/SectionSidebarLayout';
import { FormDialog, type FormDialogProps } from '~/components/ui/dialogs';

export type {
  SettingsDialogHandle,
  SettingsFieldInfo,
  SettingsSection,
} from '~/components/patterns/SectionSidebarLayout';

export interface SettingsDialogProps<V extends string = string> extends Omit<
  FormDialogProps,
  'children' | 'size' | 'frame' | 'scrollClassName' | 'scrollViewportClassName'
> {
  sections: SettingsSection<V>[];
  /** Nav items get `${testIdPrefix}-tab-${value}`. */
  testIdPrefix: string;
  /** Rendered instead of the sections when set. */
  loading?: React.ReactNode;
  sectionRef?: React.Ref<SettingsDialogHandle<V>>;
  searchPlaceholder?: string;
  /** Rendered after the panels, inside the scroll body. */
  footer?: React.ReactNode;
  /** Controlled section; falls back to the first when unknown or null. */
  section?: string | null;
  onSectionChange?: (value: V) => void;
}

/**
 * Full-screen settings form: a searchable category sidebar beside the active
 * category's fields; on phones the sidebar opens as a drawer from a bar above
 * them. Search matches category names, keywords and the labels and headings
 * rendered in each mounted category.
 */
export function SettingsDialog<V extends string>({
  open,
  sections,
  testIdPrefix,
  loading,
  sectionRef,
  searchPlaceholder,
  footer,
  section,
  onSectionChange,
  ...dialogProps
}: SettingsDialogProps<V>) {
  const isLoading = loading != null && loading !== false;
  const { frame, panels, isMobile } = useSectionSidebarLayout({
    open,
    sections,
    testIdPrefix,
    sectionRef,
    searchPlaceholder,
    value: section,
    onValueChange: onSectionChange,
  });

  return (
    <FormDialog
      open={open}
      size="screen"
      {...dialogProps}
      frame={isLoading ? undefined : frame}
      scrollClassName={
        isLoading || isMobile
          ? undefined
          : 'min-h-0 flex-1 overflow-hidden -mr-6'
      }
      scrollViewportClassName={
        isLoading || isMobile ? undefined : 'py-1 pl-1 pr-7'
      }
    >
      {isLoading ? (
        loading
      ) : (
        <>
          {panels}
          {footer}
        </>
      )}
    </FormDialog>
  );
}
