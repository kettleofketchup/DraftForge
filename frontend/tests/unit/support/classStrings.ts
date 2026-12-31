import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import ts from 'typescript';

import { utilityOf } from '../../../eslint-rules/colors.js';

const APP_DIR = fileURLToPath(new URL('../../../app/', import.meta.url));

/** A string in a source file, read as a list of classes. */
export type ClassString = {
  /** With the text of the template literals around it. */
  classes: string;
  own: string;
  /** One outcome of `a ? b : c` or `a && b`. */
  conditional: boolean;
};

/**
 * Class strings in a source. A string nested in a template literal is joined to
 * the text around it, but not to its siblings: they are branches of a condition.
 */
export function classStrings(source: string): ClassString[] {
  const found: ClassString[] = [];
  const visit = (node: ts.Node, around: string, conditional: boolean): void => {
    const add = (own: string) =>
      found.push({ classes: `${around} ${own}`.trim(), own, conditional });
    if (ts.isStringLiteralLike(node)) {
      add(node.text);
    } else if (ts.isTemplateExpression(node)) {
      const text = [
        node.head.text,
        ...node.templateSpans.map((s) => s.literal.text),
      ].join(' ');
      add(text);
      for (const span of node.templateSpans)
        visit(span.expression, `${around} ${text}`, false);
    } else if (ts.isConditionalExpression(node)) {
      visit(node.condition, around, false);
      visit(node.whenTrue, around, true);
      visit(node.whenFalse, around, true);
    } else if (ts.isBinaryExpression(node)) {
      visit(node.left, around, false);
      visit(node.right, around, true);
    } else {
      const keeps = conditional && ts.isParenthesizedExpression(node);
      ts.forEachChild(node, (child) => visit(child, around, keeps));
    }
  };
  visit(parse(source), '', false);
  return found;
}

/** Each class string, plus everything one `cn()` call joins. */
export function joinedClasses(source: string): string[] {
  const found = classStrings(source).map(({ classes }) => classes);
  const visit = (node: ts.Node): void => {
    if (ts.isCallExpression(node) && node.expression.getText() === 'cn')
      found.push(
        classStrings(node.getText())
          .map(({ own }) => own)
          .join(' '),
      );
    ts.forEachChild(node, visit);
  };
  visit(parse(source));
  return found;
}

const parse = (source: string) =>
  ts.createSourceFile('x.tsx', source, ts.ScriptTarget.Latest, true);

/** A class split into its variants, `hover:`, and its utility. */
export function splitClass(name: string): { variant: string; utility: string } {
  const utility = utilityOf(name);
  return {
    variant: name.slice(0, name.length - utility.length),
    utility: utility.replace(/^!|!$/g, ''),
  };
}

/** The sources of the app, without its tests. */
export function appSources(): { file: string; source: string }[] {
  return readdirSync(APP_DIR, { recursive: true, encoding: 'utf8' })
    .map((file) => file.replaceAll('\\', '/'))
    .filter((f) => /\.tsx?$/.test(f) && !/__tests__|\.test\./.test(f))
    .map((file) => ({
      file,
      source: readFileSync(`${APP_DIR}${file}`, 'utf8'),
    }));
}
