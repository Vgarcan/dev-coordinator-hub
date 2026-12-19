/* Local-only image drafts. Decode bounded raster files and use DOM text nodes
   for filenames. Only the authenticated Django upload form persists evidence. */
(() => {
  'use strict';
  const drafts=new WeakMap();
  function mount(box, changed=()=>{}) {
    if(drafts.has(box)) return drafts.get(box);
    const label=document.createElement('label');
    label.textContent='Add screenshots';
    const input=document.createElement('input');
    input.type='file'; input.accept='image/png,image/jpeg'; input.multiple=true;
    label.append(input);
    const help=document.createElement('small');
    help.textContent='Local preview · Up to 4 PNG or JPEG images, 4 MiB each · Never sent or saved';
    const status=document.createElement('p');
    status.setAttribute('role','status');
    const grid=document.createElement('div');
    grid.className='dc-evidence-grid';
    box.replaceChildren(label,help,status,grid);
    let images=[];
    function render() {
      grid.replaceChildren();
      images.forEach((image,index)=>{
        const figure=document.createElement('figure');
        const img=document.createElement('img');
        img.src=image.url; img.alt=image.name;
        const caption=document.createElement('figcaption');
        caption.textContent=image.name;
        const remove=document.createElement('button');
        remove.type='button'; remove.className='dc-button';
        remove.textContent='Remove image '+(index+1);
        remove.addEventListener('click',()=>{
          images.splice(index,1); render(); changed(); input.focus();
        });
        figure.append(img,caption,remove); grid.append(figure);
      });
    }
    function dimensions(bytes) {
      const view=new DataView(bytes.buffer);
      if(bytes[0]===137 && bytes.length>=24) return [view.getUint32(16),view.getUint32(20)];
      // JPEG dimensions live in a bounded start-of-frame header before the scan.
      const frames=new Set([192,193,194,195,197,198,199,201,202,203,205,206,207]);
      let offset=2;
      while(offset+8<bytes.length) {
        if(bytes[offset++]!==255) break;
        while(bytes[offset]===255) offset++;
        const marker=bytes[offset++];
        if(marker===218 || marker===217) break;
        const length=view.getUint16(offset);
        if(length<2 || offset+length>bytes.length) break;
        if(frames.has(marker) && length>=8) return [view.getUint16(offset+5),view.getUint16(offset+3)];
        offset+=length;
      }
      throw new Error('Choose a valid PNG or JPEG image.');
    }
    async function read(file) {
      if(file.size>4*1024*1024) throw new Error('Choose images up to 4 MiB each.');
      const signature=new Uint8Array(await file.arrayBuffer());
      const png=[137,80,78,71,13,10,26,10].every((byte,i)=>signature[i]===byte);
      const jpg=signature[0]===255 && signature[1]===216 && signature[2]===255;
      if(!['image/png','image/jpeg'].includes(file.type) || !(png||jpg) || file.size>4*1024*1024) {
        throw new Error('Choose PNG or JPEG images up to 4 MiB each.');
      }
      const [width,height]=dimensions(signature);
      if(!width || !height || width*height>12000000) throw new Error('Choose images up to 12 megapixels.');
      const bitmap=await createImageBitmap(file);
      try {
        if(bitmap.width*bitmap.height>12000000) throw new Error('Choose images up to 12 megapixels.');
        const canvas=document.createElement('canvas');
        canvas.width=bitmap.width; canvas.height=bitmap.height;
        canvas.getContext('2d').drawImage(bitmap,0,0);
        return {name:file.name,url:canvas.toDataURL('image/jpeg',.9)};
      } finally { bitmap.close(); }
    }
    input.addEventListener('change',async()=>{
      const files=[...input.files];
      if(!files.length) return;
      if(images.length+files.length>4) {status.textContent='Keep up to 4 screenshots. Remove an image to add another.'; input.value=''; return;}
      input.disabled=true;
      status.textContent='Preparing image previews…';
      try {
        const selected=await Promise.all(files.map(read));
        images.push(...selected); render(); changed(); status.textContent='';
      } catch(error) {
        status.textContent=error.message.startsWith('Choose')?error.message:'Could not read this image.';
      } finally {input.disabled=false; input.value='';}
    });
    const draft={hasImages:()=>images.length>0,copyTo(target){
      const copy=grid.cloneNode(true);
      copy.querySelectorAll('button').forEach(button=>button.remove());
      target.replaceChildren(copy);
    }};
    drafts.set(box,draft);
    return draft;
  }
  window.DCEvidence={mount};
  document.addEventListener('dc:detail',event=>{
    event.target.querySelectorAll('[data-evidence-draft]').forEach(box=>mount(box));
  });
})();
