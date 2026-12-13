import type { FieldValues, Path, UseFormReturn } from 'react-hook-form';

function messagesAt(data: unknown, path: string): string[] {
  const value = path
    .split('.')
    .reduce<unknown>(
      (node, key) =>
        node && typeof node === 'object' && !Array.isArray(node)
          ? (node as Record<string, unknown>)[key]
          : undefined,
      data,
    );
  const items = Array.isArray(value) ? value : [value];
  return items.flatMap((item) => {
    if (typeof item === 'string') return item ? [item] : [];
    if (
      item &&
      typeof item === 'object' &&
      typeof (item as { detail?: unknown }).detail === 'string'
    ) {
      return [(item as { detail: string }).detail];
    }
    return [];
  });
}

/**
 * Sets the server's detail strings from a DRF error body onto form fields.
 * `paths` maps a dotted response path (`draft_options.hero_draft_config`) to a
 * form field. Returns whether any field was set.
 */
export function applyServerFieldErrors<T extends FieldValues>(
  form: Pick<UseFormReturn<T>, 'setError'>,
  error: unknown,
  paths: Readonly<Record<string, Path<T>>>,
): boolean {
  const data = (error as { response?: { data?: unknown } } | null)?.response
    ?.data;
  if (!data || typeof data !== 'object') return false;
  let applied = false;
  for (const [serverPath, field] of Object.entries(paths)) {
    const messages = messagesAt(data, serverPath);
    if (messages.length === 0) continue;
    form.setError(field, { type: 'server', message: messages.join(' ') });
    applied = true;
  }
  return applied;
}

export const HERO_DRAFT_CONFIG_ERROR_PATHS = {
  hero_draft_config: 'hero_draft_config',
} as const;
