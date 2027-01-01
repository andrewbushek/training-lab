const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const load = file => { const context = vm.createContext({ exports: {}, require: () => ({}) }); vm.runInContext(ts.transpileModule(fs.readFileSync(path.join(__dirname, file), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, context); return context.exports; };
const { courseFits, courseFromGpx } = load('../lib/course-file.ts');
const { climbWords, courseKind, courseRead, drawCourse, mileMarks } = load('../lib/course.ts');

/** A made-up route due north from 10°N 20°E: one point every `spacing` meters, with the height wanted at each km. */
const track = (km, height, { spacing = 10, tag = 'trkpt', wrap = 'trk' } = {}) => {
  const count = Math.round(km * 1000 / spacing);
  const points = Array.from({ length: count + 1 }, (_, i) => { const at = i / count * km, ele = height?.(at); return `<${tag} lat="${(10 + at / 111.195).toFixed(7)}" lon="20.0">${ele == null ? '' : `<ele>${ele}</ele>`}<time>2026-01-01T00:00:00Z</time></${tag}>`; });
  return wrap === 'trk' ? `<trk><name>Secret street</name><trkseg>${points.join('\n')}</trkseg></trk>` : `<rte>${points.join('')}</rte>`;
};
const gpx = (...routes) => `<?xml version="1.0"?><gpx version="1.1">${routes.join('')}</gpx>`;
const bridge = at => 5 + 15 * Math.max(0, 1 - Math.abs(at - 31) / 0.6);

test('a course file becomes evenly spaced heights and nothing else', () => {
  const course = courseFromGpx(gpx(track(42.4, bridge)), 42.195);
  assert.deepEqual(Object.keys(course).sort(), ['distanceKm', 'heightsM']);
  assert.equal(course.distanceKm, 42.4);
  assert.equal(course.heightsM.length, 400);
  assert.equal(course.heightsM[0], 5);
  const top = course.heightsM.indexOf(Math.max(...course.heightsM));
  assert.ok(Math.abs(top / 399 * 42.4 - 31) < 0.12 && course.heightsM[top] > 18.5 && course.heightsM[top] <= 20);
  assert.ok(course.heightsM.every(height => Number.isFinite(height) && height === Math.round(height * 10) / 10));
  assert.doesNotMatch(JSON.stringify(course), /lat|lon|Secret|2026/);
});
test('with several routes in one file, the race’s own distance is used', () => {
  const course = courseFromGpx(gpx(track(21.2, () => 100), track(42.3, bridge)), 42.195);
  assert.equal(course.distanceKm, 42.3);
  assert.ok(Math.max(...course.heightsM) < 25);
});
test('routes, namespaces, single quotes and sparse points are read too', () => {
  const route = courseFromGpx(gpx(track(10, at => at * 3, { tag: 'rtept', wrap: 'rte', spacing: 400 })), 10);
  assert.equal(route.heightsM.length, 101);
  // Between two far-apart points the height is a straight line, not a gap or a step.
  assert.ok(route.heightsM.every((height, i) => Math.abs(height - i * 0.3) < 0.11));
  const prefixed = gpx(track(10, at => 5 + at)).replace(/<(\/?)(gpx|trk|trkseg|trkpt|ele)\b/g, '<$1x:$2').replace(/lat="([^"]*)" lon="([^"]*)"/g, "lon='$2' lat='$1'");
  assert.equal(courseFromGpx(prefixed, 10).heightsM.at(-1), 15);
});
test('a file that cannot answer says what to do instead', () => {
  assert.throws(() => courseFromGpx('{"a":1}', 10), /Choose a GPX file/);
  assert.throws(() => courseFromGpx(gpx(), 10), /no route/);
  assert.throws(() => courseFromGpx(gpx(track(21.1, bridge)), 42.195), /13\.1 miles and the race is 26\.2/);
  assert.throws(() => courseFromGpx(gpx(track(10, null)), 10), /enough heights/);
  assert.throws(() => courseFromGpx(gpx(track(10, () => 0)), 10), /enough heights/);
});
test('the fit between a course and its race is the same here and on the server', () => {
  assert.ok(courseFits(42.9, 42.195) && !courseFits(45, 42.195) && courseFits(5.4, 5) && !courseFits(21.1, 42.195));
  const server = fs.readFileSync(path.join(__dirname, '../../backend/app/domain/course.py'), 'utf8');
  const here = fs.readFileSync(path.join(__dirname, '../lib/course-file.ts'), 'utf8');
  for (const name of ['FIT_KM', 'FIT_SHARE']) assert.equal(here.match(new RegExp(`${name} = ([\\d.]+)`))[1], server.match(new RegExp(`${name} = ([\\d.]+)`))[1]);
});

const flat = { heightsM: [5, 5, 5, 20, 5], climbM: 15, descentM: 15, lowM: 5, highM: 20, highKm: 31, kind: 'flat', climbs: [{ fromKm: 30.4, km: 0.6, climbM: 15, gradePct: 2.5 }], source: { own: true } };
test('the reading says what the ground asks for', () => {
  assert.equal(courseKind(flat), 'Mostly flat');
  assert.equal(courseKind({ ...flat, climbs: [] }), 'Flat');
  assert.deepEqual({ ...climbWords(flat.climbs[0]) }, { where: 'Mile 18.9', what: '49 ft up over 0.4 mi' });
  assert.match(courseRead(flat, 42.195)[0], /one rhythm for hours.*comes late, at mile 18\.9: finish a few long runs on a hill/);
  assert.match(courseRead({ ...flat, climbs: [{ ...flat.climbs[0], fromKm: 5 }] }, 42.195)[0], /biggest climb is at mile 3\.1\.$/);
  // The same hill twice: the one met on tired legs is the one to train for.
  const [hill] = flat.climbs;
  assert.match(courseRead({ ...flat, climbs: [{ ...hill, fromKm: 12, climbM: 15.4 }, hill, { ...hill, fromKm: 36, climbM: 7 }] }, 42.195)[0], /comes late, at mile 18\.9/);
  assert.match(courseRead({ ...flat, climbs: [{ ...hill, fromKm: 12, climbM: 40 }, hill] }, 42.195)[0], /biggest climb is at mile 7\.5\.$/);
  assert.match(courseRead({ ...flat, climbs: [] }, 10)[0], /all the way, so practice stretches/);
  assert.match(courseRead({ ...flat, kind: 'hilly' }, 42.195)[0], /by effort instead of the watch/);
});
test('the course is compared with the runner’s own runs only when they are known', () => {
  assert.equal(courseRead(flat, 42.195, null).length, 1);
  assert.match(courseRead(flat, 42.195, 6)[1], /climb about 32 ft a mile\. This course climbs 2, so you are used to more hills/);
  assert.match(courseRead({ ...flat, climbM: 500 }, 42.195, 1)[1], /climbs 63, so add some hills\./);
  assert.match(courseRead(flat, 42.195, 1)[1], /about as much per mile/);
});
test('a flat course looks flat, and every climb sits on the line', () => {
  const drawn = drawCourse(flat, 42.195, 1000, 120);
  const heights = [...drawn.line.matchAll(/[ML][\d.]+ ([\d.]+)/g)].map(match => Number(match[1]));
  assert.ok(Math.min(...heights) > 40 && Math.max(...heights) < 120);
  assert.equal(drawn.heightAt(0.75), 20);
  assert.ok(drawn.climbs[0].at > 0.7 && drawn.climbs[0].at < 0.75);
  assert.doesNotMatch(JSON.stringify(drawn), /NaN|null/);
});
test('mile marks are whole miles, then the finish, never on top of each other', () => {
  assert.equal(mileMarks(42.195).map(mark => mark.label).join(), '0,5,10,15,20,26.2 mi');
  assert.equal(mileMarks(21.0975).map(mark => mark.label).join(), '0,3,6,9,13.1 mi');
  assert.equal(mileMarks(5).map(mark => mark.label).join(), '0,1,2,3.1 mi');
  assert.equal(mileMarks(180).map(mark => mark.label).join(), '0,20,40,60,80,111.8 mi');
});
