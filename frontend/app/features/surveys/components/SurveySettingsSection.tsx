import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from 'react';
import { useOrganization } from '~/components/organization/hooks/useOrganization';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import type { SettingsFormUnit } from '~/components/patterns/settingsSaveBar';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { useConnections } from '~/features/api-tokens/connectionQueries';
import { useOrgFeatureAccess } from '~/features/org-features';
import { useSurveyAccess } from '~/features/surveys/access';
import {
  TemplatePublishBodySchema,
  type TemplatePublishBody,
  type TemplateResult,
} from '~/features/surveys/api.generated';
import { emptyQuestionnaire } from '~/features/surveys/components/QuestionnaireEditor';
import { SurveyTemplateEditor } from '~/features/surveys/components/SurveyTemplateEditor';
import {
  useArchiveSurveyTemplate,
  usePublishSurveyTemplate,
  useSurveyTemplates,
} from '~/features/surveys/managementQueries';
import { cn } from '~/lib/utils';
function templateBody(t: TemplateResult): TemplatePublishBody {
  return {
    questionnaire: t.questionnaire,
    audience: t.audience,
    timing: t.timing,
    enabled: t.enabled,
    default_selected: t.default_selected,
    export_connection_id: t.export_connection_id,
    expected_version: t.version,
  };
}
export function useSurveySettingsSection(
  organizationId: number,
  enabled: boolean,
  sectionsRef: RefObject<SettingsDialogHandle<string> | null>,
): { content: ReactNode; unit: SettingsFormUnit } {
  const { organization } = useOrganization(
    enabled ? organizationId : undefined,
  );
  const access = useSurveyAccess(organization, organizationId);
  const features = useOrgFeatureAccess(organization ?? undefined);
  const templates = useSurveyTemplates(organizationId, access, enabled);
  const connections = useConnections(
    organizationId,
    features,
    enabled && access.canManage,
  );
  const publish = usePublishSurveyTemplate(access);
  const archive = useArchiveSurveyTemplate(access);
  const [drafts, setDrafts] = useState<Record<string, TemplatePublishBody>>({});
  const [selected, setSelected] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<TemplateResult | null>(null);
  const [error, setError] = useState('');
  const errorRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);
  useEffect(() => {
    setDrafts({});
    setSelected(null);
    setError('');
  }, [organizationId, access.viewerPk, access.canManage]);
  const current = templates.data?.find((t) => t.id === selected);
  const value = selected
    ? (drafts[selected] ?? (current ? templateBody(current) : null))
    : null;
  const unit: SettingsFormUnit = {
    id: 'surveys',
    isDirty: Object.keys(drafts).length > 0,
    discard: () => {
      setDrafts({});
      setSelected(null);
      setError('');
    },
    save: async (opts) => {
      if (!enabled || !access.canManage || access.orgId !== organizationId)
        return false;
      for (const [id, body] of Object.entries(drafts)) {
        const parsed = TemplatePublishBodySchema.safeParse(body);
        if (!parsed.success) {
          setSelected(id);
          if (opts?.select !== false)
            sectionsRef.current?.selectSection('surveys');
          setError(
            parsed.error.issues
              .map((i) => `${i.path.join('.')}: ${i.message}`)
              .join('; '),
          );
          return false;
        }
        try {
          const saved = await publish.mutateAsync({
            id: id.startsWith('new:') ? null : id,
            body: parsed.data,
          });
          setDrafts((all) => {
            const next = { ...all };
            delete next[id];
            return next;
          });
          if (selected === id) setSelected(saved.id);
        } catch {
          setError(
            'Template was not saved. Refresh current templates and review the version and export binding.',
          );
          if (opts?.select !== false)
            sectionsRef.current?.selectSection('surveys');
          return false;
        }
      }
      setError('');
      return true;
    },
  };
  const content =
    !enabled || !access.canManage ? null : (
      <section
        className="flex min-w-0 flex-col gap-4"
        data-testid="survey-settings"
        data-sentry-block
      >
        <h3 className="text-lg font-semibold">Post-event surveys</h3>
        <p className="text-sm text-muted-foreground">
          Manage independent templates for attendees, staff or both. Disabling a
          template stops future invitations; retained responses and export
          intents are not deleted.
        </p>
        {(templates.isError || connections.isError) && (
          <p role="alert" className="text-sm text-destructive">
            Survey settings or export connections could not be loaded.
          </p>
        )}
        {templates.isPending && (
          <p role="status" className="text-sm text-muted-foreground">
            Loading survey templates…
          </p>
        )}
        {templates.data?.length === 0 &&
          !Object.keys(drafts).some((id) => id.startsWith('new:')) && (
            <p
              className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground"
              data-testid="survey-templates-empty"
            >
              No survey templates yet. Create one to collect feedback after your
              events.
            </p>
          )}
        <div className="flex flex-wrap gap-2 empty:hidden">
          {templates.data?.map((t) => (
            <SecondaryButton
              key={t.id}
              type="button"
              disabled={t.archived || publish.isPending || archive.isPending}
              aria-pressed={selected === t.id}
              className={cn(
                'max-w-full truncate',
                selected === t.id && 'ring-2 ring-primary',
              )}
              title={t.questionnaire.title}
              onClick={() => setSelected(t.id)}
            >
              {t.questionnaire.title}
              {t.archived ? ' (archived)' : ''}
            </SecondaryButton>
          ))}
          {Object.keys(drafts)
            .filter((id) => id.startsWith('new:'))
            .map((id) => (
              <SecondaryButton
                type="button"
                key={id}
                disabled={publish.isPending || archive.isPending}
                aria-pressed={selected === id}
                className={cn(
                  'max-w-full truncate',
                  selected === id && 'ring-2 ring-primary',
                )}
                title={drafts[id].questionnaire.title || 'New template'}
                onClick={() => setSelected(id)}
              >
                {drafts[id].questionnaire.title || 'New template'}
              </SecondaryButton>
            ))}
        </div>
        <PrimaryButton
          type="button"
          className="self-start"
          data-testid="survey-template-create"
          disabled={!templates.data || publish.isPending || archive.isPending}
          onClick={() => {
            const id = `new:${crypto.randomUUID()}`;
            setDrafts((all) => ({
              ...all,
              [id]: {
                questionnaire: emptyQuestionnaire(),
                audience: 'attendees',
                timing: {
                  delay_seconds: 0,
                  window_seconds: 604800,
                  reminder_after_seconds: null,
                },
                enabled: false,
                default_selected: false,
                export_connection_id: null,
                expected_version: null,
              },
            }));
            setSelected(id);
          }}
        >
          Create survey template
        </PrimaryButton>
        {value && selected && (
          <fieldset
            disabled={publish.isPending || archive.isPending}
            className="flex min-w-0 flex-col gap-4 rounded-xl border border-border p-4"
          >
            <SurveyTemplateEditor
              value={value}
              onChange={(body) =>
                setDrafts((all) => ({ ...all, [selected]: body }))
              }
              connections={connections.data ?? []}
            />
            {current && (
              <SecondaryButton
                type="button"
                className="self-start"
                disabled={archive.isPending || !!drafts[current.id]}
                data-testid="survey-template-archive"
                onClick={() => setConfirm(current)}
              >
                Archive template
              </SecondaryButton>
            )}
          </fieldset>
        )}
        {error && (
          <p
            ref={errorRef}
            tabIndex={-1}
            className="text-sm text-destructive"
            role="alert"
          >
            {error}
          </p>
        )}
        <ConfirmDialog
          open={confirm !== null}
          onOpenChange={(open) => {
            if (!open) setConfirm(null);
          }}
          title="Archive survey template?"
          description="Future invitations stop. Existing responses and queued exports are retained; nothing is deleted."
          confirmTestId="survey-template-confirm-archive"
          isLoading={archive.isPending}
          onConfirm={async () => {
            if (!confirm) return;
            try {
              await archive.mutateAsync({
                id: confirm.id,
                version: confirm.version,
              });
              setSelected(null);
              setConfirm(null);
            } catch {
              setError(
                'Archive failed. Refresh the template version and retry.',
              );
              setConfirm(null);
            }
          }}
        />
      </section>
    );
  return { content, unit };
}
