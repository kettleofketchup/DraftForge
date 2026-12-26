import { ThemesPage } from '~/features/themes';
import { generateMeta } from '~/lib/seo';

export function meta() {
  return generateMeta({
    title: 'Themes',
    description: 'Compare the DraftForge themes and pick one for this browser',
    url: '/themes',
  });
}

export default function ThemesRoute() {
  return <ThemesPage />;
}
