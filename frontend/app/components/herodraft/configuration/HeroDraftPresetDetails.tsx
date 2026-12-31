import { ExternalLink } from 'lucide-react';
import type {
  CatalogRecord,
  ProvenanceRecord,
  SupportedPreset,
} from './schemas.generated';

interface Props {
  preset: SupportedPreset;
  catalog?: CatalogRecord | null;
}

const isWebSource = (record: ProvenanceRecord) =>
  /^https?:\/\//i.test(record.source_url);

export function HeroDraftPresetDetails({ preset, catalog }: Props) {
  const [first, second] = preset.side_labels;
  const tournament = preset.provenance.some(isWebSource);
  return (
    <div
      data-testid="hero-draft-preset-details"
      className="space-y-2 rounded-md border bg-muted/30 p-3 text-xs text-muted-foreground"
    >
      {preset.provenance.map((record) => (
        <div key={record.id} className="space-y-1">
          <p className="text-sm text-foreground">
            {isWebSource(record)
              ? `Order used by ${record.competition} ${record.season} (${record.stage}, §${record.section}).`
              : `${record.competition}.`}
          </p>
          <p>
            {isWebSource(record) ? (
              <a
                href={record.source_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-primary underline-offset-2 [text-decoration-line:var(--link-cue)] hover:underline"
              >
                Source
                <ExternalLink className="size-3" aria-hidden />
              </a>
            ) : (
              <span data-testid="hero-draft-preset-source-reference">
                {record.rulebook_version}
              </span>
            )}{' '}
            · retrieved {record.retrieved_at}
            {record.source_digest
              ? ` · sha256 ${record.source_digest.slice(0, 8)}…`
              : null}
          </p>
          <ul className="list-disc space-y-0.5 pl-4">
            {record.limitations.map((limitation) => (
              <li key={limitation}>{limitation}</li>
            ))}
          </ul>
        </div>
      ))}
      {tournament && <p>Not Valve-official; not endorsed by the organizer.</p>}
      <p>
        Sides: {first} / {second} · Pool: {preset.eligible_count} heroes
        {catalog ? ` (build ${catalog.build})` : null}
        {tournament ? ' — historical order on the current hero pool.' : null}
      </p>
    </div>
  );
}
