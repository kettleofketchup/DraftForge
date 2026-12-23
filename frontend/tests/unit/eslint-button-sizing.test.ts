import tsParser from '@typescript-eslint/parser';
import { RuleTester } from 'eslint';
import { describe, it } from 'vitest';

import {
  iconOnlyButtonSize,
  noButtonSizeOverride,
} from '../../eslint-rules/button-sizing.js';

RuleTester.describe = describe;
RuleTester.it = it;
RuleTester.itOnly = it.only;

const tester = new RuleTester({
  languageOptions: {
    parser: tsParser,
    parserOptions: { ecmaFeatures: { jsx: true } },
  },
});
const imported = "import { PrimaryButton } from '~/components/ui/buttons';";
const error = { messageId: 'override' };
const invalid = (body: string, count = 1) => ({
  code: `${imported} ${body}`,
  errors: Array.from({ length: count }, () => error),
});

tester.run('no-button-size-override', noButtonSizeOverride, {
  valid: [
    `${imported} const C = () => <PrimaryButton size="sm" className="w-full min-w-20 max-w-lg px-4" />;`,
    `${imported} const C = () => <PrimaryButton className="[&_svg]:size-4 hover:[&>span]:h-3 before:h-2 after:py-1" />;`,
    `${imported} const C = () => <PrimaryButton className={cn('w-full', { 'px-4': tall })} />;`,
    'const PrimaryButton = () => null; const C = () => <PrimaryButton className="h-12" />;',
    'import { Button } from "other-library"; const C = () => <Button className="h-12" />;',
    `${imported} function C(PrimaryButton) { return <PrimaryButton className="h-12" />; }`,
    `${imported} const C = () => <button className="h-12 py-3" />;`,
    `${imported} const C = () => <PrimaryButton style={{ width: '100%', paddingInline: 12 }} />;`,
    `${imported} const classes = 'h-12'; function C() { const classes = 'w-full'; return <PrimaryButton className={classes} />; }`,
    `${imported} const map = { safe: 'w-full', other: 'h-12' }; const C = () => <PrimaryButton className={map.safe} />;`,
    'const buttonVariants = cva("h-11 py-2", { variants: { size: { sm: "h-9" } } });',
    `${imported} const C = () => <PrimaryButton className="[&>span]:text-xs [&>span]:py-1 [&+div]:h-4 [&~p]:min-h-2 [&[data-x]_svg]:size-3 [&::before]:h-1" />;`,
    `${imported} const C = () => <PrimaryButton asChild><a className="w-full"><span className="h-12 py-4" style={{ height: 48 }} /></a></PrimaryButton>;`,
    `${imported} const C = () => <PrimaryButton asChild={false}><a className="h-12" /></PrimaryButton>;`,
    `${imported} const C = () => <PrimaryButton><a className="h-12" /></PrimaryButton>;`,
  ],
  invalid: [
    ...[
      'h-12',
      'min-h-11',
      'max-h-screen',
      'size-8',
      'min-size-2',
      'max-size-12',
      'py-0',
      'p-2',
      'pt-0',
      'pb-1',
      'md:hover:!h-[50px]',
      'lg:min-h-12!',
      'h-(--height)',
      '[height:40px]',
      'md:![padding-block:0]',
      '[block-size:2rem]',
      '[&:hover]:h-12',
      'has-[>svg]:h-12',
      '[@media_(min-width:640px)]:h-12',
      '[&:nth-child(2n_+_1)]:h-12',
      '[&[data-state=open]]:py-2',
      '[.group_&]:min-h-11',
      '[&:has(>svg)]:h-10',
    ].map((token) =>
      invalid(`const C = () => <PrimaryButton className="${token}" />;`),
    ),
    {
      code: 'import { PrimaryButton as Action } from "~/components/ui/buttons/PrimaryButton"; const C = () => <Action className="h-12" />;',
      errors: [error],
    },
    {
      code: 'import * as Buttons from "~/components/ui/buttons"; const C = () => <Buttons.PrimaryButton className="py-3" />;',
      errors: [error],
    },
    {
      code: 'import * as UI from "~/components/ui/button"; const C = () => <UI.Button className="h-12" />;',
      errors: [error],
    },
    {
      code: 'import { Button as Base } from "~/components/ui/button"; const C = () => <Base className="min-h-11" />;',
      errors: [error],
    },
    {
      filename: '/project/frontend/app/components/ui/buttons/PrimaryButton.tsx',
      code: 'import { Button } from "../button"; const Wrapper = () => <Button className="min-h-11" />;',
      errors: [error],
    },
    {
      filename: '/project/frontend/app/components/ui/sidebar.tsx',
      code: 'import { PrimaryButton } from "./buttons"; const C = () => <PrimaryButton className="h-12" />;',
      errors: [error],
    },
    invalid(
      "const C = () => <PrimaryButton className={cn('w-full', active && 'md:!h-12', { 'py-1': compact })} />;",
      2,
    ),
    invalid(
      "const C = () => <PrimaryButton className={clsx(ok ? 'h-12' : 'py-1')} />;",
      2,
    ),
    invalid(
      "const classes = 'min-h-11'; const C = () => <PrimaryButton className={classes} />;",
    ),
    invalid(
      "const map = { compact: 'h-8', large: 'py-4' } as const; const C = () => <PrimaryButton className={map[size]} />;",
      2,
    ),
    invalid(
      "const map = { compact: cn('h-8'), large: 'w-full' }; const alias = map; const C = () => <PrimaryButton className={alias.compact} />;",
    ),
    invalid(
      "const C = () => <PrimaryButton className={`w-full ${active ? 'h-8' : 'px-2'}`} />;",
    ),
    invalid(
      'const C = () => <PrimaryButton style={{ height: 44, minHeight: 40, maxHeight: 48, padding: 4, paddingTop: 0, paddingBottom: 0, paddingBlock: 0, blockSize: 40 }} />;',
      8,
    ),
    invalid(
      'const styles = { minHeight: 44 }; const C = () => <PrimaryButton style={{ ...styles }} />;',
    ),
    invalid(
      'const props = { className: "h-12", style: { paddingBottom: 0 } }; const C = () => <PrimaryButton {...props} />;',
      2,
    ),
    invalid(
      'const styles = { small: { height: 32 }, large: { minHeight: 44 } }; const C = () => <PrimaryButton style={styles[size]} />;',
      2,
    ),
    invalid('const C = () => <PrimaryButton className="h-12 py-3" />;', 2),
    invalid(
      'const C = () => <PrimaryButton asChild><a className="h-12 py-4" style={{ height: 48 }} /></PrimaryButton>;',
      3,
    ),
    invalid(
      "const linkProps = { className: 'min-h-11' }; const C = () => <PrimaryButton asChild={true}>\n  <Link {...linkProps}>Go</Link>\n</PrimaryButton>;",
    ),
    {
      code: 'import { Button } from "~/components/ui/button"; const C = () => <Button asChild size="sm"><a className={cn("w-full", compact && "pb-0")} /></Button>;',
      errors: [error],
    },
  ],
});

const base = "import { Button } from '~/components/ui/button';";
const icon = "import { Undo2 } from 'lucide-react';";
const collapsed = (suggest: string) => ({
  messageId: 'collapsedText',
  data: { suggest },
});
const touchError = { messageId: 'iconTouch' };

tester.run('icon-only-button-size', iconOnlyButtonSize, {
  valid: [
    `${imported} ${icon} const C = () => <PrimaryButton size="icon-mobile" aria-label="Undo"><Undo2 /><span className="hidden sm:inline">Undo</span></PrimaryButton>;`,
    `${imported} ${icon} const C = () => <PrimaryButton size="icon-mobile-sm" aria-label="Undo"><Undo2 /><span className="hidden sm:inline">Undo</span></PrimaryButton>;`,
    `${imported} ${icon} const C = () => <PrimaryButton><Undo2 /><span className="sm:hidden">U</span><span className="hidden sm:inline">Undo</span></PrimaryButton>;`,
    `${imported} ${icon} const C = () => <PrimaryButton><Undo2 />Undo<span className="hidden sm:inline"> last pick</span></PrimaryButton>;`,
    `${imported} ${icon} const C = () => <PrimaryButton><Undo2 /><span className="hidden lg:inline">Undo</span></PrimaryButton>;`,
    `${imported} ${icon} const C = () => <PrimaryButton asChild><a><Undo2 /><span className="hidden sm:inline">Undo</span></a></PrimaryButton>;`,
    `${base} const C = () => <Button size="icon" touch aria-label="x" />;`,
    `${base} const C = () => <Button size="icon-sm" touch={false} aria-label="x" />;`,
    `${base} const C = () => <Button size="icon-xs" aria-label="x" />;`,
    `${imported} const C = () => <PrimaryButton size="icon" aria-label="x" />;`,
    `${icon} const Button = () => null; const C = () => <Button><Undo2 /><span className="hidden sm:inline">Undo</span></Button>;`,
  ],
  invalid: [
    {
      code: `${imported} ${icon} const C = () => <PrimaryButton><Undo2 /><span className="hidden sm:inline">Undo</span></PrimaryButton>;`,
      errors: [collapsed('icon-mobile')],
    },
    {
      code: `${imported} ${icon} const C = () => <PrimaryButton size="sm"><Undo2 /><span className="hidden sm:flex">Undo</span></PrimaryButton>;`,
      errors: [collapsed('icon-mobile-sm')],
    },
    {
      code: `${base} ${icon} const C = () => <Button variant="outline"><Undo2 />{' '}<span className="hidden sm:block">Undo</span></Button>;`,
      errors: [collapsed('icon-mobile')],
    },
    {
      code: `${base} const C = () => <Button size="icon" aria-label="x" />;`,
      errors: [touchError],
    },
    {
      code: `${base} const C = () => <Button size="icon-mobile-sm" aria-label="x" />;`,
      errors: [touchError],
    },
  ],
});
