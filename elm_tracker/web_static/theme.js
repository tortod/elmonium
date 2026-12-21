// Applied before first paint so there is no light->dark flash.
(function () {
  var t = localStorage.getItem('elm-theme');
  if (t === 'dark' || t === 'light') document.documentElement.setAttribute('data-theme', t);
})();
