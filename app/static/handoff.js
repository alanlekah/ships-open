// Runs before app.js. Takes in a "use on another device" link (#id=...), then
// cleans the address bar.
(function () {
  var ID = /^[A-Za-z0-9_-]{22,64}$/;
  var dev = /^#id=(.+)$/.exec(location.hash);
  if (!dev) return;
  try {
    if (ID.test(dev[1])) localStorage.setItem("so_uid", dev[1]);
    history.replaceState(null, "", location.pathname + location.search);
  } catch (e) {}
})();
