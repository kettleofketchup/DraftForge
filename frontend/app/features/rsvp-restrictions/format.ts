export function formatRestrictionDate(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  });
}

export function restrictionTitle(expiresAt: string | null): string {
  return expiresAt
    ? `RSVP restricted until ${formatRestrictionDate(expiresAt)}`
    : 'RSVP restricted until lifted';
}
