// Turn the column headings of each table.sortable into sort buttons.
// Columns without a heading cannot be sorted.
// A cell is sorted by its data-sort value, if it has one, or by its text.
// Headings with the class "number" sort as numbers, with the highest first.
document.querySelectorAll('table.sortable').forEach((table) => {
  const body = table.tBodies[0];
  const headings = [...table.tHead.rows[0].cells];

  headings.forEach((heading, column) => {
    if (!heading.textContent.trim()) return; // For example, checkboxes.
    const isNumber = heading.classList.contains('number');
    const button = document.createElement('button');
    button.type = 'button';
    button.append(...heading.childNodes);
    heading.append(button);

    const value = (row) => {
      const cell = row.cells[column];
      return cell.dataset.sort ?? cell.textContent.trim();
    };
    const compare = (a, b) => (isNumber
      ? value(a) - value(b)
      : value(a).localeCompare(value(b), 'en'));

    button.addEventListener('click', () => {
      const current = heading.getAttribute('aria-sort');
      const ascending = current ? current === 'descending' : !isNumber;
      headings.forEach((other) => other.removeAttribute('aria-sort'));
      heading.setAttribute('aria-sort', ascending ? 'ascending' : 'descending');
      const rows = [...body.rows].sort(
        (a, b) => (ascending ? compare(a, b) : compare(b, a)),
      );
      body.append(...rows);
    });
  });
});
