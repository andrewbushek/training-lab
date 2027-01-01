const test = require("node:test"), assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path"), ts = require("typescript");
const made = { exports: {} };
new Function("exports", "require", ts.transpileModule(fs.readFileSync(path.join(__dirname, "../lib/format.ts"), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText)(made.exports, require);
test("Garmin's labels for what a session trained read like words", () => {
  const { effectLabel } = made.exports;
  assert.deepEqual(["RECOVERY", "AEROBIC_BASE", "LACTATE_THRESHOLD", "VO2MAX", "ANAEROBIC_CAPACITY", "Base", "SOMETHING_NEW"].map(effectLabel), ["Recovery", "Base", "Threshold", "VO2 max", "Anaerobic", "Base", "Something new"]);
  assert.deepEqual(["UNKNOWN", "", null, undefined].map(effectLabel), [undefined, undefined, undefined, undefined]);
});
