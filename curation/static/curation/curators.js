// Search the curators, and write to several of them at once. Without JavaScript,
// the whole list is shown, and each curator's page has their address.
(() => {
  const find = (id) => document.getElementById(id);
  // Ignore case and accents.
  const plain = (text) => text.normalize('NFD').replace(/\p{M}/gu, '')
    .toLowerCase().replace(/\s+/g, ' ').trim();
  const items = [...find('curators').tBodies[0].rows].map((row) => ({
    row,
    box: row.querySelector('input'),
    text: ` ${plain(`${row.dataset.search} ${row.textContent}`)}`,
  }));
  // Some computers cannot open longer links.
  const MAX_LINK = 1800;

  const search = () => {
    // From the start of a word, so that "Pteris" does not find "Dryopteris".
    const wanted = plain(find('search').value);
    items.forEach((item) => {
      item.row.hidden = Boolean(wanted) && !item.text.includes(` ${wanted}`);
    });
    const shown = items.filter((item) => !item.row.hidden).length;
    find('count').textContent = shown
      ? `${shown} curator${shown === 1 ? '' : 's'}.` : 'No curators match.';
  };

  const selected = () => items.filter((item) => item.box?.checked);
  const addresses = () => [...new Set(selected().map((item) => item.box.value))];

  const showSelected = () => {
    const chosen = selected();
    const link = `mailto:${addresses()
      .map((address) => encodeURIComponent(address).replace('%40', '@'))
      .join(',')}`;
    find('selection').hidden = !chosen.length;
    find('selected-count').textContent = `${chosen.length} selected:`;
    // Includes people that the search is hiding now.
    find('selected-names').textContent = chosen
      .map((item) => item.box.dataset.name).join(', ');
    find('write').href = link;
    find('too-long').hidden = link.length <= MAX_LINK;
    find('copied').textContent = '';
  };

  find('filters').addEventListener('input', search);
  find('filters').addEventListener('submit', (event) => event.preventDefault());
  find('curators').addEventListener('change', showSelected);
  find('select-shown').addEventListener('click', () => {
    items.forEach((item) => {
      if (item.box && !item.row.hidden) item.box.checked = true;
    });
    showSelected();
  });
  find('clear').addEventListener('click', () => {
    selected().forEach((item) => { item.box.checked = false; });
    showSelected();
  });
  find('copy').addEventListener('click', async () => {
    const text = addresses().join(', ');
    try {
      await navigator.clipboard.writeText(text);
      find('copied').textContent = 'Copied.';
    } catch {
      find('copied').textContent = text; // To copy by hand.
    }
  });

  document.querySelectorAll('[data-script]').forEach((element) => {
    element.hidden = false;
  });
  // Browsers can restore the search and selection when someone comes back.
  window.addEventListener('pageshow', () => { search(); showSelected(); });
  search();
  showSelected();
})();
