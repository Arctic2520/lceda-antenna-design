const {id, write, geometry:g} = __CLI__.args
let ready=false, pcbs=[], polls=0, listed=false
const until=Date.now()+25000
while(Date.now()<until && polls<100) {
  polls++
  try {
    await eda.dmt_Project.waitForReady(undefined,1200)
    const rows=await eda.dmt_Pcb.getAllPcbsInfo()
    if (!Array.isArray(rows)) throw Error('Expected PCB list')
    pcbs=rows
    listed=true
    if(pcbs.some(p=>p.uuid===id)){ready=true;break}
  } catch(e) {listed=false}
  if (pcbs.length) break
  await new Promise(r=>setTimeout(r,250))
}
if(!listed) throw Error('PCB list unavailable')
if(!ready) throw Error('Missing expected PCB '+JSON.stringify(pcbs))
const ec=eda.dmt_EditorControl, tab=await ec.openDocument(id)
if (!tab || !await ec.waitForDocumentReady(tab,30000)) throw Error('PCB not ready')
const L=eda.pcb_PrimitiveLine, V=eda.pcb_PrimitiveVia, F=eda.pcb_PrimitiveFill, P=eda.pcb_PrimitivePolyline
const m=x=>Math.round(x/.0254*10000)/10000
const rect=(x,y,w,h)=>eda.pcb_MathPolygon.createPolygon(['R',m(x),m(-y),m(w),m(h),0,0])
if(write) {
  if ((await L.getAll()).length || (await F.getAll()).length || (await P.getAll()).length || (await V.getAll()).length) throw Error('Expected blank document')
  if(!await P.create('',11,rect(0,0,...g.board_mm),m(.1))) throw Error('No outline')
  for (const [net,x,y,h,d] of g.vias||[]) if(!await V.create(net,m(x),m(-y),m(h),m(d))) throw Error('Via failed')
  for (const [net,k,x,y,u,v,w] of g.lines||[]) if(!await L.create(net,k,m(x),m(-y),m(u),m(-v),m(w))) throw Error('Line failed')
  for (const [k,net,x,y,w,h] of g.fills||[]) if(!await F.create(k,rect(x,y,w,h),net,0)) throw Error('Fill failed')
  for(const [k,net,x,y,d,h] of g.pads) {
    if(!await eda.pcb_PrimitivePad.create(k,String(g.pads.findIndex(a=>a[0]===k&&a[2]===x&&a[3]===y)+1),m(x),m(-y),0,h?['RECT',m(d),m(h),0]:['ELLIPSE',m(d),m(d)],net,null,0,0,0,false,0)) throw Error('Pad failed')
  }
  // Pro already reflects bottom-layer text. A second mirror reverses the plotted legend.
  for(const [k,x,y,label] of g.legend||[]) {
    const item=await eda.pcb_PrimitiveString.create(k,m(x),m(-y),label,'default',m(1),m(.16),5,0,false,0,false,false)
    if(!item) throw Error('Legend failed')
  }
  if(!await eda.pcb_Document.save()) throw Error('Save failed')
  return {saved:true}
}
const pass=await eda.pcb_Drc.check(true,false,false)
const details=pass?null:await eda.pcb_Drc.checkDetailed()
const lines=(await L.getAll()).map(t=>[t.getState_Net(),t.getState_Layer(),t.getState_StartX(),t.getState_StartY(),t.getState_EndX(),t.getState_EndY(),t.getState_LineWidth()])
const fills=(await F.getAll()).map(t=>[t.getState_Layer(),t.getState_Net(),t.getState_ComplexPolygon().getSource()])
const outlines=(await P.getAll()).filter(t=>t.getState_Layer()===11).map(t=>t.getState_Polygon().getSource())
const vias=(await V.getAll()).map(t=>[t.getState_Net(),t.getState_X(),t.getState_Y(),t.getState_HoleDiameter(),t.getState_Diameter()])
let gerber=null
if(pass && !__CLI__.args.inspectOnly) {
 const zip=await eda.pcb_ManufactureData.getGerberFile('AntennaGeometry')
 if(!zip) throw Error('No Gerber')
 gerber=await new Promise((resolve,reject)=>{const f=new FileReader();f.onload=()=>resolve(f.result.split(',')[1]);f.onerror=reject;f.readAsDataURL(zip)})
}
const pads=(await eda.pcb_PrimitivePad.getAll()).map(t=>[t.getState_Layer(),t.getState_Net(),t.getState_X(),t.getState_Y(),t.getState_Pad()[1],...(t.getState_Pad()[0]==='RECT'?[t.getState_Pad()[2]]:[])])
const legend=g.legend?(await eda.pcb_PrimitiveString.getAll()).map(t=>[t.getState_Layer(),t.getState_X(),t.getState_Y(),t.getState_Text(),t.getState_Mirror()]):[]
return {pads,pass,details,lines,fills,outlines,vias,gerber,legend,ready_polls:polls}
