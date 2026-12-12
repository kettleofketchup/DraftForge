export interface DraftHero {
  readonly id: number;
  readonly name: string;
  readonly iconUrl: string | null;
  readonly portraitUrl: string | null;
  readonly groupId: string;
}

export interface DraftHeroGroup {
  readonly id: string;
  readonly label: string;
  readonly className: string;
}

export interface DraftSidePresentation {
  readonly label: string;
  readonly textClassName: string;
  readonly surfaceClassName: string;
  readonly borderClassName: string;
  readonly ringClassName: string;
  readonly pickBorderClassName: string;
}

export interface HeroDraftPresentation {
  readonly catalog: {
    readonly key: string;
    readonly heroes: readonly DraftHero[];
    readonly groups: readonly DraftHeroGroup[];
    getHero(id: number): DraftHero | undefined;
    matchesSearch(id: number, query: string): boolean;
  };
  readonly sides: {
    readonly radiant: DraftSidePresentation;
    readonly dire: DraftSidePresentation;
  };
  readonly rosterDisplayLimit: number;
  readonly gameType: number;
}
