/* Public Pages mock. Fetch only the repository's fictional JSON fixture:
   no real GitHub calls, login, private tasks, runtime or agent dispatch. */
(() => {
  'use strict';
  const main = document.querySelector('#main-content');
  const loadStatus = document.querySelector('#dc-load-status');
  const sections = [
    ['Workspace',[['overview','▦','Overview'],['tasks','▤','Work items'],['conversations','□','Conversations'],['activity','◷','Activity']]],
    ['Resources',[['agents','✧','Agents'],['repositories','▱','Repositories']]],
    ['Control',[['governance','◇','Security & limits']]]
  ];
  const views = Object.fromEntries(sections.flatMap(([,items]) => items.map(([key,icon,label]) => [key,{icon,label}])));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const e = escape;
  let data;
  const link = (view, label, extra = '') => '<a href="' + e(href(view)) + '" ' + extra + '>' + e(label) + '</a>';
  let state = {view:'overview',project:'',q:'',status:'',task:'',mode:'list'};
  // Keep context in navigable URLs. Back/forward and deep links work without a router framework.
  function href(view, overrides = {}) {
    const next = {project:state.project, ...overrides};
    const params = new URLSearchParams();
    for (const [key,val] of Object.entries(next)) if (val) params.set(key,val);
    return '#' + view + (params.size ? '?' + params.toString() : '');
  }
  function readState() {
    const [view,query = ''] = location.hash.slice(1).split('?');
    const p = new URLSearchParams(query);
    const project = p.get('project') || '';
    return {view:views[view] ? view : 'overview',
      project:data.projects.some(item=>item.id===project) ? project : '',
      q:(p.get('q') || '').slice(0,100), status:p.get('status')==='attention'||data.statuses.some(([s])=>s===p.get('status')) ? p.get('status') : '',
      task:(p.get('task') || '').slice(0,40), mode:p.get('mode')==='board' ? 'board' : 'list'};
  }
  function navItem(key, short=false) {
    const item = views[key], label=short && key==='conversations'?'Threads':item.label;
    return '<a class="dc-nav-link" href="' + e(href(key)) + '"'+(state.view===key?' aria-current="page"':'')+'><span class="dc-nav-icon" aria-hidden="true">'+e(item.icon)+'</span>'+e(label)+'</a>';
  }
  function nav() {
    const markup = sections.map(([group,items]) => '<span class="dc-nav-heading">'+e(group)+'</span>'+items.map(([key])=>navItem(key)).join('')).join('');
    document.querySelectorAll('[data-demo-nav]').forEach(node=>node.innerHTML=markup);
    document.querySelector('[data-demo-quick-nav]').innerHTML=['overview','tasks','conversations','agents'].map(key=>navItem(key,true)).join('');
    document.querySelector('#dc-current-view').textContent=views[state.view].label;
  }
  function tag(label, status='') { return '<span class="dc-tag dc-state-'+e(status)+'">'+e(label)+'</span>'; }
  function record(icon,title,subtitle,badge,content) {
    return '<details class="dc-record"><summary><span class="dc-record-icon" aria-hidden="true">'+e(icon)+'</span><span class="dc-record-copy"><strong>'+e(title)+'</strong><small>'+e(subtitle)+'</small></span>'+badge+'<span class="dc-chevron" aria-hidden="true">›</span></summary><article class="dc-record-detail">'+content+'</article></details>';
  }
  function defs(items) { return '<dl>'+items.map(([key,value])=>'<div><dt>'+e(key)+'</dt><dd>'+e(value)+'</dd></div>').join('')+'</dl>'; }
  function button(url,label,primary=false) {return '<a class="dc-button'+(primary?' dc-button-primary':'')+'" href="'+e(url)+'">'+e(label)+'</a>';}
  function empty(title,desc) { return '<div class="dc-empty-state"><h2>'+e(title)+'</h2><p>'+e(desc)+'</p></div>'; }
  function panel(title,content,view) {return '<section class="dc-panel"><header class="dc-panel-head"><h2>'+e(title)+'</h2>'+(view?link(view,'View all →'):'')+'</header>'+content+'</section>';}
  function projectSelector(){
    return '<div class="dc-filter-field dc-context-select"><label for="project-scope">Project scope</label><select id="project-scope"><option value="">All projects</option>'+data.projects.map(p=>'<option value="'+e(p.id)+'"'+(p.id===state.project?' selected':'')+'>'+e(p.name)+'</option>').join('')+'</select></div>';
  }
  function head(title,description){return '<header class="dc-page-head"><div><h1>'+e(title)+'</h1><p>'+e(description)+'</p></div>'+projectSelector()+'</header>';}
  const notice = text => '<div class="dc-notice">'+text+'</div>';
  const scoped = items => items.filter(x=>!state.project || x.project===state.project);
  function taskCard(task) {
    const auth = task.auth_provider ? '<div class="dc-auth-help"><strong>Example authentication pause</strong><p>Manual provider sign-in in a trusted SSH session, using the same non-root Linux account. No credentials or device codes may be entered here.</p></div>' : '';
    return record('▤',task.title,task.id+' · '+task.repository,tag(task.status_label,task.status),
      '<p>'+e(task.description)+'</p>'+defs([['Repository',task.repository],['Agent',task.agent],['Status',task.status_label],['Next step',task.next_step]])+auth+
      button(href('conversations',{task:task.id}),'Related conversations')+'<p>Fictional example · No execution available</p>');
  }
  function threadCard(thread) {
    const messages = thread.messages.map(m=>'<div class="dc-message"><header><strong>'+e(m.actor)+' <small>'+e(m.role)+'</small></strong><time>'+e(m.time)+'</time></header><p>'+e(m.text)+'</p></div>').join('');
    return record('□',thread.title,thread.task+' · '+thread.messages.length+' example messages',tag(thread.topic),
      '<p>Fictional conversation · '+e(thread.id)+'</p>'+messages+button(href('tasks',{q:thread.task}),'View related work item'));
  }
  function agentCard(agent) {
    return record(agent.name.slice(0,1),agent.name,agent.role,tag('Not connected'),
      '<p>'+e(agent.summary)+'</p>'+defs([['Category',agent.category],['Potential fit',agent.appropriate_for],['Boundary',agent.guardrail]])+'<p>Illustrative profile · No dispatch available</p>');
  }
  function eventCard(event) {
    return '<div class="dc-event"><span class="dc-event-marker" aria-hidden="true"></span><div><strong>'+e(event.title)+'</strong><p>'+e(event.detail)+'</p><time>'+e(event.time)+' · '+e(event.actor)+' · '+'<a href="'+e(href('tasks',{q:event.task}))+'">'+e(event.task)+'</a>'+'</time></div></div>';
  }
  function metric(view,label,value,caption,attention=false,overrides={}) {
    return '<a class="dc-metric" href="'+e(href(view,overrides))+'"><span>'+e(label)+'</span><strong'+(attention?' class="dc-attention"':'')+'>'+e(value)+'</strong><small>'+e(caption)+'</small></a>';
  }
  function overview() {
    const tasks=scoped(data.tasks), threads=scoped(data.threads), events=scoped(data.events);
    const attention=tasks.filter(t=>['review','blocked','auth_required','waiting_approval'].includes(t.status));
    return head('Workspace overview','Work, decisions and handoffs in one place.')+
      notice('<strong>Public demonstration.</strong> Fictional records only. No agents or private GitHub bridge connected.')+
      '<div class="dc-metrics">'+metric('tasks','Work items',tasks.length,'Example tasks')+metric('tasks','Needs attention',attention.length,'Review or blocked',true,{status:'attention'})+metric('conversations','Conversations',threads.length,'Task-linked threads')+metric('agents','Connected agents',0,'3 proposed roles')+'</div>'+
      '<div class="dc-dashboard-grid"><div class="dc-stack">'+
      panel('Needs attention',attention.length?attention.map(taskCard).join(''):empty('No attention items','See all work items for this scope.'),'tasks')+
      panel('Conversations',threads.length?threads.map(threadCard).join(''):empty('No example threads','Choose another project.'),'conversations')+
      '</div><div class="dc-stack">'+panel('Recent activity',events.length?events.map(eventCard).join(''):empty('No example activity','Choose another project.'),'activity')+
      panel('Agent roles',data.agents.map(agentCard).join(''),'agents')+
      panel('Repository scope','<div class="dc-panel-inner"><p>Five example projects. No real repository access.</p><p class="dc-status-line">'+button(href('repositories'),'Browse repositories')+'</p></div>')+'</div></div>';
  }
  function tasksView() {
    const tasks=scoped(data.tasks).filter(t=>(!state.status || t.status===state.status || state.status==='attention'&&['review','blocked','auth_required','waiting_approval'].includes(t.status))&&(!state.q||[t.id,t.title,t.repository,t.agent].join(' ').toLowerCase().includes(state.q.toLowerCase())));
    const filter='<form class="dc-filter-form" id="demo-filter"><div class="dc-filter-field dc-filter-grow"><label for="task-query">Search work items</label><input id="task-query" name="q" type="search" maxlength="100" value="'+e(state.q)+'" placeholder="Task, ID, repository or agent"></div><div class="dc-filter-field"><label for="task-status">Status</label><select id="task-status" name="status"><option value="">All statuses</option><option value="attention"'+(state.status==='attention'?' selected':'')+'>Needs attention</option>'+data.statuses.map(([value,label])=>'<option value="'+e(value)+'"'+(value===state.status?' selected':'')+'>'+e(label)+'</option>').join('')+'</select></div><div class="dc-filter-actions"><button class="dc-button dc-button-primary" type="submit">Apply filters</button>'+button(href('tasks',{mode:state.mode}),'Clear')+'</div></form>';
    const toggle='<div class="dc-filter-actions" style="margin-bottom:14px">'+button(href('tasks',{q:state.q,status:state.status}),'List',state.mode==='list')+button(href('tasks',{q:state.q,status:state.status,mode:'board'}),'Board',state.mode==='board')+'</div>';
    const groups=[['Planning',['draft','ready','preparing']],['Attention',['review','auth_required','blocked','waiting_approval','failed']],['Execution & outcome',['running','done','cancelled']]];
    const board='<div class="dc-board">'+groups.map(([title,statuses])=>{const items=tasks.filter(t=>statuses.includes(t.status));return '<section class="dc-board-column"><h2>'+e(title)+tag(items.length)+'</h2>'+(items.length?items.map(taskCard).join(''):empty('No examples',''))+'</section>';}).join('')+'</div>';
    return head('Work items','Filter project work or inspect the example lifecycle.')+notice('<strong>Simulation only.</strong> No agent actions are available.')+filter+toggle+'<p class="dc-filter-count" role="status">Showing '+tasks.length+' of '+scoped(data.tasks).length+' fictional tasks.</p>'+(state.mode==='board'?board:'<section class="dc-panel">'+(tasks.length?tasks.map(taskCard).join(''):empty('No matching tasks','Change the search or filters.'))+'</section>');
  }
  function conversationsView(){
    const threads=scoped(data.threads).filter(t=>!state.task||t.task===state.task);
    return head('Conversations','Task-linked decisions, questions and agent handoffs.')+notice('<strong>Read-only preview.</strong> No actual messages are sent or stored.')+(state.task?'<p class="dc-filter-count">Threads for '+e(state.task)+' · '+link('conversations','All threads')+'</p>':'')+'<section class="dc-panel">'+(threads.length?threads.map(threadCard).join(''):empty('No example threads','There is no fictional conversation for this scope.'))+'</section>';
  }
  function activityView(){const events=scoped(data.events);return head('Activity','Follow handoffs and decisions across the selected project scope.')+notice('<strong>Example activity.</strong> This is not a live audit trail.')+'<section class="dc-panel">'+(events.length?events.map(eventCard).join(''):empty('No example activity','Choose another project.'))+'</section>';}
  function agentsView(){return head('Agents','Potential roles and responsibilities.')+notice('<strong>Concept only.</strong> No worker connection or model availability has been verified.')+'<div class="dc-stack">'+panel('Coordination','<div class="dc-panel-inner"><h3>ChatGPT</h3><p>Plans work and reviews evidence, but is not an always-on worker or an independent approval authority.</p></div>')+panel('Potential workers',data.agents.map(agentCard).join(''))+'</div>';}
  function reposView(){return head('Repositories','Select a fictional project to focus all task, thread and activity views.')+notice('<strong>Public demo.</strong> These are examples, not discovered GitHub repositories.')+'<div class="dc-panel">'+data.projects.map(p=>record('▱',p.name,p.repo,tag(state.project===p.id?'Selected':'Example'),'<p>'+e(p.description)+'</p>'+button(href('overview',{project:p.id}),'Open project',true))).join('')+'</div>';}
  function governanceView(){return head('Security & limits','Trust boundaries and proposed safeguards.')+notice('<strong>Not operational.</strong> No private control channel or agent runtime is deployed.')+'<div class="dc-card-grid">'+[['Private GitHub bridge','Planned','A separate protected channel is required for real dispatch and evidence.'],['Human approval','Required','An immutable task version must be reviewed and approved. No autonomous merge or deployment.'],['Usage reserve','Unverified','20% reserve is a preference. Actual quota is unknown; no estimated gauge is shown.'],['Worker isolation','Required','Non-root execution, bounded retries and protected workspaces.']].map(([title,status,desc])=>'<section class="dc-panel"><header class="dc-panel-head"><h2>'+e(title)+'</h2>'+tag(status)+'</header><div class="dc-panel-inner"><p>'+e(desc)+'</p></div></section>').join('')+'</div>';}
  const renderers={overview,tasks:tasksView,conversations:conversationsView,activity:activityView,agents:agentsView,repositories:reposView,governance:governanceView};
  function render() {
    state=readState(); nav();
    const dlg=document.querySelector('#dc-detail-dialog'); if(dlg.open) dlg.close();
    main.innerHTML=renderers[state.view]();
    document.title=views[state.view].label+' · Dev Coordination Hub demo';
    window.scrollTo(0,0);
  }
  document.addEventListener('change',event=>{
    if(event.target.id==='project-scope') location.hash=href(state.view,{project:event.target.value,q:state.q,status:state.status,mode:state.mode==='board'?'board':''});
  });
  document.addEventListener('submit',event=>{
    if(event.target.id!=='demo-filter') return;
    event.preventDefault();const form=new FormData(event.target);
    location.hash=href('tasks',{q:String(form.get('q')||'').trim(),status:form.get('status'),mode:state.mode==='board'?'board':''});
  });
  window.addEventListener('hashchange',()=>{if(data){render();main.focus({preventScroll:true});}});
  async function load() {
    loadStatus.hidden=false;
    try {
      const response=await fetch('backend/dashboard/static/dashboard/data/workspace.json',{cache:'no-store'});
      if(!response.ok) throw new Error('Could not fetch examples');
      data=await response.json();
      if(!Array.isArray(data.tasks)||!Array.isArray(data.projects)||!Array.isArray(data.threads)) throw new Error('Unexpected demo data');
      render();
    } catch(error) {
      main.innerHTML='<div class="dc-error" role="alert">Demo data could not be loaded. Serve the repository with an HTTP server. <button type="button" class="dc-button" id="demo-retry">Retry</button></div>';
      document.querySelector('#demo-retry').addEventListener('click',load);
    } finally {loadStatus.hidden=true;}
  }
  load();
})();
