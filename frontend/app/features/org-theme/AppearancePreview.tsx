import type { CSSProperties } from 'react';

import { Badge } from '~/components/ui/badge';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '~/components/ui/card';
import { buildOrgThemeVars } from '~/theme/orgTheme';
import { DEFAULT_THEME_ID } from '~/theme/registry';

import type { OrgThemeConfig } from './api.generated';

/** A picture of the theme: nothing in it takes focus. */
export function AppearancePreview({ theme }: { theme: OrgThemeConfig | null }) {
  return (
    <div
      inert
      data-theme={theme?.base ?? DEFAULT_THEME_ID}
      data-testid="appearance-preview"
      className="dark rounded-section border bg-background p-4 text-foreground"
      style={theme ? (buildOrgThemeVars(theme) as CSSProperties) : undefined}
    >
      <Card>
        <CardHeader>
          <CardTitle>League night</CardTitle>
          <CardDescription>Sunday, 8 teams</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span className="text-primary [text-decoration-line:var(--link-cue)]">
              Rules and prizes
            </span>
            <span className="text-interactive">Bracket</span>
            <Badge className="border-success/20 bg-success/10 text-success">
              Check-in open
            </Badge>
          </div>
          <div className="flex flex-wrap gap-2">
            <PrimaryButton type="button" size="sm">
              Join
            </PrimaryButton>
            <SecondaryButton type="button" size="sm">
              Details
            </SecondaryButton>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
