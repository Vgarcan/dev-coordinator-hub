/* Convert escaped renderer output into an allowlisted DOM tree. The copy
   discards executable elements, event attributes and unexpected destinations. */
(() => {
  'use strict';
  const tags=new Set(('a article aside b br button canvas code dd details div dl dt figcaption figure footer form h1 h2 h3 '+
    'header i img input label nav option p section select small span strong summary time').split(' '));
  const attributes=new Set(('alt aria-current aria-hidden aria-label class data-glyph data-item data-practice '+
    'data-evidence-draft for hidden id loading maxlength name placeholder role selected tabindex type value').split(' '));
  function copy(node) {
    if(node.nodeType===Node.TEXT_NODE) return document.createTextNode(node.data);
    if(!tags.has(node.localName)) return document.createDocumentFragment();
    const element=document.createElement(node.localName);
    for(const attribute of node.attributes) {
      const {name,value}=attribute;
      if(attributes.has(name)) element.setAttribute(name,value);
      if(name==='href' && (value.startsWith('#') || value.startsWith('https://github.com/Vgarcan/dev-coordinator-hub/') ||
        /^(\.\.\/)?backend\/dashboard\/static\/dashboard\/evidence\/work-(390|1280)\.jpg$/.test(value))) element.setAttribute(name,value);
      if(name==='src' && /^(\.\.\/)?backend\/dashboard\/static\/dashboard\/evidence\/work-(390|1280)\.jpg$/.test(value)) element.setAttribute(name,value);
      if(name==='target' && value==='_blank') {element.target='_blank'; element.rel='noopener';}
      if(name==='style' && /^(--days:\d+|grid-column:\d+ \/ span \d+)$/.test(value)) element.setAttribute(name,value);
    }
    for(const child of node.childNodes) element.append(copy(child));
    return element;
  }
  window.DCHContent={replace(target,markup){
    const source=new DOMParser().parseFromString(markup,'text/html');
    target.replaceChildren(...Array.from(source.body.childNodes,copy));
  }};
})();
