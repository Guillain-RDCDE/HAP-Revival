import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import {readFileSync} from "node:fs";

const html = readFileSync(new URL("../tools/web/index.html", import.meta.url), "utf8");
function setup() {
  let finish;
  const calls = [];
  const S = {np: {uri: "audio:track?id=7", favorite_type: "normal"}, state: {}, home: {}, trackInfo: {7: {}}};
  const ctx = vm.createContext({
    S, CURRENT: {name: "list"}, apply(){}, toast(){}, refresh(){}, t(){},
    route(nav, keepFull) { assert.equal(keepFull, true); },
    hapCall(action, params) {
      assert.equal(action, "set-favorite");
      calls.push(params.trackid);
      return new Promise(resolve => { finish = resolve; });
    }
  });
  vm.runInContext(html.slice(html.indexOf("function isHdd"), html.indexOf("function npAlbumId")) +
    html.slice(html.indexOf("const favoriteWrites"), html.indexOf("function powerToggle")), ctx);
  return {ctx, calls, finish: ok => finish(ok)};
}

test("a late acknowledgement updates only the original track", async () => {
  const {ctx, calls, finish} = setup();
  const first = ctx.toggleFavorite();
  await ctx.toggleFavorite();
  assert.deepEqual(calls, [7]);
  assert.equal(ctx.favoriteFor(7, "normal"), "favorite");
  ctx.S.np = {uri: "audio:track?id=8", favorite_type: "normal"};
  finish(true);
  await first;
  assert.equal(ctx.S.trackInfo[7].favorite_type, "favorite");
  assert.equal(ctx.S.np.favorite_type, "normal");
});

test("rejection clears the pending heart without changing the track", async () => {
  const {ctx, finish} = setup();
  const first = ctx.toggleFavorite();
  finish(false);
  await first;
  assert.equal(ctx.favoriteFor(7, ctx.S.np.favorite_type), "normal");
});
