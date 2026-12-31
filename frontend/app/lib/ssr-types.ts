/** Lightweight types matching backend SSR serializer responses. */

/** `org_theme` stays unknown until the theme parser has checked it. */
export interface OrgThemeSSR {
  org_pk: number | null;
  org_theme: unknown;
}

export interface TournamentSSR extends OrgThemeSSR {
  pk: number;
  name: string;
  org_name: string | null;
  org_logo: string | null;
  league_name: string | null;
}

export interface OrganizationSSR extends OrgThemeSSR {
  pk: number;
  name: string;
  description: string;
  logo: string;
}

export interface LeagueSSR extends OrgThemeSSR {
  pk: number;
  name: string;
  description: string;
  org_name: string | null;
  org_logo: string | null;
}

export interface EventSSR extends OrgThemeSSR {
  id: number;
  name: string;
  description: string;
  org_name: string | null;
  league_name: string | null;
}

export interface HeroDraftSSR extends OrgThemeSSR {
  pk: number;
  tournament_name: string | null;
  org_name: string | null;
  team_names: string[];
}

export interface UserSSR {
  pk: number;
  username: string;
  nickname: string | null;
  avatar_url: string | null;
}
