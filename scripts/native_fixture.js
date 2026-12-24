// Operate only on the dedicated schematic and PCB initialized by native_fixture.py.
const { id, mode, geometry: g } = __CLI__.args
const pause = (ms) => new Promise((r) => setTimeout(r, ms))
const E = eda.dmt_EditorControl,
  S = eda.dmt_Schematic
let board
for (let k = 0; k < 65; k++) {
  try {
    await eda.dmt_Project.waitForReady(undefined, 1200)
    board = (await eda.dmt_Pcb.getAllPcbsInfo())?.find((p) => p.uuid === id)
    if (board) break
  } catch (e) {}
  await pause(300)
}
if (!board || board.parentBoardName !== 'Board1') throw Error('Expected isolated board')
const open = async (uid) => {
  const tab = await E.openDocument(uid)
  if (!tab || !(await E.waitForDocumentReady(tab, 30000))) throw Error('Document not ready')
}
await open(id)
const pc = eda.pcb_PrimitiveComponent,
  C = eda.sch_PrimitiveComponent,
  W = eda.sch_PrimitiveWire
const L = eda.pcb_PrimitiveLine,
  V = eda.pcb_PrimitiveVia,
  F = eda.pcb_PrimitiveFill
const O = eda.pcb_PrimitivePolyline,
  D = eda.pcb_PrimitivePad,
  G = eda.pcb_PrimitivePour
const m = (x) => Math.round((x / 0.0254) * 10000) / 10000
const rect = (x, y, w, h) => eda.pcb_MathPolygon.createPolygon(['R', m(x), m(-y), m(w), m(h), 0, 0])
const devices = [
  ['C21189', '0603WAF0000T5E', 'R0603'],
  ['C77029', 'GRM1885C1H1R5BA01D', 'C0603'],
]
const poses = { C1: [2, 8.2, 14.3, 180], C2: [2, 8.2, 9.5, 180], R1: [2, 7.5, 11.9, 90] }
const nets = { R1: ['RF', 'ANT_FEED'], C1: ['GND', 'RF'], C2: ['GND', 'ANT_FEED'] }
const empty = async () => {
  for (const type of [pc, O, D, F, V, G, L])
    if ((await type.getAll()).length) throw Error('Expected unpopulated trial board')
}
let sheets = await S.getAllSchematicsInfo()
if (mode === 'init') {
  await empty()
  if (sheets.length) throw Error('Expected fresh project')
  // 4.1.128 may fail to refresh its tree after writing the page. Verify the
  // persisted board association on disk and again in the next clean session.
  try {
    await S.createSchematic('Board1')
    return { requested: true, refreshWarning: false }
  } catch (e) {
    if (!String(e).includes("reading 'schematic'")) throw e
    return { requested: true, refreshWarning: true }
  }
}
if (
  sheets.length !== 1 ||
  sheets[0].parentBoardName !== board.parentBoardName ||
  sheets[0].page?.length !== 1
)
  throw Error('Unexpected schematic')
const sheet = sheets[0],
  page = sheet.page[0]
const verifyNets = (list) => {
  const comps = Object.values(JSON.parse(list).components)
  if (comps.length !== 3 || new Set(comps.map((v) => v.props.Designator)).size !== 3)
    throw Error('Unexpected component set')
  for (const { props, pinInfoMap: p } of comps) {
    const ref = props.Designator,
      n = nets[ref]
    const [supplier, part] = devices[ref[0] === 'R' ? 0 : 1]
    if (
      !n ||
      Object.keys(p).length !== 2 ||
      p['1']?.net !== n[0] ||
      p['2']?.net !== n[1] ||
      props['Supplier Part'] !== supplier ||
      props['Manufacturer Part'] !== part ||
      props['Add into BOM'] !== (ref[0] === 'R' ? 'yes' : 'no') ||
      props['Convert to PCB'] !== 'yes'
    )
      throw Error('Netlist mismatch ' + ref)
  }
}
const captureSchematic = async () => {
  await eda.sch_Document.waitForAllDocsConsistent()
  const list = await (await eda.sch_ManufactureData.getNetlistFile('Fixture', 'JLCEDA')).text()
  verifyNets(list)
  const errors = await eda.sch_Drc.check(true, false, true)
  if (errors.length) throw Error('Schematic DRC ' + JSON.stringify(errors).slice(0, 600))
  return { list, errors }
}
const resolveDevices = async () => {
  const libraryUuid = await eda.lib_LibrariesList.getSystemLibraryUuid(),
    codes = {}
  for (const [supplierId, name, pkg] of devices) {
    const r = await eda.lib_Device.searchByProperties(
      { supplierId },
      undefined,
      undefined,
      undefined,
      5,
      1,
    )
    if (
      !libraryUuid ||
      r.length !== 1 ||
      r[0].name !== name ||
      r[0].footprint?.name !== pkg ||
      !r[0].uuid
    )
      throw Error('Unreviewed device or package')
    codes[supplierId] = { uuid: r[0].uuid, libraryUuid }
  }
  return codes
}
if (mode === 'schematic') {
  await empty()
  await open(page.uuid)
  if ((await C.getAll()).length || (await W.getAll()).length) throw Error('Expected blank page')
  const codes = await resolveDevices()
  const pins = {}
  for (const [ref, x, y, r, bom] of [
    ['R1', 500, 650, 0, true],
    ['C1', 380, 550, 90, false],
    ['C2', 620, 550, 90, false],
  ]) {
    const part = await C.create(
      codes[ref[0] === 'C' ? 'C77029' : 'C21189'],
      x,
      y,
      undefined,
      r,
      false,
      bom,
      true,
    )
    if (!part || !(await C.modify(part, { designator: ref, addIntoBom: bom, addIntoPcb: true })))
      throw Error('Symbol ' + ref)
    for (const p of await C.getAllPinsByPrimitiveId(part.getState_PrimitiveId()))
      pins[ref + p.getState_PinNumber()] = [p.getState_X(), p.getState_Y()]
  }
  const wire = async (net, coords) => {
    if (!(await W.create(coords, net))) throw Error('Wire')
  }
  // Connect the actual symbol pins, applying each label only once.
  const a = pins.C11[0],
    b = pins.C21[0],
    y = pins.R12[1]
  await wire('RF', [...pins.R11, a, y, ...pins.C12])
  await wire('ANT_FEED', [...pins.R12, b, y, ...pins.C22])

  await wire('GND', [...pins.C11, a, 450, b, 450, ...pins.C21])
  // The library values stay visible on DNP symbols. State the fitted BOM on the page.
  const notes = __CLI__.args.notes
  for (const [y, label, size, bold] of notes) {
    if (!(await eda.sch_PrimitiveText.create(430, y, label, 0, '#164B59', null, size, bold)))
      throw Error('Assembly note')
  }

  await eda.sch_Document.waitForAllDocsConsistent()
  if (!(await eda.sch_Document.save())) throw Error('Schematic save failed')
  return await captureSchematic()
}
const getpins = async () => {
  const res = {}
  for (const d of await pc.getAll()) {
    const pid = d.getState_PrimitiveId()
    if (!pid || Object.hasOwn(res, d.getState_Designator())) throw Error('Ambiguous component')
    res[d.getState_Designator()] = {
      pid,
      unique: d.getState_UniqueId(),
      bom: d.getState_AddIntoBom(),
      x: d.getState_X(),
      y: d.getState_Y(),
      angle: d.getState_Rotation(),
      layer: d.getState_Layer(),
      pkg: d.getState_Footprint(),
      pins: (await pc.getAllPinsByPrimitiveId(pid)).map((p) => ({
        n: p.getState_PadNumber(),
        net: p.getState_Net(),
        x: p.getState_X(),
        y: p.getState_Y(),
        r: p.getState_Rotation(),
        pad: p.getState_Pad(),
        layer: p.getState_Layer(),
      })),
    }
  }
  return res
}
const makeRadiator = async () => {
  const points = [
    7, 7, 8, 7, 8, 3, 10, 3, 10, 6, 14, 6, 14, 3, 16, 3, 16, 6, 20, 6, 20, 3, 22, 3, 22, 2, 19, 2,
    19, 5, 17, 5, 17, 2, 13, 2, 13, 5, 11, 5, 11, 2, 3, 2, 3, 6.75, 4, 6.75, 4, 3, 7, 3, 7, 7,
  ]
  const p = points.map((v, i) => m(i % 2 ? -v : v))
  p.splice(2, 0, 'L')
  if (!(await F.create(1, eda.pcb_MathPolygon.createPolygon(p), 'ANT_FEED', 0)))
    throw Error('radiator')
}
const exportFile = async (file) => {
  if (!file) throw Error('No manufacturing file')
  return new Promise((resolve, reject) => {
    const f = new FileReader()
    f.onload = () => resolve(f.result.split(',')[1])
    f.onerror = reject
    f.readAsDataURL(file)
  })
}

if (!['layout', 'resync', 'read', 'bridge'].includes(mode)) throw Error('Unexpected stage')
let schematic, tieId, created, faultId
if (mode === 'layout' || mode === 'resync') {
  if (mode === 'layout') await empty()
  await open(page.uuid)
  schematic = await captureSchematic()
  await open(id)
  if (mode === 'layout') {
    const catalog = await resolveDevices()
    for (const [uniqueId, row] of Object.entries(JSON.parse(schematic.list).components)) {
      const ref = row.props.Designator,
        [layer, x, y, rotation] = poses[ref]
      const component = await pc.create(
        catalog[row.props['Supplier Part']],
        layer,
        m(x),
        m(-y),
        rotation,
        false,
      )
      if (
        !component ||
        !(await pc.modify(component, { uniqueId, designator: ref, addIntoBom: ref === 'R1' }))
      )
        throw Error('Native placement failed')
    }
    created = await getpins()
    if (Object.keys(created).length !== 3) throw Error('Missing native placement')
    for (const [uniqueId, row] of Object.entries(JSON.parse(schematic.list).components)) {
      if (created[row.props.Designator].unique !== uniqueId) throw Error('Unconfirmed identity')
    }
  }
  await eda.pcb_Document.importChanges(sheet.uuid, true)
  for (let k = 0; k < 20; k++) {
    await pause(250)
    if ((await pc.getAll()).length === 3) break
  }
  verifyNets(await eda.pcb_Net.getNetlist('JLCEDA'))
}
if (mode === 'layout') {
  const pins = await getpins()
  for (const [ref, d] of Object.entries(created)) {
    if (pins[ref]?.pid !== d.pid || pins[ref].unique !== d.unique)
      throw Error('Replaced during sync ' + ref)
  }
  for (const [ref, [layer, x, y, rotation]] of Object.entries(poses)) {
    if (!(await pc.modify(pins[ref].pid, { layer, x: m(x), y: m(-y), rotation })))
      throw Error('Cannot position ' + ref)
  }
  if (!(await O.create('', 11, rect(0, 0, 23, 45), m(0.1)))) throw Error('outline')
  for (const [i, [net, x, y, h, d]] of g.vias.entries())
    if (!(await V.create(i === 0 ? 'ANT_FEED' : net, m(x), m(-y), m(h), m(d)))) throw Error('via')
  const lines = g.lines.map((a) => a.slice())
  lines[0][0] = lines[1][0] = 'ANT_FEED'
  lines[1][5] = 11.15
  lines[2][3] = 12.65
  lines[4][2] = lines[5][2] = 8.9
  for (const [net, k, x, y, u, v, w] of lines)
    if (!(await L.create(net, k, m(x), m(-y), m(u), m(-v), m(w)))) throw Error('trace')
  await makeRadiator()
  if (!(await F.create(1, rect(3, 8, 1, 1), 'GND', 0))) throw Error('ground tab')
  const tie = await F.create(1, rect(3, 6.25, 1, 2.25), '', 0)
  if (!tie) throw Error('bridge')
  tieId = tie.getState_PrimitiveId()
  for (const [i, [k, net, x, y, d, h]] of g.pads.slice(0, 3).entries()) {
    if (
      !(await D.create(
        k,
        String(i + 1),
        m(x),
        m(-y),
        0,
        ['RECT', m(d), m(h), 0],
        net,
        null,
        0,
        0,
        0,
        false,
        0,
      ))
    )
      throw Error('pad')
  }
  for (const [k, x, y, w, h] of [
    [1, 1, 8, 21, 36],
    [2, 4, 8.5, 8, 10.7],
  ]) {
    if (!(await G.create('GND', k, rect(x, y, w, h), 'solid', false, 'GND' + k, 1, m(0.15), false)))
      throw Error('pour failed')
  }
}
if (mode === 'bridge') {
  // Deliberate fault on the separate, disposable negative-control clone only.
  if (!__CLI__.args.faultControl || !(await eda.pcb_Drc.check(true, false, false)))
    throw Error('Invalid fault control')
  const track = await L.create('GND', 2, m(7.5), m(-9.5), m(8.9), m(-9.5), m(0.3))
  faultId = track?.getState_PrimitiveId()
  if (!faultId) throw Error('Bridge not created')
}
const pours = await G.rebuildAllCopperRegions()
if (mode !== 'read' && mode !== 'bridge' && !(await eda.pcb_Document.save()))
  throw Error('PCB save failed')
const pass = await eda.pcb_Drc.check(true, false, false)
const list = await eda.pcb_Net.getNetlist('JLCEDA')
verifyNets(list)
const result = {
  pass,
  tieId,
  created,
  faultId,
  pours: pours.length,
  schematic,
  pins: await getpins(),
  list,
  drc: pass ? null : await eda.pcb_Drc.checkDetailed(),
}
if (pass && mode === 'read') {
  const mf = eda.pcb_ManufactureData
  result.bom = await exportFile(await mf.getBomFile('Trial', 'csv'))
  result.placement = await exportFile(await mf.getPickAndPlaceFile('Trial', 'csv', 'mm'))
  result.gerber = await exportFile(await mf.getGerberFile('Trial'))
  await open(page.uuid)
  result.drawing = await exportFile(await eda.sch_ManufactureData.getPngFile('Trial', { width: 1400 }))
}
return result
