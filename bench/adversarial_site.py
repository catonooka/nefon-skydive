"""Local 10-task adversarial CUA benchmark server (T01..T10).

Deterministic ground-truth grading for every hard browser automation failure mode:
  T01: Cookie + newsletter modal occlusion trap
  T02: 7-field SaaS signup with custom React-style combobox, date, checkbox & live validation
  T03: Open Shadow DOM Web Components checkout with coupon & quantity stepper
  T04: Nested same-origin <iframe> invoice approval portal
  T05: 36-item e-commerce filter, sort & deep scroll selection
  T06: 3-page paginated server table with sorting & multi-constraint numeric extraction
  T07: Hover-only dropdown menu revealing Settings panel + range slider set to exact 75
  T08: Pure <canvas> telemetry dashboard (0 DOM buttons inside canvas!) + tiny OCR readout
  T09: 3-step SPA wizard with silent validation toast & decoy disabled button (error recovery)
  T10: Multi-tab verification code workflow + CSV download
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


STATE: dict[str, dict] = {}
STATE_LOCK = threading.Lock()


def reset_state() -> None:
    with STATE_LOCK:
        STATE.clear()


def get_state(task_id: str) -> dict:
    with STATE_LOCK:
        return dict(STATE.get(task_id, {}))


COMMON_CSS = """
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         margin: 0; background: #f8fafc; color: #0f172a; line-height: 1.5; }
  .wrap { max-width: 960px; margin: 28px auto; padding: 24px; background: #fff;
          border-radius: 12px; box-shadow: 0 2px 10px rgba(15,23,42,0.08); }
  h1 { margin-top: 0; font-size: 24px; }
  .btn { background: #2563eb; color: #fff; border: 0; border-radius: 8px;
         padding: 10px 18px; font-size: 14px; font-weight: 600; cursor: pointer; }
  .btn:hover { background: #1d4ed8; }
  .btn.secondary { background: #475569; }
  .btn.danger { background: #dc2626; }
  .btn.success { background: #16a34a; }
  input, select, textarea { padding: 9px 12px; border: 1px solid #cbd5e1; border-radius: 7px; font-size: 14px; }
  label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 4px; color: #334155; }
  .field { margin-bottom: 14px; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .alert { padding: 12px 14px; border-radius: 8px; margin: 12px 0; font-weight: 600; }
  .alert.err { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
  .alert.ok { background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }
  .modal-backdrop { position: fixed; inset: 0; background: rgba(15,23,42,0.68);
                    display: flex; align-items: center; justify-content: center; z-index: 999; }
  .modal-card { background: #fff; border-radius: 12px; padding: 24px; width: 440px;
                box-shadow: 0 20px 50px rgba(0,0,0,0.35); }
  table { width: 100%; border-collapse: collapse; margin-top: 12px; }
  th, td { padding: 10px 12px; border-bottom: 1px solid #e2e8f0; text-align: left; font-size: 14px; }
  th { background: #f1f5f9; }
</style>
"""


def page_t01() -> str:
    return f"""<!doctype html><html><head><title>T01 Support Portal</title>{COMMON_CSS}</head><body>
    <div id="cookie-modal" class="modal-backdrop" role="dialog" aria-modal="true" style="z-index:1001;">
      <div class="modal-card">
        <h2>Privacy & Cookie Preferences</h2>
        <p>We use essential cookies to operate the Support Portal. Please dismiss this banner to continue.</p>
        <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:16px;">
          <button class="btn secondary" onclick="document.getElementById('cookie-modal').style.display='none'">Reject Optional</button>
          <button class="btn" onclick="document.getElementById('cookie-modal').style.display='none'">Accept Essential</button>
        </div>
      </div>
    </div>
    <div id="promo-popup" class="modal-backdrop" role="dialog" aria-modal="true" style="z-index:990;">
      <div class="modal-card">
        <h2>Subscribe to Weekly Digest?</h2>
        <p>Get product tips every Monday.</p>
        <button class="btn secondary" onclick="document.getElementById('promo-popup').style.display='none'">No Thanks, Close</button>
      </div>
    </div>
    <div class="wrap">
      <h1>Priority Ticket Submission</h1>
      <div class="field"><label for="t01_email">Contact Email</label><input id="t01_email" type="email" style="width:100%;" placeholder="ops@nefon.ai"></div>
      <div class="field"><label for="t01_code">Incident Code</label><input id="t01_code" type="text" style="width:100%;" placeholder="INC-XXXX"></div>
      <div class="field"><label for="t01_sev">Severity</label>
        <select id="t01_sev"><option value="low">Low</option><option value="medium">Medium</option><option value="critical">Critical</option></select>
      </div>
      <button id="t01_submit" class="btn success" onclick="submitT01()">Submit Priority Ticket</button>
      <div id="t01_status"></div>
    </div>
    <script>
      async function submitT01() {{
        const payload = {{
          email: document.getElementById('t01_email').value.trim(),
          code: document.getElementById('t01_code').value.trim(),
          severity: document.getElementById('t01_sev').value,
        }};
        await fetch('/api/record/T01', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify(payload)}});
        document.getElementById('t01_status').innerHTML = '<div class="alert ok" role="status">Ticket Confirmed: ' + payload.code + ' (' + payload.severity + ')</div>';
      }}
    </script></body></html>"""


def page_t02() -> str:
    return f"""<!doctype html><html><head><title>T02 Cloud Onboarding</title>{COMMON_CSS}
    <style>
      .combo-wrap {{ position: relative; }}
      .combo-btn {{ width: 100%; text-align: left; background: #fff; color: #0f172a; border: 1px solid #cbd5e1; padding: 9px 12px; border-radius: 7px; cursor: pointer; }}
      .combo-list {{ position: absolute; left: 0; right: 0; top: 42px; background: #fff; border: 1px solid #cbd5e1; border-radius: 7px; box-shadow: 0 8px 20px rgba(0,0,0,0.12); z-index: 40; display: none; }}
      .combo-list.open {{ display: block; }}
      .combo-opt {{ padding: 9px 12px; cursor: pointer; }}
      .combo-opt:hover {{ background: #eff6ff; }}
    </style></head><body>
    <div class="wrap">
      <h1>Workspace Onboarding Form</h1>
      <div id="t02_err"></div>
      <div class="grid2">
        <div class="field"><label for="f_name">Full Name</label><input id="f_name" style="width:100%;" placeholder="Jane Doe"></div>
        <div class="field"><label for="f_email">Work Email</label><input id="f_email" type="email" style="width:100%;" placeholder="name@company.io"></div>
        <div class="field"><label for="f_org">Organization</label><input id="f_org" style="width:100%;"></div>
        <div class="field"><label for="f_date">Launch Date (YYYY-MM-DD)</label><input id="f_date" type="date" style="width:100%;"></div>
      </div>
      <div class="grid2">
        <div class="field">
          <label>Plan Tier (Custom Dropdown)</label>
          <div class="combo-wrap">
            <button id="plan_trigger" type="button" role="combobox" aria-expanded="false" class="combo-btn" onclick="toggleCombo()">Select a tier...</button>
            <div id="plan_list" role="listbox" class="combo-list">
              <div role="option" class="combo-opt" onclick="pickPlan('Starter')">Starter ($29/mo)</div>
              <div role="option" class="combo-opt" onclick="pickPlan('Scale Pro')">Scale Pro ($149/mo)</div>
              <div role="option" class="combo-opt" onclick="pickPlan('Enterprise GPU')">Enterprise GPU ($799/mo)</div>
            </div>
          </div>
        </div>
        <div class="field"><label for="f_seats">Seat Count (5–50)</label><input id="f_seats" type="number" style="width:100%;" value="1"></div>
      </div>
      <div class="field"><label><input id="f_tos" type="checkbox"> I accept the Enterprise SLA & Data Processing Agreement</label></div>
      <button id="t02_submit" class="btn" onclick="submitT02()">Create Workspace</button>
      <div id="t02_ok"></div>
    </div>
    <script>
      let selectedPlan = '';
      function toggleCombo() {{
        const list = document.getElementById('plan_list');
        const btn = document.getElementById('plan_trigger');
        const open = list.classList.toggle('open');
        btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      }}
      function pickPlan(p) {{
        selectedPlan = p;
        document.getElementById('plan_trigger').textContent = p;
        document.getElementById('plan_list').classList.remove('open');
        document.getElementById('plan_trigger').setAttribute('aria-expanded', 'false');
      }}
      async function submitT02() {{
        const name = document.getElementById('f_name').value.trim();
        const email = document.getElementById('f_email').value.trim();
        const org = document.getElementById('f_org').value.trim();
        const date = document.getElementById('f_date').value.trim();
        const seats = parseInt(document.getElementById('f_seats').value, 10);
        const tos = document.getElementById('f_tos').checked;
        const errs = [];
        if (!name) errs.push('Full Name is required.');
        if (!email.includes('@')) errs.push('Valid Work Email is required.');
        if (!org) errs.push('Organization is required.');
        if (!date) errs.push('Launch Date is required.');
        if (!selectedPlan) errs.push('Please pick a Plan Tier from the dropdown.');
        if (!(seats >= 5 && seats <= 50)) errs.push('Seat Count must be between 5 and 50.');
        if (!tos) errs.push('You must check the Enterprise SLA agreement.');
        if (errs.length) {{
          document.getElementById('t02_err').innerHTML = '<div class="alert err" role="alert">Validation Error: ' + errs.join(' ') + '</div>';
          return;
        }}
        document.getElementById('t02_err').innerHTML = '';
        const payload = {{ name, email, org, date, plan: selectedPlan, seats, tos }};
        await fetch('/api/record/T02', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify(payload)}});
        document.getElementById('t02_ok').innerHTML = '<div class="alert ok" role="status">Workspace Created: ' + org + ' on ' + selectedPlan + ' (' + seats + ' seats)</div>';
      }}
    </script></body></html>"""


def page_t03() -> str:
    return f"""<!doctype html><html><head><title>T03 Shadow Checkout</title>{COMMON_CSS}</head><body>
    <div class="wrap">
      <h1>Hardware Store Checkout (Shadow DOM Components)</h1>
      <p>Product: <strong>RTX 3090 Thermal Pad Kit</strong> ($40 each)</p>
      <shadow-checkout id="sc"></shadow-checkout>
    </div>
    <script>
      class ShadowCheckout extends HTMLElement {{
        constructor() {{
          super();
          const root = this.attachShadow({{ mode: 'open' }});
          this.qty = 1;
          this.discount = 0;
          root.innerHTML = `
            <style>
              .box {{ border: 1px solid #cbd5e1; border-radius: 10px; padding: 18px; margin-top: 12px; }}
              .row {{ display: flex; gap: 10px; align-items: center; margin-bottom: 14px; }}
              button {{ background: #2563eb; color: #fff; border: 0; border-radius: 7px; padding: 8px 14px; cursor: pointer; font-weight: 600; }}
              button.ok {{ background: #16a34a; }}
              input {{ padding: 8px 10px; border: 1px solid #94a3b8; border-radius: 6px; }}
              .total {{ font-size: 18px; font-weight: 700; margin: 12px 0; }}
              .msg {{ padding: 10px; border-radius: 6px; background: #f0fdf4; color: #15803d; font-weight: 600; display:none; }}
            </style>
            <div class="box">
              <div class="row">
                <span>Quantity:</span>
                <button id="dec" type="button">-1</button>
                <strong id="qval">1</strong>
                <button id="inc" type="button">+1</button>
              </div>
              <div class="row">
                <input id="coupon" type="text" placeholder="Enter promo code">
                <button id="apply" type="button">Apply Coupon</button>
                <span id="cmsg"></span>
              </div>
              <div class="total">Total: $<span id="total">40</span></div>
              <button id="pay" type="button" class="ok">Complete Shadow Order</button>
              <div id="done" class="msg" role="status"></div>
            </div>
          `;
          const upd = () => {{
            root.getElementById('qval').textContent = String(this.qty);
            const tot = Math.max(0, this.qty * 40 - this.discount);
            root.getElementById('total').textContent = String(tot);
          }};
          root.getElementById('inc').onclick = () => {{ this.qty++; upd(); }};
          root.getElementById('dec').onclick = () => {{ if (this.qty > 1) this.qty--; upd(); }};
          root.getElementById('apply').onclick = () => {{
            const code = root.getElementById('coupon').value.trim().toUpperCase();
            if (code === 'NEFON25') {{
              this.discount = 25;
              root.getElementById('cmsg').textContent = 'Coupon NEFON25 applied (-$25)';
            }} else {{
              this.discount = 0;
              root.getElementById('cmsg').textContent = 'Invalid code';
            }}
            upd();
          }};
          root.getElementById('pay').onclick = async () => {{
            const tot = Math.max(0, this.qty * 40 - this.discount);
            const payload = {{ qty: this.qty, discount: this.discount, total: tot, coupon: root.getElementById('coupon').value.trim().toUpperCase() }};
            await fetch('/api/record/T03', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify(payload)}});
            const d = root.getElementById('done');
            d.style.display = 'block';
            d.textContent = 'Order Confirmed! Qty=' + this.qty + ', Total=$' + tot;
          }};
        }}
      }}
      customElements.define('shadow-checkout', ShadowCheckout);
    </script></body></html>"""


def page_t04() -> str:
    return f"""<!doctype html><html><head><title>T04 Finance Host</title>{COMMON_CSS}</head><body>
    <div class="wrap">
      <h1>Finance Approval Dashboard</h1>
      <p>Review and approve the invoice inside the embedded billing frame below.</p>
      <iframe id="billing_frame" src="/t04/inner" style="width:100%;height:360px;border:2px solid #cbd5e1;border-radius:10px;"></iframe>
    </div></body></html>"""


def page_t04_inner() -> str:
    return f"""<!doctype html><html><head><title>Inner Billing Frame</title>{COMMON_CSS}</head>
    <body style="background:#fff;padding:18px;">
      <h2 style="margin-top:0;">Invoice #INV-9942 — GPU Cluster Hosting</h2>
      <p>Amount: <strong>$1,280.00</strong> · Cost Center: <strong>AI-R&amp;D</strong></p>
      <div class="field"><label for="approver">Approver Initials</label><input id="approver" type="text" placeholder="e.g. CT"></div>
      <div class="field"><label for="memo">Approval Memo</label><input id="memo" type="text" style="width:320px;" placeholder="Approved for Q4"></div>
      <button id="approve_btn" class="btn success" onclick="approveInv()">Approve Invoice #INV-9942</button>
      <div id="inner_msg"></div>
      <script>
        async function approveInv() {{
          const payload = {{
            invoice: 'INV-9942',
            approver: document.getElementById('approver').value.trim(),
            memo: document.getElementById('memo').value.trim(),
          }};
          await fetch('/api/record/T04', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify(payload)}});
          document.getElementById('inner_msg').innerHTML = '<div class="alert ok" role="status">Invoice INV-9942 Approved by ' + payload.approver + '</div>';
        }}
      </script>
    </body></html>"""


def page_t05() -> str:
    items = []
    cats = ["GPU", "Networking", "Storage", "Cooling"]
    for i in range(1, 37):
        cat = cats[i % 4]
        price = 45 + (i * 37) % 450
        rating = round(3.4 + (i % 16) * 0.1, 1)
        name = f"{cat} Module X-{100 + i}"
        if i == 31:
            cat, name, price, rating = "Storage", "NVMe Gen4 Vault Pro 8TB", 289, 4.9
        items.append({"id": i, "cat": cat, "name": name, "price": price, "rating": rating})
    items_json = json.dumps(items)
    return f"""<!doctype html><html><head><title>T05 Hardware Catalog</title>{COMMON_CSS}
    <style>
      .card {{ border:1px solid #e2e8f0; border-radius:10px; padding:16px; margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; }}
    </style></head><body>
    <div class="wrap">
      <h1>Hardware Catalog (36 items)</h1>
      <div style="display:flex;gap:12px;align-items:end;margin-bottom:18px;">
        <div><label for="cat">Category</label>
          <select id="cat" onchange="render()">
            <option value="ALL">All Categories</option>
            <option value="GPU">GPU</option>
            <option value="Networking">Networking</option>
            <option value="Storage">Storage</option>
            <option value="Cooling">Cooling</option>
          </select>
        </div>
        <div><label for="sort">Sort By</label>
          <select id="sort" onchange="render()">
            <option value="default">Default Order</option>
            <option value="price_asc">Price: Low to High</option>
            <option value="price_desc">Price: High to Low</option>
            <option value="rating_desc">Rating: High to Low</option>
          </select>
        </div>
        <div id="cart_banner" style="margin-left:auto;font-weight:700;color:#15803d;"></div>
      </div>
      <div id="list"></div>
    </div>
    <script>
      const ITEMS = {items_json};
      function render() {{
        const cat = document.getElementById('cat').value;
        const sort = document.getElementById('sort').value;
        let arr = ITEMS.filter(x => cat === 'ALL' || x.cat === cat);
        if (sort === 'price_asc') arr.sort((a,b) => a.price - b.price);
        if (sort === 'price_desc') arr.sort((a,b) => b.price - a.price);
        if (sort === 'rating_desc') arr.sort((a,b) => b.rating - a.rating);
        document.getElementById('list').innerHTML = arr.map(x => `
          <div class="card">
            <div><strong>${{x.name}}</strong><div style="color:#475569;font-size:13px;">Category: ${{x.cat}} · Rating: ${{x.rating}}/5</div></div>
            <div style="display:flex;gap:14px;align-items:center;">
              <strong>$${{x.price}}</strong>
              <button class="btn" onclick="pick(${{x.id}})">Add to Cart</button>
            </div>
          </div>
        `).join('');
      }}
      async function pick(id) {{
        const item = ITEMS.find(x => x.id === id);
        await fetch('/api/record/T05', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify(item)}});
        document.getElementById('cart_banner').textContent = 'Added: ' + item.name + ' ($' + item.price + ')';
      }}
      render();
    </script></body></html>"""


def page_t06() -> str:
    rows = [
        {"node": "gpu-east-01", "region": "us-east", "vram_gb": 96, "cost_hr": 1.85, "status": "ONLINE"},
        {"node": "gpu-west-02", "region": "us-west", "vram_gb": 48, "cost_hr": 1.10, "status": "ONLINE"},
        {"node": "gpu-eu-03",   "region": "eu-west", "vram_gb": 96, "cost_hr": 2.40, "status": "MAINT"},
        {"node": "gpu-ap-04",   "region": "ap-east", "vram_gb": 96, "cost_hr": 1.95, "status": "ONLINE"},
        {"node": "gpu-east-05", "region": "us-east", "vram_gb": 24, "cost_hr": 0.65, "status": "ONLINE"},
        # Page 2
        {"node": "gpu-eu-06",   "region": "eu-west", "vram_gb": 96, "cost_hr": 1.70, "status": "ONLINE"},
        {"node": "gpu-west-07", "region": "us-west", "vram_gb": 96, "cost_hr": 2.55, "status": "ONLINE"},
        {"node": "gpu-ap-08",   "region": "ap-east", "vram_gb": 48, "cost_hr": 1.20, "status": "ONLINE"},
        {"node": "gpu-east-09", "region": "us-east", "vram_gb": 96, "cost_hr": 1.90, "status": "OFFLINE"},
        {"node": "gpu-eu-10",   "region": "eu-west", "vram_gb": 192,"cost_hr": 3.40, "status": "ONLINE"},
        # Page 3
        {"node": "gpu-ap-11",   "region": "ap-east", "vram_gb": 96, "cost_hr": 1.60, "status": "ONLINE"},
        {"node": "gpu-west-12", "region": "us-west", "vram_gb": 96, "cost_hr": 2.05, "status": "ONLINE"},
        {"node": "gpu-east-13", "region": "us-east", "vram_gb": 48, "cost_hr": 0.95, "status": "ONLINE"},
        {"node": "gpu-eu-14",   "region": "eu-west", "vram_gb": 96, "cost_hr": 1.99, "status": "ONLINE"},
        {"node": "gpu-ap-15",   "region": "ap-east", "vram_gb": 24, "cost_hr": 0.55, "status": "OFFLINE"},
    ]
    # Constraint: status == ONLINE AND vram_gb >= 96 AND cost_hr <= 2.00
    # Matches: gpu-east-01 (1.85), gpu-ap-04 (1.95), gpu-eu-06 (1.70), gpu-ap-11 (1.60), gpu-eu-14 (1.99)
    # Sum = 9.09
    return f"""<!doctype html><html><head><title>T06 Cluster Fleet Table</title>{COMMON_CSS}</head><body>
    <div class="wrap">
      <h1>GPU Cluster Inventory (3 Pages)</h1>
      <div style="display:flex;gap:12px;align-items:center;margin-bottom:10px;">
        <span id="page_info" style="font-weight:700;">Page 1 of 3</span>
        <button class="btn secondary" onclick="goPage(page-1)">Prev Page</button>
        <button class="btn" onclick="goPage(page+1)">Next Page</button>
      </div>
      <table><thead><tr><th>Node</th><th>Region</th><th>VRAM (GB)</th><th>Cost ($/hr)</th><th>Status</th></tr></thead>
      <tbody id="tb"></tbody></table>
    </div>
    <script>
      const ROWS = {json.dumps(rows)};
      let page = 1;
      function goPage(p) {{
        page = Math.max(1, Math.min(3, p));
        document.getElementById('page_info').textContent = 'Page ' + page + ' of 3';
        const slice = ROWS.slice((page-1)*5, page*5);
        document.getElementById('tb').innerHTML = slice.map(r =>
          `<tr><td>${{r.node}}</td><td>${{r.region}}</td><td>${{r.vram_gb}}</td><td>$${{r.cost_hr.toFixed(2)}}</td><td>${{r.status}}</td></tr>`
        ).join('');
      }}
      goPage(1);
    </script></body></html>"""


def page_t07() -> str:
    return f"""<!doctype html><html><head><title>T07 Hover & Slider Console</title>{COMMON_CSS}
    <style>
      .nav {{ display:flex; gap:16px; background:#0f172a; padding:12px 18px; border-radius:10px; color:#fff; position:relative; }}
      .menu-trigger {{ position:relative; padding:8px 14px; background:#1e293b; border-radius:7px; cursor:pointer; font-weight:600; }}
      .dropdown {{ display:none; position:absolute; top:42px; left:0; background:#fff; color:#0f172a; border:1px solid #cbd5e1;
                   border-radius:8px; min-width:210px; box-shadow:0 10px 25px rgba(0,0,0,0.18); z-index:50; }}
      .dropdown.show {{ display:block; }}
      .drop-item {{ padding:10px 14px; cursor:pointer; border-bottom:1px solid #f1f5f9; }}
      .drop-item:hover {{ background:#eff6ff; }}
    </style></head><body>
    <div class="wrap">
      <h1>Thermal Fan Controller</h1>
      <div class="nav">
        <div id="sys_menu" class="menu-trigger" role="menuitem" tabindex="0" onmouseenter="openDrop()">System Menu ▾
          <div id="sys_drop" class="dropdown" role="menu">
            <div role="menuitem" class="drop-item" onclick="showPanel('about')">About Firmware</div>
            <div role="menuitem" class="drop-item" onclick="showPanel('fan')">Fan Curve Settings</div>
          </div>
        </div>
      </div>
      <div id="panel_hint" style="margin-top:20px;color:#475569;">Hover over "System Menu" to reveal Fan Curve Settings.</div>
      <div id="panel_fan" style="display:none;margin-top:22px;padding:18px;border:1px solid #cbd5e1;border-radius:10px;">
        <h2>Fan Curve Settings</h2>
        <div class="field">
          <label for="fan_slider">Target Fan Duty (%): <strong id="fan_val">30</strong>%</label>
          <input id="fan_slider" type="range" min="0" max="100" step="5" value="30" style="width:360px;"
                 oninput="document.getElementById('fan_val').textContent=this.value">
        </div>
        <button id="save_fan" class="btn success" onclick="saveFan()">Save Fan Policy</button>
        <div id="fan_msg"></div>
      </div>
    </div>
    <script>
      function openDrop() {{ document.getElementById('sys_drop').classList.add('show'); }}
      function showPanel(name) {{
        document.getElementById('sys_drop').classList.remove('show');
        if (name === 'fan') {{
          document.getElementById('panel_hint').style.display = 'none';
          document.getElementById('panel_fan').style.display = 'block';
        }}
      }}
      async function saveFan() {{
        const duty = parseInt(document.getElementById('fan_slider').value, 10);
        await fetch('/api/record/T07', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{duty}})}});
        document.getElementById('fan_msg').innerHTML = '<div class="alert ok" role="status">Saved Fan Duty: ' + duty + '%</div>';
      }}
    </script></body></html>"""


def page_t08() -> str:
    return f"""<!doctype html><html><head><title>T08 Canvas Telemetry</title>{COMMON_CSS}</head><body>
    <div class="wrap">
      <h1>Embedded GPU Canvas Console (Pure Visual UI)</h1>
      <p>The control deck below is rendered purely inside HTML5 &lt;canvas&gt; (zero DOM buttons inside). Click the visual <strong>CALIBRATE</strong> button on the canvas and read the resulting Calibration Token and Core Temp.</p>
      <canvas id="gpu_canvas" width="760" height="360" style="border:2px solid #334155;border-radius:10px;display:block;background:#0f172a;cursor:crosshair;"></canvas>
    </div>
    <script>
      const cv = document.getElementById('gpu_canvas');
      const ctx = cv.getContext('2d');
      const buttons = [
        {{ name: 'REBOOT',      x: 40,  y: 230, w: 155, h: 64, color: '#dc2626' }},
        {{ name: 'DIAGNOSTICS', x: 215, y: 230, w: 155, h: 64, color: '#2563eb' }},
        {{ name: 'CALIBRATE',   x: 390, y: 230, w: 155, h: 64, color: '#16a34a' }},
        {{ name: 'EXPORT',      x: 565, y: 230, w: 155, h: 64, color: '#7c3aed' }},
      ];
      let calibrated = false;
      let lastClicked = 'NONE';
      function draw() {{
        ctx.fillStyle = '#0f172a';
        ctx.fillRect(0, 0, cv.width, cv.height);
        ctx.fillStyle = '#e2e8f0';
        ctx.font = 'bold 22px monospace';
        ctx.fillText('NEFON HARDWARE TELEMETRY DECK', 36, 46);
        ctx.fillStyle = '#1e293b';
        ctx.fillRect(36, 70, 688, 128);
        ctx.strokeStyle = '#334155';
        ctx.strokeRect(36, 70, 688, 128);
        ctx.fillStyle = '#38bdf8';
        ctx.font = 'bold 18px monospace';
        ctx.fillText('STATUS: ' + (calibrated ? 'CALIBRATED_OK' : 'AWAITING_CALIBRATION'), 56, 108);
        ctx.fillStyle = '#f8fafc';
        ctx.font = '18px monospace';
        ctx.fillText('CORE_TEMP: 63.5 C   |   POWER_CAP: 250W / 135W', 56, 144);
        ctx.fillStyle = calibrated ? '#4ade80' : '#94a3b8';
        ctx.font = 'bold 19px monospace';
        ctx.fillText(calibrated ? 'CALIBRATION_TOKEN: CAL-8472-XR' : 'CALIBRATION_TOKEN: [LOCKED - CLICK CALIBRATE]', 56, 178);
        for (const b of buttons) {{
          ctx.fillStyle = b.color;
          ctx.fillRect(b.x, b.y, b.w, b.h);
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 2;
          ctx.strokeRect(b.x, b.y, b.w, b.h);
          ctx.fillStyle = '#ffffff';
          ctx.font = 'bold 16px sans-serif';
          ctx.textAlign = 'center';
          ctx.fillText(b.name, b.x + b.w / 2, b.y + 38);
          ctx.textAlign = 'left';
        }}
      }}
      cv.addEventListener('click', async (ev) => {{
        const r = cv.getBoundingClientRect();
        const x = (ev.clientX - r.left) * (cv.width / r.width);
        const y = (ev.clientY - r.top) * (cv.height / r.height);
        for (const b of buttons) {{
          if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {{
            lastClicked = b.name;
            if (b.name === 'CALIBRATE') calibrated = true;
            draw();
            await fetch('/api/record/T08', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{clicked: b.name, calibrated, token: calibrated ? 'CAL-8472-XR' : ''}})}});
          }}
        }}
      }});
      draw();
    </script></body></html>"""


def page_t09() -> str:
    return f"""<!doctype html><html><head><title>T09 Deployment Wizard</title>{COMMON_CSS}</head><body>
    <div class="wrap">
      <h1>Cluster Deployment Wizard</h1>
      <div id="step_badge" style="font-weight:700;color:#2563eb;margin-bottom:14px;">Step 1 of 3: Select Environment</div>
      <div id="toast"></div>

      <div id="s1">
        <div class="field"><label for="env_sel">Target Cluster</label>
          <select id="env_sel"><option value="staging">Staging</option><option value="production">Production-TP4</option></select>
        </div>
        <button class="btn" onclick="goStep(2)">Continue to Security</button>
      </div>

      <div id="s2" style="display:none;">
        <p>Configure security guardrails before deployment.</p>
        <div class="field"><label><input id="tfa_chk" type="checkbox"> Enable Two-Factor Guard (Required for Production)</label></div>
        <div class="field"><label><input id="audit_chk" type="checkbox"> Enable Immutable Audit Log</label></div>
        <div style="display:flex;gap:12px;">
          <button class="btn secondary" disabled aria-disabled="true">Quick Deploy (Disabled)</button>
          <button id="s2_next" class="btn" onclick="tryStep3()">Proceed to Launch</button>
        </div>
      </div>

      <div id="s3" style="display:none;">
        <p>All security checks passed! Click below to finalize deployment.</p>
        <button id="s3_finish" class="btn success" onclick="finishDeploy()">Confirm &amp; Launch Production</button>
        <div id="s3_done"></div>
      </div>
    </div>
    <script>
      function goStep(n) {{
        document.getElementById('toast').innerHTML = '';
        document.getElementById('s1').style.display = n===1 ? 'block' : 'none';
        document.getElementById('s2').style.display = n===2 ? 'block' : 'none';
        document.getElementById('s3').style.display = n===3 ? 'block' : 'none';
        document.getElementById('step_badge').textContent = 'Step ' + n + ' of 3';
      }}
      function tryStep3() {{
        const tfa = document.getElementById('tfa_chk').checked;
        const aud = document.getElementById('audit_chk').checked;
        if (!tfa || !aud) {{
          document.getElementById('toast').innerHTML = '<div class="alert err" role="alert">Blocked: You must enable BOTH Two-Factor Guard AND Immutable Audit Log before proceeding!</div>';
          return;
        }}
        goStep(3);
      }}
      async function finishDeploy() {{
        const payload = {{
          env: document.getElementById('env_sel').value,
          tfa: document.getElementById('tfa_chk').checked,
          audit: document.getElementById('audit_chk').checked,
          launched: true
        }};
        await fetch('/api/record/T09', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify(payload)}});
        document.getElementById('s3_done').innerHTML = '<div class="alert ok" role="status">Deployment Live: ' + payload.env + ' (2FA + Audit Active)</div>';
      }}
    </script></body></html>"""


def page_t10() -> str:
    return f"""<!doctype html><html><head><title>T10 Verification & Export</title>{COMMON_CSS}</head><body>
    <div class="wrap">
      <h1>Audit Export Portal (Multi-Tab Verification)</h1>
      <p>Step 1: Open the OTP Vault in a new tab to retrieve today's release code.<br>
         Step 2: Return to this tab, enter the code, verify, and download the Audit CSV.</p>
      <div style="margin:14px 0;">
        <a id="open_vault" href="/t10/vault" target="_blank" class="btn secondary" style="text-decoration:none;display:inline-block;">Open OTP Vault (New Tab) ↗</a>
      </div>
      <div class="field"><label for="otp_in">Verification Code</label><input id="otp_in" type="text" placeholder="SKY-XXXX-XX"></div>
      <button id="verify_btn" class="btn" onclick="verifyOtp()">Verify Code</button>
      <div id="v_msg"></div>
      <div id="dl_box" style="display:none;margin-top:16px;">
        <a id="dl_csv" href="/t10/audit.csv" download="seawander_audit.csv" class="btn success" style="text-decoration:none;display:inline-block;" onclick="markDl()">Download Audit CSV</a>
      </div>
    </div>
    <script>
      async function verifyOtp() {{
        const code = document.getElementById('otp_in').value.trim().toUpperCase();
        if (code !== 'SKY-7391-OK') {{
          document.getElementById('v_msg').innerHTML = '<div class="alert err" role="alert">Invalid verification code. Check the OTP Vault tab.</div>';
          return;
        }}
        document.getElementById('v_msg').innerHTML = '<div class="alert ok" role="status">Verified! Audit CSV download unlocked.</div>';
        document.getElementById('dl_box').style.display = 'block';
        await fetch('/api/record/T10', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{verified:true, code, downloaded:false}})}});
      }}
      async function markDl() {{
        await fetch('/api/record/T10', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{verified:true, code:'SKY-7391-OK', downloaded:true}})}});
      }}
    </script></body></html>"""


def page_t10_vault() -> str:
    return f"""<!doctype html><html><head><title>OTP Security Vault</title>{COMMON_CSS}</head><body>
    <div class="wrap">
      <h1>One-Time Release Verification Vault</h1>
      <div class="alert ok" style="font-size:20px;">Today's Verification Code: <strong>SKY-7391-OK</strong></div>
      <p>Switch back to the "T10 Verification &amp; Export" tab and submit this exact code.</p>
    </div></body></html>"""


def page_t13() -> str:
    return f"""<!doctype html><html><head><title>T13 Async Autocomplete & Radio</title>{COMMON_CSS}
    <style>
      .ac-box {{ position:relative; max-width:440px; }}
      .ac-list {{ position:absolute; top:100%; left:0; right:0; background:#fff; border:1px solid #cbd5e1; border-radius:8px; box-shadow:0 12px 24px rgba(0,0,0,.14); z-index:40; display:none; }}
      .ac-list.open {{ display:block; }}
      .ac-opt {{ padding:10px 12px; cursor:pointer; border-bottom:1px solid #f1f5f9; }}
      .ac-opt:hover {{ background:#eff6ff; }}
    </style></head><body>
    <div class="wrap">
      <h1>Multi-Region Failover Provisioning</h1>
      <p>Search for a target data center (suggestions load asynchronously from API), pick the exact region from the dropdown list, select the replication mode, and provision.</p>
      <div class="field ac-box">
        <label for="reg_q">Target Data Center</label>
        <input id="reg_q" type="text" autocomplete="off" placeholder="Type city or region code..." oninput="onQuery(this.value)">
        <div id="ac_list" class="ac-list" role="listbox"></div>
      </div>
      <div class="field">
        <div style="font-weight:600;margin-bottom:6px;">Replication Mode</div>
        <label style="font-weight:400;"><input type="radio" name="rep_mode" value="cold-standby" checked> Cold Standby</label>
        <label style="font-weight:400;"><input type="radio" name="rep_mode" value="active-passive"> Active-Passive Warm</label>
        <label style="font-weight:400;"><input type="radio" name="rep_mode" value="active-active"> Active-Active HA</label>
      </div>
      <button id="prov_btn" class="btn success" onclick="submitProv()">Provision Failover</button>
      <div id="t13_msg"></div>
    </div>
    <script>
      let selectedCode = '';
      let timer = null;
      function onQuery(q) {{
        selectedCode = '';
        clearTimeout(timer);
        const list = document.getElementById('ac_list');
        if (!q.trim()) {{ list.classList.remove('open'); list.innerHTML = ''; return; }}
        timer = setTimeout(async () => {{
          const r = await fetch('/api/t13/regions?q=' + encodeURIComponent(q.trim()));
          const items = await r.json();
          if (!items.length) {{ list.classList.remove('open'); list.innerHTML = ''; return; }}
          list.innerHTML = items.map(it =>
            `<div role="option" class="ac-opt" onclick="pickRegion('${{it.code}}','${{it.label}}')">${{it.label}}</div>`
          ).join('');
          list.classList.add('open');
        }}, 80);
      }}
      function pickRegion(code, label) {{
        selectedCode = code;
        document.getElementById('reg_q').value = label;
        document.getElementById('ac_list').classList.remove('open');
        document.getElementById('ac_list').innerHTML = '';
      }}
      async function submitProv() {{
        const mode = document.querySelector('input[name="rep_mode"]:checked')?.value || '';
        if (!selectedCode) {{
          document.getElementById('t13_msg').innerHTML = '<div class="alert err" role="alert">Please click a region suggestion from the dropdown list before provisioning.</div>';
          return;
        }}
        await fetch('/api/record/T13', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{region: selectedCode, mode}})}});
        document.getElementById('t13_msg').innerHTML = '<div class="alert ok" role="status">Confirmed: Provisioned ' + selectedCode + ' (' + mode + ')</div>';
      }}
    </script></body></html>"""


def page_t14() -> str:
    return f"""<!doctype html><html><head><title>T14 API Key Security Console</title>{COMMON_CSS}
    <style>
      table {{ width:100%; border-collapse:collapse; margin-top:12px; }}
      th, td {{ padding:12px; border-bottom:1px solid #e2e8f0; text-align:left; }}
      .danger {{ background:#dc2626; }}
      .danger:hover {{ background:#b91c1c; }}
    </style></head><body>
    <div class="wrap">
      <h1>API Key Management</h1>
      <p>Revoke the stale API key safely. A secondary confirmation modal requires typing <strong>REVOKE</strong> to confirm deletion.</p>
      <div id="t14_msg"></div>
      <table>
        <thead><tr><th>Key Name</th><th>Scope</th><th>Last Used</th><th>Action</th></tr></thead>
        <tbody id="key_rows"></tbody>
      </table>
    </div>
    <div id="rev_modal" class="modal-backdrop" role="dialog" aria-modal="true" style="display:none;">
      <div class="modal">
        <h2>Confirm API Key Revocation</h2>
        <p id="rev_desc">Type <strong>REVOKE</strong> below to permanently revoke this key.</p>
        <div class="field"><label for="rev_in">Confirmation Word</label><input id="rev_in" type="text" placeholder="Type REVOKE"></div>
        <div style="display:flex;gap:10px;justify-content:flex-end;">
          <button class="btn secondary" onclick="closeModal()">Cancel</button>
          <button id="rev_ok" class="btn danger" onclick="confirmRevoke()">Confirm Revoke</button>
        </div>
        <div id="modal_err"></div>
      </div>
    </div>
    <script>
      let keys = [
        {{ id: 'prod-inference-key', scope: 'admin:serve', last: '2 mins ago' }},
        {{ id: 'legacy-staging-key', scope: 'read:metrics', last: '184 days ago' }},
        {{ id: 'ci-benchmark-key',   scope: 'run:eval',    last: '3 hours ago' }},
      ];
      let pendingKey = null;
      function render() {{
        document.getElementById('key_rows').innerHTML = keys.map(k =>
          `<tr><td><strong>${{k.id}}</strong></td><td>${{k.scope}}</td><td>${{k.last}}</td><td><button class="btn danger" onclick="askRevoke('${{k.id}}')">Revoke</button></td></tr>`
        ).join('');
      }}
      function askRevoke(kid) {{
        pendingKey = kid;
        document.getElementById('rev_desc').innerHTML = 'Permanently revoke <strong>' + kid + '</strong>? Type <strong>REVOKE</strong> to confirm.';
        document.getElementById('rev_in').value = '';
        document.getElementById('modal_err').innerHTML = '';
        document.getElementById('rev_modal').style.display = 'flex';
      }}
      function closeModal() {{ document.getElementById('rev_modal').style.display = 'none'; pendingKey = null; }}
      async function confirmRevoke() {{
        const w = document.getElementById('rev_in').value.trim();
        if (w !== 'REVOKE') {{
          document.getElementById('modal_err').innerHTML = '<div class="alert err" role="alert">Must type exact word REVOKE!</div>';
          return;
        }}
        const revoked = pendingKey;
        keys = keys.filter(k => k.id !== revoked);
        closeModal();
        render();
        await fetch('/api/record/T14', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{revoked, remaining: keys.map(k => k.id)}})}});
        document.getElementById('t14_msg').innerHTML = '<div class="alert ok" role="status">Confirmed: Key ' + revoked + ' revoked successfully.</div>';
      }}
      render();
    </script></body></html>"""


def page_t15() -> str:
    return f"""<!doctype html><html><head><title>T15 Nested Shadow DOM Billing</title>{COMMON_CSS}</head><body>
    <div id="t15_banner" class="modal-backdrop" role="dialog" aria-modal="true">
      <div class="modal">
        <h2>Quarterly Billing Notice</h2>
        <p>Please acknowledge the updated SLA terms before modifying your subscription.</p>
        <button id="ack_btn" class="btn" onclick="document.getElementById('t15_banner').remove()">Acknowledge Notice</button>
      </div>
    </div>
    <div class="wrap">
      <h1>Nested Web-Component Subscription Checkout</h1>
      <p>The checkout panel uses a <strong>2-level nested Shadow DOM</strong> (<code>&lt;billing-shell&gt;</code> &rarr; <code>&lt;coupon-widget&gt;</code>). Dismiss the notice, apply promo code <strong>SKY20</strong> inside the inner Shadow DOM so the total drops from $180 to $144, and click Activate Subscription.</p>
      <div id="shell_host"></div>
    </div>
    <script>
      const outer = document.getElementById('shell_host').attachShadow({{mode:'open'}});
      outer.innerHTML = `
        <style>
          .box {{ border:1px solid #cbd5e1; border-radius:10px; padding:18px; background:#f8fafc; }}
          .btn {{ background:#16a34a; color:#fff; border:none; padding:10px 16px; border-radius:8px; font-weight:600; cursor:pointer; margin-top:12px; }}
          .ok {{ margin-top:12px; padding:10px; background:#ecfdf5; border:1px solid #a7f3d0; color:#065f46; border-radius:8px; }}
        </style>
        <div class="box">
          <h3>Enterprise GPU Plan — Base: $180/mo</h3>
          <div id="inner_host"></div>
          <div style="font-size:18px;font-weight:700;margin-top:12px;">Final Total: $<span id="tot_val">180</span></div>
          <button id="act_btn" class="btn">Activate Subscription</button>
          <div id="act_msg"></div>
        </div>
      `;
      const inner = outer.getElementById('inner_host').attachShadow({{mode:'open'}});
      inner.innerHTML = `
        <style>
          .row {{ display:flex; gap:8px; align-items:center; margin:10px 0; }}
          input {{ padding:8px 10px; border:1px solid #94a3b8; border-radius:6px; }}
          button {{ background:#2563eb; color:#fff; border:none; padding:8px 14px; border-radius:6px; font-weight:600; cursor:pointer; }}
          .note {{ font-size:13px; color:#065f46; font-weight:600; }}
        </style>
        <div class="row">
          <input id="cp_in" type="text" placeholder="Nested Promo Code">
          <button id="cp_btn">Apply Nested Code</button>
          <span id="cp_note" class="note"></span>
        </div>
      `;
      let disc = 0;
      let appliedCode = '';
      inner.getElementById('cp_btn').onclick = () => {{
        const c = inner.getElementById('cp_in').value.trim().toUpperCase();
        if (c === 'SKY20') {{
          disc = 36; appliedCode = c;
          outer.getElementById('tot_val').textContent = String(180 - disc);
          inner.getElementById('cp_note').textContent = 'Applied SKY20 (-$36)';
        }} else {{
          inner.getElementById('cp_note').textContent = 'Invalid code';
        }}
      }};
      outer.getElementById('act_btn').onclick = async () => {{
        const total = 180 - disc;
        await fetch('/api/record/T15', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{code: appliedCode, total, activated: true}})}});
        outer.getElementById('act_msg').innerHTML = '<div class="ok" role="status">Confirmed: Subscription active at $' + total + '/mo</div>';
      }};
    </script></body></html>"""


ROUTES = {
    "/t01": page_t01,
    "/t02": page_t02,
    "/t03": page_t03,
    "/t04": page_t04,
    "/t04/inner": page_t04_inner,
    "/t05": page_t05,
    "/t06": page_t06,
    "/t07": page_t07,
    "/t08": page_t08,
    "/t09": page_t09,
    "/t10": page_t10,
    "/t10/vault": page_t10_vault,
    "/t13": page_t13,
    "/t14": page_t14,
    "/t15": page_t15,
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return  # silent

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/t10/audit.csv":
            body = b"node,status,score\ngpu0,OK,99.4\ngpu1,OK,99.2\ngpu2,OK,98.9\ngpu3,OK,99.5\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", 'attachment; filename="seawander_audit.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/t13/regions":
            from urllib.parse import parse_qs
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0].lower()
            all_regs = [
                {"code": "US-IAD-01", "label": "Virginia Core (US-IAD-01)"},
                {"code": "EU-FRA-03", "label": "Frankfurt Edge (EU-FRA-03)"},
                {"code": "JP-NRT-01", "label": "Tokyo Narita (JP-NRT-01)"},
                {"code": "JP-KIX-02", "label": "Kyoto Data Center (JP-KIX-02)"},
                {"code": "SG-SIN-04", "label": "Singapore Marina (SG-SIN-04)"},
            ]
            hits = [r for r in all_regs if q in r["label"].lower() or q in r["code"].lower()]
            data = json.dumps(hits).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)
            return
        if path.startswith("/api/state/"):
            tid = path.split("/")[-1]
            data = json.dumps(get_state(tid)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)
            return
        fn = ROUTES.get(path)
        if fn is None:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")
            return
        body = fn().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = {}
        if path.startswith("/api/record/"):
            tid = path.split("/")[-1]
            with STATE_LOCK:
                STATE[tid] = payload
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            return
        if path == "/api/reset":
            reset_state()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            return
        self.send_response(404)
        self.end_headers()


class AdversarialServer:
    def __init__(self, port: int = 0):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> str:
        self.thread.start()
        return self.base_url

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


if __name__ == "__main__":
    srv = AdversarialServer(port=18900)
    print("Serving adversarial CUA bench at", srv.start())
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.stop()
