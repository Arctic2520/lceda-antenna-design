const {id, mode} = __CLI__.args
let ready=false, pcbs=[]
for(let i=0;i<35;i++) {
  try {
    await eda.dmt_Project.waitForReady(undefined,1200)
    pcbs=await eda.dmt_Pcb.getAllPcbsInfo()
    if(pcbs.some(p=>p.uuid===id)){ready=true;break}
  } catch(e) {}
  await new Promise(r=>setTimeout(r,150))
}
if(!ready) throw Error('Missing expected PCB '+JSON.stringify(pcbs))
const ec=eda.dmt_EditorControl, tab=await ec.openDocument(id)
if (!tab || !await ec.waitForDocumentReady(tab,30000)) throw Error('PCB not ready')
// Validate the new trial board only. No connections are created.
const components=eda.pcb_PrimitiveComponent
const models=[["C21189","0603WAF0000T5E","R0603",7.5,11.9,90],["C77029","GRM1885C1H1R5BA01D","C0603",8.4,14.3,0],["C77029","GRM1885C1H1R5BA01D","C0603",8.4,9.5,0]]
const mil= x=> Math.round(x*10000/.0254)/10000
if (mode==="place"){
  if((await components.getAll()).length || (await eda.pcb_PrimitivePolyline.getAll()).length) throw Error("Expected empty fixture")
  const libraryUuid=await eda.lib_LibrariesList.getSystemLibraryUuid()
  const code={}
  for(const [supplierId,name,foot] of models) {
    if(code[supplierId])continue
    const rows=await eda.lib_Device.searchByProperties({supplierId},undefined,undefined,undefined,5,1)
    if(rows.length!==1 || rows[0].name!==name || rows[0].footprint?.name!==foot || !rows[0].uuid || !libraryUuid)throw Error("Part differs from reviewed device")
    code[supplierId]={uuid:rows[0].uuid,libraryUuid}
  }
  const rect=eda.pcb_MathPolygon.createPolygon(['R',0,0,mil(23),mil(45),0,0])
  if(!await eda.pcb_PrimitivePolyline.create('',11,rect,mil(.1))) throw Error('Outline failed')
  for(const [i,[id,name,pkg,x,y,r]] of models.entries()){
    const c=await components.create(code[id],2,mil(x),mil(-y),r,false)
    if(!c || !await components.modify(c,{designator:["R1","C1","C2"][i],addIntoBom:i===0}))throw Error("Cannot place "+id)
  }
  if(!await eda.pcb_Document.save()) throw Error('Cannot save native fixture')
  return {saved:true}
}
const all=await components.getAll()
const readback=all.map(d=>({ref:d.getState_Designator(),bom:d.getState_AddIntoBom(),x:d.getState_X(),y:d.getState_Y(),layer:d.getState_Layer(),angle:d.getState_Rotation(),footprint:d.getState_Footprint()}))
const pass=await eda.pcb_Drc.check(true,false,false)
const details=pass?null:await eda.pcb_Drc.checkDetailed()
return {readback,pass,details}
