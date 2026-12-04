# A built app (admin panel, store): index.html is checked on every visit, so a new build shows at once; the
# hashed files under /assets/ never change under one name, so the browser keeps them for a year.
location = /index.html { add_header Cache-Control "no-cache"; }
location /assets/ { add_header Cache-Control "public, max-age=31536000, immutable"; }
