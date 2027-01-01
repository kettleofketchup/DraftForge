import { expect, it } from 'vitest';

import config from '../../react-router.config';

// react-router-serve serves prerendered files for every host before any loader runs.
it('prerenders no page', () => {
  expect(config).not.toHaveProperty('prerender');
});
