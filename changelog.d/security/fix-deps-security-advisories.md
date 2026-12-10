- Clear the remaining high-severity zod advisories in the frontend: the Discord Activity SDK's
  type-only `zod` 3 dependency now resolves to the app's patched zod 4, and the unused
  `eslint-plugin-react-compiler` (which pulled in zod 3) is removed.
