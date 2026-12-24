import type { FieldValues, Path, UseFormReturn } from 'react-hook-form';

const ROSTER_FIELDS = new Set(['name', 'capacity']);
const GATE_FIELDS = new Set([
  'metric',
  'unit',
  'min',
  'max',
  'band_size',
  'band_count',
  'on_missing',
]);
const SEAT_FIELDS = new Set([
  'kind',
  'count',
  'label',
  'role_id',
  'fill_mode',
  'maybe_allowed',
]);

/**
 * The form path under `roster_template` for a pydantic error location
 * (`rosters.0.gates.1.max`), matching where rosterTemplateFormSchema puts the
 * same rule: a roster-level error at its capacity, a gate's at its min, a
 * seat's at its role, a key's at the name (keys are not editable). Null for
 * template-level errors.
 */
export function rosterTemplateErrorPath(loc: string): string | null {
  const [root, r, list, i, field] = loc.split('.');
  if (root !== 'rosters' || r === undefined || !/^\d+$/.test(r)) return null;
  const roster = `rosters.${r}`;
  if (list === undefined) return `${roster}.capacity`;
  if (list === 'key') return `${roster}.name`;
  if (ROSTER_FIELDS.has(list)) return `${roster}.${list}`;
  if (list !== 'gates' && list !== 'special_seats') return `${roster}.capacity`;
  if (i === undefined || !/^\d+$/.test(i)) return `${roster}.capacity`;
  const item = `${roster}.${list}.${i}`;
  const fields = list === 'gates' ? GATE_FIELDS : SEAT_FIELDS;
  if (field !== undefined && fields.has(field)) return `${item}.${field}`;
  return list === 'gates' ? `${item}.min` : `${item}.role_id`;
}

function messages(error: unknown): string[] {
  const data = (error as { response?: { data?: unknown } } | null)?.response
    ?.data;
  const value =
    data && typeof data === 'object'
      ? (data as Record<string, unknown>).roster_template
      : undefined;
  const items = Array.isArray(value) ? value : [value];
  return items.filter((m): m is string => typeof m === 'string' && m !== '');
}

/**
 * Sets the backend's `roster_template` errors ("rosters.0.capacity: ...") on
 * the template inputs. Returns whether any error was set.
 */
export function applyRosterTemplateErrors<T extends FieldValues>(
  form: Pick<UseFormReturn<T>, 'setError'>,
  error: unknown,
): boolean {
  const unplaced: string[] = [];
  const placed = new Map<string, string[]>();
  for (const message of messages(error)) {
    const match = /^([a-z0-9_.]+): (.*)$/s.exec(message);
    const path = match ? rosterTemplateErrorPath(match[1]) : null;
    if (!match || !path) {
      unplaced.push(message);
      continue;
    }
    placed.set(path, [...(placed.get(path) ?? []), match[2]]);
  }
  for (const [path, texts] of placed) {
    form.setError(`roster_template.${path}` as Path<T>, {
      type: 'server',
      message: texts.join(' '),
    });
  }
  if (placed.size === 0 && unplaced.length > 0) {
    form.setError('roster_template' as Path<T>, {
      type: 'server',
      message: unplaced.join(' '),
    });
  }
  return placed.size > 0 || unplaced.length > 0;
}
