import path from 'node:path';

const STYLE_SIZE =
  /^(?:(?:min|max)?Height|height|(?:min|max)?BlockSize|blockSize|padding(?:Top|Bottom|Block(?:Start|End)?)?|(?:min-|max-)?(?:height|block-size)|padding-(?:top|bottom|block(?:-start|-end)?))$/;
const CSS_SIZE =
  /^(?:(?:min-|max-)?(?:height|block-size)|padding(?:-top|-bottom|-block(?:-start|-end)?)?)$/;

function unwrap(node) {
  while (
    node &&
    [
      'TSAsExpression',
      'TSSatisfiesExpression',
      'TSNonNullExpression',
      'ChainExpression',
    ].includes(node.type)
  )
    node = node.expression;
  return node;
}

function keyOf(node, computed = false) {
  if (node?.type === 'Literal') return String(node.value);
  if (!computed && ['Identifier', 'JSXIdentifier'].includes(node?.type))
    return node.name;
  return null;
}

// `[&_svg]`, `[&>span]`, `[&+x]`, `[&::before]`: the selector leaves the button.
function targetsOther(variant) {
  if (!variant.startsWith('[&') || !variant.endsWith(']')) return false;
  const selector = variant.slice(2, -1);
  let depth = 0;
  for (let i = 0; i < selector.length; i++) {
    const ch = selector[i];
    if (ch === '[' || ch === '(') depth++;
    else if (ch === ']' || ch === ')') depth--;
    else if (
      depth === 0 &&
      ('_>+~'.includes(ch) || selector.startsWith('::', i))
    )
      return true;
  }
  return false;
}

function sizeOverride(token) {
  let depth = 0;
  let start = 0;
  const variants = [];
  for (let i = 0; i < token.length; i++) {
    if (token[i] === '[' || token[i] === '(') depth++;
    else if (token[i] === ']' || token[i] === ')') depth--;
    else if (token[i] === ':' && depth === 0) {
      variants.push(token.slice(start, i));
      start = i + 1;
    }
  }
  // Descendants and pseudo-elements have their own sizing contract.
  if (
    variants.some(
      (v) =>
        /^(?:before|after|first-letter|first-line|marker|placeholder|\*|\*\*)$/.test(
          v,
        ) || targetsOther(v),
    )
  )
    return false;
  const utility = token.slice(start).replace(/^!|!$/g, '');
  if (/^(?:(?:min-|max-)?(?:h|size)|p[ytb]?)-.+$/.test(utility)) return true;
  const property = /^\[([^:]+):/.exec(utility)?.[1];
  return property !== undefined && CSS_SIZE.test(property);
}

function importKind(source, filename) {
  let module = source
    .replace(/\.(?:[cm]?[jt]sx?)$/, '')
    .replace(/\/index$/, '');
  if (module.startsWith('.'))
    module = path.resolve(path.dirname(filename), module).replaceAll('\\', '/');
  if (/^(?:~\/components\/ui|.*\/app\/components\/ui)\/button$/.test(module))
    return 'base';
  if (
    /^(?:~\/components\/ui|.*\/app\/components\/ui)\/buttons(?:\/.*)?$/.test(
      module,
    )
  )
    return 'brand';
  return null;
}

function buttonMatcher(context) {
  const { sourceCode } = context;
  function variable(node) {
    for (let scope = sourceCode.getScope(node); scope; scope = scope.upper) {
      const found = scope.set.get(node.name);
      if (found) return found;
    }
    return null;
  }
  function initializer(node) {
    const definition = variable(node)?.defs[0];
    return definition?.type === 'Variable' &&
      definition.parent.kind === 'const' &&
      definition.node.id.type === 'Identifier'
      ? definition.node.init
      : null;
  }
  function isButton(name) {
    const namespace = name.type === 'JSXMemberExpression';
    const root = namespace ? name.object : name;
    if (root.type !== 'JSXIdentifier') return null;
    const definition = variable(root)?.defs[0];
    if (definition?.type !== 'ImportBinding') return null;
    const kind = importKind(definition.parent.source.value, context.filename);
    if (!kind) return null;
    const specifier = definition.node;
    if (namespace) {
      if (specifier.type !== 'ImportNamespaceSpecifier') return null;
      return (
        kind === 'base'
          ? name.property.name === 'Button'
          : /Button$/.test(name.property.name)
      )
        ? kind
        : null;
    }
    if (specifier.type === 'ImportSpecifier') {
      const imported = keyOf(specifier.imported);
      return (
        kind === 'base' ? imported === 'Button' : /Button$/.test(imported)
      )
        ? kind
        : null;
    }
    return specifier.type === 'ImportDefaultSpecifier' &&
      kind === 'brand' &&
      /Button(?:\.[jt]sx?)?$/.test(definition.parent.source.value)
      ? kind
      : null;
  }
  return { initializer, isButton };
}

export const noButtonSizeOverride = {
  meta: {
    type: 'problem',
    docs: { description: 'Keep button dimensions in the shared size variants' },
    messages: {
      override:
        'Button size override "{{value}}" bypasses the shared size variants. Use the size prop; special controls need a documented line-level exception.',
    },
    schema: [],
  },
  create(context) {
    const { initializer, isButton } = buttonMatcher(context);
    function resolve(node, seen = new Set()) {
      const n = unwrap(node);
      if (!n || seen.has(n)) return [];
      const next = new Set(seen).add(n);
      if (n.type === 'Identifier') return resolve(initializer(n), next);
      if (n.type === 'ConditionalExpression')
        return [...resolve(n.consequent, next), ...resolve(n.alternate, next)];
      if (n.type === 'LogicalExpression')
        return [
          ...(n.operator === '&&' ? [] : resolve(n.left, next)),
          ...resolve(n.right, next),
        ];
      if (n.type === 'MemberExpression') {
        const key = keyOf(n.property, n.computed);
        return resolve(n.object, next).flatMap((object) => {
          if (object.type === 'ObjectExpression')
            return object.properties.flatMap((p) => {
              if (p.type === 'SpreadElement')
                return resolve(
                  {
                    type: 'MemberExpression',
                    object: p.argument,
                    property: n.property,
                    computed: n.computed,
                  },
                  new Set(next).add(object),
                );
              return key === null || keyOf(p.key, p.computed) === key
                ? resolve(p.value, next)
                : [];
            });
          if (object.type === 'ArrayExpression')
            return key === null
              ? object.elements.flatMap((e) => resolve(e, next))
              : resolve(object.elements[Number(key)], next);
          return [];
        });
      }
      return [n];
    }
    function checkClasses(node, report, seen = new Set()) {
      for (const n of resolve(node)) {
        if (seen.has(n)) continue;
        const next = new Set(seen).add(n);
        if (n.type === 'Literal' && typeof n.value === 'string') {
          for (const token of n.value.split(/\s+/))
            if (sizeOverride(token)) report(token);
        } else if (n.type === 'TemplateLiteral') {
          for (const q of n.quasis)
            checkClasses(
              { type: 'Literal', value: q.value.cooked ?? q.value.raw },
              report,
              next,
            );
          n.expressions.forEach((e) => checkClasses(e, report, next));
        } else if (n.type === 'ArrayExpression') {
          n.elements.forEach((e) => checkClasses(e, report, next));
        } else if (n.type === 'SpreadElement')
          checkClasses(n.argument, report, next);
        else if (n.type === 'ObjectExpression') {
          for (const p of n.properties) {
            if (p.type === 'SpreadElement')
              checkClasses(p.argument, report, next);
            else {
              const key = keyOf(p.key, p.computed);
              if (key !== null)
                checkClasses({ type: 'Literal', value: key }, report, next);
            }
          }
        } else if (n.type === 'BinaryExpression' && n.operator === '+') {
          checkClasses(n.left, report, next);
          checkClasses(n.right, report, next);
        } else if (
          n.type === 'CallExpression' &&
          ['cn', 'clsx', 'classnames'].includes(n.callee.name)
        ) {
          n.arguments.forEach((a) => checkClasses(a, report, next));
        }
      }
    }
    function checkObject(node, mode, report, seen = new Set()) {
      for (const n of resolve(node)) {
        if (n.type !== 'ObjectExpression' || seen.has(n)) continue;
        const next = new Set(seen).add(n);
        for (const p of n.properties) {
          if (p.type === 'SpreadElement')
            checkObject(p.argument, mode, report, next);
          else {
            const key = keyOf(p.key, p.computed);
            if (mode === 'style' && STYLE_SIZE.test(key)) report(key);
            else if (mode === 'props' && key === 'className')
              checkClasses(p.value, report);
            else if (mode === 'props' && key === 'style')
              checkObject(p.value, 'style', report, next);
          }
        }
      }
    }
    function asChild(node) {
      return node.attributes.some(
        (attr) =>
          attr.type === 'JSXAttribute' &&
          keyOf(attr.name) === 'asChild' &&
          (attr.value === null ||
            (attr.value.type === 'JSXExpressionContainer' &&
              attr.value.expression.type === 'Literal' &&
              attr.value.expression.value === true)),
      );
    }
    function checkAttributes(node) {
      for (const attr of node.attributes) {
        const reported = new Set();
        const report = (value) => {
          if (reported.has(value)) return;
          reported.add(value);
          context.report({
            node: attr,
            messageId: 'override',
            data: { value },
          });
        };
        if (attr.type === 'JSXSpreadAttribute')
          checkObject(attr.argument, 'props', report);
        else {
          const key = keyOf(attr.name);
          const value =
            attr.value?.type === 'JSXExpressionContainer'
              ? attr.value.expression
              : attr.value;
          if (key === 'className') checkClasses(value, report);
          else if (key === 'style') checkObject(value, 'style', report);
        }
      }
    }
    return {
      JSXOpeningElement(node) {
        if (!isButton(node.name)) return;
        checkAttributes(node);
        if (!asChild(node)) return;
        const children = node.parent.children.filter(
          (c) => c.type === 'JSXElement',
        );
        if (children.length === 1) checkAttributes(children[0].openingElement);
      },
    };
  },
};

const TEXT_SIZES = new Set([
  'xs',
  'sm',
  'default',
  'lg',
  'content',
  'content-sm',
]);
const TOUCH_ICON_SIZES = new Set([
  'icon',
  'icon-sm',
  'icon-mobile',
  'icon-mobile-sm',
]);
const SM_REVEAL = /^sm:(?:inline|inline-flex|block|flex)$/;

function attribute(node, name) {
  return node.attributes.find(
    (a) => a.type === 'JSXAttribute' && keyOf(a.name) === name,
  );
}

function literalValue(attr) {
  if (!attr) return undefined;
  if (attr.value === null) return true;
  const v =
    attr.value.type === 'JSXExpressionContainer'
      ? attr.value.expression
      : attr.value;
  if (v.type === 'Literal') return v.value;
  if (v.type === 'TemplateLiteral' && v.expressions.length === 0)
    return v.quasis[0].value.cooked;
  return null;
}

function classTokens(element) {
  const value = literalValue(attribute(element.openingElement, 'className'));
  return typeof value === 'string' ? value.split(/\s+/) : [];
}

function hidesBelowSm(element) {
  const tokens = classTokens(element);
  return tokens.includes('hidden') && tokens.some((t) => SM_REVEAL.test(t));
}

// Text still shown below sm: bare text, expressions, or a lowercase element
// that is not itself hidden there.
function labelBelowSm(child) {
  if (child.type === 'JSXText') return child.value.trim() !== '';
  if (child.type === 'JSXExpressionContainer') {
    const e = child.expression;
    if (e.type === 'JSXEmptyExpression') return false;
    return !(e.type === 'Literal' && String(e.value).trim() === '');
  }
  if (child.type !== 'JSXElement') return false;
  const name = child.openingElement.name;
  if (name.type !== 'JSXIdentifier' || !/^[a-z]/.test(name.name)) return false;
  return !classTokens(child).includes('hidden');
}

export const iconOnlyButtonSize = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Size buttons that are icon-only on phones as icon buttons with a touch target',
    },
    messages: {
      collapsedText:
        'The label is hidden below sm, so this button is icon-only on phones but keeps a text size. Use size="{{suggest}}".',
      iconTouch:
        'Icon Button without touch sizing renders below the 44px phone target used by brand buttons. Add `touch`, or `touch={false}` for a dense control.',
    },
    schema: [],
  },
  create(context) {
    const { isButton } = buttonMatcher(context);
    return {
      JSXOpeningElement(node) {
        const kind = isButton(node.name);
        if (!kind || attribute(node, 'asChild')) return;
        const sizeAttr = attribute(node, 'size');
        const size = sizeAttr ? literalValue(sizeAttr) : 'default';
        const children = node.parent.children;
        if (
          typeof size === 'string' &&
          TEXT_SIZES.has(size) &&
          children.some((c) => c.type === 'JSXElement' && hidesBelowSm(c)) &&
          !children.some(labelBelowSm)
        )
          context.report({
            node,
            messageId: 'collapsedText',
            data: {
              suggest: ['xs', 'sm', 'content-sm'].includes(size)
                ? 'icon-mobile-sm'
                : 'icon-mobile',
            },
          });
        if (
          kind === 'base' &&
          TOUCH_ICON_SIZES.has(size) &&
          !attribute(node, 'touch')
        )
          context.report({ node: sizeAttr, messageId: 'iconTouch' });
      },
    };
  },
};
