/* Visit tracker. No cookies or storage.
 * <script defer src="https://SERVER/static/track.js" data-key="pk_..."></script>
 * Product page: <div data-product-id="SKU">   Cart: analyticsTrack('add_to_cart', 'SKU') */
(function () {
  'use strict';
  var script = document.currentScript;
  if (!script || !script.dataset.key || navigator.doNotTrack === '1') return;
  var url = new URL('/v1/collect', script.src).href;
  var seen = '';

  function send(type, productId) {
    var body = JSON.stringify({ key: script.dataset.key, type: type, productId: productId, path: location.pathname, referrer: document.referrer });
    // text/plain avoids a preflight request; failures must never affect the site.
    fetch(url, { method: 'POST', body: body, keepalive: true, mode: 'no-cors' }).catch(function () {});
  }

  function page() {
    if (location.pathname === seen) return;
    seen = location.pathname;
    send('pageview');
    // Single-page apps render the product after the route changes.
    setTimeout(function () {
      var product = document.querySelector('[data-product-id]');
      if (product && location.pathname === seen) send('product_view', product.getAttribute('data-product-id'));
    }, 800);
  }

  ['pushState', 'replaceState'].forEach(function (name) {
    var original = history[name];
    history[name] = function () {
      var result = original.apply(this, arguments);
      setTimeout(page, 0);
      return result;
    };
  });
  addEventListener('popstate', page);
  window.analyticsTrack = send;
  page();
})();
