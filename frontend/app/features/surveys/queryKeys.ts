export const surveyKeys = {
  all: ['surveys'] as const,
  viewer: (viewer: number | null) => ['surveys', viewer] as const,
  pending: (viewer: number | null) => ['surveys', viewer, 'pending'] as const,
  invitation: (viewer: number | null, id: string) =>
    ['surveys', viewer, 'invitation', id] as const,
};
