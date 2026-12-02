# Lithophane page images

- `sample-scene.svg`: the sample picture in the hero's before/after slider. Replace it with a real pair of photos when you have them: photograph one print in daylight and lit from behind, save them as `hero-daylight.jpg` and `hero-lit.jpg` (3:4, about 900 × 1200 px, under 200 KB each), and point the two `<img>` tags in `../index.html` at them (then remove the CSS filters on `.compare-unlit` and `.compare-lit img` in `../lithophane.css`, which only fake the look from one picture).
- Gallery: add photos of real prints as `print-01.jpg`, `print-02.jpg`, … (3:4, under 200 KB each) and list them, with a short description each, in `GALLERY` at the bottom of `../lithophane.js`. The gallery stays hidden while the list is empty.
- Only photos of prints whose owners agreed, or of our own designs.
