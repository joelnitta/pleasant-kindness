// Search and filter the list of unchecked names. Without JavaScript, the whole
// list is shown and the filters stay hidden.
(() => {
  const find = (id) => document.getElementById(id);
  const form = find('filters');
  const older = find('older');
  const count = find('count');
  // Ignore case and accents.
  const plain = (text) => text.normalize('NFD').replace(/\p{M}/gu, '')
    .toLowerCase().replace(/\s+/g, ' ').trim();
  const rowsOf = (section) => (section
    ? [...section.querySelectorAll('tbody tr')].map((row) => ({
      row,
      // The genus, family and curators, without the numbers.
      text: [...row.cells].filter((cell) => !cell.classList.contains('number'))
        .map((cell) => plain(cell.textContent)).join(' | '),
      isNew: row.cells[1].dataset.sort !== '0',
      // Older genus names never have a curator of their own.
      without: section === older || row.querySelector('.tag.none') !== null,
    }))
    : []);
  const accepted = rowsOf(find('accepted'));
  const others = rowsOf(older);

  const update = () => {
    const search = plain(find('search').value);
    const showOlder = Boolean(older) && find('show-older').checked;
    const matches = (item) => item.text.includes(search)
      && (item.isNew || !find('only-new').checked)
      && (item.without || !find('only-without').checked);
    [...accepted, ...others].forEach((item) => {
      item.row.hidden = !matches(item);
    });
    find('accepted').hidden = showOlder;
    if (older) older.hidden = !showOlder;

    const shown = (showOlder ? others : accepted).filter(matches).length;
    const elsewhere = (showOlder ? accepted : others).filter(matches).length;
    const noun = (number) => {
      if (showOlder) return number === 1 ? 'older genus name' : 'older genus names';
      return number === 1 ? 'genus' : 'genera';
    };
    let text = shown ? `${shown} ${noun(shown)}.` : `No ${noun(0)} match.`;
    if (search && elsewhere) {
      text += showOlder
        ? ` Accepted genera that match: ${elsewhere}.`
        : ` Older genus names that match: ${elsewhere}.`;
    }
    count.textContent = text;
  };

  form.hidden = false;
  form.addEventListener('input', update);
  form.addEventListener('submit', (event) => event.preventDefault());
  // Browsers can restore the filters when someone comes back to the page.
  window.addEventListener('pageshow', update);
  update();
})();
