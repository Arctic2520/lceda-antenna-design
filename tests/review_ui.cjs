// Exercise the shipped viewer with locally generated test inputs only.
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const { JSDOM, VirtualConsole } = require('jsdom')
const [page, dir] = process.argv.slice(2)
const errors = []
const consoleBridge = new VirtualConsole()
consoleBridge.on('jsdomError', event => errors.push(event.message))
let blob, name
const dom = new JSDOM(fs.readFileSync(page,'utf8'), {
  runScripts:'dangerously', virtualConsole:consoleBridge,
  beforeParse(w){
    Object.assign(w,{TextEncoder,TextDecoder,Blob})
    Object.defineProperty(w.crypto,'subtle',{value:require('node:crypto').webcrypto.subtle})
    w.URL.createObjectURL = b => { blob=b; return 'blob:test' }
    w.URL.revokeObjectURL = () => {}
    w.HTMLAnchorElement.prototype.click = function(){ name=this.download }
  }
})
const w=dom.window
const el=k=>w.document.getElementById(k)
function file(p){
  const data=fs.readFileSync(p)
  return {name:path.basename(p),size:data.length,arrayBuffer:async()=>data.buffer.slice(data.byteOffset,data.byteOffset+data.length)}
}
function files(key){
  const root=path.join(dir,key)
  return fs.readdirSync(root).map(n=>file(path.join(root,n)))
}
async function read(id,download){
  name=blob=null
  el(id).click()
  assert.equal(name,download)
  return JSON.parse(await blob.text())
}
async function run(){
  const results={}
  const cases=JSON.parse(fs.readFileSync(path.join(dir,'checks.json'),'utf8'))
  for(const key of cases){
    if(key.startsWith('demo-')) w.demoCase(key.slice(5))
    else {
      el('plane').value=key==='no-plane'?'':'SMA'
      await w.readFiles(files(key))
    }
    assert.equal(el('file-review').hidden,false,key+' '+el('status').textContent)
    const data=await read('check-save','revb-preflight.json')
    assert.equal(el('check-output').querySelectorAll('tbody tr').length,data.files.length)
    if(!data.decision){
      assert.ok(el('results').hidden,key)
      assert.ok(el('file-review').open,key)
    }
    results[key]=data
  }
  if(cases.length){
    el('plane').value='SMA'
    const earlier=w.readFiles(files('bad'))
    el('clear').click()
    await earlier
    assert.ok(el('file-review').hidden)
    assert.ok(el('check-save').disabled)
    assert.equal(el('check-output').textContent,'')
    el('plane').value='SMA'
    await w.readFiles(files('direct'))
    el('edit').click()
    const count=el('record').elements.namedItem('ufl_mating_count')
    count.value='-1'
    count.dispatchEvent(new w.Event('input',{bubbles:true}))
    assert.ok(el('check-save').disabled)
    count.value='3'
    count.dispatchEvent(new w.Event('input',{bubbles:true}))
    const changed=await read('check-save','revb-preflight.json')
    assert.notEqual(changed.status,'ready')
    assert.equal(changed.source,'file_check')
    el('clear').click()
  }
  assert.deepEqual(errors,[])
  process.stdout.write(JSON.stringify(results))
}
run().catch(e=>{console.error(e,errors);process.exitCode=1}).finally(()=>w.close())
