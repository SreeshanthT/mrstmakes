/*
 * The lithophane landing page: the before/after slider, and the live sizes and designs from the store API.
 * Every live section has a static fallback in the HTML, shown until (or unless) the API answers, so the page
 * works with the API down. Nothing here knows a size or design by name: a new one appears without editing.
 */
(function () {
  'use strict'

  var meta = function (name, fallback) {
    var tag = document.querySelector('meta[name="' + name + '"]')
    return ((tag && tag.content) || fallback).replace(/\/+$/, '')
  }
  var API = meta('msm-api', '/api/v1')
  var STORE = meta('msm-store', '/')
  var TIMEOUT_MS = 5000

  // ---- links to the store (one place to change the address: the meta tag)
  document.querySelectorAll('[data-store]').forEach(function (a) {
    a.href = STORE + (a.getAttribute('data-store-path') || '/')
  })

  // ---- before/after slider
  var range = document.getElementById('compare-range')
  var lit = document.querySelector('.compare-lit')
  if (range && lit) {
    var show = function () {
      lit.style.setProperty('--reveal', range.value + '%')
      range.setAttribute('aria-valuetext', range.value + '% lit from behind')
    }
    range.addEventListener('input', show)
    show()
  }

  // ---- helpers
  var rupees = function (value) {
    var n = Number(value)
    if (!isFinite(n)) return ''
    return '₹' + n.toLocaleString('en-IN', { maximumFractionDigits: n % 1 ? 2 : 0 })
  }
  var cm = function (mm) {
    var n = Number(mm) / 10
    return String(Math.round(n * 10) / 10)
  }
  var el = function (tag, cls, text) {
    var node = document.createElement(tag)
    if (cls) node.className = cls
    if (text != null) node.textContent = text // never HTML: names come from the API
    return node
  }
  var getJson = function (path) {
    var controller = typeof AbortController === 'function' ? new AbortController() : null
    var timer = setTimeout(function () { if (controller) controller.abort() }, TIMEOUT_MS)
    return fetch(API + path, { headers: { Accept: 'application/json' }, signal: controller && controller.signal })
      .then(function (res) {
        clearTimeout(timer)
        if (!res.ok) throw new Error('HTTP ' + res.status)
        return res.json()
      })
  }

  // ---- sizes with "from ₹X"
  getJson('/store/lithophane/options/').then(function (data) {
    var sizes = (data && data.sizes) || []
    if (!sizes.length) return
    var list = document.getElementById('size-list')
    sizes.forEach(function (s) {
      var li = el('li', 'card')
      li.appendChild(el('h3', null, s.name))
      li.appendChild(el('p', 'dims', cm(s.width_mm) + ' × ' + cm(s.height_mm) + ' cm'))
      if (s.addon_name) li.appendChild(el('p', 'addon', 'With ' + s.addon_name.toLowerCase()))
      li.appendChild(el('p', 'price', s.from_price ? 'from ' + rupees(s.from_price) : 'Price in the store'))
      list.appendChild(li)
    })
    list.hidden = false
    var fallback = document.getElementById('size-fallback')
    fallback.querySelector('p').hidden = true // keep the button, drop the generic text
    if (data.turnaround_days) {
      fallback.insertBefore(el('p', 'note', 'Ready to ship in about ' + data.turnaround_days + ' days after payment.'),
        fallback.firstChild)
    }
  }).catch(function () { /* the static text stays */ })

  // ---- published designs
  getJson('/store/designs/').then(function (designs) {
    if (!designs || !designs.length) return
    var list = document.getElementById('design-list')
    designs.slice(0, 8).forEach(function (d) {
      var prices = (d.sizes || []).map(function (s) { return Number(s.price) }).filter(isFinite)
      var li = el('li', 'card')
      var a = el('a')
      a.href = STORE + '/designs'
      var img = el('img')
      img.src = d.image_url // loaded now, not lazily: the link lasts only 5 minutes
      img.alt = '' // the heading below names the link
      img.width = 300
      img.height = 400
      a.appendChild(img)
      var body = el('div', 'card-body')
      body.appendChild(el('h3', null, d.name))
      if (prices.length) body.appendChild(el('p', 'price', 'from ' + rupees(Math.min.apply(null, prices))))
      a.appendChild(body)
      li.appendChild(a)
      list.appendChild(li)
    })
    document.getElementById('designs').hidden = false
  }).catch(function () { /* the section stays hidden */ })

  // ---- gallery of real prints: list the files in img/ here (see img/README.md); hidden while empty
  var GALLERY = [
    // { src: 'img/print-01.jpg', alt: 'A family photo lithophane on a wooden stand, lit from behind' },
  ]
  if (GALLERY.length) {
    var gallery = document.getElementById('gallery-list')
    GALLERY.forEach(function (p) {
      var li = el('li')
      var img = el('img')
      img.src = p.src
      img.alt = p.alt
      img.loading = 'lazy'
      img.width = 300
      img.height = 400
      li.appendChild(img)
      gallery.appendChild(li)
    })
    document.getElementById('gallery').hidden = false
  }
})()
