// Node VM harness for demo view rendering and URL state. No browser or network.
// This does not substitute for responsive rendering, focus or browser tests.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const dir = path.resolve(__dirname, '../dashboard/static/dashboard');
const data = JSON.parse(fs.readFileSync(path.join(dir,'data/workspace.json'),'utf8'));
const code = fs.readFileSync(path.join(dir,'js/demo.js'),'utf8');

async function harness(hash='', fixture=data, fail=false) {
  const main={innerHTML:'',focus(){}}, nav={innerHTML:''}, label={textContent:''}, status={hidden:true};
  const handlers={};
  const location={hash};
  const document={
    querySelector(selector){return {'#main-content':main,'#dc-load-status':status,
      '[data-demo-quick-nav]':nav,'#dc-current-view':label,'#dc-detail-dialog':{open:false},
      '#demo-retry':{addEventListener(){}}}[selector];},
    querySelectorAll(){return [nav];}, addEventListener(){}, title:''
  };
  const context={document,location,URLSearchParams,FormData,window:{scrollTo(){},addEventListener(k,v){handlers[k]=v;}},
    fetch:async()=>({ok:!fail,json:async()=>fixture})};
  vm.createContext(context);vm.runInContext(code,context);
  await new Promise(resolve=>setImmediate(resolve));
  return {main,label,location,change(hash){location.hash=hash;handlers.hashchange();}};
}
test('overview contains central work, conversations and truthful status',async()=>{
  const app=await harness();assert.match(app.main.innerHTML,/Workspace overview/);
  assert.match(app.main.innerHTML,/Needs attention/);assert.match(app.main.innerHTML,/Conversations/);
  assert.match(app.main.innerHTML,/No agents or private GitHub bridge connected/);
});
test('project scope flows through work and threads',async()=>{
  const app=await harness('#overview?project=ui');assert.match(app.main.innerHTML,/DEMO-003/);
  assert.doesNotMatch(app.main.innerHTML,/DEMO-005/);
  app.change('#conversations?project=ui&task=DEMO-003');
  assert.match(app.main.innerHTML,/Review test evidence/);
  assert.doesNotMatch(app.main.innerHTML,/Missing authorisation/);
});
test('attention and board combine with search; empty result is explicit',async()=>{
  const app=await harness('#tasks?status=attention&mode=board&q=Codex');
  assert.match(app.main.innerHTML,/dc-board-column/);assert.match(app.main.innerHTML,/DEMO-005/);
  assert.doesNotMatch(app.main.innerHTML,/DEMO-006/);
  app.change('#tasks?q=not-a-record');assert.match(app.main.innerHTML,/No matching tasks/);
});
test('task-to-thread and thread-to-task links retain project',async()=>{
  const app=await harness('#tasks?project=ui');
  assert.match(app.main.innerHTML,/#conversations\?project=ui&amp;task=DEMO-003/);
  app.change('#conversations?project=ui&task=DEMO-003');
  assert.match(app.main.innerHTML,/#tasks\?project=ui&amp;q=DEMO-003/);
});
test('fixture content and filter input are HTML escaped',async()=>{
  const sample=JSON.parse(JSON.stringify(data));sample.tasks[0].title='<img src=x onerror=alert(1)>';
  const app=await harness('#tasks',sample);assert.match(app.main.innerHTML,/&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.doesNotMatch(app.main.innerHTML,/<img src=x/);
  app.change('#tasks?q=%22%3E%3Cscript%3E');assert.doesNotMatch(app.main.innerHTML,/<script>/);
});
test('failed fetch has actionable error',async()=>{
  const app=await harness('',data,true);assert.match(app.main.innerHTML,/Demo data could not be loaded/);
  assert.match(app.main.innerHTML,/Retry/);
});
