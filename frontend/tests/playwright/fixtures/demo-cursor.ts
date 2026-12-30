import { expect, type Locator, type Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

const FINAL_VIDEO_DIR = '../docs/assets/videos';

/** Inject a visible cursor dot that follows mouse events. */
export function cursorInitScript(): void {
  function setup() {
    if (document.getElementById('demo-cursor')) return;
    const el = document.createElement('div');
    el.id = 'demo-cursor';
    el.style.cssText = [
      'position:fixed',
      'width:20px',
      'height:20px',
      'border-radius:50%',
      'background:rgba(239,68,68,0.55)',
      'border:2px solid white',
      'box-shadow:0 0 6px rgba(0,0,0,0.4)',
      'pointer-events:none',
      'z-index:999999',
      'transform:translate(-50%,-50%)',
      'left:-40px',
      'top:-40px',
    ].join(';');
    document.body.appendChild(el);
    document.addEventListener('mousemove', (e) => {
      el.style.left = e.clientX + 'px';
      el.style.top = e.clientY + 'px';
    });
  }
  if (document.body) setup();
  else document.addEventListener('DOMContentLoaded', setup);
}

/** Ease the cursor to the centre of a locator in page JS, bypassing slowMo. */
export async function moveTo(
  page: Page,
  locator: Locator,
  durationMs = 500,
): Promise<void> {
  const box = await locator.boundingBox();
  if (!box) return;
  const tx = box.x + box.width / 2;
  const ty = box.y + box.height / 2;
  await page.evaluate(
    ({ tx, ty, ms }) => {
      return new Promise<void>((resolve) => {
        const cursor = document.getElementById('demo-cursor');
        if (!cursor) {
          resolve();
          return;
        }
        const fromX = parseFloat(cursor.style.left) || 400;
        const fromY = parseFloat(cursor.style.top) || 400;
        const steps = Math.max(12, Math.round(ms / 16));
        let i = 0;
        const tick = () => {
          i++;
          const t = i / steps;
          const ease = t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t;
          cursor.style.left = fromX + (tx - fromX) * ease + 'px';
          cursor.style.top = fromY + (ty - fromY) * ease + 'px';
          if (i < steps) requestAnimationFrame(tick);
          else resolve();
        };
        requestAnimationFrame(tick);
      });
    },
    { tx, ty, ms: durationMs },
  );
  await page.mouse.move(tx, ty);
}

export async function demoClick(
  page: Page,
  locator: Locator,
  moveMs = 500,
): Promise<void> {
  await moveTo(page, locator, moveMs);
  await page.waitForTimeout(120);
  await locator.click();
}

/** Visible typing for text inputs. */
export async function demoType(
  page: Page,
  locator: Locator,
  text: string,
  delayMs = 50,
): Promise<void> {
  await moveTo(page, locator);
  await locator.click();
  await locator.pressSequentially(text, { delay: delayMs });
}

/** Set a date/time input in one go, then hold so the value can be read. */
export async function demoFill(
  page: Page,
  locator: Locator,
  value: string,
  pauseMs = 1000,
): Promise<void> {
  await moveTo(page, locator);
  await locator.fill(value);
  await expect(locator).toHaveValue(value);
  await page.waitForTimeout(pauseMs);
}

async function scrollElement(
  page: Page,
  deltaY: number,
  durationMs: number,
  inDialog: boolean,
): Promise<void> {
  await page.evaluate(
    ({ dy, ms, inDialog }) => {
      return new Promise<void>((resolve) => {
        let el: Element | null;
        if (inDialog) {
          const dialog = document.querySelector('[role="dialog"]');
          el =
            dialog?.querySelector('[data-slot="scroll-area-viewport"]') ||
            dialog?.querySelector('[data-radix-scroll-area-viewport]') ||
            dialog;
        } else {
          const root = document.getElementById('outlet_root');
          el =
            root?.querySelector('[data-radix-scroll-area-viewport]') ||
            document.scrollingElement ||
            document.documentElement;
        }
        if (!el) {
          resolve();
          return;
        }
        const target = el as HTMLElement;
        const start = target.scrollTop;
        const steps = Math.max(1, Math.round(ms / 16));
        let i = 0;
        const tick = () => {
          i++;
          const t = i / steps;
          const ease = t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t;
          target.scrollTop = start + dy * ease;
          if (i < steps) requestAnimationFrame(tick);
          else resolve();
        };
        requestAnimationFrame(tick);
      });
    },
    { dy: deltaY, ms: durationMs, inDialog },
  );
  await page.waitForTimeout(durationMs + 100);
}

export async function smoothScroll(
  page: Page,
  deltaY: number,
  durationMs: number,
): Promise<void> {
  await scrollElement(page, deltaY, durationMs, false);
}

export async function smoothScrollDialog(
  page: Page,
  deltaY: number,
  durationMs: number,
): Promise<void> {
  await scrollElement(page, deltaY, durationMs, true);
}

/** `YYYY-MM-DDTHH:mm` in UTC, for a `datetime-local` input. */
export function utcLocalInput(date: Date): string {
  return date.toISOString().slice(0, 16);
}

/** Copy a recording outside Playwright's outputDir, which is cleaned per run. */
export function saveDemoVideo(srcPath: string, name: string): void {
  const finalDir = path.resolve(process.cwd(), FINAL_VIDEO_DIR);
  fs.mkdirSync(finalDir, { recursive: true });
  const dest = path.join(finalDir, name);
  fs.copyFileSync(srcPath, dest);
  console.log(`Video saved: ${dest}`);
}

/** Trim metadata in the shape `scripts/demo.py` `load_trim_metadata` reads. */
export function writeDemoMetadata(
  file: string,
  entries: Record<string, { video: string; trim_start_seconds: number }>,
): void {
  const lines = ['# Auto-generated by a season demo'];
  for (const [key, { video, trim_start_seconds }] of Object.entries(entries)) {
    lines.push(
      `${key}:`,
      `  video: ${video}`,
      `  trim_start_seconds: ${trim_start_seconds.toFixed(2)}`,
    );
  }
  lines.push(`recorded_at: ${new Date().toISOString()}`, '');
  const target = path.resolve(process.cwd(), file);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, lines.join('\n'));
}
