import { ESLint } from 'eslint';
import { expect, it } from 'vitest';

it('resolves design-system rule names in ordinary lint disable comments', async () => {
  const [result] = await new ESLint().lintText(
    '// eslint-disable-next-line draftforge/no-button-size-override\nconst value = 1;\n',
    { filePath: 'app/components/eslint-config-regression.tsx' },
  );

  expect(result.messages).toEqual([]);
});
