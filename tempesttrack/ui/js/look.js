// The picture behind the page and the colours taken from it: of the open title, or else of the whole app.

import { call } from './api.js';
import { h } from './dom.js';
import { store } from './store.js';

const COLOURS = ['--accent', '--on-accent', '--accent-text', '--violet', '--violet-text', '--active', '--on-active'];
const palettes = new Map(); // address of a picture -> its main colours
let app = null;
let title = null;
let turn = 0;
let known = 'null'; // the setting that `app` belongs to

/** The background of the open title. null: it has none, so the one of the app is shown. */
export function titleLook(look) {
  title = look;
  return drawLook();
}

/** Ask for the background of the app if its setting has changed. */
export async function appLook() {
  const wanted = JSON.stringify(store.settings.app_look ?? null);
  if (wanted === known) return;
  known = wanted;
  app = wanted === 'null' ? null : await call('app_look').catch(() => null);
  drawLook();
}

const strong = (hex) => {
  const parts = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));
  return Math.max(...parts) - Math.min(...parts) > 60;
};
/** The colour used when the user has not picked one: the most striking one that is not nearly grey. */
export const mainColour = (colours) => colours.find(strong) ?? colours[0] ?? null;

/** The main colours of a picture of this program, most striking first. */
export async function coloursOf(src) {
  if (!palettes.has(src)) {
    const picture = new Image();
    picture.src = src;
    try {
      await picture.decode();
    } catch {
      return [];
    }
    if (palettes.size > 30) palettes.clear();
    palettes.set(src, window.TempestTheme.colorsFromImage(picture, 6));
  }
  return palettes.get(src);
}

/** Show what belongs to the open page. Also after a change of the theme, because the colours depend on it. */
export async function drawLook() {
  const mine = ++turn;
  const look = title ?? app;
  const host = document.getElementById('backdrop');
  const root = document.documentElement;
  if (!look) {
    host.replaceChildren();
    delete root.dataset.backdrop;
    tint(null);
    return;
  }
  const old = host.querySelector('img');
  if (old?.getAttribute('src') === look.src) {
    // Only its settings changed. The picture stays, so that nothing flickers while a slider moves.
    const next = window.TempestTheme.showBackdrop(h('div'), look.src, look);
    old.style.cssText = next.querySelector('img').style.cssText;
    host.querySelector('.t-backdrop-dim').style.cssText = next.querySelector('.t-backdrop-dim').style.cssText;
  } else {
    window.TempestTheme.showBackdrop(host, look.src, look);
  }
  root.dataset.backdrop = 'on';
  const colour = look.colors ? look.color ?? mainColour(await coloursOf(look.src)) : null;
  if (mine === turn) tint(colour);
}

/** A colour variable of the current theme as #RRGGBB. */
function current(name) {
  const probe = h('span', { style: `color: var(${name})` });
  document.body.append(probe);
  const [r, g, b] = getComputedStyle(probe).color.match(/[\d.]+/g).map(Number);
  probe.remove();
  return hex([r, g, b]);
}
const hex = (parts) => `#${parts.map((part) => Math.round(part).toString(16).padStart(2, '0')).join('').toUpperCase()}`;
const mix = (one, other, share) => hex([1, 3, 5].map((at) => parseInt(one.slice(at, at + 2), 16) * (1 - share) + parseInt(other.slice(at, at + 2), 16) * share));

/** Accent colours of the page from one colour of the picture, or those of the theme again (null). */
function tint(colour) {
  const style = document.documentElement.style;
  for (const name of COLOURS) style.removeProperty(name);
  if (!colour) return;
  const { contrast } = window.TempestTheme;
  const base = current('--base');
  const card = current('--card');
  const behind = [base, card, current('--low'), current('--high')]; // where small coloured text can stand
  const text = current('--text');
  const light = contrast(base, '#000000') > contrast(base, '#FFFFFF');
  const { colors } = window.TempestTheme.tint({ mode: light ? 'light' : 'dark', colors: { background: base, surface: card } }, colour);
  const readable = (wanted) => {
    for (let share = 0; share < 1; share += 0.05) {
      const found = mix(wanted, light ? '#000000' : '#FFFFFF', share);
      if (behind.every((one) => contrast(found, one) >= 4.5)) return found;
    }
    return text;
  };
  let active = card;
  for (let share = 0.34; share > 0; share -= 0.04) {
    active = mix(card, colors.primary, share);
    if (contrast(text, active) >= 4.5) break;
  }
  const values = [colors.primary, colors.onPrimary, readable(colors.primary), colors.secondary, readable(colors.secondary), active, text];
  COLOURS.forEach((name, at) => style.setProperty(name, values[at]));
}
