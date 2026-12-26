import { defineConfig } from 'i18next-cli';

export default defineConfig({
  locales: ['en', 'es'],
  extract: {
    input: [
      'app/components/navbar/**/*.{ts,tsx}',
      'app/components/lobby/**/*.{ts,tsx}',
      'app/pages/changelog/**/*.{ts,tsx}',
      'app/components/discord/**/*.{ts,tsx}',
      'app/features/event-discord-preview/**/*.{ts,tsx}',
      'app/components/organization/tabs/orgSettings/LeadershipSection.tsx',
      'app/features/org-features/**/*.{ts,tsx}',
    ],
    output: 'app/i18n/locales/{{language}}/{{namespace}}.json',
    defaultNS: 'navbar',
    keySeparator: '.',
    nsSeparator: false,
    defaultValue: '',
    sort: true,
    removeUnusedKeys: true,
  },
});
