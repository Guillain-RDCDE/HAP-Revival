import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import {readFileSync} from "node:fs";

const html = readFileSync(new URL("../tools/web/index.html", import.meta.url), "utf8");
function setup(power) {
  const S = {state: {}, power};
  const buttons = [{}, {}, {}], calls = [], pending = [], timers = [];
  let now = 0;
  const ctx = vm.createContext({
    S, AbortController, Date: {now: () => now}, confirm: () => true,
    document: {querySelectorAll: () => buttons}, $: () => ({}), toast(){}, t(){},
    setTimeout(fn, ms) { if (ms !== 8000) timers.push(fn); return fn; },
    clearTimeout(fn) { if (timers.includes(fn)) timers.splice(timers.indexOf(fn), 1); },
    api: () => new Promise(resolve => pending.push(resolve)),
    hapCall(action) { calls.push(action); return new Promise(() => {}); },
    apply(d) { S.power = d.system.power; }
  });
  vm.runInContext(html.slice(html.indexOf("let powerWatch"), html.indexOf("function powerLabel")) +
    html.slice(html.indexOf("function powerToggle"), html.indexOf("/* play an album,")), ctx);
  return {ctx, S, buttons, calls, pending, timers, advance(ms) { now += ms; }};
}

test("a stale refresh and repeated clicks cannot undo standby", async () => {
  const {ctx, S, buttons, calls, pending, timers} = setup("active");
  const stale = ctx.refresh();
  ctx.powerToggle();
  ctx.powerToggle();
  assert.deepEqual(calls, ["standby"]);
  assert.ok(buttons.every(b => b.disabled));
  const probe = timers.shift()();
  pending.pop()({power: "standby"});
  await probe;
  pending.shift()({system: {power: "active"}});
  await stale;
  assert.equal(S.power, "standby");
  assert.ok(buttons.every(b => !b.disabled));
});

test("a hung wake allows retry and the previous probe cannot confirm it", async () => {
  const {ctx, buttons, calls, pending, timers, advance} = setup("off");
  ctx.powerToggle();
  advance(30000);
  const probe = timers.shift()();
  pending.shift()({});
  await probe;
  assert.ok(buttons.every(b => !b.disabled));
  const late = timers.shift()();
  ctx.powerToggle();
  pending.pop()({power: "active"});
  await late;
  assert.deepEqual(calls, ["wake", "wake"]);
  assert.ok(buttons.every(b => b.disabled));
});

test("unreachable standby keeps a wake action and stops probing after five minutes", async () => {
  const {ctx, S, calls, pending, timers, advance} = setup("active");
  ctx.powerToggle();
  advance(8000);
  const probe = timers.shift()();
  pending.shift()({});
  await probe;
  assert.equal(S.power, "unconfirmed");
  advance(292000);
  await timers.shift()();
  assert.equal(timers.length, 0);
  ctx.powerToggle();
  assert.deepEqual(calls, ["standby", "wake"]);
});
