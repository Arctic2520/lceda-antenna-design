const fs = require('node:fs'),
  path = require('node:path'),
  assert = require('node:assert/strict')
const { JSDOM, VirtualConsole } = require('jsdom')
const [current, sample] = process.argv.slice(2)
// The runner creates all files in a new temporary directory. No real acquisitions.
const pages = [],
  events = [],
  errors = []
const virtualConsole = new VirtualConsole()
virtualConsole.on('jsdomError', (e) => {
  errors.push(e.message)
  console.error(e.message)
})
let blob, filename
function open(html) {
  const d = new JSDOM(html, {
    runScripts: 'dangerously',
    pretendToBeVisual: true,
    virtualConsole,
    beforeParse(w) {
      w.Blob = Blob
      w.TextDecoder = TextDecoder
      w.TextEncoder = TextEncoder
      Object.defineProperty(w.crypto, 'subtle', { value: require('node:crypto').webcrypto.subtle })
      w.URL.createObjectURL = (b) => {
        blob = b
        return 'blob:test'
      }
      w.HTMLAnchorElement.prototype.click = function () {
        filename = this.download
        events.push(filename)
      }
      w.print = () => events.push('print')
      w.URL.revokeObjectURL = () => {}
    },
  })
  pages.push(d)
  return d.window
}
const w = open(fs.readFileSync(current, 'utf8'))
const id = (n) => w.document.getElementById(n)
const name = (n) => id('record').elements.namedItem(n)
const trigger = (el, ev = 'input') => el.dispatchEvent(new w.Event(ev, { bubbles: true }))
const files = (dir, omit = []) =>
  fs
    .readdirSync(path.join(sample, dir))
    .filter((n) => !omit.includes(n))
    .map((n) => {
      const b = fs.readFileSync(path.join(sample, dir, n))
      return {
        name: n,
        size: b.length,
        arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.length),
      }
    })
async function fixture(dir, omit) {
  id('plane').value = 'SMA'
  await w.readFiles(files(dir, omit))
}
async function exportReport(kind, action, count) {
  blob = null
  id('export').click()
  assert.ok(blob, 'no report download')
  assert.equal(filename, 'RevB-' + kind + '-report.html')
  const html = await blob.text()
  const previous = async (text) => {
    const buf = Buffer.from(text)
    const file = {
      name: 'report.html',
      size: buf.length,
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length),
    }
    await id('previous').onchange({ target: { files: [file] } })
  }
  await previous(html)
  assert.equal(id('prior-status').className, 'ok', id('prior-status').textContent)
  await previous(html.replace('"action":"' + action + '"', '"action":"changed"'))
  assert.equal(id('prior-status').className, 'fail')
  assert.ok(id('prior-status').textContent.includes('判断和重复性'))
  assert.ok(!html.includes('UNIT-TEST-PRIVATE-BYTES'))
  const local = kind === 'local'
  assert.equal(html.includes('DECK#01'), local)
  const app = open(html)
  const doc = app.document
  assert.equal(doc.querySelectorAll('script').length, 2)
  assert.equal(doc.querySelectorAll('polyline').length, count)
  assert.equal(doc.querySelectorAll('#raw tr').length, count)
  assert.equal(doc.getElementById('local').hidden, !local)
  const data = JSON.parse(doc.getElementById('report-data').textContent)
  assert.equal(data.payload.decision.action, action)
  const rounding = data.payload.decision.issues.filter((i) => i.code.startsWith('rounding'))
  assert.equal(doc.getElementById('precision').hidden, !rounding.length)
  if (rounding.length) {
    assert.ok(doc.getElementById('finding').textContent.includes('仅按文件数值'))
    if (rounding.some((issue) => issue.code === 'rounding_phase')) {
      assert.ok(doc.getElementById('precision-rows').textContent.includes('复反射差上界'))
      assert.ok(doc.getElementById('precision-rows').textContent.includes('0.0996840'))
    } else if (count === 4) {
      assert.equal(doc.querySelectorAll('#precision-rows li').length, 2)
      assert.ok(doc.getElementById('raw').textContent.includes('末位跨线'))
      assert.ok(doc.getElementById('precision-rows').textContent.includes('−9.992526'))
    } else {
      assert.equal(doc.querySelectorAll('#precision-rows li').length, 6)
      assert.ok(doc.getElementById('precision-change').textContent.includes('64 种组合'))
    }
  }
  assert.equal(data.payload.redacted, !local)
  doc.getElementById('snapshot').click()
  assert.equal(filename, kind === 'synthetic' ? 'RevB-synthetic.svg' : 'RevB-summary.svg')
  const drawing = await blob.text()
  const vector = new app.DOMParser().parseFromString(drawing, 'image/svg+xml')
  assert.equal(vector.documentElement.nodeName, 'svg')
  assert.equal(vector.querySelectorAll('polyline').length, data.payload.board.series.length)
  assert.equal(vector.querySelectorAll('script, image, foreignObject').length, 0)
  assert.equal(drawing.includes('合成演示'), kind === 'synthetic')
  assert.ok(!/DECK#01|本地仪器-7|lot-k|PRIVATE-BYTES|[a-f0-9]{64}|NaN|Infinity/.test(drawing))
  if (action === 'retest') assert.ok(drawing.includes('暂缓定论'))
  if (kind === 'synthetic') fs.writeFileSync(path.join(sample, filename), drawing)
  const charts = doc.querySelectorAll('.csv')
  assert.equal(charts.length, data.payload.load ? 2 : 1)
  for (const [i, button] of charts.entries()) {
    button.click()
    const role = i ? 'load' : 'board'
    const chart = data.payload[role]
    const prefix = kind === 'synthetic' ? 'synthetic_' : ''
    assert.equal(filename, 'RevB-' + prefix + role + '-db.csv')
    const [header, ...rows] = (await blob.text()).trim().split('\n')
    assert.equal(
      header,
      [prefix + 'frequency_MHz', ...chart.series.map((s) => s.slot + '_dB')].join(','),
    )
    assert.equal(rows.length, chart.axis.length)
    for (const [j, line] of rows.entries()) {
      const row = line.split(',').map(Number)
      assert.equal(row[0], chart.axis[j])
      assert.deepEqual(
        row.slice(1),
        chart.series.map((s) => s.db[j]),
      )
    }
  }
  if (action === 'try_series') {
    assert.ok(doc.getElementById('part').textContent.includes('1.1 ± 0.1 pF'))
    assert.equal(data.payload.decision.candidate.eligible, 9)
  }
  for (const slider of doc.querySelectorAll('input[type=range]')) {
    slider.value = '0'
    slider.dispatchEvent(new app.Event('input'))
    assert.ok(slider.previousElementSibling.textContent.startsWith('2402.000'))
    slider.value = slider.max
    slider.dispatchEvent(new app.Event('input'))
    assert.ok(slider.previousElementSibling.textContent.startsWith('2480.000'))
  }
  const select = doc.querySelectorAll('#plots section')[0]
  const toggles = select.querySelectorAll('.legend button')
  toggles[1].click()
  assert.equal(select.querySelectorAll('svg polyline:not(.is-muted)').length, 1)
  assert.ok(
    select
      .querySelector('output')
      .textContent.startsWith(data.payload.board.series[0].worst_mhz.toFixed(3)),
  )
  toggles[0].click()
  assert.equal(
    select.querySelectorAll('svg polyline:not(.is-muted)').length,
    data.payload.board.series.length,
  )
  doc.getElementById('print').click()
  app.dispatchEvent(new app.Event('resize'))
  assert.equal(doc.querySelectorAll('polyline').length, count)
}
async function run() {
  const set = (field, val) => {
    let el = name(field)
    el[el.type === 'checkbox' ? 'checked' : 'value'] = val
    trigger(el)
  }
  id('example').click()
  assert.ok(id('metadata').hidden)
  await exportReport('synthetic', 'confirm_trial', 8)
  id('labels').children[2].click()
  assert.equal(id('chart').querySelectorAll('polyline:not(.is-muted)').length, 1)
  assert.ok(id('readout').textContent.includes('B1'))
  assert.ok(!id('readout').textContent.includes('B2'))
  id('labels').children[2].click()
  assert.equal(id('chart').querySelectorAll('polyline:not(.is-muted)').length, 6)
  id('clear').click()
  assert.ok(id('results').hidden)
  await fixture('rounded')
  assert.ok(id('sweeps').textContent.includes('末位跨线'))
  await exportReport('share', 'retest', 4)
  await fixture('rounding-change')
  await exportReport('share', 'retest', 8)
  await fixture('coarse-phase')
  id('download').click()
  assert.equal(JSON.parse(await blob.text()).next_step, 'review')
  await exportReport('share', 'retest', 4)
  await fixture('direct')
  assert.ok(id('next').textContent.includes('S1'))
  assert.equal(id('metadata-fields').disabled, true)
  assert.ok(id('warnings').textContent.includes('GRM188'))
  await exportReport('share', 'try_series', 4)
  id('private').checked = true
  trigger(id('private'), 'change')
  await exportReport('local', 'try_series', 4)
  id('edit').click()
  assert.equal(id('metadata-fields').disabled, false)
  assert.equal(name('measurement').checked, false)
  assert.ok(!id('warnings').textContent.includes('GRM188'))
  set('setup_unchanged', 'yes')
  set('measurement', true)
  assert.ok(id('warnings').textContent.includes('GRM188'))
  // Simulate edits while private bytes are being hashed.
  const prior = events.length
  const pendingZip = id('archive-raw').onclick()
  set('ufl_mating_count', '-1')
  await pendingZip
  assert.equal(events.length, prior, 'an invalidated archive was downloaded')
  assert.ok(id('archive-raw').disabled)
  set('ufl_mating_count', '2')
  const later = id('next-files').onchange({
    target: { files: files('full').filter((f) => /^B[12]/.test(f.name)) },
  })
  set('ufl_mating_count', '-1')
  await later
  assert.equal(id('sweeps').children.length, 2, 'an invalidated append was accepted')
  set('ufl_mating_count', '2')
  set('ufl_mating_count', '-1')
  assert.equal(id('export').disabled, true)
  assert.equal(id('save-record').disabled, true)
  assert.ok(!id('warnings').textContent.includes('GRM188'))
  set('ufl_mating_count', '2')
  assert.equal(id('export').disabled, false)
  await fixture('ok')
  assert.ok(id('next').textContent.includes('保留'))
  assert.equal(id('private').checked, false)
  await exportReport('share', 'keep_link', 4)
  await fixture('withheld')
  assert.ok(id('next').textContent.includes('复测'))
  assert.ok(id('session').hidden)
  await exportReport('share', 'retest', 8)
  await fixture('full')
  await exportReport('share', 'confirm_trial', 8)
  assert.ok(!id('session').hidden)
  await id('archive-raw').onclick()
  assert.equal(filename, 'RevB-local-raw.zip')
  const stored = Buffer.from(await blob.arrayBuffer())
  fs.writeFileSync(path.join(sample, 'from-js.zip'), stored)
  const z1 = fs.readFileSync(path.join(sample, 'cli/RevB-local-raw.zip'))
  for (const data of [z1, stored]) {
    await w.readFiles([
      {
        name: 'incoming.zip',
        size: data.length,
        arrayBuffer: async () => data.buffer.slice(data.byteOffset, data.byteOffset + data.length),
      },
    ])
    assert.equal(id('sweeps').children.length, 6, id('status').textContent)
    assert.ok(id('next').textContent.includes('复核 B'))
    assert.equal(name('instrument').value, '本地仪器-7')
  }
  id('save-record').click()
  assert.equal(filename, 'revb-evidence.json')
  assert.deepEqual(
    JSON.parse(await blob.text()),
    JSON.parse(fs.readFileSync(path.join(sample, 'full', 'revb-evidence.json'), 'utf8')),
  )
  await fixture('full', ['calibration.png'])
  assert.ok(id('results').hidden)
  assert.ok(id('status').textContent.includes('照片'))
  await fixture('direct', ['revb-evidence.json'])
  assert.ok(id('next').textContent.includes('核对'))
  for (const [k, v] of Object.entries({
    board_id: 'board-1',
    instrument: 'vna-1',
    fixture: 'ufl',
    posture: 'flat',
    calibration_id: 'c1',
    load_role: 'independent',
    load_id: 'L',
    load_calibration_id: 'c1',
    ufl_mating_count: '1',
    load_plane: 'SMA',
    manual_revb: true,
    setup_unchanged: 'yes',
    measurement: true,
  }))
    set(k, v)
  assert.ok(id('warnings').textContent.includes('GRM188'))
  const advance = async (expr) => {
    await id('next-files').onchange({
      target: { files: files('full').filter((f) => expr.test(f.name)) },
    })
  }
  assert.ok(!id('continue-group').hidden)
  await advance(/^R\d/)
  assert.ok(id('append-status').textContent.includes('没有追加'))
  assert.ok(id('warnings').textContent.includes('GRM188'))
  await advance(/^B\d/)
  assert.equal(name('board_id').value, 'board-1')
  assert.ok(id('continue-group').hidden)
  assert.equal(name('measurement').checked, false)
  assert.equal(name('value').value, '')
  assert.equal(id('sweeps').children.length, 4)
  for (const [k, v] of Object.entries({
    value: '1.1 pF',
    part_number: 'another-0603',
    tolerance: '0.1 pF',
    lot: 'unit-test',
    setup_unchanged: 'yes',
    measurement: true,
  }))
    set(k, v)
  assert.ok(id('next').textContent.includes('恢复'))
  assert.ok(!id('continue-group').hidden)
  await advance(/^R\d/)
  assert.equal(id('sweeps').children.length, 6)
  assert.equal(name('board_id').value, 'board-1')
  assert.equal(name('value').value, '1.1 pF')
  assert.equal(name('measurement').checked, false)
  assert.ok(id('continue-group').hidden)
  set('setup_unchanged', 'yes')
  set('measurement', true)
  assert.ok(id('next').textContent.includes('复核 B'))
  await exportReport('share', 'confirm_trial', 8)
  const pending = fixture('full')
  id('clear').click()
  await pending
  assert.ok(id('results').hidden)
  assert.equal(name('board_id').value, '')
  id('mode').value = 'independent'
  trigger(id('mode'), 'change')
  id('plane').value = 'SMA'
  await w.readFiles(files('full').filter((f) => f.name.startsWith('L')))
  assert.ok(id('exports').hidden)
  assert.ok(id('metadata').hidden)
  assert.ok(id('next').textContent.includes('直连'))
  assert.deepEqual(errors, [])
  assert.ok(events.includes('print'))
}
run()
  .catch((e) => {
    console.error(e, id('status').textContent)
    process.exitCode = 1
  })
  .finally(() => pages.forEach((d) => d.window.close()))
