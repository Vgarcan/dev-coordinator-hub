/* GitHub Pages uses one relative GET for the shared examples. All routes are
   bookmarks under the repository subpath. No credentials or private API calls. */
(() => {
  'use strict';
  const main = document.querySelector('#main-content');
  const loading = document.querySelector('#dc-load-status');
  const e = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
  const attention = ['review', 'blocked', 'auth_required', 'waiting_approval', 'failed'];
  const needsReview = item => attention.includes(item.status);
  const views = {
    projects: ['Projects','layers'], overview: ['Cockpit','grid'], activity: ['Activity','activity'],
    governance: ['Security & limits','shield']
  };
  let data, state;
  const scoped = items => items.filter(row => !state.project || row.project === state.project);
  const projectName = id => data.projects.find(p => p.id === id)?.name || 'All projects';
  const icon = (name, cls='') => '<i class="'+cls+'" data-glyph="'+e(name)+'" aria-hidden="true"></i>';

  function href(view, changes={}) {
    const p = new URLSearchParams();
    for (const [key, value] of Object.entries({project:state.project, ...changes})) {
      if (value) p.set(key, value);
    }
    const query = p.toString();
    return '#' + view + (query ? '?' + query : '');
  }
  function readState() {
    const [key, search=''] = location.hash.slice(1).split('?');
    const p = new URLSearchParams(search);
    const project = p.get('project');
    const view = Object.hasOwn(views,key) ? key : 'overview';
    const status = p.get('status');
    return {view, project:data.projects.some(row => row.id === project) ? project : '',
      q:(p.get('q') || '').slice(0,100).trim(),
      status:status === 'attention' || data.statuses.some(([id]) => status === id) ? status : '',
      task:(p.get('task') || '').slice(0,40), story:(p.get('story') || '').slice(0,40),
      sprint:(p.get('sprint') || '').slice(0,40), mode:p.get('mode') === 'board' ? 'board' : 'list'};
  }
  function navItem(key) {
    const [label, glyph] = views[key] || [key, 'layers'];
    const active = state.view === key;
    return '<a class="dc-nav-link" data-dc-nav href="'+e(href(key))+'"'+(active?' aria-current="page"':'')+'>'+
      icon(glyph)+e(label)+'</a>';
  }
  function nav() {
    const primary = ['overview','activity','governance'].map(key => navItem(key)).join('');
    document.querySelector('[data-demo-primary]').innerHTML = primary;
    const menu = navItem('overview') + data.modules.map(group =>
      '<span class="dc-nav-heading">'+e(group.label)+'</span>'+group.items.map(([key])=>navItem(key)).join('')
    ).join('') + '<span class="dc-nav-heading">Workspace</span>'+navItem('projects')+navItem('activity')+navItem('governance');
    document.querySelector('[data-demo-nav]').innerHTML = menu;
    const quick=document.querySelector('[data-demo-quick-nav]');
    for(const anchor of quick.querySelectorAll('a[data-view]')) {
      const key=anchor.dataset.view;
      anchor.href=href(key);
      if(state.view===key || (state.view==='board' && key==='tasks')) anchor.setAttribute('aria-current','page');
      else anchor.removeAttribute('aria-current');
    }
    document.querySelector('.dc-brand').href = href('overview');
  }
  const link = (url, label, cls='') => '<a class="'+cls+'" href="'+e(url)+'">'+e(label)+'</a>';
  const button = (url, label, primary=false) => link(url,label,'dc-button'+(primary?' dc-button-primary':''));
  const tag = (label, status='') => '<span class="dc-tag dc-state-'+e(status)+'">'+e(label)+'</span>';
  const notice = text => '<div class="dc-notice">'+text+'</div>';
  const empty = text => '<p class="dc-empty-state">'+e(text)+'</p>';
  const list = (items, render, fallback) => items.length ? items.map(render).join('') : empty(fallback);
  const panel = (title, content, url) => '<section class="dc-panel"><header class="dc-panel-head"><h2>'+
    title+'</h2>'+(url ? link(url,'View all →') : '')+'</header>'+content+'</section>';
  const defs = items => '<dl>'+items.map(([k,v])=>'<div><dt>'+e(k)+'</dt><dd>'+e(v)+'</dd></div>').join('')+'</dl>';
  function record(glyph,title,subtitle,badge,content) {
    return '<details class="dc-record"><summary>'+icon(glyph,'dc-record-icon')+
      '<span class="dc-record-copy"><strong>'+e(title)+'</strong><small>'+e(subtitle)+'</small></span>'+
      badge+'<span class="dc-chevron" aria-hidden="true">›</span></summary>'+
      '<article class="dc-record-detail">'+content+'</article></details>';
  }
  function selector() {
    return '<div class="dc-filter-field dc-context-select"><label for="project-scope">Project scope</label>'+
      '<select id="project-scope"><option value="">All projects</option>'+
      data.projects.map(p=>'<option value="'+e(p.id)+'"'+(p.id===state.project?' selected':'')+'>'+e(p.name)+'</option>').join('')+'</select></div>';
  }
  function head(label, scope=true) {
    return '<div class="dc-crumb">'+link(href('overview'),'← Cockpit')+' / '+e(projectName(state.project))+
      '<span class="dc-demo-label">Demo</span></div>'+
      '<header class="dc-page-head"><h1>'+e(label)+'</h1>'+(scope?selector():'')+'</header>';
  }

  function taskDetail(task) {
    const auth = task.auth_provider ? '<div class="dc-auth-help"><strong>Example authentication pause</strong>'+
      '<p>Sign-in belongs in a trusted terminal. Never enter credentials or device codes here.</p></div>' : '';
    const args = {project:task.project};
    return '<p>'+e(task.description)+'</p>'+defs([['Work item', task.id],['Repository',task.repository],
        ['Agent',task.agent],['Status',task.status_label],['Next step',task.next_step]])+auth+
      button(href('stories',{...args,story:task.story}),'User story · '+task.story)+
      button(href('conversations',{...args,task:task.id}),'Related conversations');
  }
  function taskCard(task) {
    return record('list',task.title,task.id+' · '+projectName(task.project),tag(task.status_label,task.status),
      taskDetail(task));
  }
  function gallery(items=[]) {
    const allowed=new Set(['work-390.jpg','work-1280.jpg']);
    return '<div class="dc-evidence-grid">'+items.filter(item=>allowed.has(item.file)).map(item=>{
      const url='backend/dashboard/static/dashboard/evidence/'+item.file;
      return '<figure><a href="'+url+'" target="_blank" rel="noopener"><img loading="lazy" src="'+url+'" alt="'+e(item.caption)+'"></a><figcaption>'+e(item.caption)+'</figcaption></figure>';
    }).join('')+'</div>';
  }
  function messageList(thread) {
    return thread.messages.map(m=>'<div class="dc-message"><header><strong>'+e(m.actor)+
      ' <small>'+e(m.role)+'</small></strong><time>'+e(m.time)+'</time></header><p>'+e(m.text)+'</p>'+gallery(m.evidence)+'</div>').join('');
  }
  function threadCard(thread) {
    const messages=messageList(thread);
    return record('chat',thread.title,thread.task+' · '+thread.messages.length+' messages',tag(thread.topic),
      '<p>Sample thread · '+e(thread.id)+'</p>'+messages+
      button(href('tasks',{project:thread.project,q:thread.task}),'View related work item'));
  }
  function agentCard(agent) {
    return record('users',agent.name,agent.role,tag('Not connected'),
      '<p>'+e(agent.summary)+'</p>'+defs([['Category',agent.category],['Potential fit',agent.appropriate_for],['Boundary',agent.guardrail]]));
  }
  function eventCard(event) {
    return '<div class="dc-event"><span class="dc-event-marker" aria-hidden="true"></span><div><strong>'+
      e(event.title)+'</strong><p>'+e(event.detail)+'</p><time>'+e(event.time)+' · '+e(event.actor)+' · '+
      link(href('tasks',{project:event.project,q:event.task}),event.task)+'</time></div></div>';
  }

  function overview() {
    const tasks=scoped(data.tasks), queue=tasks.filter(needsReview);
    const active=scoped(data.sprints).filter(s=>s.state==='Active').length;
    const threads=scoped(data.threads).length;
    const captions = {
      timeline:'Sprint schedule', stories:scoped(data.stories).length+' in scope',
      sprints:active+' active', tasks:tasks.length+' in scope',
      board:tasks.filter(t=>t.status==='done').length+' of '+tasks.length+' complete',
      repositories:state.project?'1 project source':data.projects.length+' project sources',
      conversations:threads+' discussion'+(threads===1?'':'s'),
      agents:data.agents.length+' worker profiles', api:'Integration guide'
    };
    const groups=data.modules.map(group=>'<section class="dc-'+e(group.key)+'"><h2>'+e(group.label)+'</h2>'+
      '<div class="dc-tiles">'+group.items.map(([key,label,glyph])=>
        '<a class="dc-tile" href="'+e(href(key))+'">'+icon(glyph,'dc-tile-icon')+
        '<span><strong>'+e(label)+'</strong><small>'+e(captions[key])+'</small></span>'+icon('next')+'</a>'
      ).join('')+'</div></section>').join('');
    return '<header class="dc-banner"><canvas aria-hidden="true"></canvas><div><h1>Project cockpit</h1><span class="dc-demo-label">Demo</span><p>'+
      active+' active sprint'+(active===1?'':'s')+' <span>·</span> '+queue.length+' item'+(queue.length===1?'':'s')+
      ' requiring attention</p></div>'+selector()+'</header><nav class="dc-launcher" aria-label="Cockpit modules">'+groups+
      '</nav><div class="dc-dashboard-grid">'+
      panel('Needs attention <span class="dc-count">'+queue.length+'</span>',
        list(queue.slice(0,3),taskCard,'Nothing needs attention.'),href('tasks',{status:'attention'}))+
      panel('Recent activity',list(scoped(data.events).slice(0,3),eventCard,'No activity for this project.'),href('activity'))+
      '</div><p class="dc-footnote">Public demo · Fictional data · No agents connected</p>';
  }
  function projectsView(repos=false) {
    const projects = repos && state.project ? data.projects.filter(p=>p.id===state.project) : data.projects;
    return head(repos?'Repositories':'Projects',repos)+
      (repos?notice('Fictional sources. The private Django inventory requires staff access.'):
        '<div class="dc-filter-actions">'+button(href('overview',{project:''}),'All projects')+'</div>')+
      '<section class="dc-panel">'+projects.map(p=>record(repos?'folder-git':'layers',p.name,
        repos?p.repo:p.description,tag(data.stories.filter(s=>s.project===p.id).length+' stories'),
        '<p>'+e(p.description)+'</p><p>'+e(p.repo)+'</p>'+
        button(href('overview',{project:p.id}),'Open project cockpit',true)+
        button(href('stories',{project:p.id}),'User stories')+button(href('sprints',{project:p.id}),'Sprints'))).join('')+'</section>';
  }
  const forStory = story => data.tasks.filter(t=>t.story===story.id);
  const complete = story => forStory(story).length>0 && forStory(story).every(t=>t.status==='done');
  function storiesView() {
    const rows = scoped(data.stories).filter(s=>(!state.sprint || (s.sprint || 'backlog')===state.sprint)
      && (!state.story || s.id===state.story));
    return head('User stories')+'<div class="dc-filter-actions">'+button(href('stories'),'All stories',!state.sprint&&!state.story)+
      button(href('stories',{sprint:'backlog'}),'Backlog',state.sprint==='backlog')+
      (state.sprint||state.story?tag(state.sprint||state.story):'')+'</div><section class="dc-panel">'+
      list(rows,s=>record('book',s.title,s.id+' · '+projectName(s.project)+' · '+s.points+' pts · '+(s.sprint||'Backlog'),
        tag(complete(s)?'Done':s.sprint?'Planned':'Backlog',complete(s)?'done':''),
        '<p>'+e(s.goal)+'</p><div><h3>Acceptance criteria</h3><p>'+e(s.criteria)+'</p></div>'+
        '<section><h3>Screenshot evidence</h3>'+gallery(s.evidence)+'<div data-evidence-draft></div></section>'+
        button(href('tasks',{project:s.project,story:s.id}),'Work items ('+forStory(s).length+')',true)+
        (s.sprint?button(href('sprints',{project:s.project,sprint:s.sprint}),'View sprint · '+s.sprint):'<p>Backlog · No sprint assigned</p>')),
      'No stories match this scope.')+'</section>';
  }
  // Inclusive UTC day boundaries keep a sprint the same length in every timezone.
  function timelineView() {
    const sprints=scoped(data.sprints).slice().sort((a,b)=>a.start.localeCompare(b.start));
    const backlog=scoped(data.stories).filter(story=>!story.sprint);
    if(!sprints.length) return head('Timeline')+empty('No scheduled sprints.');
    const first=sprints[0].start, last=sprints.map(s=>s.end).sort().at(-1);
    const days=(a,b)=>(Date.parse(b)-Date.parse(a))/86400000;
    const columns=days(first,last)+1;
    const rows=sprints.map(sprint=>{
      const stories=scoped(data.stories).filter(s=>s.sprint===sprint.id);
      const items=stories.flatMap(forStory);
      const attention=items.filter(needsReview).length;
      const finished=stories.filter(complete).length;
      const status=attention?'Needs attention':stories.length && finished===stories.length?'Complete':sprint.state;
      const start=days(first,sprint.start)+1, length=days(sprint.start,sprint.end)+1;
      const issues=items.filter(needsReview).map(task=>'<div class="dc-trace-item">'+
        link(href('tasks',{project:task.project,q:task.id}),task.id+' · '+task.title)+
        tag(task.status_label,task.status)+'<p>'+e(task.next_step)+'</p></div>').join('');
      return '<article class="dc-schedule-row"><a class="dc-period" href="'+e(href('stories',{project:sprint.project,sprint:sprint.id}))+'">'+
        '<strong>'+e(projectName(sprint.project)+' · '+sprint.name)+'</strong><span>'+e(sprint.goal)+'</span>'+
        '<small>'+e(sprint.start+' → '+sprint.end)+' · '+finished+'/'+stories.length+' stories complete</small>'+
        '<span class="dc-track" aria-hidden="true" style="--days:'+columns+'"><i style="grid-column:'+start+' / span '+length+'"></i></span>'+
        '<small>'+e(status)+(attention?' · '+attention+' work item'+(attention===1?'':'s')+' to check':'')+'</small><small>View sprint stories →</small></a>'+
        (issues?'<details class="dc-trace"><summary>Inspect '+attention+' flagged work item'+(attention===1?'':'s')+'</summary>'+issues+'</details>':'')+'</article>';
    }).join('');
    return head('Timeline')+'<div class="dc-axis"><b>'+e(first)+'</b><b>'+e(last)+'</b></div>'+
      '<section class="dc-panel">'+rows+'</section><p class="dc-footnote">'+
      link(href('stories',{sprint:'backlog'}),'Backlog · '+backlog.length+' unscheduled stories')+'</p>';
  }
  function sprintsView() {
    const rows = scoped(data.sprints).filter(s=>!state.sprint || s.id===state.sprint);
    return head('Sprints')+(state.sprint?'<div class="dc-filter-actions">'+button(href('sprints'),'All sprints')+'</div>':'')+
      '<section class="dc-panel">'+list(rows,s=>{
        const stories=data.stories.filter(story=>story.sprint===s.id);
        const progress=stories.filter(complete).length+'/'+stories.length+' stories complete';
        return record('cycle',s.name+' · '+s.goal,projectName(s.project)+' · '+s.period+' · '+progress,
          tag(s.state,s.state==='Active'?'ready':''),'<p>'+e(s.id+' · '+s.period+' · '+progress)+'</p>'+
          stories.map(story=>button(href('tasks',{project:s.project,story:story.id}),story.id+' · '+story.title)).join('')+
          button(href('stories',{project:s.project,sprint:s.id}),'View sprint stories',true));
      },'No sprints match this scope.')+'</section>';
  }
  // A task and its latest discussion form one post. All content is fictional.
  function post(task,thread) {
    const name=projectName(task.project);
    const initials=name.split(' ').map(word=>word[0]).join('').slice(0,2);
    let conversation='';
    if(thread?.messages.length) {
      const last=thread.messages.at(-1), count=thread.messages.length;
      conversation='<details class="dc-discussion"><summary><span class="dc-last"><b>'+e(last.actor)+'</b> '+
        e(last.text)+' <time>'+e(last.time)+'</time></span><span class="dc-post-action">'+icon('chat')+count+
        ' message'+(count===1?'':'s')+icon('down')+'</span></summary><div class="dc-discussion-body">'+
        messageList(thread)+'<div data-practice></div>'+
        link(href('conversations',{project:task.project,task:task.id}),'Open in Threads →')+'</div></details>';
    }
    return '<article class="dc-post dc-panel" data-item="'+e(task.id)+'"><details class="dc-record">'+
      '<summary><span class="dc-byline"><span aria-hidden="true" class="dc-monogram dc-project-'+e(task.project)+'">'+
      e(initials)+'</span><span class="dc-source">'+e(name)+'<small>'+e(task.id)+'</small></span>'+
      tag(task.status_label,task.status)+'</span><strong>'+e(task.title)+'</strong><span class="dc-excerpt">'+
      e(task.description)+'</span></summary><article class="dc-record-detail">'+taskDetail(task)+'</article></details>'+
      '<footer>'+conversation+'<a class="dc-post-action dc-story-link" href="'+
      e(href('stories',{project:task.project,story:task.story}))+'">'+icon('book')+e(task.story)+'</a></footer></article>';
  }
  function tasksView() {
    const board=state.mode==='board'||state.view==='board';
    const tasks=scoped(data.tasks).filter(t=>(!state.status || t.status===state.status ||
      state.status==='attention'&&needsReview(t)) && (!state.story||t.story===state.story) &&
      [t.id,t.title,t.repository,t.agent,t.story].join(' ').toLowerCase().includes(state.q.toLowerCase()));
    const view=board?'board':'tasks';
    const args={q:state.q,status:state.status,story:state.story};
    const scopedLink=changes=>href(view,{...args,...changes});
    const layout=(key,label,glyph)=>'<a class="dc-button" href="'+e(href(key,args))+'"'+
      (view===key?' aria-current="page"':'')+'>'+icon(glyph)+e(label)+'</a>';
    const heading='<div class="dc-crumb">'+link(href('overview'),'← Cockpit')+' / '+e(projectName(state.project))+
      '<span class="dc-demo-label">Demo · Fictional data</span></div>';
    const header='<header class="dc-work-head"><h1>Work items</h1><nav class="dc-switch" aria-label="Work layout">'+
      layout('tasks','Feed','list')+layout('board','Board','kanban')+'</nav></header>';
    const options=(values,selected)=>values.map(([value,label])=>'<option value="'+e(value)+'"'+
      (value===selected?' selected':'')+'>'+e(label)+'</option>').join('');
    const filter='<form class="dc-find" id="demo-filter"><div class="dc-search-box">'+
      '<button type="submit" aria-label="Search work items">'+icon('search')+'</button>'+
      '<input type="search" id="task-query" name="q" maxlength="100" placeholder="Search work…" aria-label="Search work items" value="'+
      e(state.q)+'"></div><details class="dc-refine"><summary>'+icon('filter')+'Filters</summary><div class="dc-pop">'+
      '<label>Project<select name="project" id="task-project"><option value="">All projects</option>'+
      options(data.projects.map(p=>[p.id,p.name]),state.project)+'</select></label>'+
      '<label>Status<select name="status" id="task-status"><option value="">All statuses</option>'+
      options([['attention','Needs attention'],...data.statuses],state.status)+'</select></label>'+
      '<button class="dc-button dc-button-primary" type="submit">Apply filters</button>'+
      link(href(view,{project:''}),'Reset all')+'</div></details></form>';
    const shortcuts=[['','All'],['attention','Attention'],['ready','Ready'],['done','Done']];
    const chips='<nav class="dc-chips" aria-label="Quick filters">'+shortcuts.map(([status,label])=>
      '<a href="'+e(scopedLink({status}))+'"'+(state.status===status?' aria-current="page"':'')+'>'+label+'</a>').join('')+
      (shortcuts.some(([id])=>state.status===id)?'':link(scopedLink({status:''}),new Map(data.statuses).get(state.status)+' ×'))+
      (state.story?link(scopedLink({story:''}),state.story+' ×'):'')+
      (state.q?link(scopedLink({q:''}),'“'+state.q+'” ×'):'')+'</nav>';
    const groups=[['Planned',['draft','ready','preparing']],['In progress',['running','review','waiting_approval']],
      ['Blocked',['blocked','failed','auth_required']],['Closed',['done','cancelled']]];
    const threads=new Map(scoped(data.threads).map(thread=>[thread.task,thread]));
    const time=t=>threads.get(t.id)?.messages.at(-1)?.time||'';
    tasks.sort((a,b)=>time(b).localeCompare(time(a)));
    const results=board?'<div class="dc-board">'+groups.map(([title,statuses])=>{
      const items=tasks.filter(t=>statuses.includes(t.status));
      return '<section class="dc-board-column"><h2>'+e(title)+tag(items.length)+'</h2>'+
        list(items,taskCard,'No items')+'</section>';
    }).join('')+'</div>':'<section class="dc-feed" aria-label="Work feed">'+
      (tasks.length?tasks.map(t=>post(t,threads.get(t.id))).join(''):
        '<div class="dc-empty-state">No matching tasks<br>'+button(href(view),'Clear filters')+'</div>')+'</section>';
    const side=board?'':'<aside class="dc-rail">'+panel('Recent activity',
      list(scoped(data.events).slice(0,3),eventCard,'No updates yet.'),href('activity'))+
      '<p>Demo · Fictional tasks and conversations</p></aside>';
    return heading+'<div class="dc-stream'+(board?' dc-wide':'')+'"><div>'+header+filter+chips+
      '<p class="dc-assist" role="status">Showing '+tasks.length+' of '+scoped(data.tasks).length+
      ' example work items.</p>'+results+'</div>'+side+'</div>';
  }
  function conversationsView(){
    const threads=scoped(data.threads).filter(t=>!state.task||t.task===state.task);
    return head('Threads')+notice('Read-only preview · Private agent messages are never shown here.')+
      (state.task?'<p class="dc-filter-count">Threads for '+e(state.task)+' · '+link(href('conversations'),'All threads')+'</p>':'')+
      '<section class="dc-panel">'+list(threads,threadCard,'No example threads for this scope.')+'</section>';
  }
  function agentsView(){
    return head('Agents',false)+notice('No agents connected · These profiles describe potential roles.')+
      '<div class="dc-stack">'+panel('Coordination','<div class="dc-panel-inner"><h3>ChatGPT</h3><p>Plans work and reviews evidence with the owner.</p></div>')+
      panel('Potential workers',data.agents.map(agentCard).join(''))+'</div>';
  }
  function apiView(){
    return head('Agent API')+notice('Private Django integration · GitHub Pages cannot connect to your agents.')+
      '<section class="dc-panel dc-panel-inner dc-api"><h2>Read project context</h2><code>GET /api/v1/projects/'+
      e(state.project||'ui')+'/</code><p>Use context:read to discover sample stories, sprints, work items and thread IDs.</p>'+
      '<h2>Exchange messages and screenshots</h2><code>GET / POST /api/v1/projects/{project}/threads/{thread}/messages/</code>'+
      '<p>Attach PNG or JPEG evidence to a story or your own reply using evidence:write. Read images using evidence:read.</p>'+
      '<p>Read and write grants are separate. Each message has a unique ID. Messages cannot trigger agent execution.</p>'+
      link('https://github.com/Vgarcan/dev-coordinator-hub/blob/main/docs/AGENT_API.md','Integration guide ↗')+'</section>';
  }
  function governanceView(){
    return head('Security & limits',false)+notice('Demo only · No private bridge, agent runtime or credentials on this site.')+
      '<div class="dc-card-grid">'+[['Private communication','Only scoped clients can use the optional Django API.'],
        ['Human approval','The owner approves a specific version of the work before execution.'],
        ['Usage reserve','The 20% reserve is a preference. Actual quota is unknown.'],
        ['Worker isolation','Workers require non-root execution and isolated workspaces.']].map(([title,desc])=>
          panel(title,'<div class="dc-panel-inner"><p>'+e(desc)+'</p></div>')).join('')+'</div>';
  }
  const renderers={overview,tasks:tasksView,board:tasksView,conversations:conversationsView,
    activity:()=>head('Activity')+'<section class="dc-panel">'+list(scoped(data.events),eventCard,'No activity in this scope.')+'</section>',
    agents:agentsView,projects:projectsView,repositories:()=>projectsView(true),governance:governanceView,
    timeline:timelineView,stories:storiesView,sprints:sprintsView,api:apiView};
  function render() {
    state=readState();
    nav();
    document.querySelector('#dc-detail-dialog').close();
    const renderer=renderers[state.view];
    const markup=typeof renderer==='function' ? renderer() :
      head(views[state.view][0])+notice('A workspace update is available. Reload this page to open this module.');
    window.DCHContent.replace(main,markup);
    document.title=views[state.view][0]+' · Dev Coordination Hub';
    document.dispatchEvent(new Event('dc:render'));
    window.scrollTo(0,0);
  }
  document.addEventListener('change',event=>{
    if(event.target.id==='project-scope') location.hash=href(state.view,{project:event.target.value,mode:state.mode==='board'?'board':''});
  });
  document.addEventListener('submit',event=>{
    if(event.target.id!=='demo-filter') return;
    event.preventDefault();
    const form=new FormData(event.target);
    const project=form.get('project');
    event.target.querySelector('.dc-refine').open=false;
    location.hash=href(state.view,{project,q:String(form.get('q')||'').trim(),status:form.get('status'),
      story:project===state.project?state.story:'',mode:state.mode==='board'?'board':''});
  });
  window.addEventListener('hashchange',()=>{
    if(data && location.hash!=='#main-content'){render(); main.focus({preventScroll:true});}
  });
  document.addEventListener('dc:guide-sample',event=>{
    if(!data) return;
    const previous=state;
    try {
      state={...readState(), project:'ui',view:'overview',q:'',story:'',status:'',mode:'list'};
      event.detail.home=overview();
      state.view='tasks';
      event.detail.work=tasksView();
    } finally { state=previous; }
  });
  async function load() {
    loading.hidden=false;
    try {
      const response=await fetch('backend/dashboard/static/dashboard/data/workspace.json?v=8eaf627c9683',{cache:'no-store'});
      if(!response.ok) throw new Error('Could not fetch examples');
      data=await response.json();
      for (const group of data.modules) {
        for (const [key,label,glyph] of group.items) views[key]=[label,glyph];
      }
      render();
      document.querySelectorAll('[data-start-guide]').forEach(button=>{button.disabled=false;});
    } catch(error) {
      data=null;
      console.error(error);
      main.innerHTML='<div class="dc-error" role="alert">Could not load the demo. <button type="button" class="dc-button" id="demo-retry">Retry</button></div>';
      document.querySelector('#demo-retry').addEventListener('click',load);
    } finally {loading.hidden=true;}
  }
  load();
})();
