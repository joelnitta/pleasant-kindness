// Show how many proposals have been answered.
(() => {
  const form = document.getElementById('vote');
  const progress = document.getElementById('progress');
  const total = form.querySelectorAll('fieldset').length;
  const update = () => {
    const answered = form.querySelectorAll('.choice :checked').length;
    progress.textContent = `${answered} of ${total} answered`;
  };
  form.addEventListener('change', update);
  // Browsers can restore the choices when someone comes back to the page.
  window.addEventListener('pageshow', update);
  update();
})();
