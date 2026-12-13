export function friendIdNotFoundHint(friendId: string): string {
  return `Steam couldn't find ${friendId}. Check the number on your Dota 2 profile or Steam friends page.`;
}

export function verifiedFriendIdNote(verifiedBy?: string | null): string {
  return `Verified by ${verifiedBy || 'site staff'}, contact them to change it`;
}

export function profileEditUrl(userPk: number): string {
  return `/user/${userPk}?edit=true`;
}
