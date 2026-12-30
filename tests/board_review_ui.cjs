// Exercise the emitted document as a standalone page. Never fetch resources.
const { JSDOM, VirtualConsole } = require('jsdom');
const { readFileSync } = require('node:fs');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');
const failures = [];
const log = new VirtualConsole();
log.on('jsdomError', e => failures.push(e.message));
const dom = new JSDOM(readFileSync(process.argv[2], 'utf8'), {
  url: pathToFileURL(process.argv[2]).href, virtualConsole: log, runScripts: 'dangerously'
});
const { window: w } = dom, doc = w.document;
const one = s => doc.querySelector(s), all = s => [...doc.querySelectorAll(s)];
function tab(name) { one('[data-tab="' + name + '"]').click(); }
function change(selector, value, type='change') {
  const e = one(selector);
  e.value = value;
  e.dispatchEvent(new w.Event(type, {bubbles:true}));
}
function entry(text) {
  const match = all('#list .entry').find(e => e.textContent.includes(text));
  assert.ok(match, text);
  match.click();
}
assert.equal(all('#board option').length, 6);
assert.ok(one('#title').textContent.includes('</script>'));
assert.equal(one('#untrusted'), null);
assert.equal(all('[src]').length, 0);
assert.ok(all('a').every(a => ['pins.csv','review.json','status.json'].includes(a.getAttribute('href'))));
entry('共网焊盘顺序');
assert.match(one('#detail').textContent,/L1 → C2 → C3 → L2/);
tab('pins');
change('input[type=search]', 'U1.40', 'input');
assert.equal(all('#pin-list .entry').length, 1);
entry('U1.40');
assert.match(one('#schem-text').textContent,/RFI/);
assert.ok(one('#paper [data-pin="U1.40"]'));
assert.equal(one('#schematic').hidden, false);
assert.ok(one('#pcb .ignored path'));
one('#pin-net').click();
assert.ok(all('#pcb .ignored path').length>1);
assert.equal(one('#schematic').hidden,false);
one('#pin-net').click();
assert.equal(all('#pcb .ignored path').length,1);
change('#layer', '15');
assert.ok(one('#schematic').hidden);
assert.ok(all('#pcb [data-f]').some(x => x.style.display === 'none'));
tab('edges');
entry('尺寸可放');
assert.ok(one('#pcb polygon'));
const initial = one('#pcb').getAttribute('viewBox');
one('#plus').click();
assert.notEqual(one('#pcb').getAttribute('viewBox'), initial);
one('#reset').click();
change('#board', '1');
assert.match(one('#detail').textContent, /参考地/);
tab('return');
entry('参考地缺口');
assert.ok(one('#pcb rect'));
tab('pins');
assert.equal(one('input[type=search]').value, '');
change('#board', '2');
assert.ok(one('#schematic').hidden);
tab('pins');
one('[data-mode="review"]').click();
assert.equal(all('#pin-list button').length, 2);
one('#pin-list button').click();
assert.match(one('#detail').textContent,/不一致/);
change('#board', '3');
assert.equal(all('#pcb [data-f]').length, 0);
assert.ok(one('#schematic').hidden);
tab('pins');
one('#pin-list button').click();
assert.equal(one('#schematic').hidden,false);
assert.equal(one('#untrusted'), null);
change('#board', '4');
assert.ok(one('#stats').textContent.includes('回流已核对 1 / 1'));
assert.ok(one('#stats').textContent.includes('信号连通 1 / 1'));
assert.ok(one('#detail').textContent.includes('实际 L1 → C3 → C2 → L2'));
tab('return');
assert.ok(one('#list').textContent.includes('元件顺序冲突'));
change('#board', '5');
assert.match(one('#detail').textContent,/g860.*2\.272 mm.*1\.5 mm/);
assert.ok(one('#pcb .ignored circle'));
tab('return');
entry('换层孔 v2');
assert.ok(one('#pcb .ignored circle'));
assert.deepEqual(failures, []);
w.close();
