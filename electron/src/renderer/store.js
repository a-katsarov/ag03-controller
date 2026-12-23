// Състоянието на интерфейса: оптимистични промени, ограничено пращане и сверяване.
//
// • edit(path, value) веднага променя локалното състояние (интерфейсът реагира без чакане)
//   и праща `set` най-много ~30 пъти в секунда; последната стойност се праща винаги.
// • Отговорът носи прихванатата стойност: тя се показва, ако междувременно няма нова промяна.
// • Събитие `state` заменя състоянието, но пътищата, които още се пращат, пазят локалната си
//   стойност, за да не „скача“ плъзгачът под мишката. Състояние с по-малък `seq` от последното
//   приложено се пренебрегва (docs/protocol.md).

import * as proto from './proto.js';

export const SEND_INTERVAL_MS = 33;
const SWITCH_GUARD_MS = 800;

export function getPath(obj, path) {
  let o = obj;
  for (const k of path.split('.')) {
    if (o === null || o === undefined) return undefined;
    o = o[k];
  }
  return o;
}

export function setPath(obj, path, value) {
  const keys = path.split('.');
  let o = obj;
  for (let i = 0; i < keys.length - 1; i++) {
    if (o[keys[i]] === undefined) o[keys[i]] = {};
    o = o[keys[i]];
  }
  o[keys[keys.length - 1]] = value;
}

export class Store {
  constructor({ send = proto.set, onError = () => {}, now = () => performance.now() } = {}) {
    this.send = send;
    this.onError = onError;
    this.now = now;
    this.state = null;
    this.tables = null;
    this.listeners = new Set();
    this.pending = new Map();      // път -> стойност, която чака пращане
    this.inflight = new Map();     // път -> брой изпратени без отговор
    this.seq = new Map();          // път -> пореден номер на последната локална промяна
    this.timer = null;
    this.lastFlush = -Infinity;
    this.switchGuard = new Map();
    this.seqApplied = -Infinity;
  }

  /** Нов процес на сървъра: seq започва отначало. */
  resetSeq() {
    this.seqApplied = -Infinity;
  }

  subscribe(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  notify(path) {
    for (const fn of this.listeners) fn(path);
  }

  get(path) {
    return this.state ? getPath(this.state, path) : undefined;
  }

  /** Пътят се променя от потребителя в момента (чака пращане или отговор). */
  busy(path) {
    return this.pending.has(path) || (this.inflight.get(path) || 0) > 0;
  }

  /**
   * Ново цяло състояние от сървъра (connected, state, get_state). Връща false, ако е
   * по-старо от вече приложеното.
   */
  replace(state, seq = null) {
    if (!state) return false;
    if (seq !== null && seq !== undefined) {
      if (seq < this.seqApplied) return false;
      this.seqApplied = seq;
    }
    for (const path of new Set([...this.pending.keys(), ...this.inflight.keys()])) {
      if (this.busy(path) && this.state) setPath(state, path, getPath(this.state, path));
    }
    this.state = state;
    this.notify('*');
    return true;
  }

  /** Локална промяна без пращане (напр. отговор с прихваната стойност). */
  setLocal(path, value) {
    if (!this.state) return;
    if (Object.is(getPath(this.state, path), value)) return;
    setPath(this.state, path, value);
    this.notify(path);
  }

  /**
   * Промяна от потребителя: веднага локално, към миксера – ограничено.
   * final = true (пуснат плъзгач, Enter, колелце) праща веднага.
   */
  edit(path, value, final = true) {
    if (!this.state) return;
    this.setLocal(path, value);
    this.seq.set(path, (this.seq.get(path) || 0) + 1);
    this.pending.set(path, value);
    const wait = this.lastFlush + SEND_INTERVAL_MS - this.now();
    if (final || wait <= 0) {
      this.flush();
    } else if (!this.timer) {
      this.timer = setTimeout(() => this.flush(), wait);
    }
  }

  flush() {
    clearTimeout(this.timer);
    this.timer = null;
    this.lastFlush = this.now();
    const batch = [...this.pending.entries()];
    this.pending.clear();
    for (const [path, value] of batch) this.sendOne(path, value);
  }

  sendOne(path, value) {
    const seq = this.seq.get(path);
    this.inflight.set(path, (this.inflight.get(path) || 0) + 1);
    const done = () => {
      const n = (this.inflight.get(path) || 1) - 1;
      if (n) this.inflight.set(path, n);
      else this.inflight.delete(path);
    };
    return Promise.resolve(this.send(path, value)).then((snapped) => {
      done();
      // Показва се прихванатата стойност, само ако след тази заявка няма нова промяна.
      if (seq === this.seq.get(path) && !this.pending.has(path) && snapped !== undefined) {
        this.setLocal(path, snapped);
      }
      return snapped;
    }, (err) => {
      done();
      this.onError(err, path);
      return undefined;
    });
  }

  /**
   * Промяна, която се праща веднага и връща прихванатата стойност (или undefined при
   * грешка) – за стъпки, които трябва да знаят какво е приел миксерът.
   */
  editNow(path, value) {
    if (!this.state) return Promise.resolve(undefined);
    this.setLocal(path, value);
    this.seq.set(path, (this.seq.get(path) || 0) + 1);
    this.pending.delete(path);
    return this.sendOne(path, value);
  }

  // ---- бутоните на миксера (1-TOUCH) -----------------------------------------
  /** Потребителят натисна бутон: кадрите с бутоните се пренебрегват за кратко. */
  guardSwitch(name) {
    this.switchGuard.set(name, this.now());
  }

  /** Положението на бутоните от кадъра с нивата; връща true, ако нещо се промени. */
  applySwitches(sw) {
    if (!sw || !this.state) return false;
    let changed = false;
    const now = this.now();
    for (const [name, on] of Object.entries(sw)) {
      if (now - (this.switchGuard.get(name) ?? -Infinity) < SWITCH_GUARD_MS) continue;
      if (this.state.switches?.[name] !== on) {
        setPath(this.state, `switches.${name}`, !!on);
        changed = true;
        this.notify(`switches.${name}`);
      }
    }
    return changed;
  }

  applyPanel(toPc, monitorMute) {
    if (!this.state) return;
    if (toPc !== null && toPc !== undefined) this.setLocal('panel.to_pc', toPc);
    if (monitorMute !== null && monitorMute !== undefined) this.setLocal('panel.monitor_mute', !!monitorMute);
  }
}
