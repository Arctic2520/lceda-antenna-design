// Read the installed viewer only. No remote page, user uploads or network request.
'use strict'
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const { webcrypto } = require('node:crypto')
const page = fs.readFileSync(path.join(__dirname,'../assets/sweep.html'),'utf8')
const scenarios = JSON.parse(fs.readFileSync(0,'utf8'))
const result = {node:process.version,dom:false,checks:{}}

function script(key){
  const re=new RegExp('<script id="'+key+'"[^>]*>([\\s\\S]*?)</script>','g')
  const all=[...page.matchAll(re)]
  assert.equal(all.length,1)
  return all[0][1]
}
function core(){
  const vm=require('node:vm')
  const context=vm.createContext({TextDecoder,TextEncoder,labels:JSON.parse(script('check-labels')),scenarios,result})
  const body=['sweep-core','decision-core','check-core','batches-core'].map(script).join('\n')
  vm.runInContext(body+'\n'+
    'for(const s of scenarios) result.checks[s]=ReviewCheck.fromRun(Bench.example(s),labels)\n'+
    'result.batches=ReviewBatches.demo()',context,{timeout:15000})
}
async function dom(){
  const {JSDOM,VirtualConsole}=require('jsdom')
  const faults=[],vc=new VirtualConsole()
  vc.on('jsdomError',err=>faults.push(err.message))
  let blob,name
  const session=new JSDOM(page,{
    runScripts:'dangerously',virtualConsole:vc,
    beforeParse(w){
      Object.assign(w,{TextDecoder,TextEncoder,Blob})
      Object.defineProperty(w.crypto,'subtle',{value:webcrypto.subtle})
      w.URL.createObjectURL=b=>{blob=b;return 'blob:local'}
      w.HTMLAnchorElement.prototype.click=function(){name=this.download}
      w.URL.revokeObjectURL=()=>{}
    }
  })
  const w=session.window
  const el=id=>w.document.getElementById(id)
  async function exported(id,expected){
    blob=name=null
    el(id).click()
    assert.equal(name,expected)
    return JSON.parse(await blob.text())
  }
  try{
    for(const scenario of scenarios){
      el('demo-case').value=scenario
      el('demo-case').dispatchEvent(new w.Event('change'))
      const data=await exported('check-save','revb-preflight.json')
      assert.equal(el('check-output').querySelectorAll('tbody tr').length,data.files.length)
      assert.equal(data.source,'synthetic')
      result.checks[scenario]=data
    }
    el('batch-demo').click()
    result.batches=await exported('batch-json','revb-batches.json')
    el('clear').click()
    assert.equal(el('check-output').textContent,'')
    assert.ok(el('check-save').disabled&&el('batch-actions').hidden)
    assert.deepEqual(faults,[])
    result.dom=true
  } finally {w.close()}
}
async function main(){
  let installed=false
  try{require.resolve('jsdom');installed=true}catch(e){if(e.code!=='MODULE_NOT_FOUND') throw e}
  if(installed) await dom()
  else core()
  process.stdout.write(JSON.stringify(result))
}
main().catch(e=>{console.error(e);process.exitCode=1})
