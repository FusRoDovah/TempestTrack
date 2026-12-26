// The dialog that chooses a background, for one title or for the whole app. Everything is shown behind it at once.

import { call } from '../api.js';
import { attempt, button, chip, dialog, h, labelled, select, toast, toggle } from '../dom.js';
import { coloursOf, mainColour, titleLook } from '../look.js';
import { load, store } from '../store.js';

const START = { opacity: 0.55, blur: 8, dim: 0.35, fit: 'cover', position: 'center', colors: true, color: null };
const LARGEST = 2_000_000; // bytes; more than that would not reach the phone, see services/looks.py
const LONGEST = 2560; // pixels

/** A picture small enough for backups and for the phone, without the place and time a camera writes into it. */
async function shrink(file) {
  let picture;
  try {
    picture = await createImageBitmap(file);
  } catch {
    throw new Error('This file is not a picture that can be shown');
  }
  for (let side = LONGEST; side >= 640; side *= 0.75) {
    const scale = Math.min(1, side / Math.max(picture.width, picture.height));
    const canvas = h('canvas', { width: Math.max(1, Math.round(picture.width * scale)), height: Math.max(1, Math.round(picture.height * scale)) });
    canvas.getContext('2d').drawImage(picture, 0, 0, canvas.width, canvas.height);
    for (const quality of [0.9, 0.78]) {
      const address = canvas.toDataURL('image/webp', quality);
      if (address.length * 0.75 <= LARGEST) return address;
    }
  }
  throw new Error('This picture is too large');
}

/**
 * item: the title, or null for the whole app. look: the choice so far ({ own, shown } of a title, or that of the app).
 * credits: the people of the title. role: a character to start with. done: called with the new { own, shown }.
 */
export function chooseLook({ item = null, look = null, credits = null, role = null, done = () => {} }) {
  const before = item ? look?.shown ?? null : null;
  const start = item ? look?.own ?? look?.shown : look;
  const draft = { ...START, ...(start ?? {}), source: item ? start?.source ?? 'banner' : 'own' };
  if (role) Object.assign(draft, { source: 'character', url: role.image, name: role.name, color: null });
  delete draft.automatic;
  let picked = null; // a new own picture, as a data: address
  let src = null;
  let failed = false;
  let saved = false;
  let busy = false;
  let turn = 0;
  const sources = new Map(); // what the program answered for a banner or character
  const cast = () => (credits?.cast ?? []).filter((one) => one.image?.startsWith('https://'));

  const content = h('div', { class: 'stack wide-gap' });
  const end = h('div', { class: 'actions', style: 'flex-wrap: wrap; flex-shrink: 1; justify-content: flex-end' });
  const picker = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', onchange: async () => {
    const [file] = picker.files;
    picker.value = '';
    const address = file && await attempt(() => shrink(file));
    if (!address) return;
    picked = address;
    delete draft.file;
    change({ source: 'own', color: null });
  } });

  const ready = () => draft.source === 'off' || Boolean(src);
  const soft = () => Boolean(src?.startsWith('covers/')); // the cover in place of a banner, always blurred

  async function preview() {
    const mine = ++turn;
    failed = false;
    if (draft.source === 'off') src = null;
    else if (draft.source === 'own') src = picked ?? (draft.file ? `looks/${draft.file}` : null);
    else {
      const key = `${draft.source} ${draft.url ?? ''}`;
      if (draft.source === 'character' && !draft.url) src = null;
      else {
        if (!sources.has(key)) {
          src = null;
          draw();
          const found = await attempt(() => call('preview_look', { title_id: item.id, look: value() }));
          if (found) sources.set(key, found.src);
        }
        if (mine !== turn) return;
        src = sources.get(key) ?? null;
        failed = !src;
      }
    }
    draw();
    paint();
  }

  /** What is saved. The page only sends what belongs to the chosen source. */
  function value() {
    const { source, opacity, blur, dim, fit, position, colors, color } = draft;
    return { source, opacity, blur, dim, fit, position, colors, color,
      ...(source === 'character' ? { url: draft.url, name: draft.name } : {}), ...(source === 'own' && draft.file ? { file: draft.file } : {}) };
  }
  const paint = () => titleLook(src ? { ...draft, src, blur: soft() ? Math.max(24, draft.blur) : draft.blur } : null);
  function change(values) {
    Object.assign(draft, values);
    preview();
  }

  function slider(text, key, most, show) {
    const shown = h('span', { class: 'mono accent' });
    const write = () => { shown.textContent = show(draft[key]); };
    write();
    return h('label', { class: 'labelled' }, h('span', { class: 'head' }, text, shown),
      h('input', { type: 'range', min: '0', max: String(most), value: Math.round(draft[key] * (most === 100 ? 100 : 1)), 'aria-label': text,
        oninput: (event) => { draft[key] = Number(event.target.value) / (most === 100 ? 100 : 1); write(); paint(); } }));
  }

  function characters() {
    const list = cast();
    if (!list.length) {
      if (!credits) return h('p', { class: 'small soft' }, 'Looking for the characters…');
      const missing = ['anime', 'manga'].includes(item.kind) && !store.account;
      return h('p', { class: 'small soft' }, missing ? 'Kitsu has no pictures of the characters of this title. AniList often does: ' : 'No service has pictures of the characters of this title.',
        missing && h('a', { class: 'link', href: '#/providers', onclick: () => box.close() }, 'connect your account'), missing && ', or use a picture of your own.');
    }
    return h('div', { class: 'faces' }, list.map((one) => h('button', { type: 'button', class: 'face-pick', 'aria-pressed': String(draft.url === one.image), title: one.name,
      onclick: () => change({ url: one.image, name: one.name, color: null }) },
    h('span', { class: 'cover face' }, h('img', { src: one.image, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' })), h('span', { class: 'small one-line' }, one.name))));
  }

  const swatches = h('div', { class: 'chips' });
  async function drawSwatches() {
    const address = src;
    const colours = address && draft.colors ? await coloursOf(address) : [];
    if (address !== src) return;
    const now = draft.color ?? mainColour(colours);
    swatches.replaceChildren(...(draft.colors ? colours : []).map((colour) => h('button', { type: 'button', class: 'swatch', style: `background: ${colour}`, title: `Use ${colour}`, 'aria-label': `Use the color ${colour}`,
      'aria-pressed': String(colour === now), onclick: () => { draft.color = colour; paint(); drawSwatches(); } })));
  }

  function draw() {
    const source = (name, text) => chip(text, draft.source === name, () => change({ source: name, color: null }));
    const percent = (part) => `${Math.round(part * 100)}%`;
    content.replaceChildren(...[
      item && h('div', { class: 'chips' }, source('banner', 'Banner'), source('character', 'Character'), source('own', 'Own picture'), source('off', 'None')),
      draft.source === 'character' && characters(),
      draft.source === 'own' && h('div', { class: 'row tight' }, h('span', { class: 'grow small soft' }, src ? 'TempestTrack keeps its own copy of the picture.' : 'A JPG, PNG or WebP picture of yours.'),
        button(src ? 'Another picture…' : 'Choose picture…', () => picker.click(), { style: src ? 'small' : 'primary', symbol: 'upload' })),
      draft.source === 'banner' && soft() && h('p', { class: 'small soft' }, 'This title has no banner, so its cover is shown blurred.'),
      failed && h('p', { class: 'small bad', role: 'alert' }, 'This picture could not be loaded.'),
      src && h('div', { class: 'grid-2' }, slider('Visibility', 'opacity', 100, percent), slider('Darkening', 'dim', 100, percent), slider('Blur', 'blur', 40, (part) => `${part} px`),
        h('div', { class: 'grid-2 keep' }, labelled('Keep in view', select([['center', 'Center'], ['top', 'Top'], ['bottom', 'Bottom'], ['left', 'Left'], ['right', 'Right']], draft.position, (position) => { draft.position = position; paint(); })),
          labelled('Size', select([['cover', 'Fill'], ['contain', 'Whole']], draft.fit, (fit) => { draft.fit = fit; paint(); })))),
      src && toggle('Colors from the picture', 'Buttons and highlights match it', draft.colors, (on) => { draft.colors = on; paint(); drawSwatches(); }),
      src && swatches].filter(Boolean));
    if (src) drawSwatches();
    end.replaceChildren(...[
      item && look?.own && button('Back to default', () => save(null)),
      !item && look && button('Remove', () => save(null), { style: 'danger' }),
      item && src && button('Use for the whole app', saveForApp, { symbol: 'palette' }),
      button('Save', () => save(value()), { style: 'primary', disabled: !ready() || busy })].filter(Boolean));
  }

  const data = () => (draft.source === 'own' && picked ? { data: picked.slice(picked.indexOf(',') + 1) } : {});
  async function work(run) {
    if (busy) return undefined;
    busy = true;
    const answer = await attempt(async () => ({ found: await run() }));
    busy = false;
    return answer;
  }
  async function save(choice) {
    const answer = await work(() => (item ? call('set_look', { title_id: item.id, look: choice, ...(choice ? data() : {}) }) : call('set_app_look', { look: choice, ...(choice ? data() : {}) })));
    if (!answer) return;
    if (!item) await load();
    saved = true;
    box.close();
    titleLook(item ? answer.found.shown : null);
    done(answer.found);
  }
  async function saveForApp() {
    if (!await work(() => call('set_app_look', { look: value(), title_id: item.id, ...data() }))) return;
    await load();
    toast('This is the background of the whole app now. Change it in the settings.');
  }

  const box = dialog(item ? 'Background of this title' : 'Background of the app', () => ({ content, end }), { closed: () => { turn++; if (!saved) titleLook(before); } });
  box.classList.add('beside');
  preview();
  if (item && !credits) {
    call('credits', { title_id: item.id }).catch(() => null).then((found) => { credits = found ?? { cast: [] }; if (box.open && draft.source === 'character') draw(); });
  }
}
