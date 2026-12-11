import type {
  APIRequestContext,
  APIResponse,
  BrowserContext,
} from '@playwright/test';
import { API_URL } from './base-url';
import { getCsrfToken } from './events';

export type PromotionCreditRole = 'admin' | 'promoter' | 'target' | 'outsider';

export interface OrgPromotionCreditData {
  feature: 'org_promotion_credit';
  org: { pk: number; name: string };
  control: { pk: number; name: string };
  users: Record<PromotionCreditRole, { pk: number; discord_id: string }>;
  connection_id: number;
  event_id: number;
  guild_id: string;
}

export interface OrgPromotionCreditState {
  receipts: {
    source_contact_id: number;
    point_status: string;
    event_id: number | null;
  }[];
  entries: {
    id: number;
    kind: string;
    points: number;
    event_id: number | null;
    occurred_at: string;
    reversal_of_id: number | null;
    voided: boolean;
  }[];
  total: number;
  months: Record<string, number>;
}

/** Reset, read or age the isolated promotion credit scope (/api/tests/). */
export async function promotionCreditFixture<T>(
  request: APIRequestContext,
  action: 'reset' | 'state' | 'age',
): Promise<T> {
  const url = `${API_URL}/tests/org-promotion-credit/${action}/`;
  const response =
    action === 'state' ? await request.get(url) : await request.post(url);
  if (!response.ok()) {
    throw new Error(`${action}: ${response.status()} ${await response.text()}`);
  }
  return (await response.json()) as T;
}

export async function loginPromotionCredit(
  context: BrowserContext,
  role: PromotionCreditRole,
): Promise<void> {
  const response = await context.request.post(
    `${API_URL}/tests/login-org-promotion-credit/${role}/`,
  );
  if (!response.ok()) {
    throw new Error(`login: ${response.status()} ${await response.text()}`);
  }
}

/** PUT a connection's promotion binding as the session user, returning the raw answer. */
export async function putPromotionBinding(
  context: BrowserContext,
  data: OrgPromotionCreditData,
  body: Record<string, unknown>,
): Promise<APIResponse> {
  return context.request.put(
    `${API_URL}/organizations/${data.org.pk}/api-connections/${data.connection_id}/promotion-binding/`,
    {
      data: body,
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': await getCsrfToken(context),
      },
    },
  );
}
