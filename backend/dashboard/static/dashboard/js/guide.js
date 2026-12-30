/* Local practice and the opt-in tour. Text never enters a request or storage. */
(() => {
  'use strict';
  function practice(container) {
    container.querySelectorAll('[data-practice]:empty').forEach(box => {
      box.innerHTML = '<label>Practice a reply<textarea rows="2" autocomplete="off" spellcheck="false" '+
        'maxlength="500" placeholder="Try an example reply…"></textarea></label>'+
        '<div data-evidence-picker></div><div><small>Demo only · Never sent or saved</small><button type="button" class="dc-button" disabled>Preview</button></div>'+
        '<section hidden class="dc-message" role="status"><strong>You · Unsent preview</strong><p></p><div data-preview-images></div></section>';
      const field=box.querySelector('textarea'), preview=box.querySelector('section'), button=box.querySelector('button');
      const update=()=>{
        button.disabled=!field.value.trim() && !draft.hasImages();
        preview.hidden=true;
      };
      const draft=window.DCEvidence.mount(box.querySelector('[data-evidence-picker]'),update);
      field.addEventListener('input',update);
      button.addEventListener('click',()=>{
        preview.querySelector('p').textContent=field.value.trim();
        draft.copyTo(preview.querySelector('[data-preview-images]'));
        preview.hidden=false;
        preview.scrollIntoView({block:'nearest'});
      });
    });
  }
  document.addEventListener('dc:render',()=>practice(document));
  document.addEventListener('dc:detail',event=>{
    // Threads opened directly offer the same local exercise as feed posts.
    const last=[...event.target.querySelectorAll('.dc-message')].at(-1);
    if(!last) return;
    const box=document.createElement('div');
    box.dataset.practice='';
    last.after(box);
    practice(event.target);
  });
  practice(document);

  function dismissFilters(target, escape=false) {
    document.querySelectorAll('.dc-refine[open]').forEach(panel=>{
      if(!escape && panel.contains(target)) return;
      panel.open=false;
      if(escape) panel.querySelector('summary').focus();
    });
  }
  document.addEventListener('click',event=>dismissFilters(event.target));
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape') dismissFilters(event.target,true);
  });

  // Use the actual public renderers. Never copy staff views, the current
  // search, or a draft into the tour and never modify browser history.
  async function samples(signal) {
    if(!document.body.hasAttribute('data-dc-django')) {
      const detail={};
      document.dispatchEvent(new CustomEvent('dc:guide-sample',{detail}));
      return detail;
    }
    const links=document.querySelectorAll('.dc-bottom-nav a');
    async function sample(link) {
      const url=new URL(link.href);
      if(url.origin!==location.origin) throw new Error('Unexpected destination');
      url.search='?project=ui';
      const response=await fetch(url,{signal,redirect:'error',cache:'no-store',credentials:'same-origin'});
      if(!response.ok) throw new Error('Sample unavailable');
      const page=new DOMParser().parseFromString(await response.text(),'text/html');
      return page.querySelector('#main-content');
    }
    const [home,work]=await Promise.all([sample(links[0]),sample(links[1])]);
    return {home,work};
  }

  // Build a presentation-only tree. Allow no URLs, event handlers, active
  // embeds, inline styles or form destinations from either renderer.
  function visualCopy(sample) {
    const source=typeof sample==='string'
      ? new DOMParser().parseFromString(sample,'text/html').body : sample;
    const tags=new Set(('div header footer article section nav aside h1 h2 h3 p a span strong b i small time '+
      'canvas form label select option input button details summary dl dt dd br').split(' '));
    const attributes=['class','data-item','data-glyph','data-practice','type','placeholder','selected','aria-current'];
    function copy(node) {
      if(node.nodeType===Node.TEXT_NODE) return document.createTextNode(node.data);
      if(!tags.has(node.localName)) return document.createDocumentFragment();
      const result=document.createElement(node.localName);
      for(const key of attributes) {
        if(node.hasAttribute(key)) result.setAttribute(key,node.getAttribute(key));
      }
      for(const child of node.childNodes) result.append(copy(child));
      return result;
    }
    return Array.from(source.childNodes,copy);
  }

  const steps=[
    ['home','.dc-banner','Choose a project','Pick your project in All projects. We will practise with Design System. Press the highlighted area or Next to continue.'],
    ['home','.dc-plan','From story to sprint','User stories says what is needed and how to check it. Open a story and press View sprint to see its progress. Stories without a sprint are in Backlog.'],
    ['home','.dc-deliver .dc-tile','Open Work items','These are the project\'s tasks. On a phone you can also use Work, in the bottom bar. Let\'s open it.'],
    ['work','.dc-find','Find a task','Type a title, an agent or a code such as DEMO-003 and press the magnifier. Use Filters to change the project or choose a status.'],
    ['work','.dc-chips','See what needs attention','Press Attention to see reviews, blocks and pauses. All brings back every status. Feed and Board keep your filters.'],
    ['work','[data-item="DEMO-003"] .dc-record > summary','Read the task','Press the title to see the repository and the next step. The US-124 link below the task takes you to its story.'],
    ['work','[data-item="DEMO-003"] .dc-discussion summary','Open the messages','The latest comment is below the task. Press 3 messages to open the thread without leaving Work.'],
    ['work','[data-item="DEMO-003"] .dc-message','Follow the conversation','Each message says who wrote it, when and in which role. Open in Threads lets you follow the thread and come back to the task. These are fictional examples.'],
    ['work','[data-item="DEMO-003"] [data-practice]','Practise a reply','In Work, write in Practice a reply and press Preview. Add screenshots attaches images to the preview. You only see a local preview. Nothing is sent or saved.'],
    ['home','.dc-team','Come back any time','Threads gathers the conversations. Agents explains the roles and Agent API describes the private Django connection. The demo runs no agents. When you finish you return to your first screen.']
  ];
  const tour=document.createElement('dialog');
  tour.className='dc-tour';
  tour.lang='en';
  tour.setAttribute('aria-labelledby','dc-tour-title');
  tour.setAttribute('aria-describedby','dc-tour-copy');
  tour.innerHTML=`<div class="dc-stage" inert><div class="dc-main"></div></div>
    <button type="button" class="dc-spot" aria-label="Continue with the highlighted item" hidden></button>
    <section class="dc-instructions"><header><b>Interactive guide</b><span></span>
    <button type="button" class="dc-exit" aria-label="Close guide">×</button></header>
    <progress value="1" aria-label="Progress"></progress>
    <div aria-live="polite"><h2 id="dc-tour-title" tabindex="-1"></h2><p id="dc-tour-copy"></p></div>
    <footer><button class="dc-button dc-prev" type="button">Back</button>
    <button class="dc-button dc-button-primary dc-next" type="button">Next →</button></footer></section>`;
  tour.querySelector('progress').max=steps.length;
  document.body.append(tour);
  const stage=tour.querySelector('.dc-stage'), scene=stage.firstElementChild;
  const spot=tour.querySelector('.dc-spot'), instructions=tour.querySelector('.dc-instructions');
  const title=tour.querySelector('h2'), copy=tour.querySelector('p');
  const prev=tour.querySelector('.dc-prev'), next=tour.querySelector('.dc-next');
  let index=0, controller, pages, target;

  // Keep the actual highlighted control and the instructions in separate
  // regions, even on short screens and on orientation changes.
  function position() {
    if(!tour.open || !target) return;
    const height=stage.clientHeight;
    const stageRect=stage.getBoundingClientRect();
    const before=target.getBoundingClientRect();
    stage.scrollTop+=before.top-stageRect.top-Math.max(10,(height-before.height)/2);
    const rect=target.getBoundingClientRect();
    Object.assign(spot.style,{left:rect.left-4+'px',top:Math.max(4,rect.top-4)+'px',
      width:rect.width+8+'px',height:Math.min(rect.height+8,height-12)+'px'});
  }
  function show(step) {
    index=step;
    const [view,selector,heading,text]=steps[index];
    if(scene.dataset.view!==view) {
      scene.replaceChildren(...visualCopy(pages[view]));
      scene.dataset.view=view;
      document.dispatchEvent(new Event('dc:render'));
    }
    const thread=scene.querySelector('[data-item="DEMO-003"] .dc-discussion');
    if(thread) thread.open=index===7 || index===8;
    target=scene.querySelector(selector);
    if(!target) { unavailable(); return; }
    if(index===8) {
      const field=target.querySelector('textarea');
      field.value='I checked the buttons on mobile. Can we close the task?';
      field.dispatchEvent(new Event('input'));
    }
    title.textContent=heading;
    copy.textContent=text;
    instructions.querySelector('header span').textContent=(index+1)+' of '+steps.length;
    instructions.querySelector('progress').value=index+1;
    prev.disabled=index===0;
    next.textContent=index===steps.length-1?'Finish':index===8?'See example':'Next →';
    spot.hidden=false;
    instructions.querySelector('footer').hidden=false;
    instructions.scrollTop=0;
    title.focus({preventScroll:true});
    position();
  }
  function advance() {
    if(index===8 && target.querySelector('section').hidden) {
      target.querySelector('button').click();
      copy.textContent='This is how your reply would look. The Unsent preview label confirms that nobody received it.';
      next.textContent='Next →';
      position();
    } else if(index===steps.length-1) tour.close();
    else show(index+1);
  }
  function unavailable() {
    target=null;
    spot.hidden=true;
    title.textContent='Guide unavailable';
    copy.textContent='Close the guide and try again once the cockpit has loaded.';
    instructions.querySelector('footer').hidden=true;
  }
  document.addEventListener('click',async event=>{
    if(!event.target.closest('[data-start-guide]') || tour.open) return;
    controller?.abort();
    title.textContent='Preparing the guide…';
    copy.textContent='';
    instructions.querySelector('header span').textContent='';
    instructions.querySelector('footer').hidden=true;
    controller=new AbortController();
    const request=controller;
    const {signal}=request;
    const timeout=setTimeout(()=>request.abort('timeout'),10000);
    tour.showModal();
    try {
      const result=await samples(signal);
      if(!tour.open || signal.aborted) return;
      if(!result.home || !result.work) { unavailable(); return; }
      pages=result;
      show(0);
    } catch(error) {
      if(tour.open && request===controller && (!signal.aborted || signal.reason==='timeout')) {
        console.warn('Guide sample unavailable',signal.aborted?'timeout':error.name);
        unavailable();
      }
    } finally { clearTimeout(timeout); }
  });
  prev.addEventListener('click',()=>show(index-1));
  next.addEventListener('click',advance);
  spot.addEventListener('click',advance);
  tour.querySelector('.dc-exit').addEventListener('click',()=>tour.close());
  tour.addEventListener('close',()=>{
    if(tour.open) return;
    controller.abort();
    target=pages=null;
    scene.replaceChildren();
    delete scene.dataset.view;
    spot.hidden=true;
  });
  window.addEventListener('popstate',()=>{ if(tour.open) tour.close(); });
  window.addEventListener('resize',position);
  new ResizeObserver(position).observe(instructions);
})();
