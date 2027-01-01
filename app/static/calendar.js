// Therapist's calendar: press on a half-hour and drag across others to mark or clear them in one go.
// Without this script each half-hour is still an ordinary tick box.
(function () {
  'use strict';
  const calendar = document.querySelector('.calendar');
  if (!calendar) return;

  let marking = null; // true while dragging to mark, false while dragging to clear, null otherwise

  function boxAt(target) {
    const cell = target.closest('.cell');
    return cell ? cell.querySelector('input:not(:disabled)') : null;
  }

  calendar.addEventListener('mousedown', function (event) {
    const box = boxAt(event.target);
    if (!box) return;
    event.preventDefault();
    marking = !box.checked;
    box.checked = marking;
  });

  calendar.addEventListener('mouseover', function (event) {
    const box = marking === null ? null : boxAt(event.target);
    if (box) box.checked = marking;
  });

  // The press already changed the box, so the click that follows must not change it back.
  // Clicks made with the keyboard (detail 0) are left alone.
  calendar.addEventListener('click', function (event) {
    if (event.detail > 0 && boxAt(event.target)) event.preventDefault();
  });

  document.addEventListener('mouseup', function () {
    marking = null;
  });
})();
