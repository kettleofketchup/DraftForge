import { createInstance, type i18n as I18nInstance } from 'i18next';
import { initReactI18next } from 'react-i18next';

import enDiscordPreview from './locales/en/discordPreview.json';
import enLobby from './locales/en/lobby.json';
import enNavbar from './locales/en/navbar.json';
import enOrgSite from './locales/en/orgSite.json';
import esDiscordPreview from './locales/es/discordPreview.json';
import esLobby from './locales/es/lobby.json';
import esNavbar from './locales/es/navbar.json';
import esOrgSite from './locales/es/orgSite.json';

export const SUPPORTED_LOCALES = ['en', 'es'] as const;
export type SupportedLocale = (typeof SUPPORTED_LOCALES)[number];
export const FALLBACK_LOCALE: SupportedLocale = 'en';

export function createI18nInstance(locale: string): I18nInstance {
  const instance = createInstance();
  instance.use(initReactI18next).init({
    lng: locale,
    fallbackLng: FALLBACK_LOCALE,
    supportedLngs: [...SUPPORTED_LOCALES],
    ns: ['navbar', 'lobby', 'discordPreview', 'orgSite'],
    defaultNS: 'navbar',
    resources: {
      en: {
        navbar: enNavbar,
        lobby: enLobby,
        discordPreview: enDiscordPreview,
        orgSite: enOrgSite,
      },
      es: {
        navbar: esNavbar,
        lobby: esLobby,
        discordPreview: esDiscordPreview,
        orgSite: esOrgSite,
      },
    },
    interpolation: { escapeValue: false },
    react: { useSuspense: false },
  });
  return instance;
}
