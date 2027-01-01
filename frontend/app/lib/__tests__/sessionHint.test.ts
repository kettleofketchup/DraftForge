import { describe, expect, it } from 'vitest';
import { resolveSessionHint } from '~/lib/sessionHint';

describe('resolveSessionHint', () => {
  it('is anonymous when the request carries no cookies', () => {
    expect(resolveSessionHint(null)).toBe('anonymous');
    expect(resolveSessionHint('')).toBe('anonymous');
  });

  it('is anonymous when cookies exist but none is a session cookie', () => {
    expect(resolveSessionHint('df-locale=es; csrftoken=abc')).toBe('anonymous');
    expect(resolveSessionHint('notsessionid=x; sessionidx=y')).toBe(
      'anonymous',
    );
  });

  it('is unknown when a session cookie is present', () => {
    expect(resolveSessionHint('df-locale=es; sessionid=abc')).toBe('unknown');
  });

  it('treats slot-suffixed session cookies as sessions', () => {
    expect(resolveSessionHint('csrftoken=a; sessionid-s3=x')).toBe('unknown');
  });
});
