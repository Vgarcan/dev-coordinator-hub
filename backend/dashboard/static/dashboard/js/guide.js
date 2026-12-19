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
    ['home','.dc-banner','Elige un proyecto','En All projects puedes elegir tu proyecto. Vamos a practicar con Design System. Pulsa la zona resaltada o Siguiente para avanzar.'],
    ['home','.dc-plan','De la historia al sprint','En User stories encontrarás qué se pide y cómo comprobarlo. Abre una historia y pulsa View sprint para ver su avance. Las que aún no tienen sprint están en Backlog.'],
    ['home','.dc-deliver .dc-tile','Abre Work items','Aquí tienes las tareas del proyecto. En el móvil también puedes entrar con Work, en la barra inferior. Vamos a abrirlo.'],
    ['work','.dc-find','Encuentra una tarea','Escribe un título, un agente o un código como DEMO-003 y pulsa la lupa. En Filters puedes cambiar el proyecto o elegir un estado.'],
    ['work','.dc-chips','Mira qué necesita atención','Pulsa Attention para ver revisiones, bloqueos y pausas. All recupera todos los estados. Feed y Board conservan tus filtros.'],
    ['work','[data-item="DEMO-003"] .dc-record > summary','Lee la tarea','Pulsa el título para consultar el repositorio y el siguiente paso. El enlace US-124 debajo de la tarea te lleva a su historia.'],
    ['work','[data-item="DEMO-003"] .dc-discussion summary','Abre los mensajes','Debajo de la tarea ves el último comentario. Pulsa 3 messages para desplegar el hilo sin salir de Work.'],
    ['work','[data-item="DEMO-003"] .dc-message','Sigue la conversación','Cada mensaje indica quién interviene, a qué hora y con qué rol. En Open in Threads puedes seguir el hilo y volver a la tarea. Son ejemplos ficticios.'],
    ['work','[data-item="DEMO-003"] [data-practice]','Practica una respuesta','En Work, escribe en Practice a reply y pulsa Preview. Add screenshots permite adjuntar capturas a la vista previa. Solo verás una vista previa local. Nada se envía ni se guarda.'],
    ['home','.dc-team','Vuelve cuando quieras','Threads reúne los hilos. Agents explica los roles y Agent API describe la conexión privada de Django. La demo no ejecuta agentes. Al terminar volverás a tu pantalla inicial.']
  ];
  const tour=document.createElement('dialog');
  tour.className='dc-tour';
  tour.lang='es';
  tour.setAttribute('aria-labelledby','dc-tour-title');
  tour.setAttribute('aria-describedby','dc-tour-copy');
  tour.innerHTML=`<div class="dc-stage" inert><div class="dc-main"></div></div>
    <button type="button" class="dc-spot" aria-label="Continuar con el elemento destacado" hidden></button>
    <section class="dc-instructions"><header><b>Guía interactiva</b><span></span>
    <button type="button" class="dc-exit" aria-label="Cerrar guía">×</button></header>
    <progress value="1" aria-label="Progreso"></progress>
    <div aria-live="polite"><h2 id="dc-tour-title" tabindex="-1"></h2><p id="dc-tour-copy"></p></div>
    <footer><button class="dc-button dc-prev" type="button">Anterior</button>
    <button class="dc-button dc-button-primary dc-next" type="button">Siguiente →</button></footer></section>`;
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
      field.value='He revisado los botones en móvil. ¿Podemos cerrar la tarea?';
      field.dispatchEvent(new Event('input'));
    }
    title.textContent=heading;
    copy.textContent=text;
    instructions.querySelector('header span').textContent=(index+1)+' de '+steps.length;
    instructions.querySelector('progress').value=index+1;
    prev.disabled=index===0;
    next.textContent=index===steps.length-1?'Terminar':index===8?'Ver ejemplo':'Siguiente →';
    spot.hidden=false;
    instructions.querySelector('footer').hidden=false;
    instructions.scrollTop=0;
    title.focus({preventScroll:true});
    position();
  }
  function advance() {
    if(index===8 && target.querySelector('section').hidden) {
      target.querySelector('button').click();
      copy.textContent='Así se vería tu respuesta. La etiqueta Unsent preview confirma que nadie la ha recibido.';
      next.textContent='Siguiente →';
      position();
    } else if(index===steps.length-1) tour.close();
    else show(index+1);
  }
  function unavailable() {
    target=null;
    spot.hidden=true;
    title.textContent='Guía no disponible';
    copy.textContent='Cierra la guía y vuelve a intentarlo cuando cargue el cockpit.';
    instructions.querySelector('footer').hidden=true;
  }
  document.addEventListener('click',async event=>{
    if(!event.target.closest('[data-start-guide]') || tour.open) return;
    controller?.abort();
    title.textContent='Preparando la guía…';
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
