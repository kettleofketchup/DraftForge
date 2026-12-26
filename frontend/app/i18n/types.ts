import type discordPreview from './locales/en/discordPreview.json';
import type lobby from './locales/en/lobby.json';
import type navbar from './locales/en/navbar.json';
import type orgSite from './locales/en/orgSite.json';

declare module 'i18next' {
  interface CustomTypeOptions {
    defaultNS: 'navbar';
    resources: {
      navbar: typeof navbar;
      lobby: typeof lobby;
      discordPreview: typeof discordPreview;
      orgSite: typeof orgSite;
    };
  }
}
