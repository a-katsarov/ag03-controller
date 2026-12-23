// Основните контроли. Всяка връща {el, update()}: update() чете стойността през get() и
// обновява DOM само при промяна. Промяната от потребителя минава през set(value, final).
//
// Поведение (общо за всички стойности):
//   • полето за стойност се пише: Enter (или Tab/излизане) прилага, Esc отказва;
//     стрелки ↑/↓ – стъпка, Shift или PageUp/PageDown – голяма стъпка;
//   • колелцето над плъзгач или поле – една стъпка;
//   • плъзгачът праща междинни стойности (final = false) и крайна (final = true).
//
// Класовете (slider-row, value-field, stepper, toggle, hw-toggle, segmented, indicator …)
// са единствената връзка с оформлението в styles/.

import { h, s, setAttr, setText, nextId } from '../dom.js';
import { t } from '../i18n.js';
import { snapPos, stepWithDetent, zonePos } from '../detent.js';

const WHEEL_NOTCH = 50;

/** Колелцето: една стъпка на „щрака“, малките стъпки на тъчпада се натрупват. */
export function wheelStepper() {
  let acc = 0;
  let last = 0;
  return (e) => {
    const dy = e.deltaMode === 0 ? e.deltaY : e.deltaY * 40;
    if (e.timeStamp - last > 400) acc = 0;
    last = e.timeStamp;
    if (Math.abs(dy) >= WHEEL_NOTCH) {
      acc = 0;
      return dy < 0 ? 1 : -1;
    }
    acc += dy;
    if (Math.abs(acc) >= WHEEL_NOTCH) {
      const dir = acc < 0 ? 1 : -1;
      acc = 0;
      return dir;
    }
    return 0;
  };
}

/**
 * Поле за стойност, което се пише. detent – стрелките и колелцето спират на тази стойност
 * (вж. detent.js); въведеното с клавиатурата не се прихваща.
 */
export function valueField({ scale, get, set, label, disabled = () => false, className = '', title, detent, onStep }) {
  const input = h('input', {
    type: 'text', class: `value-field ${className}`.trim(), 'aria-label': label, title,
    spellcheck: 'false', autocomplete: 'off', inputmode: 'decimal',
  });
  let shown = '';
  let dirty = false;
  const wheel = wheelStepper();

  const show = () => {
    const v = get();
    shown = v === undefined || v === null ? '—' : scale.format(v);
    if (input.value !== shown) input.value = shown;
    dirty = false;
    input.removeAttribute('aria-invalid');
  };
  const apply = () => {
    if (!dirty || input.disabled) return;
    const v = scale.parse(input.value);
    if (Number.isNaN(v)) {
      input.setAttribute('aria-invalid', 'true');
      input.classList.add('is-invalid');
      setTimeout(() => input.classList.remove('is-invalid'), 600);
      show();
      return;
    }
    dirty = false;
    set(v, true);
    show();
  };
  const stepBy = (dir, big) => {
    if (onStep) { onStep(dir, big); return; }   // стъпката я прави притежателят (копчетата на усилвателя)
    const v = get();
    if (v === undefined || v === null) return;
    set(stepWithDetent((x, d, b) => scale.step(x, d, b), v, dir, big, detent), true);
    show();
  };

  input.addEventListener('input', () => { dirty = input.value !== shown; });
  input.addEventListener('focus', () => input.select());
  input.addEventListener('blur', () => { apply(); show(); });
  input.addEventListener('keydown', (e) => {
    switch (e.key) {
      case 'Enter': e.preventDefault(); apply(); input.select(); break;
      case 'Escape':
        if (dirty) { e.preventDefault(); e.stopPropagation(); show(); }
        input.blur();
        break;
      case 'ArrowUp': case 'ArrowDown':
        e.preventDefault(); stepBy(e.key === 'ArrowUp' ? 1 : -1, e.shiftKey); input.select(); break;
      case 'PageUp': case 'PageDown':
        e.preventDefault(); stepBy(e.key === 'PageUp' ? 1 : -1, true); input.select(); break;
      default: break;
    }
  });
  input.addEventListener('wheel', (e) => {
    if (input.disabled) return;
    e.preventDefault();
    const dir = wheel(e);
    if (dir) stepBy(dir, e.shiftKey);
  }, { passive: false });

  return {
    el: input,
    update() {
      input.disabled = !!disabled();
      if (!dirty) show();
    },
  };
}

const THUMB_PX = 18;   // ширината на плъзгащото се копче (styles/app.css)

/**
 * Плъзгач с надпис и поле за стойност. vertical – вертикален плъзгач (оформлението го
 * завърта в styles/; поведението и aria-orientation са същите).
 * detent – неутрална точка със задържане (100 %, център; вж. detent.js) и знак на пистата.
 */
export function sliderRow({ label, scale, get, set, def, disabled = () => false, className = '', ariaLabel, vertical = false, title, detent }) {
  const id = nextId('sl');
  const range = h('input', {
    id, type: 'range', class: 'slider', min: scale.posMin, max: scale.posMax, step: scale.posStep,
  });
  if (ariaLabel) range.setAttribute('aria-label', ariaLabel);
  if (vertical) range.setAttribute('aria-orientation', 'vertical');
  const field = valueField({ scale, get, set, label: t('a11y.valueOf', { label: ariaLabel || label }), disabled, title, detent });
  const wheel = wheelStepper();
  let dragging = false;
  const hasDetent = detent !== undefined && detent !== null;
  const dPos = hasDetent ? scale.toPos(detent) : 0;
  const span = scale.posMax - scale.posMin;
  const step = (v, dir, big) => stepWithDetent((x, d, b) => scale.step(x, d, b), v, dir, big, hasDetent ? detent : undefined);
  if (hasDetent) {
    // Знакът на пистата (styles/app.css: .slider.has-detent, --dp от 0 до 1)
    range.classList.add('has-detent');
    range.style.setProperty('--dp', ((dPos - scale.posMin) / span).toFixed(4));
  }
  /** При влачене: в зоната около точката позицията става точката. */
  const dragPos = (pos) => {
    if (!hasDetent || !dragging) return pos;
    const w = vertical ? range.offsetWidth : range.getBoundingClientRect().width;
    return snapPos(pos, dPos, zonePos(w, THUMB_PX, span));
  };
  // Запълнената част на пистата (CSS променлива --p) – и докато се влачи.
  const fillTo = (pos) => {
    const p = ((Number(pos) - scale.posMin) / (scale.posMax - scale.posMin)) * 100;
    range.style.setProperty('--p', `${Math.max(0, Math.min(100, p)).toFixed(1)}%`);
  };

  range.addEventListener('pointerdown', () => { dragging = true; });
  range.addEventListener('input', () => {
    const pos = dragPos(Number(range.value));
    if (String(pos) !== range.value) range.value = String(pos);
    fillTo(pos);
    set(scale.fromPos(pos), false);
    setAttr(range, 'aria-valuetext', scale.format(get()));
  });
  range.addEventListener('change', () => {
    const pos = dragPos(Number(range.value));
    dragging = false;
    set(scale.fromPos(pos), true);
  });
  if (hasDetent) {
    // Стрелките на плъзгача: стъпка със спиране на точката (вместо вградената стъпка)
    range.addEventListener('keydown', (e) => {
      const dir = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 1, PageDown: -1 }[e.key];
      const v = get();
      if (!dir || v === undefined || range.disabled) return;
      e.preventDefault();
      set(step(v, dir, e.key.startsWith('Page') || e.shiftKey), true);
    });
  }
  range.addEventListener('pointerup', () => { dragging = false; });
  range.addEventListener('dblclick', () => {
    const d = typeof def === 'function' ? def() : def;
    if (d !== undefined && !range.disabled) set(d, true);
  });
  range.addEventListener('wheel', (e) => {
    if (range.disabled) return;
    e.preventDefault();
    const dir = wheel(e);
    const v = get();
    if (dir && v !== undefined) set(step(v, dir, e.shiftKey), true);
  }, { passive: false });

  const el = h('div', { class: `slider-row${vertical ? ' slider-row--vertical' : ''} ${className}`.trim() },
    h('label', { for: id, class: 'slider-row__label' }, label),
    range,
    field.el);

  return {
    el, range, field,
    update() {
      const v = get();
      const off = !!disabled();
      range.disabled = off;
      el.classList.toggle('is-disabled', off);
      field.update();
      if (v === undefined) return;
      if (!dragging) {
        const pos = String(scale.toPos(v));
        if (range.value !== pos) range.value = pos;
        fillTo(pos);
      }
      setAttr(range, 'aria-valuetext', scale.format(v));
    },
  };
}

// ---------------------------------------------------------------------------
// Копче с дъга (role="slider")
// ---------------------------------------------------------------------------
const ARC = 270;          // градуса
const ARC_START = -135;   // 0° е горе, по часовника
const DRAG_PX = 200;      // целият обхват за толкова пиксела влачене
const FINE_PX = 1000;     // с Shift

const clampN = (v, a, b) => Math.min(b, Math.max(a, v));
const polar = (deg, r) => {
  const a = (deg * Math.PI) / 180;
  return [50 + r * Math.sin(a), 50 - r * Math.cos(a)];
};
function arcPath(a0, a1, r = 40) {
  if (Math.abs(a1 - a0) < 0.05) return '';
  const [x0, y0] = polar(a0, r);
  const [x1, y1] = polar(a1, r);
  return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 ${Math.abs(a1 - a0) > 180 ? 1 : 0} ${a1 > a0 ? 1 : 0} ${x1.toFixed(2)} ${y1.toFixed(2)}`;
}

/**
 * Копче: дъга, стойността под нея (пише се: щракване, Enter прилага, Esc отказва).
 *   • влачене нагоре/надолу (Shift – фино), колелцето – една стъпка;
 *   • стрелки ↑/→ и ↓/← – стъпка, Shift или PageUp/PageDown – голяма, Home/End – краищата;
 *   • двойно щракване – стойността по подразбиране (def);
 *   • bipolar – дъгата тръгва от средата (баланс, усилване ±).
 */
export function knob({
  label, scale, get, set, def, disabled = () => false, bipolar = false, ariaLabel, className = '',
  variant = 'arc', dragPx = DRAG_PX, finePx = FINE_PX, title, onStep,
}) {
  const labelId = nextId('kn');
  const amp = variant === 'amp';
  const valueArc = s('path', { class: 'knob__arc' });
  const pointer = s(amp ? 'path' : 'line', { class: 'knob__pointer' });
  const svg = amp ? ampKnobSvg(valueArc, pointer)
    : s('svg', { class: 'knob__svg', viewBox: '0 0 100 100', 'aria-hidden': 'true' },
      s('path', { class: 'knob__track', d: arcPath(ARC_START, ARC_START + ARC) }), valueArc, pointer);
  const dial = h('div', { class: 'knob__dial', role: 'slider', tabindex: '0', title }, svg);
  if (ariaLabel) dial.setAttribute('aria-label', ariaLabel);
  else dial.setAttribute('aria-labelledby', labelId);
  const field = valueField({ scale, get, set, label: t('a11y.valueOf', { label: ariaLabel || label }), disabled, className: 'knob__field', onStep });
  const el = h('div', { class: `knob ${className}`.trim() },
    h('span', { class: 'knob__label', id: labelId }, label), dial, field.el);

  const span = scale.posMax - scale.posMin;
  const snapPos = (p) => clampN(scale.posMin + Math.round((p - scale.posMin) / scale.posStep) * scale.posStep, scale.posMin, scale.posMax);
  let drag = null;
  // Непозната стойност (null, напр. копче на усилвателя без записана стъпка): влаченето,
  // колелцето и стрелките тръгват от стойността по подразбиране.
  const current = () => {
    const v = get();
    if (v !== null) return v;
    const d = typeof def === 'function' ? def() : def;
    return d === undefined ? scale.fromPos(scale.posMin) : d;
  };

  dial.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || disabled()) return;
    const v = current();
    if (v === undefined) return;
    e.preventDefault();
    dial.focus();
    dial.setPointerCapture(e.pointerId);
    drag = { id: e.pointerId, y: e.clientY, pos: scale.toPos(v), fine: e.shiftKey, last: v };
    el.classList.add('is-dragging');
  });
  dial.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (e.shiftKey !== drag.fine) {           // Shift по време на влачене: без скок
      drag.y = e.clientY;
      drag.pos = scale.toPos(drag.last);
      drag.fine = e.shiftKey;
    }
    const pos = snapPos(drag.pos + ((drag.y - e.clientY) * span) / (drag.fine ? finePx : dragPx));
    const v = scale.fromPos(pos);
    if (!Object.is(v, drag.last)) {
      drag.last = v;
      set(v, false);
    }
  });
  const end = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const v = drag.last;
    drag = null;
    el.classList.remove('is-dragging');
    set(v, true);
  };
  dial.addEventListener('pointerup', end);
  dial.addEventListener('pointercancel', end);
  dial.addEventListener('lostpointercapture', end);

  const wheel = wheelStepper();
  dial.addEventListener('wheel', (e) => {
    if (disabled()) return;
    e.preventDefault();
    const dir = wheel(e);
    if (dir && onStep) { onStep(dir, e.shiftKey); return; }
    const v = current();
    if (dir && v !== undefined) set(scale.step(v, dir, e.shiftKey), true);
  }, { passive: false });

  dial.addEventListener('keydown', (e) => {
    if (disabled()) return;
    const v = current();
    if (v === undefined) return;
    // Стрелките и PageUp/PageDown: чрез onStep, ако е дадено (стъпка, която не засяда)
    const stepDir = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 1, PageDown: -1 }[e.key];
    if (stepDir && onStep) {
      e.preventDefault();
      onStep(stepDir, e.key.startsWith('Page') || e.shiftKey);
      return;
    }
    let n;
    switch (e.key) {
      case 'ArrowUp': case 'ArrowRight': n = scale.step(v, 1, e.shiftKey); break;
      case 'ArrowDown': case 'ArrowLeft': n = scale.step(v, -1, e.shiftKey); break;
      case 'PageUp': n = scale.step(v, 1, true); break;
      case 'PageDown': n = scale.step(v, -1, true); break;
      case 'Home': n = scale.fromPos(scale.posMin); break;
      case 'End': n = scale.fromPos(scale.posMax); break;
      default: return;
    }
    e.preventDefault();
    set(n, true);
  });

  dial.addEventListener('dblclick', () => {
    const d = typeof def === 'function' ? def() : def;
    if (d !== undefined && !disabled()) set(d, true);
  });

  let lastKey = '';
  return {
    el, dial, field,
    update() {
      const v = get();
      const off = !!disabled();
      el.classList.toggle('is-disabled', off);
      setAttr(dial, 'aria-disabled', off ? 'true' : null);
      setAttr(dial, 'tabindex', off ? '-1' : '0');
      field.update();
      if (v === undefined) return;
      el.classList.toggle('is-unknown', v === null);
      if (v === null) {
        // Непозната стойност: без дъга и показалец, „—“ в полето
        if (lastKey === 'null') return;
        lastKey = 'null';
        setAttr(valueArc, 'd', null);
        setAttr(pointer, amp ? 'd' : 'x2', null);
        setAttr(dial, 'aria-valuenow', null);
        setAttr(dial, 'aria-valuetext', '—');
        return;
      }
      const pos = scale.toPos(v);
      const key = `${pos}|${off}`;
      if (key === lastKey) return;
      lastKey = key;
      const f = clampN((pos - scale.posMin) / span, 0, 1);
      const a = ARC_START + ARC * f;
      if (amp) {
        setAttr(valueArc, 'd', f < 0.005 ? null : ampArc(ARC_START, a, 27));
        const [x1, y1] = polarAt(36, 36, a, 5);
        const [x2, y2] = polarAt(36, 36, a, 14);
        setAttr(pointer, 'd', `M${x1.toFixed(2)},${y1.toFixed(2)} L${x2.toFixed(2)},${y2.toFixed(2)}`);
      } else {
        setAttr(valueArc, 'd', bipolar ? arcPath(Math.min(0, a), Math.max(0, a)) : arcPath(ARC_START, a));
        const [x1, y1] = polar(a, 14);
        const [x2, y2] = polar(a, 34);
        setAttr(pointer, 'x1', x1.toFixed(2));
        setAttr(pointer, 'y1', y1.toFixed(2));
        setAttr(pointer, 'x2', x2.toFixed(2));
        setAttr(pointer, 'y2', y2.toFixed(2));
      }
      setAttr(dial, 'aria-valuemin', scale.posMin);
      setAttr(dial, 'aria-valuemax', scale.posMax);
      setAttr(dial, 'aria-valuenow', pos);
      setAttr(dial, 'aria-valuetext', scale.format(v));
    },
  };
}

// Голямото копче на усилвателя (макет v8): 72×66, център 36,36, скала от 11 деления.
const polarAt = (cx, cy, deg, r) => {
  const a = (deg * Math.PI) / 180;
  return [cx + r * Math.sin(a), cy - r * Math.cos(a)];
};
function ampArc(a0, a1, r) {
  const [x0, y0] = polarAt(36, 36, a0, r);
  const [x1, y1] = polarAt(36, 36, a1, r);
  return `M${x0.toFixed(2)},${y0.toFixed(2)} A${r},${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1.toFixed(2)},${y1.toFixed(2)}`;
}
const AMP_TICKS = Array.from({ length: 11 }, (_, i) => {
  const a = ARC_START + (ARC * i) / 10;
  const [x0, y0] = polarAt(36, 36, a, 25.5);
  const [x1, y1] = polarAt(36, 36, a, 30);
  return `M${x0.toFixed(2)},${y0.toFixed(2)} L${x1.toFixed(2)},${y1.toFixed(2)}`;
}).join(' ');

/** Градиентите на копчето са общи за всички (defs в ampKnobDefs). */
function ampKnobSvg(valueArc, pointer) {
  return s('svg', { class: 'knob__svg knob__svg--amp', width: 72, height: 66, viewBox: '0 0 72 66', 'aria-hidden': 'true' },
    s('path', { class: 'knob__ticks', d: AMP_TICKS }),
    valueArc,
    s('circle', { class: 'knob__shadow', cx: 38, cy: 40, r: 22 }),
    s('circle', { class: 'knob__skirt', cx: 36, cy: 36, r: 22 }),
    s('circle', { class: 'knob__knurl', cx: 36, cy: 36, r: 20.2 }),
    s('circle', { class: 'knob__cap', cx: 36, cy: 36, r: 15.5 }),
    s('ellipse', { class: 'knob__shine', cx: 30, cy: 29, rx: 7, ry: 3.8, transform: 'rotate(-30 30 29)' }),
    pointer);
}

/** Невидим SVG с общите градиенти и сянката на копчетата на усилвателя. */
export function ampKnobDefs() {
  return s('svg', { class: 'svg-defs', width: 0, height: 0, 'aria-hidden': 'true' },
    s('defs', {},
      s('radialGradient', { id: 'kSkirt', cx: '40%', cy: '30%', r: '80%' },
        s('stop', { offset: '0', 'stop-color': '#ffffff' }), s('stop', { offset: '.55', 'stop-color': '#e8e6ee' }), s('stop', { offset: '1', 'stop-color': '#a7a2b9' })),
      s('radialGradient', { id: 'kCap', cx: '42%', cy: '35%', r: '75%' },
        s('stop', { offset: '0', 'stop-color': '#ffffff' }), s('stop', { offset: '.7', 'stop-color': '#f1f0f5' }), s('stop', { offset: '1', 'stop-color': '#d2cfdb' })),
      s('filter', { id: 'kShadow', x: '-50%', y: '-50%', width: '200%', height: '200%' }, s('feGaussianBlur', { stdDeviation: '2.4' }))));
}

/** Стойност със стъпала: [−] поле [+]. */
export function stepper({ scale, get, set, label, downLabel, upLabel, disabled = () => false, placeholder = '—' }) {
  const field = valueField({ scale, get, set, label, disabled });
  const down = h('button', { type: 'button', class: 'stepper__btn', 'aria-label': downLabel, tabindex: '-1' }, '−');
  const up = h('button', { type: 'button', class: 'stepper__btn', 'aria-label': upLabel, tabindex: '-1' }, '+');
  const step = (dir) => (e) => {
    const v = get();
    if (v !== undefined) set(scale.step(v, dir, e.shiftKey), true);
  };
  down.addEventListener('click', step(-1));
  up.addEventListener('click', step(1));
  const el = h('div', { class: 'stepper' }, down, field.el, up);
  return {
    el,
    update() {
      const off = !!disabled();
      down.disabled = off;
      up.disabled = off;
      el.classList.toggle('is-disabled', off);
      if (off) {
        field.el.disabled = true;
        if (field.el.value !== placeholder) field.el.value = placeholder;
      } else {
        field.update();
      }
    },
  };
}

/** Бутон вкл./изкл. в програмата (HPF, компресор, еквалайзер). */
export function toggle({ label, get, set, title, className = 'toggle', ariaLabel }) {
  const btn = h('button', { type: 'button', class: className, title, 'aria-label': ariaLabel }, label);
  btn.addEventListener('click', () => set(!get()));
  return {
    el: btn,
    update() {
      const on = !!get();
      setAttr(btn, 'aria-pressed', on);
      btn.classList.toggle('is-on', on);
    },
  };
}

/** 1-TOUCH бутон на миксера: превключва се и оттук, и от самия миксер. */
export function hwToggle({ label, get, set, title }) {
  const led = h('span', { class: 'led', 'aria-hidden': 'true' });
  const btn = h('button', { type: 'button', class: 'hw-toggle', title, 'aria-label': title }, led, label);
  btn.addEventListener('click', () => set(!get()));
  return {
    el: btn,
    update() {
      const on = !!get();
      setAttr(btn, 'aria-pressed', on);
      btn.classList.toggle('is-on', on);
    },
  };
}

/** Превключвател (role=switch), напр. „Нива на звука от компютъра“. */
export function switchControl({ label, get, set }) {
  const btn = h('button', { type: 'button', role: 'switch', class: 'switch', 'aria-label': label },
    h('span', { class: 'switch__knob', 'aria-hidden': 'true' }));
  btn.addEventListener('click', () => set(!get()));
  return {
    el: btn,
    update() {
      const on = !!get();
      setAttr(btn, 'aria-checked', on);
      btn.classList.toggle('is-on', on);
    },
  };
}

/** Група взаимно изключващи се бутони (тип реверберация, TO PC в симулацията). */
export function segmented({ label, options, get, set, className = 'segmented' }) {
  const buttons = options.map((o) => {
    const b = h('button', { type: 'button', class: 'segmented__btn', title: o.title },
      h('span', { class: 'segmented__label' }, o.label),
      o.sub ? h('span', { class: 'segmented__sub' }, o.sub) : null);
    b.addEventListener('click', () => set(o.value));
    return b;
  });
  const el = h('div', { class: className, role: 'group', 'aria-label': label }, buttons);
  return {
    el,
    update() {
      const v = get();
      options.forEach((o, i) => {
        const on = o.value === v;
        setAttr(buttons[i], 'aria-pressed', on);
        buttons[i].classList.toggle('is-on', on);
      });
    },
  };
}

/** Падащ списък. options: [{value, label, disabled?}] или функция, която ги връща. */
export function select({ label, options, get, set, disabled = () => false, className = 'select' }) {
  const sel = h('select', { class: className, 'aria-label': label });
  let key = '';
  const fill = () => {
    const opts = typeof options === 'function' ? options() : options;
    const k = JSON.stringify(opts);
    if (k === key) return;
    key = k;
    sel.replaceChildren(...opts.map((o) => h('option', { value: String(o.value), disabled: o.disabled }, o.label)));
  };
  sel.addEventListener('change', () => {
    const opts = typeof options === 'function' ? options() : options;
    const o = opts.find((x) => String(x.value) === sel.value);
    if (o) set(o.value);
  });
  return {
    el: sel,
    update() {
      fill();
      const v = String(get());
      if (sel.value !== v) sel.value = v;
      sel.disabled = !!disabled();
    },
  };
}

/** Само за четене: положение на механичен бутон (TO PC). Не е бутон и не се фокусира. */
export function indicatorGroup({ label, options, get }) {
  const items = options.map((o) => h('div', { class: 'indicator' },
    h('span', { class: 'indicator__label' }, o.label),
    o.sub ? h('span', { class: 'indicator__sub' }, o.sub) : null));
  const el = h('div', { class: 'indicator-group', role: 'group', 'aria-label': label }, items);
  return {
    el,
    update() {
      const v = get();
      options.forEach((o, i) => {
        const on = o.value === v;
        items[i].classList.toggle('is-on', on);
        setAttr(items[i], 'aria-current', on ? 'true' : null);
      });
    },
  };
}

/** Само за четене: светлинен индикатор с текст (MONITOR MUTE). */
export function lamp({ label, get, textOn, textOff }) {
  const text = h('span', { class: 'lamp__text' });
  const el = h('span', { class: 'lamp', role: 'status', 'aria-label': label },
    h('span', { class: 'led', 'aria-hidden': 'true' }), text);
  return {
    el,
    update() {
      const on = !!get();
      el.classList.toggle('is-on', on);
      setText(text, on ? textOn : textOff);
    },
  };
}

/** Списък с контроли, които се обновяват заедно. */
export class Controls {
  constructor() { this.list = []; }
  add(c) { this.list.push(c); return c; }
  update() { for (const c of this.list) c.update(); }
}
