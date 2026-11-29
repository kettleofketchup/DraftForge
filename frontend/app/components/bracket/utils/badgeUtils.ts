import type { BadgeMapping, BracketMatch } from '../types';

/**
 * Badge utilities for linking winners bracket games to losers bracket destinations.
 */

// Color palette - high contrast on dark backgrounds
const BADGE_COLORS = [
  '#FF6B6B', // A - Coral Red
  '#4ECDC4', // B - Sky Blue
  '#FFE66D', // C - Sunny Yellow
  '#A78BFA', // D - Lavender
  '#6BCB77', // E - Mint Green
  '#FF85A2', // F - Hot Pink
  '#FFA94D', // G - Orange
  '#22D3EE', // H - Cyan
] as const;

/**
 * Get the badge color for a given letter.
 */
export function getBadgeColor(letter: string): string {
  const index = letter.charCodeAt(0) - 65; // A=0, B=1, etc.
  return BADGE_COLORS[index % BADGE_COLORS.length];
}

/**
 * Letter every winners game that drops its loser into the losers bracket,
 * and every losers slot those losers land in.
 *
 * Letters run A, B, C... over the bracket's own winners games with a loser
 * path, ordered by round then position, so they follow the real bracket
 * size: a 4-team bracket gets A-C, 8 teams A-G, 16 teams A-O.
 */
export function buildBadgeMapping(matches: BracketMatch[]): BadgeMapping {
  const mapping: BadgeMapping = { winners: {}, losers: {} };

  const sources = matches
    .filter((m) => m.bracketType === 'winners' && m.loserNextMatchId)
    .sort((a, b) => a.round - b.round || a.position - b.position);

  sources.forEach((game, index) => {
    const letter = String.fromCharCode(65 + (index % 26));
    mapping.winners[game.id] = letter;
    if (game.loserNextMatchId && game.loserNextMatchSlot) {
      mapping.losers[`${game.loserNextMatchId}:${game.loserNextMatchSlot}`] =
        letter;
    }
  });

  return mapping;
}
