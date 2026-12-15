import type { PresetSelection, SupportedPreset } from './schemas.generated';

export function presetOptionLabel(preset: SupportedPreset): string {
  const actions = `${preset.action_count} actions`;
  const records = preset.provenance;
  if (records.length === 0) return `${preset.key} — ${actions}`;
  if (records.length === 1) {
    const [only] = records;
    return `${only!.competition} ${only!.season}, ${only!.stage} — ${actions}`;
  }
  const editions = [
    ...new Set(records.map((r) => `${r.competition} ${r.season}`)),
  ];
  return `${editions.join(' · ')} — ${actions}`;
}

export function selectionValue(selection: PresetSelection): string {
  return `${selection.preset_key}@${selection.preset_version}`;
}

export function presetValue(preset: SupportedPreset): string {
  return `${preset.key}@${preset.version}`;
}
