// Tell the server which time zone this device is in, so every time is shown in local time.
(function () {
  var zone = '';
  try {
    zone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  } catch (e) {
    return;
  }
  if (!zone) return;
  var wanted = 'tz=' + encodeURIComponent(zone);
  if (document.cookie.split('; ').indexOf(wanted) !== -1) return;
  document.cookie = wanted + '; path=/; max-age=31536000; samesite=lax';
  // Pages that show times were drawn before the zone was known, so draw them again once.
  var saved = document.cookie.split('; ').indexOf(wanted) !== -1;
  if (saved && document.body.dataset.times) location.reload();
})();
