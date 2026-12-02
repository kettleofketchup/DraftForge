import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import {
  CONNECTION_ERROR_MESSAGES,
  connectionErrorMessage,
  consentChallengeMessage,
  consentReasonMessage,
} from '../connectionSchemas';

const backendOrg = fileURLToPath(
  new URL('../../../../../backend/org/', import.meta.url),
);

function read(path: string): string {
  return readFileSync(`${backendOrg}${path}`, 'utf8');
}

function codes(source: string, patterns: readonly RegExp[]): Set<string> {
  const found = new Set<string>();
  for (const pattern of patterns) {
    for (const match of source.matchAll(pattern)) {
      for (const code of match.slice(1)) found.add(code);
    }
  }
  return found;
}

const CONNECTION_PATTERNS = [
  /Error\(\s*"([a-z_]+)"/g,
  /^\s+"([a-z_]+)": (?:400|403|409),$/gm,
  /_invalid\("([a-z_]+)"/g,
  /"code": "([a-z_]+)"/g,
  /error_code="([a-z_]+)"/g,
  /last_reason="([a-z_]+)"/g,
  /_settle\(\w+, [\w.]+, "([a-z_]+)"\)/g,
  /_Hold\([\w.]+, "([a-z_]+)"\)/g,
];

const PROMOTION_PATTERNS = [
  /OutcomeKind\.\w+,\s*"([a-z_]+)"/g,
  /_held\("([a-z_]+)"\)/g,
  /^\s+\d{3}: "([a-z_]+)",$/gm,
  /\.get\(status, "([a-z_]+)"\)/g,
  /^[A-Z_]+: Final\[str\] = "([a-z_]+)"$/gm,
  /frozenset\(\{"([a-z_]+)", "([a-z_]+)"\}\)/g,
];

describe('CONNECTION_ERROR_MESSAGES', () => {
  it('has plain-language text for every backend code that reaches the UI', () => {
    const found = new Set<string>();
    const dir = `${backendOrg}api_connections/`;
    for (const file of readdirSync(dir).filter((f) => f.endsWith('.py'))) {
      for (const code of codes(
        read(`api_connections/${file}`),
        CONNECTION_PATTERNS,
      )) {
        found.add(code);
      }
    }
    for (const file of [
      'integration/adaptor_client.py',
      'integration/dispatch.py',
      'integration/lifecycle.py',
    ]) {
      for (const code of codes(read(file), PROMOTION_PATTERNS)) found.add(code);
    }
    const ignored = new Set(['applied', 'already_contacted', 'canceled']);
    const missing = [...found]
      .filter((code) => !ignored.has(code))
      .filter((code) => !(code in CONNECTION_ERROR_MESSAGES))
      .sort();
    expect(found.size).toBeGreaterThan(40);
    expect(missing).toEqual([]);
  });
});

describe('consent fixed codes', () => {
  it.each([
    'destination_consent_required',
    'consent_requires_connection_key',
    'consent_cooldown',
    'consent_daily_limit',
    'consent_origin_limited',
    'consent_origin_suppressed',
    'consent_origin_blocked',
    'consent_renewal_invalid',
    'consent_challenge_invalid',
    'consent_challenge_stale',
    'consent_challenge_exhausted',
    'consent_challenge_expired',
    'consent_challenge_inflight',
    'capability_not_requested',
    'duplicate_capability',
    'invalid_version',
    'invalid_challenge_outcome',
  ])('renders human copy for %s instead of a raw backend code', (code) => {
    expect(CONNECTION_ERROR_MESSAGES[code]).toBeTruthy();
    expect(connectionErrorMessage(code)).not.toContain(code);
    expect(connectionErrorMessage(code)).not.toContain('Request refused');
  });
});

describe('consent state copy', () => {
  it.each([
    ['origin_changed', 'destination address changed'],
    ['credential_changed', 'credential changed'],
    ['key_rotated', 'rotated'],
    ['key_revoked', 'revoked'],
    ['expired', 'expired'],
    ['origin_blocked', 'blocked'],
    ['adoption_changed', 'adopted'],
    ['deployment_origin_changed', 'deployment'],
    ['withdrawn', 'withdrew'],
    ['superseded', 'newer consent'],
  ] as const)(
    'describes the %s revocation reason for consent, not deliveries',
    (code, text) => {
      expect(consentReasonMessage(code)).toContain(text);
      expect(consentReasonMessage(code)).not.toMatch(/[a-z]+_[a-z_]+/);
    },
  );

  it.each([
    ['queued', null, 'waiting to send'],
    ['sending', null, 'being sent'],
    ['delivered', null, 'waiting for the destination'],
    ['undelivered', null, 'could not be delivered'],
    ['unknown_connection', null, 'does not recognize'],
    ['opted_out', null, 'opted out'],
    ['consumed', null, 'answered'],
    ['expired', null, 'expired'],
    ['expired', 'not_sent', 'before it could be sent'],
    ['expired', 'rejected', 'rejected'],
    ['exhausted', null, 'attempt limit'],
  ] as const)('describes challenge %s (%s)', (state, reason, text) => {
    expect(consentChallengeMessage(state, reason)).toContain(text);
  });

  it.each(['raw_server_text', '__proto__', 'constructor'])(
    'falls back to fixed state copy for unknown reason %s',
    (reason) => {
      expect(consentChallengeMessage('undelivered', reason)).toBe(
        'The challenge could not be delivered to the destination.',
      );
    },
  );
});
