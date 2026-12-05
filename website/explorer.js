(function () {
  var DATA = [
    { title: 'Brain-development toys', eyebrow: 'Category 01 · Our main category',
      text: 'Hands-on toys for children that get them thinking: matching, stacking, sorting and building. Smooth edges, bold shapes, made for small hands.',
      chips: ['Puzzles', 'Shape sorters', 'Stackers', 'Counting games', 'Logic toys', 'Fine-motor fidgets', 'Sensory toys'],
      art: '<rect x="28" y="132" width="72" height="52" rx="4"/><rect x="100" y="132" width="72" height="52" rx="4"/><rect x="64" y="80" width="72" height="52" rx="4"/><circle cx="100" cy="52" r="26"/>' },
    { title: 'Desk decor & miniatures', eyebrow: 'Category 02',
      text: 'Desk decoration toys, tiny sculptures and miniatures. Small pieces with clean shapes and visible layers that make a workspace feel finished.',
      chips: ['Miniatures', 'Desk toys', 'Mini planters', 'Sculptures', 'Pen cups', 'Shelf pieces'],
      art: '<path d="M72 186 C46 146 58 112 86 102 L86 84 L114 84 L114 102 C142 112 154 146 128 186 Z"/><ellipse cx="78" cy="58" rx="12" ry="30" transform="rotate(-35 78 58)"/><ellipse cx="122" cy="58" rx="12" ry="30" transform="rotate(35 122 58)"/><ellipse cx="100" cy="42" rx="11" ry="30"/>' },
    { title: 'Gadgets', eyebrow: 'Category 03',
      text: 'Everyday desk and tech helpers, designed in 3D and printed to fit what you actually use.',
      chips: ['Phone stands', 'Cable holders', 'Organisers', 'Headphone hooks', 'Desk helpers'],
      art: '<path d="M30 186 L170 186 L170 168 L30 168 Z"/><path d="M60 168 L140 168 L128 150 L72 150 Z"/><rect x="70" y="22" width="60" height="118" rx="9" transform="rotate(-12 100 80)"/>' },
    { title: 'More toys', eyebrow: 'Category 04',
      text: 'Spinning tops, flexible creatures and anything playful we can dream up. Have a design in mind? We can print it.',
      chips: ['Spinning tops', 'Flexi toys', 'Fidget spinners', 'Custom toys'],
      art: '<rect x="93" y="24" width="14" height="52" rx="3"/><ellipse cx="100" cy="112" rx="64" ry="34"/><path d="M38 118 L100 188 L162 118 Z"/>' }
    ,{ title: 'Gifts: lithophane art', eyebrow: 'Category 05 · Gifts',
      text: 'Upload a photo and we turn it into a lithophane: a thin 3D print that reveals your picture when light shines through it. See it lit in 3D and get the price before you order. Made one at a time, as a gift that is personal.',
      chips: ['Photo lithophanes', 'Wedding & anniversary', 'Family portraits', 'Pet portraits', 'Night-light frames', 'Name & date gifts'],
      cta: { label: 'Make yours', href: 'lithophane/index.html' }, // the file, so it opens from disk too
      art: '<path fill-rule="evenodd" d="M36 24 h128 a6 6 0 0 1 6 6 v138 a6 6 0 0 1 -6 6 h-128 a6 6 0 0 1 -6 -6 v-138 a6 6 0 0 1 6 -6 z M46 36 h108 v114 h-108 z"/><circle cx="122" cy="74" r="14"/><path d="M46 150 L80 100 L104 134 L124 110 L154 150 Z"/>' }
    ,{ title: 'Honeycomb wall art', eyebrow: 'Category 06 · Gifts',
      text: 'Your portrait as a black honeycomb lattice that hangs on a white wall: the cells grow and shrink to draw the face. Upload a photo, shape it live in the store and see the price before you order.',
      chips: ['Family portraits', 'Couple portraits', 'Pet portraits', 'Rectangle, hexagon or circle', 'Ready to hang'],
      cta: { label: 'Make yours', store: '/photo/honeycomb' }, // on the store: the address comes from <meta name="msm-store">
      art: '<path fill-rule="evenodd" d="M26 18 h148 v170 h-148 z M38 30 v146 h124 v-146 z"/><g>' +
        [[70, 62], [100, 62], [130, 62], [55, 88], [85, 88], [115, 88], [145, 88], [70, 114], [100, 114], [130, 114], [85, 140], [115, 140]]
          .map(function (p, n) { var r = 9 + (n % 3) * 2; return '<polygon points="' + [0, 1, 2, 3, 4, 5].map(function (k) { var a = Math.PI / 3 * k + Math.PI / 6; return (p[0] + r * Math.cos(a)).toFixed(1) + ',' + (p[1] + r * Math.sin(a)).toFixed(1); }).join(' ') + '"/>'; }).join('') +
        '</g>' }
  ];
  var meta = document.querySelector('meta[name="msm-store"]');
  var STORE = (meta && meta.content ? meta.content : 'https://store.mrstmakes.com').replace(/\/+$/, '');
  var BANDS = 12;
  var tabs = [].slice.call(document.querySelectorAll('.ex-tab'));
  var art = document.getElementById('ex-art');
  var el = function (id) { return document.getElementById(id); };
  var current = -1, timer = null, touched = false;

  function svg(i) {
    var m = '', k;
    for (k = 0; k < BANDS; k++) {
      var y = 192 - (k + 1) * (176 / BANDS);
      m += '<rect x="0" y="' + y.toFixed(2) + '" width="200" height="' + (176 / BANDS + 0.4).toFixed(2) + '" fill="#fff" style="animation-delay:' + (k * 90) + 'ms"/>';
    }
    return '<svg viewBox="0 0 200 200" role="img" aria-label="' + DATA[i].title + ' being printed layer by layer">' +
      '<defs><mask id="pm" maskUnits="userSpaceOnUse" x="0" y="0" width="200" height="200">' + m + '</mask>' +
      '<pattern id="pl" width="200" height="5.4" patternUnits="userSpaceOnUse"><rect width="200" height="1.3" y="4.1" fill="#000" opacity=".6"/></pattern></defs>' +
      '<line x1="14" y1="192" x2="186" y2="192" stroke="#fff" stroke-width="1.5"/>' +
      '<g mask="url(#pm)"><g fill="#fff">' + DATA[i].art + '</g><rect width="200" height="200" fill="url(#pl)"/></g>' +
      '<g class="nz"><rect x="86" y="-30" width="28" height="18" rx="2.5" fill="#000" stroke="#fff" stroke-width="1.5"/><polygon points="93,-12 107,-12 100,0" fill="#fff"/></g></svg>';
  }

  function show(i) {
    if (i === current) return;
    current = i;
    tabs.forEach(function (t, n) { t.classList.toggle('on', n === i); t.setAttribute('aria-selected', n === i); });
    art.innerHTML = svg(i);
    el('ex-eyebrow').textContent = DATA[i].eyebrow;
    el('ex-title').textContent = DATA[i].title;
    el('ex-text').textContent = DATA[i].text;
    var cta = el('ex-cta');
    if (DATA[i].cta) {
      cta.hidden = false;
      cta.textContent = DATA[i].cta.label;
      cta.href = DATA[i].cta.store ? STORE + DATA[i].cta.store : DATA[i].cta.href;
    } else { cta.hidden = true; }
    el('ex-chips').innerHTML = DATA[i].chips.map(function (c, n) { return '<li style="animation-delay:' + (n * 70 + 200) + 'ms">' + c + '</li>'; }).join('') + '<li class="more" style="animation-delay:' + (DATA[i].chips.length * 70 + 200) + 'ms">+ Made to order</li>';
  }

  function pick(i) { touched = true; clearInterval(timer); show(i); }
  tabs.forEach(function (t, n) {
    t.addEventListener('click', function () { pick(n); });
    t.addEventListener('mouseenter', function () { if (matchMedia('(hover:hover)').matches) pick(n); });
    t.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { e.preventDefault(); tabs[(n + 1) % DATA.length].focus(); pick((n + 1) % DATA.length); }
      if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { e.preventDefault(); tabs[(n + DATA.length - 1) % DATA.length].focus(); pick((n + DATA.length - 1) % DATA.length); }
    });
  });
  show(0);
  // gentle auto-tour while visible, until the visitor takes over
  var box = document.getElementById('explorer'), seen = false;
  new IntersectionObserver(function (es) {
    seen = es[0].isIntersecting;
    clearInterval(timer);
    if (seen && !touched && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      timer = setInterval(function () { if (!touched) { show((current + 1) % DATA.length); } }, 6500);
    }
  }, { threshold: 0.5 }).observe(box);
})();
