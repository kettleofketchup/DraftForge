import { describe, expect, it } from 'vitest';
import {
  buildSignupModalBanner,
  buildSignupModalTitle,
} from '../EventSignupModal';

// Pure-helper tests for the intent→copy interpolation. Form interaction is
// in the event-signup-form Playwright spec.

describe('buildSignupModalTitle', () => {
  it('uses the "Sign up" copy for rsvp intent', () => {
    expect(buildSignupModalTitle('rsvp', 'Evt')).toBe('Sign up for Evt');
  });

  it('uses the Maybe copy for tentative intent', () => {
    expect(buildSignupModalTitle('tentative', 'Evt')).toBe(
      'Sign up as a Maybe for Evt',
    );
  });

  it('interpolates the event name verbatim', () => {
    expect(buildSignupModalTitle('rsvp', 'Friday Night Inhouse #42')).toBe(
      'Sign up for Friday Night Inhouse #42',
    );
  });
});

describe('buildSignupModalBanner', () => {
  it('rsvp banner says the member can make it', () => {
    expect(buildSignupModalBanner('rsvp')).toContain('You can make it');
  });

  it('fill-list tentative banner says the member joins the waitlist', () => {
    expect(buildSignupModalBanner('tentative', 'fill_list')).toContain(
      'signed up as a Maybe and join the waitlist',
    );
    expect(buildSignupModalBanner('rsvp', 'fill_list')).toContain(
      'You can make it',
    );
  });

  it('tentative banner says a Maybe is not seated automatically', () => {
    expect(buildSignupModalBanner('tentative')).toContain(
      "won't be given a seat automatically",
    );
  });
});
