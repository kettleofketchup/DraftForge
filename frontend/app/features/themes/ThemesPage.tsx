import { Check } from 'lucide-react';
import { useState } from 'react';

import { SecondaryButton } from '~/components/ui/buttons';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs';
import { setOrgThemesAllowed, setViewerTheme } from '~/theme/cookies';
import { DEFAULT_THEME_ID, THEMES, type ThemeId } from '~/theme/registry';
import {
  SITE_DEFAULT,
  useOrgThemesAllowed,
  useViewerTheme,
} from '~/theme/useViewerTheme';
import { ThemeSpecimen } from './ThemeSpecimen';
import { ThemeTile } from './ThemeTile';

export function ThemesPage() {
  const choice = useViewerTheme();
  const orgThemesAllowed = useOrgThemesAllowed();
  const followsDefault = choice === SITE_DEFAULT;
  const [picked, setPicked] = useState<ThemeId | null>(null);
  const compared =
    picked ?? (choice === SITE_DEFAULT ? null : choice) ?? DEFAULT_THEME_ID;

  return (
    <div className="container mx-auto flex flex-col gap-8 px-4 py-8">
      <header className="flex flex-col gap-2">
        <h1 className="text-3xl font-bold text-foreground-strong">Themes</h1>
        <p className="text-muted-foreground">
          Pick how DraftForge looks in this browser.
        </p>
      </header>

      <div className="flex flex-col gap-4">
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {THEMES.map((theme) => (
            <ThemeTile
              key={theme.id}
              theme={theme}
              inUse={choice === theme.id}
              onUse={setViewerTheme}
            />
          ))}
        </ul>
        <div className="flex items-center gap-3">
          <Switch
            id="org-themes"
            checked={orgThemesAllowed}
            onCheckedChange={setOrgThemesAllowed}
          />
          <Label htmlFor="org-themes">
            Show organization themes on their pages
          </Label>
        </div>
        <SecondaryButton
          className="self-start"
          aria-pressed={followsDefault}
          onClick={() => setViewerTheme(null)}
        >
          {followsDefault && <Check aria-hidden />}
          Use site default
        </SecondaryButton>
      </div>

      <section className="flex flex-col gap-4">
        <Tabs
          value={compared}
          onValueChange={(value) => setPicked(value as ThemeId)}
          className="gap-4"
        >
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-4">
            <h2 id="compare-themes" className="text-xl font-semibold">
              Compare
            </h2>
            <TabsList
              aria-labelledby="compare-themes"
              className="h-auto flex-wrap justify-start"
            >
              {THEMES.map(({ id, name }) => (
                <TabsTrigger key={id} value={id}>
                  {name}
                </TabsTrigger>
              ))}
            </TabsList>
          </div>
          {THEMES.map(({ id }) => (
            <TabsContent key={id} value={id}>
              <ThemeSpecimen theme={id} />
            </TabsContent>
          ))}
        </Tabs>
      </section>
    </div>
  );
}
