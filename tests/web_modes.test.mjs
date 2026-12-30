import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import {readFileSync} from "node:fs";

const html = readFileSync(new URL("../tools/web/index.html", import.meta.url), "utf8");

test("all controls share one write and read back after rejection", async () => {
  const calls = [];
  let finish, reads = 0;
  const ctx = vm.createContext({
    sheetOpen: "modes", document: {querySelectorAll: () => []}, $: () => ({}),
    api() { reads++; return new Promise(() => {}); },
    hapCall(action, params) {
      calls.push([action, params.field, params.previous, params.mode]);
      return new Promise(resolve => { finish = resolve; });
    }
  });
  vm.runInContext(html.slice(html.indexOf("const MODES"), html.indexOf("function renderSleep")), ctx);
  const first = ctx.changeMode("repeat", "off", "one");
  await ctx.changeMode("shuffle", "off", "track");
  assert.deepEqual(calls, [["playback-mode", "repeat", "off", "one"]]);
  finish(false);
  await first;
  assert.equal(reads, 1);
});
