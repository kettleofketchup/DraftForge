import { ORG_THEMES_COOKIE, ORG_THEMES_OFF, THEME_COOKIE } from './cookies';
import { DEFAULT_THEME_ID, THEMES } from './registry';

/**
 * Inline script that applies the viewer's cookies to the server's HTML before the body is parsed.
 * Follows `resolveTheme`; `firstPaintCases.ts` holds both to the same answers. A failure leaves the HTML as it is.
 */
export function themeHeadScript(
  ids: readonly string[] = THEMES.map(({ id }) => id),
  fallback: string = DEFAULT_THEME_ID,
): string {
  return [
    '(function(){try{',
    'var h=document.documentElement,c=document.cookie.split(/; */),',
    'g=function(n){for(var i=0;i!==c.length;i++)if(c[i].indexOf(n+"=")===0)return c[i].slice(n.length+1)},',
    `t=g("${THEME_COOKIE}");`,
    'if(h.hasAttribute("data-org-theme")){',
    `if(g("${ORG_THEMES_COOKIE}")!=="${ORG_THEMES_OFF}")return;`,
    'h.removeAttribute("data-org-theme");h.removeAttribute("style")}',
    `h.setAttribute("data-theme",${JSON.stringify(ids)}.indexOf(t)===-1?${JSON.stringify(fallback)}:t)`,
    '}catch(e){}})()',
  ].join('');
}
