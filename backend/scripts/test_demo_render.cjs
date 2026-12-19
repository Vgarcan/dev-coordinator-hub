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
  const main={innerHTML:'',focus(){}}, nav={innerHTML:'',querySelectorAll(){return [];}}, label={textContent:''}, status={hidden:true};
  const handlers={};
  const location={hash};
  const document={
    querySelector(selector){return {'#main-content':main,'#dc-load-status':status,
      '[data-demo-quick-nav]':nav,'#dc-current-view':label,'#dc-detail-dialog':{open:false,close(){}},
      '[data-demo-primary]':{},'[data-demo-nav]':{},'.dc-brand':{},
      '#demo-retry':{addEventListener(){}}}[selector];},
    querySelectorAll(){return [nav];}, addEventListener(){}, dispatchEvent(){}, title:''
  };
  const context={document,Event,location,URLSearchParams,FormData,window:{DCHContent:{replace(target,markup){target.innerHTML=markup;}},scrollTo(){},addEventListener(k,v){handlers[k]=v;}},
    fetch:async()=>({ok:!fail,json:async()=>fixture})};
  vm.createContext(context);vm.runInContext(code,context);
  await new Promise(resolve=>setImmediate(resolve));
  return {main,label,location,change(hash){location.hash=hash;handlers.hashchange();}};
}
test('overview contains central work, conversations and truthful status',async()=>{
  const app=await harness();assert.match(app.main.innerHTML,/Project cockpit/);
  assert.match(app.main.innerHTML,/Needs attention/);assert.match(app.main.innerHTML,/Threads/);
  assert.match(app.main.innerHTML,/No agents connected/);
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
  const app=await harness('',data,true);assert.match(app.main.innerHTML,/Could not load the demo/);
  assert.match(app.main.innerHTML,/Retry/);
});
test('nine scoped modules with valid destinations',async()=>{
  const app=await harness('#overview?project=ui');
  const links=[...app.main.innerHTML.matchAll(/class="dc-tile" href="(#\w+\?project=ui)"/g)];
  assert.equal(links.length,9);
  for(const [,href] of links){
    app.change(href);
    assert.match(app.main.innerHTML,/<h1>/);
    assert.doesNotMatch(app.main.innerHTML,/Project cockpit/);
  }
});
test('sprint, backlog and work item links preserve the selected project',async()=>{
  const app=await harness('#stories?project=ui&story=US-124');
  assert.match(app.main.innerHTML,/#sprints\?project=ui&amp;sprint=SP-12/);
  assert.match(app.main.innerHTML,/#tasks\?project=ui&amp;story=US-124/);
  app.change('#sprints?project=ui&sprint=SP-12');
  assert.match(app.main.innerHTML,/1\/2 stories complete/);
  app.change('#stories?project=ui&sprint=backlog');
  assert.match(app.main.innerHTML,/US-127/);
  assert.doesNotMatch(app.main.innerHTML,/US-124|US-042/);
  app.change('#board?project=ui&story=US-124');
  assert.match(app.main.innerHTML,/Showing 2 of 5/);
});
test('Work surfaces conversations, with quick filters and a scoped board',async()=>{
  const app=await harness('#tasks?project=ui&status=attention');
  const html=app.main.innerHTML;
  assert.equal((html.match(/class="dc-post dc-panel"/g)||[]).length,1);
  assert.match(html,/data-item="DEMO-003"/);
  assert.match(html,/3 messages/);
  assert.match(html,/#board\?project=ui&amp;status=attention/);
  assert.match(html,/data-practice/);
  assert.doesNotMatch(html,/data-item="DEMO-004"/);
});
test('an empty example thread leaves the work item visible',async()=>{
  const fixture=structuredClone(data);
  fixture.threads[0].messages=[];
  const app=await harness('#tasks?project=ui&story=US-124',fixture);
  assert.match(app.main.innerHTML,/data-item="DEMO-003"/);
  assert.doesNotMatch(app.main.innerHTML,/class="dc-discussion"/);
});

test('new catalogue module with an older renderer gives a recovery message',async()=>{
  const fixture=structuredClone(data);
  fixture.modules[0].items.push(['future','Future module','calendar']);
  const app=await harness('#future',fixture);
  assert.match(app.main.innerHTML,/Reload this page/);
  app.change('#timeline?project=ui');
  assert.match(app.main.innerHTML,/Inspect 1 flagged work item/);
  assert.match(app.main.innerHTML,/#tasks\?project=ui&amp;q=DEMO-003/);
});
test('evidence uses approved local raster files and escapes captions',async()=>{
  const fixture=structuredClone(data);
  fixture.stories.find(s=>s.id==='US-124').evidence.push(
    {file:'https://invalid.example/image.svg',caption:'External'},
    {file:'work-390.jpg',caption:'<script>unsafe</script>'});
  const app=await harness('#stories?project=ui&story=US-124',fixture);
  assert.match(app.main.innerHTML,/evidence\/work-390.jpg/);
  assert.match(app.main.innerHTML,/&lt;script&gt;unsafe/);
  assert.doesNotMatch(app.main.innerHTML,/invalid.example|<script>/);
});
