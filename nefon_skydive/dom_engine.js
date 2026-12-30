// nefon-skydive DOM Perception & Set-of-Mark Engine (v1)
// Pierces open Shadow DOM + same-origin iframes, performs occlusion culling via
// elementsFromPoint, detects blocking modals/cookie banners & canvas UIs,
// draws non-overlapping color-coded Set-of-Mark badges, and computes compact DOM snapshots.

(() => {
  const OVERLAY_ID = '__skydive_som_overlay__';
  const HIGHLIGHT_ID = '__skydive_action_highlight__';

  function cleanupOverlay() {
    const old = document.getElementById(OVERLAY_ID);
    if (old) old.remove();
    const hl = document.getElementById(HIGHLIGHT_ID);
    if (hl) hl.remove();
  }

  function clearAllMarks(root) {
    try {
      const marked = root.querySelectorAll('[data-skydive-id]');
      for (const el of marked) el.removeAttribute('data-skydive-id');
      const all = root.querySelectorAll('*');
      for (const el of all) {
        if (el.shadowRoot) clearAllMarks(el.shadowRoot);
        if (el.tagName === 'IFRAME') {
          try {
            if (el.contentDocument) clearAllMarks(el.contentDocument);
          } catch (_) {}
        }
      }
    } catch (_) {}
  }

  function normText(s, maxLen = 80) {
    if (!s) return '';
    const cleaned = String(s).replace(/\s+/g, ' ').trim();
    return cleaned.length > maxLen ? cleaned.slice(0, maxLen - 1) + '…' : cleaned;
  }

  function isVisible(el, win) {
    if (!el || el.nodeType !== 1) return false;
    const style = win.getComputedStyle(el);
    if (!style) return false;
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    if (parseFloat(style.opacity || '1') <= 0.02) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width < 4 || rect.height < 4) return false;
    return true;
  }

  function isInteractive(el, win) {
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') {
      const cls = String(el.className || '');
      const txt = (el.textContent || '').trim();
      if (cls.includes('headerlink') || ((txt === '¶' || txt === '#') && el.getBoundingClientRect().width <= 24)) {
        return false;
      }
    }
    if (['a', 'button', 'input', 'textarea', 'select', 'summary', 'details'].includes(tag)) {
      if (tag === 'input' && (el.type || '').toLowerCase() === 'hidden') return false;
      return true;
    }
    const role = (el.getAttribute('role') || '').toLowerCase();
    // Skip container roles that merely wrap child menu items / tabs / options
    if (['menu', 'menubar', 'tablist', 'toolbar', 'tree', 'grid', 'listbox'].includes(role)) {
      if (el.querySelector('a,button,[role="menuitem"],[role="option"],[role="tab"],[role="treeitem"]')) {
        return false;
      }
    }
    const interactiveRoles = new Set([
      'button', 'link', 'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio',
      'checkbox', 'radio', 'switch', 'combobox', 'option',
      'slider', 'spinbutton', 'textbox', 'searchbox', 'treeitem', 'gridcell'
    ]);
    if (interactiveRoles.has(role)) return true;
    if (el.isContentEditable) return true;
    const ti = el.getAttribute('tabindex');
    if (ti !== null && ti !== '' && parseInt(ti, 10) >= 0) return true;
    if (el.hasAttribute('onclick') || el.hasAttribute('data-action') || el.hasAttribute('data-clickable')) return true;
    if (el.hasAttribute('aria-haspopup') || el.hasAttribute('aria-expanded')) return true;
    const style = win.getComputedStyle(el);
    if (style && style.cursor === 'pointer') {
      // Avoid marking huge wrapper divs with cursor:pointer when children are already interactive
      const rect = el.getBoundingClientRect();
      if (rect.width * rect.height < 180000 && !el.querySelector('a,button,input,select,textarea,[role="button"],[role="link"]')) {
        return true;
      }
    }
    return false;
  }

  function getCategory(el) {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute('role') || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable ||
        ['textbox', 'searchbox', 'combobox', 'listbox', 'slider', 'spinbutton', 'checkbox', 'radio', 'switch'].includes(role)) {
      return 'input';
    }
    if (tag === 'button' || role === 'button' || (tag === 'input' && ['submit', 'button', 'reset'].includes((el.type || '').toLowerCase()))) {
      return 'button';
    }
    if (['tab', 'menuitem', 'option', 'treeitem'].includes(role) || tag === 'summary') {
      return 'menu';
    }
    return 'link';
  }

  function getLabel(el, doc) {
    const aria = el.getAttribute('aria-label');
    if (aria) return normText(aria);
    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy && doc) {
      const parts = labelledBy.split(/\s+/).map(id => {
        const ref = doc.getElementById(id);
        return ref ? ref.innerText || ref.textContent || '' : '';
      }).filter(Boolean);
      if (parts.length) return normText(parts.join(' '));
    }
    if (el.id && doc) {
      try {
        const lbl = doc.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (lbl) return normText(lbl.innerText || lbl.textContent || '');
      } catch (_) {}
    }
    const parentLabel = el.closest ? el.closest('label') : null;
    if (parentLabel) {
      const t = normText(parentLabel.innerText || parentLabel.textContent || '');
      if (t) return t;
    }
    const title = el.getAttribute('title');
    const placeholder = el.getAttribute('placeholder');
    // If this element wraps nested dropdown/menu/interactive children, extract only its own non-menu text
    let rawTxt = '';
    if (el.querySelector && el.querySelector('[role="menu"],[role="listbox"],[role="menuitem"],[role="option"]')) {
      const parts = [];
      for (const ch of el.childNodes) {
        if (ch.nodeType === 3) {
          const t = (ch.textContent || '').trim();
          if (t) parts.push(t);
        } else if (ch.nodeType === 1) {
          const cr = (ch.getAttribute('role') || '').toLowerCase();
          if (!['menu', 'listbox', 'menuitem', 'option'].includes(cr) && !ch.querySelector('[role="menuitem"],[role="option"]')) {
            const t = (ch.innerText || ch.textContent || '').trim();
            if (t) parts.push(t);
          }
        }
      }
      rawTxt = parts.join(' ');
    }
    const txt = normText(rawTxt || el.innerText || el.textContent || '');
    if (txt) return txt;
    if (placeholder) return placeholder;
    if (title) return title;
    const alt = el.getAttribute('alt') || (el.querySelector && el.querySelector('img[alt]')?.getAttribute('alt'));
    if (alt) return normText(alt);
    return normText(el.getAttribute('name') || el.id || '');
  }

  function isOccluded(el, localX, localY, rootNode, doc) {
    // Use rootNode.elementsFromPoint (works in ShadowRoot and Document!)
    let stack = [];
    try {
      if (typeof rootNode.elementsFromPoint === 'function') {
        stack = rootNode.elementsFromPoint(localX, localY);
      } else if (typeof doc.elementsFromPoint === 'function') {
        stack = doc.elementsFromPoint(localX, localY);
      }
    } catch (_) {
      return false;
    }
    if (!stack || !stack.length) return false;
    for (const top of stack) {
      if (top.id === OVERLAY_ID || top.id === HIGHLIGHT_ID || (top.closest && top.closest(`#${OVERLAY_ID}`))) {
        continue;
      }
      if (top === el || el.contains(top) || top.contains(el)) {
        return false;
      }
      // Check if top is a shadow host containing el
      if (top.shadowRoot) {
        let cur = el;
        while (cur) {
          const rn = cur.getRootNode ? cur.getRootNode() : null;
          if (rn && rn.host === top) return false;
          cur = rn && rn.host ? rn.host : null;
        }
      }
      // Non-transparent element on top of el -> occluded!
      const win = doc.defaultView || window;
      const st = win.getComputedStyle(top);
      if (st && st.pointerEvents !== 'none' && parseFloat(st.opacity || '1') > 0.05) {
        return true;
      }
    }
    return false;
  }

  function observeAndMark(opts = {}) {
    const showMarks = opts.showMarks !== false;
    const showCanvasGrid = opts.showCanvasGrid !== false;
    const maxElements = opts.maxElements || 140;
    const highlightRect = opts.highlightRect || null;

    cleanupOverlay();
    clearAllMarks(document);

    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const candidates = [];
    const canvases = [];
    const modals = [];
    const alerts = [];

    function walkRoot(root, doc, win, offX, offY, framePath, inShadow) {
      let nodes;
      try {
        nodes = root.querySelectorAll('*');
      } catch (_) {
        return;
      }
      for (const el of nodes) {
        if (el.id === OVERLAY_ID || el.id === HIGHLIGHT_ID) continue;

        // Detect modals / cookie banners / dialogs
        try {
          const st = win.getComputedStyle(el);
          const role = (el.getAttribute('role') || '').toLowerCase();
          if (st && st.display !== 'none' && st.visibility !== 'hidden' && parseFloat(st.opacity || '1') > 0.1) {
            const r = el.getBoundingClientRect();
            const z = parseInt(st.zIndex || '0', 10) || 0;
            const clsId = ((el.className && typeof el.className === 'string' ? el.className : '') + ' ' + (el.id || '')).toLowerCase();
            if (
              role === 'dialog' || role === 'alertdialog' || el.getAttribute('aria-modal') === 'true' ||
              ((st.position === 'fixed' || st.position === 'sticky') && z >= 50 && r.width >= 200 && r.height >= 60 &&
                /modal|dialog|cookie|consent|popup|overlay|banner|drawer/.test(clsId))
            ) {
              if (r.width >= 150 && r.height >= 45 && r.bottom > 0 && r.top < vh) {
                modals.push({
                  text: normText(el.innerText || el.textContent || '', 140),
                  zIndex: z,
                  rect: [Math.round(r.left + offX), Math.round(r.top + offY), Math.round(r.width), Math.round(r.height)]
                });
              }
            }
            if (
              role === 'alert' || role === 'status' || el.getAttribute('aria-live') === 'assertive' ||
              el.getAttribute('aria-live') === 'polite' || /toast|alert|error|warning|validation/.test(clsId)
            ) {
              const t = normText(el.innerText || el.textContent || '', 160);
              if (t && r.width >= 20 && r.height >= 12 && r.bottom > 0 && r.top < vh) {
                if (!alerts.includes(t)) alerts.push(t);
              }
            }
          }
        } catch (_) {}

        // Detect substantial <canvas> UIs
        if (el.tagName === 'CANVAS' && isVisible(el, win)) {
          const r = el.getBoundingClientRect();
          if (r.width >= 180 && r.height >= 120 && r.bottom > 0 && r.top < vh) {
            canvases.push({
              id: el.id || '',
              label: normText(el.getAttribute('aria-label') || el.id || 'canvas', 60),
              x: Math.round(r.left + offX),
              y: Math.round(r.top + offY),
              w: Math.round(r.width),
              h: Math.round(r.height),
            });
          }
        }

        // Collect interactive elements
        if (isInteractive(el, win) && isVisible(el, win)) {
          const r = el.getBoundingClientRect();
          const vx1 = r.left + offX;
          const vy1 = r.top + offY;
          const vx2 = r.right + offX;
          const vy2 = r.bottom + offY;
          // Must intersect visible top-level viewport
          if (vx2 > 2 && vy2 > 2 && vx1 < vw - 2 && vy1 < vh - 2) {
            const cxLocal = Math.max(1, Math.min(win.innerWidth - 1, (r.left + r.right) / 2));
            const cyLocal = Math.max(1, Math.min(win.innerHeight - 1, (r.top + r.bottom) / 2));
            const occluded = isOccluded(el, cxLocal, cyLocal, root, doc);
            if (!occluded) {
              // Also verify top-level frame isn't covered by a parent modal if inside iframe
              let topOccluded = false;
              if (framePath.length > 0) {
                const topCx = Math.round(Math.max(1, Math.min(vw - 1, (vx1 + vx2) / 2)));
                const topCy = Math.round(Math.max(1, Math.min(vh - 1, (vy1 + vy2) / 2)));
                const topEl = document.elementFromPoint(topCx, topCy);
                if (topEl && topEl.tagName !== 'IFRAME') topOccluded = true;
              }
              if (!topOccluded) {
                candidates.push({
                  el, doc, win,
                  vx1, vy1, vx2, vy2,
                  w: r.width, h: r.height,
                  cx: Math.round((Math.max(0, vx1) + Math.min(vw, vx2)) / 2),
                  cy: Math.round((Math.max(0, vy1) + Math.min(vh, vy2)) / 2),
                  framePath: framePath.slice(),
                  inShadow,
                  zIndex: parseInt(win.getComputedStyle(el).zIndex || '0', 10) || 0,
                });
              }
            }
          }
        }

        // Recurse into open Shadow DOM
        if (el.shadowRoot) {
          walkRoot(el.shadowRoot, doc, win, offX, offY, framePath, true);
        }

        // Recurse into same-origin IFRAMEs
        if (el.tagName === 'IFRAME' && isVisible(el, win)) {
          try {
            const idoc = el.contentDocument;
            const iwin = el.contentWindow;
            if (idoc && iwin) {
              const ir = el.getBoundingClientRect();
              const ist = win.getComputedStyle(el);
              const bl = parseFloat(ist.borderLeftWidth || '0') || 0;
              const bt = parseFloat(ist.borderTopWidth || '0') || 0;
              const pl = parseFloat(ist.paddingLeft || '0') || 0;
              const pt = parseFloat(ist.paddingTop || '0') || 0;
              const idx = Array.from(doc.querySelectorAll('iframe')).indexOf(el);
              walkRoot(idoc, idoc, iwin, offX + ir.left + bl + pl, offY + ir.top + bt + pt, framePath.concat([idx]), false);
            }
          } catch (_) {}
        }
      }
    }

    walkRoot(document, document, window, 0, 0, [], false);

    // Deduplicate overlapping nested controls (keep innermost / smallest rect if centers nearly identical)
    const deduped = [];
    for (const c of candidates) {
      const dupIdx = deduped.findIndex(d =>
        Math.abs(d.cx - c.cx) <= 6 && Math.abs(d.cy - c.cy) <= 6 &&
        Math.abs(d.w - c.w) <= 10 && Math.abs(d.h - c.h) <= 10
      );
      if (dupIdx >= 0) {
        if (c.w * c.h < deduped[dupIdx].w * deduped[dupIdx].h) {
          deduped[dupIdx] = c;
        }
      } else {
        deduped.push(c);
      }
    }

    // Sort top-to-bottom, left-to-right (quantized by 16px rows for clean visual reading order)
    deduped.sort((a, b) => {
      const ra = Math.floor(a.vy1 / 16);
      const rb = Math.floor(b.vy1 / 16);
      if (ra !== rb) return ra - rb;
      return a.vx1 - b.vx1;
    });

    const selected = deduped.slice(0, maxElements);
    const elements = [];

    // Prepare SoM overlay
    let overlay = null;
    if (showMarks) {
      overlay = document.createElement('div');
      overlay.id = OVERLAY_ID;
      overlay.style.cssText = [
        'position:fixed', 'left:0', 'top:0', `width:${vw}px`, `height:${vh}px`,
        'pointer-events:none', 'z-index:2147483646', 'overflow:hidden'
      ].join(';');
    }

    const colorMap = {
      button: { border: '#16a34a', bg: '#15803d' },
      input:  { border: '#ea580c', bg: '#c2410c' },
      menu:   { border: '#9333ea', bg: '#7e22ce' },
      link:   { border: '#2563eb', bg: '#1d4ed8' },
    };

    const placedBadges = [];
    function placeBadge(x, y, bw, bh) {
      let bx = Math.max(1, Math.min(vw - bw - 1, x));
      let by = Math.max(1, Math.min(vh - bh - 1, y));
      for (let tries = 0; tries < 6; tries++) {
        const hit = placedBadges.some(p =>
          !(bx + bw + 1 < p.x || bx > p.x + p.w + 1 || by + bh + 1 < p.y || by > p.y + p.h + 1)
        );
        if (!hit) break;
        bx = Math.min(vw - bw - 1, bx + bw + 2);
        if (bx >= vw - bw - 2) {
          bx = Math.max(1, x);
          by = Math.min(vh - bh - 1, by + bh + 2);
        }
      }
      placedBadges.push({ x: bx, y: by, w: bw, h: bh });
      return [bx, by];
    }

    selected.forEach((item, i) => {
      const sid = i + 1;
      const el = item.el;
      try { el.setAttribute('data-skydive-id', String(sid)); } catch (_) {}

      const tag = el.tagName.toLowerCase();
      const role = (el.getAttribute('role') || '').toLowerCase();
      const type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : '';
      const cat = getCategory(el);
      const label = getLabel(el, item.doc);
      const placeholder = normText(el.getAttribute('placeholder') || '', 40);
      const disabled = !!(el.disabled || el.getAttribute('aria-disabled') === 'true');
      const focused = (item.doc.activeElement === el);

      let value = '';
      let checked = null;
      let options = null;
      let rangeMeta = null;
      if (tag === 'input' || tag === 'textarea') {
        if (type === 'checkbox' || type === 'radio') {
          checked = !!el.checked;
        } else if (type === 'password') {
          value = el.value ? '***' : '';
        } else if (type === 'range') {
          value = String(el.value || '');
          rangeMeta = { min: el.min || '0', max: el.max || '100', step: el.step || '1' };
        } else {
          value = normText(el.value || '', 60);
        }
      } else if (tag === 'select') {
        options = Array.from(el.options || []).slice(0, 12).map(o => normText(o.text || o.value || '', 36));
        const selOpt = el.options && el.selectedIndex >= 0 ? el.options[el.selectedIndex] : null;
        value = selOpt ? normText(selOpt.text || selOpt.value || '', 40) : '';
      } else if (role === 'checkbox' || role === 'switch' || role === 'radio') {
        checked = el.getAttribute('aria-checked') === 'true';
      } else if (el.isContentEditable) {
        value = normText(el.innerText || '', 60);
      }

      const expanded = el.getAttribute('aria-expanded');
      const href = tag === 'a' ? normText(el.getAttribute('href') || '', 80) : '';

      // Capture compact enclosing card/row context (used to disambiguate repeated buttons like "Add to Cart", "Edit", "Select")
      let context = '';
      try {
        let anc = el.parentElement;
        for (let up = 0; up < 5 && anc && anc !== item.doc.body; up++, anc = anc.parentElement) {
          const atag = anc.tagName.toLowerCase();
          const arole = (anc.getAttribute('role') || '').toLowerCase();
          const acls = typeof anc.className === 'string' ? anc.className.toLowerCase() : '';
          const ar = anc.getBoundingClientRect();
          const isRowOrCard =
            atag === 'tr' || atag === 'li' || atag === 'article' ||
            arole === 'row' || arole === 'listitem' ||
            /card|item|row|product|result|entry|tile/.test(acls);
          if (isRowOrCard && ar.height <= 260 && ar.width >= 160) {
            const rawCtx = normText(anc.innerText || anc.textContent || '', 110);
            if (rawCtx && rawCtx.toLowerCase() !== label.toLowerCase()) {
              context = rawCtx;
              break;
            }
          }
        }
      } catch (_) {}

      elements.push({
        id: sid,
        tag,
        role: role || undefined,
        type: type || undefined,
        category: cat,
        label,
        context: context || undefined,
        placeholder: placeholder || undefined,
        value: value || undefined,
        checked: checked !== null ? checked : undefined,
        disabled: disabled || undefined,
        focused: focused || undefined,
        expanded: expanded || undefined,
        options: options || undefined,
        range: rangeMeta || undefined,
        href: href || undefined,
        rect: [Math.round(item.vx1), Math.round(item.vy1), Math.round(item.w), Math.round(item.h)],
        center: [item.cx, item.cy],
        framePath: item.framePath.length ? item.framePath : undefined,
        inShadow: item.inShadow || undefined,
      });

      if (overlay) {
        const col = colorMap[cat] || colorMap.link;
        const box = document.createElement('div');
        box.style.cssText = [
          'position:fixed',
          `left:${Math.round(item.vx1)}px`,
          `top:${Math.round(item.vy1)}px`,
          `width:${Math.max(4, Math.round(item.w))}px`,
          `height:${Math.max(4, Math.round(item.h))}px`,
          `border:1.5px solid ${col.border}`,
          'border-radius:3px',
          'box-sizing:border-box',
          'pointer-events:none'
        ].join(';');
        overlay.appendChild(box);

        const digits = String(sid).length;
        const bw = 10 + digits * 7;
        const bh = 15;
        // Prefer placing badge just above top-left corner so it doesn't cover text inside button/input
        const prefY = item.vy1 >= bh + 2 ? item.vy1 - bh + 1 : item.vy1;
        const [bx, by] = placeBadge(item.vx1, prefY, bw, bh);

        const badge = document.createElement('div');
        badge.textContent = String(sid);
        badge.style.cssText = [
          'position:fixed',
          `left:${Math.round(bx)}px`,
          `top:${Math.round(by)}px`,
          `min-width:${bw}px`,
          `height:${bh}px`,
          `line-height:${bh}px`,
          `background:${col.bg}`,
          'color:#ffffff',
          'font:700 11px/15px ui-monospace,SFMono-Regular,Menlo,monospace',
          'text-align:center',
          'padding:0 3px',
          'border-radius:3px',
          'box-shadow:0 1px 2px rgba(0,0,0,0.45)',
          'pointer-events:none'
        ].join(';');
        overlay.appendChild(badge);
      }
    });

    // Only attach `context` to elements whose label is repeated (>=2 times) or generic/empty, keeping prompt compact!
    const labelCounts = new Map();
    for (const e of elements) {
      const k = (e.label || '').toLowerCase();
      labelCounts.set(k, (labelCounts.get(k) || 0) + 1);
    }
    for (const e of elements) {
      const k = (e.label || '').toLowerCase();
      const dup = (labelCounts.get(k) || 0) >= 2 || k === '' || k.length <= 3;
      if (!dup) delete e.context;
    }

    // Optional clean coordinate grid over large <canvas> UIs for pure visual grounding
    if (overlay && showCanvasGrid && canvases.length > 0) {
      for (const cv of canvases) {
        const gbox = document.createElement('div');
        gbox.style.cssText = [
          'position:fixed',
          `left:${cv.x}px`, `top:${cv.y}px`, `width:${cv.w}px`, `height:${cv.h}px`,
          'border:2px dashed #ec4899', 'box-sizing:border-box', 'pointer-events:none'
        ].join(';');
        // Draw coordinate ticks on ALL 4 sides (top, bottom, left, right) so distant buttons stay easy to read!
        const stepX = Math.max(80, Math.round(cv.w / 6 / 20) * 20);
        const stepY = Math.max(60, Math.round(cv.h / 5 / 20) * 20);
        for (let dx = stepX; dx < cv.w - 20; dx += stepX) {
          const line = document.createElement('div');
          line.style.cssText = `position:absolute;left:${dx}px;top:0;width:1px;height:100%;background:rgba(236,72,153,0.22);`;
          gbox.appendChild(line);
          for (const edge of ['top:2px', 'bottom:2px']) {
            const lbl = document.createElement('div');
            lbl.textContent = `x=${cv.x + dx}`;
            lbl.style.cssText = `position:absolute;left:${dx + 2}px;${edge};font:700 10px monospace;color:#fff;background:rgba(219,39,119,0.82);padding:0 2px;border-radius:2px;`;
            gbox.appendChild(lbl);
          }
        }
        for (let dy = stepY; dy < cv.h - 20; dy += stepY) {
          const line = document.createElement('div');
          line.style.cssText = `position:absolute;left:0;top:${dy}px;width:100%;height:1px;background:rgba(236,72,153,0.22);`;
          gbox.appendChild(line);
          for (const edge of ['left:2px', 'right:2px']) {
            const lbl = document.createElement('div');
            lbl.textContent = `y=${cv.y + dy}`;
            lbl.style.cssText = `position:absolute;${edge};top:${dy + 2}px;font:700 10px monospace;color:#fff;background:rgba(219,39,119,0.82);padding:0 2px;border-radius:2px;`;
            gbox.appendChild(lbl);
          }
        }
        overlay.appendChild(gbox);
      }
    }

    // Optional visual Set-of-Mark badges for Python-detected <canvas> interactive regions (OmniParser-lite!)
    if (overlay && Array.isArray(opts.extraRegions)) {
      for (const reg of opts.extraRegions) {
        const [rx, ry, rw, rh] = reg.rect;
        const sid = reg.id;
        const box = document.createElement('div');
        box.style.cssText = [
          'position:fixed',
          `left:${rx}px`, `top:${ry}px`, `width:${rw}px`, `height:${rh}px`,
          'border:2px solid #06b6d4', 'border-radius:4px', 'box-sizing:border-box', 'pointer-events:none'
        ].join(';');
        overlay.appendChild(box);
        const badge = document.createElement('div');
        badge.textContent = String(sid);
        badge.style.cssText = [
          'position:fixed',
          `left:${rx}px`, `top:${Math.max(1, ry - 16)}px`,
          'height:16px', 'line-height:16px', 'background:#0891b2', 'color:#fff',
          'font:700 11px/16px ui-monospace,monospace', 'padding:0 4px', 'border-radius:3px',
          'box-shadow:0 1px 3px rgba(0,0,0,0.6)', 'pointer-events:none'
        ].join(';');
        overlay.appendChild(badge);
      }
    }

    // Optional Skydive-style highlight ring for last action (for visual audit trail)
    if (overlay && highlightRect && highlightRect.length === 4) {
      const [hx, hy, hw, hh] = highlightRect;
      const ring = document.createElement('div');
      ring.id = HIGHLIGHT_ID;
      ring.style.cssText = [
        'position:fixed',
        `left:${hx - 4}px`, `top:${hy - 4}px`, `width:${hw + 8}px`, `height:${hh + 8}px`,
        'border:3px solid #facc15', 'border-radius:6px',
        'box-shadow:0 0 12px rgba(250,204,21,0.85)',
        'pointer-events:none'
      ].join(';');
      overlay.appendChild(ring);
    }

    if (overlay && document.documentElement) {
      document.documentElement.appendChild(overlay);
    }

    // Scroll & page text snapshot (excluding our overlay)
    const docEl = document.documentElement;
    const scrollY = Math.round(window.scrollY || docEl.scrollTop || 0);
    const scrollH = Math.round(Math.max(docEl.scrollHeight, document.body ? document.body.scrollHeight : 0));
    const scrollBelow = Math.max(0, scrollH - (scrollY + vh));

    // Collect viewport-aware visible text excerpt (when scrolled down, extract text actually inside current viewport!)
    const textChunks = [];
    function collectViewportText(doc) {
      if (!doc || !doc.body) return '';
      const out = [];
      let total = 0;
      try {
        const tw = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
        const rng = doc.createRange();
        let node;
        while ((node = tw.nextNode()) && total < 2200) {
          const val = (node.nodeValue || '').replace(/\s+/g, ' ').trim();
          if (!val) continue;
          const par = node.parentElement;
          if (!par) continue;
          const ptag = par.tagName;
          if (ptag === 'SCRIPT' || ptag === 'STYLE' || ptag === 'NOSCRIPT') continue;
          if (par.closest && par.closest(`#${OVERLAY_ID}`)) continue;
          rng.selectNodeContents(node);
          const r = rng.getBoundingClientRect();
          if (r.width < 1 || r.height < 1) continue;
          if (r.bottom < -20 || r.top > vh + 20) continue;
          out.push(val);
          total += val.length + 1;
        }
      } catch (_) {}
      return out.join(' ').trim();
    }
    function collectText(root, depth) {
      if (depth > 3 || textChunks.join('\n').length > 2600) return;
      if (depth === 0 && scrollY > 120) {
        const vpTxt = collectViewportText(document);
        if (vpTxt.length >= 60) {
          textChunks.push('[VIEWPORT TEXT @ y=' + scrollY + ']\n' + vpTxt.slice(0, 1800));
        }
      }
      const body = root.body || root;
      if (textChunks.length === 0 && body && body.innerText) {
        const cleaned = body.innerText.replace(/\n{3,}/g, '\n\n').trim();
        if (cleaned) textChunks.push(cleaned.slice(0, 1800));
      }
      try {
        for (const el of root.querySelectorAll('*')) {
          if (el.id === OVERLAY_ID) continue;
          if (el.shadowRoot) {
            const st = normText(el.shadowRoot.textContent || '', 400);
            if (st) textChunks.push('[ShadowDOM] ' + st);
            // Recurse into nested shadow roots too!
            for (const sub of el.shadowRoot.querySelectorAll('*')) {
              if (sub.shadowRoot) {
                const st2 = normText(sub.shadowRoot.textContent || '', 400);
                if (st2) textChunks.push('[NestedShadowDOM] ' + st2);
              }
            }
          }
          if (el.tagName === 'IFRAME') {
            try {
              if (el.contentDocument && el.contentDocument.body) {
                const it = (el.contentDocument.body.innerText || '').trim().slice(0, 700);
                if (it) textChunks.push('[Iframe] ' + it);
              }
            } catch (_) {}
          }
        }
      } catch (_) {}
    }
    collectText(document, 0);

    return {
      url: location.href,
      title: document.title || '',
      viewport: [vw, vh],
      scroll: { y: scrollY, max_y: Math.max(0, scrollH - vh), total_h: scrollH, below_px: scrollBelow },
      modals: modals.slice(0, 4),
      alerts: alerts.slice(0, 6),
      canvases,
      elements,
      total_candidates: deduped.length,
      visible_text: textChunks.join('\n---\n').slice(0, 2600),
    };
  }

  function findMarkedElement(sid) {
    const sel = `[data-skydive-id="${sid}"]`;
    function search(root) {
      try {
        const direct = root.querySelector(sel);
        if (direct) return { el: direct, doc: root.ownerDocument || root };
        for (const el of root.querySelectorAll('*')) {
          if (el.shadowRoot) {
            const found = search(el.shadowRoot);
            if (found) return found;
          }
          if (el.tagName === 'IFRAME') {
            try {
              if (el.contentDocument) {
                const found = search(el.contentDocument);
                if (found) return found;
              }
            } catch (_) {}
          }
        }
      } catch (_) {}
      return null;
    }
    return search(document);
  }

  function jsActById(sid, action, payload) {
    const hit = findMarkedElement(sid);
    if (!hit) return { ok: false, error: `Element [${sid}] not found in DOM/Shadow/Iframe` };
    const { el, doc } = hit;
    const win = doc.defaultView || window;
    try {
      el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    } catch (_) {}

    if (action === 'click') {
      try { el.focus(); } catch (_) {}
      try {
        el.dispatchEvent(new win.PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
        el.dispatchEvent(new win.MouseEvent('mousedown', { bubbles: true, cancelable: true }));
        el.dispatchEvent(new win.PointerEvent('pointerup', { bubbles: true, cancelable: true }));
        el.dispatchEvent(new win.MouseEvent('mouseup', { bubbles: true, cancelable: true }));
        el.click();
        return { ok: true, method: 'js_click' };
      } catch (e) {
        return { ok: false, error: String(e) };
      }
    }
    if (action === 'hover') {
      try {
        el.dispatchEvent(new win.PointerEvent('pointerover', { bubbles: true }));
        el.dispatchEvent(new win.PointerEvent('pointerenter', { bubbles: false }));
        el.dispatchEvent(new win.MouseEvent('mouseover', { bubbles: true }));
        el.dispatchEvent(new win.MouseEvent('mouseenter', { bubbles: false }));
        return { ok: true, method: 'js_hover' };
      } catch (e) {
        return { ok: false, error: String(e) };
      }
    }
    if (action === 'fill') {
      const val = String(payload ?? '');
      try { el.focus(); } catch (_) {}
      const tag = el.tagName.toLowerCase();
      if (tag === 'input' || tag === 'textarea') {
        const proto = tag === 'input' ? win.HTMLInputElement.prototype : win.HTMLTextAreaElement.prototype;
        const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
        if (setter) setter.call(el, val);
        else el.value = val;
        el.dispatchEvent(new win.Event('input', { bubbles: true }));
        el.dispatchEvent(new win.Event('change', { bubbles: true }));
        return { ok: true, method: 'js_fill', value: el.value };
      }
      if (el.isContentEditable) {
        el.textContent = val;
        el.dispatchEvent(new win.Event('input', { bubbles: true }));
        return { ok: true, method: 'js_contenteditable' };
      }
      return { ok: false, error: `Element [${sid}] (${tag}) is not fillable` };
    }
    if (action === 'select') {
      const want = String(payload ?? '').trim().toLowerCase();
      if (el.tagName.toLowerCase() === 'select') {
        const opts = Array.from(el.options);
        const match = opts.find(o => o.value.toLowerCase() === want || o.text.trim().toLowerCase() === want)
                   || opts.find(o => o.text.trim().toLowerCase().includes(want));
        if (!match) return { ok: false, error: `Option "${payload}" not found in <select>` };
        el.value = match.value;
        el.dispatchEvent(new win.Event('input', { bubbles: true }));
        el.dispatchEvent(new win.Event('change', { bubbles: true }));
        return { ok: true, method: 'js_select', selected: match.text };
      }
      return { ok: false, error: `Element [${sid}] is not a native <select>` };
    }
    return { ok: false, error: `Unknown jsAct action: ${action}` };
  }

  window.__skydive = {
    observeAndMark,
    cleanupOverlay,
    jsActById,
    findMarkedElement,
  };
})();
