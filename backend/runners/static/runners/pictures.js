/* Pictures of a message: smaller before they leave the phone, in sight, easy to take out, and pasted from the clipboard. */
(() => {
  'use strict';
  const MOST = 4, SIDE = 1568;
  const input = box => box.querySelector('input[type=file]');

  /* The site makes them this small anyway, so a phone does not have to send the whole photo. */
  async function smaller(file) {
    try {
      const picture = await createImageBitmap(file);
      const scale = Math.min(1, SIDE / Math.max(picture.width, picture.height));
      if (scale === 1 && file.size < 1_000_000) return file;
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(picture.width * scale); canvas.height = Math.round(picture.height * scale);
      const pen = canvas.getContext('2d');
      pen.fillStyle = '#fff'; pen.fillRect(0, 0, canvas.width, canvas.height);
      pen.drawImage(picture, 0, 0, canvas.width, canvas.height);
      const made = await new Promise(done => canvas.toBlob(done, 'image/jpeg', .92));
      return made && made.size < file.size ? new File([made], file.name.replace(/\.\w+$/, '') + '.jpg', {type: 'image/jpeg'}) : file;
    } catch { return file; }  // The server explains what is wrong with it.
  }

  function keep(box, files) {
    const list = new DataTransfer();
    files.slice(0, MOST).forEach(file => list.items.add(file));
    input(box).files = list.files;
    box.kept = [...list.files];
    const row = box.querySelector('[data-previews]');
    row.querySelectorAll('img').forEach(image => URL.revokeObjectURL(image.src));
    row.replaceChildren(...box.kept.map((file, index) => {
      const button = document.createElement('button'), image = document.createElement('img');
      button.type = 'button';
      button.setAttribute('aria-label', `Remove picture ${index + 1}`);
      image.src = URL.createObjectURL(file); image.alt = '';
      button.append(image);
      button.addEventListener('click', () => { keep(box, box.kept.filter(item => item !== file)); input(box).focus(); });
      return button;
    }));
  }

  async function add(box, files) {
    const before = box.kept || [];
    const button = box.closest('form').querySelector('.dc-button-primary');
    button.disabled = true;
    try { keep(box, [...before, ...await Promise.all(files.map(smaller))]); } finally { button.disabled = false; }
  }

  document.addEventListener('change', event => {
    const box = event.target.closest?.('[data-pictures]');
    if (box && event.target.type === 'file') add(box, [...event.target.files]);
  });
  document.addEventListener('paste', event => {
    const box = event.target.closest?.('form')?.querySelector('[data-pictures]');
    const files = [...(event.clipboardData?.files || [])].filter(file => /^image\/(png|jpeg|webp)$/.test(file.type));
    if (!box || !files.length) return;
    event.preventDefault();
    add(box, files);
  });
})();
